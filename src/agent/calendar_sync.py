"""구글 캘린더 연동 (CPA-56, plans/CPA-56.md Option B).

승인된 add_calendar_event를 executor가 실제 구글 캘린더에도 만든다. 에이전트는 이 모듈을 부르지 않는다.

- 기본은 꺼짐. 환경 변수 CALENDAR_SYNC=google 일 때만 켜진다(from_env).
- 구글 라이브러리는 켜졌을 때만 import한다(선택 의존성 `pip install -e ".[calendar]"`).
- 테스트·CI는 FakeCalendarClient만 쓴다. 토큰 파일을 읽지 않는다.
- 오류는 두 가지로 나눈다.
  - CalendarRefused: 다시 해도 안 되는 오류(권한, 잘못된 요청, 캘린더 없음) → executor가 실행 거부(reject)로 바꿈
  - CalendarUnavailable: 일시 오류(네트워크, 429·5xx, 토큰 갱신 실패) → 재개를 멈추고 승인 대기를 유지

환경 변수:
  CALENDAR_SYNC=google
  GOOGLE_CALENDAR_ID=...@group.calendar.google.com   (데모 캘린더. 개인 기본 캘린더를 쓰지 않는다)
  GOOGLE_OAUTH_CLIENT_FILE=~/.config/cpa/google-oauth-client.json   (데스크톱 앱 클라이언트, 레포 밖)
  GOOGLE_TOKEN_FILE=~/.config/cpa/google-token.json                 (첫 로그인 뒤 생김, 공유 금지)
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from wsformat.schema import CalendarItem

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
TIME_ZONE = "Asia/Seoul"
DEFAULT_MINUTES = 60          # start만 있고 end가 없을 때
RETRIES = 2                   # 일시 오류 재시도 횟수
SOURCE = "career-pipeline-agent"


class CalendarRefused(Exception):
    """다시 해도 안 되는 캘린더 오류. 메시지는 사용자가 읽는 문장."""


class CalendarUnavailable(Exception):
    """일시 오류. 승인을 버리지 말고 나중에 다시 시도한다."""


class AlreadyExists(Exception):
    """같은 id의 일정이 이미 있음 (구글 409)."""


class CalendarClient(Protocol):
    def insert(self, body: dict) -> dict: ...
    def get(self, event_id: str) -> dict: ...
    def update(self, event_id: str, body: dict) -> dict: ...
    def delete(self, event_id: str) -> None: ...


# ---------- 변환 ----------

def google_event_id(event_id: str, item: CalendarItem) -> str:
    """같은 승인 → 같은 구글 일정 id (중복 생성 방지). 원문 값이 드러나지 않게 해시한다.

    구글 규칙: base32hex 문자(소문자 a–v, 숫자 0–9), 5~1024자, 캘린더 안에서 유일.
    """
    key = f"{event_id}|{item.date.isoformat()}|{item.kind}|{item.company}".encode()
    return base64.b32hexencode(hashlib.sha256(key).digest()).decode().rstrip("=").lower()


def to_google_body(item: CalendarItem, gid: str, *, description: str = "") -> dict:
    """CalendarItem → 구글 events 리소스. 시각은 Asia/Seoul, 종일 일정의 end.date는 배타적이라 +1일."""
    body: dict[str, Any] = {
        "id": gid,
        "summary": item.title,
        "description": description,
        "extendedProperties": {"private": {"source": SOURCE, "kind": item.kind, "company": item.company}},
    }
    last = item.end_date or item.date
    if item.start:
        start = datetime.combine(item.date, datetime.strptime(item.start, "%H:%M").time())
        if item.end:
            end = datetime.combine(last, datetime.strptime(item.end, "%H:%M").time())
        else:
            end = start + timedelta(minutes=DEFAULT_MINUTES)
        body["start"] = {"dateTime": start.isoformat(timespec="seconds"), "timeZone": TIME_ZONE}
        body["end"] = {"dateTime": end.isoformat(timespec="seconds"), "timeZone": TIME_ZONE}
    else:
        body["start"] = {"date": item.date.isoformat()}
        body["end"] = {"date": (last + timedelta(days=1)).isoformat()}
    return body


def _norm_time(t: dict | None) -> str:
    t = t or {}
    if t.get("dateTime"):
        return datetime.fromisoformat(t["dateTime"]).replace(tzinfo=None).isoformat(timespec="seconds")
    return str(t.get("date") or "")


def _same(a: dict, b: dict) -> bool:
    """제목·시작·끝이 같은지. 구글은 dateTime에 +09:00을 붙여 돌려주므로 현지 시각으로 비교한다."""
    return (a.get("summary") == b.get("summary") and _norm_time(a.get("start")) == _norm_time(b.get("start"))
            and _norm_time(a.get("end")) == _norm_time(b.get("end")))


def upsert(client: CalendarClient, body: dict) -> dict:
    """만들기. 이미 있으면(409) 내용·상태를 비교해 다르거나 취소된 일정이면 고친다."""
    try:
        return client.insert(body)
    except AlreadyExists:
        current = client.get(body["id"])
        if current.get("status") == "cancelled" or not _same(current, body):
            return client.update(body["id"], {**body, "status": "confirmed"})
        return current


# ---------- 가짜 클라이언트 (테스트) ----------

class FakeCalendarClient:
    """메모리 캘린더. fail_next로 오류를 주입한다."""

    def __init__(self):
        self.events: dict[str, dict] = {}
        self.calls: list[str] = []
        self.fail_next: list[Exception] = []

    def _maybe_fail(self):
        if self.fail_next:
            raise self.fail_next.pop(0)

    def insert(self, body: dict) -> dict:
        self.calls.append("insert")
        self._maybe_fail()
        if body["id"] in self.events:
            raise AlreadyExists(body["id"])
        ev = {**body, "status": "confirmed", "htmlLink": f"https://calendar.example/{body['id']}"}
        self.events[body["id"]] = ev
        return ev

    def get(self, event_id: str) -> dict:
        self.calls.append("get")
        self._maybe_fail()
        return self.events[event_id]

    def update(self, event_id: str, body: dict) -> dict:
        self.calls.append("update")
        self._maybe_fail()
        ev = {**body, "htmlLink": f"https://calendar.example/{event_id}"}
        self.events[event_id] = ev
        return ev

    def delete(self, event_id: str) -> None:
        self.calls.append("delete")
        self._maybe_fail()
        self.events[event_id] = {**self.events[event_id], "status": "cancelled"}


# ---------- 구글 클라이언트 ----------

class GoogleCalendarClient:
    """google-api-python-client 래퍼. 처음 한 번 브라우저 로그인 → 토큰 파일 저장."""

    def __init__(self, calendar_id: str, client_file: Path, token_file: Path):
        self.calendar_id = calendar_id
        self.client_file = Path(client_file).expanduser()
        self.token_file = Path(token_file).expanduser()
        self._service = None

    def _creds(self):
        from google.auth.exceptions import RefreshError, TransportError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow

        creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES) if self.token_file.exists() else None
        if creds and creds.valid:
            return creds
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except (RefreshError, TransportError) as e:
                raise CalendarUnavailable(f"구글 토큰 갱신 실패: 다시 로그인이 필요합니다 ({type(e).__name__})") from e
        else:
            if not self.client_file.is_file():
                raise CalendarRefused(f"OAuth 클라이언트 파일이 없습니다: {self.client_file}")
            creds = InstalledAppFlow.from_client_secrets_file(str(self.client_file), SCOPES).run_local_server(port=0)
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        self.token_file.write_text(creds.to_json(), encoding="utf-8")
        os.chmod(self.token_file, 0o600)
        return creds

    def _events(self):
        if self._service is None:
            from googleapiclient.discovery import build

            self._service = build("calendar", "v3", credentials=self._creds(), cache_discovery=False)
        return self._service.events()

    def _run(self, make_request):
        from googleapiclient.errors import HttpError

        for attempt in range(RETRIES + 1):
            try:
                return make_request().execute()
            except HttpError as e:
                status = getattr(e, "status_code", None) or getattr(e.resp, "status", 0)
                if status == 409:
                    raise AlreadyExists(str(status)) from e
                if status == 429 or status >= 500:
                    if attempt < RETRIES:
                        time.sleep(1 + attempt)
                        continue
                    raise CalendarUnavailable(f"구글 캘린더 일시 오류 ({status})") from e
                raise CalendarRefused(f"구글 캘린더가 요청을 거부했습니다 ({status})") from e
            except (OSError, TimeoutError) as e:
                if attempt < RETRIES:
                    time.sleep(1 + attempt)
                    continue
                raise CalendarUnavailable(f"구글 캘린더에 연결할 수 없습니다 ({type(e).__name__})") from e

    def insert(self, body: dict) -> dict:
        return self._run(lambda: self._events().insert(calendarId=self.calendar_id, body=body))

    def get(self, event_id: str) -> dict:
        return self._run(lambda: self._events().get(calendarId=self.calendar_id, eventId=event_id))

    def update(self, event_id: str, body: dict) -> dict:
        return self._run(lambda: self._events().update(calendarId=self.calendar_id, eventId=event_id, body=body))

    def delete(self, event_id: str) -> None:
        self._run(lambda: self._events().delete(calendarId=self.calendar_id, eventId=event_id))


GOOGLE_LIBS = ("googleapiclient", "google_auth_oauthlib")   # pyproject [calendar] (Gmail 가져오기도 같이 쓴다)
INSTALL_HINT = 'pip install -c requirements.lock.txt -e ".[calendar]"'


def missing_google_libs() -> list[str]:
    """구글 연동에 필요한데 설치되지 않은 패키지 이름. 연동을 켰을 때만 확인한다 (CPA-107)."""
    return [m for m in GOOGLE_LIBS if importlib.util.find_spec(m) is None]


def from_env() -> CalendarClient | None:
    """CALENDAR_SYNC=google 이면 구글 클라이언트, 아니면 None(연동 꺼짐: md만)."""
    if (os.environ.get("CALENDAR_SYNC") or "").strip().lower() != "google":
        return None
    if missing := missing_google_libs():   # traceback 대신 설치 안내 (CPA-107)
        raise CalendarRefused(f"구글 캘린더 연동 라이브러리가 없습니다({', '.join(missing)}). {INSTALL_HINT}로 설치하거나 "
                              ".env의 CALENDAR_SYNC를 비우세요(그러면 md 캘린더에만 기록)")
    cal = (os.environ.get("GOOGLE_CALENDAR_ID") or "").strip()
    if not cal:
        raise CalendarRefused("CALENDAR_SYNC=google 이지만 GOOGLE_CALENDAR_ID가 비어 있습니다")
    return GoogleCalendarClient(
        cal,
        Path(os.environ.get("GOOGLE_OAUTH_CLIENT_FILE") or "~/.config/cpa/google-oauth-client.json"),
        Path(os.environ.get("GOOGLE_TOKEN_FILE") or "~/.config/cpa/google-token.json"),
    )
