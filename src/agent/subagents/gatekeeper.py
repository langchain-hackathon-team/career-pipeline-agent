"""gatekeeper: 침묵 규칙 검사. 판정은 run_gate(코드)가 하고, 결과는 훅이 도구 결과에서 그대로 옮긴다."""
from __future__ import annotations

from agent import prompts
from agent.guard import GATEKEEPER_HIDDEN_TOOLS, ToolFilter

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

from .common import HAIKU, READ_ONLY_NO_INBOX, resolve_model
from .reports import GateReport, require_evidence
from .tools import make_tools

NAME = "gatekeeper"
DEFAULT_MODEL = HAIKU

DESCRIPTION = prompts.GATEKEEPER_DESCRIPTION

SYSTEM_PROMPT = prompts.GATEKEEPER_PROMPT


class GateResultFromTool(AgentMiddleware):
    """gatekeeper의 최종 출력을 마지막 run_gate 도구 결과로 정한다.

    LLM이 결과를 옮겨 적다 틀릴 일을 없앤다. run_gate를 부르지 않았으면 NEED_INFO.
    """

    def after_agent(self, state, runtime):
        for msg in reversed(state["messages"]):
            if isinstance(msg, ToolMessage) and msg.name == "run_gate":
                if isinstance(msg.artifact, GateReport):
                    return {"structured_response": require_evidence(msg.artifact)}
                try:
                    return {"structured_response": require_evidence(GateReport.model_validate_json(msg.content))}
                except ValueError:
                    break
        return {"structured_response": GateReport(
            status="NEED_INFO", reason="run_gate가 호출되지 않았거나 결과를 읽지 못함", blocked=False)}


def spec(workspace=None, tools: dict | None = None) -> dict:
    tools = tools or make_tools(workspace)
    return {
        "name": NAME,
        "description": DESCRIPTION,
        "system_prompt": SYSTEM_PROMPT,
        "model": resolve_model(NAME, DEFAULT_MODEL),
        "tools": [tools["run_gate"]],
        "permissions": READ_ONLY_NO_INBOX,
        # response_format 대신 훅이 structured_response를 채운다 (모델 출력 토큰도 줄어듦)
        "middleware": [ToolFilter(GATEKEEPER_HIDDEN_TOOLS, prompts.SUBAGENT_TOOL_HIDDEN),  # CPA-93
                       GateResultFromTool()],
    }
