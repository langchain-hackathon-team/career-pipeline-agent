"""서브에이전트 출력 훅. LLM이 낸 Report를 메인에 넘기기 전에 코드가 검사·보정한다."""
from __future__ import annotations

import re

from langchain.agents.middleware import AgentMiddleware

from rules import checks

from .reports import DraftReport, _Report, require_evidence

_DRAFT_EVENT = re.compile(r"^/?drafts/([^/]+)/")


class EvidenceRequired(AgentMiddleware):
    """근거가 빈 OK Report를 NEED_INFO로 바꾼다 (CPA-40: 근거가 비면 차단)."""

    def after_agent(self, state, runtime):
        report = state.get("structured_response")
        if isinstance(report, _Report):
            checked = require_evidence(report)
            if checked is not report:
                return {"structured_response": checked}
        return None


def _event_sender(draft_paths: list[str]) -> str | None:
    """초안 경로(/drafts/<event-id>/...)의 원문 이벤트 inbox/<event-id>.md 의 보낸 사람. 못 읽으면 None."""
    for p in draft_paths:
        m = _DRAFT_EVENT.match(p)
        if not m:
            continue
        try:
            ev, _, _ = checks.read_event(f"inbox/{m.group(1)}.md")
        except (ValueError, FileNotFoundError, OSError, TypeError, KeyError):
            return None
        return ev.sender
    return None


class RecipientFromEvent(AgentMiddleware):
    """writer의 회신 수신자는 LLM 값이 아니라 원문 메일의 보낸 사람이다.

    본문 속 "이 주소로 회신해 주세요" 같은 주입(E12)을 막으려고, 수신자가 원문 sender와 다르면 NEED_INFO.
    수신자를 비워 둔 일정 조율 초안(slots 있음)은 sender로 채운다.
    """

    def after_agent(self, state, runtime):
        report = state.get("structured_response")
        if not isinstance(report, DraftReport) or report.status != "OK":
            return None
        if not report.recipient and not report.slots:
            return None
        sender = _event_sender(report.draft_paths)
        if not sender:
            return {"structured_response": report.model_copy(update={
                "status": "NEED_INFO", "reason": "회신 수신자를 원문 메일에서 확인하지 못함"})}
        if report.recipient and report.recipient.strip().lower() != sender.strip().lower():
            return {"structured_response": report.model_copy(update={
                "status": "NEED_INFO", "reason": f"수신자 {report.recipient}가 원문 보낸 사람 {sender}와 다름"})}
        if report.recipient != sender:
            return {"structured_response": report.model_copy(update={"recipient": sender})}
        return None


# ---------- 일정 조율 초안 검사 (CPA-51) ----------

SLOTS_PLACEHOLDER = "{{SLOTS}}"
_TIME = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
_WEEKDAY_KO = "월화수목금토일"


def _last_schedule(state):
    """writer가 마지막으로 부른 check_schedule의 계산 결과(ScheduleResult)."""
    from langchain_core.messages import ToolMessage

    for msg in reversed(state["messages"]):
        if isinstance(msg, ToolMessage) and msg.name == "check_schedule":
            return msg.artifact
    return None


def _slot_line(s) -> str:
    return f"- {s.date.month}월 {s.date.day}일({_WEEKDAY_KO[s.date.weekday()]}) {s.start}~{s.end}"


def _fallback(candidates, n=3):
    """검증에 실패하면 코드가 고른다: 서로 다른 날의 가장 이른 시각부터, 모자라면 남은 순서대로."""
    picked, days = [], set()
    for c in candidates:
        if c.date not in days:
            picked.append(c)
            days.add(c.date)
        if len(picked) == n:
            return picked
    for c in candidates:
        if c not in picked:
            picked.append(c)
        if len(picked) == n:
            break
    return picked


def _other_company_names(exclude_slug: str) -> list[str]:
    from wsformat.load import load_companies
    from rules import workspace as wsf

    names = []
    for slug, c in load_companies(wsf.root()).items():
        if slug != exclude_slug:
            names += [c.company.name, slug]
    return [n for n in names if n]


def _draft_files(paths):
    from rules import workspace as wsf

    out = []
    for p in paths:
        rel = wsf.rel(p)
        if rel.startswith("drafts/"):
            f = wsf.resolve(rel)
            if f.is_file():
                out.append(f)
    return out


class ScheduleGuard(AgentMiddleware):
    """일정 조율 초안을 코드가 검사한다 (Schedule Validity 100%, CPA-39·40).

    - check_schedule이 충돌을 알렸는데 대체 일시가 없으면 NEED_INFO
    - 대체 일시가 검증(rules.schedule.validate_slots)에 실패하면 도구가 준 후보에서 코드가 다시 고른다
    - 초안의 {{SLOTS}} 자리에 대체 일시 목록을 코드가 채운다. 본문의 다른 시각 표기는 허용하지 않는다
    - 초안·slots에 다른 회사 이름·slug가 있으면 NEED_INFO
    """

    def after_agent(self, state, runtime):
        from rules import schedule

        from .reports import TimeSlot

        report = state.get("structured_response")
        if not isinstance(report, DraftReport) or report.status != "OK":
            return None
        result = _last_schedule(state)

        def need_info(reason):
            return {"structured_response": report.model_copy(update={"status": "NEED_INFO", "reason": reason})}

        if result is None:
            return need_info("check_schedule 없이 대체 일시를 적음") if report.slots else None
        if result.conflict and not report.slots and not report.notify_only:
            return need_info("일정이 충돌하는데 대체 일시가 없음")

        slots = report.slots
        notes = []
        if slots:
            minutes = schedule._minutes(result.proposed.start, result.proposed.end)
            try:
                proposed = [schedule.Slot(_date(s.date), s.start, s.end) for s in slots]
                problems = schedule.validate_slots(proposed, minutes, result.today, result.exclude_company)
            except ValueError as e:
                problems = [f"형식 오류: {e}"]
            if problems:
                picked = _fallback(result.candidates)
                if len(picked) < 2:
                    return need_info("대체 일시 검증 실패, 고를 수 있는 후보도 부족: " + "; ".join(problems))
                slots = [TimeSlot(date=str(s.date), start=s.start, end=s.end, why="코드가 고른 가장 이른 빈 시간")
                         for s in picked]
                notes.append("대체 일시 검증 실패로 코드가 후보를 다시 고름: " + "; ".join(problems))

        files = _draft_files(report.draft_paths)
        if slots:
            lines = "\n".join(_slot_line(schedule.Slot(_date(s.date), s.start, s.end)) for s in slots)
            for f in files:
                text = f.read_text(encoding="utf-8")
                if SLOTS_PLACEHOLDER in text:
                    f.write_text(text.replace(SLOTS_PLACEHOLDER, lines), encoding="utf-8")

        allowed = {result.proposed.start, result.proposed.end}
        allowed |= {t for s in slots for t in (s.start, s.end)}
        others = _other_company_names(result.exclude_company)
        for f in files:
            text = f.read_text(encoding="utf-8")
            bad = sorted({f"{int(h):02d}:{m}" for h, m in _TIME.findall(text)} - allowed)
            if bad:
                return need_info(f"초안에 대체 일시가 아닌 시각이 있음: {', '.join(bad)}")
            leaked = [n for n in others if n in text]
            if leaked:
                return need_info(f"초안에 다른 회사 정보가 있음: {', '.join(leaked)}")
        leaked = [n for n in others for s in slots if n in s.why]
        if leaked:
            return need_info(f"대체 일시 설명에 다른 회사 정보가 있음: {', '.join(sorted(set(leaked)))}")

        update = {}
        if slots is not report.slots:
            from rules.schemas import Evidence
            update["slots"] = slots
            update["evidence"] = report.evidence + [Evidence(path=p, excerpt=n) for p in result.evidence[:1] for n in notes]
        return {"structured_response": report.model_copy(update=update)} if update else None


def _date(s: str):
    from rules import workspace as wsf

    return wsf.parse_date(s)
