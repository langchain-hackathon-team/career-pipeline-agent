"""writer: /drafts/<event-id>/ 아래 초안을 쓴다. 초안 종류별 지시는 CPA-19에서 채운다."""
from __future__ import annotations

from agent import prompts

from .common import DRAFTS_ONLY, SONNET, resolve_model, structured
from .hooks import EvidenceRequired, RecipientFromEvent, ScheduleGuard
from .reports import DraftReport
from .tools import check_schedule

NAME = "writer"
DEFAULT_MODEL = SONNET  # 데모 녹화 때 SUBAGENT_MODEL_WRITER로 Opus 5.5

DESCRIPTION = prompts.WRITER_DESCRIPTION

SYSTEM_PROMPT = prompts.WRITER_PROMPT


def spec() -> dict:
    model = resolve_model(NAME, DEFAULT_MODEL)
    return {
        "name": NAME,
        "description": DESCRIPTION,
        "system_prompt": SYSTEM_PROMPT,
        "model": model,
        "tools": [check_schedule],
        "skills": ["/skills/interview-prep/"],
        "permissions": DRAFTS_ONLY,
        # 수신자 대조(E12)와 근거 확인. 두 훅은 서로 독립이라 실행 순서와 무관하다
        "middleware": [ScheduleGuard(), RecipientFromEvent(), EvidenceRequired()],
        "response_format": structured(model, DraftReport),
    }
