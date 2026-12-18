"""팀 공통 형식 (CPA-1 Decision, CPA-4 판단 로그 한 줄)."""
import json

import pytest
from pydantic import ValidationError

from rules.schemas import ApprovalLog, Decision, DecisionLog

EV = [{"path": "inbox/e07.md", "excerpt": "서류 전형에 합격하셨음"}]


def test_act_needs_act_rule():
    Decision(decision="ACT", rule="FIT", reason="면접 참석 회신 초안을 준비했어요", summary="...", evidence=EV)
    for bad in (None, "CAPACITY"):
        with pytest.raises(ValidationError):
            Decision(decision="ACT", rule=bad, summary="...", evidence=EV)


def test_rule_always_required():
    Decision(decision="DEFER", rule="INSUFFICIENT_EVIDENCE", reason="면접 일시가 정해지면 다시 볼게요", summary="...", evidence=EV)
    Decision(decision="SILENT", rule="USER_REJECTED", summary="...", evidence=EV)
    Decision(decision="SILENT", rule="NO_CHANGE", summary="...", evidence=EV)
    for dec in ("DEFER", "SILENT"):
        with pytest.raises(ValidationError):
            Decision(decision=dec, rule=None, summary="...", evidence=EV)


def test_reason_has_no_length_limit():
    """CPA-97: 공고 ACT·FIT reason 앞에 코드가 '왜 지금인가' 문장을 붙이므로 길이 제한을 두지 않는다."""
    d = Decision(decision="SILENT", rule="DUPLICATE", reason="가" * 200, summary="...", evidence=EV)
    assert len(d.reason) == 200


def test_log_lines_roundtrip():
    d = DecisionLog(ts="2026-12-16T19:02:11", event="inbox/e06.md", thread_id="e06-1a2b3c4d", trace_id=None,
                    decision="DEFER", rule="CAPACITY", reason="이번 주 3/3이라 12/21(월)에 다시 볼게요",
                    summary="calendar/2026-W51.md 부하 3건", evidence=[{"path": "calendar/2026-W51.md", "excerpt": "3건"}],
                    revisit_at="2026-12-21", by="gate")
    line = json.loads(d.model_dump_json())
    assert line["kind"] == "decision" and DecisionLog(**line) == d
    a = ApprovalLog(ts="2026-12-16T19:05:00", event="inbox/e07.md", action="send_reply",
                    args={"to": "recruit@core-works.example"}, choice="reject", result="rejected", message="직접 쓸게요")
    assert ApprovalLog(**json.loads(a.model_dump_json())) == a
