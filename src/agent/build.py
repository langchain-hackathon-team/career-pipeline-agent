"""에이전트 본체 (CPA-6).

create_deep_agent에 파일시스템 백엔드, 메모리(AGENTS.md), 스킬, 체크포인터를 연결한다.
도구와 서브에이전트는 직접 만들지 않고 agent.tools.TOOLS, agent.subagents.SUBAGENTS를
가져다 넣는다 (CPA-7, Addie 담당). 승인 대상 도구는 interrupt_on으로 묶는다 (CPA-30).

확인한 버전: deepagents 0.7.53, langgraph 1.3.3
참고: https://docs.langchain.com/oss/python/deepagents/customization
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langgraph.checkpoint.memory import MemorySaver

WORKSPACE = Path(__file__).resolve().parents[2] / "workspace"

# 외부 세계에 영향을 주는 도구. 사람 승인 없이 실행되면 안 된다 (CPA-40에서 최종 확정).
APPROVAL_TOOLS = ("send_reply", "add_calendar_event", "submit_application")

DEFAULT_MODEL = "anthropic:claude-sonnet-5-5"


def _tool_name(tool: Any) -> str:
    return getattr(tool, "name", None) or getattr(tool, "__name__", "")


def build_agent(
    *,
    model: Any = None,
    tools: list | None = None,
    subagents: list | None = None,
    workspace: Path | str = WORKSPACE,
    checkpointer: Any = None,
    response_format: Any = None,
):
    """에이전트를 만들어 돌려준다.

    - model: 생략하면 환경 변수 AGENT_MODEL("provider:model"), 없으면 DEFAULT_MODEL
    - tools / subagents: 생략하면 agent.tools.TOOLS, agent.subagents.SUBAGENTS (CPA-47의 서브에이전트 5개)
    - workspace: 에이전트가 읽고 쓰는 폴더. 경로는 이 폴더 기준 "/companies/<slug>/jobs/..." 형태로 보인다 (workspace/README.md)
    - checkpointer: 승인 재개에 필요. 생략하면 메모리 체크포인터
    - response_format: 최종 판단 형식. 보통 rules.schemas.Decision. pydantic 클래스를 넘기면 Claude 모델일 때
      ProviderStrategy(네이티브 구조화 출력)로 감싼다. Opus·Sonnet 5.5는 ToolStrategy의 강제 tool_choice를
      400으로 거부하기 때문이다(CPA-45에서 확인, subagents.common.structured와 같은 규칙). 이미 strategy면 그대로 쓴다
    """
    if tools is None:
        from agent.tools import TOOLS

        tools = list(TOOLS)
    if subagents is None:
        from agent.subagents import SUBAGENTS

        subagents = list(SUBAGENTS)

    model = model or os.environ.get("AGENT_MODEL") or DEFAULT_MODEL
    if isinstance(response_format, type):
        from agent.subagents.common import structured

        response_format = structured(model, response_format)

    tool_names = {_tool_name(t) for t in tools}
    interrupt_on = {name: True for name in APPROVAL_TOOLS if name in tool_names}

    return create_deep_agent(
        model=model,
        tools=tools,
        subagents=subagents,
        backend=FilesystemBackend(root_dir=Path(workspace), virtual_mode=True),
        memory=["/AGENTS.md"],
        skills=["/skills/"],
        interrupt_on=interrupt_on or None,
        response_format=response_format,
        checkpointer=checkpointer if checkpointer is not None else MemorySaver(),
    )
