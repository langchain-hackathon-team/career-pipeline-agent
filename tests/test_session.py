"""세션 층 (CPA-50). 실제 모델 대신 deepagents HITL 모양으로 멈추는 가짜 그래프로 '실행 → 승인 대기 → 결정 → 재개'를 검증한다.

가짜 그래프: interrupt({"action_requests": [...]})로 멈추고 {"decisions": [...]}로 재개한다.
실제 실행(모의)은 재개 직전 agent.executor(CPA-30)가 하고 outbox/actions.jsonl 에 남긴다.
"""
import json
import shutil
import threading
from pathlib import Path
from typing import Any, TypedDict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from agent import session
from rules.schemas import Decision
from wsformat.check import check

REPO_WS = Path(__file__).resolve().parents[1] / "workspace"


class S(TypedDict, total=False):
    messages: list
    structured_response: Any


def fake_factory(workspace: Path, checkpointer):
    """메일이면 send_reply 한 건, 본문에 'calendar' 가 있으면 add_calendar_event 까지 두 건을 승인 요청한다."""

    def act(state: S):
        text = state["messages"][-1]["content"]
        path = text.split(": ", 1)[1].split("\n", 1)[0]
        body = (workspace / path.lstrip("/")).read_text(encoding="utf-8")
        eid = path.rsplit("/", 1)[1].removesuffix(".md")
        if "silent" in body:
            return {"structured_response": Decision(decision="SILENT", rule="DUPLICATE", summary="중복", evidence=[])}
        draft = workspace / "drafts" / eid / "reply.md"
        draft.parent.mkdir(parents=True, exist_ok=True)
        if not draft.exists():
            draft.write_text("참석하겠습니다.\n", encoding="utf-8")
        reqs = [{"name": "send_reply", "args": {"to": "recruit@core-works.example", "draft_path": f"/drafts/{eid}/reply.md"},
                 "description": "회신 초안 발송"}]
        if "calendar" in body:
            reqs.append({"name": "add_calendar_event",
                         "args": {"date": "2026-12-18", "kind": "interview", "company": "core-works", "title": "코어웍스 1차 면접"},
                         "description": "일정 등록"})
        interrupt({"action_requests": reqs, "review_configs": []})
        return {"structured_response": Decision(decision="ACT", rule="FIT", summary="제안함",
                                                evidence=[{"path": path.lstrip("/"), "excerpt": body[:20]}])}

    g = StateGraph(S)
    g.add_node("act", act)
    g.add_edge(START, "act")
    g.add_edge("act", END)
    return g.compile(checkpointer=checkpointer)


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "workspace"
    shutil.copytree(REPO_WS, root)
    return root


@pytest.fixture
def kw(ws):
    return {"workspace": ws, "agent_factory": fake_factory, "checkpointer": InMemorySaver()}


def mail(ws, eid, body="1차 면접 일정을 회신 부탁드립니다.\n"):
    meta = {"kind": "mail", "received": "2026-12-14", "company": "코어웍스", "sender": "recruit@core-works.example",
            "subject": "[코어웍스] 서류 합격 안내"}
    return session.save_event(eid, meta, body, workspace=ws)


def sent(ws):
    p = ws / "outbox" / "actions.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_save_and_list_events(ws):
    assert mail(ws, "e07") == "inbox/e07.md"
    assert check(ws) == []                                  # wsformat 형식 그대로
    with pytest.raises(FileExistsError):
        mail(ws, "e07")
    with pytest.raises(ValueError):
        session.save_event("../x", {"kind": "mail"}, "x", workspace=ws)
    with pytest.raises(ValueError):                          # 모르는 kind
        session.save_event("e09", {"kind": "tweet", "received": "2026-12-14"}, "x", workspace=ws)
    assert [e["event_id"] for e in session.list_events(ws) if e["event_id"] == "e07"] == ["e07"]


def test_wait_then_approve(ws, kw):
    mail(ws, "e07")
    r = session.start_event("e07", today="2026-12-14", **kw)
    assert r["status"] == "waiting_approval" and [a["name"] for a in r["approvals"]] == ["send_reply"]
    assert sent(ws) == []                                    # 승인 전에는 실행 없음
    assert [p["event_id"] for p in session.list_pending(ws)] == ["e07"]
    assert session.read_drafts("e07", workspace=ws) == {"reply.md": "참석하겠습니다.\n"}
    r = session.resume_event("e07", {0: {"type": "approve"}}, **kw)
    assert r["status"] == "done" and r["decision"]["decision"] == "ACT"
    assert [(s["action"], s["to"]) for s in sent(ws)] == [("send_reply", "recruit@core-works.example")]
    assert session.list_pending(ws) == []


def test_reject_and_edit(ws, kw):
    mail(ws, "e08", "calendar 면접 일정 안내\n")
    session.start_event("e08", **kw)
    r = session.resume_event("e08", {0: {"type": "reject", "message": "보내지 마"},
                                     1: {"type": "edit", "args": {"date": "2026-12-19", "kind": "interview",
                                                                  "company": "core-works", "title": "면접"}}}, **kw)
    assert r["status"] == "done"
    assert [(s["action"], s["date"]) for s in sent(ws)] == [("add_calendar_event", "2026-12-19")]
    assert "보내지 마" in (ws / "my" / "rejections.md").read_text(encoding="utf-8")   # 사람 거절 기록 (CPA-30)


def test_draft_changed_after_card_is_refused(ws, kw):
    mail(ws, "e07")
    session.start_event("e07", **kw)
    (ws / "drafts" / "e07" / "reply.md").write_text("바뀐 초안\n", encoding="utf-8")
    r = session.resume_event("e07", {0: {"type": "approve"}}, **kw)
    assert sent(ws) == [] and r["history"][0][0]["result"] == "refused"


def test_no_approval_needed(ws, kw):
    mail(ws, "e05", "silent 같은 메일\n")
    r = session.start_event("e05", **kw)
    assert r["status"] == "done" and r["decision"]["decision"] == "SILENT" and r["approvals"] == []


def test_waiting_survives_restart(ws):
    """앱 재시작 = 새 checkpointer 연결. SQLite 에 남은 상태로 재개한다."""
    mail(ws, "e07")
    assert session.start_event("e07", workspace=ws, agent_factory=fake_factory,
                               checkpointer=session._new_sqlite_checkpointer(ws))["status"] == "waiting_approval"
    r = session.resume_event("e07", {0: {"type": "approve"}}, workspace=ws, agent_factory=fake_factory,
                             checkpointer=session._new_sqlite_checkpointer(ws))
    assert r["status"] == "done" and len(sent(ws)) == 1


def test_missing_or_bad_decisions_execute_nothing(ws, kw):
    mail(ws, "e08", "calendar\n")
    session.start_event("e08", **kw)
    for bad in ({0: {"type": "approve"}}, {0: {"type": "approve"}, 1: {"type": "edit"}},
                {0: {"type": "ok"}, 1: {"type": "approve"}}):
        with pytest.raises(ValueError):
            session.resume_event("e08", bad, **kw)
    assert sent(ws) == [] and session.list_pending(ws)[0]["event_id"] == "e08"


def test_already_waiting_and_concurrent_runs(ws, kw):
    mail(ws, "e07")
    out = []

    def run():
        try:
            out.append(session.start_event("e07", **kw)["status"])
        except RuntimeError:
            out.append("busy")

    ts = [threading.Thread(target=run) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(out) == ["busy", "waiting_approval"]


def test_today_passed_to_executor_and_pending(ws, kw):
    mail(ws, "e08", "calendar 면접 일정 안내\n")
    session.start_event("e08", today="2026-12-14", **kw)
    assert session.list_pending(ws)[0]["today"] == "2026-12-14"
    session.resume_event("e08", {0: {"type": "reject", "message": "다음에"}, 1: {"type": "approve"}}, **kw)
    assert "2026-12-14" in (ws / "my" / "rejections.md").read_text(encoding="utf-8")


def test_default_factory_uses_build_agent(ws, monkeypatch):
    import agent.build as build
    seen = {}

    def spy(**k):
        seen.update(k)
        return fake_factory(k["workspace"], k["checkpointer"])

    monkeypatch.setattr(build, "build_agent", spy)
    mail(ws, "e07")
    assert session.start_event("e07", workspace=ws, checkpointer=InMemorySaver())["status"] == "waiting_approval"
    assert Path(seen["workspace"]) == ws and seen["response_format"] is Decision


def test_decision_log_lines(ws, kw, monkeypatch):
    """CPA-4: 판단 줄(kind=decision)과 승인 줄(kind=approval). trace_id 는 추적이 켜져 있을 때만."""
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    mail(ws, "e08", "calendar 면접 일정 안내\n")
    session.start_event("e08", **kw)
    session.resume_event("e08", {0: {"type": "reject", "message": "직접 쓸게요"}, 1: {"type": "approve"}}, **kw)
    appr = session.read_decisions(ws, kind="approval")
    assert [(r["action"], r["choice"], r["result"]) for r in appr] == [
        ("send_reply", "reject", "rejected"), ("add_calendar_event", "approve", "executed")]
    (dec,) = session.read_decisions(ws, kind="decision")
    assert dec["event"] == "inbox/e08.md" and dec["by"] == "agent" and dec["trace_id"] and dec["thread_id"] == appr[0]["thread_id"]
    monkeypatch.delenv("LANGSMITH_TRACING")
    mail(ws, "e05", "silent 같은 메일\n")
    session.start_event("e05", **kw)
    assert session.read_decisions(ws, event="inbox/e05.md")[0]["trace_id"] is None


def test_same_body_again_is_silent_by_gate(ws, kw):
    """같은 원문 재수신: 처음 것이 끝나면 seen.jsonl 에 남고, 두 번째는 에이전트를 부르지 않고 SILENT·DUPLICATE (by=gate)."""
    mail(ws, "e07")
    session.start_event("e07", **kw)
    session.resume_event("e07", {0: {"type": "approve"}}, **kw)
    seen = [json.loads(l) for l in (ws / "logs" / "seen.jsonl").read_text(encoding="utf-8").splitlines()]
    assert seen[-1]["event"] == "inbox/e07.md" and len(seen[-1]["hash"]) == 12
    mail(ws, "e07b")                                          # 같은 본문, 다른 id
    r = session.start_event("e07b", **kw)
    assert r["status"] == "done" and (r["decision"]["decision"], r["decision"]["rule"]) == ("SILENT", "DUPLICATE")
    row = session.read_decisions(ws, kind="decision")[-1]
    assert row["event"] == "inbox/e07b.md" and row["by"] == "gate" and row["rule"] == "DUPLICATE"
    assert len(sent(ws)) == 1                                 # 두 번째는 실행 없음


def test_defer_is_not_marked_seen(ws, kw):
    """DEFER 는 다시 볼 일이라 seen 에 남기지 않는다 → 같은 원문을 다시 판단할 수 있다."""
    session._mark_seen(ws, mail(ws, "e06"), {"decision": "DEFER"})
    assert not (ws / "logs" / "seen.jsonl").exists() or "e06" not in (ws / "logs" / "seen.jsonl").read_text(encoding="utf-8")
