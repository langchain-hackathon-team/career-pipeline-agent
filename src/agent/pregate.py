"""사전 판정 2단계 (CPA-110, CPA-84의 "intake 1회만으로"): 규칙 코드만으로 답이 나오는 침묵·보류는 메인 루프 없이 끝낸다.

순서: intake 1회(메인 밖, 같은 read-only spec) → EventFacts → subagents.tools.gate()(LLM 없음) → 막히면 코드가 Decision.
- gate()는 gatekeeper의 run_gate와 같은 함수라 CPA-76·79·80 같은 새 규칙도 그대로 따라온다.
- Decision은 workspace/AGENTS.md "서브에이전트 결과 → Decision" 표의 gatekeeper 행과 같게 만든다.
- intake가 실패하거나 NEED_INFO면, 또는 gate가 NEED_INFO·통과면 아무것도 하지 않는다(메인 에이전트가 지금처럼 처리).
- E12: intake는 지금과 같은 권한(쓰기 거부, 외부 행동 도구 없음)으로만 돌고, gate에는 회사·공고·날짜 값만 넘긴다
  (suspicious_lines는 쓰지 않는다).
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, Callable

from . import prompts

# (workspace 기준 이벤트 경로, workspace, 기준일) -> (EventFacts dict | None, 사용량 dict)
FactsReader = Callable[[str, Path, date], "tuple[dict | None, dict]"]

_REVISIT = re.compile(r"재검토 (\d{4}-\d{2}-\d{2})")
SUMMARY = "사전 판정(intake 1회 + 규칙 코드): {rule} 규칙에 막혀 메인 에이전트를 부르지 않음. {reason}"


def build_intake_agent(workspace: Path):
    """메인 밖에서 돌리는 intake. spec(모델·프롬프트·권한·미들웨어·구조화 출력)은 메인 안의 intake와 같다."""
    from deepagents import create_deep_agent
    from deepagents.backends import FilesystemBackend

    from .build import _disabled_general_purpose
    from .subagents import intake

    sp = intake.spec(workspace)
    return create_deep_agent(
        model=sp["model"], tools=[], system_prompt=sp["system_prompt"],
        backend=FilesystemBackend(root_dir=Path(workspace), virtual_mode=True),
        subagents=[_disabled_general_purpose()], permissions=sp["permissions"],
        middleware=sp["middleware"], response_format=sp["response_format"], name="intake-pregate")


def usage_of(messages: list[Any]) -> dict:
    """모델 호출 수와 토큰(usage_metadata 합)."""
    calls, tin, tout = 0, 0, 0
    for m in messages or []:
        um = getattr(m, "usage_metadata", None)
        if getattr(m, "type", None) == "ai":
            calls += 1
        if um:
            tin += um.get("input_tokens", 0) or 0
            tout += um.get("output_tokens", 0) or 0
    return {"llm_calls": calls, "input_tokens": tin, "output_tokens": tout}


def make_reader(config: dict | None = None) -> FactsReader:
    """실제 intake 실행기. config(예: 평가 Recorder의 callbacks)는 invoke에 그대로 넘긴다."""
    def read(rel: str, workspace: Path, today: date) -> tuple[dict | None, dict]:
        agent = build_intake_agent(workspace)
        msg = prompts.PREGATE_INTAKE_TASK.format(path=f"/{rel}", today=today.isoformat())
        state = agent.invoke({"messages": [{"role": "user", "content": msg}]}, config or {})
        facts = state.get("structured_response")
        facts = facts.model_dump(mode="json") if hasattr(facts, "model_dump") else facts
        return (facts if isinstance(facts, dict) else None), usage_of(state.get("messages") or [])
    return read


def run_gate(rel: str, facts: dict, today: date, workspace: Path):
    """intake facts로 gatekeeper와 같은 gate()를 돌린다(LLM 없음)."""
    from .subagents.tools import gate

    return gate(facts.get("event_path") or f"/{rel}", facts.get("company_slug") or "", facts.get("job_id") or "",
                today.isoformat(), deadline=facts.get("deadline") or "", process_weeks=facts.get("process_weeks"),
                company_type=facts.get("company_type") or "", workspace=workspace)


def decide(report) -> dict | None:
    """GateReport → Decision dict. 막히지 않았거나 NEED_INFO면 None (메인 에이전트에 넘긴다).
    AGENTS.md 표: CAPACITY → DEFER(재검토 날짜), COOLDOWN + "재검토 날짜" → DEFER, 그 밖의 rule → SILENT."""
    if report.status != "OK" or not report.blocked or not report.rule:
        return None
    hit = next((c for c in reversed(report.checks) if c.blocked), None)
    reason = (hit.reason if hit else "") or report.reason
    when = _REVISIT.search(reason)
    defer = report.rule == "CAPACITY" or (report.rule == "COOLDOWN" and when is not None)
    return {"decision": "DEFER" if defer else "SILENT", "rule": report.rule, "reason": reason,
            "summary": SUMMARY.format(rule=report.rule, reason=reason),
            "evidence": [e.model_dump(mode="json") for e in report.evidence],
            "draft_paths": [], "revisit_at": when.group(1) if (defer and when) else None}
