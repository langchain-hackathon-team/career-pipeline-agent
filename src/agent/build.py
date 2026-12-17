"""에이전트 본체 (CPA-6).

create_deep_agent에 파일시스템 백엔드, 메모리(AGENTS.md), 스킬, 플래닝(write_todos), 체크포인터를 연결한다.
도구와 서브에이전트는 직접 만들지 않고 agent.tools.TOOLS, agent.subagents.build_subagents(workspace)를
가져다 넣는다. 승인 대상 도구는 interrupt_on으로 묶는다 (CPA-30).

안전장치 (CPA-30, plans/CPA-30.md):
- 메인의 파일 쓰기는 /drafts/** 만 허용. outbox·calendar·rejections 같은 상태 파일은 executor만 쓴다
- deepagents가 자동으로 붙이는 general-purpose 서브에이전트는 메인 도구를 물려받으므로, 도구 없는 같은 이름 spec으로 막는다
- 거절 기록(/my/rejections.md)을 AGENTS.md와 함께 memory로 매번 읽는다
- PipelineGuard(CPA-7): gatekeeper 차단·보류 뒤의 위임과, 이미 거절된 외부 행동 제안을 코드가 막는다 (agent/guard.py)

플래닝 (CPA-64, plans/CPA-64.md): deepagents 0.7부터 TodoListMiddleware가 opt-in이라 직접 붙인다.
메인만 계획을 세운다(서브에이전트는 한 가지 일만 해서 붙이지 않는다). 실행 기록은 agent.trace가 상태에서 뽑는다.

확인한 버전: deepagents 0.7.53, langgraph 1.3.3
참고: https://docs.langchain.com/oss/python/deepagents/customization
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends import FilesystemBackend
from langchain.agents.middleware import TodoListMiddleware
from langgraph.checkpoint.memory import MemorySaver

from agent.guard import PipelineGuard

WORKSPACE = Path(__file__).resolve().parents[2] / "workspace"

# 외부 세계에 영향을 주는 도구. 사람 승인 없이 실행되면 안 된다 (CPA-40에서 최종 확정).
APPROVAL_TOOLS = ("send_reply", "add_calendar_event", "submit_application", "propose_goal_change")

DEFAULT_MODEL = "anthropic:claude-sonnet-5-5"

MEMORY = ["/AGENTS.md", "/my/rejections.md"]

# 규칙은 선언 순서대로 첫 번째로 맞는 것이 이긴다 (subagents/common.py의 DRAFTS_ONLY와 같은 방식)
MAIN_PERMISSIONS = [
    FilesystemPermission(operations=["write"], paths=["/drafts/**"], mode="allow"),
    FilesystemPermission(operations=["write"], paths=["/**"], mode="deny"),
]
GENERAL_PURPOSE = "general-purpose"


def _disabled_general_purpose() -> dict:
    from .prompts import DISABLED_GENERAL_PURPOSE

    return {
        "name": GENERAL_PURPOSE,
        "description": DISABLED_GENERAL_PURPOSE,
        "system_prompt": DISABLED_GENERAL_PURPOSE,
        "tools": [],
        "permissions": [FilesystemPermission(operations=["write"], paths=["/**"], mode="deny")],
    }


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
    planning: bool = True,
):
    """에이전트를 만들어 돌려준다.

    - model: 생략하면 환경 변수 AGENT_MODEL("provider:model"), 없으면 DEFAULT_MODEL
    - tools / subagents: 생략하면 agent.tools.TOOLS, agent.subagents.build_subagents(workspace) (CPA-47의 서브에이전트 5개, CPA-54)
    - workspace: 에이전트가 읽고 쓰는 폴더. 경로는 이 폴더 기준 "/companies/<slug>/jobs/..." 형태로 보인다 (workspace/README.md)
    - checkpointer: 승인 재개에 필요. 생략하면 메모리 체크포인터
    - response_format: 최종 판단 형식. 보통 rules.schemas.Decision. pydantic 클래스를 넘기면 Claude 모델일 때
      ProviderStrategy(네이티브 구조화 출력)로 감싼다. Opus·Sonnet 5.5는 ToolStrategy의 강제 tool_choice를
      400으로 거부하기 때문이다(CPA-45에서 확인, subagents.common.structured와 같은 규칙). 이미 strategy면 그대로 쓴다
    - planning: True면 write_todos(TodoListMiddleware)를 붙인다. 지시문은 prompts.PLANNING_PROMPT (CPA-64)
    """
    if tools is None:
        from agent.tools import TOOLS

        tools = list(TOOLS)
    if subagents is None:
        from agent.subagents import build_subagents

        # 서브에이전트 도구·훅도 메인과 같은 workspace를 읽게 한다 (CPA-54)
        subagents = build_subagents(workspace)
    if not any(s.get("name") == GENERAL_PURPOSE for s in subagents):
        subagents = [*subagents, _disabled_general_purpose()]

    model = model or os.environ.get("AGENT_MODEL") or DEFAULT_MODEL
    if isinstance(response_format, type):
        from agent.subagents.common import structured

        response_format = structured(model, response_format)

    tool_names = {_tool_name(t) for t in tools}
    interrupt_on = {name: True for name in APPROVAL_TOOLS if name in tool_names}

    middleware = []
    if planning:
        from .prompts import PLANNING_PROMPT

        middleware.append(TodoListMiddleware(system_prompt=PLANNING_PROMPT))
    middleware.append(PipelineGuard(workspace))  # CPA-7: 계획(write_todos) 뒤에 순서·거절 가드

    return create_deep_agent(
        model=model,
        middleware=middleware,
        tools=tools,
        subagents=subagents,
        backend=FilesystemBackend(root_dir=Path(workspace), virtual_mode=True),
        memory=MEMORY,
        permissions=MAIN_PERMISSIONS,
        skills=["/skills/"],
        interrupt_on=interrupt_on or None,
        response_format=response_format,
        checkpointer=checkpointer if checkpointer is not None else MemorySaver(),
    )
