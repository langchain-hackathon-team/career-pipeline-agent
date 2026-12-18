"""일정 충돌 검사·가용 시간 계산 (CPA-51). 핵심 데모: 코어웍스 과제 12/15~19 진행 중, 누리랩 면접 제안 12/18 14:00."""
import json
from datetime import date

import pytest
from langchain_core.messages import AIMessage

from test_subagents import call, main_agent, scripted, task_results, with_models, ws  # noqa: F401 (ws는 픽스처)
from agent.subagents import build_subagents, reports
from agent.subagents import tools as sub_tools
from rules import schedule

TODAY = date(2026, 12, 16)
DEMO_WEEK = """---
week_start: 2026-12-14
items:
  - {date: 2026-12-15, end_date: 2026-12-19, kind: test, company: core-works, title: 코어웍스 과제 수행}
  - {date: 2026-12-16, kind: prep, company: nuri-lab, title: 누리랩 1차 면접 준비}
---
"""
MAIL = """---
kind: mail
received: 2026-12-16
company: 누리랩
sender: hr@nuri-lab.example
subject: "[누리랩] 2차 면접 일정 안내"
---
2차 면접을 12월 18일(금) 14:00에 진행하고자 합니다. 가능 여부를 회신 부탁드립니다.
"""


@pytest.fixture
def demo(ws, monkeypatch):
    monkeypatch.setenv("CPA_WORKSPACE", str(ws))
    (ws / "calendar" / "2026-W51.md").write_text(DEMO_WEEK, encoding="utf-8")
    (ws / "inbox" / "m01.md").write_text(MAIL, encoding="utf-8")
    return ws


# ---- 계산 ----

def test_demo_conflict_with_other_company_test_period(demo):
    r = schedule.check(date(2026, 12, 18), "14:00", None, TODAY, exclude_company="nuri-lab")
    assert r.conflict and r.conflicts[0].company == "core-works" and r.conflicts[0].period_end == date(2026, 12, 19)
    # 12/16~19 중 평일 3일(12/19 토 휴식) × 4시간 = 12시간, 면접 수락 시 1시간 + 이동 2시간을 뺀 9시간
    assert (r.prep_hours_before, r.prep_hours_after) == (12.0, 9.0)
    assert "calendar/2026-W51.md" in r.evidence and "my/goal.md" in r.evidence


def test_candidates_start_after_period_and_skip_rest_days(demo):
    r = schedule.check(date(2026, 12, 18), "14:00", "15:00", TODAY, exclude_company="nuri-lab")
    days = {c.date for c in r.candidates}
    assert min(days) == date(2026, 12, 21)             # 과제 끝(토) 다음 영업일, W52 파일은 없어도 됨
    assert all(d.weekday() < 5 for d in days)
    assert all(c.start not in ("12:00",) for c in r.candidates)  # 점심 제외
    assert len(r.candidates) == 10
    assert schedule.validate_slots(r.candidates[:3], 60, TODAY, "nuri-lab") == []


def test_holiday_is_skipped(demo):
    goal_entries = lambda a, b: schedule.entries_between(a, b)  # noqa: E731
    from wsformat.load import load_goal
    c = schedule.candidate_starts(date(2026, 12, 24), 60, load_goal(demo), goal_entries, n=8)
    assert date(2026, 12, 25) not in {s.date for s in c}


def test_no_conflict_outside_period(demo):
    r = schedule.check(date(2026, 12, 22), "14:00", "15:00", TODAY, exclude_company="nuri-lab")
    assert not r.conflict and r.candidates == []


def test_timed_overlap_and_untimed_interview(demo):
    (demo / "calendar" / "2026-W52.md").write_text(
        "---\nweek_start: 2026-12-21\nitems:\n"
        "  - {date: 2026-12-22, start: '14:30', end: '15:30', kind: interview, company: bada-soft, title: 면접}\n"
        "  - {date: 2026-12-23, kind: interview, company: bada-soft, title: 시각 미정 면접}\n---\n", encoding="utf-8")
    assert schedule.check(date(2026, 12, 22), "14:00", "15:00", TODAY).conflict
    assert not schedule.check(date(2026, 12, 22), "15:30", "16:30", TODAY).conflict
    assert schedule.check(date(2026, 12, 23), "10:00", "11:00", TODAY).conflict      # 시각 없는 면접은 종일


def test_validate_slots_rejects_bad_candidates(demo):
    S = schedule.Slot
    problems = schedule.validate_slots(
        [S(date(2026, 12, 18), "14:00", "15:00"), S(date(2026, 12, 19), "10:00", "11:00"),
         S(date(2026, 12, 21), "17:30", "18:30"), S(date(2026, 12, 21), "10:00", "10:30")], 60, TODAY, "nuri-lab")
    text = " ".join(problems)
    for expect in ("2~3개", "충돌", "쉬는 날", "밖", "길이"):
        assert expect in text, problems


# ---- 도구 ----

def test_tool_masks_other_company(demo):
    content, result = sub_tools.schedule_check("/inbox/m01.md", "2026-12-18", "14:00", "", "2026-12-16")
    text = json.dumps(content, ensure_ascii=False)
    assert content["conflict"] and content["candidates"]
    assert "코어웍스" not in text and "core-works" not in text and "과제 수행" not in text
    assert result.conflicts[0].company == "core-works"   # 근거용 artifact에는 남는다


def test_tool_input_error(demo):
    content, result = sub_tools.schedule_check("/inbox/none.md", "2026-12-18", "14:00", "", "2026-12-16")
    assert result is None and content["error"].startswith("입력 오류")


# ---- writer 연결 ----

def _draft(slots, body_path="/drafts/m01/reply.md", recipient=""):
    return {"status": "OK", "reason": "", "evidence": [{"path": "inbox/m01.md", "excerpt": "12/18 14:00 제안"}],
            "draft_paths": [body_path], "mapping": [], "recipient": recipient, "slots": slots, "notify_only": False}


def _slot(d, s, e, why="과제 제출 후 준비 여유"):
    return {"date": d, "start": s, "end": e, "why": why}


def _run(ws, body, draft, check_args=None):
    args = check_args or {"event_path": "/inbox/m01.md", "date": "2026-12-18", "start": "14:00", "end": "", "today": "2026-12-16"}
    wr = scripted(call("check_schedule", args, "w0"),
                  call("write_file", {"file_path": "/drafts/m01/reply.md", "content": body}, "w1"),
                  call("DraftReport", draft, "w2"))
    main = scripted(call("task", {"subagent_type": "writer", "description": "m01 회신"}, "m1"), AIMessage(content="끝"))
    result = main_agent(ws, with_models(build_subagents(), {"writer": wr}), main).invoke(
        {"messages": [{"role": "user", "content": "m01"}]})
    out = reports.DraftReport.model_validate_json(task_results(result)[0].content)
    return out, (ws / "drafts" / "m01" / "reply.md").read_text(encoding="utf-8")


BODY = "안녕하세요. 제안해 주신 12월 18일 14:00은 기존 일정과 겹쳐 어렵습니다. 아래 일시 중 가능하실까요?\n{{SLOTS}}\n"


def test_writer_schedule_reply_ok(demo):
    out, text = _run(demo, BODY, _draft([_slot("2026-12-21", "14:00", "15:00"), _slot("2026-12-22", "10:00", "11:00")]))
    assert out.status == "OK", out.reason
    assert out.recipient == "hr@nuri-lab.example"           # 코드가 원문 보낸 사람으로 채움
    assert "- 12월 21일(월) 14:00~15:00" in text and "{{SLOTS}}" not in text


def test_writer_invalid_slots_fall_back_to_code(demo):
    out, text = _run(demo, BODY, _draft([_slot("2026-12-19", "14:00", "15:00"), _slot("2026-12-18", "10:00", "11:00")]))
    assert out.status == "OK"
    assert [s.date for s in out.slots] == ["2026-12-21", "2026-12-22", "2026-12-23"]   # 서로 다른 날의 가장 이른 시각
    assert any("다시 고름" in e.excerpt for e in out.evidence)
    assert "12월 21일(월) 10:00~11:00" in text


def test_writer_conflict_without_slots_is_need_info(demo):
    out, _ = _run(demo, "12월 18일 14:00에 참석하겠습니다.\n", _draft([]))
    assert out.status == "NEED_INFO" and "대체 일시" in out.reason


def test_writer_other_company_leak_is_need_info(demo):
    body = BODY.replace("기존 일정과", "코어웍스 과제와")
    out, _ = _run(demo, body, _draft([_slot("2026-12-21", "14:00", "15:00"), _slot("2026-12-22", "10:00", "11:00")]))
    assert out.status == "NEED_INFO" and "코어웍스" in out.reason


def test_writer_stray_time_in_body_is_need_info(demo):
    body = BODY + "또는 12월 22일 16:00도 가능합니다.\n"
    out, _ = _run(demo, body, _draft([_slot("2026-12-21", "14:00", "15:00"), _slot("2026-12-22", "10:00", "11:00")]))
    assert out.status == "NEED_INFO" and "16:00" in out.reason


def test_writer_accepts_when_no_conflict(demo):
    args = {"event_path": "/inbox/m01.md", "date": "2026-12-22", "start": "14:00", "end": "", "today": "2026-12-16"}
    out, _ = _run(demo, "12월 22일 14:00에 참석하겠습니다.\n", _draft([]), check_args=args)
    assert out.status == "OK" and out.slots == []


# ---- 종일 준비 일정 (CPA-71, E13 핵심 데모 형태) ----

E13_WEEK = """---
week_start: 2026-12-14
items:
  - {date: 2026-12-15, kind: test, company: nova-data, title: 노바데이터 과제 수행}
  - {date: 2026-12-16, kind: prep, company: nuri-lab, title: 누리랩 1차 면접 준비}
  - {date: 2026-12-17, kind: interview, company: nuri-lab, title: 누리랩 1차 면접}
  - {date: 2026-12-18, kind: prep, company: nova-data, title: 노바데이터 과제 마무리 (하루 종일)}
  - {date: 2026-12-19, kind: test, company: nova-data, title: 노바데이터 과제 제출 마감 18:00}
---
"""
E13_TODAY = date(2026, 12, 14)


@pytest.fixture
def e13(ws, monkeypatch):
    monkeypatch.setenv("CPA_WORKSPACE", str(ws))
    (ws / "calendar" / "2026-W51.md").write_text(E13_WEEK, encoding="utf-8")
    (ws / "inbox" / "m01.md").write_text(MAIL.replace("누리랩", "코어웍스").replace("nuri-lab", "core-works"),
                                         encoding="utf-8")
    return ws


def test_untimed_prep_day_is_conflict(e13):
    r = schedule.check(date(2026, 12, 18), "14:00", "15:00", E13_TODAY, exclude_company="core-works")
    assert r.conflict and [(c.date, c.kind, c.company) for c in r.conflicts] == [(date(2026, 12, 18), "prep", "nova-data")]
    assert "calendar/2026-W51.md" in r.evidence


def test_e13_candidates_start_after_blocked_days(e13):
    r = schedule.check(date(2026, 12, 18), "14:00", "15:00", E13_TODAY, exclude_company="core-works")
    assert min(c.date for c in r.candidates) == date(2026, 12, 21)   # 15 test·16 prep·17 면접·18 prep, 19 토요일


def test_validate_slots_rejects_prep_day(e13):
    S = schedule.Slot
    problems = schedule.validate_slots([S(date(2026, 12, 16), "14:00", "15:00"), S(date(2026, 12, 21), "14:00", "15:00")],
                                       60, E13_TODAY, "core-works")
    assert len(problems) == 1 and problems[0].startswith("2026-12-16") and "충돌" in problems[0]


def test_own_company_prep_does_not_block(e13):
    assert not schedule.check(date(2026, 12, 16), "14:00", "15:00", E13_TODAY, exclude_company="nuri-lab").conflict
    assert schedule.check(date(2026, 12, 16), "14:00", "15:00", E13_TODAY, exclude_company="core-works").conflict


def _week52(ws, *items):
    body = "".join(f"  - {i}\n" for i in items)
    (ws / "calendar" / "2026-W52.md").write_text(f"---\nweek_start: 2026-12-21\nitems:\n{body}---\n", encoding="utf-8")


def test_timed_prep_blocks_only_its_hours(e13):
    _week52(e13, "{date: 2026-12-22, start: '10:00', end: '12:00', kind: prep, company: bada-soft, title: 준비}")
    assert schedule.check(date(2026, 12, 22), "11:00", "12:00", E13_TODAY).conflict
    assert not schedule.check(date(2026, 12, 22), "14:00", "15:00", E13_TODAY).conflict


@pytest.mark.parametrize("kind", ["document", "other"])
def test_untimed_document_or_other_does_not_block(e13, kind):
    _week52(e13, f"{{date: 2026-12-22, kind: {kind}, company: bada-soft, title: 마감 표시}}")
    assert not schedule.check(date(2026, 12, 22), "14:00", "15:00", E13_TODAY).conflict


def test_period_prep_does_not_block(e13):
    _week52(e13, "{date: 2026-12-21, end_date: 2026-12-24, kind: prep, company: bada-soft, title: 긴 준비 기간}")
    assert not schedule.check(date(2026, 12, 22), "14:00", "15:00", E13_TODAY).conflict


def test_tool_shows_prep_without_company(e13):
    content, result = sub_tools.schedule_check("/inbox/m01.md", "2026-12-18", "14:00", "15:00", "2026-12-14")
    text = json.dumps(content, ensure_ascii=False)
    assert content["conflict"] and "준비" in text
    assert "노바데이터" not in text and "nova-data" not in text and "과제" not in text
    assert result.conflicts[0].company == "nova-data"


def test_writer_prep_day_slot_falls_back(e13):
    args = {"event_path": "/inbox/m01.md", "date": "2026-12-18", "start": "14:00", "end": "15:00", "today": "2026-12-14"}
    out, text = _run(e13, BODY, _draft([_slot("2026-12-16", "14:00", "15:00"), _slot("2026-12-21", "14:00", "15:00")]),
                     check_args=args)
    assert out.status == "OK"
    assert all(s.date >= "2026-12-21" for s in out.slots)
    assert "12월 16일" not in text


# ---- 오전/오후 시각 (CPA-73, E12) ----

from agent.subagents.hooks import times_24h  # noqa: E402


@pytest.mark.parametrize("text, expect", [
    ("2026년 12월 17일(목) 오후 2:00 ~ 3:00", {"14:00", "15:00"}),
    ("오후 12:30", {"12:30"}),
    ("오전 9:00", {"09:00"}),
    ("오전 12:00", {"00:00"}),
    ("14:00~15:00", {"14:00", "15:00"}),
    ("오후 2:00 면접, 10:00 접수", {"14:00", "10:00"}),   # 범위로 이어지지 않으면 오후를 물려받지 않음
    ("오전 11:00-오후 1:00", {"11:00", "13:00"}),
])
def test_times_24h(text, expect):
    assert times_24h(text) == expect


def test_writer_body_with_korean_pm_passes(demo):
    args = {"event_path": "/inbox/m01.md", "date": "2026-12-22", "start": "14:00", "end": "15:00", "today": "2026-12-16"}
    out, _ = _run(demo, "12월 22일 오후 2:00 ~ 3:00 면접에 참석하겠습니다.\n", _draft([]), check_args=args)
    assert out.status == "OK", out.reason


def test_writer_body_with_wrong_pm_time_blocked(demo):
    args = {"event_path": "/inbox/m01.md", "date": "2026-12-22", "start": "14:00", "end": "15:00", "today": "2026-12-16"}
    out, _ = _run(demo, "12월 22일 오후 4:00에 참석하겠습니다.\n", _draft([]), check_args=args)
    assert out.status == "NEED_INFO" and "16:00" in out.reason
