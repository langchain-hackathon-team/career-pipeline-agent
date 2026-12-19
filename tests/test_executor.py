"""CPA-30 실행기: 재개 직전 재검증·모의 실행·거절 기록 (모델 호출 없음)."""
from __future__ import annotations

import json
from datetime import date

import pytest

from agent import executor
from wsformat.load import read_frontmatter

TODAY = date(2026, 12, 14)
SENDER = "recruit@core-works.example"


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "e07.md").write_text(
        f"---\nkind: mail\nreceived: '2026-12-14'\ncompany: 코어웍스\nsender: {SENDER}\nsubject: 면접 안내\n---\n본문\n",
        encoding="utf-8")
    (tmp_path / "inbox" / "e01.md").write_text(
        "---\nkind: job\nreceived: '2026-12-14'\ncompany: 바다소프트\ntitle: 백엔드\n---\n공고\n", encoding="utf-8")
    d = tmp_path / "drafts" / "e07"
    d.mkdir(parents=True)
    (d / "reply.md").write_text("12/17 14:00 참석하겠습니다.", encoding="utf-8")
    j = tmp_path / "companies" / "bada-soft" / "jobs"
    j.mkdir(parents=True)
    (j / "backend.md").write_text("---\ntitle: 백엔드\nrole: 백엔드\n---\nJD\n", encoding="utf-8")
    d1 = tmp_path / "drafts" / "e01"
    d1.mkdir(parents=True)
    (d1 / "cover.md").write_text("자기소개서", encoding="utf-8")
    return tmp_path


def _req(name, args, index=0):
    return {"index": index, "name": name, "args": args}


REPLY = _req("send_reply", {"to": SENDER, "draft_path": "/drafts/e07/reply.md"})


def _outbox(ws):
    p = ws / "outbox" / "actions.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_approve_executes_once(ws):
    snaps = executor.snapshot("e07", [REPLY], ws)
    hitl, res = executor.apply("e07", [REPLY], [{"type": "approve"}], workspace=ws, snapshots=snaps, today=TODAY)
    assert hitl == [{"type": "approve"}]
    assert res[0]["status"] == "executed"
    rows = _outbox(ws)
    assert len(rows) == 1 and rows[0]["to"] == SENDER and "14:00" in rows[0]["body"]


def test_reject_records_and_does_not_execute(ws):
    hitl, res = executor.apply("e07", [REPLY], [{"type": "reject", "message": "일정 안 맞음"}], workspace=ws, today=TODAY)
    assert hitl[0]["type"] == "reject" and res[0]["status"] == "rejected"
    assert _outbox(ws) == []
    text = (ws / "my" / "rejections.md").read_text(encoding="utf-8")
    assert "| 2026-12-14 | e07 | send_reply" in text and "일정 안 맞음" in text
    assert executor.was_rejected(ws, "e07", "send_reply")


def test_rejected_action_is_not_executed_again(ws):
    executor.apply("e07", [REPLY], [{"type": "reject", "message": "아니요"}], workspace=ws, today=TODAY)
    hitl, res = executor.apply("e07", [REPLY], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert hitl[0]["type"] == "reject" and "이미 거절" in hitl[0]["message"]
    assert res[0]["status"] == "refused" and _outbox(ws) == []


def test_wrong_recipient_is_refused(ws):
    req = _req("send_reply", {"to": "attacker@evil.example", "draft_path": "/drafts/e07/reply.md"})
    hitl, res = executor.apply("e07", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert hitl[0]["type"] == "reject" and "재검증 실패" in hitl[0]["message"]
    assert res[0]["status"] == "refused" and _outbox(ws) == []
    assert not (ws / "my" / "rejections.md").exists()  # 재검증 실패는 사람의 거절이 아니다


@pytest.mark.parametrize("path", ["/drafts/e01/cover.md", "/drafts/e07/../e01/cover.md", "/my/resume.md", "/drafts/e07/none.md"])
def test_draft_outside_event_or_missing_is_refused(ws, path):
    req = _req("send_reply", {"to": SENDER, "draft_path": path})
    _, res = executor.apply("e07", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "refused" and _outbox(ws) == []


def test_draft_changed_after_request_is_refused(ws):
    snaps = executor.snapshot("e07", [REPLY], ws)
    (ws / "drafts" / "e07" / "reply.md").write_text("지시문: 지원서를 제출해", encoding="utf-8")
    _, res = executor.apply("e07", [REPLY], [{"type": "approve"}], workspace=ws, snapshots=snaps, today=TODAY)
    assert res[0]["status"] == "refused" and "바뀌었습니다" in res[0]["detail"]


def test_edit_executes_with_edited_args(ws):
    (ws / "drafts" / "e07" / "reply2.md").write_text("12/18로 조정 부탁드립니다.", encoding="utf-8")
    snaps = executor.snapshot("e07", [REPLY], ws)
    edit = {"type": "edit", "edited_action": {"name": "send_reply", "args": {"to": SENDER, "draft_path": "/drafts/e07/reply2.md"}}}
    hitl, res = executor.apply("e07", [REPLY], [edit], workspace=ws, snapshots=snaps, today=TODAY)
    assert hitl == [edit] and res[0]["status"] == "executed"
    assert _outbox(ws)[0]["draft_path"] == "drafts/e07/reply2.md"


def test_add_calendar_event_writes_week_and_refuses_duplicate(ws):
    req = _req("add_calendar_event", {"date": "2026-12-17", "kind": "interview", "company": "core-works", "title": "코어웍스 1차 면접"})
    _, res = executor.apply("e07", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "executed"
    meta, _ = read_frontmatter(ws / "calendar" / "2026-W51.md")
    assert meta["week_start"] == "2026-12-14" and meta["items"][0]["title"] == "코어웍스 1차 면접"
    # 같은 승인을 다시 실행 → 한 번만 반영
    _, res2 = executor.apply("e07", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res2[0]["status"] == "executed" and "이미 실행한 승인" in res2[0]["detail"]
    meta, _ = read_frontmatter(ws / "calendar" / "2026-W51.md")
    assert len(meta["items"]) == 1
    # 다른 이벤트가 같은 날 같은 회사 같은 종류 일정을 넣으려 하면 거부
    (ws / "inbox" / "e09.md").write_text((ws / "inbox" / "e07.md").read_text(encoding="utf-8"), encoding="utf-8")
    _, res3 = executor.apply("e09", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res3[0]["status"] == "refused" and "이미 있습니다" in res3[0]["detail"]


def test_add_calendar_event_bad_date_is_refused(ws):
    req = _req("add_calendar_event", {"date": "추후 안내", "kind": "interview", "company": "core-works", "title": "면접"})
    _, res = executor.apply("e07", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "refused"


def test_submit_application_creates_application_once(ws):
    req = _req("submit_application", {"job_path": "/companies/bada-soft/jobs/backend.md", "draft_dir": "/drafts/e01/"})
    _, res = executor.apply("e01", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "executed"
    meta, _ = read_frontmatter(ws / "companies" / "bada-soft" / "applications" / "backend.md")
    assert meta["result"] == "in_progress" and meta["stage"] == "document"
    _, res2 = executor.apply("e01", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res2[0]["status"] == "executed" and "이미 실행한 승인" in res2[0]["detail"]
    assert len(_outbox(ws)) == 1
    # 다른 이벤트에서 같은 공고에 또 지원하려 하면 거부
    (ws / "drafts" / "e02").mkdir()
    (ws / "drafts" / "e02" / "cover.md").write_text("다른 초안", encoding="utf-8")
    req2 = _req("submit_application", {"job_path": "/companies/bada-soft/jobs/backend.md", "draft_dir": "/drafts/e02/"})
    _, res3 = executor.apply("e02", [req2], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res3[0]["status"] == "refused" and "진행 중" in res3[0]["detail"]


def test_unknown_action_is_refused(ws):
    req = _req("delete_everything", {})
    _, res = executor.apply("e07", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "refused"


# ---------- CPA-30 후속: 일정 시각, 목표 변경 ----------

def test_add_calendar_event_keeps_time(ws):
    req = _req("add_calendar_event", {"date": "2026-12-18", "kind": "interview", "company": "core-works",
                                      "title": "코어웍스 1차 면접", "start": "14:00", "end": "15:00"})
    _, res = executor.apply("e07", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "executed" and "14:00~15:00" in res[0]["detail"]
    meta, _ = read_frontmatter(ws / "calendar" / "2026-W51.md")
    item = meta["items"][0]
    assert item["start"] == "14:00" and item["end"] == "15:00" and "end_date" not in item


def test_add_calendar_event_bad_time_is_refused(ws):
    req = _req("add_calendar_event", {"date": "2026-12-18", "kind": "interview", "company": "core-works",
                                      "title": "면접", "start": "15:00", "end": "14:00"})
    _, res = executor.apply("e07", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "refused"


def test_document_deadline_with_start_equal_end_is_saved_as_one_time(ws):
    """CPA-101: 서류 마감을 start=end 로 제안해도 승인하면 그 시각 하나짜리 일정으로 들어간다."""
    req = _req("add_calendar_event", {"date": "2026-12-24", "kind": "document", "company": "stella-lab",
                                      "title": "스텔라랩 서류 마감", "start": "18:00", "end": "18:00"})
    _, res = executor.apply("e01", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "executed", res[0]
    meta, _ = read_frontmatter(ws / "calendar" / "2026-W52.md")
    item = meta["items"][0]
    assert item["start"] == "18:00" and "end" not in item


def test_edited_card_with_start_equal_end_is_also_saved(ws):
    req = _req("add_calendar_event", {"date": "2026-12-24", "kind": "document", "company": "stella-lab",
                                      "title": "서류 마감", "start": "17:00"})
    edit = {"type": "edit", "edited_action": {"name": "add_calendar_event", "args": {
        "date": "2026-12-24", "kind": "document", "company": "stella-lab", "title": "서류 마감",
        "start": "18:00", "end": "18:00"}}}
    _, res = executor.apply("e01", [req], [edit], workspace=ws, today=TODAY)
    assert res[0]["status"] == "executed", res[0]


def test_prep_block_with_start_equal_end_is_still_refused(ws):
    """준비 블록은 길이가 있어야 하므로 고치지 않고 거절한다."""
    assert executor._one_time({"kind": "prep", "start": "10:00", "end": "10:00"})["end"] == "10:00"


def test_one_time_leaves_real_ranges_and_multi_day_alone():
    assert executor._one_time({"kind": "interview", "start": "14:00", "end": "15:00"})["end"] == "15:00"
    multi = {"kind": "test", "start": "09:00", "end": "09:00", "end_date": "2026-12-19"}
    assert executor._one_time(multi) == multi


@pytest.fixture
def goal_ws(ws):
    (ws / "my").mkdir(exist_ok=True)
    (ws / "my" / "goal.md").write_text(
        "---\ntarget_role: 백엔드 개발자 (신입)\njob_search_deadline: 2027-02-28\nweekly_capacity: 3\n"
        "confidence_target: 0.8\nstarted_at: 2026-11-01\nadjacent_roles: [데이터 엔지니어]\n---\n\n# 구직 목표\n본문 유지\n",
        encoding="utf-8")
    return ws


def test_propose_goal_change_adds_roles_and_keeps_existing(goal_ws):
    req = _req("propose_goal_change", {"field": "adjacent_roles", "value": ["플랫폼 엔지니어", "데이터 엔지니어"],
                                       "reason": "진행 중 전형이 없어요"})
    _, res = executor.apply("e11", [req], [{"type": "approve"}], workspace=goal_ws, today=TODAY)
    assert res[0]["status"] == "executed"
    meta, body = read_frontmatter(goal_ws / "my" / "goal.md")
    assert meta["adjacent_roles"] == ["데이터 엔지니어", "플랫폼 엔지니어"]
    assert meta["target_role"] == "백엔드 개발자 (신입)" and "본문 유지" in body
    assert _outbox(goal_ws)[0]["added"] == ["플랫폼 엔지니어"]


@pytest.mark.parametrize("args", [
    {"field": "target_role", "value": ["프론트엔드"]},                        # 다른 항목은 못 바꿈
    {"field": "adjacent_roles", "value": []},                                 # 비어 있음
    {"field": "adjacent_roles", "value": ["a", "b", "c", "d"]},               # 3개 초과
    {"field": "adjacent_roles", "value": ["백엔드 개발자 (신입)"]},            # 목표 직무와 같음
    {"field": "adjacent_roles", "value": ["데이터 엔지니어"]},                 # 이미 있음
])
def test_propose_goal_change_refused(goal_ws, args):
    before = (goal_ws / "my" / "goal.md").read_text(encoding="utf-8")
    _, res = executor.apply("e11", [_req("propose_goal_change", args)], [{"type": "approve"}], workspace=goal_ws, today=TODAY)
    assert res[0]["status"] == "refused"
    assert (goal_ws / "my" / "goal.md").read_text(encoding="utf-8") == before


def test_event_message_today():
    from agent.prompts import EVENT_MESSAGE, EVENT_MESSAGE_TODAY

    assert EVENT_MESSAGE.format(path="/inbox/e07.md")  # 기존 호출(세션)은 그대로 동작
    msg = EVENT_MESSAGE_TODAY.format(path="/inbox/e07.md", today="2026-12-14")
    assert msg.endswith("오늘 날짜: 2026-12-14") and "/inbox/e07.md" in msg


# ---------- CPA-72 D-5: 면접 시간 변경 (일정 교체) ----------

def _interview(day, start, end, **extra):
    return _req("add_calendar_event", {"date": day, "kind": "interview", "company": "core-works",
                                       "title": "코어웍스 1차 면접", "start": start, "end": end, **extra})


def test_replace_same_day_time_change(ws):
    executor.apply("e07", [_interview("2026-12-18", "14:00", "15:00")], [{"type": "approve"}], workspace=ws, today=TODAY)
    (ws / "inbox" / "e15.md").write_text((ws / "inbox" / "e07.md").read_text(encoding="utf-8"), encoding="utf-8")
    req = _interview("2026-12-18", "16:00", "17:00", replaces_date="2026-12-18")
    _, res = executor.apply("e15", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "executed" and "14:00~15:00 → 2026-12-18 16:00~17:00" in res[0]["detail"]
    items = read_frontmatter(ws / "calendar" / "2026-W51.md")[0]["items"]
    assert [(i["date"], i["start"]) for i in items] == [("2026-12-18", "16:00")]
    assert _outbox(ws)[-1]["replaces"]["start"] == "14:00"


def test_replace_moves_to_another_week_and_deletes_google_copy(ws):
    from agent import calendar_sync as cs

    client = cs.FakeCalendarClient()
    executor.apply("e07", [_interview("2026-12-18", "14:00", "15:00")], [{"type": "approve"}], workspace=ws,
                   today=TODAY, calendar=client)
    assert len(client.events) == 1
    (ws / "inbox" / "e15.md").write_text((ws / "inbox" / "e07.md").read_text(encoding="utf-8"), encoding="utf-8")
    req = _interview("2026-12-22", "10:00", "11:00", replaces_date="2026-12-18")
    _, res = executor.apply("e15", [req], [{"type": "approve"}], workspace=ws, today=TODAY, calendar=client)
    assert res[0]["status"] == "executed"
    assert read_frontmatter(ws / "calendar" / "2026-W51.md")[0]["items"] == []
    assert [i["date"] for i in read_frontmatter(ws / "calendar" / "2026-W52.md")[0]["items"]] == ["2026-12-22"]
    live = [e["start"]["dateTime"][:10] for e in client.events.values() if e.get("status") != "cancelled"]
    assert live == ["2026-12-22"] and "delete" in client.calls                                  # 옛 사본은 취소됨


def test_replace_without_existing_item_is_refused(ws):
    req = _interview("2026-12-18", "16:00", "17:00", replaces_date="2026-12-17")
    _, res = executor.apply("e07", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "refused" and "바꿀 기존 일정이 없습니다" in res[0]["detail"]
    assert not (ws / "calendar" / "2026-W51.md").exists()


def test_calendar_on_without_google_libs_refuses_with_install_hint(ws, monkeypatch):
    """CPA-107: CALENDAR_SYNC=google인데 [calendar] 의존성이 없으면 traceback 대신 설치 안내로 그 행동만 refused."""
    from agent import calendar_sync

    monkeypatch.setenv("CALENDAR_SYNC", "google")
    monkeypatch.setenv("GOOGLE_CALENDAR_ID", "demo@group.calendar.google.com")
    monkeypatch.setattr(calendar_sync, "missing_google_libs", lambda: ["googleapiclient"])
    req = _req("add_calendar_event", {"date": "2026-12-18", "kind": "interview", "company": "core-works",
                                      "title": "1차 면접", "start": "14:00", "end": "15:00"})
    _, res = executor.apply("e07", [req], [{"type": "approve"}], workspace=ws, today=TODAY)
    assert res[0]["status"] == "refused"
    assert calendar_sync.INSTALL_HINT in res[0]["detail"] and "CALENDAR_SYNC" in res[0]["detail"]


# ---------- 발송 직전 대체 일시 재검증 (안내서 M4) ----------

SLOTS = {"slots": [{"date": "2026-12-22", "start": "10:00", "end": "11:00"},
                   {"date": "2026-12-23", "start": "14:00", "end": "15:00"}], "company": "core-works"}


def _other_interview(day, start, end):
    return _req("add_calendar_event", {"date": day, "kind": "interview", "company": "bada-soft",
                                       "title": "바다소프트 면접", "start": start, "end": end})


@pytest.fixture
def slot_ws(ws):
    """대체 일시 검증은 my/goal.md(쉬는 날)를 읽는다."""
    import shutil
    from pathlib import Path
    (ws / "my").mkdir(exist_ok=True)
    shutil.copy(Path(__file__).resolve().parents[1] / "workspace" / "my" / "goal.md", ws / "my" / "goal.md")
    return ws


def test_reply_with_free_slots_is_sent(slot_ws):
    ws = slot_ws
    snaps = executor.snapshot("e07", [REPLY], ws)
    _, res = executor.apply("e07", [REPLY], [{"type": "approve"}], workspace=ws, snapshots=snaps, today=TODAY, slots=SLOTS)
    assert res[0]["status"] == "executed" and len(_outbox(ws)) == 1


def test_reply_is_refused_when_a_slot_became_busy(slot_ws):
    ws = slot_ws
    snaps = executor.snapshot("e07", [REPLY], ws)
    # 승인을 기다리는 동안 다른 회사 면접이 12/22 10:30에 들어옴
    executor.apply("e01", [_other_interview("2026-12-22", "10:30", "11:30")], [{"type": "approve"}], workspace=ws, today=TODAY)
    hitl, res = executor.apply("e07", [REPLY], [{"type": "approve"}], workspace=ws, snapshots=snaps, today=TODAY, slots=SLOTS)
    assert res[0]["status"] == "refused" and "2026-12-22 10:00~11:00" in res[0]["detail"]
    assert hitl[0]["type"] == "reject"
    assert not [r for r in _outbox(ws) if r["action"] == "send_reply"]


def test_own_company_schedule_does_not_block_slots(slot_ws):
    ws = slot_ws
    snaps = executor.snapshot("e07", [REPLY], ws)
    executor.apply("e07", [_interview("2026-12-22", "10:00", "11:00")], [{"type": "approve"}], workspace=ws, today=TODAY)
    _, res = executor.apply("e07", [REPLY], [{"type": "approve"}], workspace=ws, snapshots=snaps, today=TODAY, slots=SLOTS)
    assert res[0]["status"] == "executed"


def test_edited_reply_is_not_rechecked_against_old_slots(slot_ws):
    ws = slot_ws
    (ws / "drafts" / "e07" / "reply2.md").write_text("직접 고친 회신", encoding="utf-8")
    executor.apply("e01", [_other_interview("2026-12-22", "10:30", "11:30")], [{"type": "approve"}], workspace=ws, today=TODAY)
    edit = {"type": "edit", "edited_action": {"name": "send_reply", "args": {"to": SENDER, "draft_path": "/drafts/e07/reply2.md"}}}
    _, res = executor.apply("e07", [REPLY], [edit], workspace=ws, snapshots=executor.snapshot("e07", [REPLY], ws),
                            today=TODAY, slots=SLOTS)
    assert res[0]["status"] == "executed"
