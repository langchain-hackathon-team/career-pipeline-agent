"""메인 순서·안전 가드 (CPA-7 옵션 B, plans/CPA-7.md).

무엇을 부를지와 최종 Decision은 메인 LLM이 정한다. 이 미들웨어는 안전 규칙 두 개만 코드로 지킨다.

1. 차단 뒤 위임 금지: 이번 이벤트의 gatekeeper 결과(GateReport)가 없거나, 막혔거나(blocked), 보류(NEED_INFO)면
   jd-analyst·strategist·writer `task` 위임을 실행하지 않고 사유를 돌려준다. intake·gatekeeper는 항상 통과.
2. 거절한 제안 반복 금지(eval S3 3-3): 모델이 낸 외부 행동 호출이 /my/rejections.md에 있는 것(같은 이벤트·같은 행동)이면
   승인 카드가 뜨기 전에 already_rejected 호출로 바꿔 "이미 거절됨"을 알린다.
   HumanInTheLoopMiddleware는 after_model에서 멈추므로, 그보다 먼저 도는 wrap_model_call에서 바꾼다.
   실행 직전 재검증(executor.was_rejected)은 그대로 남는다(두 겹).

"이번 이벤트"는 마지막 사람 메시지 이후의 메시지다. 이벤트 id는 그 메시지의 /inbox/<event-id>.md에서 읽는다.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from . import prompts
from .executor import ACTIONS, was_rejected

GATEKEEPER = "gatekeeper"
# gatekeeper 결과가 있어야 부를 수 있는 서브에이전트
NEEDS_GATE = ("jd-analyst", "strategist", "writer")
# 거절 기록과 대조할 외부 행동. executor가 실행하는 행동과 같다
GUARDED_ACTIONS = tuple(ACTIONS)
REJECTED_TOOL = "already_rejected"

_EVENT = re.compile(r"/?inbox/([^/\s]+?)\.md")


@tool(REJECTED_TOOL, description=prompts.ALREADY_REJECTED_TOOL)
def already_rejected(action: str, event_id: str) -> str:
    return prompts.GUARD_REJECTED.format(action=action, event_id=event_id)


def _current(messages: list) -> list:
    """마지막 사람 메시지부터 끝까지 (이번 이벤트 범위)."""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[i:]
    return list(messages)


def event_id(messages: list) -> str | None:
    """이번 이벤트의 id. 사람 메시지의 /inbox/<event-id>.md에서 읽는다."""
    for m in _current(messages)[:1]:
        if isinstance(m, HumanMessage):
            found = _EVENT.search(m.text if hasattr(m, "text") else str(m.content))
            return found.group(1) if found else None
    return None


def last_gate(messages: list):
    """이번 이벤트에서 마지막으로 끝난 gatekeeper 위임의 GateReport. 없거나 읽지 못하면 None."""
    from .subagents.reports import GateReport

    current = _current(messages)
    gate_ids = {tc["id"] for m in current if isinstance(m, AIMessage) for tc in m.tool_calls
                if tc["name"] == "task" and (tc.get("args") or {}).get("subagent_type") == GATEKEEPER}
    for m in reversed(current):
        if isinstance(m, ToolMessage) and m.tool_call_id in gate_ids:
            try:
                return GateReport.model_validate_json(m.text if hasattr(m, "text") else str(m.content))
            except ValueError:
                return None
    return None


def refusal(subagent: str, messages: list) -> str | None:
    """이 위임을 막아야 하면 사유 문장, 통과면 None."""
    if subagent not in NEEDS_GATE:
        return None
    gate = last_gate(messages)
    if gate is None:
        return prompts.GUARD_NO_GATE.format(name=subagent)
    if gate.blocked:
        evidence = ", ".join(e.path for e in gate.evidence) or "없음"
        reason = next((c.reason for c in gate.checks if c.blocked), "") or gate.reason
        return prompts.GUARD_BLOCKED.format(rule=gate.rule, reason=reason, evidence=evidence)
    if gate.status != "OK":
        return prompts.GUARD_NEED_INFO.format(reason=gate.reason)
    return None


class PipelineGuard(AgentMiddleware):
    """메인 에이전트용. build_agent가 middleware로 넣는다."""

    tools = [already_rejected]

    def __init__(self, workspace: Path | str):
        super().__init__()
        self.workspace = Path(workspace)

    # ---- 1. 차단 뒤 위임 금지 ----

    def _blocked_task(self, request) -> ToolMessage | None:
        call = request.tool_call
        if call["name"] != "task":
            return None
        why = refusal((call.get("args") or {}).get("subagent_type", ""), request.state["messages"])
        if why is None:
            return None
        return ToolMessage(content=why, name="task", tool_call_id=call["id"], status="error")

    def wrap_tool_call(self, request, handler):
        return self._blocked_task(request) or handler(request)

    async def awrap_tool_call(self, request, handler):
        return self._blocked_task(request) or await handler(request)

    # ---- 2. 거절한 제안 반복 금지 ----

    def _swap_rejected(self, response, messages: list):
        eid = event_id(messages)
        if not eid:
            return response
        result = response.result if isinstance(response, ModelResponse) else [response]
        changed = False
        out = []
        for msg in result:
            if isinstance(msg, AIMessage) and msg.tool_calls:
                calls = []
                for tc in msg.tool_calls:
                    if tc["name"] in GUARDED_ACTIONS and was_rejected(self.workspace, eid, tc["name"]):
                        tc = {**tc, "name": REJECTED_TOOL, "args": {"action": tc["name"], "event_id": eid}}
                        changed = True
                    calls.append(tc)
                if changed:
                    msg = msg.model_copy(update={"tool_calls": calls})
            out.append(msg)
        if not changed:
            return response
        if isinstance(response, ModelResponse):
            return ModelResponse(result=out, structured_response=response.structured_response)
        return out[0]

    def wrap_model_call(self, request, handler):
        return self._swap_rejected(handler(request), request.state["messages"])

    async def awrap_model_call(self, request, handler):
        return self._swap_rejected(await handler(request), request.state["messages"])


# ---- CPA-92: tool filter (main), CPA-93: also subagents ----

# deepagents filesystem tools the main agent never needs: drafts are written by the writer subagent and
# searching files is the subagents' job. ls/read_file stay for the rare direct look at one file.
MAIN_HIDDEN_TOOLS = frozenset({"write_file", "edit_file", "delete", "glob", "grep"})


def _name(tool: Any) -> str | None:
    return tool.get("name") if isinstance(tool, dict) else getattr(tool, "name", None)


# CPA-93: deepagents gives every subagent all filesystem tools. Read-only subagents only use ls/read_file,
# the gatekeeper only run_gate, and the writer also write_file/edit_file to put drafts in /drafts/.
UNUSED_FILE_TOOLS = frozenset({"write_file", "edit_file", "delete", "glob", "grep"})
GATEKEEPER_HIDDEN_TOOLS = UNUSED_FILE_TOOLS | {"ls", "read_file"}
WRITER_HIDDEN_TOOLS = frozenset({"delete", "glob", "grep"})


class ToolFilter(AgentMiddleware):
    """Removes `hidden` tools from every model request so their specs do not count toward the fixed
    per-call input, and rejects a call to them at the tool boundary (same pattern as deepagents'
    _ToolExclusionMiddleware). Main uses MAIN_HIDDEN_TOOLS (CPA-92); subagents pass their own set and the
    subagent rejection message (CPA-93). Permissions stay as the second line of defense."""

    def __init__(self, hidden: frozenset[str] = MAIN_HIDDEN_TOOLS, message: str | None = None):
        super().__init__()
        self.hidden = hidden
        self.message = message or prompts.MAIN_TOOL_HIDDEN

    def _filter(self, request):
        return request.override(tools=[t for t in request.tools if _name(t) not in self.hidden])

    def wrap_model_call(self, request, handler):
        return handler(self._filter(request))

    async def awrap_model_call(self, request, handler):
        return await handler(self._filter(request))

    def _rejection(self, request) -> ToolMessage | None:
        call = request.tool_call
        if call["name"] not in self.hidden:
            return None
        return ToolMessage(content=self.message.format(name=call["name"]), name=call["name"],
                           tool_call_id=call["id"], status="error")

    def wrap_tool_call(self, request, handler):
        return self._rejection(request) or handler(request)

    async def awrap_tool_call(self, request, handler):
        return self._rejection(request) or await handler(request)
