"""check_capacity (CPA-37) 단위 테스트."""
import pytest
from conftest import T, inbox_job, inbox_mail, ok_shape, set_goal, set_week, write

from rules.checks import check_capacity

W51 = [("2026-12-16", "prep", "nuri-lab", "누리랩 1차 면접 준비"), ("2026-12-17", "interview", "nuri-lab", "누리랩 1차 면접")]
FULL = W51 + [("2026-12-15", "document", "mir-soft", "미르소프트 서류"), ("2026-12-18", "test", "gana-lab", "가나랩 코딩테스트")]


def test_capacity_default_one_of_three(ws):
    # 기본 workspace W51: 준비 1 + 면접 1 → 부하 1 (준비는 안 셈)
    g = ok_shape(check_capacity(T))
    assert (g.blocked, g.rule) == (False, "CAPACITY") and "1/3" in g.reason
    assert g.evidence == "calendar/2026-W51.md, my/goal.md"


def test_capacity_e06_full(ws):
    set_week(ws, "2026-12-14", FULL)
    g = check_capacity(T)
    assert g.blocked is True and "3/3" in g.reason and "2026-12-21" in g.reason


def test_capacity_uses_today_week(ws):
    set_week(ws, "2026-12-14", FULL)
    assert check_capacity("2026-12-20").blocked is True   # 일요일, 같은 주
    g = check_capacity("2026-12-21")                      # 다음 주 파일 없음 → 부하 0
    assert g.blocked is False and "0/3" in g.reason and g.evidence == "my/goal.md"


def test_capacity_year_boundary(ws):
    # 2026-12-28 주 = ISO 2026-W53
    set_week(ws, "2026-12-28", [("2026-12-29", "document", "a", "A 서류"), ("2026-12-31", "document", "b", "B 서류"),
                                ("2027-01-02", "interview", "c", "C 면접")])
    assert (ws / "calendar" / "2026-W53.md").exists()
    assert check_capacity("2026-12-30").blocked is True


def test_capacity_reads_goal(ws):
    set_goal(ws, "weekly_capacity", 1)
    assert check_capacity(T).blocked is True


def test_capacity_invalid_today(ws):
    assert check_capacity("2026/12/14").reason.startswith("입력 오류")


def test_capacity_bad_week_file_fails_closed(ws):
    write(ws, "calendar/2026-W51.md", "---\nweek_start: 2026-12-14\nitems:\n  - {date: 2026-12-15, kind: 회의, title: x}\n---\n")
    g = check_capacity(T)
    assert g.blocked is True and g.reason.startswith("입력 오류")


def test_capacity_bad_goal_fails_closed(ws):
    set_goal(ws, "weekly_capacity", 0)
    g = check_capacity(T)
    assert g.blocked is True and g.reason.startswith("입력 오류")


# ---------- 진행 중 전형 메일은 여력과 무관 (CPA-37 완료 기준) ----------
def test_capacity_full_blocks_new_job_but_passes_in_progress_mail(ws):
    set_week(ws, "2026-12-14", FULL)
    inbox_job(ws, "e06", "미르소프트", "미르소프트 백엔드 개발자")
    assert check_capacity(T, "inbox/e06.md").blocked is True
    inbox_mail(ws, "e07")  # 코어웍스 = server 서류 진행 중
    g = ok_shape(check_capacity(T, "/inbox/e07.md"))
    assert (g.blocked, g.rule) == (False, "CAPACITY") and "코어웍스" in g.reason
    assert g.evidence == "inbox/e07.md, companies/core-works/applications/server.md"


@pytest.mark.parametrize("company", ["뉴코", "", "한빛페이"])  # 지원 기록 없음 / 회사 모름 / 불합격 회사
def test_capacity_full_blocks_mail_from_company_not_in_progress(ws, company):
    set_week(ws, "2026-12-14", FULL)
    inbox_mail(ws, "cold", company=company, subject="포지션 제안", sender="hr@newco.example")
    assert check_capacity(T, "inbox/cold.md").blocked is True


@pytest.mark.parametrize("bad", ["../my/goal.md", "inbox/없음.md", "inbox/e07.eml"])
def test_capacity_invalid_event_path(ws, bad):
    g = check_capacity(T, bad)
    assert g.blocked is True and g.reason.startswith("입력 오류")
