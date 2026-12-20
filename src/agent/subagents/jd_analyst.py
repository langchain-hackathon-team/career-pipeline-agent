"""jd-analyst: 공고 요건과 이력서를 비교한다.

요건 찾기·판정은 LLM(fit-scoring 스킬 기준), 원문 대조와 점수 합산은 FitScore 훅(코드)이 한다 (CPA-19 옵션 B).
"""
from __future__ import annotations

from agent import prompts
from agent.guard import UNUSED_FILE_TOOLS, ToolFilter

from .common import READ_ONLY, SONNET, resolve_model, structured
from .hooks import EvidenceRequired, FitScore, ScopeGuard, StructuredOutputRetry
from .reports import FitReport

NAME = "jd-analyst"
DEFAULT_MODEL = SONNET

DESCRIPTION = prompts.JD_ANALYST_DESCRIPTION

SYSTEM_PROMPT = prompts.JD_ANALYST_PROMPT


def spec(workspace=None, tools: dict | None = None) -> dict:
    model = resolve_model(NAME, DEFAULT_MODEL)
    return {
        "name": NAME,
        "description": DESCRIPTION,
        "system_prompt": SYSTEM_PROMPT,
        "model": model,
        "tools": [],  # 파일 읽기는 기본 도구. 요건 분할은 LLM이 한다(JD 형식 무관)
        "skills": ["/skills/fit-scoring/"],
        "permissions": READ_ONLY,
        "middleware": [StructuredOutputRetry(NAME), ToolFilter(UNUSED_FILE_TOOLS, prompts.SUBAGENT_TOOL_HIDDEN),  # CPA-96 retry, CPA-93 filter
                       FitScore(workspace), EvidenceRequired(), ScopeGuard(NAME, workspace)],  # CPA-115
        "response_format": structured(model, FitReport),
    }
