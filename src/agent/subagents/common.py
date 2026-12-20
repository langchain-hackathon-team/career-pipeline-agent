"""서브에이전트 공통: 모델 선택, 구조화 출력 방식, 쓰기 권한."""
from __future__ import annotations

import os

from deepagents import FilesystemPermission
from langchain.agents.structured_output import ProviderStrategy

HAIKU = "anthropic:claude-haiku-5-5"
SONNET = "anthropic:claude-sonnet-5-5"

# 판단만 하는 서브에이전트: workspace를 읽기만 한다
READ_ONLY = [FilesystemPermission(operations=["write"], paths=["/**"], mode="deny")]

# 원문(/inbox/)을 읽을 이유가 없는 판단 서브에이전트(gatekeeper·strategist): 원문 속 지시에 닿지 않게 읽기도 막는다 (CPA-115, E12)
READ_ONLY_NO_INBOX = [FilesystemPermission(operations=["read"], paths=["/inbox/**"], mode="deny"), *READ_ONLY]

# writer: /drafts/ 아래만 쓴다. 규칙은 선언 순서대로 첫 번째로 맞는 것이 이긴다
DRAFTS_ONLY = [
    FilesystemPermission(operations=["write"], paths=["/drafts/**"], mode="allow"),
    FilesystemPermission(operations=["write"], paths=["/**"], mode="deny"),
]


def resolve_model(name: str, default: str) -> str:
    """서브에이전트 모델을 정한다.

    우선순위: SUBAGENT_MODEL_<이름> → SUBAGENT_MODEL → 기본값.
    예) 회귀 실행 때 SUBAGENT_MODEL=anthropic:claude-haiku-5-5 로 전부 싸게,
        데모 때 SUBAGENT_MODEL_WRITER=anthropic:claude-opus-5-5 로 writer만 올린다.
    """
    key = "SUBAGENT_MODEL_" + name.upper().replace("-", "_")
    return os.getenv(key) or os.getenv("SUBAGENT_MODEL") or default


def structured(model, schema):
    """Claude는 네이티브 구조화 출력(ProviderStrategy)을 쓴다.

    Opus·Sonnet 5.5는 ToolStrategy가 쓰는 강제 tool_choice를 400으로 거부한다(CPA-45에서 확인).
    Claude가 아닌 모델(테스트용 가짜 모델 포함)은 langchain이 고르도록 스키마만 넘긴다.
    """
    if isinstance(model, str) and model.startswith("anthropic:"):
        return ProviderStrategy(schema)
    try:
        from langchain_anthropic import ChatAnthropic
    except ImportError:  # pragma: no cover
        return schema
    return ProviderStrategy(schema) if isinstance(model, ChatAnthropic) else schema
