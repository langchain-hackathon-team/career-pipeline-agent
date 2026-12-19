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


def test_scenario_with_error_is_never_counted_as_correct(tmp_path):
    """CPA-104: 모델 오류는 재생이 DEFER·INSUFFICIENT_EVIDENCE로 남긴다. 정답이 DEFER여도 맞음으로 세지 않는다."""
    from agent import scenarios

    d = tmp_path / "scenarios" / "E98"
    (d / "inbox").mkdir(parents=True)
    (d / "inbox" / "e98.md").write_text(
        "---\nkind: mail\nreceived: '2026-12-14'\ncompany: 코어웍스\nsender: recruit@core-works.example\n"
        "subject: 일정 추후 안내\n---\n일정은 추후 안내드리겠습니다.\n", encoding="utf-8")
    (d / "expected.json").write_text(json.dumps({
        "scenario": "E98", "today": "2026-12-14", "event": "inbox/e98.md",
        "decision": "DEFER", "rule": "INSUFFICIENT_EVIDENCE"}), encoding="utf-8")

    def broken_factory(workspace, checkpointer):
        raise RuntimeError("API usage limit")

    row = scenarios.run_one(d, tmp_path / "out", agent_factory=broken_factory, checkpointer=InMemorySaver())
    assert row["error"] and "API usage limit" in row["error"]
    assert row["actual"]["decision"] == "DEFER" and row["actual"]["rule"] == "INSUFFICIENT_EVIDENCE"   # 기록은 DEFER로 남지만
    assert row["match"] == {"decision": False, "rule": False, "requests": False, "executed": False}     # 채점은 모두 틀림
    text = scenarios.summary([row])
    assert "decision 0/1" in text and "오류 1건 (모두 틀림으로 셈): E98" in text


# ---------- CPA-72 점검 후속 ----------

def _boom_factory(workspace, checkpointer):
    class Boom:
        def invoke(self, *a, **k):
            raise RuntimeError("모델 서버 오류")

        def get_state(self, cfg):
            raise RuntimeError("상태 없음")
    return Boom()


def _no_decision_factory(workspace, checkpointer):
    g = StateGraph(S)
    g.add_node("act", lambda state: {"messages": state["messages"]})
    g.add_edge(START, "act")
    g.add_edge("act", END)
    return g.compile(checkpointer=checkpointer)


def test_model_error_defers_one_event_and_batch_continues(ws, kw, monkeypatch):
    """D-1: 이벤트 하나에서 모델 오류가 나도 배치는 계속되고, 그 이벤트는 inbox 에 남아 다음날 다시 본다."""
    put(ws, "e02", "silent 하나\n")
    put(ws, "e03", "silent 둘\n")
    orig = replay.handle_event

    def flaky(eid, today, **k):
        if eid == "e02":
            k["agent_factory"] = _boom_factory
        return orig(eid, today, **k)
    monkeypatch.setattr(replay, "handle_event", flaky)
    out = replay.replay_inbox(ws, "2026-12-14", **kw)
    assert [(r["event_id"], r["decision"]["decision"]) for r in out] == [("e02", "DEFER"), ("e03", "SILENT")]
    assert out[0]["status"] == "error" and "RuntimeError" in out[0]["error"]
    assert (ws / "inbox" / "e02.md").exists() and not (ws / "inbox" / "e03.md").exists()
    row = [x for x in lines(ws, "logs/decisions.jsonl") if x["event"] == "inbox/e02.md"][-1]
    assert row["by"] == "gate" and row["rule"] == "INSUFFICIENT_EVIDENCE" and row["revisit_at"] == "2026-12-15"
    monkeypatch.setattr(replay, "handle_event", orig)
    assert replay.pending_events(ws, "2026-12-15") == ["e02"]          # 다음날 다시 처리 대상
    assert "오류" in replay.inbox_report(out)


def test_missing_decision_is_not_archived(ws):
    """D-1: Decision 이 없으면 처리 완료로 보관하지 않는다 (이벤트 유실 방지)."""
    put(ws, "e07", "회신 부탁드립니다.\n")
    r = replay.handle_event("e07", "2026-12-14", workspace=ws, agent_factory=_no_decision_factory,
                            checkpointer=InMemorySaver())
    assert r["status"] == "error" and r["archived"] is None
    assert (ws / "inbox" / "e07.md").exists() and lines(ws, "logs/seen.jsonl") == []
    assert replay.pending_events(ws, "2026-12-15") == ["e07"]


def test_revisit_at_with_time_and_missing_revisit_at(ws, kw):
    """D-1: revisit_at 에 시각이 붙어도 죽지 않고, revisit_at 없는 DEFER 는 다음날 다시 본다."""
    put(ws, "e06", "보류\n")
    put(ws, "e09", "보류\n")
    session._log(ws, {"kind": "decision", "ts": "2026-12-14T10:00:00", "event": "inbox/e06.md", "by": "agent",
                      "decision": "DEFER", "rule": "CAPACITY", "revisit_at": "2026-12-21 09:00"})
    session._log(ws, {"kind": "decision", "ts": "2026-12-14T10:00:00", "event": "inbox/e09.md", "by": "agent",
                      "decision": "DEFER", "rule": "INSUFFICIENT_EVIDENCE", "revisit_at": None})
    assert replay.revisit_due(ws, "2026-12-14") == []
    assert replay.revisit_due(ws, "2026-12-15") == ["e09"]
    assert replay.revisit_due(ws, "2026-12-21") == ["e06", "e09"]


def test_same_body_is_blocked_before_calling_agent(ws, kw):
    """D-6: 같은 원문은 에이전트를 부르지 않고 SILENT·DUPLICATE(by=gate)로 기록·보관한다."""
    put(ws, "e01", "silent 같은 원문\n")
    replay.handle_event("e01", "2026-12-14", workspace=ws, **kw)
    put(ws, "e05", "silent 같은 원문\n")
    r = replay.handle_event("e05", "2026-12-14", workspace=ws, agent_factory=_boom_factory, checkpointer=InMemorySaver())
    assert r["decision"]["decision"] == "SILENT" and r["decision"]["rule"] == "DUPLICATE"
    assert r["archived"] and not (ws / "inbox" / "e05.md").exists()
    row = lines(ws, "logs/decisions.jsonl")[-1]
    assert row["event"] == "inbox/e05.md" and row["by"] == "gate"
    assert [e["path"] for e in row["evidence"]] == ["inbox/e05.md", "logs/seen.jsonl"]
    assert check(ws) == []


def test_closed_job_is_blocked_before_calling_agent(ws):
    """CPA-84: 이미 지원했거나 마감된 공고(check_duplicate CLOSED)는 에이전트 없이 SILENT·CLOSED(by=gate)로 끝내고 보관한다."""
    session.save_event("e20", {"kind": "job", "received": "2026-12-14", "company": "누리랩",
                               "title": "[누리랩] 백엔드 개발자"}, "누리랩 백엔드 공고\n", workspace=ws)
    r = replay.handle_event("e20", "2026-12-14", workspace=ws, agent_factory=_boom_factory, checkpointer=InMemorySaver())
    assert (r["decision"]["decision"], r["decision"]["rule"]) == ("SILENT", "CLOSED")
    assert r["archived"] == "logs/processed/e20.md" and not (ws / "inbox" / "e20.md").exists()
    row = lines(ws, "logs/decisions.jsonl")[-1]
    assert row["by"] == "gate" and "companies/nuri-lab/applications/backend.md" in [e["path"] for e in row["evidence"]]
    assert lines(ws, "logs/seen.jsonl")[-1]["event"] == "inbox/e20.md"
    assert check(ws) == []


def test_closed_job_in_session_stays_in_inbox_and_marks_seen(ws):
    """CPA-84: 화면 경로(start_event)도 같은 판정. 이벤트는 inbox 에 두고, 같은 원문 재수신을 위해 해시를 남긴다."""
    session.save_event("e21", {"kind": "job", "received": "2026-12-14", "company": "누리랩",
                               "title": "[누리랩] 백엔드 개발자"}, "누리랩 백엔드 공고 2\n", workspace=ws)
    r = session.start_event("e21", workspace=ws, agent_factory=_boom_factory, checkpointer=InMemorySaver())
    assert r["by"] == "gate" and r["decision"]["rule"] == "CLOSED" and (ws / "inbox" / "e21.md").exists()
    assert lines(ws, "logs/seen.jsonl")[-1]["event"] == "inbox/e21.md"


def test_cli_reads_env_file_without_printing(ws, tmp_path, monkeypatch, capsys):
    """D-7: --env 파일을 읽는다 (값은 출력하지 않음)."""
    env = tmp_path / "x.env"
    env.write_text("CPA72_TEST_VALUE=secret-value\n", encoding="utf-8")
    monkeypatch.delenv("CPA72_TEST_VALUE", raising=False)
    put(ws, "e02", "silent\n")
    orig = replay.handle_event
    monkeypatch.setattr(replay, "handle_event", lambda eid, today, **k: orig(
        eid, today, agent_factory=fake_factory, checkpointer=InMemorySaver(), **k))
    replay.main(["--workspace", str(ws), "--today", "2026-12-14", "--env", str(env)])
    import os
    assert os.environ.get("CPA72_TEST_VALUE") == "secret-value"
    assert "secret-value" not in capsys.readouterr().out


# ---------- CPA-58 재시도 정책 ----------

def _api_error_factory(status: int):
    """모델 API 가 status 오류를 내는 가짜 에이전트. 세션 쪽에서 감싼 것처럼 RuntimeError 로 한 번 감싼다."""
    import anthropic
    import httpx

    def factory(workspace, checkpointer):
        class Boom:
            def invoke(self, *a, **k):
                resp = httpx.Response(status, request=httpx.Request("POST", "https://api.example/v1/messages"))
                err = anthropic.APIStatusError("api 오류", response=resp, body=None)
                raise RuntimeError("에이전트 실행 실패") from err

            def get_state(self, cfg):
                raise RuntimeError("상태 없음")
        return Boom()
    return factory


def test_permanent_model_error_is_not_revisited_and_needs_attention(ws, capsys, monkeypatch):
    """413(요청이 너무 큼)은 다음날 다시 해도 같으니 재검토하지 않고 '확인 필요'로 남긴다."""
    put(ws, "e02", "회신 부탁드립니다.\n")
    r = replay.handle_event("e02", "2026-12-14", workspace=ws, agent_factory=_api_error_factory(413),
                            checkpointer=InMemorySaver())
    assert r["status"] == "error" and r["decision"]["decision"] == "DEFER" and r["decision"]["revisit_at"] is None
    row = lines(ws, "logs/decisions.jsonl")[-1]
    assert row["needs_human"] is True and row["by"] == "gate"
    assert replay.pending_events(ws, "2026-12-30") == []
    assert replay.needs_attention(ws) == ["e02"]
    # CLI 도 알려 준다
    monkeypatch.setattr(replay, "replay_inbox", lambda *a, **k: [])
    replay.main(["--workspace", str(ws), "--today", "2026-12-15"])
    assert "확인 필요(자동으로 더 보지 않음): e02" in capsys.readouterr().out


def test_global_or_transient_model_error_is_revisited_next_day(ws):
    """400(지출 한도·설정 불일치)·401(키 문제)·529(과부하)는 전역·일시 원인이 많으니 다음날 다시 본다 (고치면 저절로 풀림)."""
    put(ws, "e02", "하나\n")
    put(ws, "e03", "둘\n")
    put(ws, "e04", "셋\n")
    for eid, status in (("e02", 400), ("e03", 401), ("e04", 529)):
        replay.handle_event(eid, "2026-12-14", workspace=ws, agent_factory=_api_error_factory(status),
                            checkpointer=InMemorySaver())
    assert all(not x.get("needs_human") for x in lines(ws, "logs/decisions.jsonl"))
    assert replay.pending_events(ws, "2026-12-15") == ["e02", "e03", "e04"] and replay.needs_attention(ws) == []


def test_exhausted_revisits_need_attention_and_new_decision_clears_it(ws, kw):
    """재검토 상한을 다 쓴 DEFER 는 '확인 필요'. 사람이 다시 판단해 DEFER 가 아니게 되면 목록에서 빠진다."""
    put(ws, "e06", "defer 이번 주 꽉 참\n")
    for day in ("2026-12-14", "2026-12-21", "2026-12-28"):
        replay.replay_inbox(ws, day, **kw)
    assert replay.revisit_due(ws, "2027-01-31") == [] and replay.needs_attention(ws) == ["e06"]
    session._log(ws, {"kind": "decision", "ts": "2027-01-02T10:00:00", "event": "inbox/e06.md", "by": "agent",
                      "decision": "SILENT", "rule": "NO_CHANGE", "revisit_at": None})
    assert replay.needs_attention(ws) == []
