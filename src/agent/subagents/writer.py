"""writer: /drafts/<event-id>/ 아래 초안을 쓴다. 초안 종류별 지시는 CPA-19에서 채운다."""
from __future__ import annotations

from agent import prompts
from agent.guard import WRITER_HIDDEN_TOOLS, ToolFilter

from .common import DRAFTS_ONLY, SONNET, resolve_model, structured
from .hooks import EvidenceRequired, PrefillReads, PrepGuard, RecipientFromEvent, ScheduleGuard, ScopeGuard, StructuredOutputRetry
from .reports import DraftReport
from .tools import make_tools

NAME = "writer"
DEFAULT_MODEL = SONNET  # 데모 녹화 때 SUBAGENT_MODEL_WRITER로 Opus 5.5

DESCRIPTION = prompts.WRITER_DESCRIPTION

SYSTEM_PROMPT = prompts.WRITER_PROMPT


def spec(workspace=None, tools: dict | None = None) -> dict:
    tools = tools or make_tools(workspace)
    model = resolve_model(NAME, DEFAULT_MODEL)
    return {
        "name": NAME,
        "description": DESCRIPTION,
        "system_prompt": SYSTEM_PROMPT,
        "model": model,
        "tools": [tools["check_schedule"], tools["find_prep_slots"]],
        "skills": ["/skills/interview-prep/"],
        "permissions": DRAFTS_ONLY,
        # 일정 조율 검사·준비 블록 검사(CPA-78)·수신자 대조(E12)·근거 확인. 훅은 서로 독립이라 실행 순서와 무관하다
        # CPA-102: 이벤트 원문과 종류별 my/ 파일(공고: resume·essays·preferences, 메일: preferences)을 미리 넣는다
        "middleware": [StructuredOutputRetry(NAME), ToolFilter(WRITER_HIDDEN_TOOLS, prompts.SUBAGENT_TOOL_HIDDEN),  # CPA-96 retry, CPA-93 filter
                       PrefillReads(NAME, workspace, DRAFTS_ONLY), ScheduleGuard(workspace), PrepGuard(workspace), RecipientFromEvent(workspace),
                       EvidenceRequired(), ScopeGuard(NAME, workspace)],  # CPA-115: no other company's files
        "response_format": structured(model, DraftReport),
    }
