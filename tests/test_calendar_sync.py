"""CPA-56 구글 캘린더 연동: 가짜 클라이언트로 쓰기·실패·중복·되돌리기 (네트워크·토큰 없음)."""
from __future__ import annotations

import re
from datetime import date

import pytest

from agent import calendar_sync as cs
from agent import executor
from wsformat.load import read_frontmatter
from wsformat.schema import CalendarItem

TODAY = date(2026, 12, 14)
ARGS = {"date": "2026-12-18", "kind": "interview", "company": "core-works", "title": "코어웍스 1차 면접",
        "start": "14:00", "end": "15:00"}


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "e07.md").write_text(
        "---\nkind: mail\nreceived: '2026-12-14'\nsender: recruit@core-works.example\nsubject: 면접\n---\n본문\n",
        encoding="utf-8")
    return tmp_path


def _approve(ws, client, args=ARGS, event="e07"):
    req = {"index": 0, "name": "add_calendar_event", "args": args}
    return executor.apply(event, [req], [{"type": "approve"}], workspace=ws, today=TODAY, calendar=client)


def _items(ws):
    p = ws / "calendar" / "2026-W51.md"
    return read_frontmatter(p)[0]["items"] if p.exists() else []


# ---------- 변환 ----------

def test_event_id_follows_google_rules_and_hides_values():
    gid = cs.google_event_id("e07", CalendarItem(**ARGS))
    assert re.fullmatch(r"[a-v0-9]{5,1024}", gid)
    assert "core" not in gid and gid == cs.google_event_id("e07", CalendarItem(**ARGS))   # 결정적
    assert gid != cs.google_event_id("e08", CalendarItem(**ARGS))


def test_timed_event_uses_seoul_time_zone():
    body = cs.to_google_body(CalendarItem(**ARGS), "abcde")
    assert body["start"] == {"dateTime": "2026-12-18T14:00:00", "timeZone": "Asia/Seoul"}
    assert body["end"] == {"dateTime": "2026-12-18T15:00:00", "timeZone": "Asia/Seoul"}


def test_start_without_end_is_one_hour():
    body = cs.to_google_body(CalendarItem(**{**ARGS, "end": None}), "abcde")
    assert body["end"]["dateTime"] == "2026-12-18T15:00:00"


def test_all_day_and_multi_day_end_is_exclusive():
    day = cs.to_google_body(CalendarItem(date="2026-12-18", kind="document", company="x", title="서류 마감"), "abcde")
    assert day["start"] == {"date": "2026-12-18"} and day["end"] == {"date": "2026-12-19"}
    span = cs.to_google_body(CalendarItem(date="2026-12-18", end_date="2026-12-20", kind="test", company="x", title="과제"), "abcde")
    assert span["end"] == {"date": "2026-12-21"}


# ---------- executor 연결 ----------

def test_off_by_default_writes_md_only(ws, monkeypatch):
    monkeypatch.delenv("CALENDAR_SYNC", raising=False)
    _, res = executor.apply("e07", [{"index": 0, "name": "add_calendar_event", "args": ARGS}], [{"type": "approve"}],
                            workspace=ws, today=TODAY)
    assert res[0]["status"] == "executed" and "구글" not in res[0]["detail"]
    assert len(_items(ws)) == 1


def test_approve_creates_google_event_and_md(ws):
    client = cs.FakeCalendarClient()
    _, res = _approve(ws, client)
    assert res[0]["status"] == "executed" and "구글 캘린더" in res[0]["detail"]
    assert len(client.events) == 1 and len(_items(ws)) == 1
    ev = next(iter(client.events.values()))
    assert ev["summary"] == "코어웍스 1차 면접" and ev["extendedProperties"]["private"]["source"] == cs.SOURCE


def test_reject_touches_nothing(ws):
    client = cs.FakeCalendarClient()
    req = {"index": 0, "name": "add_calendar_event", "args": ARGS}
    executor.apply("e07", [req], [{"type": "reject", "message": "안 갈래요"}], workspace=ws, today=TODAY, calendar=client)
    assert client.calls == [] and _items(ws) == []


def test_validation_and_duplicate_fail_before_google(ws):
    client = cs.FakeCalendarClient()
    _, res = _approve(ws, client, {**ARGS, "start": "15:00", "end": "14:00"})        # 형식 오류
    assert res[0]["status"] == "refused" and client.calls == []
    _approve(ws, client)
    client.calls.clear()
    (ws / "inbox" / "e09.md").write_text((ws / "inbox" / "e07.md").read_text(encoding="utf-8"), encoding="utf-8")
    _, res = _approve(ws, client, event="e09")                                        # 같은 날·회사·종류
    assert res[0]["status"] == "refused" and client.calls == []


def test_permanent_error_rejects_and_keeps_md_clean(ws):
    client = cs.FakeCalendarClient()
    client.fail_next = [cs.CalendarRefused("구글 캘린더가 요청을 거부했습니다 (403)")]
    hitl, res = _approve(ws, client)
    assert hitl[0]["type"] == "reject" and "403" in hitl[0]["message"]
    assert res[0]["status"] == "refused" and _items(ws) == [] and client.events == {}


def test_transient_error_keeps_approval_pending_and_retry_is_safe(ws):
    client = cs.FakeCalendarClient()
    client.fail_next = [cs.CalendarUnavailable("구글 캘린더 일시 오류 (503)")]
    with pytest.raises(cs.CalendarUnavailable):
        _approve(ws, client)
    assert _items(ws) == [] and not (ws / "outbox").exists()                          # 아무것도 반영 안 됨
    _, res = _approve(ws, client)                                                      # 다시 시도
    assert res[0]["status"] == "executed" and len(client.events) == 1 and len(_items(ws)) == 1


def test_md_write_failure_rolls_back_google(ws, monkeypatch):
    client = cs.FakeCalendarClient()
    real_write = type(ws).write_text

    def broken(self, *a, **k):
        if self.name == "2026-W51.md":
            raise OSError("disk full")
        return real_write(self, *a, **k)

    monkeypatch.setattr(type(ws), "write_text", broken)
    _, res = _approve(ws, client)
    assert res[0]["status"] == "refused" and "기록 실패" in res[0]["detail"]
    assert client.calls[-1] == "delete" and next(iter(client.events.values()))["status"] == "cancelled"


def test_same_approval_twice_creates_one_event(ws):
    client = cs.FakeCalendarClient()
    _approve(ws, client)
    _, res = _approve(ws, client)
    assert res[0]["status"] == "executed" and "이미 실행한 승인" in res[0]["detail"]
    assert client.calls.count("insert") == 1 and len(client.events) == 1


def test_upsert_existing_same_content_is_kept():
    client = cs.FakeCalendarClient()
    body = cs.to_google_body(CalendarItem(**ARGS), "abcde")
    cs.upsert(client, body)
    client.events["abcde"]["start"]["dateTime"] = "2026-12-18T14:00:00+09:00"   # 구글이 돌려주는 형태
    client.events["abcde"]["end"]["dateTime"] = "2026-12-18T15:00:00+09:00"
    cs.upsert(client, body)
    assert "update" not in client.calls


def test_upsert_changed_or_cancelled_is_updated():
    client = cs.FakeCalendarClient()
    body = cs.to_google_body(CalendarItem(**ARGS), "abcde")
    cs.upsert(client, body)
    client.delete("abcde")                                                   # 사용자가 구글에서 지움
    ev = cs.upsert(client, body)
    assert ev["status"] == "confirmed" and client.calls[-1] == "update"
    moved = cs.to_google_body(CalendarItem(**{**ARGS, "start": "16:00", "end": "17:00"}), "abcde")
    ev = cs.upsert(client, moved)
    assert ev["start"]["dateTime"] == "2026-12-18T16:00:00"


def test_from_env(monkeypatch):
    monkeypatch.setattr(cs, "missing_google_libs", lambda: [])   # 라이브러리가 있다고 보고 설정만 검사 (CPA-107)
    monkeypatch.delenv("CALENDAR_SYNC", raising=False)
    assert cs.from_env() is None
    monkeypatch.setenv("CALENDAR_SYNC", "google")
    monkeypatch.delenv("GOOGLE_CALENDAR_ID", raising=False)
    with pytest.raises(cs.CalendarRefused):
        cs.from_env()
    monkeypatch.setenv("GOOGLE_CALENDAR_ID", "demo@group.calendar.google.com")
    client = cs.from_env()
    assert isinstance(client, cs.GoogleCalendarClient) and client._service is None   # 만들 때 네트워크·토큰 안 씀
