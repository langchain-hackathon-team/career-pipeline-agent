"""CPA-63: Gmail 채용 메일 가져오기 (읽기 전용). 실제 Gmail은 부르지 않고 가짜 클라이언트만 쓴다."""
import base64
import json
import shutil
from pathlib import Path

import pytest

from agent import gmail_import as G
from agent import session
from wsformat.check import check
from wsformat.load import read_frontmatter

REPO_WS = Path(__file__).resolve().parents[1] / "workspace"


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "workspace"
    shutil.copytree(REPO_WS, root)
    return root


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode().rstrip("=")


def message(mid: str, body: str, *, sender="코어웍스 채용팀 <recruit@core-works.example>",
            subject="[코어웍스] 1차 면접 안내", date="Mon, 14 Dec 2026 09:30:00 +0900", html: str | None = None) -> dict:
    parts = [{"mimeType": "text/plain", "body": {"data": b64(body)}}] if body else []
    if html is not None:
        parts.append({"mimeType": "text/html", "body": {"data": b64(html)}})
    parts.append({"mimeType": "application/pdf", "filename": "안내.pdf", "body": {"attachmentId": "a1"}})
    return {"id": mid, "internalDate": "1797200000000", "payload": {
        "mimeType": "multipart/mixed", "parts": parts,
        "headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}, {"name": "Date", "value": date}]}}


BODY = ("한도윤님, 서류 합격을 축하드립니다.\n1차 면접은 12월 18일(금) 14:00입니다.\n"
        "문의: 담당자 010-1234-5678, hr.kim@core-works.example\n")


def test_saves_labeled_mail_with_masked_body(ws):
    client = G.FakeGmailClient({"채용": [message("18c0ffee01", BODY)], "광고": [message("ad01", "광고 메일\n")]})
    res = G.import_label(client, "채용", workspace=ws)
    assert [(r.event_id, r.status) for r in res] == [("gm-18c0ffee01", "saved")]
    meta, body = read_frontmatter(ws / "inbox" / "gm-18c0ffee01.md")
    # frontmatter 는 그대로 (회신 받는 사람은 sender 에서 가져온다)
    assert meta["kind"] == "mail" and meta["sender"] == "recruit@core-works.example"
    assert meta["company"] == "코어웍스" and meta["subject"] == "[코어웍스] 1차 면접 안내"
    assert str(meta["received"]) == "2026-12-14"
    # 본문만 가린다. 원문 연락처는 디스크에 남지 않는다
    assert "[전화번호]" in body and "[이메일]" in body
    assert "010-1234-5678" not in body and "hr.kim@" not in body
    assert "12월 18일(금) 14:00" in body
    assert check(ws) == []
    assert "get:ad01" not in client.calls, "지정 라벨 밖의 메일은 읽지 않는다"


def test_skips_existing_and_already_processed(ws):
    client = G.FakeGmailClient({"채용": [message("m1", BODY), message("m2", "다른 메일입니다.\n")]})
    G.import_label(client, "채용", workspace=ws)
    again = G.import_label(client, "채용", workspace=ws)
    assert {r.status for r in again} == {"exists"}

    # 처리가 끝나 inbox 에서 빠졌어도, 같은 원문(가린 본문)의 해시가 seen.jsonl 에 있으면 다시 넣지 않는다
    (ws / "inbox" / "gm-m1.md").unlink()
    seen = ws / "logs" / "seen.jsonl"
    seen.parent.mkdir(parents=True, exist_ok=True)
    seen.write_text(json.dumps({"hash": G.body_hash(G.mask_pii(BODY)), "event": "inbox/gm-m1.md"}) + "\n", encoding="utf-8")
    third = {r.event_id: r.status for r in G.import_label(client, "채용", workspace=ws)}
    assert third == {"gm-m1": "seen", "gm-m2": "exists"}


def test_html_only_mail_and_empty_mail(ws):
    html = "<html><style>p{color:red}</style><p>과제 안내</p><p>마감: 12/19&nbsp;18:00</p><br>전화 02-123-4567</html>"
    client = G.FakeGmailClient({"채용": [message("h1", "", html=html), message("e1", "")]})
    res = {r.event_id: r.status for r in G.import_label(client, "채용", workspace=ws)}
    assert res == {"gm-h1": "saved", "gm-e1": "empty"}
    _, body = read_frontmatter(ws / "inbox" / "gm-h1.md")
    assert "과제 안내" in body and "마감: 12/19" in body and "<p>" not in body and "color:red" not in body
    assert "[전화번호]" in body
    assert not (ws / "inbox" / "gm-e1.md").exists()


def test_unknown_company_uses_sender_name(ws):
    client = G.FakeGmailClient({"채용": [message("u1", "안내\n", sender="스텔라랩 채용팀 <jobs@stellar-lab.example>")]})
    G.import_label(client, "채용", workspace=ws)
    assert read_frontmatter(ws / "inbox" / "gm-u1.md")[0]["company"] == "스텔라랩"


def test_missing_label_and_max_results(ws):
    client = G.FakeGmailClient({"채용": [message(f"x{i}", f"메일 {i}\n") for i in range(5)]})
    with pytest.raises(G.GmailRefused):
        G.import_label(client, "없는라벨", workspace=ws)
    assert len(G.import_label(client, "채용", workspace=ws, max_results=2)) == 2


def test_off_by_default(monkeypatch, ws):
    monkeypatch.setattr(G, "missing_google_libs", lambda: [])   # 라이브러리가 있다고 보고 설정만 검사 (CPA-107)
    monkeypatch.delenv("GMAIL_IMPORT", raising=False)
    assert G.from_env() is None
    with pytest.raises(SystemExit, match="꺼져"):
        G.main(["--workspace", str(ws), "--label", "채용"])
    monkeypatch.setenv("GMAIL_IMPORT", "on")
    assert isinstance(G.from_env(), G.GoogleGmailClient)   # 만들기만 하고 네트워크·토큰은 쓰지 않는다


def test_imported_event_is_picked_up_by_replay(ws):
    """가져온 메일은 보통 inbox 이벤트와 같아서 재생이 그대로 집는다."""
    G.import_label(G.FakeGmailClient({"채용": [message("r1", BODY)]}), "채용", workspace=ws)
    from agent import replay
    assert "gm-r1" in replay.pending_events(ws, "2026-12-14")
    assert any(e["event_id"] == "gm-r1" and "error" not in e for e in session.list_events(ws))


def test_gmail_on_without_google_libs_exits_with_install_hint(monkeypatch, tmp_path):
    """CPA-107: GMAIL_IMPORT=on인데 [calendar] 의존성이 없으면 ModuleNotFoundError 대신 설치 안내로 끝난다."""
    monkeypatch.setenv("GMAIL_IMPORT", "on")
    monkeypatch.setenv("GMAIL_LABEL", "채용")
    monkeypatch.setattr(G, "missing_google_libs", lambda: ["google_auth_oauthlib"])
    with pytest.raises(SystemExit) as e:
        G.main(["--workspace", str(tmp_path)])
    assert G.INSTALL_HINT in str(e.value) and "google_auth_oauthlib" in str(e.value)


def test_gmail_off_does_not_check_google_libs(monkeypatch):
    monkeypatch.delenv("GMAIL_IMPORT", raising=False)
    monkeypatch.setattr(G, "missing_google_libs", lambda: pytest.fail("꺼져 있으면 확인하지 않는다"))
    assert G.from_env() is None
