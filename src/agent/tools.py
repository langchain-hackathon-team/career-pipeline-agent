"""메인 에이전트 도구 (CPA-30, plans/CPA-30.md Option B).

send_reply·add_calendar_event·submit_application·propose_goal_change는 build.py가 interrupt_on으로 묶어 사람 승인 전에 멈춘다.
도구 본체는 아무것도 실행하지 않는다. 실행·재검증은 재개 직전에 agent.executor.apply가 한다.
재검증에 실패하거나 사람이 거절하면 에이전트에는 reject로 전달되고 본체는 불리지 않는다.
"""
from __future__ import annotations

from langchain_core.tools import tool

from . import prompts


@tool("send_reply", description=prompts.SEND_REPLY)
def send_reply(to: str, draft_path: str) -> str:
    return prompts.ACTION_DONE.format(name="send_reply")


@tool("add_calendar_event", description=prompts.ADD_CALENDAR_EVENT)
def add_calendar_event(date: str, kind: str, company: str, title: str,
                       start: str | None = None, end: str | None = None, end_date: str | None = None,
                       replaces_date: str | None = None) -> str:
    return prompts.ACTION_DONE.format(name="add_calendar_event")


@tool("submit_application", description=prompts.SUBMIT_APPLICATION)
def submit_application(job_path: str, draft_dir: str) -> str:
    return prompts.ACTION_DONE.format(name="submit_application")


@tool("propose_goal_change", description=prompts.PROPOSE_GOAL_CHANGE)
def propose_goal_change(field: str, value: list[str], reason: str) -> str:
    return prompts.ACTION_DONE.format(name="propose_goal_change")


TOOLS: list = [send_reply, add_calendar_event, submit_application, propose_goal_change]
