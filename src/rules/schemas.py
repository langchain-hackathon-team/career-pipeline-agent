"""팀 공통 형식. 바꾸기 전에 역할 분담 문서를 먼저 고치고 알린다."""
from typing import Literal

from pydantic import BaseModel

Rule = Literal[
    "DUPLICATE", "CLOSED", "COOLDOWN", "TIMELINE",
    "CAPACITY", "ROLE_MISMATCH", "STRATEGY_SHIFT", "FIT",
]


class Evidence(BaseModel):
    path: str          # 예: "jobs/e01.md"
    excerpt: str


class Decision(BaseModel):
    """에이전트의 최종 판단. 회귀 채점 코드가 기대 결과와 비교하고, 화면에 표시한다."""
    decision: Literal["ACT", "DEFER", "SILENT"]
    rule: Rule | None
    summary: str
    evidence: list[Evidence]
    draft_paths: list[str] = []     # workspace/drafts/ 아래 만든 파일
    revisit_at: str | None = None   # DEFER일 때 재검토 시각


class GateResult(BaseModel):
    """규칙 도구 하나의 결과."""
    blocked: bool
    rule: Rule
    reason: str = ""
    evidence: str = ""
