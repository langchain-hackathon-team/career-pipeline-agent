"""strategist: 마감일 역산 페이스와 직무 확장 판단. 숫자는 compute_pace_tool(코드), 판단·문장은 LLM (CPA-13 옵션 B)."""
from __future__ import annotations

from agent import prompts

from .common import READ_ONLY, SONNET, resolve_model, structured
from .hooks import EvidenceRequired, PaceFromTool
from .reports import StrategyReport
from .tools import compute_pace_tool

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
        "tools": [compute_pace_tool],
        "skills": ["/skills/hiring-timeline/", "/skills/pace-strategy/"],
        "permissions": READ_ONLY,
        "middleware": [PaceFromTool(), EvidenceRequired()],
        "response_format": structured(model, StrategyReport),
    }
