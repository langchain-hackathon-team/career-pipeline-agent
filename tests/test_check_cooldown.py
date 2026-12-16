"""check_cooldown (CPA-35) 단위 테스트."""
import pytest
from conftest import T, add_application, add_company, add_job, assert_valid, ok_shape, write

from rules.checks import check_cooldown


def test_cooldown_e04(ws):
    # 기본 workspace: 한빛페이 cooldown_months 6, 2026-10-20 서류 불합격
    g = ok_shape(check_cooldown("한빛페이", T))
    assert (g.blocked, g.rule) == (True, "COOLDOWN") and "2027-04-20" in g.reason
    assert g.evidence == "companies/hanbit-pay/applications/backend.md, companies/hanbit-pay/company.md"


def test_cooldown_boundary(ws):
    assert check_cooldown("hanbit-pay", "2027-04-19").blocked is True
    assert check_cooldown("hanbit-pay", "2027-04-20").blocked is False


@pytest.mark.parametrize("name", ["(주)한빛페이", "한빛페이 주식회사", "한빛 페이", "㈜한빛페이", "hanbit-pay", "Hanbit-Pay"])
def test_cooldown_company_name_variants(ws, name):
    assert check_cooldown(name, T).blocked is True


def test_cooldown_in_progress_company(ws):
    assert check_cooldown("누리랩", T).blocked is False


def test_cooldown_unknown_company_passes(ws):
    g = check_cooldown("처음보는회사", T)
    assert (g.blocked, g.rule) == (False, "COOLDOWN") and "지원 기록 없음" in g.reason


def _rejected_without_company_months(ws):
    add_job(ws, "a-corp", "backend", role="백엔드", deadline="2026-10-01", status="closed", name="에이사", type="mid")
    add_application(ws, "a-corp", "backend", result="rejected", applied="2026-10-01", updated="2026-10-20")
    assert_valid(ws)


def test_cooldown_company_md_wins_over_skill_table(ws):
    write(ws, "skills/cooldown-rules/SKILL.md", "| 회사 | 제한 개월 |\n|---|---|\n| 한빛페이 | 1 |\n| (기본값) | 1 |\n")
    assert check_cooldown("한빛페이", T).blocked is True  # company.md 6개월이 먼저


def test_cooldown_reads_skill_table_when_company_md_null(ws):
    _rejected_without_company_months(ws)
    write(ws, "skills/cooldown-rules/SKILL.md", "| 회사 | 제한 개월 |\n|---|---|\n| 에이사 | 1 |\n| (기본값) | 6 |\n")
    g = check_cooldown("에이사", T)
    assert g.blocked is False and "skills/cooldown-rules/SKILL.md" in g.evidence  # 10-20 + 1개월 = 11-20
    write(ws, "skills/cooldown-rules/SKILL.md", "| 회사 | 제한 개월 |\n|---|---|\n| (기본값) | 12 |\n")
    assert "2027-10-20" in check_cooldown("에이사", T).reason


def test_cooldown_default_six_months_when_no_table(ws):
    _rejected_without_company_months(ws)
    assert "2027-04-20" in check_cooldown("a-corp", T).reason  # 기본 workspace 스킬 표는 아직 비어 있음


def test_cooldown_zero_months(ws):
    add_company(ws, "hanbit-pay", "한빛페이", "mid", cooldown_months=0)
    assert check_cooldown("한빛페이", T).blocked is False


def test_cooldown_month_end(ws):
    add_job(ws, "b-corp", "backend", role="백엔드", deadline="2026-08-01", status="closed", name="비사", type="mid")
    add_application(ws, "b-corp", "backend", result="rejected", applied="2026-08-01", updated="2026-08-31")
    assert "2027-02-28" in check_cooldown("비사", "2026-12-14").reason  # 8/31 + 6개월 → 2/28


@pytest.mark.parametrize("company,today", [("", T), ("한빛페이", "12/14"), ("한빛페이", "2026-13-01")])
def test_cooldown_invalid_input(ws, company, today):
    g = check_cooldown(company, today)
    assert g.blocked is True and g.reason.startswith("입력 오류")


def test_cooldown_bad_company_file_fails_closed(ws):
    write(ws, "companies/hanbit-pay/company.md", "---\nname: 한빛페이\ntype: 중견\n---\n")
    g = check_cooldown("한빛페이", T)
    assert g.blocked is True and g.reason.startswith("입력 오류")
