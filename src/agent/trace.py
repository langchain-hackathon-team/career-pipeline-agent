"""실행 기록 (CPA-64): 에이전트 실행이 끝난 상태에서 Deep Agents 하네스 기능을 어떻게 썼는지 뽑는다.

LLM 없이 상태(messages, todos, structured_response)만 읽는다. 뽑는 것:
- 플래닝: write_todos 호출마다의 계획 스냅숏
- 파일시스템: 읽은 파일(read_file), 둘러본 경로(ls·glob·grep), 로드한 스킬(/skills/ 아래), 쓴 초안(write_file·edit_file)
- 서브에이전트: task 호출(이름, 맡긴 일, 돌려준 status), intake가 돌려준 사실(EventFacts, 재생이 상태 파일 갱신에 씀)
- 승인: interrupt_on 도구 호출과 결과(실행·거절·실패)
- 최종 Decision

저장은 logs/runs/<event-id>.json (판단 로그 logs/decisions.jsonl 형식은 건드리지 않는다).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from agent.build import APPROVAL_TOOLS, MEMORY

READ_TOOLS = ("read_file",)
BROWSE_TOOLS = ("ls", "glob", "grep")
WRITE_TOOLS = ("write_file", "edit_file")
SUMMARY_LIMIT = 200


class TodoItem(BaseModel):
    content: str
    status: Literal["pending", "in_progress", "completed"]


class SubagentCall(BaseModel):
    name: str
    task: str = Field(description="메인이 맡긴 일 (앞부분만)")
    status: str | None = Field(default=None, description="서브에이전트 보고서의 status (OK·BLOCKED·NEED_INFO 등), 없으면 null")


class BrowseCall(BaseModel):
    tool: str
    path: str | None = None
    pattern: str | None = None


class ApprovalCall(BaseModel):
    tool: str
    args: dict[str, Any]
    outcome: Literal["executed", "rejected", "failed", "pending"]
    message: str = ""


class HarnessUsage(BaseModel):
    """하네스 기능별 사용 횟수. 설명서·화면에서 한 줄 요약에 쓴다."""

    planning_updates: int
    files_read: int
    browse_calls: int
    skills_loaded: int
    drafts_written: int
    subagent_calls: int
    approval_requests: int


class RunTrace(BaseModel):
    event_id: str
    memory: list[str] = Field(description="매번 읽히는 memory 파일 (build.MEMORY)")
    plans: list[list[TodoItem]] = Field(description="write_todos 호출마다의 계획. 마지막이 최종 계획")
    files_read: list[str]
    browsed: list[BrowseCall]
    skills: list[str]
    drafts: list[str]
    subagents: list[SubagentCall]
    approvals: list[ApprovalCall]
    decision: dict[str, Any] | None
    facts: dict[str, Any] | None = Field(default=None, description="intake가 처음 OK로 돌려준 EventFacts. 없으면 null")
    usage: HarnessUsage


def _get(message: Any, key: str, default: Any = None) -> Any:
    if isinstance(message, dict):
        return message.get(key, default)
    return getattr(message, key, default)


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return str(content)


def _short(text: str, limit: int = SUMMARY_LIMIT) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _report(content: str) -> dict | None:
    """서브에이전트 보고서(JSON). JSON 객체가 아니면 None."""
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _report_status(content: str) -> str | None:
    """서브에이전트 보고서(JSON)의 status. JSON이 아니면 None."""
    data = _report(content)
    status = (data or {}).get("status")
    return status if isinstance(status, str) else None


def _abs(path: str) -> str:
    """workspace 기준 경로를 에이전트가 보는 /로 시작하는 경로로 맞춘다 (drafts/e07/reply.md → /drafts/e07/reply.md)."""
    path = path.removeprefix("workspace/")
    return path if path.startswith("/") else "/" + path


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _decision(state: dict) -> dict[str, Any] | None:
    response = state.get("structured_response")
    if response is None:
        return None
    if hasattr(response, "model_dump"):
        return response.model_dump(mode="json")
    return dict(response) if isinstance(response, dict) else None


def summarize(state: dict, event_id: str, workspace: Path | str | None = None) -> RunTrace:
    """에이전트 상태(invoke 결과 또는 get_state().values)에서 실행 기록을 만든다.

    초안은 메인이 직접 쓴 파일, Decision.draft_paths, workspace를 주면 drafts/<event-id>/ 아래 파일까지 모은다
    (보통 초안은 writer 서브에이전트가 써서 메인 메시지에는 안 남는다).
    """
    messages = state.get("messages") or []
    results: dict[str, Any] = {}
    for message in messages:
        if _get(message, "type") == "tool":
            results[_get(message, "tool_call_id")] = message

    plans: list[list[TodoItem]] = []
    files_read: list[str] = []
    browsed: list[BrowseCall] = []
    drafts: list[str] = []
    subagents: list[SubagentCall] = []
    approvals: list[ApprovalCall] = []
    facts: dict | None = None

    for message in messages:
        if _get(message, "type") != "ai":
            continue
        for call in _get(message, "tool_calls") or []:
            name, args, call_id = call.get("name"), call.get("args") or {}, call.get("id")
            result = results.get(call_id)
            if name == "write_todos":
                plans.append([TodoItem.model_validate(t) for t in args.get("todos", [])])
            elif name in READ_TOOLS:
                files_read.append(args.get("file_path", ""))
            elif name in BROWSE_TOOLS:
                browsed.append(BrowseCall(tool=name, path=args.get("path"), pattern=args.get("pattern")))
            elif name in WRITE_TOOLS:
                drafts.append(args.get("file_path", ""))
            elif name == "task":
                content = _text(_get(result, "content", "")) if result is not None else ""
                status = _report_status(content)
                report = _report(content)
                # 처음 OK인 intake 보고서만 쓴다. 메인이 나중에 일부 필드만 다시 묻는 경우가 있다(E07)
                if (facts is None and args.get("subagent_type") == "intake" and report
                        and report.get("status") == "OK" and report.get("kind")):
                    facts = report
                subagents.append(SubagentCall(
                    name=args.get("subagent_type", ""), task=_short(args.get("description", "")), status=status,
                ))
            elif name in APPROVAL_TOOLS:
                approvals.append(_approval(name, args, result))

    if not plans and state.get("todos"):
        plans.append([TodoItem.model_validate(t) for t in state["todos"]])

    decision = _decision(state)
    drafts += [_abs(p) for p in (decision or {}).get("draft_paths") or []]
    if workspace is not None:
        folder = Path(workspace) / "drafts" / event_id
        if folder.is_dir():
            drafts += [f"/drafts/{event_id}/{f.relative_to(folder).as_posix()}" for f in sorted(folder.rglob("*")) if f.is_file()]

    files_read = _unique([p for p in files_read if p])
    skills = [p for p in files_read if p.startswith("/skills/")]
    drafts = _unique([p for p in drafts if p])
    return RunTrace(
        event_id=event_id,
        memory=list(MEMORY),
        plans=plans,
        files_read=files_read,
        browsed=browsed,
        skills=skills,
        drafts=drafts,
        subagents=subagents,
        approvals=approvals,
        decision=decision,
        facts=facts,
        usage=HarnessUsage(
            planning_updates=len(plans),
            files_read=len(files_read),
            browse_calls=len(browsed),
            skills_loaded=len(skills),
            drafts_written=len(drafts),
            subagent_calls=len(subagents),
            approval_requests=len(approvals),
        ),
    )


HITL_REJECTED = "User rejected the tool call"


def _approval(name: str, args: dict, result: Any) -> ApprovalCall:
    """승인 도구 호출의 결과.

    - 결과 메시지가 없으면 아직 승인 대기(pending)
    - 거절: langchain HumanInTheLoopMiddleware가 "User rejected the tool call ..." ToolMessage(status=error)를 남긴다.
      사람 거절과 executor 재검증 실패(executor가 reject로 바꿔 재개, CPA-30)가 모두 여기에 들어오고, 사유는 message에 남는다
    - 그 밖의 error는 도구 실행 오류(failed), 나머지는 실행됨(executed)
    """
    if result is None:
        return ApprovalCall(tool=name, args=args, outcome="pending")
    text = _text(_get(result, "content", ""))
    if _get(result, "status") == "error":
        outcome = "rejected" if text.startswith(HITL_REJECTED) else "failed"
        return ApprovalCall(tool=name, args=args, outcome=outcome, message=_short(text))
    return ApprovalCall(tool=name, args=args, outcome="executed", message=_short(text))


def render_markdown(trace: RunTrace) -> str:
    """사람이 읽는 실행 기록. 화면(CPA-26)·설명서(CPA-38)에 그대로 붙일 수 있게 쓴다."""
    u = trace.usage
    lines = [
        f"# 실행 기록: {trace.event_id}",
        "",
        "| 하네스 기능 | 사용 |",
        "| --- | --- |",
        f"| 플래닝 (write_todos) | 계획 갱신 {u.planning_updates}회 |",
        f"| 파일시스템 | 읽기 {u.files_read}개 · 탐색 {u.browse_calls}회 · 스킬 {u.skills_loaded}개 · 초안 {u.drafts_written}개 |",
        f"| 서브에이전트 (task) | {u.subagent_calls}회 |",
        f"| 승인 (interrupt_on) | {u.approval_requests}건 |",
        f"| memory | {', '.join(trace.memory)} |",
        "",
    ]
    mark = {"completed": "x", "in_progress": "~", "pending": " "}
    if trace.plans:
        # 처음 세운 계획과 마지막 상태. 모델이 끝난 항목을 지우고 다시 쓰는 경우가 있어 둘 다 보여 준다
        lines += ["## 처음 계획", ""] + [f"- [{mark[t.status]}] {t.content}" for t in trace.plans[0]] + [""]
        if len(trace.plans) > 1:
            lines += [f"## 마지막 계획 (갱신 {len(trace.plans)}회)", ""]
            lines += [f"- [{mark[t.status]}] {t.content}" for t in trace.plans[-1]] + [""]
    if trace.subagents:
        lines += ["## 서브에이전트", ""]
        lines += [f"- {s.name}: {s.status or '-'} — {s.task}" for s in trace.subagents]
        lines.append("")
    if trace.files_read:
        lines += ["## 읽은 파일", ""] + [f"- `{p}`" for p in trace.files_read] + [""]
    if trace.drafts:
        lines += ["## 쓴 초안", ""] + [f"- `{p}`" for p in trace.drafts] + [""]
    if trace.approvals:
        lines += ["## 승인 요청", ""]
        lines += [f"- {a.tool}: {a.outcome}" + (f" — {a.message}" if a.message else "") for a in trace.approvals]
        lines.append("")
    if trace.decision:
        d = trace.decision
        lines += ["## Decision", "", f"- {d.get('decision')} · {d.get('rule')}"]
        if d.get("summary"):
            lines.append(f"- {d['summary']}")
        paths = [e.get("path", "") if isinstance(e, dict) else str(e) for e in d.get("evidence") or []]
        if paths:
            lines.append(f"- 근거: {', '.join(f'`{p}`' for p in paths if p)}")
        lines.append("")
    return "\n".join(lines)


def write_trace(trace: RunTrace, workspace: Path | str) -> Path:
    """logs/runs/<event-id>.json 과 .md 로 저장하고 json 경로를 돌려준다."""
    runs = Path(workspace) / "logs" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    path = runs / f"{trace.event_id}.json"
    path.write_text(trace.model_dump_json(indent=2), encoding="utf-8")
    path.with_suffix(".md").write_text(render_markdown(trace), encoding="utf-8")
    return path
