"""화면이 부르는 백엔드 두 가지 (CPA-24·25). 둘 다 같은 메서드·반환 모양이라 화면 코드는 하나다.

- LocalBackend: 실제 에이전트. src/agent/session.py(CPA-50) 함수를 같은 프로세스에서 바로 부른다(HTTP 없음).
- DemoBackend: 모델·키 없이 화면만 보여 주는 데모. app/demo/mails.json 에 시나리오별 판단을 미리 넣어 두었다.
  외부 행동은 실행하지 않고 메모리에만 기록한다.

반환 모양은 agent.session 과 같다.
- arrive / resume → {"status": "waiting_approval" | "done", "event_id", "approvals": [{index, name, args, description}],
  "decision": {decision, rule, reason, summary, evidence, revisit_at} | None}
- pending() → [{"event_id", "event", "approvals", ...}]
- decisions(kind) → logs/decisions.jsonl 줄 (kind=decision | approval, CPA-4)
- run_trace(event_id) → 실행 기록 마크다운 (CPA-26). 에이전트가 어떤 계획을 세우고 어떤 서브에이전트·파일을 거쳐
  판단했는지(agent.trace, CPA-64). 데모는 app/demo/runs/<id>.md(실제 모델로 돌린 기록), 실제 에이전트는
  logs/runs/<event-id>.md. 없으면 None
"""
from __future__ import annotations

import json
import shutil
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

DEMO_MAILS: list[dict] = json.loads((Path(__file__).parent / "demo" / "mails.json").read_text(encoding="utf-8"))
_MAIL = {m["id"]: m for m in DEMO_MAILS}
DEMO_RUNS = Path(__file__).parent / "demo" / "runs"
SAMPLE_WORKSPACE = Path(__file__).resolve().parents[1] / "workspace"


def _read(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.is_file() else None


def subject_of(meta: dict) -> str:
    return meta.get("subject") or meta.get("title") or ""


def sender_of(meta: dict) -> str:
    company = meta.get("company", "")
    return f"{company} <{meta['sender']}>" if meta.get("sender") else f"{company} 채용공고"


class DemoBackend:
    mode = "demo"

    def __init__(self) -> None:
        self.events: dict[str, dict] = {}
        self._pending: dict[str, dict] = {}
        self._log: list[dict] = []
        self._outbox: list[dict] = []
        self._dup: dict[str, str] = {}   # 같은 원문으로 알림 제외한 메일 → 먼저 온 메일
        # 브리핑·워크스페이스 화면이 읽고 쓰는 임시 사본. 저장소 workspace/ 는 바꾸지 않는다 (CPA-132)
        self._tmp = tempfile.TemporaryDirectory(prefix="passport-demo-")
        self.ws = Path(self._tmp.name)
        for name in ("my", "companies", "calendar", "skills"):
            shutil.copytree(SAMPLE_WORKSPACE / name, self.ws / name)

    def mails_left(self) -> list[dict]:
        return [m for m in DEMO_MAILS if m["id"] not in self.events]

    def attention(self) -> list[dict]:
        return []   # 데모 판단은 미리 정해져 있어 '확인 필요'가 생기지 않는다

    def meta(self, event_id: str) -> dict:
        return self.events.get(event_id, {}).get("meta", {})

    def body(self, event_id: str) -> str:
        return self.events.get(event_id, {}).get("body", "")

    def arrive(self, mail_id: str) -> dict:
        m = _MAIL[mail_id]
        same = next((eid for eid, ev in self.events.items() if ev["body"] == m["body"]), None)
        self.events[mail_id] = {"meta": m["meta"], "body": m["body"]}
        if same:   # 실제 재생처럼 같은 원문은 에이전트를 부르지 않고 알림 제외 (E07·E13 원문이 같다, CPA-105)
            self._dup[mail_id] = same
            return {"status": "done", "event_id": mail_id, "approvals": [], "decision": self._duplicate(mail_id, same)}
        demo = m["demo"]
        if demo.get("approvals"):
            self._pending[mail_id] = {"event_id": mail_id, "event": f"inbox/{mail_id}.md", "approvals": demo["approvals"],
                                      "why": [demo["reason"]] if demo.get("reason") else []}   # 카드 근거 (H3)
            return {"status": "waiting_approval", "event_id": mail_id, "approvals": demo["approvals"], "decision": None}
        dec = self._decide(mail_id)
        return {"status": "done", "event_id": mail_id, "approvals": [], "decision": dec}

    def pending(self) -> list[dict]:
        return list(self._pending.values())

    def resume(self, event_id: str, decisions: dict[int, dict]) -> dict:
        pend = self._pending[event_id]
        reqs = pend["approvals"]
        if sorted(decisions) != [r["index"] for r in reqs]:
            raise ValueError("모든 행동에 결정이 필요해요")
        # 회신 주소가 틀리면 함께 승인한 일정도 실행하지 않고 카드 전체를 유지한다.
        prepared = []
        for r in reqs:
            d = decisions[r["index"]]
            args = d.get("args") if d["type"] == "edit" else r["args"]
            if r["name"] == "send_reply" and d["type"] != "reject":
                meta = self.meta(event_id)
                sender = (meta.get("sender") or "").strip()
                if meta.get("kind") != "mail" or not sender:
                    raise ValueError("원래 발신자를 확인할 수 없어 회신을 보낼 수 없어요.")
                if str((args or {}).get("to") or "").strip().lower() != sender.lower():
                    raise ValueError(f"원래 발신자({sender})에게만 회신할 수 있어요. 받는 사람을 수정한 뒤 다시 승인해 주세요.")
                args = {**args, "to": sender}
            prepared.append((r, d, args))

        self._pending.pop(event_id)
        for r, d, args in prepared:
            result = "rejected" if d["type"] == "reject" else "executed"
            if result == "executed":
                self._outbox.append({"event_id": event_id, "action": r["name"], **args})
            self._log.append({**self._head(event_id, "approval"), "action": r["name"], "args": args, "choice": d["type"],
                              "result": result, "message": d.get("message", "") if result == "rejected" else ""})
        return {"status": "done", "event_id": event_id, "approvals": [], "decision": self._decide(event_id)}

    def decisions(self, kind: str | None = None) -> list[dict]:
        return [r for r in self._log if kind is None or r["kind"] == kind]

    def drafts(self, event_id: str) -> dict[str, str]:
        if event_id in self._dup:
            return {}
        return dict(_MAIL[event_id]["demo"].get("drafts", {})) if event_id in _MAIL else {}

    def outbox(self, event_id: str) -> list[dict]:
        return [o for o in self._outbox if o["event_id"] == event_id]

    def run_trace(self, event_id: str) -> str | None:
        if event_id in self._dup:   # 사전 차단은 에이전트를 부르지 않아 실행 기록이 없다
            return None
        return _read(DEMO_RUNS / f"{event_id}.md") if event_id in self.events else None

    def _head(self, event_id: str, kind: str) -> dict:
        return {"kind": kind, "ts": datetime.now().isoformat(timespec="seconds"), "event": f"inbox/{event_id}.md",
                "thread_id": f"{event_id}-demo", "trace_id": None}

    def _duplicate(self, event_id: str, same: str) -> dict:
        dec = {"decision": "SILENT", "rule": "DUPLICATE", "reason": "이미 처리한 메일과 원문이 같아 다시 알리지 않아요.",
               "summary": "같은 원문을 이미 처리해 에이전트를 부르지 않음",
               "evidence": [{"path": f"inbox/{same}.md", "excerpt": "이미 처리한 메일과 원문이 같음"}], "draft_paths": [],
               "revisit_at": None}
        self._log.append({**self._head(event_id, "decision"), **dec, "by": "gate"})
        return dec

    def _decide(self, event_id: str) -> dict:
        demo = _MAIL[event_id]["demo"]
        dec = {"decision": demo["decision"], "rule": demo["rule"], "reason": demo["reason"], "summary": demo["reason"],
               "evidence": demo.get("evidence", []), "draft_paths": [], "revisit_at": demo.get("revisit_at")}
        self._log.append({**self._head(event_id, "decision"), **dec, "by": "agent"})
        return dec


class LocalBackend:
    """실제 에이전트. today 는 판단 기준일(시나리오 재생은 2026-12-14)."""

    mode = "local"

    def __init__(self, workspace: Path, today: date | None = None, agent_factory: Any = None, checkpointer: Any = None):
        from agent import session

        self.s = session
        self.ws = Path(workspace)
        self.today = today
        self.kw: dict[str, Any] = {"workspace": self.ws}
        if agent_factory is not None:
            self.kw["agent_factory"] = agent_factory
        if checkpointer is not None:
            self.kw["checkpointer"] = checkpointer

    def _events(self) -> dict[str, dict]:
        return {e["event_id"]: e for e in self.s.list_events(self.ws)}

    def mails_left(self) -> list[dict]:
        have = self._events()
        return [m for m in DEMO_MAILS if m["id"] not in have]

    def meta(self, event_id: str) -> dict:
        return self._events().get(event_id, {})

    def body(self, event_id: str) -> str:
        p = self.ws / "inbox" / f"{event_id}.md"
        if not p.exists():
            return ""
        text = p.read_text(encoding="utf-8")
        return text.split("---\n", 2)[2] if text.startswith("---\n") and text.count("---\n") >= 2 else text

    def unapplied_jobs(self) -> list[dict]:
        """지원 기록이 아직 없는 열린 공고 (화면의 "지원할 공고", CPA-125)."""
        from agent import records

        return records.unapplied_jobs(workspace=self.ws)

    def mark_applied(self, slug: str, job_id: str) -> Path:
        """사용자가 직접 지원한 공고를 기록한다 (CPA-125): applications/<job-id>.md + outbox 에 mark_applied 한 줄.
        지원 수·페이스·"이미 지원" 판정과, 이후 전형 메일의 단계 갱신이 이 기록을 쓴다."""
        from agent import executor, records

        if not (self.ws / "companies" / slug / "jobs" / f"{job_id}.md").is_file():
            raise ValueError(f"공고 파일이 없어요: /companies/{slug}/jobs/{job_id}.md")
        today = self.today or date.today()
        path = records.create_application(slug, job_id, today, "지원 완료 (사용자가 직접 지원, 화면에서 기록)", workspace=self.ws)
        executor._outbox(self.ws, {"action": "mark_applied", "job_path": f"companies/{slug}/jobs/{job_id}.md",
                                   "date": today.isoformat()})
        return path

    def arrive(self, mail_id: str) -> dict:
        """데모 메일 하나를 inbox 에 넣고(메일 워커 흉내) 에이전트를 돌린다."""
        self.save(mail_id)
        return self.judge(mail_id)

    def save(self, mail_id: str) -> str:
        m = _MAIL[mail_id]
        return self.s.save_event(mail_id, m["meta"], m["body"], workspace=self.ws)

    def judge(self, event_id: str) -> dict:
        """inbox 에 있는 메일을 에이전트에 넣는다(처음 판단이든, 중간에 멈춘 판단을 다시 하든)."""
        return self._traced(event_id, self.s.start_event(event_id, today=self.today, **self.kw))

    def undecided(self) -> list[str]:
        """inbox 에 들어왔는데 판단 기록도 승인 대기도 없는 메일(판단이 중간에 멈춘 것). '확인 필요'는 attention()."""
        done = {event_id_of(r) for r in self.decisions()} | {p["event_id"] for p in self.pending()}
        return [e for e in self._events() if e not in done]

    def attention(self) -> list[dict]:
        """자동으로 더 보지 않는 DEFER("확인 필요", CPA-58): 다시 해도 안 되는 오류(needs_human) 또는 재검토 상한 소진.
        [{"event_id", "cause", "reason"}]. 다시 판단해도 같은 오류가 날 수 있어 멈춘 메일과 따로 보여 준다."""
        from agent.replay import needs_attention

        waiting = {p["event_id"] for p in self.pending()}
        last = {event_id_of(r): r for r in self.decisions("decision")}
        out = []
        for eid in needs_attention(self.ws):
            if eid in waiting:
                continue
            row = last.get(eid, {})
            cause = "다시 해도 안 되는 오류" if row.get("needs_human") else "다시 보기 횟수를 다 씀"
            out.append({"event_id": eid, "cause": cause, "reason": reason_of(row)})
        return out

    def pending(self) -> list[dict]:
        out = self.s.list_pending(self.ws)
        for p in out:
            for a in p.get("approvals", []):
                if a.get("name") == "add_calendar_event" and (a.get("args") or {}).get("replaces_date"):
                    a["replaces"] = replaced_text(self.ws, a["args"])
        return out

    def resume(self, event_id: str, decisions: dict[int, dict]) -> dict:
        return self._traced(event_id, self.s.resume_event(event_id, decisions, **self.kw))

    def _traced(self, event_id: str, res: dict) -> dict:
        """실행이 멈추거나 끝날 때마다 실행 기록을 남긴다(CPA-26). 승인 대기 중에도 그때까지의 계획·근거가 보인다.
        기록 뒤에 승인 대기가 아닌 체크포인트 thread를 지운다(CPA-91)."""
        from agent.replay import prune, record_trace

        trace = None
        try:
            trace = record_trace(event_id, res, workspace=self.ws,
                                 agent_factory=self.kw.get("agent_factory", self.s.default_agent_factory),
                                 checkpointer=self.kw.get("checkpointer"))
        except Exception:  # noqa: BLE001 — 기록 실패로 판단·승인 흐름을 멈추지 않는다
            pass
        self._after_decision(event_id, res, trace)
        prune(self.ws, self.kw.get("checkpointer"))   # CPA-91: after record_trace, keep only pending threads
        return res

    def _after_decision(self, event_id: str, res: dict, trace: Any) -> None:
        """판단이 끝났으면 재생과 같게 지원 단계를 갱신하고 새 공고를 등록한다 (안내서 H1). 승인 대기 중에는 하지 않는다.
        facts 는 실행 기록(intake 결과), 사전 판정으로 끝났으면 결과에 실린 것을 쓴다."""
        from agent import records

        decision = res.get("decision") or {}
        facts = (getattr(trace, "facts", None) if trace else None) or res.get("facts")
        if res.get("status") != "done" or not facts or not decision.get("decision"):
            return
        try:
            records.after_decision(event_id, facts, decision, self.today or date.today(), workspace=self.ws)
        except Exception:  # noqa: BLE001 — 기록 실패로 판단·승인 흐름을 멈추지 않는다
            pass

    def run_trace(self, event_id: str) -> str | None:
        return _read(self.ws / "logs" / "runs" / f"{event_id}.md")

    def decisions(self, kind: str | None = None) -> list[dict]:
        return self.s.read_decisions(self.ws, kind=kind)

    def drafts(self, event_id: str) -> dict[str, str]:
        return self.s.read_drafts(event_id, workspace=self.ws)

    def outbox(self, event_id: str) -> list[dict]:
        p = self.ws / "outbox" / "actions.jsonl"
        rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []
        return [r for r in rows if r.get("event_id") == event_id]


# ---------- 화면용 순수 함수 (테스트 대상) ----------

ACTION_LABEL = {"send_reply": "회신 보내기", "add_calendar_event": "캘린더에 일정 넣기",
                "submit_application": "지원서 제출", "propose_goal_change": "목표 직무 넓히기 제안"}
REJECT_REASONS = ["지금은 하지 않을래요", "일정이 맞지 않아요", "초안이 마음에 안 들어요", "기타"]


ARG_LABEL = {"to": "받는 사람", "draft_path": "초안", "date": "날짜", "start": "시작", "end": "끝", "kind": "종류",
             "company": "회사", "title": "제목", "posting_path": "공고", "role": "직무", "proposal": "제안",
             "replaces_date": "바꾸기 전 날짜", "job_path": "공고", "draft_dir": "제출 파일"}

# '수정 후 승인'에서 값을 바꾸지 못하게 잠그는 인자. 초안 파일·폴더 경로를 바꾸면
# 실행기(executor)의 초안 해시 검증을 우회할 수 있어 화면에서도 편집을 막는다.
LOCKED_ARGS = ("draft_path", "draft_dir")


def arg_locked(key: str) -> bool:
    """승인 카드 '수정 후 승인'에서 잠글 인자인지."""
    return key in LOCKED_ARGS


def resolve_today(text: Any, default: str) -> tuple[str, bool]:
    """사이드바 '판단 기준일' 입력 → (적용할 YYYY-MM-DD, 형식이 맞는지). 비었거나 틀리면 기본값으로."""
    try:
        return date.fromisoformat(str(text if text is not None else "").strip()).isoformat(), True
    except ValueError:
        return date.fromisoformat(default).isoformat(), False


def arrival_note(r: dict | None, subject: str) -> str | None:
    """메일 도착 뒤 알림 목록에 넣을 줄 (CPA-124). 승인 요청과, 승인할 것 없이 ACT로 끝난 결과(합격·불합격 같은 알림 전용).
    SILENT·DEFER 는 알리지 않는다(알림 제외 내역에만)."""
    if not r:
        return None
    if r.get("status") == "waiting_approval":
        return f"🔔 승인 요청: {subject}"
    if r.get("status") == "done" and (r.get("decision") or {}).get("decision") == "ACT":
        reason = ((r.get("decision") or {}).get("reason") or "").strip()
        return f"📬 알림: {subject}" + (f" · {reason[:80]}" if reason else "")
    return None


def approval_text(a: dict) -> str:
    """승인 요청 한 줄 설명. LangGraph 기본 문구(영어 'Tool execution requires approval …')는 숨기고 인자로 한국어 문장을 만든다."""
    desc = (a.get("description") or "").strip()
    if desc and not desc.startswith("Tool execution requires approval"):
        return desc
    g = a.get("args") or {}
    name = a.get("name")
    if name == "send_reply":
        return f"{g.get('to', '상대')}에게 회신을 보내요" + (f" (초안 {Path(g['draft_path']).name})" if g.get("draft_path") else "")
    if name == "add_calendar_event":
        when = " ".join(x for x in (g.get("date", ""), "~".join(x for x in (g.get("start", ""), g.get("end", "")) if x)) if x)
        if g.get("replaces_date"):   # 일정 변경 (executor 가 그날 같은 회사·종류 일정을 지우고 바꾼다)
            before = a.get("replaces") or f"{g['replaces_date']} 기존 일정"
            return f"일정 변경: {before} → {when} '{g.get('title', '일정')}'"
        return f"{when} '{g.get('title', '일정')}'을 캘린더에 넣어요".strip()
    if name == "submit_application":
        return f"{g.get('company', '')} 지원서를 제출해요".strip()
    if name == "propose_goal_change":
        return "목표 직무를 넓히자고 제안해요"
    return ACTION_LABEL.get(name, name or "")


def replaced_text(workspace: Path, args: dict) -> str:
    """replaces_date 가 가리키는 기존 일정(같은 날·회사·종류)을 '12-18 14:00~15:00 제목'으로. 못 찾으면 ""."""
    from wsformat.load import load_week
    try:
        d = date.fromisoformat(str(args.get("replaces_date"))[:10])
        week = load_week(Path(workspace), d - timedelta(days=d.weekday()))
    except (ValueError, TypeError, OSError):
        return ""
    for i in (week.items if week else []):
        if i.date == d and i.company == args.get("company") and i.kind == args.get("kind"):
            span = "~".join(x for x in (i.start, i.end) if x)
            return " ".join(x for x in (d.isoformat(), span, i.title) if x)
    return ""


def badge_of(row: dict, badges: dict[str, str], attention: frozenset[str] | set[str] = frozenset()) -> str:
    """처리 실패(재생이 남긴 by=gate, INSUFFICIENT_EVIDENCE DEFER)는 보통 보류와 구분해 보여 준다.
    '확인 필요'(needs_human 이거나 재검토 상한 소진, attention 에 든 이벤트)는 다시 볼 날짜가 없어 따로 표시한다."""
    if row.get("decision") == "DEFER" and (row.get("needs_human") or event_id_of(row) in attention):
        return "⚠️ 확인 필요"
    if row.get("by") == "gate" and row.get("rule") == "INSUFFICIENT_EVIDENCE":
        return "⚠️ 처리 실패, 내일 다시 시도"
    return badges.get(row.get("decision"), row.get("decision") or "")


def args_line(a: dict) -> str:
    """인자를 한국어 이름으로 한 줄에."""
    return " · ".join(f"{ARG_LABEL.get(k, k)}: {v}" for k, v in (a.get("args") or {}).items())


RULE_LABEL = {"DUPLICATE": "중복", "CLOSED": "마감", "COOLDOWN": "쿨다운", "TIMELINE": "일정", "CAPACITY": "주간 여력",
              "ROLE_MISMATCH": "직무 불일치", "INSUFFICIENT_EVIDENCE": "근거 부족", "USER_REJECTED": "거절함",
              "NO_CHANGE": "변경 없음", "FIT": "핏", "STRATEGY_SHIFT": "전략 변경", "SCHEDULE_CONFLICT": "일정 충돌"}


KIND_LABEL = {"document": "서류", "test": "테스트", "interview": "면접", "prep": "준비", "other": "기타"}

# 침묵 기록 탭의 규칙 설명 상자. AGENTS.md 침묵 규칙 표의 사용자용 한 줄.
RULE_HELP = {
    "DUPLICATE": "이미 처리한 메일·공고와 원문이 같아요.",
    "CLOSED": "마감이 지났거나 채용이 끝났어요.",
    "COOLDOWN": "최근 떨어진 회사라 다시 지원할 수 있는 날까지 기다려요.",
    "TIMELINE": "전형이 구직 마감일 안에 끝나지 않아요.",
    "CAPACITY": "이번 주 지원·면접 한도가 찼어요. 다음 주에 다시 봐요.",
    "ROLE_MISMATCH": "목표 직무와 달라요. 구직 기간 후반이면 넓히자고 제안해요.",
    "INSUFFICIENT_EVIDENCE": "판단에 필요한 정보(일시 등)가 아직 없어요. 확정 메일이 오면 다시 봐요.",
    "USER_REJECTED": "전에 거절하신 제안이라 다시 꺼내지 않아요.",
    "NO_CHANGE": "이미 캘린더·기록에 반영된 내용이라 할 일이 없어요.",
}


def action_rows(a: dict, meta: dict) -> list[tuple[str, str]]:
    """승인 카드의 행동별 표(받는 사람·답장할 메일·첨부 / 일정·종류 / 공고·제출 파일). 인자에 없는 값은 지어내지 않는다."""
    g = a.get("args") or {}
    name = a.get("name")
    if name == "send_reply":
        return [("받는 사람", g.get("to", "")), ("답장할 메일", subject_of(meta) or "-"),
                ("초안", g.get("draft_path", "")), ("첨부", "없음")]
    if name == "add_calendar_event":
        span = "~".join(x for x in (g.get("start", ""), g.get("end", "")) if x)
        when = " ".join(x for x in (g.get("date", ""), span) if x) + (f" ~ {g['end_date']}" if g.get("end_date") else "")
        company = meta.get("company") if g.get("company") and meta.get("company") else g.get("company", "")
        rows = [("일정", f"{g.get('title', '')} · {when}".strip(" ·")),
                ("종류", KIND_LABEL.get(g.get("kind", ""), g.get("kind", ""))), ("회사", company)]
        if g.get("replaces_date"):
            rows.append(("바꾸기 전", a.get("replaces") or f"{g['replaces_date']} 기존 일정"))
        return [r for r in rows if r[1]]
    if name == "submit_application":
        return [("공고", g.get("job_path", "")), ("제출 파일", g.get("draft_dir", ""))]
    return [(ARG_LABEL.get(k, k), str(v)) for k, v in g.items()]


def event_id_of(row: dict) -> str:
    """판단 로그 줄의 event(inbox/<id>.md) → <id>"""
    return Path(row.get("event", "")).stem


def silence_rows(log: list[dict]) -> list[dict]:
    """알리지 않은 판단(SILENT·DEFER)만, 최신순."""
    return [r for r in reversed(log) if r.get("kind") == "decision" and r.get("decision") in ("SILENT", "DEFER")]


def reason_of(dec: dict) -> str:
    return dec.get("reason") or dec.get("summary") or ""


def all_decisions(approvals: list[dict], choice: str, message: str = "") -> dict[int, dict]:
    if choice == "reject":
        return {a["index"]: {"type": "reject", "message": message or "사용자 거절"} for a in approvals}
    return {a["index"]: {"type": "approve"} for a in approvals}


def edited_decisions(approvals: list[dict], picks: dict[int, str], texts: dict[int, str], message: str = "") -> dict[int, dict]:
    """행동마다 승인/거절을 고르고, 인자 JSON 을 고쳤으면 edit 로 보낸다. JSON 이 틀리면 ValueError."""
    out: dict[int, dict] = {}
    for a in approvals:
        i = a["index"]
        if picks.get(i) == "reject":
            out[i] = {"type": "reject", "message": message or "사용자 거절"}
            continue
        args = json.loads(texts.get(i) or "{}")
        if not isinstance(args, dict):
            raise ValueError("인자는 JSON 객체여야 해요")
        out[i] = {"type": "approve"} if args == a.get("args", {}) else {"type": "edit", "args": args}
    return out


def fields_to_decisions(approvals: list[dict], picks: dict[int, str], fields: dict[int, dict[str, str]],
                        message: str = "") -> dict[int, dict]:
    """항목별 입력칸(수정 후 승인) → 결정. 입력은 모두 글자라, 원래 값이 글자가 아니면 JSON 으로 읽는다(틀리면 ValueError)."""
    out: dict[int, dict] = {}
    for a in approvals:
        i = a["index"]
        if picks.get(i) == "reject":
            out[i] = {"type": "reject", "message": message or "사용자 거절"}
            continue
        orig = a.get("args") or {}
        args = {}
        for k, v in orig.items():
            new = (fields.get(i) or {}).get(k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
            if isinstance(v, str):
                args[k] = new
            else:
                try:
                    args[k] = json.loads(new)
                except json.JSONDecodeError as e:
                    raise ValueError(f"{ARG_LABEL.get(k, k)} 값을 확인해 주세요") from e
        out[i] = {"type": "approve"} if args == orig else {"type": "edit", "args": args}
    return out


def error_text(e: BaseException) -> str:
    """에이전트 호출 중 예상 못 한 오류 → 화면 안내 한 줄. 파이썬 오류 전체(traceback)는 화면에 띄우지 않는다."""
    first = (str(e).splitlines() or [""])[0]
    low = first.lower()
    if "authentication" in low or "api key" in low or "api_key" in low or "401" in low:
        return "모델 키를 찾지 못했어요. 저장소 루트 .env 의 ANTHROPIC_API_KEY 를 확인해 주세요. 메일은 '다시 판단'에 남아 있어요."
    if "rate" in low and "limit" in low or "429" in low or "overloaded" in low or "529" in low:
        return "모델이 잠시 바빠요. 잠시 뒤 '다시 판단'을 눌러 주세요."
    # Anthropic 400: workspace 사용 한도·크레딧 소진. 날것의 BadRequestError 대신 할 일을 알려 준다.
    if "usage limit" in low or "credit balance" in low or ("400" in low and "invalid_request_error" in low):
        return ("모델 API 사용 한도나 크레딧을 다 썼어요. Anthropic 콘솔에서 사용량·결제(크레딧)를 확인해 주세요. "
                "키 없이 화면만 보려면 사이드바에서 '데모' 모드를 고르면 돼요. 메일은 '다시 판단'에 남아 있어요.")
    return f"판단 중 오류가 났어요({type(e).__name__}). 메일은 '다시 판단'에 남아 있어요. {first[:200]}".strip()


def result_parts(row: dict, outbox: list[dict]) -> tuple[str, str, str, str]:
    """승인 로그 한 줄 → (배지 글자, 배지 클래스, 문장, 구글 캘린더 링크)."""
    label = ACTION_LABEL.get(row.get("action"), row.get("action", ""))
    res = row.get("result")
    if res == "rejected":
        return "거절함", "b-silent", f"{label}: 거절하셨어요. 같은 제안은 다시 하지 않을게요.", ""
    if res == "refused":
        return "멈춤", "b-err", f"{label}: 실행 전 확인에서 멈췄어요. {row.get('message', '')}".strip(), ""
    link = ""
    if row.get("action") == "add_calendar_event":
        link = next((o.get("google_link") for o in outbox if o.get("action") == "add_calendar_event" and o.get("google_link")), "")
    return "실행함", "b-ok", f"{label}: 실행했어요(모의)", link


def result_line(row: dict, outbox: list[dict]) -> str:
    """승인 로그 한 줄 → 화면 문장. 구글 캘린더에 실제로 만들어졌으면 링크를 붙인다(CPA-56)."""
    label = ACTION_LABEL.get(row.get("action"), row.get("action", ""))
    res = row.get("result")
    if res == "rejected":
        return f"🚫 {label}: 거절하셨어요. 같은 제안은 다시 하지 않을게요."
    if res == "refused":
        return f"⚠️ {label}: 실행 전 확인에서 멈췄어요. {row.get('message', '')}".strip()
    line = f"✅ {label}: 실행했어요(모의)"
    if row.get("action") == "add_calendar_event":
        link = next((o.get("google_link") for o in outbox if o.get("action") == "add_calendar_event" and o.get("google_link")), "")
        if link:
            line += f" · [구글 캘린더에서 보기]({link})"
    return line
