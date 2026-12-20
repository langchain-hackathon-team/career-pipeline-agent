"""서브에이전트 5개 정의 (CPA-47). 명세: docs/subagents-spec.md

메인 연결(CPA-7)은 이렇게 쓴다:
    from agent.subagents import SUBAGENTS
    create_deep_agent(..., subagents=SUBAGENTS)                 # 기본 workspace
    create_deep_agent(..., subagents=build_subagents(workspace)) # 임시 폴더 (회귀·API, CPA-54)

호출 순서: intake → gatekeeper → (jd-analyst ∥ strategist) → writer
"""
from __future__ import annotations

from . import gatekeeper, intake, jd_analyst, strategist, writer

MODULES = [intake, gatekeeper, jd_analyst, strategist, writer]
SUBAGENT_MODEL_CALLS = 12   # per delegation (run). runs/eval: writer max 8, others <= 6 per event


def build_subagents(workspace=None) -> list[dict]:
    """환경 변수(SUBAGENT_MODEL 등)를 지금 값으로 읽어 spec 목록을 만든다.

    workspace: 도구·훅이 읽을 폴더(CPA-54). build_agent(workspace=...)와 같은 폴더를 넘긴다.
    None이면 환경 변수 CPA_WORKSPACE → 저장소 workspace/ 순서.
    """
    from .tools import make_tools

    from langchain.agents.middleware import ModelCallLimitMiddleware

    tools = make_tools(workspace)
    specs = [m.spec(workspace, tools) for m in MODULES]
    for s in specs:   # CPA-115: one delegation may not loop (measured max 8 calls per event, writer)
        s["middleware"] = [*s.get("middleware", []),
                           ModelCallLimitMiddleware(run_limit=SUBAGENT_MODEL_CALLS, exit_behavior="error")]
    return specs


SUBAGENTS = build_subagents()

__all__ = ["SUBAGENTS", "build_subagents"]
