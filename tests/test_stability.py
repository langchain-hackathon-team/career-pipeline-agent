"""상태·실행 흐름 보강 (CPA-115: CPA-117 승인 대기 정합성, CPA-118 기록 원자성, CPA-119 실행 예산, CPA-120 읽기 경계).

실제 모델 대신 tests/test_session.py 의 가짜 그래프(interrupt 로 멈추고 재개)를 쓴다.
"""
import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from agent import replay, session
from agent.subagents.hooks import event_scope, in_scope
from test_session import REPO_WS, fake_factory, mail  # noqa: F401  (shared fake graph and helpers)


@pytest.fixture
def ws(tmp_path):
    import shutil

    root = tmp_path / "workspace"
    shutil.copytree(REPO_WS, root, ignore=shutil.ignore_patterns("demo-*.md"))
    return root


def boom_on_resume(workspace, checkpointer):
    """첫 실행은 가짜 그래프대로 승인 대기로 멈추고, 재개(invoke(Command))에서는 예외를 낸다."""
    graph = fake_factory(workspace, checkpointer)

    class Agent:
        def invoke(self, inp, cfg):
            if not isinstance(inp, dict):
                raise RuntimeError("model down")
            return graph.invoke(inp, cfg)

        def get_state(self, cfg):
            return graph.get_state(cfg)

    return Agent()


def rows(ws, kind=None):
    return session.read_decisions(ws, kind=kind)


# ---------- CPA-117: 재개에 실패한 승인 대기 ----------

def test_resume_failure_drops_wait_and_marks_needs_human_when_action_ran(ws):
    """승인한 회신은 실행됐는데 재개에서 오류 → 승인 대기를 버리고, 다시 판단하지 않게 needs_human."""
    mail(ws, "e07")
    res = replay.handle_event("e07", "2026-12-14", workspace=ws, agent_factory=boom_on_resume,
                              checkpointer=InMemorySaver())
    assert res["status"] == "error"
    assert session.list_pending(ws) == []
    last = rows(ws, "decision")[-1]
    assert last["decision"] == "DEFER" and last["needs_human"] is True and "send_reply" in last["summary"]
    assert "e07" in replay.needs_attention(ws)


def test_resume_failure_without_executed_action_is_revisited(ws):
    """거절만 했는데 재개에서 오류 → 승인 대기를 버리고 다음날 다시 본다."""
    mail(ws, "e07")
    replay.handle_event("e07", "2026-12-14", workspace=ws, agent_factory=boom_on_resume,
                        checkpointer=InMemorySaver(), decide=replay.reject_all("안 함"))
    assert session.list_pending(ws) == []
    last = rows(ws, "decision")[-1]
    assert last["decision"] == "DEFER" and not last.get("needs_human") and last["revisit_at"] == "2026-12-15"
    assert replay.revisit_due(ws, "2026-12-15") == ["e07"]


def test_existing_wait_is_not_dropped_by_another_run(ws):
    """화면이 만든 승인 대기(사람 결정 전)는 CLI 가 같은 이벤트를 돌려도 지우지 않는다."""
    mail(ws, "e07")
    kw = {"workspace": ws, "agent_factory": fake_factory, "checkpointer": InMemorySaver()}
    session.start_event("e07", **kw)
    replay.handle_event("e07", "2026-12-14", **kw)   # start_event raises "이미 승인 대기 중"
    assert [p["event_id"] for p in session.list_pending(ws)] == ["e07"]


def test_reconcile_drops_wait_whose_checkpoint_is_gone(ws):
    """프로세스가 죽어 체크포인트를 잃은 승인 대기(SQLite) → replay 시작 때 DEFER 로 바로잡는다."""
    mail(ws, "e07")
    session.start_event("e07", workspace=ws, agent_factory=fake_factory, checkpointer=InMemorySaver())
    sqlite = session._new_sqlite_checkpointer(ws)   # persistent saver that never saw this thread
    out = replay.reconcile(ws, "2026-12-14", sqlite)
    assert [r["event_id"] for r in out] == ["e07"] and session.list_pending(ws) == []
    assert rows(ws, "decision")[-1]["decision"] == "DEFER"


def test_reconcile_keeps_live_wait(ws):
    mail(ws, "e07")
    sqlite = session._new_sqlite_checkpointer(ws)
    session.start_event("e07", workspace=ws, agent_factory=fake_factory, checkpointer=sqlite)
    assert replay.reconcile(ws, "2026-12-14", sqlite) == []
    assert [p["event_id"] for p in session.list_pending(ws)] == ["e07"]


def test_reconcile_ignores_in_memory_checkpointer(ws):
    """메모리 checkpointer 는 재시작하면 비어 있으므로 '체크포인트 없음'으로 판단하지 않는다."""
    mail(ws, "e07")
    session.start_event("e07", workspace=ws, agent_factory=fake_factory, checkpointer=InMemorySaver())
    assert replay.reconcile(ws, "2026-12-14", InMemorySaver()) == []
    assert len(session.list_pending(ws)) == 1


def test_reconcile_clears_wait_left_after_failure_defer(ws):
    """이전 코드가 남긴 상태: 승인 대기 뒤에 실패 DEFER 가 있다 → 승인 대기만 버린다(DEFER 는 이미 있음)."""
    mail(ws, "e07")
    session.start_event("e07", workspace=ws, agent_factory=fake_factory, checkpointer=InMemorySaver())
    replay._fallback_defer("e07", "2026-12-14", ws, "처리 중 오류(RuntimeError)")
    before = len(rows(ws, "decision"))
    assert replay.reconcile(ws, "2026-12-14", InMemorySaver()) == []
    assert session.list_pending(ws) == [] and len(rows(ws, "decision")) == before


# ---------- CPA-118: 원자적 기록, 재실행 안전성 ----------

def test_torn_jsonl_line_is_skipped_and_next_row_survives(ws):
    p = ws / "logs" / "decisions.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"kind": "decision", "event": "inbox/a.md"}\n{"kind": "deci', encoding="utf-8")   # crash mid-write
    session.append_jsonl(p, {"kind": "decision", "event": "inbox/b.md"})
    assert [r["event"] for r in rows(ws)] == ["inbox/a.md", "inbox/b.md"]


def test_pending_is_written_atomically(ws):
    mail(ws, "e07")
    session.start_event("e07", workspace=ws, agent_factory=fake_factory, checkpointer=InMemorySaver())
    d = ws / "logs" / "pending"
    assert [f.name for f in d.iterdir()] == ["e07.json"]   # no .tmp left behind
    json.loads((d / "e07.json").read_text(encoding="utf-8"))


def test_retried_resume_logs_approval_and_rejection_once(ws):
    """재개가 실패해 사람이 다시 결정해도 승인 줄·거절 기록은 한 번만 (행동 실행은 outbox key 로 이미 한 번)."""
    mail(ws, "e07")
    kw = {"workspace": ws, "checkpointer": InMemorySaver()}
    session.start_event("e07", agent_factory=fake_factory, **kw)
    reject = {0: {"type": "reject", "message": "안 함"}}
    with pytest.raises(RuntimeError):
        session.resume_event("e07", reject, agent_factory=boom_on_resume, **kw)
    session.resume_event("e07", reject, agent_factory=fake_factory, **kw)
    assert len(rows(ws, "approval")) == 1
    table = (ws / "my" / "rejections.md").read_text(encoding="utf-8")
    assert table.count("| e07 |") == 1


# ---------- CPA-119: 실행 예산 ----------

def test_call_limits_are_wired():
    from langchain.agents.middleware import ModelCallLimitMiddleware

    from agent.build import MAIN_MODEL_CALLS
    from agent.subagents import SUBAGENT_MODEL_CALLS, build_subagents

    assert MAIN_MODEL_CALLS >= 20 and SUBAGENT_MODEL_CALLS >= 10   # measured p95: main 11, writer 6
    for s in build_subagents():
        limits = [m for m in s["middleware"] if isinstance(m, ModelCallLimitMiddleware)]
        assert len(limits) == 1 and limits[0].exit_behavior == "error", s["name"]


def test_limit_error_becomes_defer_and_batch_continues(ws):
    """상한 초과(예외)는 그 이벤트만 DEFER, 다음 이벤트는 계속 처리한다."""
    from langchain.agents.middleware.model_call_limit import ModelCallLimitExceededError

    def over_budget(workspace, checkpointer):
        class Agent:
            def invoke(self, *_):
                raise ModelCallLimitExceededError(thread_count=26, run_count=26, thread_limit=25, run_limit=None)

            def get_state(self, cfg):
                return None

        return Agent()

    mail(ws, "e07")
    mail(ws, "e08")
    out = replay.replay_inbox(ws, "2026-12-14", agent_factory=over_budget, checkpointer=InMemorySaver())
    assert [r["decision"]["decision"] for r in out] == ["DEFER", "DEFER"]
    assert all(r["status"] == "error" for r in out)


# ---------- CPA-120: 읽기 경계 ----------

def test_main_and_judges_cannot_read_inbox():
    from agent.build import MAIN_PERMISSIONS
    from agent.subagents import build_subagents

    def denies_inbox(perms):
        first = next((p for p in perms if "read" in p.operations and any(x.startswith("/inbox") for x in p.paths)), None)
        return first is not None and first.mode == "deny"

    assert denies_inbox(MAIN_PERMISSIONS)
    by_name = {s["name"]: s for s in build_subagents()}
    assert denies_inbox(by_name["gatekeeper"]["permissions"])
    for name in ("intake", "writer", "jd-analyst", "strategist"):   # these must read the event text
        assert not denies_inbox(by_name[name]["permissions"]), name
    # those that read the event text, other than intake, are limited to this event by ScopeGuard
    for name in ("writer", "jd-analyst", "strategist"):
        assert any(type(m).__name__ == "ScopeGuard" for m in by_name[name]["middleware"]), name


def test_strategist_reads_own_new_posting_only(ws):
    """CPA-131: a new posting lives only in /inbox/, and STRATEGY_SHIFT must read it for overlap_skills."""
    from types import SimpleNamespace

    from langchain_core.messages import HumanMessage

    from agent.subagents.hooks import ScopeGuard

    mail(ws, "s3-1")
    mail(ws, "e08")
    state = {"messages": [HumanMessage("공고 직무: ML Engineer, company_slug: (없음), job_id: (없음). 새 공고(/inbox/s3-1.md).")]}

    def call(path):
        req = SimpleNamespace(tool_call={"name": "read_file", "args": {"file_path": path}, "id": "c1"}, state=state)
        return ScopeGuard("strategist", ws).wrap_tool_call(req, lambda r: "read")

    assert call("/inbox/s3-1.md") == "read"
    assert call("/my/resume.md") == "read"
    assert call("/inbox/e08.md").status == "error"


def test_scope_allows_own_event_and_company_only(ws):
    mail(ws, "e07")   # 코어웍스 → companies/core-works
    eid, slugs = event_scope("이벤트 경로 /inbox/e07.md, 초안 종류: 전형 메일 회신", ws)
    assert eid == "e07" and "core-works" in slugs
    ok = ["/my/resume.md", "/inbox/e07.md", "/drafts/e07/reply.md", "/companies/core-works/jobs/x.md",
          "/calendar/2026-W51.md", "/skills/interview-prep/SKILL.md", "/companies", "/"]
    bad = ["/companies/other-co/applications/x.md", "/inbox/e08.md", "/drafts/e08/reply.md", "/logs/decisions.jsonl",
           "/companies/core-works/../other-co/company.md", "/my/../logs/seen.jsonl"]
    assert all(in_scope(p, eid, slugs) for p in ok)
    assert not any(in_scope(p, eid, slugs) for p in bad)


def test_scope_guard_refuses_other_company_read(ws):
    from types import SimpleNamespace

    from langchain_core.messages import HumanMessage

    from agent.subagents.hooks import ScopeGuard

    mail(ws, "e07")
    guard = ScopeGuard("writer", ws)
    state = {"messages": [HumanMessage("이벤트 id: e07, 초안 종류: 전형 메일 회신")]}

    def call(path):
        req = SimpleNamespace(tool_call={"name": "read_file", "args": {"file_path": path}, "id": "c1"}, state=state)
        return guard.wrap_tool_call(req, lambda r: "read")

    assert call("/companies/core-works/company.md") == "read"
    refused = call("/companies/other-co/company.md")
    assert refused.status == "error" and "/companies/other-co/company.md" in refused.content


def test_scope_guard_passes_when_event_unknown(ws):
    from types import SimpleNamespace

    from langchain_core.messages import HumanMessage

    from agent.subagents.hooks import ScopeGuard

    req = SimpleNamespace(tool_call={"name": "read_file", "args": {"file_path": "/companies/x/company.md"}, "id": "c1"},
                          state={"messages": [HumanMessage("요건을 정리해 줘")]})
    assert ScopeGuard("jd-analyst", ws).wrap_tool_call(req, lambda r: "read") == "read"
