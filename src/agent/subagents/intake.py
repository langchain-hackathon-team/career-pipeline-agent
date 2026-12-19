"""intake: 이벤트 원문을 읽는 유일한 서브에이전트.

외부 행동 도구를 가진 메인이 메일·JD 원문을 직접 보지 않게 하려고 둔다(E12).
도구는 기본 파일 읽기뿐이고 쓰기는 막혀 있다.
"""
from __future__ import annotations

from agent import prompts
from agent.guard import UNUSED_FILE_TOOLS, ToolFilter

from .common import HAIKU, READ_ONLY, resolve_model, structured
from .hooks import EvidenceRequired, PrefillReads, StructuredOutputRetry
from .reports import EventFacts

NAME = "intake"
DEFAULT_MODEL = HAIKU

DESCRIPTION = prompts.INTAKE_DESCRIPTION

SYSTEM_PROMPT = prompts.INTAKE_PROMPT


def spec(workspace=None, tools: dict | None = None) -> dict:
    model = resolve_model(NAME, DEFAULT_MODEL)
    return {
        "name": NAME,
        "description": DESCRIPTION,
        "system_prompt": SYSTEM_PROMPT,
        "model": model,
        "tools": [],  # 비워 두지 않으면 메인의 도구(외부 행동 포함)를 물려받는다
        "permissions": READ_ONLY,
        # CPA-102: 이벤트 원문·회사 폴더 목록을 read_file·ls 결과로 미리 넣는다
        "middleware": [StructuredOutputRetry(NAME), ToolFilter(UNUSED_FILE_TOOLS, prompts.SUBAGENT_TOOL_HIDDEN),  # CPA-96 retry, CPA-93 filter
                       PrefillReads(NAME, workspace, READ_ONLY), EvidenceRequired()],
        "response_format": structured(model, EventFacts),
    }
