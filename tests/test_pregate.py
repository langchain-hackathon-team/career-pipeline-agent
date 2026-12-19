"""사전 판정 2단계 (CPA-110): intake 1회 → gate() → 막히면 메인 에이전트 없이 끝낸다. 모델 없이 가짜 intake로 검증한다."""
from datetime import date
from pathlib import Path

import pytest

from agent import pregate, replay, scenarios, session
from agent.subagents.reports import GateReport
from rules.schemas import GateResult

SC = Path(__file__).resolve().parent / "scenarios"
T = date(2026, 12, 14)
FACTS = {   # intake 가 원문에서 뽑았을 값 (E02: 서류 마감 2027-01-18, 약 8주 / E06: 서류 마감 2026-12-30)
    "E01": {"company_slug": "", "company_type": "startup", "deadline": "2026-12-31", "process_weeks": 4},
    "E02": {"company_slug": "", "company_type": "large", "deadline": "2027-01-18", "process_weeks": 8},
    "E04": {"company_slug": "hanbit-pay", "company_type": "unknown", "deadline": "", "process_weeks": None},
    "E06": {"company_slug": "", "company_type": "startup", "deadline": "2026-12-30", "process_weeks": 4},
}


def _ws(tmp_path, sid):
    ws = scenarios.prepare(SC / sid, tmp_path)
    eid = next((ws / "inbox").glob("*.md")).stem
    return ws, eid


def _reader(sid, calls):
    def read(rel, workspace, today):
        calls.append(rel)
        return {"status": "OK", "kind": "job", "event_path": f"/{rel}", "job_id": "", "summary": sid,
                "evidence": [], **FACTS[sid]}, {"llm_calls": 2, "input_tokens": 3000, "output_tokens": 300}
    return read


def _no_agent(workspace, checkpointer):
    raise AssertionError("막힌 이벤트에서 메인 에이전트를 부르면 안 됩니다")


@pytest.mark.parametrize("sid, decision, rule, revisit", [
    ("E02", "SILENT", "TIMELINE", None),
    ("E04", "SILENT", "COOLDOWN", None),
    ("E06", "DEFER", "CAPACITY", "2026-12-21"),
])
def test_blocked_event_ends_without_main_agent(tmp_path, sid, decision, rule, revisit):
    ws, eid = _ws(tmp_path, sid)
    calls = []
    res = session.start_event(eid, workspace=ws, today=T, agent_factory=_no_agent, facts_reader=_reader(sid, calls))
    assert calls == [f"inbox/{eid}.md"]   # intake 1회
    d = res["decision"]
    assert res["by"] == "gate" and (d["decision"], d["rule"], d["revisit_at"]) == (decision, rule, revisit)
    assert d["evidence"] and d["reason"] in d["summary"]   # 근거 경로와 계산값(사유)을 그대로
    row = session.read_decisions(ws, "decision")[-1]
    assert row["by"] == "gate" and row["rule"] == rule and row["event"] == f"inbox/{eid}.md"


def test_passing_event_goes_to_main_agent(tmp_path):
    ws, eid = _ws(tmp_path, "E01")
    called = []

    def agent(workspace, checkpointer):
        called.append(True)
        raise RuntimeError("메인 에이전트 호출됨")

    with pytest.raises(RuntimeError, match="메인 에이전트 호출됨"):
        session.start_event(eid, workspace=ws, today=T, agent_factory=agent, facts_reader=_reader("E01", []))
    assert called and session.read_decisions(ws, "decision") == []


def test_intake_failure_or_need_info_falls_back_to_main(tmp_path):
    ws, eid = _ws(tmp_path, "E04")
    for reader in (lambda r, w, t: (_ for _ in ()).throw(RuntimeError("모델 오류")),
                   lambda r, w, t: ({"status": "NEED_INFO", "reason": "회사 불명"}, {})):
        with pytest.raises(AssertionError, match="메인 에이전트"):
            session.start_event(eid, workspace=ws, today=T, agent_factory=_no_agent, facts_reader=reader)


def test_fake_factory_does_not_run_real_intake(tmp_path, monkeypatch):
    """facts_reader 를 안 주면 기본 에이전트일 때만 실제 intake 를 쓴다(테스트의 가짜 팩토리는 모델을 부르지 않음)."""
    monkeypatch.setattr(pregate, "make_reader", lambda config=None: pytest.fail("실제 intake 를 만들면 안 됩니다"))
    assert session._facts_reader(None, _no_agent) is None
    assert session._facts_reader(False, session.default_agent_factory) is None


def test_decide_follows_agents_md_table():
    def rep(rule, reason, blocked=True, status="OK"):
        return GateReport(status=status, blocked=blocked, rule=rule if blocked else None,
                          checks=[GateResult(blocked=blocked, rule=rule, reason=reason)])
    assert pregate.decide(rep("COOLDOWN", "2027-01-05까지 재지원 제한, 재검토 2027-01-05, 예상 종료 2027-02-16"))["decision"] == "DEFER"
    assert pregate.decide(rep("COOLDOWN", "2027-04-20까지 재지원 제한(6개월)"))["decision"] == "SILENT"
    assert pregate.decide(rep("USER_REJECTED", "이미 거절한 공고"))["decision"] == "SILENT"
    assert pregate.decide(rep("TIMELINE", "통과", blocked=False)) is None
    assert pregate.decide(GateReport(status="NEED_INFO", reason="x", blocked=False)) is None


def test_replay_archives_gate_silent_and_writes_run_record(tmp_path):
    ws, eid = _ws(tmp_path, "E02")
    res = replay.handle_event(eid, "2026-12-14", workspace=ws, agent_factory=_no_agent,
                              facts_reader=_reader("E02", []), checkpointer=object())
    assert res["by"] == "gate" and res["archived"] and not (ws / "inbox" / f"{eid}.md").exists()
    run = ws / "logs" / "runs" / f"{eid}.json"
    assert run.is_file() and '"intake"' in run.read_text(encoding="utf-8")


def test_replay_keeps_gate_defer_in_inbox(tmp_path):
    ws, eid = _ws(tmp_path, "E06")
    res = replay.handle_event(eid, "2026-12-14", workspace=ws, agent_factory=_no_agent,
                              facts_reader=_reader("E06", []), checkpointer=object())
    assert res["decision"]["decision"] == "DEFER" and res["archived"] is None
    assert (ws / "inbox" / f"{eid}.md").exists()
    assert replay.revisit_due(ws, "2026-12-21") == [eid]
