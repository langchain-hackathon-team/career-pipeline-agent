"""strategist: 마감일 역산 페이스와 직무 확장 판단. 숫자는 compute_pace_tool(코드), 판단·문장은 LLM (CPA-13 옵션 B)."""
from __future__ import annotations

from agent import prompts
from agent.guard import UNUSED_FILE_TOOLS, ToolFilter

from .common import READ_ONLY_NO_INBOX, SONNET, resolve_model, structured
from .hooks import EvidenceRequired, OverlapEvidence, PaceFromTool, StructuredOutputRetry
from .reports import StrategyReport
from .tools import make_tools

NAME = "strategist"
DEFAULT_MODEL = SONNET

DESCRIPTION = prompts.STRATEGIST_DESCRIPTION

SYSTEM_PROMPT = prompts.STRATEGIST_PROMPT


def spec(workspace=None, tools: dict | None = None) -> dict:
    tools = tools or make_tools(workspace)
    model = resolve_model(NAME, DEFAULT_MODEL)
    return {
        "name": NAME,
        "description": DESCRIPTION,
        "system_prompt": SYSTEM_PROMPT,
        "model": model,
        "tools": [tools["compute_pace_tool"]],
        "skills": ["/skills/hiring-timeline/", "/skills/pace-strategy/"],
        "permissions": READ_ONLY_NO_INBOX,
        # after_agent는 역순: EvidenceRequired → PaceFromTool → OverlapEvidence(CPA-98, USER_REJECTED 전환 뒤)
        "middleware": [StructuredOutputRetry(NAME), ToolFilter(UNUSED_FILE_TOOLS, prompts.SUBAGENT_TOOL_HIDDEN),  # CPA-96 retry, CPA-93 filter
                       OverlapEvidence(workspace), PaceFromTool(), EvidenceRequired()],
        "response_format": structured(model, StrategyReport),
    }
