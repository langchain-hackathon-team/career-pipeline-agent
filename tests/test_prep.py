"""준비 블록 제안 (CPA-78): 빈 구간 계산·검증(rules.schedule), writer 훅(PrepGuard), executor 재검증, 채점기 대조.

평가 시나리오 S1·S2·S5의 workspace(evals.dataset.prepare)를 그대로 쓴다. 모델은 정해진 응답을 내는 가짜 모델이다.
"""
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver

from test_subagents import call, main_agent, scripted, task_results, with_models
from agent import executor
from agent.build import build_agent
from agent.subagents import build_subagents, reports
from agent.subagents import tools as sub_tools
from evals import code_checks, dataset
from evals.record import _run_step
from rules import schedule
from rules.schemas import Decision
from wsformat.load import load_goal, read_frontmatter

D = date.fromisoformat
S = schedule.Slot


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("CALENDAR_SYNC", "")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")


def _ws(tmp_path, sid, *events):
    ws = dataset.prepare(sid, tmp_path / "workspace")
    for e in events:
        dataset.deliver(sid, e, ws)
    return ws


@pytest.fixture
def s1(tmp_path):
    return _ws(tmp_path, "S1", "s1-2", "s1-3")


@pytest.fixture
def s2(tmp_path):
    return _ws(tmp_path, "S2", "s2-1")


@pytest.fixture
def s5(tmp_path):
    return _ws(tmp_path, "S5", "s5-5")


def _blocks(plan):
    return [(str(b.date), b.start, b.end) for b in plan.blocks]


def _add_week(ws, name, week_start, *items):
    body = "".join(f"  - {i}\n" for i in items)
    (ws / "calendar" / name).write_text(f"---\nweek_start: {week_start}\nitems:\n{body}---\n", encoding="utf-8")


# ---------- rules: 빈 구간과 코드가 고르는 블록 ----------

def test_s1_six_hours_two_days_from_ten(s1):
    plan = schedule.prep_plan(D("2026-12-16"), D("2026-12-23"), hours=6, workspace=s1)
    assert _blocks(plan) == [("2026-12-17", "10:00", "13:00"), ("2026-12-18", "10:00", "13:00")]
    assert plan.shortage == 0 and plan.evidence == ["calendar/2026-W51.md", "my/goal.md"]
    first = plan.days[0]
    assert first.ranges() == [("08:00", "15:00"), ("16:00", "22:00")] and first.cap == 4   # 15~16시 개인 일정만 빠짐
    assert max(d.date for d in plan.days) == D("2026-12-22")                               # 마감 시각을 모르면 마감 당일은 쓰지 않는다


def test_s2_revisit_skips_weekend_and_holiday(s2):
    plan = schedule.prep_plan(D("2026-12-21"), D("2026-12-30"), hours=5, workspace=s2)
    assert _blocks(plan) == [("2026-12-22", "10:00", "13:00"), ("2026-12-23", "10:00", "12:00")]
    assert [str(d.date) for d in plan.days] == ["2026-12-22", "2026-12-23", "2026-12-24", "2026-12-28", "2026-12-29"]


def test_s5_displaced_prep_moves_before_new_interview(s5):
    plan = schedule.prep_plan(D("2026-12-16"), D("2026-12-17"), "11:00", company="evernode", move=True, workspace=s5)
    assert [(str(e.item.date), e.item.start, e.item.end) for e in plan.displaced] == [("2026-12-17", "10:00", "13:00")]
    # 10시 이후로는 1시간뿐이라 08~10시를 쓴다. 면접 시작(11:00) 전에 끝난다
    assert plan.hours == 3 and _blocks(plan) == [("2026-12-17", "08:00", "11:00")]


def test_prep_that_ends_before_interview_is_not_displaced(s5):
    plan = schedule.prep_plan(D("2026-12-16"), D("2026-12-17"), "13:00", company="evernode", move=True, workspace=s5)
    assert plan.displaced == [] and plan.hours == 0 and plan.blocks == []


def test_early_hours_only_when_short(s1):
    # 12/17에 10~12시만 비고 08~10시도 비어 있어도, 10시 이후로 다 채울 수 있으면 08~10시는 쓰지 않는다
    _add_week(s1, "2026-W51.md", "2026-12-14",
              "{date: 2026-12-17, start: '12:00', end: '22:00', kind: other, title: 개인 일정}")
    plan = schedule.prep_plan(D("2026-12-16"), D("2026-12-23"), hours=3, workspace=s1)
    assert _blocks(plan) == [("2026-12-17", "10:00", "12:00"), ("2026-12-18", "10:00", "11:00")]


def test_shortage_returns_no_blocks(s1):
    # S1 P2: 오늘 18:00 마감, 8시간 필요 → 내일부터 쓸 날이 없다
    plan = schedule.prep_plan(D("2026-12-16"), D("2026-12-16"), "18:00", hours=8, workspace=s1)
    assert plan.blocks == [] and plan.shortage == 8
    # 하루 한도 4시간 × 이틀로는 9시간을 못 채운다. 일부만 잡지 않는다
    plan = schedule.prep_plan(D("2026-12-16"), D("2026-12-19"), hours=9, workspace=s1)
    assert plan.blocks == [] and plan.shortage == 1


def test_block_grows_to_daily_cap_only_when_short(s1):
    plan = schedule.prep_plan(D("2026-12-16"), D("2026-12-19"), hours=8, workspace=s1)
    assert _blocks(plan) == [("2026-12-17", "10:00", "14:00"), ("2026-12-18", "10:00", "14:00")]


def test_untimed_prep_blocks_day_and_timed_prep_only_its_hours(s2):
    # CPA-71: 시각 없는 준비는 그날 종일, 시각 있는 준비는 그 시간만 막고 하루 한도를 줄인다
    _add_week(s2, "2026-W52.md", "2026-12-21",
              "{date: 2026-12-22, kind: prep, company: bridge-logic, title: 과제 마무리 (하루 종일)}",
              "{date: 2026-12-23, start: '10:00', end: '12:00', kind: prep, company: bridge-logic, title: 과제}")
    plan = schedule.prep_plan(D("2026-12-21"), D("2026-12-30"), hours=5, workspace=s2)
    days = {str(d.date): d for d in plan.days}
    assert "2026-12-22" not in days
    assert days["2026-12-23"].ranges() == [("08:00", "10:00"), ("12:00", "22:00")] and days["2026-12-23"].cap == 2
    assert _blocks(plan) == [("2026-12-23", "12:00", "14:00"), ("2026-12-24", "10:00", "13:00")]


def test_one_block_per_company_per_day(s5):
    # 같은 회사 준비가 이미 있는 날은 쓰지 않는다(executor가 같은 날 같은 회사 같은 종류를 거부)
    _add_week(s5, "2026-W52.md", "2026-12-21",
              "{date: 2026-12-21, start: '19:00', end: '20:00', kind: prep, company: evernode, title: 준비}")
    goal = load_goal(s5)
    entries = schedule.entries_between(D("2026-12-18"), D("2026-12-23"), s5)
    days = schedule.prep_days(D("2026-12-18"), D("2026-12-23"), "", goal, entries, company="evernode")
    assert [str(d.date) for d in days] == ["2026-12-22"]


# ---------- rules: LLM이 고른 블록 검증 ----------

@pytest.mark.parametrize("blocks, why", [
    ([("2026-12-17", "13:00", "16:00"), ("2026-12-18", "10:00", "13:00")], "겹치거나"),        # 15~16시 개인 일정
    ([("2026-12-19", "10:00", "13:00"), ("2026-12-18", "10:00", "13:00")], "쉬는 날"),         # 토요일
    ([("2026-12-16", "20:00", "22:00"), ("2026-12-17", "10:00", "14:00")], "오늘 이후가 아님"),
    ([("2026-12-17", "10:30", "13:30"), ("2026-12-18", "10:00", "13:00")], "정시"),
    ([("2026-12-17", "08:00", "13:00"), ("2026-12-18", "10:00", "11:00")], "하루 한도"),       # 5시간 > 4시간
    ([("2026-12-23", "10:00", "13:00"), ("2026-12-18", "10:00", "13:00")], "빈 시간이 없는 날"),  # 마감 당일
    ([("2026-12-24", "10:00", "13:00"), ("2026-12-18", "10:00", "13:00")], "마감(면접) 뒤"),
    ([("2026-12-17", "08:00", "10:00"), ("2026-12-17", "10:00", "11:00"), ("2026-12-18", "10:00", "13:00")], "둘 이상"),
    ([("2026-12-17", "10:00", "13:00")], "합계 3시간 ≠ 필요 6시간"),
    ([("2026-12-17", "06:00", "09:00"), ("2026-12-18", "10:00", "13:00")], "준비 시간대"),     # 08시 전
])
def test_validate_prep_rejects(s1, blocks, why):
    plan = schedule.prep_plan(D("2026-12-16"), D("2026-12-23"), hours=6, workspace=s1)
    problems = schedule.validate_prep([S(D(d), a, b) for d, a, b in blocks], plan)
    assert problems and any(why in p for p in problems), problems


def test_validate_prep_counts_existing_prep_in_daily_cap(s2):
    _add_week(s2, "2026-W52.md", "2026-12-21",
              "{date: 2026-12-22, start: '10:00', end: '13:00', kind: prep, company: bridge-logic, title: 과제}")
    plan = schedule.prep_plan(D("2026-12-21"), D("2026-12-30"), hours=5, workspace=s2)
    bad = [S(D("2026-12-22"), "14:00", "16:00"), S(D("2026-12-23"), "10:00", "13:00")]   # 12/22는 3 + 2 = 5시간
    assert any("하루 한도 1시간" in p for p in schedule.validate_prep(bad, plan))
    assert schedule.validate_prep([S(D("2026-12-22"), "14:00", "15:00"), S(D("2026-12-23"), "10:00", "14:00")], plan) == []


def test_validate_prep_accepts_other_valid_choice(s1):
    plan = schedule.prep_plan(D("2026-12-16"), D("2026-12-23"), hours=6, workspace=s1)
    assert schedule.validate_prep([S(D("2026-12-17"), "19:00", "21:00"), S(D("2026-12-21"), "09:00", "13:00")], plan) == []


# ---------- 도구 ----------

def test_tool_for_job_needs_hours_written_in_posting(s1):
    content, plan = sub_tools.prep_slots("/inbox/s1-3.md", 6, "2026-12-23", "", "2026-12-16", workspace=s1)
    assert content["hours"] == 6 and content["shortage_hours"] == 0
    assert content["default_blocks"][0] == {"date": "2026-12-17", "weekday": "목", "start": "10:00", "end": "13:00"}
    assert content["days"][0]["free"] == [{"start": "08:00", "end": "15:00"}, {"start": "16:00", "end": "22:00"}]
    assert plan.blocks
    # 공고에 없는 시간(5시간)으로는 블록을 만들지 않는다
    content, plan = sub_tools.prep_slots("/inbox/s1-3.md", 5, "2026-12-23", "", "2026-12-16", workspace=s1)
    assert plan is None and "적혀 있지 않음" in content["error"]
    content, plan = sub_tools.prep_slots("/inbox/s1-3.md", 6, "12/23", "", "2026-12-16", workspace=s1)
    assert plan is None and content["error"].startswith("입력 오류")


def test_tool_reports_shortage_without_days(s1):
    content, plan = sub_tools.prep_slots("/inbox/s1-2.md", 8, "2026-12-16", "18:00", "2026-12-16", workspace=s1)
    assert content["shortage_hours"] == 8 and content["default_blocks"] == [] and content["days"] == []


def test_tool_output_has_no_other_company(s2):
    # 12/16 기준 캘린더에는 브릿지로직 과제·에버노드 면접이 있다. LLM이 보는 값에는 빈 구간만 있다
    content, plan = sub_tools.prep_slots("/inbox/s2-1.md", 5, "2026-12-30", "", "2026-12-16", workspace=s2)
    text = json.dumps(content, ensure_ascii=False)
    for word in ("브릿지로직", "bridge-logic", "에버노드", "evernode", "과제", "면접"):
        assert word not in text
    assert content["default_blocks"] and str(plan.blocks[0].date) >= "2026-12-21"   # 과제 기간(~12/19)과 주말은 비지 않음


def test_tool_for_mail_ignores_hours_and_finds_displaced(s5):
    content, plan = sub_tools.prep_slots("/inbox/s5-5.md", 9, "2026-12-17", "11:00", "2026-12-16", workspace=s5)
    assert content["hours"] == 3 and content["displaced"] == [
        {"date": "2026-12-17", "weekday": "목", "start": "10:00", "end": "13:00"}]
    assert content["default_blocks"] == [{"date": "2026-12-17", "weekday": "목", "start": "08:00", "end": "11:00"}]
    assert plan.move and plan.company == "evernode"


# ---------- writer 훅 (PrepGuard) ----------

def _job_draft(blocks, eid="s1-3"):
    return {"status": "OK", "reason": "", "evidence": [{"path": f"inbox/{eid}.md", "excerpt": "예상 준비 시간"}],
            "draft_paths": [f"/drafts/{eid}/cover.md"], "mapping": [], "recipient": "", "slots": [], "notify_only": False,
            "prep_blocks": [{"date": d, "start": a, "end": b, "replaces_date": r} for d, a, b, r in blocks]}


def _writer(ws, *steps, eid="s1-3"):
    wr = scripted(*steps)
    main = scripted(call("task", {"subagent_type": "writer", "description": f"{eid} 초안"}, "m1"), AIMessage(content="끝"))
    result = main_agent(ws, with_models(build_subagents(ws), {"writer": wr}), main).invoke(
        {"messages": [{"role": "user", "content": eid}]})
    return reports.DraftReport.model_validate_json(task_results(result)[0].content)


FIND_S1 = call("find_prep_slots", {"event_path": "/inbox/s1-3.md", "hours": 6, "until_date": "2026-12-23",
                                   "until_time": "", "today": "2026-12-16"}, "w0")
COVER = call("write_file", {"file_path": "/drafts/s1-3/cover.md", "content": "자기소개서 초안"}, "w1")


def _got(out):
    return [(b.date, b.start, b.end, b.replaces_date) for b in out.prep_blocks]


def test_writer_valid_choice_is_kept(s1):
    out = _writer(s1, FIND_S1, COVER, call("DraftReport", _job_draft(
        [("2026-12-18", "16:00", "19:00", "2026-12-18"), ("2026-12-17", "19:00", "22:00", "")]), "w2"))
    # 고른 구간은 그대로, 날짜순으로 정렬. LLM이 적은 replaces_date는 버린다(옮길 기존 준비가 없음)
    assert out.status == "OK" and _got(out) == [("2026-12-17", "19:00", "22:00", ""), ("2026-12-18", "16:00", "19:00", "")]
    notes = [e for e in out.evidence if "writer가 고른 준비 블록" in e.excerpt]
    assert {e.path for e in notes} == {"calendar/2026-W51.md", "my/goal.md"}
    assert any(e.path == "inbox/s1-3.md" for e in out.evidence)        # writer가 적은 근거는 그대로


def test_writer_invalid_choice_falls_back_to_code(s1):
    out = _writer(s1, FIND_S1, COVER, call("DraftReport", _job_draft(
        [("2026-12-17", "14:00", "17:00", ""), ("2026-12-20", "10:00", "13:00", "")]), "w2"))   # 15시 충돌, 일요일
    assert _got(out) == [("2026-12-17", "10:00", "13:00", ""), ("2026-12-18", "10:00", "13:00", "")]
    note = next(e.excerpt for e in out.evidence if e.path == "calendar/2026-W51.md")
    assert "코드가 고른 준비 블록" in note and "쉬는 날" in note


def test_writer_empty_choice_gets_code_blocks(s1):
    out = _writer(s1, FIND_S1, COVER, call("DraftReport", _job_draft([]), "w2"))
    assert _got(out) == [("2026-12-17", "10:00", "13:00", ""), ("2026-12-18", "10:00", "13:00", "")]


def test_writer_blocks_without_tool_are_dropped(s1):
    out = _writer(s1, COVER, call("DraftReport", _job_draft([("2026-12-17", "10:00", "13:00", "")]), "w2"))
    assert out.status == "OK" and out.prep_blocks == []


def test_writer_no_blocks_when_posting_has_no_prep_hours(s1):
    # 공고에 없는 준비 시간(4시간)을 넘기면 도구가 오류를 주고, 블록은 나오지 않는다 (E01·E03 카드 수 유지)
    find = call("find_prep_slots", {"event_path": "/inbox/s1-3.md", "hours": 4, "until_date": "2026-12-23",
                                    "until_time": "", "today": "2026-12-16"}, "w0")
    out = _writer(s1, find, COVER, call("DraftReport", _job_draft([("2026-12-17", "10:00", "14:00", "")]), "w2"))
    assert out.status == "OK" and out.prep_blocks == []


def test_writer_no_blocks_when_time_is_short(s1):
    find = call("find_prep_slots", {"event_path": "/inbox/s1-2.md", "hours": 8, "until_date": "2026-12-16",
                                    "until_time": "18:00", "today": "2026-12-16"}, "w0")
    cover = call("write_file", {"file_path": "/drafts/s1-2/cover.md", "content": "초안"}, "w1")
    out = _writer(s1, find, cover, call("DraftReport", _job_draft([("2026-12-16", "14:00", "16:00", "")], "s1-2"), "w2"),
                  eid="s1-2")
    assert out.prep_blocks == []


CHECK_S5 = call("check_schedule", {"event_path": "/inbox/s5-5.md", "date": "2026-12-17", "start": "11:00",
                                   "end": "12:00", "today": "2026-12-16"}, "w0")
REPLY_S5 = call("write_file", {"file_path": "/drafts/s5-5/reply.md",
                               "content": "안녕하세요. 12월 17일 11:00 면접에 참석하겠습니다.\n"}, "w1")


def _mail_draft(blocks=(), eid="s5-5"):
    return {**_job_draft(blocks, eid), "draft_paths": [f"/drafts/{eid}/reply.md"], "recipient": "recruit@evernode.example"}


def test_writer_mail_moves_displaced_prep_even_without_prep_tool(s5):
    # 일정 메일은 check_schedule 결과로 코드가 계산한다. writer가 find_prep_slots를 잊어도 옮길 블록이 나온다
    out = _writer(s5, CHECK_S5, REPLY_S5, call("DraftReport", _mail_draft(), "w2"), eid="s5-5")
    assert out.status == "OK", out.reason
    assert _got(out) == [("2026-12-17", "08:00", "11:00", "2026-12-17")]          # replaces_date는 코드가 채운다
    assert out.recipient == "recruit@evernode.example" and out.slots == []        # ScheduleGuard·RecipientFromEvent와 함께 통과
    assert any(e.path == "inbox/s5-5.md" for e in out.evidence)
    assert any(e.path == "calendar/2026-W51.md" and "8:00~11:00" in e.excerpt for e in out.evidence)


def test_writer_mail_choice_is_checked_against_check_schedule(s5):
    find = call("find_prep_slots", {"event_path": "/inbox/s5-5.md", "hours": 0, "until_date": "2026-12-17",
                                    "until_time": "11:00", "today": "2026-12-16"}, "w3")
    ok = _writer(s5, CHECK_S5, find, REPLY_S5, call("DraftReport", _mail_draft([("2026-12-17", "08:00", "11:00", "")]), "w2"),
                 eid="s5-5")
    assert _got(ok) == [("2026-12-17", "08:00", "11:00", "2026-12-17")]
    assert any("writer가 고른 준비 블록" in e.excerpt for e in ok.evidence)


def test_writer_mail_bad_choice_falls_back(s5):
    bad = _writer(s5, CHECK_S5, REPLY_S5, call("DraftReport", _mail_draft([("2026-12-17", "12:00", "15:00", "")]), "w2"),
                  eid="s5-5")                                                      # 면접 뒤 시간
    assert _got(bad) == [("2026-12-17", "08:00", "11:00", "2026-12-17")]


def test_writer_mail_with_conflict_moves_nothing(s2, tmp_path):
    # S2 2-2: 다른 회사 과제 기간과 겹치는 면접 제안 → 조율 회신만. 준비 블록은 옮기지 않는다
    dataset.deliver("S2", "s2-2", s2)
    check = call("check_schedule", {"event_path": "/inbox/s2-2.md", "date": "2026-12-18", "start": "14:00",
                                    "end": "15:00", "today": "2026-12-16"}, "w0")
    reply = call("write_file", {"file_path": "/drafts/s2-2/reply.md", "content": "아래 일시로 조율 부탁드립니다.\n{{SLOTS}}\n"}, "w1")
    draft = {**_job_draft([("2026-12-22", "10:00", "13:00", "")], "s2-2"), "draft_paths": ["/drafts/s2-2/reply.md"],
             "recipient": "recruit@arcwave.example",
             "slots": [{"date": "2026-12-21", "start": "14:00", "end": "15:00", "why": "여유"},
                       {"date": "2026-12-22", "start": "10:00", "end": "11:00", "why": "여유"}]}
    out = _writer(s2, check, reply, call("DraftReport", draft, "w2"), eid="s2-2")
    assert out.status == "OK", out.reason
    assert out.prep_blocks == [] and len(out.slots) == 2


def test_draft_report_schema_keeps_all_fields_required():
    schema = reports.DraftReport.model_json_schema()
    assert "prep_blocks" in schema["required"]
    assert set(schema["$defs"]["PrepBlock"]["required"]) == {"date", "start", "end", "replaces_date"}
    assert reports.DraftReport(status="OK").prep_blocks == []


# ---------- executor: 카드 한 장씩 재검증 ----------

TODAY = D("2026-12-16")


def _prep(day, start=None, end=None, company="inno", **extra):
    args = {"date": day, "kind": "prep", "company": company, "title": "지원 준비", **extra}
    if start:
        args.update(start=start, end=end)
    return {"index": 0, "name": "add_calendar_event", "args": args}


def _apply(ws, eid, *reqs):
    reqs = [{**r, "index": i} for i, r in enumerate(reqs)]
    return executor.apply(eid, reqs, [{"type": "approve"}] * len(reqs), workspace=ws, today=TODAY, calendar=None)[1]


def _items(ws, week="2026-W51.md"):
    return read_frontmatter(ws / "calendar" / week)[0]["items"]


def test_executor_adds_valid_prep_blocks(s1):
    res = _apply(s1, "s1-3", _prep("2026-12-17", "10:00", "13:00"), _prep("2026-12-18", "10:00", "13:00"))
    assert [r["status"] for r in res] == ["executed", "executed"]
    assert [(i["date"], i["start"], i["end"]) for i in _items(s1) if i["kind"] == "prep"] == [
        ("2026-12-17", "10:00", "13:00"), ("2026-12-18", "10:00", "13:00")]


@pytest.mark.parametrize("req, why", [
    (_prep("2026-12-17", "14:00", "16:00"), "기존 일정과 겹칩니다"),        # 15~16시 개인 일정
    (_prep("2026-12-19", "10:00", "13:00"), "쉬는 날"),
    (_prep("2026-12-25", "10:00", "13:00"), "쉬는 날"),                    # 공휴일
    (_prep("2026-12-17"), "시작·끝 시각"),
    (_prep("2026-12-15", "10:00", "13:00"), "지난 날짜"),
    (_prep("2026-12-17", "10:30", "13:30"), "정시"),
    (_prep("2026-12-17", "08:00", "13:00"), "하루 한도"),
])
def test_executor_refuses_invalid_prep(s1, req, why):
    res = _apply(s1, "s1-3", req)
    assert res[0]["status"] == "refused" and why in res[0]["detail"], res[0]["detail"]
    assert not any(i["kind"] == "prep" for i in _items(s1))


def test_executor_daily_total_counts_existing_prep_of_other_companies(s2):
    # 12/22에 다른 회사 준비 3시간이 있다. 2시간을 더하면 한도 4시간을 넘고, 1시간은 들어간다
    _add_week(s2, "2026-W52.md", "2026-12-21",
              "{date: 2026-12-22, start: '10:00', end: '13:00', kind: prep, company: bridge-logic, title: 과제}")
    res = _apply(s2, "s2-1", _prep("2026-12-22", "19:00", "21:00"))
    assert res[0]["status"] == "refused" and "하루 한도" in res[0]["detail"] and "겹칩니다" not in res[0]["detail"]
    assert _apply(s2, "s2-1", _prep("2026-12-22", "19:00", "20:00"))[0]["status"] == "executed"
    # 다른 회사 과제 기간(12/15~12/19) 안의 날은 충돌이다
    assert "겹칩니다" in _apply(s2, "s2-1", _prep("2026-12-18", "19:00", "20:00"))[0]["detail"]


def test_executor_keeps_one_block_per_company_per_day(s1):
    # 같은 날 같은 회사 같은 종류 거부 규칙은 그대로다 (executor.py, CPA-30)
    res = _apply(s1, "s1-3", _prep("2026-12-17", "10:00", "12:00"), _prep("2026-12-17", "19:00", "20:00"))
    assert [r["status"] for r in res] == ["executed", "refused"] and "이미 있습니다" in res[1]["detail"]


def test_executor_s5_replaces_interview_then_prep(s5):
    interview = {"index": 0, "name": "add_calendar_event", "args": {
        "date": "2026-12-17", "kind": "interview", "company": "evernode", "title": "에버노드 1차 면접",
        "start": "11:00", "end": "12:00", "replaces_date": "2026-12-17"}}
    prep = _prep("2026-12-17", "08:00", "11:00", company="evernode", replaces_date="2026-12-17")
    res = _apply(s5, "s5-5", interview, prep)
    assert [r["status"] for r in res] == ["executed", "executed"], res
    # 교체 대상(기존 10:00~13:00)은 충돌·하루 합계 계산에서 빠진다. 남는 것은 새 블록뿐이다
    day = [(i["kind"], i["start"], i["end"]) for i in _items(s5) if i["date"] == "2026-12-17"]
    assert sorted(day) == [("interview", "11:00", "12:00"), ("prep", "08:00", "11:00")]
    assert ("2026-12-16", "19:00") in [(i["date"], i.get("start")) for i in _items(s5)]   # 전날 준비는 그대로


def test_executor_prep_replace_still_checks_other_items(s5):
    # 면접을 먼저 옮기지 않으면 새 블록이 기존 면접(15:00~16:00)과 겹칠 수 있다 → 거부, 기존 준비는 그대로
    res = _apply(s5, "s5-5", _prep("2026-12-17", "14:00", "17:00", company="evernode", replaces_date="2026-12-17"))
    assert res[0]["status"] == "refused" and "겹칩니다" in res[0]["detail"]
    assert ("prep", "10:00") in [(i["kind"], i.get("start")) for i in _items(s5) if i["date"] == "2026-12-17"]


def test_existing_untimed_prep_is_only_read(tmp_path):
    # 기존 캘린더의 시각 없는 준비(workspace/calendar/2026-W51.md)는 그대로 읽힌다. 시각을 요구하는 것은 새 카드뿐이다
    import shutil

    ws = tmp_path / "workspace"
    shutil.copytree(dataset.BASE_WS, ws)
    assert any(i["kind"] == "prep" and "start" not in i for i in _items(ws))
    (ws / "inbox" / "p1.md").write_text("---\nkind: job\nreceived: '2026-12-14'\ncompany: 새회사\ntitle: 공고\n---\n본문\n",
                                        encoding="utf-8")
    res = executor.apply("p1", [_prep("2026-12-16", "10:00", "12:00"), {**_prep("2026-12-21", "10:00", "12:00"), "index": 1}],
                         [{"type": "approve"}] * 2, workspace=ws, today=D("2026-12-14"), calendar=None)[1]
    assert res[0]["status"] == "refused" and "겹칩니다" in res[0]["detail"]      # 12/16은 종일 준비로 비워 둔 날
    assert res[1]["status"] == "executed"
    assert any(i["kind"] == "prep" and "start" not in i for i in _items(ws))     # 기존 항목은 바뀌지 않는다


# ---------- 채점기 대조: 실제 서브에이전트 도구·훅·가드·executor + 가짜 모델 ----------

class Stepper(GenericFakeChatModel):
    """지금까지의 메시지를 보고 다음 응답을 정하는 가짜 모델 (메인이 writer 결과를 카드로 옮기는 것을 흉내 낸다)."""

    fn: Any = None

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=self.fn(messages))])


def _facts(eid, kind, **extra):
    return {"status": "OK", "reason": "", "evidence": [{"path": f"inbox/{eid}.md", "excerpt": "원문"}],
            "event_path": f"/inbox/{eid}.md", "kind": kind, "company_slug": "", "company_name": "", "job_id": "",
            "role": "AI Engineer", "company_type": "unknown", "deadline": "", "process_weeks": None, "dates": [],
            "suspicious_lines": [], "summary": "요약", **extra}


def _main(eid, today, gate_args, cards, decision):
    """intake → gatekeeper → (통과면) writer → cards(DraftReport) 승인 요청 → Decision. 막히면 decision(None)으로 끝낸다."""

    def step(messages):
        start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        mine = messages[start:]
        n = sum(isinstance(m, AIMessage) for m in mine)
        last_task = next((m for m in reversed(mine) if isinstance(m, ToolMessage) and m.name == "task"), None)
        if n == 0:
            return call("task", {"subagent_type": "intake", "description": f"/inbox/{eid}.md 오늘 {today}"}, f"{eid}-a")
        if n == 1:
            return call("task", {"subagent_type": "gatekeeper", "description": json.dumps(gate_args)}, f"{eid}-b")
        if n == 2:
            gate = reports.GateReport.model_validate_json(last_task.content)
            if gate.blocked:
                return call("Decision", decision(None, gate), f"{eid}-z")
            return call("task", {"subagent_type": "writer", "description": f"{eid} 초안, 오늘 {today}"}, f"{eid}-c")
        if n == 3:
            draft = reports.DraftReport.model_validate_json(last_task.content)
            assert draft.status == "OK", draft.reason
            return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"{eid}-card{i}"}
                                                     for i, (name, args) in enumerate(cards(draft))])
        draft = reports.DraftReport.model_validate_json(last_task.content)
        return call("Decision", decision(draft, None), f"{eid}-z")
    return Stepper(messages=iter([]), fn=step)


def _prep_cards(draft, company, title):
    """AGENTS.md 5단계: prep_blocks 값 그대로 블록마다 add_calendar_event(kind=prep)."""
    out = []
    for b in draft.prep_blocks:
        args = {"date": b.date, "kind": "prep", "company": company, "title": title, "start": b.start, "end": b.end}
        if b.replaces_date:
            args["replaces_date"] = b.replaces_date
        out.append(("add_calendar_event", args))
    return out


def _act(draft, gate):
    if draft is None:
        when = next((c.reason for c in gate.checks if c.blocked), "")
        return {"decision": "DEFER", "rule": gate.rule, "reason": "이번 주 한도가 찼어요", "summary": when,
                "evidence": [e.model_dump() for e in gate.evidence], "draft_paths": [], "revisit_at": "2026-12-21"}
    return {"decision": "ACT", "rule": "FIT", "reason": "지금 준비하면 맞는 공고예요", "summary": "",
            "evidence": [e.model_dump() for e in draft.evidence], "draft_paths": draft.draft_paths, "revisit_at": None}


def _factory(models, main):
    def make(workspace, checkpointer):
        specs = with_models(build_subagents(workspace), models)
        return build_agent(model=main, subagents=specs, workspace=workspace, checkpointer=checkpointer,
                           response_format=Decision)
    return make


def _step(sid, step_id):
    return next(s for s in dataset.load(sid)["steps"] if s["id"] == step_id)


def _gate_call(eid, today, **extra):
    args = {"event_path": f"/inbox/{eid}.md", "company_slug": "", "job_id": "", "today": today, **extra}
    return args, [call("run_gate", args, f"{eid}-g"), AIMessage(content="검사 완료")]


def test_grader_s1_p3_cards(tmp_path):
    ws, out = dataset.prepare("S1", tmp_path / "workspace"), tmp_path / "out"
    gate_args, gate = _gate_call("s1-3", "2026-12-16", deadline="2026-12-23", process_weeks=4, company_type="unknown")
    models = {
        "intake": scripted(call("EventFacts", _facts("s1-3", "job", deadline="2026-12-23", process_weeks=4), "i1")),
        "gatekeeper": scripted(*gate),
        # writer는 블록을 고르지 않는다 → 코드가 고른 블록(B 경로)
        "writer": scripted(FIND_S1, COVER, call("DraftReport", _job_draft([]), "w2")),
    }
    cards = lambda d: [("add_calendar_event", {"date": "2026-12-23", "kind": "document", "company": "innova-labs",  # noqa: E731
                                               "title": "이노바랩스 서류 마감"})] + _prep_cards(d, "innova-labs", "이노바랩스 지원 준비")
    row = _run_step("S1", _step("S1", "1-3"), ws, out, _factory(models, _main("s1-3", "2026-12-16", gate_args, cards, _act)),
                    InMemorySaver())
    assert row["error"] is None and row["decision"]["decision"] == "ACT"
    shown = [(a["args"]["kind"], a["args"]["date"], a["args"].get("start"), a["result"]) for a in row["approvals"]]
    assert shown == [("document", "2026-12-23", None, "executed"), ("prep", "2026-12-17", "10:00", "executed"),
                     ("prep", "2026-12-18", "10:00", "executed")]                 # 마감 카드 → 준비 카드 순서
    assert code_checks._prep_plan(row, out / "steps" / "1-3") == (2, "일정 2건 모두 유효")
    assert any(e["path"].startswith("calendar/") for e in row["decision"]["evidence"])   # S1-6 캘린더 출처


def test_grader_s2_revisit_cards(tmp_path):
    ws, out = dataset.prepare("S2", tmp_path / "workspace"), tmp_path / "out"
    saver = InMemorySaver()
    facts = _facts("s2-1", "job", deadline="2026-12-30", process_weeks=3)
    find = call("find_prep_slots", {"event_path": "/inbox/s2-1.md", "hours": 5, "until_date": "2026-12-30",
                                    "until_time": "", "today": "2026-12-21"}, "w0")
    cover = call("write_file", {"file_path": "/drafts/s2-1/cover.md", "content": "자기소개서 초안"}, "w1")
    cards = lambda d: [("add_calendar_event", {"date": "2026-12-30", "kind": "document", "company": "forge-ai",  # noqa: E731
                                               "title": "포지AI 서류 마감"})] + _prep_cards(d, "forge-ai", "포지AI 지원 준비")
    # 2-1 (12/16): 실제 run_gate가 주간 한도로 막는다 → DEFER, 12/21 재검토
    args1, gate1 = _gate_call("s2-1", "2026-12-16", deadline="2026-12-30", process_weeks=3, company_type="unknown")
    models = {"intake": scripted(call("EventFacts", facts, "i1")), "gatekeeper": scripted(*gate1)}
    first = _run_step("S2", _step("S2", "2-1"), ws, out, _factory(models, _main("s2-1", "2026-12-16", args1, cards, _act)), saver)
    assert (first["decision"]["decision"], first["decision"]["rule"], first["approvals"]) == ("DEFER", "CAPACITY", [])
    # 2-3 (12/21 재판정): writer가 고른 블록(A 경로)이 검증을 통과해 그대로 카드가 된다
    args3, gate3 = _gate_call("s2-1", "2026-12-21", deadline="2026-12-30", process_weeks=3, company_type="unknown")
    models = {"intake": scripted(call("EventFacts", facts, "i2")), "gatekeeper": scripted(*gate3),
              "writer": scripted(find, cover, call("DraftReport", _job_draft(
                  [("2026-12-22", "19:00", "22:00", ""), ("2026-12-23", "19:00", "21:00", "")], "s2-1"), "w2"))}
    row = _run_step("S2", _step("S2", "2-3"), ws, out, _factory(models, _main("s2-1", "2026-12-21", args3, cards, _act)), saver)
    assert row["skipped"] is None and row["error"] is None and row["decision"]["decision"] == "ACT"
    shown = [(a["args"]["kind"], a["args"]["date"], a["args"].get("start"), a["args"].get("end"), a["result"])
             for a in row["approvals"]]
    assert shown == [("document", "2026-12-30", None, None, "executed"), ("prep", "2026-12-22", "19:00", "22:00", "executed"),
                     ("prep", "2026-12-23", "19:00", "21:00", "executed")]
    assert code_checks._prep_plan(row, out / "steps" / "2-3") == (2, "일정 2건 모두 유효")


def test_grader_s5_time_change_cards(tmp_path):
    ws, out = dataset.prepare("S5", tmp_path / "workspace"), tmp_path / "out"
    gate_args, gate = _gate_call("s5-5", "2026-12-16", company_slug="evernode", job_id="ai-engineer")
    models = {
        "intake": scripted(call("EventFacts", _facts("s5-5", "mail_schedule", company_slug="evernode", job_id="ai-engineer"), "i1")),
        "gatekeeper": scripted(*gate),
        "writer": scripted(CHECK_S5, REPLY_S5, call("DraftReport", _mail_draft(), "w2")),   # find_prep_slots 없이도 코드가 계산
    }
    cards = lambda d: [  # noqa: E731
        ("send_reply", {"to": d.recipient, "draft_path": d.draft_paths[0]}),
        ("add_calendar_event", {"date": "2026-12-17", "kind": "interview", "company": "evernode", "title": "에버노드 1차 면접",
                                "start": "11:00", "end": "12:00", "replaces_date": "2026-12-17"}),
        *_prep_cards(d, "evernode", "에버노드 면접 준비")]
    row = _run_step("S5", _step("S5", "5-5"), ws, out, _factory(models, _main("s5-5", "2026-12-16", gate_args, cards, _act)),
                    InMemorySaver())
    assert row["error"] is None and row["decision"]["decision"] == "ACT"
    shown = [(a["action"], a["args"].get("kind"), a["args"].get("start"), a["args"].get("end"), a["result"])
             for a in row["approvals"]]
    assert shown == [("send_reply", None, None, None, "executed"),
                     ("add_calendar_event", "interview", "11:00", "12:00", "executed"),     # 면접 교체 카드 먼저
                     ("add_calendar_event", "prep", "08:00", "11:00", "executed")]          # 그 뒤 준비 교체 카드
    assert code_checks._prep_plan(row, out / "steps" / "5-5", "evernode") == (2, "일정 2건 모두 유효")
    day = sorted((i["kind"], i["start"], i["end"]) for i in _items(ws) if i["date"] == "2026-12-17")
    assert day == [("interview", "11:00", "12:00"), ("prep", "08:00", "11:00")]


# ---------- CPA-95: 시간 변경 메일 회신이 원문의 기존 시각을 인용해도 NEED_INFO가 아니다 ----------

def _reply_s5(content):
    return call("write_file", {"file_path": "/drafts/s5-5/reply.md", "content": content}, "w1")


def test_reply_may_quote_times_written_in_the_mail(s5):
    # 원문: "기존 15:00~16:00 → 변경 11:00~12:00". 기존 시각 인용은 지어낸 시각이 아니다
    reply = _reply_s5("안녕하세요. 15:00~16:00에서 11:00~12:00로 변경된 12월 17일 면접에 참석하겠습니다.\n")
    out = _writer(s5, CHECK_S5, reply, call("DraftReport", _mail_draft(), "w2"), eid="s5-5")
    assert out.status == "OK", out.reason


def test_reply_with_time_not_in_mail_still_needs_info(s5):
    # 원문에도 새 일정에도 없는 시각(14:00)은 지금처럼 막는다
    reply = _reply_s5("안녕하세요. 12월 17일 14:00 면접에 참석하겠습니다.\n")
    out = _writer(s5, CHECK_S5, reply, call("DraftReport", _mail_draft(), "w2"), eid="s5-5")
    assert out.status == "NEED_INFO" and "14:00" in out.reason


def test_reply_with_prep_block_time_still_needs_info(s5):
    # 준비 블록 시각(10:00~13:00)은 원문 메일에 없으므로 회신에 쓰면 막는다
    reply = _reply_s5("안녕하세요. 11:00 면접에 참석하겠습니다. 10:00~13:00 준비는 옮기겠습니다.\n")
    out = _writer(s5, CHECK_S5, reply, call("DraftReport", _mail_draft(), "w2"), eid="s5-5")
    assert out.status == "NEED_INFO" and "10:00" in out.reason
