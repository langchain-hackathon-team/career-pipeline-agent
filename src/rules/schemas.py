"""팀 공통 형식. 바꾸기 전에 역할 분담 문서를 먼저 고치고 알린다."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator

# SILENT·DEFER 사유: DUPLICATE CLOSED COOLDOWN TIMELINE CAPACITY ROLE_MISMATCH
#   INSUFFICIENT_EVIDENCE(정보가 모자라 판단 보류) USER_REJECTED(사용자가 이미 거절한 제안) NO_CHANGE(할 일 없음)
# ACT 사유: FIT(조건 맞는 공고·전형 메일) STRATEGY_SHIFT(유사 직무 확장) SCHEDULE_CONFLICT(일정 조율, CPA-40 11행)
Rule = Literal[
    "DUPLICATE", "CLOSED", "COOLDOWN", "TIMELINE",
    "CAPACITY", "ROLE_MISMATCH", "STRATEGY_SHIFT", "FIT", "SCHEDULE_CONFLICT",
    "INSUFFICIENT_EVIDENCE", "USER_REJECTED", "NO_CHANGE",
]
ACT_RULES = ("FIT", "STRATEGY_SHIFT", "SCHEDULE_CONFLICT")
REASON_MAX = 120


class Evidence(BaseModel):
    path: str          # 예: "jobs/e01.md"
    excerpt: str


class Decision(BaseModel):
    """에이전트의 최종 판단. 회귀 채점 코드가 기대 결과와 비교하고, 화면에 표시한다 (CPA-1, docs/decision-format.md).

    - rule은 항상 필수. ACT면 FIT·STRATEGY_SHIFT·SCHEDULE_CONFLICT 중 하나.
    - reason은 사용자에게 그대로 보이는 짧은 사유(승인 카드 요약·침묵 기록), summary는 내부용 상세 설명.
    """
    decision: Literal["ACT", "DEFER", "SILENT"]
    rule: Rule = Field(description="판정 사유 코드(항상 필수). ACT면 FIT·STRATEGY_SHIFT·SCHEDULE_CONFLICT 중 하나")
    reason: str = Field("", max_length=REASON_MAX,
                        description=f"사용자에게 보여 줄 사유 한두 문장({REASON_MAX}자 이내). 예: '이번 주 3/3이라 12/21(월)에 다시 볼게요'")
    summary: str = Field(description="판단 과정의 상세 설명(내부·로그용)")
    evidence: list[Evidence]
    draft_paths: list[str] = []     # workspace/drafts/ 아래 만든 파일
    revisit_at: str | None = None   # DEFER일 때 재검토 시각

    @model_validator(mode="after")
    def _act_needs_rule(self):
        if self.decision == "ACT" and self.rule not in ACT_RULES:
            raise ValueError(f"ACT면 rule은 {', '.join(ACT_RULES)} 중 하나여야 합니다: {self.rule!r}")
        return self


class GateResult(BaseModel):
    """규칙 도구 하나의 결과."""
    blocked: bool
    rule: Rule
    reason: str = ""
    evidence: str = ""


# ---------- 판단 로그 workspace/logs/decisions.jsonl 한 줄 (CPA-4, docs/decision-format.md) ----------

class DecisionLog(Decision):
    """판단 한 줄. Decision 필드 전부 + 언제·어느 이벤트·어느 실행인지."""
    kind: Literal["decision"] = "decision"
    ts: str                          # ISO 8601, 초 단위 (예: "2026-12-16T19:02:11")
    event: str                       # workspace 기준 이벤트 경로 (예: "inbox/e07.md")
    thread_id: str | None = None     # 승인 재개에 쓰는 실행 id
    trace_id: str | None = None      # LangSmith trace(루트 run) id. 추적이 꺼져 있으면 null
    by: Literal["agent", "gate"] = "agent"   # gate = 코드 규칙이 에이전트 호출 전에 끝낸 판정
    needs_human: bool = False        # DEFER 인데 자동 재검토하지 않고 사람 확인을 기다림 (다시 해도 안 되는 오류, CPA-58)


class ApprovalLog(BaseModel):
    """승인 카드 하나에 대한 사람의 결정과 실행 결과 한 줄 (거절 반복 평가용, CPA-42)."""
    kind: Literal["approval"] = "approval"
    ts: str
    event: str
    thread_id: str | None = None
    trace_id: str | None = None
    action: str                      # send_reply · add_calendar_event · submit_application ...
    args: dict = {}                  # 실제 실행에 쓴 인자 (수정했다면 수정한 값)
    choice: Literal["approve", "edit", "reject"]
    result: Literal["executed", "refused", "rejected"]   # refused = 승인했지만 실행 직전 재검증 실패
    message: str = ""                # 거절 사유 또는 재검증 실패 사유
