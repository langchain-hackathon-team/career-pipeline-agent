"""이벤트 하나를 '실행 → 승인 대기에서 멈춤 → 결정 받아 재개'로 나눠 돌린다 (CPA-50).

Streamlit 앱(CPA-24·25)과 메일 워커가 이 모듈의 함수를 같은 프로세스에서 바로 부른다. HTTP 서버는 없다(12/16 결정).
replay.handle_event(CLI, CPA-8)는 한 번에 끝까지 돌지만, 화면은 승인 버튼을 누를 때까지 기다려야 한다.
그래서 멈춘 지점을 저장하고(logs/pending/<event-id>.json + LangGraph checkpointer), 나중에 같은 thread로 재개한다.

- 에이전트는 agent_factory(workspace, checkpointer)로 받는다. 기본값은 agent.build.build_agent(CPA-6).
- 승인 형식은 deepagents HITL(batched): 인터럽트 value = {"action_requests": [...]},
  재개 = Command(resume={"decisions": [{"type": "approve"} | {"type": "edit", "edited_action": {...}} |
  {"type": "reject", "message": ...}]}).
- 이 모듈은 판단·검증을 하지 않는다. 침묵 규칙은 gatekeeper(PR #9), 실행 전 검증은 도구·Action Executor 몫이다.
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

import yaml

from rules import workspace as rules_ws
from rules.checks import check_duplicate, read_event, why_now
from wsformat.load import FormatError, read_frontmatter
from wsformat.schema import InboxEvent

from . import executor, prompts
from .subagents.hooks import track_retries

EVENT_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
AgentFactory = Callable[[Path, Any], Any]
# 실행·재개는 같은 workspace 파일을 고치므로 한 번에 하나씩 (Streamlit 재실행·워커 스레드 대비)
_LOCK = threading.Lock()


def event_rel(event_id: str) -> str:
    if not EVENT_ID.match(event_id or ""):
        raise ValueError("event_id 는 영문·숫자·-·_ 64자 이하")
    return f"inbox/{event_id}.md"


def pending_path(workspace: Path, event_id: str) -> Path:
    event_rel(event_id)
    return Path(workspace) / "logs" / "pending" / f"{event_id}.json"


# ---------- inbox (메일 워커·화면이 이벤트를 넣는 곳) ----------

def save_event(event_id: str, meta: dict | InboxEvent, body: str, *, workspace: Path) -> str:
    """inbox/<event-id>.md 로 저장한다 (frontmatter = InboxEvent, 본문 = 원문). 이미 있으면 FileExistsError."""
    rel = event_rel(event_id)
    ev = meta if isinstance(meta, InboxEvent) else InboxEvent(**meta)   # 형식이 틀리면 ValidationError
    if not body.strip():
        raise ValueError("본문이 비어 있음")
    p = Path(workspace) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    text = "---\n" + yaml.safe_dump(ev.model_dump(mode="json"), allow_unicode=True, sort_keys=False) + "---\n" + body
    with open(p, "x", encoding="utf-8") as f:   # 'x': 같은 id 를 두 번 쓰지 않는다
        f.write(text)
    return rel


def list_events(workspace: Path) -> list[dict]:
    """inbox 이벤트 목록. 형식이 틀린 파일은 error 칸으로 보여 준다(건너뛰지 않음)."""
    out = []
    for p in sorted((Path(workspace) / "inbox").glob("*.md")):
        row = {"event_id": p.stem, "path": f"inbox/{p.name}"}
        try:
            row.update(InboxEvent(**read_frontmatter(p)[0]).model_dump(mode="json"))
        except (FormatError, ValueError) as e:
            row["error"] = str(e).splitlines()[0]
        out.append(row)
    return out


# ---------- 읽기 (타임라인·침묵 기록·초안 보기) ----------

def read_decisions(workspace: Path, kind: str | None = None, event: str | None = None) -> list[dict]:
    """logs/decisions.jsonl 을 시간순으로. kind = decision | approval, event = inbox/<id>.md"""
    rows = rules_ws.read_jsonl("logs/decisions.jsonl", workspace)   # skips a torn line instead of failing (CPA-118)
    return [r for r in rows if (kind is None or r.get("kind") == kind) and (event is None or r.get("event") == event)]


def read_drafts(event_id: str, *, workspace: Path) -> dict[str, str]:
    """drafts/<event-id>/ 아래 초안 {상대 경로: 본문}. 승인 카드는 이 본문을 읽기 전용으로 보여 준다."""
    event_rel(event_id)
    d = Path(workspace) / "drafts" / event_id
    if not d.is_dir():
        return {}
    return {str(f.relative_to(d)): f.read_text(encoding="utf-8") for f in sorted(d.rglob("*")) if f.is_file()}


# ---------- 승인 대기 ----------

def list_pending(workspace: Path) -> list[dict]:
    d = Path(workspace) / "logs" / "pending"
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.json"))] if d.is_dir() else []


_CHECKPOINTERS: dict[Path, Any] = {}


def sqlite_checkpointer(workspace: Path):
    """승인 대기를 앱 재시작 뒤에도 이어 가기 위한 영속 checkpointer (logs/checkpoints.sqlite). workspace 마다 하나."""
    key = Path(workspace).resolve()
    if key not in _CHECKPOINTERS:
        _CHECKPOINTERS[key] = _new_sqlite_checkpointer(key)
    return _CHECKPOINTERS[key]


def _new_sqlite_checkpointer(workspace: Path):
    import sqlite3

    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from langgraph.checkpoint.sqlite import SqliteSaver

    p = Path(workspace) / "logs" / "checkpoints.sqlite"
    p.parent.mkdir(parents=True, exist_ok=True)
    # 구조화 출력(Decision)이 체크포인트에 저장되므로 복원을 명시적으로 허용한다 (langgraph 경고·향후 차단 대비)
    serde = JsonPlusSerializer(allowed_msgpack_modules=[("rules.schemas", "Decision"), ("rules.schemas", "Evidence")])
    return SqliteSaver(sqlite3.connect(p, check_same_thread=False), serde=serde)


def prune_checkpoints(workspace: Path, checkpointer: Any = None) -> int:
    """승인 대기(logs/pending/*.json)에 없는 체크포인트 thread를 모두 지운다 (CPA-91). 지운 thread 수를 돌려준다.

    record_trace(CPA-64)가 끝난 thread를 get_state로 다시 읽으므로 반드시 그 뒤에 부른다. 멱등이라 여러 번 불러도 된다.
    서브에이전트 체크포인트도 같은 thread_id(다른 checkpoint_ns)로 저장돼 함께 지워진다.
    알려진 한계: _LOCK은 프로세스 안에서만 잡힌다. 같은 workspace를 두 프로세스가 동시에 돌리는 구성은 지원하지 않는다.
    """
    cp = checkpointer if checkpointer is not None else sqlite_checkpointer(workspace)
    with _LOCK:   # never delete a thread that is still running in this process
        keep = {p.get("thread_id") for p in list_pending(workspace)}
        threads = {c.config["configurable"]["thread_id"] for c in cp.list(None)}
        stale = sorted(threads - keep)
        for tid in stale:
            cp.delete_thread(tid)
    return len(stale)


def executed_actions(workspace: Path, pend: dict) -> list[str]:
    """이 승인 대기(thread)에서 이미 실행된 외부 행동 이름. 판단 로그의 approval 줄(result=executed)로 본다."""
    return [r.get("action") for r in read_decisions(workspace, kind="approval", event=pend["event"])
            if r.get("thread_id") == pend.get("thread_id") and r.get("result") == "executed"]


def drop_pending(workspace: Path, event_id: str) -> list[str]:
    """승인 대기를 버린다(재개가 실패했거나 체크포인트를 잃은 경우, CPA-117). 이미 실행된 행동 이름을 돌려준다.
    체크포인트 thread는 승인 대기에서 빠졌으므로 다음 prune_checkpoints 가 지운다. 실행은 하지 않는다."""
    pp = pending_path(workspace, event_id)
    try:
        pend = json.loads(pp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pend = {}
    pp.unlink(missing_ok=True)
    return executed_actions(workspace, pend) if pend.get("event") else []


def default_agent_factory(workspace: Path, checkpointer: Any):
    from rules.schemas import Decision

    from .build import build_agent

    return build_agent(workspace=workspace, checkpointer=checkpointer, response_format=Decision)


def _approvals(interrupts) -> list[dict]:
    """인터럽트 → 승인 카드 목록. index 는 decisions 순서와 같다."""
    out: list[dict] = []
    for it in interrupts or []:
        value = getattr(it, "value", it)
        reqs = value.get("action_requests", []) if isinstance(value, dict) else []
        for r in reqs:
            out.append({"index": len(out), "name": r.get("name"), "args": r.get("args", {}), "description": r.get("description", "")})
    return out


def _decision(state: dict) -> dict | None:
    d = (state or {}).get("structured_response")
    if d is None:
        return None
    return d.model_dump() if hasattr(d, "model_dump") else dict(d)


def _result(status: str, pend: dict, state: dict | None, approvals: list[dict], decision: dict | None = None) -> dict:
    if status == "done" and decision is None:
        decision = _decision(state)
    return {"status": status, "event": pend["event"], "event_id": pend["event_id"], "thread_id": pend["thread_id"],
            "approvals": approvals, "decision": decision if status == "done" else None, "history": pend["history"]}


def _task_reports(state: dict | None) -> list[dict]:
    """이번 실행에서 서브에이전트(task)가 돌려준 보고서(JSON) 목록, 순서대로."""
    out = []
    for m in (state or {}).get("messages") or []:
        if getattr(m, "type", None) != "tool" or getattr(m, "name", None) != "task":
            continue
        try:
            report = json.loads(m.content if isinstance(m.content, str) else "")
        except (TypeError, ValueError):
            continue
        if isinstance(report, dict):
            out.append(report)
    return out


CARD_REASONS_MAX = 5


def card_slots(state: dict | None) -> dict | None:
    """승인 대기 카드의 회신 초안에 들어간 대체 일시와 그 회사 slug (안내서 M4: 발송 직전 재검증용).
    마지막 writer 보고서의 slots, 회사는 intake 보고서의 company_slug. 대체 일시가 없으면 None."""
    reports = _task_reports(state)
    slots = next((r["slots"] for r in reversed(reports) if r.get("draft_paths") and r.get("slots")), None)
    if not slots:
        return None
    company = next((r.get("company_slug") or "" for r in reports if "company_slug" in r), "")
    return {"slots": [{k: s.get(k) for k in ("date", "start", "end")} for s in slots], "company": company}


def card_reasons(state: dict | None) -> list[str]:
    """승인 카드의 "이렇게 판단했어요" 줄 (H3, CPA-40 4절: 카드에 근거). 서브에이전트 보고서에 이미 있는 값만 옮긴다(LLM 없음).
    합격 확률·% 표현은 넣지 않는다(CPA-39). 보고서가 없으면 빈 목록."""
    lines: list[str] = []
    for r in _task_reports(state):
        if "checks" in r:                                   # GateReport: 통과한 전형 기간·여력 계산
            for c in r.get("checks") or []:
                if isinstance(c, dict) and not c.get("blocked") and c.get("reason"):
                    if c.get("rule") == "TIMELINE":
                        lines.append(f"전형 기간: {c['reason']}")
                    elif c.get("rule") == "CAPACITY":
                        lines.append(f"이번 주 여력: {c['reason']}")
        elif "score" in r and "items" in r:                 # FitReport
            missing = [str(x) for x in (r.get("missing") or [])][:3]
            lines.append(f"적합도 {r.get('score', 0)}점" + (f" · 부족: {', '.join(missing)}" if missing else ""))
        elif "verdict" in r and "pace_verdict" in r:        # StrategyReport
            if r.get("advice"):
                lines.append(f"지원 페이스: {r['advice']}")
        elif "draft_paths" in r:                            # DraftReport: 일정 조율 대체 일시
            slots = [s for s in r.get("slots") or [] if isinstance(s, dict)]
            if slots:
                lines.append("대체 일시: " + " / ".join(
                    f"{s.get('date', '')} {s.get('start', '')}–{s.get('end', '')}" + (f" ({s['why']})" if s.get("why") else "")
                    for s in slots))
    lines = [l for l in dict.fromkeys(lines) if "%" not in l]
    return lines[:CARD_REASONS_MAX]


def _timeline_reason(state: dict | None) -> str | None:
    """이번 실행의 gatekeeper 보고서에서 통과한 check_timeline 사유. 없으면 None."""
    for m in (state or {}).get("messages") or []:
        if getattr(m, "type", None) != "tool" or getattr(m, "name", None) != "task":
            continue
        try:
            report = json.loads(m.content if isinstance(m.content, str) else "")
        except (TypeError, ValueError):
            continue
        if not isinstance(report, dict) or "checks" not in report:   # GateReport 만
            continue
        for c in report.get("checks") or []:
            if isinstance(c, dict) and c.get("rule") == "TIMELINE" and not c.get("blocked") and c.get("reason"):
                if why_now(c["reason"]):
                    return c["reason"]
    return None


def _with_why_now(decision: dict | None, state: dict | None, pend: dict, workspace: Path) -> dict | None:
    """공고에 지원하자는 ACT · FIT 이면 reason 앞에 '왜 지금인가' 한 문장을 코드가 붙인다 (CPA-97, S1-4).
    숫자는 gatekeeper(check_timeline)가 계산한 값을 그대로 옮긴다. 이미 들어 있으면 그대로 둔다."""
    if not decision or decision.get("decision") != "ACT" or decision.get("rule") != "FIT":
        return decision
    reason = _timeline_reason(state)
    line = why_now(reason, pend["event"], workspace=workspace) if reason else None
    if not line or line in (decision.get("reason") or ""):
        return decision
    return {**decision, "reason": f"{line}. {decision.get('reason') or ''}".strip()}


def _config(pend: dict) -> dict:
    """invoke 설정. metadata는 LangSmith run에 붙는다 (CPA-44: 어떤 프롬프트로 돈 실행인지)."""
    return {"configurable": {"thread_id": pend["thread_id"]}, "metadata": {"prompt_version": pend.get("prompt_version")}}


def _tracing_on() -> bool:
    return any(os.environ.get(k, "").lower() in ("1", "true") for k in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"))


def _log(workspace: Path, row: dict) -> None:
    """logs/decisions.jsonl 한 줄 (CPA-4, docs/decision-format.md: kind=decision|approval)."""
    append_jsonl(Path(workspace) / "logs" / "decisions.jsonl", row)


def append_jsonl(p: Path, row: dict) -> None:
    """jsonl 한 줄 추가. 앞 줄이 쓰다 만 채로 끝났으면 줄을 바꿔 새 줄까지 깨지지 않게 한다 (CPA-118)."""
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a+b") as f:
        if f.tell():   # append mode: position is at the end
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")
        f.write((json.dumps(row, ensure_ascii=False, default=str) + "\n").encode("utf-8"))


def _write_atomic(p: Path, text: str) -> None:
    """Write via a temp file + os.replace so a crash never leaves a half-written pending file (CPA-118)."""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


def _head(pend: dict, kind: str) -> dict:
    return {"kind": kind, "ts": datetime.now().isoformat(timespec="seconds"), "event": pend["event"],
            "thread_id": pend["thread_id"], "trace_id": pend.get("trace_id"), "prompt_version": pend.get("prompt_version")}


def _log_decision(workspace: Path, pend: dict, decision: dict | None, by: str = "agent") -> None:
    keys = ("decision", "rule", "reason", "summary", "evidence", "draft_paths", "revisit_at")
    body = {k: (decision or {}).get(k) for k in keys}
    body["evidence"] = body["evidence"] or []
    body["draft_paths"] = body["draft_paths"] or []
    body["reason"] = body["reason"] or ""
    if pend.get("retries"):   # CPA-96: 형식은 그대로 두고 summary 끝에 적는다
        counts = Counter(pend["retries"])
        note = "구조화 출력 재시도 " + ", ".join(f"{n} {c}회" for n, c in counts.items())
        body["summary"] = f"{body.get('summary') or ''} ({note})".strip()
    _log(workspace, {**_head(pend, "decision"), **body, "by": by})


def _mark_seen(workspace: Path, rel: str, decision: dict | None) -> None:
    """끝난 ACT·SILENT 이벤트의 원문 해시를 logs/seen.jsonl 에 남긴다(같은 원문 재수신을 침묵, CPA-42).
    DEFER 는 다시 볼 일이라 남기지 않는다. 형식은 재생(replay.archive_event)과 같은 {"hash", "event"}."""
    if (decision or {}).get("decision") not in ("ACT", "SILENT"):
        return
    _, body, _ = read_event(rel, workspace)   # check_duplicate 와 같은 본문·해시
    append_jsonl(Path(workspace) / "logs" / "seen.jsonl", {"hash": rules_ws.body_hash(body), "event": rel})


def _log_approvals(workspace: Path, pend: dict, reqs: list[dict], human: list[dict], results: list[dict]) -> None:
    """승인 줄을 남긴다. 재개를 다시 시도해도(같은 thread·행동·인자·선택) 한 번만 남긴다 (CPA-118, 형식은 그대로)."""
    def same(row: dict) -> tuple:
        return (row.get("thread_id"), row.get("action"), json.dumps(row.get("args") or {}, sort_keys=True, default=str), row.get("choice"))

    done = {same(r) for r in read_decisions(workspace, kind="approval", event=pend["event"])}
    for r, h, res in zip(reqs, human, results):
        args = (h.get("edited_action") or {}).get("args") if h["type"] == "edit" else r.get("args")
        msg = h.get("message", "") if res["status"] == "rejected" else (res.get("detail", "") if res["status"] == "refused" else "")
        row = {**_head(pend, "approval"), "action": r["name"], "args": args or {}, "choice": h["type"],
               "result": res["status"], "message": msg}
        if same(row) not in done:
            _log(workspace, row)


def _step(workspace: Path, agent, cfg: dict, pend: dict, state: dict) -> dict:
    snap = agent.get_state(cfg)
    approvals = _approvals(getattr(snap, "interrupts", ()) or state.get("__interrupt__"))
    pp = pending_path(workspace, pend["event_id"])
    if approvals:
        pend["approvals"] = approvals
        # 승인 카드를 띄우는 시점의 초안 해시. 승인 뒤 초안이 바뀌면 실행을 거부한다 (CPA-30 executor)
        pend["snapshots"] = executor.snapshot(pend["event_id"], approvals, workspace)
        pend["why"] = card_reasons(state)   # 카드의 "이렇게 판단했어요" (H3)
        pend["slots"] = card_slots(state)   # 발송 직전 대체 일시 재검증 (M4)
        _write_atomic(pp, json.dumps(pend, ensure_ascii=False, indent=1, default=str))
        return _result("waiting_approval", pend, state, approvals)
    pp.unlink(missing_ok=True)
    decision = _with_why_now(_decision(state), state, pend, workspace)
    _log_decision(workspace, pend, decision)
    _mark_seen(workspace, pend["event"], decision)
    return _result("done", pend, state, [], decision)


def start_event(event_id: str, *, workspace: Path, agent_factory: AgentFactory = default_agent_factory,
                checkpointer: Any = None, today: date | str | None = None, facts_reader: Any = None) -> dict:
    """inbox/<event-id>.md 를 에이전트에 넣는다. 승인할 행동이 나오면 멈추고 status=waiting_approval.

    today: 판단 기준일(시나리오 재생용). 생략하면 오늘. 프롬프트에 오늘 날짜 칸이 있으면(prompts.EVENT_MESSAGE_TODAY) 함께 넘긴다.
    facts_reader: 사전 판정(CPA-110)의 intake 실행기. None 이면 기본 에이전트(default_agent_factory)일 때만 실제 intake 를 쓰고,
      가짜 에이전트 팩토리(테스트)에서는 사전 판정을 하지 않는다. False 면 끈다.
    """
    with _LOCK:
        return _start(event_id, Path(workspace), agent_factory, checkpointer, _today(today),
                      _facts_reader(facts_reader, agent_factory))


def _today(today: date | str | None) -> date:
    return date.fromisoformat(today) if isinstance(today, str) else (today or date.today())


def _facts_reader(reader: Any, agent_factory: AgentFactory):
    if reader is False:
        return None
    if reader is None:
        if agent_factory is not default_agent_factory:
            return None
        from .pregate import make_reader

        return make_reader()
    return reader


def _start(event_id: str, workspace: Path, agent_factory: AgentFactory, checkpointer: Any, today: date,
           reader: Any = None) -> dict:
    rel = event_rel(event_id)
    path = Path(workspace) / rel
    if not path.is_file():
        raise FileNotFoundError(f"이벤트 없음: {rel}")
    InboxEvent(**read_frontmatter(path)[0])  # 형식이 틀리면 ValueError
    if pending_path(workspace, event_id).exists():
        raise RuntimeError(f"이미 승인 대기 중: {event_id}")
    dup = _duplicate_gate(event_id, rel, Path(workspace))
    if dup is not None:
        return dup
    if reader is not None:
        pre = _intake_gate(event_id, rel, Path(workspace), today, reader)
        if pre is not None:
            return pre
    from .build import prompt_version

    run_id = uuid.uuid4()   # 첫 invoke의 루트 run id = LangSmith trace id (CPA-4 trace_id)
    pend = {"event": rel, "event_id": event_id, "thread_id": f"{event_id}-{uuid.uuid4().hex[:8]}", "history": [],
            "trace_id": str(run_id) if _tracing_on() else None, "today": today.isoformat(),
            "prompt_version": prompt_version()}
    agent = agent_factory(Path(workspace), checkpointer if checkpointer is not None else sqlite_checkpointer(workspace))
    cfg = _config(pend)
    template = getattr(prompts, "EVENT_MESSAGE_TODAY", prompts.EVENT_MESSAGE)   # 오늘 날짜 칸이 생기면 자동으로 사용
    msg = template.format(path=f"/{rel}", today=today.isoformat()) + "\n" + _rejections_note(rel, Path(workspace))
    with track_retries() as retries:
        state = agent.invoke({"messages": [{"role": "user", "content": msg}]}, {**cfg, "run_id": run_id})
    pend["retries"] = retries
    return _step(Path(workspace), agent, cfg, pend, state)


def _rejections_note(rel: str, workspace: Path) -> str:
    """Rejection rows about this event's company for the first message (CPA-90). Replaces my/rejections.md as memory."""
    from rules.checks import related_rejections

    rows = related_rejections(rel, workspace=workspace)
    return prompts.EVENT_REJECTIONS.format(rows="\n".join(rows)) if rows else prompts.EVENT_REJECTIONS_NONE


PREGATE_SUMMARY = {"DUPLICATE": "같은 원문을 이미 처리해 에이전트를 부르지 않음",
                   "CLOSED": "이미 지원했거나 마감된 공고라 에이전트를 부르지 않음"}


def _duplicate_gate(event_id: str, rel: str, workspace: Path) -> dict | None:
    """원문만으로 판정되는 차단(check_duplicate 의 DUPLICATE·CLOSED)이면 에이전트를 부르지 않고 SILENT 로 끝낸다(by=gate).
    재생과 화면이 함께 쓰는 유일한 사전 차단(CPA-84). 재생은 by=gate 결과를 받아 보관만 하고, 화면은 inbox 에 두고 보여 준다.
    CLOSED 는 에이전트 경로처럼 원문 해시를 남긴다. DUPLICATE 는 이미 남아 있다."""
    g = check_duplicate(rel, workspace=workspace)
    if not (g.blocked and g.rule in PREGATE_SUMMARY):
        return None
    pend = {"event": rel, "event_id": event_id, "thread_id": f"{event_id}-gate-{uuid.uuid4().hex[:8]}",
            "history": [], "trace_id": None}
    decision = {"decision": "SILENT", "rule": g.rule, "reason": g.reason, "summary": PREGATE_SUMMARY[g.rule],
                "evidence": [{"path": p, "excerpt": g.reason} for p in g.evidence.split(", ") if p]}
    _log_decision(workspace, pend, decision, by="gate")
    if g.rule != "DUPLICATE":
        _mark_seen(workspace, rel, decision)
    return {**_result("done", pend, None, []), "decision": decision, "by": "gate"}


def _intake_gate(event_id: str, rel: str, workspace: Path, today: date, reader) -> dict | None:
    """사전 판정 2단계(CPA-110): intake 1회 → gate() → 막히면 메인 없이 Decision(by=gate).
    intake 가 실패하거나 NEED_INFO, gate 가 통과·NEED_INFO 면 None (메인 에이전트가 지금처럼 처리한다)."""
    from .pregate import decide, run_gate

    try:
        facts, usage = reader(rel, workspace, today)
        if not facts or facts.get("status") != "OK":
            return None
        decision = decide(run_gate(rel, facts, today, workspace))
    except Exception:  # noqa: BLE001 — 사전 판정 실패는 메인 에이전트 경로로 넘긴다
        return None
    if decision is None:
        return None
    pend = {"event": rel, "event_id": event_id, "thread_id": f"{event_id}-gate-{uuid.uuid4().hex[:8]}",
            "history": [], "trace_id": None, "today": today.isoformat()}
    _log_decision(workspace, pend, decision, by="gate")
    _mark_seen(workspace, rel, decision)
    return {**_result("done", pend, None, []), "decision": decision, "by": "gate", "facts": facts,
            "intake_usage": usage}


def _to_hitl(d: dict, req: dict) -> dict:
    t = d.get("type")
    if t == "approve":
        return {"type": "approve"}
    if t == "edit":
        args = d.get("args")
        if not isinstance(args, dict):
            raise ValueError("edit 에는 args(고친 인자 전체)가 필요")
        return {"type": "edit", "edited_action": {"name": req["name"], "args": args}}
    if t == "reject":
        return {"type": "reject", "message": d.get("message") or "사용자 거절"}
    raise ValueError(f"알 수 없는 결정: {t!r}")


def resume_event(event_id: str, decisions: dict[int, dict], *, workspace: Path,
                 agent_factory: AgentFactory = default_agent_factory, checkpointer: Any = None) -> dict:
    """승인 대기 중인 요청 전부에 대한 결정을 받아 재개한다. 결정이 빠지면 ValueError(아무것도 실행하지 않음).

    decisions = {승인 카드 index: {"type": "approve"} | {"type": "edit", "args": {...고친 인자 전체}} |
                 {"type": "reject", "message": "이유"}}
    """
    with _LOCK:
        return _resume(event_id, decisions, Path(workspace), agent_factory, checkpointer)


def _resume(event_id: str, decisions: dict[int, dict], workspace: Path, agent_factory: AgentFactory,
            checkpointer: Any) -> dict:
    pp = pending_path(workspace, event_id)
    if not pp.exists():
        raise FileNotFoundError(f"승인 대기 없음: {event_id}")
    pend = json.loads(pp.read_text(encoding="utf-8"))
    reqs = pend["approvals"]
    missing = [r["index"] for r in reqs if r["index"] not in decisions]
    extra = [i for i in decisions if i not in {r["index"] for r in reqs}]
    if missing or extra:
        raise ValueError(f"결정 누락 {missing}, 없는 index {extra}")
    hitl = [_to_hitl(decisions[r["index"]], r) for r in reqs]
    from langgraph.types import Command

    agent = agent_factory(workspace, checkpointer if checkpointer is not None else sqlite_checkpointer(workspace))
    cfg = _config(pend)
    # 재개 직전 재검증 + 모의 실행 (CPA-30). 재검증 실패는 reject로 바뀌어 돌아오고, 사람 거절은 my/rejections.md에 기록된다
    human = hitl
    hitl, results = executor.apply(event_id, reqs, hitl, workspace=Path(workspace), snapshots=pend.get("snapshots"),
                                    slots=pend.get("slots"),
                                    today=date.fromisoformat(pend["today"]) if pend.get("today") else None)
    pend["history"].append([{"name": r["name"], **h, "result": res["status"]} for r, h, res in zip(reqs, hitl, results)])
    _log_approvals(Path(workspace), pend, reqs, human, results)
    with track_retries() as retries:
        state = agent.invoke(Command(resume={"decisions": hitl}), cfg)
    pend["retries"] = [*pend.get("retries", []), *retries]
    return _step(Path(workspace), agent, cfg, pend, state)
