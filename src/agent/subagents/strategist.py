"""strategist: 마감일 역산 페이스와 직무 확장 판단. 계산 도구와 기준표는 CPA-13에서 채운다."""
from __future__ import annotations

from agent import prompts

from .common import READ_ONLY, SONNET, resolve_model, structured
from .hooks import EvidenceRequired
from .reports import StrategyReport

NAME = "strategist"
DEFAULT_MODEL = SONNET

DESCRIPTION = prompts.STRATEGIST_DESCRIPTION

SYSTEM_PROMPT = prompts.STRATEGIST_PROMPT


def spec() -> dict:
    model = resolve_model(NAME, DEFAULT_MODEL)
    return {
        "name": NAME,
        "description": DESCRIPTION,
        "system_prompt": SYSTEM_PROMPT,
        "model": model,
        "tools": [],  # CPA-13에서 compute_pace_tool 추가
        "skills": ["/skills/hiring-timeline/"],
        "permissions": READ_ONLY,
        "middleware": [EvidenceRequired()],
        "response_format": structured(model, StrategyReport),
    }
