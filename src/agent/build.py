"""에이전트 본체 (CPA-6).

create_deep_agent에 파일시스템 백엔드, 메모리(AGENTS.md), 플래닝(write_todos), 체크포인터를 연결한다.
도구와 서브에이전트는 직접 만들지 않고 agent.tools.TOOLS, agent.subagents.build_subagents(workspace)를
가져다 넣는다. 승인 대상 도구는 interrupt_on으로 묶는다 (CPA-30).

안전장치 (CPA-30, plans/CPA-30.md):
- 메인의 파일 쓰기는 /drafts/** 만 허용. outbox·calendar·rejections 같은 상태 파일은 executor만 쓴다
- deepagents가 자동으로 붙이는 general-purpose 서브에이전트는 메인 도구를 물려받으므로, 도구 없는 같은 이름 spec으로 막는다
- memory는 AGENTS.md뿐이다. 거절 기록(/my/rejections.md)은 매번 싣지 않고, 세션이 이벤트 회사의 행만 첫 메시지에 넣는다 (CPA-90)
- PipelineGuard(CPA-7): gatekeeper 차단·보류 뒤의 위임과, 이미 거절된 외부 행동 제안을 코드가 막는다 (agent/guard.py)

메인 고정분 축소 (CPA-92, plans/CPA-92.md): 메인 호출마다 붙는데 메인이 쓰지 않는 것을 뺀다.
- ToolFilter: write_file·edit_file·delete·glob·grep 명세를 메인 요청에서 빼고 호출도 거부한다(ls·read_file은 남김)
- memory 틀: 같은 이름의 MemoryMiddleware로 기본 슬롯을 바꿔 <memory_guidelines>를 뺀다(prompts.MAIN_MEMORY_PROMPT)
- 메인 skills 없음: 스킬은 서브에이전트 spec의 skills로 각자 붙는다(fork가 아니면 부모 스킬을 물려받지 않음)

플래닝 (CPA-64, plans/CPA-64.md): deepagents 0.7부터 TodoListMiddleware가 opt-in이라 직접 붙인다.
메인만 계획을 세운다(서브에이전트는 한 가지 일만 해서 붙이지 않는다). 실행 기록은 agent.trace가 상태에서 뽑는다.

확인한 버전: deepagents 0.7.53, langgraph 1.3.3
참고: https://docs.langchain.com/oss/python/deepagents/customization
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends import FilesystemBackend
from deepagents.middleware.memory import MemoryMiddleware
from langchain.agents.middleware import ModelCallLimitMiddleware, TodoListMiddleware
from langgraph.checkpoint.memory import MemorySaver

from agent import prompts
from agent.guard import PipelineGuard, ToolFilter
from common.paths import WORKSPACE


# 외부 세계에 영향을 주는 도구. 사람 승인 없이 실행되면 안 된다 (CPA-40에서 최종 확정).
APPROVAL_TOOLS = ("send_reply", "add_calendar_event", "submit_application", "propose_goal_change")

DEFAULT_MODEL = "anthropic:claude-sonnet-5-5"

MEMORY = ["/AGENTS.md"]

# 실행 예산 (CPA-115): 이벤트 하나(= thread 하나, 재개 포함)에서 메인 모델 호출 상한.
# 실측(runs/eval 212건) 메인 p95 11 · 최대 13 → 약 2배. 넘으면 예외 → replay 는 DEFER(다음날), 화면은 오류 안내.
MAIN_MODEL_CALLS = 25


def prompt_version() -> str:
    """프롬프트 버전 = 프롬프트 상수 + AGENTS.md + 스킬 본문의 sha256 앞 8자리 (CPA-44).

    사람이 번호를 올리지 않아도 프롬프트가 바뀌면 값이 바뀐다. 시나리오는 workspace를 임시 폴더에 복사하므로
    런타임 workspace가 아니라 레포 원본으로 계산한다. prompts.py 주석만 고치면 바뀌지 않는다."""
    h = hashlib.sha256()
    for name in sorted(n for n in vars(prompts) if n.isupper() and isinstance(getattr(prompts, n), str)):
        h.update(f"{name}\0{getattr(prompts, name)}\0".encode())
    for f in [WORKSPACE / "AGENTS.md", *sorted((WORKSPACE / "skills").glob("*/SKILL.md"))]:
        h.update(f"{f.relative_to(WORKSPACE)}\0".encode() + f.read_bytes())
    return h.hexdigest()[:8]

# 규칙은 선언 순서대로 첫 번째로 맞는 것이 이긴다 (subagents/common.py의 DRAFTS_ONLY와 같은 방식)
# 메인은 이벤트 원문을 읽지 않는다(intake의 EventFacts만 봄, E12). 지시문뿐 아니라 코드로도 막는다 (CPA-115)
MAIN_PERMISSIONS = [
    FilesystemPermission(operations=["read"], paths=["/inbox/**"], mode="deny"),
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
    - checkpointer: 승인 재개에 필요. 생략하면 MemorySaver(테스트·한 프로세스 안 실험용, 재시작하면 승인 대기를 잃음).
      앱·재생(agent.session)은 영속 checkpointer session.sqlite_checkpointer(logs/checkpoints.sqlite)를 넘긴다.
      끝난 thread는 session.prune_checkpoints가 지운다 (CPA-91)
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

    backend = FilesystemBackend(root_dir=Path(workspace), virtual_mode=True)
    middleware = []
    if planning:
        from .prompts import PLANNING_PROMPT

        middleware.append(TodoListMiddleware(system_prompt=PLANNING_PROMPT))
    middleware.append(ModelCallLimitMiddleware(thread_limit=MAIN_MODEL_CALLS, exit_behavior="error"))  # CPA-115
    middleware.append(PipelineGuard(workspace))  # CPA-7: 계획(write_todos) 뒤에 순서·거절 가드
    middleware.append(ToolFilter())  # CPA-92
    # CPA-92: same name as the default, so it takes the memory slot in place (keeps the cache breakpoint)
    middleware.append(MemoryMiddleware(backend=backend, sources=MEMORY, add_cache_control=True,
                                       system_prompt=prompts.MAIN_MEMORY_PROMPT))

    return create_deep_agent(
        model=model,
        middleware=middleware,
        tools=tools,
        subagents=subagents,
        backend=backend,
        memory=MEMORY,
        permissions=MAIN_PERMISSIONS,
        interrupt_on=interrupt_on or None,
        response_format=response_format,
        checkpointer=checkpointer if checkpointer is not None else MemorySaver(),   # test-only default
    )
