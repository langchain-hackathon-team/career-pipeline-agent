"""이벤트 재생 (CPA-8): inbox 이벤트를 하나씩 세션(CPA-50)으로 처리하고, 끝난 이벤트를 정리한다.

이벤트 수명(docs/workspace-spec.md)에서 이 모듈이 맡는 부분:
- 실행 → 승인 대기 → 결정 → 재개: agent.session(start_event·resume_event). 승인은 decide 콜백이 사람 대신 정한다
  (시나리오 재생은 expected.json 의 approval.user, CLI 는 --approve / --reject).
- 끝난 뒤: 원문 해시를 logs/seen.jsonl 에 남기고 이벤트를 inbox 밖으로 옮긴다(같은 원문 한 번만 처리, CPA-42).
  메일은 회사 폴더가 있으면 companies/<slug>/mail/<날짜>-<hash8>.md, ACT 로 처리한 새 공고는
  companies/<slug>/jobs/<event-id>.md(agent.records, CPA-64), 그 밖(침묵한 공고, 모르는 회사)은 logs/processed/.
- 끝난 뒤 (CPA-64): 실행 기록(agent.trace)을 logs/runs/<event-id>.json·.md 로 남기고, intake 사실로
  지원 단계를 갱신한다(agent.records). 판단은 하지 않는다: intake 가 뽑은 사실과 Decision 만 옮긴다.
- DEFER 는 옮기지 않고 해시도 남기지 않는다. revisit_at 이 되면 다시 판단한다(CPA-62 결정 12/16):
  중복 검사에 걸리지 않고, 판단 로그에 같은 event 의 새 줄이 생기며, 재검토는 MAX_REVISITS 번까지.
  revisit_at 은 앞 10자(YYYY-MM-DD)만 읽고, 없으면 판단한 날 다음날에 다시 본다 (CPA-72 D-1).
- 같은 원문 사전 차단 (CPA-72 D-6): 에이전트를 부르기 전에 check_duplicate 가 같은 원문(rule=DUPLICATE)을 찾으면
  SILENT 로 기록(by=gate)하고 보관한다. 이미 지원한 공고 같은 그 밖의 판단은 에이전트(gatekeeper)가 한다.
- 실패해도 멈추지 않는다 (CPA-72 D-1): 모델 오류나 Decision 없음은 그 이벤트만 DEFER(INSUFFICIENT_EVIDENCE,
  by=gate, revisit_at=다음날)로 기록하고 inbox 에 남긴다. 다음 이벤트는 계속 처리한다.

판단·검증은 하지 않는다(gatekeeper·executor 몫). 재생은 세션을 부르고 파일을 정리할 뿐이다.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import yaml

from rules.checks import check_duplicate, find_company, read_event
from rules.workspace import body_hash
from wsformat.schema import Mail

from . import records, session
from .trace import RunTrace, summarize, write_trace

MAX_REVISITS = 2          # DEFER 재검토 상한 (첫 판단 + 2번)
MAX_ROUNDS = 5            # 한 이벤트에서 승인 대기 → 재개를 반복하는 최대 횟수 (무한 루프 방지)
Decider = Callable[[list[dict]], dict[int, dict]]


# ---------- 승인 결정 (사람 대신) ----------

def approve_all(approvals: list[dict]) -> dict[int, dict]:
    return {a["index"]: {"type": "approve"} for a in approvals}


def reject_all(message: str = "사용자 거절") -> Decider:
    return lambda approvals: {a["index"]: {"type": "reject", "message": message} for a in approvals}


# ---------- 처리 대상 ----------

def _decision_rows(workspace: Path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in session.read_decisions(workspace, kind="decision"):
        out.setdefault(r.get("event", ""), []).append(r)
    return out


def revisit_due(workspace: Path, today: date | str) -> list[str]:
    """revisit_at 이 오늘 이전인 DEFER 이벤트 id. 마지막 판단이 DEFER 이고 재검토 횟수가 남은 것만."""
    t = session._today(today)
    due = []
    for event, rows in _decision_rows(workspace).items():
        last = rows[-1]
        if last.get("decision") != "DEFER":
            continue
        defers = sum(1 for r in rows if r.get("decision") == "DEFER")
        when = _revisit_date(last)
        if (defers <= MAX_REVISITS and when is not None and when <= t
                and (Path(workspace) / event).is_file()):
            due.append(Path(event).stem)
    return sorted(due)


def _revisit_date(row: dict) -> date | None:
    """재검토 날짜: revisit_at 앞 10자("2026-12-21 09:00" 도 됨). 없거나 틀리면 판단한 날 다음날."""
    for raw, plus in ((row.get("revisit_at"), 0), (row.get("ts"), 1)):
        try:
            return date.fromisoformat(str(raw)[:10]) + timedelta(days=plus)
        except (TypeError, ValueError):
            continue
    return None


def pending_events(workspace: Path, today: date | str) -> list[str]:
    """이번에 처리할 inbox 이벤트: 판단 기록이 없는 새 이벤트 + 재검토할 DEFER. 승인 대기 중인 것은 뺀다."""
    decided = _decision_rows(workspace)
    waiting = {p["event_id"] for p in session.list_pending(workspace)}
    fresh = [e["event_id"] for e in session.list_events(workspace)
             if "error" not in e and e["path"] not in decided and e["event_id"] not in waiting]
    return sorted(set(fresh) | (set(revisit_due(workspace, today)) - waiting))


# ---------- 끝난 이벤트 정리 ----------

def archive_event(event_id: str, *, workspace: Path, decision: dict | None, facts: dict | None = None,
                  processed: bool = False) -> str:
    """원문 해시를 seen.jsonl 에 남기고 이벤트를 inbox 밖으로 옮긴다. 옮긴 경로(workspace 기준)를 돌려준다.

    facts(intake 의 EventFacts)가 있으면: ACT 로 처리한 새 공고는 jobs/ 에 등록하고, 메일에는 job_id 를 적는다.
    processed=True 면 회사 폴더에 넣지 않고 logs/processed/ 로만 옮긴다(같은 원문 재수신: 회사 폴더에는 이미 있음).
    """
    ws = Path(workspace)
    facts = facts or {}
    rel = session.event_rel(event_id)
    ev, body, _ = read_event(rel, ws)
    h = body_hash(body)
    src = ws / rel
    company = find_company(ev.company, ws) if ev.kind == "mail" and not processed else None
    job = (records.register_job(event_id, ev, body, h, facts, workspace=ws)
           if (decision or {}).get("decision") == "ACT" and not processed else None)
    if job is not None:
        dest, text = job, None
    elif company is not None:
        dest = ws / "companies" / company.slug / "mail" / f"{ev.received.isoformat()}-{h[:8]}.md"
        job_id = facts.get("job_id") if facts.get("company_slug") == company.slug else None
        if job_id and not (ws / "companies" / company.slug / "jobs" / f"{job_id}.md").is_file():
            job_id = None
        meta = Mail(received=ev.received, sender=ev.sender, subject=ev.subject, job_id=job_id or None, source_hash=h)
        text = "---\n" + yaml.safe_dump(meta.model_dump(mode="json"), allow_unicode=True, sort_keys=False) + "---\n" + body
    else:
        dest = ws / "logs" / "processed" / f"{event_id}.md"
        text = src.read_text(encoding="utf-8")
    if text is not None:
        if dest.exists():                   # 같은 날 같은 원문: 이미 옮겨 둔 것이 있으면 덮지 않는다
            dest = dest.with_name(f"{dest.stem}-{event_id}.md")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
    seen = ws / "logs" / "seen.jsonl"
    seen.parent.mkdir(parents=True, exist_ok=True)
    with seen.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"hash": h, "event": rel, "moved_to": dest.relative_to(ws).as_posix(),
                            "decision": (decision or {}).get("decision"), "ts": datetime.now().isoformat(timespec="seconds")},
                           ensure_ascii=False) + "\n")
    src.unlink()
    return dest.relative_to(ws).as_posix()


# ---------- 이벤트 하나 ----------

def handle_event(event_id: str, today: date | str, *, workspace: Path, decide: Decider = approve_all,
                 agent_factory: session.AgentFactory = session.default_agent_factory, checkpointer: Any = None) -> dict:
    """이벤트 하나를 끝까지 처리한다: 실행 → (승인 대기면 decide → 재개)* → 정리.

    돌려주는 값: session 결과(status=done, decision, history) + archived(옮긴 경로, DEFER 면 None).
    """
    ws = Path(workspace)
    dup = _duplicate(event_id, ws)
    if dup is not None:
        return dup
    kw = {"workspace": ws, "agent_factory": agent_factory, "checkpointer": checkpointer}
    try:
        res = session.start_event(event_id, today=today, **kw)
        for _ in range(MAX_ROUNDS):
            if res["status"] != "waiting_approval":
                break
            res = session.resume_event(event_id, decide(res["approvals"]), **kw)
        else:
            raise RuntimeError(f"승인 대기가 {MAX_ROUNDS}번 넘게 반복됨")
    except Exception as e:  # noqa: BLE001 — 한 이벤트의 실패가 배치 전체를 멈추지 않게
        return _fallback_defer(event_id, today, ws, f"처리 중 오류({type(e).__name__}): {e}"[:300])
    decision = res.get("decision") or {}
    if not decision.get("decision"):
        return _fallback_defer(event_id, today, ws, "에이전트가 판단(Decision)을 내지 않았습니다", res)
    try:
        trace = record_trace(event_id, res, workspace=ws, agent_factory=agent_factory, checkpointer=checkpointer)
    except Exception:  # noqa: BLE001 — 실행 기록 실패는 판단 결과에 영향을 주지 않는다
        trace = None
    facts = trace.facts if trace else None
    res["usage"] = trace.usage.model_dump() if trace else None
    updated = (records.update_application(event_id, facts, decision, _date(today), workspace=ws)
               if facts else None)
    res["updated"] = updated.relative_to(ws).as_posix() if updated else None
    res["archived"] = (None if decision.get("decision") == "DEFER"
                       else archive_event(event_id, workspace=ws, decision=decision, facts=facts))
    return res


def _date(today: date | str) -> date:
    return today if isinstance(today, date) else date.fromisoformat(str(today)[:10])


def _gate_row(event_id: str, body: dict) -> dict:
    rel = session.event_rel(event_id)
    row = {"kind": "decision", "ts": datetime.now().isoformat(timespec="seconds"), "event": rel,
           "thread_id": f"{event_id}-gate-{uuid.uuid4().hex[:8]}", "trace_id": None, "by": "gate",
           "reason": "", "summary": "", "evidence": [], "draft_paths": [], "revisit_at": None, **body}
    session._log(Path(row.pop("_ws")), row)
    return row


def _done(row: dict, status: str = "done", **extra) -> dict:
    keys = ("decision", "rule", "reason", "summary", "evidence", "draft_paths", "revisit_at")
    return {"status": status, "event": row["event"], "event_id": Path(row["event"]).stem, "thread_id": row["thread_id"],
            "approvals": [], "decision": {k: row.get(k) for k in keys}, "history": [], "usage": None, "updated": None,
            "archived": None, **extra}


def _duplicate(event_id: str, ws: Path) -> dict | None:
    """같은 원문이면 에이전트를 부르지 않고 SILENT·DUPLICATE 로 끝낸다. 재검토 중인 DEFER 는 원문 해시를 남기지 않아 걸리지 않는다."""
    g = check_duplicate(session.event_rel(event_id), workspace=ws)
    if not (g.blocked and g.rule == "DUPLICATE"):
        return None
    row = _gate_row(event_id, {"_ws": str(ws), "decision": "SILENT", "rule": "DUPLICATE", "reason": g.reason,
                               "summary": "같은 원문을 이미 처리해 에이전트를 부르지 않음",
                               "evidence": [{"path": p, "excerpt": g.reason} for p in g.evidence]})
    decision = _done(row)["decision"]
    return _done(row, archived=archive_event(event_id, workspace=ws, decision=decision, processed=True))


def _fallback_defer(event_id: str, today: date | str, ws: Path, why: str, res: dict | None = None) -> dict:
    """실패한 이벤트는 inbox 에 두고 다음날 다시 본다 (DEFER, INSUFFICIENT_EVIDENCE, by=gate)."""
    nxt = (_date(today) + timedelta(days=1)).isoformat()
    row = _gate_row(event_id, {"_ws": str(ws), "decision": "DEFER", "rule": "INSUFFICIENT_EVIDENCE",
                               "reason": "처리하지 못해 내일 다시 볼게요", "summary": why, "revisit_at": nxt})
    return _done(row, status="error", error=why, history=(res or {}).get("history", []))


def record_trace(event_id: str, res: dict, *, workspace: Path, agent_factory: session.AgentFactory,
                 checkpointer: Any) -> RunTrace | None:
    """끝난 세션의 상태를 checkpointer 에서 다시 읽어 실행 기록을 남긴다 (CPA-64). 상태가 없으면 None."""
    ws = Path(workspace)
    cp = checkpointer if checkpointer is not None else session.sqlite_checkpointer(ws)
    state = agent_factory(ws, cp).get_state({"configurable": {"thread_id": res["thread_id"]}}).values
    if not state:
        return None
    trace = summarize(state, event_id, ws)
    write_trace(trace, ws)
    return trace


def inbox_report(results: list[dict]) -> str:
    """inbox 일괄 처리 요약: 판단 종류별 건수, 하네스 기능 사용 합계, 이벤트별 한 줄."""
    counts = {k: sum(1 for r in results if (r.get("decision") or {}).get("decision") == k) for k in ("ACT", "DEFER", "SILENT")}
    keys = ("planning_updates", "subagent_calls", "files_read", "drafts_written", "approval_requests")
    labels = ("계획 갱신", "서브에이전트", "읽은 파일", "초안", "승인 요청")
    total = {k: sum((r.get("usage") or {}).get(k, 0) for r in results) for k in keys}
    lines = [f"inbox {len(results)}건 처리: ACT {counts['ACT']} · DEFER {counts['DEFER']} · SILENT {counts['SILENT']}",
             "하네스 사용: " + " · ".join(f"{label} {total[k]}" for k, label in zip(keys, labels)), ""]
    for r in results:
        d = r.get("decision") or {}
        extra = f", 갱신 {r['updated']}" if r.get("updated") else ""
        extra += f", 오류: {r['error']}" if r.get("error") else ""
        extra += " (같은 원문, 에이전트 호출 없음)" if d.get("rule") == "DUPLICATE" and not r.get("history") and r.get("archived") else ""
        lines.append(f"- {r['event']}: {d.get('decision')} {d.get('rule')} → {r.get('archived') or '보류(inbox 유지)'}{extra}")
    return "\n".join(lines)


def replay_inbox(workspace: Path, today: date | str, *, decide: Decider = approve_all,
                 agent_factory: session.AgentFactory = session.default_agent_factory, checkpointer: Any = None) -> list[dict]:
    """inbox 의 새 이벤트와 재검토할 DEFER 를 이름 순서로 처리한다."""
    out = []
    for eid in pending_events(workspace, today):
        try:
            out.append(handle_event(eid, today, workspace=workspace, decide=decide, agent_factory=agent_factory,
                                    checkpointer=checkpointer))
        except Exception as e:  # noqa: BLE001 — 정리(보관) 단계 오류도 다음 이벤트를 막지 않는다
            out.append(_fallback_defer(eid, today, Path(workspace), f"정리 중 오류({type(e).__name__}): {e}"[:300]))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="inbox 이벤트 재생 (CPA-8)")
    ap.add_argument("--workspace", default="workspace")
    ap.add_argument("--today", default=date.today().isoformat(),
                    help="판단 기준일 YYYY-MM-DD (예제 데이터는 2026-12-14 주 기준)")
    ap.add_argument("--env", default=".env", help=".env 경로 (있으면 읽음. 값은 출력하지 않는다)")
    ap.add_argument("--event", help="이 이벤트 하나만 (inbox/<id>.md 의 id)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--approve", action="store_true", help="승인 요청을 모두 승인 (기본)")
    g.add_argument("--reject", metavar="사유", help="승인 요청을 모두 거절")
    a = ap.parse_args(argv)
    if a.env and os.path.isfile(a.env):
        from dotenv import load_dotenv

        load_dotenv(a.env, override=False)
    decide = reject_all(a.reject) if a.reject else approve_all
    ws = Path(a.workspace)
    results = ([handle_event(a.event, a.today, workspace=ws, decide=decide)] if a.event
               else replay_inbox(ws, a.today, decide=decide))
    print(inbox_report(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
