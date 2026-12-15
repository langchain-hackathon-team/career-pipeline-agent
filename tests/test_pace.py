import math

from rules.pace import compute_pace, required_applications


def test_required_applications_matches_design_example():
    # 서류 30% x 1차 50% x 2차 50% x 최종 60% = 4.5%, 확신도 80% -> 35건
    assert required_applications(0.045, 0.8) == 35


def test_one_over_p_gives_only_about_65_percent():
    p = 0.045
    n = math.ceil(1 / p)
    assert 0.6 < 1 - (1 - p) ** n < 0.7


def test_design_page_default_is_unrealistic():
    # 설계안 계산기 기본값: 11주 남음, 전형 4주, 30/25/60%, 80%, 진행 중 6건, 한도 3건
    pace = compute_pace(11, 4, 0.30, 0.25, 0.60, 0.8, 6, 3)
    assert pace.total_needed == 35
    assert pace.remaining == 29
    assert round(pace.weekly_needed, 1) == 4.1
    assert pace.verdict == "unrealistic"


def test_too_late_when_process_longer_than_time_left():
    pace = compute_pace(3, 4, 0.30, 0.50, 0.60, 0.8, 0, 3)
    assert pace.verdict == "too_late"
