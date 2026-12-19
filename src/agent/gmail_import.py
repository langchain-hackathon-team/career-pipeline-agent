"""Gmail 채용 메일 가져오기 (CPA-63, plans/CPA-63.md Option A). 읽기만 한다.

데모 계정의 지정 라벨 메일을 workspace/inbox/gm-<메시지 id>.md 로 저장한다. 처리(판단·승인)는 기존 재생·화면이 한다.

- 범위는 `gmail.readonly` 하나(CPA-59). 메일을 보내거나 지우거나 라벨을 바꾸지 않는다.
- 본문은 저장 전에 `ingest.privacy.mask_pii`로 가린다(CPA-60). frontmatter(sender·subject)는 그대로 둔다:
  회신 받는 사람은 frontmatter의 sender에서 가져오므로(executor 재검증) 판단·회신에 영향이 없다. 원문은 디스크에 남기지 않는다.
- 중복: 같은 메시지 id의 이벤트가 inbox에 있거나, 가린 본문의 해시가 logs/seen.jsonl(처리한 원문)에 있으면 건너뛴다.
- 기본 꺼짐: 명령으로 직접 실행할 때만 동작하고, 실제 클라이언트는 GMAIL_IMPORT=on 일 때만 만든다. 테스트는 FakeGmailClient만 쓴다.
- 인증: 구글 캘린더 연동(CPA-56)의 OAuth 클라이언트를 재사용하되, 토큰은 캘린더와 따로 저장한다(GMAIL_TOKEN_FILE).

실행:
  GMAIL_IMPORT=on GMAIL_LABEL=채용 python -m agent.gmail_import [--workspace workspace] [--max 20]

환경 변수:
  GMAIL_IMPORT=on
  GMAIL_LABEL=채용                                            (가져올 라벨 이름. 받은편지함 전체를 읽지 않는다)
  GOOGLE_OAUTH_CLIENT_FILE=~/.config/cpa/google-oauth-client.json   (캘린더와 같은 클라이언트)
  GMAIL_TOKEN_FILE=~/.config/cpa/gmail-token.json            (첫 로그인 뒤 생김, 공유 금지)
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Protocol

from ingest.privacy import mask_pii
from rules.checks import find_company
from rules.workspace import body_hash
from wsformat.schema import InboxEvent
from common.console import use_utf8_output

from .calendar_sync import INSTALL_HINT, missing_google_libs

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
KST = timezone(timedelta(hours=9))
PREFIX = "gm-"          # 이벤트 id 앞머리. .gitignore 의 workspace/inbox/gm-*.md 와 맞춘다
DEFAULT_MAX = 20


class GmailRefused(Exception):
    """설정·권한 문제. 메시지는 사용자가 읽는 문장."""


class GmailClient(Protocol):
    def label_id(self, name: str) -> str | None: ...
    def list_ids(self, label_id: str, max_results: int) -> list[str]: ...
    def get(self, message_id: str) -> dict: ...


# ---------- 메시지 → 이벤트 ----------

@dataclass
class Imported:
    event_id: str
    status: str          # saved | exists | seen | empty
    subject: str = ""


def _header(msg: dict, name: str) -> str:
    for h in (msg.get("payload") or {}).get("headers") or []:
        if (h.get("name") or "").lower() == name.lower():
            return h.get("value") or ""
    return ""


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _parts(part: dict):
    yield part
    for p in part.get("parts") or []:
        yield from _parts(p)


def _html_text(text: str) -> str:
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(text)).strip()


def body_text(msg: dict) -> str:
    """text/plain 파트를 우선, 없으면 text/html을 글자만. 첨부는 읽지 않는다."""
    plain, rich = [], []
    for p in _parts(msg.get("payload") or {}):
        data = (p.get("body") or {}).get("data")
        if not data or (p.get("filename") or ""):
            continue
        mime = (p.get("mimeType") or "").lower()
        if mime == "text/plain":
            plain.append(_decode(data))
        elif mime == "text/html":
            rich.append(_html_text(_decode(data)))
    text = "\n".join(plain) if plain else "\n".join(rich)
    return text.replace("\r\n", "\n").strip() + "\n" if text.strip() else ""


def received_date(msg: dict) -> date:
    """메일 받은 날(한국 시간). Date 헤더가 없거나 틀리면 Gmail internalDate."""
    try:
        return parsedate_to_datetime(_header(msg, "Date")).astimezone(KST).date()
    except (TypeError, ValueError):
        ms = int(msg.get("internalDate") or 0)
        return datetime.fromtimestamp(ms / 1000, KST).date()


def company_of(display: str, address: str, workspace: Path) -> str:
    """회사 이름: 이미 있는 회사 폴더와 맞으면 그 이름, 아니면 보낸 사람 표시 이름에서 '채용' 같은 꼬리를 뗀 것."""
    domain = address.rsplit("@", 1)[-1].split(".")[0] if "@" in address else ""
    for key in (display, domain):
        found = find_company(key, workspace) if key else None
        if found is not None:
            return found.company.name
    return re.sub(r"\s*(채용(팀|담당)?|인사팀|HR|Recruit(ing|ment)?)\s*$", "", display, flags=re.I).strip()


def to_event(msg: dict, workspace: Path) -> tuple[InboxEvent, str]:
    """Gmail 메시지 → (frontmatter, 가린 본문)."""
    display, address = parseaddr(_header(msg, "From"))
    meta = InboxEvent(kind="mail", received=received_date(msg), company=company_of(display, address, workspace),
                      sender=address, subject=_header(msg, "Subject"))
    return meta, mask_pii(body_text(msg))


def _seen(workspace: Path) -> set[str]:
    p = workspace / "logs" / "seen.jsonl"
    if not p.is_file():
        return set()
    return {json.loads(line).get("hash") for line in p.read_text(encoding="utf-8").splitlines() if line.strip()}


def import_label(client: GmailClient, label: str, *, workspace: Path, max_results: int = DEFAULT_MAX) -> list[Imported]:
    """라벨의 메일을 inbox 이벤트로 저장한다. 이미 있거나 처리한 메일은 건너뛴다."""
    from agent import session

    ws = Path(workspace)
    lid = client.label_id(label)
    if lid is None:
        raise GmailRefused(f"Gmail에 '{label}' 라벨이 없습니다. 데모 계정에서 라벨을 만들고 채용 메일에 붙여 주세요")
    seen, out = _seen(ws), []
    for mid in client.list_ids(lid, max_results):
        eid = PREFIX + re.sub(r"[^0-9A-Za-z]", "", mid)[:24]
        if (ws / session.event_rel(eid)).exists():
            out.append(Imported(eid, "exists"))
            continue
        meta, body = to_event(client.get(mid), ws)
        if not body.strip():
            out.append(Imported(eid, "empty", meta.subject))
            continue
        if body_hash(body) in seen:
            out.append(Imported(eid, "seen", meta.subject))
            continue
        session.save_event(eid, meta, body, workspace=ws)
        out.append(Imported(eid, "saved", meta.subject))
    return out


# ---------- 클라이언트 ----------

class FakeGmailClient:
    """테스트용. 라벨 이름 → [메시지 dict] 를 그대로 돌려준다."""

    def __init__(self, labels: dict[str, list[dict]]):
        self.labels = labels
        self.calls: list[str] = []

    def label_id(self, name: str) -> str | None:
        return f"Label_{name}" if name in self.labels else None

    def list_ids(self, label_id: str, max_results: int) -> list[str]:
        self.calls.append("list")
        return [m["id"] for m in self.labels[label_id.removeprefix("Label_")]][:max_results]

    def get(self, message_id: str) -> dict:
        self.calls.append(f"get:{message_id}")
        return next(m for ms in self.labels.values() for m in ms if m["id"] == message_id)


class GoogleGmailClient:
    """실제 Gmail (gmail.readonly). 캘린더 연동과 같은 OAuth 클라이언트, 다른 토큰 파일."""

    def __init__(self, client_file: Path, token_file: Path):
        self.client_file = Path(client_file).expanduser()
        self.token_file = Path(token_file).expanduser()
        self._service = None

    def _users(self):
        if self._service is None:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build

            creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES) if self.token_file.exists() else None
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            elif not (creds and creds.valid):
                if not self.client_file.is_file():
                    raise GmailRefused(f"OAuth 클라이언트 파일이 없습니다: {self.client_file}")
                creds = InstalledAppFlow.from_client_secrets_file(str(self.client_file), SCOPES).run_local_server(port=0)
            self.token_file.parent.mkdir(parents=True, exist_ok=True)
            self.token_file.write_text(creds.to_json(), encoding="utf-8")
            os.chmod(self.token_file, 0o600)
            self._service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return self._service.users()

    def label_id(self, name: str) -> str | None:
        labels = self._users().labels().list(userId="me").execute().get("labels") or []
        return next((lb["id"] for lb in labels if lb.get("name") == name), None)

    def list_ids(self, label_id: str, max_results: int) -> list[str]:
        ids: list[str] = []
        token = None
        while len(ids) < max_results:
            res = self._users().messages().list(userId="me", labelIds=[label_id], maxResults=min(100, max_results - len(ids)),
                                                pageToken=token).execute()
            ids += [m["id"] for m in res.get("messages") or []]
            token = res.get("nextPageToken")
            if not token:
                break
        return ids[:max_results]

    def get(self, message_id: str) -> dict:
        return self._users().messages().get(userId="me", id=message_id, format="full").execute()


def from_env() -> GoogleGmailClient | None:
    """GMAIL_IMPORT=on 이면 실제 Gmail 클라이언트, 아니면 None(꺼짐)."""
    if (os.environ.get("GMAIL_IMPORT") or "").strip().lower() not in ("on", "1", "true"):
        return None
    if missing := missing_google_libs():   # traceback 대신 설치 안내 (CPA-107)
        raise GmailRefused(f"Gmail 가져오기 라이브러리가 없습니다({', '.join(missing)}). {INSTALL_HINT}로 설치해 주세요")
    return GoogleGmailClient(
        Path(os.environ.get("GOOGLE_OAUTH_CLIENT_FILE") or "~/.config/cpa/google-oauth-client.json"),
        Path(os.environ.get("GMAIL_TOKEN_FILE") or "~/.config/cpa/gmail-token.json"),
    )


def main(argv: list[str] | None = None) -> int:
    use_utf8_output()   # 한국어 Windows(cp949)에서 출력 때문에 죽지 않게 (CPA-106)
    ap = argparse.ArgumentParser(description="Gmail 채용 메일을 inbox 이벤트로 가져오기 (CPA-63, 읽기 전용)")
    ap.add_argument("--workspace", default="workspace")
    ap.add_argument("--label", default=None, help="Gmail 라벨 이름 (생략하면 GMAIL_LABEL)")
    ap.add_argument("--max", type=int, default=DEFAULT_MAX, help="한 번에 가져올 최대 메일 수")
    ap.add_argument("--env", help=".env 경로 (값은 출력하지 않는다)")
    a = ap.parse_args(argv)
    if a.env:
        from dotenv import load_dotenv

        load_dotenv(a.env, override=False)
    try:
        client = from_env()
    except GmailRefused as e:
        raise SystemExit(str(e)) from None
    if client is None:
        raise SystemExit("Gmail 가져오기가 꺼져 있습니다. GMAIL_IMPORT=on 으로 켜 주세요")
    label = a.label or os.environ.get("GMAIL_LABEL") or ""
    if not label:
        raise SystemExit("가져올 라벨이 없습니다. --label 또는 GMAIL_LABEL 을 지정해 주세요")
    try:
        results = import_label(client, label, workspace=Path(a.workspace), max_results=a.max)
    except GmailRefused as e:
        raise SystemExit(str(e)) from None
    label_ko = {"saved": "저장", "exists": "이미 있음", "seen": "이미 처리함", "empty": "본문 없음"}
    for r in results:
        print(f"{r.event_id}: {label_ko[r.status]} {r.subject}".rstrip())
    print(f"{sum(r.status == 'saved' for r in results)}건 저장 / {len(results)}건 확인 (라벨 '{label}')")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
