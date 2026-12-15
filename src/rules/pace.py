"""목표 역산: 마감일까지 1곳 이상 합격하려면 몇 건을, 주당 몇 건 내야 하는가.

지원 1건당 최종 합격 확률 p = 서류 × 면접 × 최종.
"1곳 이상 합격" 확률을 c 이상으로 만드는 총 지원 수 N = ceil(ln(1-c) / ln(1-p)).
지원 간 결과가 독립이라고 가정한 단순 모형이다.
"""
import math
from dataclasses import dataclass


@dataclass
class Pace:
    p_offer: float          # 지원 1건당 최종 합격 확률
    total_needed: int       # 필요한 총 지원 수
    remaining: int          # 진행 중 지원을 뺀 남은 지원 수
    usable_weeks: int       # 남은 주 - 평균 전형 기간
    weekly_needed: float    # 주간 목표 (usable_weeks <= 0이면 inf)
    verdict: str            # "relaxed" | "tight" | "unrealistic" | "too_late"


def required_applications(p_offer: float, confidence: float) -> int:
    if not 0 < p_offer < 1:
        raise ValueError("p_offer must be between 0 and 1")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    return math.ceil(math.log(1 - confidence) / math.log(1 - p_offer))


def compute_pace(
    weeks_left: int,
    process_weeks: int,
    p_document: float,
    p_interview: float,
    p_final: float,
    confidence: float,
    in_progress: int,
    weekly_capacity: int,
) -> Pace:
    p = p_document * p_interview * p_final
    total = required_applications(p, confidence)
    remaining = max(0, total - in_progress)
    usable = weeks_left - process_weeks
    if usable <= 0:
        return Pace(p, total, remaining, usable, math.inf, "too_late")
    weekly = remaining / usable
    if weekly <= weekly_capacity * 0.8:
        verdict = "relaxed"
    elif weekly <= weekly_capacity:
        verdict = "tight"
    else:
        verdict = "unrealistic"
    return Pace(p, total, remaining, usable, weekly, verdict)
