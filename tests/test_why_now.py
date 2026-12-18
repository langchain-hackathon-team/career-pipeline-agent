"""CPA-97: 공고 ACT·FIT reason 앞에 '왜 지금인가' 한 문장을 코드가 붙인다 (S1-4).

평가 시나리오 S1(기준일 2026-12-16)의 s1-3(이노바랩스, 마감 2026-12-23)을 쓴다.
"""
import json
import shutil
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent import session
from agent.subagents.tools import gate
from rules.checks import check_timeline, why_now

ROOT = Path(__file__).resolve().parents[1]
S1 = ROOT / "eval" / "scenarios" / "S1"
TODAY = "2026-12-16"


@pytest.fixture
def s1(tmp_path):
    ws = tmp_path / "workspace"
    shutil.copytree(ROOT / "workspace", ws)
    shutil.copytree(S1 / "overlay", ws, dirs_exist_ok=True)
    for f in (S1 / "inbox").glob("*.md"):
        shutil.copy(f, ws / "inbox" / f.name)
    return ws


def test_sentence_copies_check_timeline_values():
    reason = "예상 종료 2027-02-03(전형 6주), 구직 마감 2027-02-28 안(여유 3.6주)"
    assert why_now(reason) == "상시 채용, 전형 6주 → 예상 종료 2/3, 목표일 2/28까지 여유 25일"


def test_sentence_uses_posting_deadline(s1):
    g = check_timeline("", TODAY, deadline="2026-12-23", process_weeks=4, workspace=s1)
    assert not g.blocked
    line = why_now(g.reason, "inbox/s1-3.md", workspace=s1)
    assert line.startswith("마감 12/23, 전형 4주 → 예상 종료 1/20, 목표일 ")
    assert line.endswith("일") and "여유" in line


@pytest.mark.parametrize("reason", ["", "예상 종료 2027-03-15(전형 12주), 구직 마감 2027-02-28 초과",
                                    "서류 마감 2026-12-01 지남"])
def test_no_sentence_unless_timeline_passed(reason):
    assert why_now(reason) is None


def _state(gate_report: dict, decision: dict) -> dict:
    return {"messages": [HumanMessage("이벤트"),
                         AIMessage("", tool_calls=[{"name": "task", "args": {"subagent_type": "gatekeeper"}, "id": "g1"}]),
                         ToolMessage(json.dumps(gate_report, ensure_ascii=False), tool_call_id="g1", name="task")],
            "structured_response": decision}


def _decision(**kw):
    return {"decision": "ACT", "rule": "FIT", "reason": "요건 4개 중 3개가 맞아 지원을 권해요", "summary": "s",
            "evidence": [], "draft_paths": [], "revisit_at": None, **kw}


def test_session_prepends_sentence_to_fit(s1):
    rep = gate("inbox/s1-3.md", "", "", TODAY, deadline="2026-12-23", process_weeks=4, company_type="foreign",
               workspace=s1).model_dump(mode="json")
    pend = {"event": "inbox/s1-3.md"}
    out = session._with_why_now(_decision(), _state(rep, _decision()), pend, s1)
    assert out["reason"].startswith("마감 12/23, 전형 4주 → 예상 종료 1/20")
    assert out["reason"].endswith("요건 4개 중 3개가 맞아 지원을 권해요")
    again = session._with_why_now(out, _state(rep, out), pend, s1)      # 두 번 붙이지 않는다
    assert again["reason"] == out["reason"]


@pytest.mark.parametrize("d", [_decision(rule="SCHEDULE_CONFLICT"), _decision(decision="SILENT", rule="TIMELINE"),
                               _decision(rule="STRATEGY_SHIFT")])
def test_session_leaves_other_decisions(s1, d):
    rep = gate("inbox/s1-3.md", "", "", TODAY, deadline="2026-12-23", process_weeks=4, company_type="foreign",
               workspace=s1).model_dump(mode="json")
    assert session._with_why_now(d, _state(rep, d), {"event": "inbox/s1-3.md"}, s1) == d


def test_session_without_gatekeeper_report_is_unchanged(s1):
    d = _decision()
    assert session._with_why_now(d, {"messages": [HumanMessage("x")]}, {"event": "inbox/s1-3.md"}, s1) == d
