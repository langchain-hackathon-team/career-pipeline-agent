"""승인 카드의 "이렇게 판단했어요" 줄 (H3): 서브에이전트 보고서에 이미 있는 값만 코드가 옮긴다."""
import json

from langchain_core.messages import AIMessage, ToolMessage

from agent import session


def _task(report: dict, i: int) -> ToolMessage:
    return ToolMessage(content=json.dumps(report, ensure_ascii=False), name="task", tool_call_id=f"t{i}")


def _state(*reports: dict) -> dict:
    return {"messages": [AIMessage(content="")] + [_task(r, i) for i, r in enumerate(reports)]}


GATE = {"status": "OK", "blocked": False, "rule": None, "evidence": [], "skipped": [], "checks": [
    {"blocked": False, "rule": "DUPLICATE", "reason": "새 원문"},
    {"blocked": False, "rule": "TIMELINE", "reason": "마감 12/30 + 전형 4주 → 예상 종료 2027-01-27, 구직 마감 2027-02-28 안"},
    {"blocked": False, "rule": "CAPACITY", "reason": "2026-12-14~2026-12-20 주 1/3"}]}
FIT = {"status": "OK", "job_path": "/companies/a/jobs/b.md", "score": 72, "items": [{"id": "R1"}],
       "missing": ["Kubernetes", "Go", "AWS", "Kafka"], "evidence": []}
STRATEGY = {"status": "OK", "verdict": "ok", "pace_verdict": "relaxed", "advice": "지금 페이스면 여유가 있어요.", "evidence": []}
DRAFT = {"status": "OK", "draft_paths": ["/drafts/e13/reply.md"], "evidence": [], "slots": [
    {"date": "2026-12-21", "start": "14:00", "end": "15:00", "why": "과제 마감 뒤 첫 평일"}]}


def test_lines_from_each_report_in_order():
    lines = session.card_reasons(_state(GATE, FIT, STRATEGY, DRAFT))
    assert lines == [
        "전형 기간: 마감 12/30 + 전형 4주 → 예상 종료 2027-01-27, 구직 마감 2027-02-28 안",
        "이번 주 여력: 2026-12-14~2026-12-20 주 1/3",
        "적합도 72점 · 부족: Kubernetes, Go, AWS",   # 부족 역량은 앞 3개만
        "지원 페이스: 지금 페이스면 여유가 있어요.",
        "대체 일시: 2026-12-21 14:00–15:00 (과제 마감 뒤 첫 평일)",
    ]


def test_slots_and_limits():
    assert session.card_reasons(_state(DRAFT)) == ["대체 일시: 2026-12-21 14:00–15:00 (과제 마감 뒤 첫 평일)"]
    many = {**DRAFT, "slots": DRAFT["slots"]}
    assert len(session.card_reasons(_state(GATE, FIT, STRATEGY, many, {**FIT, "score": 50}))) == session.CARD_REASONS_MAX


def test_no_reports_or_probability_text():
    assert session.card_reasons(None) == [] and session.card_reasons({"messages": []}) == []
    assert session.card_reasons(_state({**STRATEGY, "advice": "합격 가능성 80%"})) == []   # 확률 표현은 싣지 않음 (CPA-39)
    bad = {"messages": [ToolMessage(content="검사 완료", name="task", tool_call_id="x")]}
    assert session.card_reasons(bad) == []


def test_card_slots_takes_writer_slots_and_intake_company():
    from langchain_core.messages import ToolMessage
    from agent.session import card_slots

    msgs = [ToolMessage(content=json.dumps({"status": "OK", "company_slug": "core-works", "kind": "mail_schedule"}),
                        name="task", tool_call_id="1"),
            ToolMessage(content=json.dumps({"status": "OK", "draft_paths": ["/drafts/e13/reply.md"],
                                            "slots": [{"date": "2026-12-22", "start": "10:00", "end": "11:00",
                                                       "why": "빈 시간"}]}), name="task", tool_call_id="2")]
    assert card_slots({"messages": msgs}) == {"slots": [{"date": "2026-12-22", "start": "10:00", "end": "11:00"}],
                                              "company": "core-works"}
    assert card_slots({"messages": msgs[:1]}) is None
