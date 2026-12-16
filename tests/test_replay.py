"""이벤트 재생 (CPA-8). 세션(CPA-50) 위에서 실행 → 승인 결정 → 재개 → 정리가 이어지는지 가짜 그래프로 검증한다.

가짜 그래프: 본문에 'silent'면 SILENT, 'defer'면 DEFER(revisit_at 2026-12-21), 그 밖은 send_reply 승인 요청 후 ACT.
"""
import json
import shutil
from pathlib import Path
from typing import Any, TypedDict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from agent import replay, session
from rules.schemas import Decision
from wsformat.check import check

REPO_WS = Path(__file__).resolve().parents[1] / "workspace"


class S(TypedDict, total=False):
    messages: list
    structured_response: Any


def fake_factory(workspace: Path, checkpointer):
    def act(state: S):
        text = state["messages"][-1]["content"]
        path = text.split(": ", 1)[1].split("\n", 1)[0]
        body = (workspace / path.lstrip("/")).read_text(encoding="utf-8")
        eid = path.rsplit("/", 1)[1].removesuffix(".md")
        ev = [{"path": path.lstrip("/"), "excerpt": "본문"}]
        if "silent" in body:
            return {"structured_response": Decision(decision="SILENT", rule="ROLE_MISMATCH", summary="침묵", evidence=ev)}
        if "defer" in body:
            return {"structured_response": Decision(decision="DEFER", rule="CAPACITY", summary="보류", evidence=ev,
                                                    revisit_at="2026-12-21")}
        draft = workspace / "drafts" / eid / "reply.md"
        draft.parent.mkdir(parents=True, exist_ok=True)
        draft.write_text("참석하겠습니다.\n", encoding="utf-8")
        interrupt({"action_requests": [{"name": "send_reply", "description": "회신",
                                        "args": {"to": "recruit@core-works.example", "draft_path": f"/drafts/{eid}/reply.md"}}],
                   "review_configs": []})
        return {"structured_response": Decision(decision="ACT", rule="FIT", summary="회신 제안", evidence=ev)}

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
def kw():
    return {"agent_factory": fake_factory, "checkpointer": InMemorySaver()}


def put(ws, eid, body, company="코어웍스", kind="mail"):
    meta = {"kind": kind, "received": "2026-12-14", "company": company, "sender": "recruit@core-works.example",
            "subject": "[코어웍스] 안내"}
    if kind == "job":
        meta = {"kind": "job", "received": "2026-12-14", "company": company, "title": "[스텔라랩] 백엔드 개발자"}
    return session.save_event(eid, meta, body, workspace=ws)


def lines(ws, rel):
    p = ws / rel
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_act_approve_executes_logs_and_archives_mail(ws, kw):
    put(ws, "e07", "서류 합격입니다. 회신 부탁드립니다.\n")
    r = replay.handle_event("e07", "2026-12-14", workspace=ws, **kw)
    assert r["decision"]["decision"] == "ACT"
    assert [x["action"] for x in lines(ws, "outbox/actions.jsonl")] == ["send_reply"]
    kinds = [x["kind"] for x in lines(ws, "logs/decisions.jsonl")]
    assert kinds == ["approval", "decision"]
    # 코어웍스 메일 → 회사 폴더 mail/, inbox 에서 사라짐, seen.jsonl 한 줄
    assert r["archived"].startswith("companies/core-works/mail/2026-12-14-")
    assert not (ws / "inbox" / "e07.md").exists()
    assert lines(ws, "logs/seen.jsonl")[0]["event"] == "inbox/e07.md"
    assert check(ws) == []                              # 옮긴 메일도 Mail 형식 그대로


def test_reject_records_and_does_not_execute(ws, kw):
    put(ws, "e08", "회신 부탁드립니다.\n")
    r = replay.handle_event("e08", "2026-12-14", workspace=ws, decide=replay.reject_all("직접 쓸게요"), **kw)
    assert r["archived"]
    assert lines(ws, "outbox/actions.jsonl") == []
    ap = [x for x in lines(ws, "logs/decisions.jsonl") if x["kind"] == "approval"]
    assert ap[0]["choice"] == "reject" and ap[0]["result"] == "rejected"
    assert "직접 쓸게요" in (ws / "my" / "rejections.md").read_text(encoding="utf-8")


def test_unknown_company_job_goes_to_processed(ws, kw):
    put(ws, "e01", "silent 공고\n", company="스텔라랩", kind="job")
    r = replay.handle_event("e01", "2026-12-14", workspace=ws, **kw)
    assert r["decision"]["decision"] == "SILENT"
    assert r["archived"] == "logs/processed/e01.md"
    assert check(ws) == []


def test_same_body_again_is_seen_by_duplicate_check(ws, kw):
    from rules.checks import check_duplicate

    put(ws, "e01", "silent 같은 원문\n")
    replay.handle_event("e01", "2026-12-14", workspace=ws, **kw)
    put(ws, "e05", "silent 같은 원문\n")                 # 재수신 (E05)
    g = check_duplicate("inbox/e05.md", workspace=ws)
    assert g.blocked and g.rule == "DUPLICATE"


def test_defer_stays_in_inbox_and_is_revisited_up_to_limit(ws, kw):
    put(ws, "e06", "defer 이번 주 꽉 참\n")
    r = replay.handle_event("e06", "2026-12-14", workspace=ws, **kw)
    assert r["decision"]["decision"] == "DEFER" and r["archived"] is None
    assert (ws / "inbox" / "e06.md").exists() and lines(ws, "logs/seen.jsonl") == []
    # 같은 날 다시 돌려도 처리 대상이 아님 (같은 알림 반복 없음)
    assert replay.pending_events(ws, "2026-12-14") == []
    assert replay.revisit_due(ws, "2026-12-20") == []
    # revisit_at 이 되면 다시 판단 → 판단 로그에 같은 event 새 줄
    assert replay.pending_events(ws, "2026-12-21") == ["e06"]
    replay.replay_inbox(ws, "2026-12-21", **kw)
    replay.replay_inbox(ws, "2026-12-28", **kw)
    rows = [x for x in lines(ws, "logs/decisions.jsonl") if x["event"] == "inbox/e06.md"]
    assert [x["decision"] for x in rows] == ["DEFER", "DEFER", "DEFER"]
    assert replay.revisit_due(ws, "2027-01-31") == []    # 첫 판단 + 재검토 2번에서 멈춤


def test_replay_inbox_processes_new_events_once(ws, kw):
    put(ws, "e02", "silent 하나\n")
    put(ws, "e10", "silent 둘\n")
    out = replay.replay_inbox(ws, "2026-12-14", **kw)
    assert [r["event_id"] for r in out] == ["e02", "e10"]
    assert replay.replay_inbox(ws, "2026-12-14", **kw) == []


def test_cli_main(ws, monkeypatch, capsys):
    put(ws, "e02", "silent\n")
    orig = replay.handle_event
    monkeypatch.setattr(replay, "handle_event", lambda eid, today, **k: orig(
        eid, today, agent_factory=fake_factory, checkpointer=InMemorySaver(), **k))
    assert replay.main(["--workspace", str(ws), "--today", "2026-12-14", "--event", "e02"]) == 0
    assert "inbox/e02.md: SILENT ROLE_MISMATCH" in capsys.readouterr().out


def test_scenario_runner_on_a_small_scenario(tmp_path):
    from agent import scenarios

    d = tmp_path / "scenarios" / "E99"
    (d / "inbox").mkdir(parents=True)
    (d / "overlay" / "my").mkdir(parents=True)
    shutil.copy2(REPO_WS / "my" / "goal.md", d / "overlay" / "my" / "goal.md")
    (d / "inbox" / "e99.md").write_text(
        "---\nkind: mail\nreceived: '2026-12-14'\ncompany: 코어웍스\nsender: recruit@core-works.example\n"
        "subject: 안내\n---\n회신 부탁드립니다.\n", encoding="utf-8")
    (d / "expected.json").write_text(json.dumps({
        "scenario": "E99", "today": "2026-12-14", "event": "inbox/e99.md", "decision": "ACT", "rule": "FIT",
        "approval": {"requests": ["send_reply"], "user": "reject", "executed": []}}), encoding="utf-8")
    row = scenarios.run_one(d, tmp_path / "out", agent_factory=fake_factory, checkpointer=InMemorySaver())
    assert row["error"] is None
    assert row["match"] == {"decision": True, "rule": True, "requests": True, "executed": True}
    assert (tmp_path / "out" / "result.json").exists() and (tmp_path / "out" / "decisions.jsonl").exists()
    assert "E99" in scenarios.summary([row]) and "decision 1/1" in scenarios.summary([row])
    assert (REPO_WS / "inbox" / "e99.md").exists() is False      # 저장소 workspace 는 건드리지 않음
