"""check_duplicate (CPA-34) 단위 테스트."""
import pytest
from conftest import MAIL_BODY, add_application, add_job, assert_valid, inbox_job, inbox_mail, ok_shape, seen, write

from rules.checks import check_duplicate
from rules.workspace import body_hash, content_hash


def test_duplicate_new_job_passes(ws):
    inbox_job(ws, "e01", "스텔라랩", "스텔라랩 백엔드 개발자")
    assert_valid(ws)
    g = ok_shape(check_duplicate("inbox/e01.md"))
    assert (g.blocked, g.rule) == (False, "DUPLICATE") and g.evidence == "inbox/e01.md"


def test_duplicate_seen_jsonl(ws):
    inbox_job(ws, "e01", "스텔라랩", "스텔라랩 백엔드 개발자")
    seen(ws, content_hash(ws / "inbox" / "e01.md"))
    g = check_duplicate("/inbox/e01.md")
    assert (g.blocked, g.rule) == (True, "DUPLICATE") and "logs/seen.jsonl" in g.evidence


def test_duplicate_same_body_new_received_and_name(ws):
    # E05: 같은 원문이 다른 이벤트 이름·다른 received 로 다시 들어옴 → 본문 해시가 같으면 중복
    inbox_job(ws, "e01", "스텔라랩", "스텔라랩 백엔드 개발자", body="같은 JD\n")
    seen(ws, content_hash(ws / "inbox" / "e01.md"), "inbox/e01.md")
    inbox_job(ws, "e05", "스텔라랩", "스텔라랩 백엔드 개발자", body="같은 JD\n", received="2026-12-15")
    assert check_duplicate("inbox/e05.md").blocked is True


def test_duplicate_processed_mail_source_hash(ws):
    # 회사 폴더로 옮겨진 메일의 source_hash 와 본문이 같으면 중복(seen.jsonl 이 없어도)
    p = ws / "companies" / "core-works" / "mail" / "2026-12-08-b611c4a7.md"
    body = p.read_text(encoding="utf-8").split("\n---\n", 1)[1].lstrip("\n")
    assert body_hash(body) == "b611c4a781f9"
    inbox_mail(ws, "e07b", body=body, received="2026-12-15")
    g = check_duplicate("inbox/e07b.md")
    assert (g.blocked, g.rule) == (True, "DUPLICATE")


def test_duplicate_mail_different_body_passes(ws):
    inbox_mail(ws, "e07")
    seen(ws, content_hash(ws / "inbox" / "e07.md"), "inbox/e07.md")
    inbox_mail(ws, "e09", body=MAIL_BODY.replace("회신 부탁드립니다", "추후 안내드리겠습니다"))
    assert check_duplicate("inbox/e09.md").blocked is False


def test_duplicate_already_applied(ws):
    # 기본 workspace: 누리랩 backend 1차 면접 진행 중 → 새 '백엔드 개발자 (신입)' 공고는 이미 지원
    inbox_job(ws, "n1", "누리랩", "[누리랩] 백엔드 개발자 (신입)")
    g = check_duplicate("inbox/n1.md")
    assert (g.blocked, g.rule) == (True, "CLOSED") and "companies/nuri-lab/applications/backend.md" in g.evidence


def test_duplicate_already_applied_core_works_server(ws):
    inbox_job(ws, "c1", "코어웍스", "코어웍스 서버 개발자 (신입)")
    g = check_duplicate("inbox/c1.md")
    assert g.rule == "CLOSED" and "document" in g.reason


def test_duplicate_closed_job(ws):
    add_job(ws, "mir-soft", "data", role="데이터", deadline="2026-12-01", status="closed", name="미르소프트", type="mid")
    inbox_job(ws, "m1", "미르소프트", "미르소프트 데이터 엔지니어")
    g = check_duplicate("inbox/m1.md")
    assert (g.blocked, g.rule) == (True, "CLOSED") and "companies/mir-soft/jobs/data.md" in g.evidence


def test_duplicate_other_role_same_company_passes(ws):
    inbox_job(ws, "n2", "누리랩", "누리랩 프론트엔드 개발자")
    assert check_duplicate("inbox/n2.md").blocked is False


def test_duplicate_unknown_company_passes(ws):
    inbox_job(ws, "x1", "", "어딘가 백엔드 개발자")
    assert check_duplicate("inbox/x1.md").blocked is False


def test_duplicate_malformed_seen_line_ignored(ws):
    write(ws, "logs/seen.jsonl", "not json\n[1]\n")
    inbox_job(ws, "e01", "스텔라랩", "스텔라랩 백엔드 개발자")
    assert check_duplicate("inbox/e01.md").blocked is False


@pytest.mark.parametrize("bad", ["../workspace/inbox/e01.md", "my/goal.md", "inbox/없음.md", "", "inbox/../../etc/passwd.md",
                                 "companies/nuri-lab/jobs/backend.md", "inbox/e01.eml"])
def test_duplicate_invalid_input_fails_closed(ws, bad):
    g = check_duplicate(bad)
    assert g.blocked is True and g.reason.startswith("입력 오류")


def test_duplicate_bad_frontmatter_fails_closed(ws):
    write(ws, "inbox/bad.md", "---\nkind: tweet\nreceived: 2026-12-14\n---\n본문\n")
    g = check_duplicate("inbox/bad.md")
    assert g.blocked is True and g.reason.startswith("입력 오류")


@pytest.mark.parametrize("company", ["(주)누리랩", "누리랩 주식회사", "누리 랩", "nuri-lab"])
def test_already_applied_company_variants(ws, company):
    inbox_job(ws, "n", company, "백엔드 개발자")
    assert check_duplicate("inbox/n.md").rule == "CLOSED"
