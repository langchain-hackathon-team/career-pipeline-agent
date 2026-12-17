"""이벤트 재생 (CPA-8): inbox 이벤트를 하나씩 세션(CPA-50)으로 처리하고, 끝난 이벤트를 정리한다.

이벤트 수명(docs/workspace-spec.md)에서 이 모듈이 맡는 부분:
- 실행 → 승인 대기 → 결정 → 재개: agent.session(start_event·resume_event). 승인은 decide 콜백이 사람 대신 정한다
  (시나리오 재생은 expected.json 의 approval.user, CLI 는 --approve / --reject).
- 끝난 뒤: 원문 해시를 logs/seen.jsonl 에 남기고 이벤트를 inbox 밖으로 옮긴다(같은 원문 한 번만 처리, CPA-42).
  메일은 회사 폴더가 있으면 companies/<slug>/mail/<날짜>-<hash8>.md, 그 밖(공고, 모르는 회사)은 logs/processed/.
  공고를 jobs/<id>.md 로 만드는 일(role 등 판단이 필요)과 지원 단계 갱신은 이번 범위 밖이다.
- DEFER 는 옮기지 않고 해시도 남기지 않는다. revisit_at 이 되면 다시 판단한다(CPA-62 결정 12/16):
  중복 검사에 걸리지 않고, 판단 로그에 같은 event 의 새 줄이 생기며, 재검토는 MAX_REVISITS 번까지.

판단·검증은 하지 않는다(gatekeeper·executor 몫). 재생은 세션을 부르고 파일을 정리할 뿐이다.
"""
from __future__ import annotations

import argparse
import json
import shutil
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

import yaml

from rules.checks import find_company, read_event
from rules.workspace import body_hash
from wsformat.schema import Mail

from . import session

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
        if last.get("decision") != "DEFER" or not last.get("revisit_at"):
            continue
        defers = sum(1 for r in rows if r.get("decision") == "DEFER")
        eid = Path(event).stem
        if (defers <= MAX_REVISITS and date.fromisoformat(str(last["revisit_at"])) <= t
                and (Path(workspace) / event).is_file()):
            due.append(eid)
    return sorted(due)


def pending_events(workspace: Path, today: date | str) -> list[str]:
    """이번에 처리할 inbox 이벤트: 판단 기록이 없는 새 이벤트 + 재검토할 DEFER. 승인 대기 중인 것은 뺀다."""
    decided = _decision_rows(workspace)
    waiting = {p["event_id"] for p in session.list_pending(workspace)}
    fresh = [e["event_id"] for e in session.list_events(workspace)
             if "error" not in e and e["path"] not in decided and e["event_id"] not in waiting]
    return sorted(set(fresh) | (set(revisit_due(workspace, today)) - waiting))


# ---------- 끝난 이벤트 정리 ----------

def archive_event(event_id: str, *, workspace: Path, decision: dict | None) -> str:
    """원문 해시를 seen.jsonl 에 남기고 이벤트를 inbox 밖으로 옮긴다. 옮긴 경로(workspace 기준)를 돌려준다."""
    ws = Path(workspace)
    rel = session.event_rel(event_id)
    ev, body, _ = read_event(rel, ws)
    h = body_hash(body)
    src = ws / rel
    company = find_company(ev.company, ws) if ev.kind == "mail" else None
    if company is not None:
        dest = ws / "companies" / company.slug / "mail" / f"{ev.received.isoformat()}-{h[:8]}.md"
        meta = Mail(received=ev.received, sender=ev.sender, subject=ev.subject, source_hash=h)
        text = "---\n" + yaml.safe_dump(meta.model_dump(mode="json"), allow_unicode=True, sort_keys=False) + "---\n" + body
    else:
        dest = ws / "logs" / "processed" / f"{event_id}.md"
        text = src.read_text(encoding="utf-8")
    if dest.exists():                       # 같은 날 같은 원문: 이미 옮겨 둔 것이 있으면 덮지 않는다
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
    kw = {"workspace": ws, "agent_factory": agent_factory, "checkpointer": checkpointer}
    res = session.start_event(event_id, today=today, **kw)
    for _ in range(MAX_ROUNDS):
        if res["status"] != "waiting_approval":
            break
        res = session.resume_event(event_id, decide(res["approvals"]), **kw)
    else:
        raise RuntimeError(f"승인 대기가 {MAX_ROUNDS}번 넘게 반복됨: {event_id}")
    decision = res.get("decision") or {}
    res["archived"] = None if decision.get("decision") == "DEFER" else archive_event(event_id, workspace=ws, decision=decision)
    return res


def replay_inbox(workspace: Path, today: date | str, *, decide: Decider = approve_all,
                 agent_factory: session.AgentFactory = session.default_agent_factory, checkpointer: Any = None) -> list[dict]:
    """inbox 의 새 이벤트와 재검토할 DEFER 를 이름 순서로 처리한다."""
    return [handle_event(eid, today, workspace=workspace, decide=decide, agent_factory=agent_factory,
                         checkpointer=checkpointer) for eid in pending_events(workspace, today)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="inbox 이벤트 재생 (CPA-8)")
    ap.add_argument("--workspace", default="workspace")
    ap.add_argument("--today", default=date.today().isoformat(), help="판단 기준일 YYYY-MM-DD")
    ap.add_argument("--event", help="이 이벤트 하나만 (inbox/<id>.md 의 id)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--approve", action="store_true", help="승인 요청을 모두 승인 (기본)")
    g.add_argument("--reject", metavar="사유", help="승인 요청을 모두 거절")
    a = ap.parse_args(argv)
    decide = reject_all(a.reject) if a.reject else approve_all
    ws = Path(a.workspace)
    results = ([handle_event(a.event, a.today, workspace=ws, decide=decide)] if a.event
               else replay_inbox(ws, a.today, decide=decide))
    for r in results:
        d = r.get("decision") or {}
        print(f"{r['event']}: {d.get('decision')} {d.get('rule')} → {r['archived'] or '보류(inbox 유지)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
