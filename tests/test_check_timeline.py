"""check_timeline (CPA-36) 단위 테스트. 기존 공고('<slug>/<job-id>')와 새 공고(값 직접) 두 입력."""
import pytest
from conftest import T, add_job, ok_shape, set_goal, write

from rules.checks import check_timeline


def test_timeline_e01_passes(ws):
    g = ok_shape(check_timeline("stella-lab/backend", T))
    assert (g.blocked, g.rule) == (False, "TIMELINE") and "2027-01-14" in g.reason
    assert g.evidence == "companies/stella-lab/jobs/backend.md, my/goal.md"


def test_timeline_e02_blocked_by_default_weeks(ws):
    # 대기업(large), process_weeks 없음, 스킬 표 비어 있음 → 8주. 01-18 + 8주 = 03-15 > 02-28
    g = check_timeline("daehan-group/backend", T)
    assert (g.blocked, g.rule) == (True, "TIMELINE") and "2027-03-15" in g.reason and "8주" in g.reason
    assert "companies/daehan-group/company.md" in g.evidence and "skills/hiring-timeline/SKILL.md" in g.evidence


def test_timeline_e03_personalized(ws):
    set_goal(ws, "job_search_deadline", "2027-05-31")
    assert check_timeline("daehan-group/backend", T).blocked is False


def test_timeline_exact_deadline(ws):
    set_goal(ws, "job_search_deadline", "2027-01-14")
    assert check_timeline("stella-lab/backend", T).blocked is False
    set_goal(ws, "job_search_deadline", "2027-01-13")
    assert check_timeline("stella-lab/backend", T).blocked is True


@pytest.mark.parametrize("job_id", ["stella-lab/backend", "/stella-lab/backend", "companies/stella-lab/jobs/backend.md",
                                    "stella-lab/backend.md"])
def test_timeline_job_id_forms(ws, job_id):
    assert check_timeline(job_id, T).blocked is False


def test_timeline_same_job_id_in_other_companies(ws):
    # backend 가 bada-soft·hanbit-pay·nuri-lab 에 모두 있음 → slug 로 구분
    assert "2026-12-07" in check_timeline("nuri-lab/backend", T).reason   # 마감 지남
    assert check_timeline("core-works/server", T).rule == "TIMELINE"


def test_timeline_deadline_passed_is_closed(ws):
    g = check_timeline("stella-lab/backend", "2026-12-25")
    assert (g.blocked, g.rule) == (True, "CLOSED") and g.evidence == "companies/stella-lab/jobs/backend.md"


def test_timeline_skill_table_overrides_default(ws):
    write(ws, "skills/hiring-timeline/SKILL.md", "| 유형 | 보통 기간 | 코드 사용값(주) |\n|---|---|---|\n| large | 공채 | 5 |\n| (기본값) | | 4 |\n")
    assert check_timeline("daehan-group/backend", T).blocked is False  # 01-18 + 5주 = 02-22


def test_timeline_rolling_deadline(ws):
    add_job(ws, "gana-lab", "backend", role="백엔드", deadline=None, name="가나랩", type="startup")
    g = check_timeline("gana-lab/backend", T)
    assert (g.blocked, g.rule) == (False, "TIMELINE") and "2027-01-11" in g.reason  # 상시 → 오늘 + 4주


# ---------- 새 공고: 회사 폴더로 옮기기 전, intake 가 뽑은 값으로 ----------
def test_timeline_new_job_values(ws):
    g = ok_shape(check_timeline("", T, deadline="2027-01-18", company_type="large"))
    assert (g.blocked, g.rule) == (True, "TIMELINE") and "2027-03-15" in g.reason
    assert check_timeline("", T, deadline="2026-12-24", process_weeks=3).blocked is False
    assert check_timeline("", T, deadline=None, company_type="startup").blocked is False  # 상시
    assert check_timeline("", T, deadline="2026-12-01", company_type="mid").rule == "CLOSED"


@pytest.mark.parametrize("kw", [{}, {"deadline": "다음달쯤"}, {"deadline": "2026-12-31", "process_weeks": -1},
                                {"deadline": "2026-12-31", "process_weeks": "3주"}])
def test_timeline_new_job_bad_values(ws, kw):
    g = check_timeline("", T, **kw)
    assert g.blocked is True and g.reason.startswith("입력 오류")


@pytest.mark.parametrize("bad", ["../my/goal", "없는공고", "nuri-lab/없음", "e01", "a/b/c", "nuri-lab/frontend"])
def test_timeline_invalid_job_id(ws, bad):
    g = check_timeline(bad, T)
    assert g.blocked is True and g.reason.startswith("입력 오류")


def test_timeline_bad_goal_fails_closed(ws):
    set_goal(ws, "job_search_deadline", "내년 봄")
    g = check_timeline("stella-lab/backend", T)
    assert g.blocked is True and g.reason.startswith("입력 오류")
