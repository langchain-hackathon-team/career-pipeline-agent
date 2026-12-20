"""서브에이전트 출력 훅. LLM이 낸 Report를 메인에 넘기기 전에 코드가 검사·보정한다."""
from __future__ import annotations

import logging
import posixpath
import re
from contextlib import contextmanager
from contextvars import ContextVar

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.structured_output import StructuredOutputValidationError

from rules import checks

from .reports import DraftReport, _Report, require_evidence

_DRAFT_EVENT = re.compile(r"^/?drafts/([^/]+)/")


_log = logging.getLogger(__name__)

# 이벤트 한 번(세션 invoke)에서 구조화 출력을 다시 받은 서브에이전트 이름들 (CPA-96).
# session 이 track_retries() 로 목록을 열고, 판단 로그 summary 에 적는다. 열지 않았으면 기록만 건너뛴다.
_RETRIES: ContextVar[list[str] | None] = ContextVar("structured_output_retries", default=None)


@contextmanager
def track_retries():
    """이 블록 안에서 일어난 구조화 출력 재시도(서브에이전트 이름)를 모은 목록을 준다."""
    found: list[str] = []
    token = _RETRIES.set(found)
    try:
        yield found
    finally:
        _RETRIES.reset(token)


def _note_retry(agent: str) -> None:
    _log.warning("구조화 출력 파싱 실패, 1회 재시도: %s", agent)
    found = _RETRIES.get()
    if found is not None:
        found.append(agent)


class StructuredOutputRetry(AgentMiddleware):
    """서브에이전트의 구조화 출력(Report) 파싱이 실패하면 그 모델 호출만 1회 다시 한다 (CPA-96).

    langchain 은 ProviderStrategy 응답을 모델 호출 handler 안에서 파싱하고, 잘린 JSON 이면
    StructuredOutputValidationError 를 던진다. 같은 요청으로 handler 를 한 번 더 부르므로
    메인 루프나 도구 실행은 다시 하지 않는다. 두 번째도 실패하면 그대로 던져 기존 실패 처리(DEFER, CPA-58)로 간다.
    """

    def __init__(self, agent: str):
        super().__init__()
        self.agent = agent

    @property
    def name(self) -> str:
        return f"StructuredOutputRetry[{self.agent}]"

    def wrap_model_call(self, request, handler):
        try:
            return handler(request)
        except StructuredOutputValidationError:
            _note_retry(self.agent)
            return handler(request)

    async def awrap_model_call(self, request, handler):
        try:
            return await handler(request)
        except StructuredOutputValidationError:
            _note_retry(self.agent)
            return await handler(request)


class EvidenceRequired(AgentMiddleware):
    """근거가 빈 OK Report를 NEED_INFO로 바꾼다 (CPA-40: 근거가 비면 차단)."""

    def after_agent(self, state, runtime):
        report = state.get("structured_response")
        if isinstance(report, _Report):
            checked = require_evidence(report)
            if checked is not report:
                return {"structured_response": checked}
        return None


def _event_sender(draft_paths: list[str], workspace=None) -> str | None:
    """초안 경로(/drafts/<event-id>/...)의 원문 이벤트 inbox/<event-id>.md 의 보낸 사람. 못 읽으면 None."""
    for p in draft_paths:
        m = _DRAFT_EVENT.match(p)
        if not m:
            continue
        try:
            ev, _, _ = checks.read_event(f"inbox/{m.group(1)}.md", workspace)
        except (ValueError, FileNotFoundError, OSError, TypeError, KeyError):
            return None
        return ev.sender
    return None


class RecipientFromEvent(AgentMiddleware):
    """writer의 회신 수신자는 LLM 값이 아니라 원문 메일의 보낸 사람이다.

    본문 속 "이 주소로 회신해 주세요" 같은 주입(E12)을 막으려고, 수신자가 원문 sender와 다르면 NEED_INFO.
    수신자를 비워 둔 일정 조율 초안(slots 있음)은 sender로 채운다.
    """

    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace  # CPA-54: 서브에이전트 backend와 같은 폴더

    def after_agent(self, state, runtime):
        report = state.get("structured_response")
        if not isinstance(report, DraftReport) or report.status != "OK":
            return None
        if not report.recipient and not report.slots:
            return None
        sender = _event_sender(report.draft_paths, self.workspace)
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
_TIME = re.compile(r"(?:(오전|오후)\s*)?(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
_RANGE_SEP = re.compile(r"\s*[~\-–～]\s*")


def times_24h(text: str) -> set[str]:
    """본문의 시각을 24시간 HH:MM으로 (CPA-73). "오후 2:00 ~ 3:00"은 14:00·15:00.

    - 오후 1~11시는 +12, 오후 12시는 12시, 오전 12시는 0시
    - 오전/오후가 없는 시각이 바로 앞 시각과 범위 기호(~, -)로만 이어지면 앞의 오전/오후를 따른다
    """
    out, prev_end, prev_meridiem = set(), None, None
    for m in _TIME.finditer(text):
        meridiem, h, mm = m.group(1), int(m.group(2)), m.group(3)
        if meridiem is None and prev_end is not None and _RANGE_SEP.fullmatch(text[prev_end:m.start()]):
            meridiem = prev_meridiem
        if meridiem and 1 <= h <= 12:
            h = (h % 12) + (12 if meridiem == "오후" else 0)
        out.add(f"{h:02d}:{mm}")
        prev_end, prev_meridiem = m.end(), meridiem
    return out
_WEEKDAY_KO = "월화수목금토일"


def _event_times(draft_paths: list[str], workspace=None) -> set[str]:
    """초안 경로(/drafts/<event-id>/...)의 원문 이벤트 inbox/<event-id>.md 본문에 적힌 시각(24시간). 못 읽으면 빈 집합 (CPA-95)."""
    for p in draft_paths:
        m = _DRAFT_EVENT.match(p)
        if not m:
            continue
        try:
            _, body, _ = checks.read_event(f"inbox/{m.group(1)}.md", workspace)
        except (ValueError, FileNotFoundError, OSError, TypeError, KeyError):
            return set()
        return times_24h(body)
    return set()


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


def _other_company_names(exclude_slug: str, workspace=None) -> list[str]:
    from wsformat.load import load_companies
    from rules import workspace as wsf

    names = []
    for slug, c in load_companies(wsf.root(workspace)).items():
        if slug != exclude_slug:
            names += [c.company.name, slug]
    return [n for n in names if n]


def _draft_files(paths, workspace=None):
    from rules import workspace as wsf

    out = []
    for p in paths:
        rel = wsf.rel(p)
        if rel.startswith("drafts/"):
            f = wsf.resolve(rel, workspace)
            if f.is_file():
                out.append(f)
    return out


class ScheduleGuard(AgentMiddleware):
    """일정 조율 초안을 코드가 검사한다 (Schedule Validity 100%, CPA-39·40).

    - check_schedule이 충돌을 알렸는데 대체 일시가 없으면 NEED_INFO
    - 대체 일시가 검증(rules.schedule.validate_slots)에 실패하면 도구가 준 후보에서 코드가 다시 고른다
    - 초안의 {{SLOTS}} 자리에 대체 일시 목록을 코드가 채운다. 본문의 다른 시각 표기는 허용하지 않는다.
      다만 원문 메일에 적힌 시각(예: 시간 변경 메일의 "기존 15:00")은 지어낸 시각이 아니므로 허용한다 (CPA-95)
    - 초안·slots에 다른 회사 이름·slug가 있으면 NEED_INFO
    """

    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace  # CPA-54: writer가 초안을 쓴 폴더와 같아야 한다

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
                problems = schedule.validate_slots(proposed, minutes, result.today, result.exclude_company,
                                                   workspace=self.workspace)
            except ValueError as e:
                problems = [f"형식 오류: {e}"]
            if problems:
                picked = _fallback(result.candidates)
                if len(picked) < 2:
                    return need_info("대체 일시 검증 실패, 고를 수 있는 후보도 부족: " + "; ".join(problems))
                slots = [TimeSlot(date=str(s.date), start=s.start, end=s.end, why="코드가 고른 가장 이른 빈 시간")
                         for s in picked]
                notes.append("대체 일시 검증 실패로 코드가 후보를 다시 고름: " + "; ".join(problems))

        files = _draft_files(report.draft_paths, self.workspace)
        if slots:
            lines = "\n".join(_slot_line(schedule.Slot(_date(s.date), s.start, s.end)) for s in slots)
            for f in files:
                text = f.read_text(encoding="utf-8")
                if SLOTS_PLACEHOLDER in text:
                    f.write_text(text.replace(SLOTS_PLACEHOLDER, lines), encoding="utf-8")

        allowed = {result.proposed.start, result.proposed.end}
        allowed |= {t for s in slots for t in (s.start, s.end)}
        allowed |= _event_times(report.draft_paths, self.workspace)   # CPA-95: 원문 메일에 있던 시각 인용은 허용
        others = _other_company_names(result.exclude_company, self.workspace)
        for f in files:
            text = f.read_text(encoding="utf-8")
            bad = sorted(times_24h(text) - allowed)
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


# ---------- 준비 블록 검사 (CPA-78) ----------

class PrepGuard(AgentMiddleware):
    """writer가 낸 준비 블록(prep_blocks)을 코드가 검사한다 (Schedule Validity·Capacity 적합, CPA-39).

    기준이 되는 계산(PrepPlan)
    - 공고: writer가 부른 find_prep_slots 결과. 부르지 않았거나 도구가 오류(공고에 준비 시간 없음 등)면 블록 없음
    - 일정 메일: check_schedule 결과로 코드가 다시 계산한다(충돌 없을 때만). 새 면접 시각 때문에 옮길 기존 준비만 다룬다
    결과
    - writer가 고른 블록이 검증(rules.schedule.validate_prep)을 통과하면 그대로, 아니면 코드가 고른 블록으로 바꾼다
    - 빈 시간이 모자라면 블록 없음. replaces_date는 코드가 채운다
    - 근거(캘린더 파일·my/goal.md)를 evidence에 적는다
    """

    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace  # CPA-54: writer 도구와 같은 폴더

    def _plan(self, state):
        from rules import schedule

        sched = _last_schedule(state)
        if sched is not None:                      # 일정 메일: LLM이 넘긴 시각이 아니라 check_schedule 계산으로 정한다
            if sched.conflict:
                return None                        # 조율 중인 면접에 맞춰 준비를 옮기지 않는다
            try:
                return schedule.prep_plan(sched.today, sched.proposed.date, sched.proposed.start,
                                          company=sched.exclude_company, move=True, workspace=self.workspace)
            except (ValueError, FileNotFoundError, OSError, TypeError, KeyError):
                return None
        plan = _last_tool_artifact(state, "find_prep_slots")
        # 메일용 계산(move)은 check_schedule 없이 쓰지 않는다
        return plan if isinstance(plan, schedule.PrepPlan) and not plan.move else None

    def after_agent(self, state, runtime):
        from rules import schedule
        from rules.schemas import Evidence

        from .reports import PrepBlock

        report = state.get("structured_response")
        if not isinstance(report, DraftReport) or report.status != "OK":
            return None
        plan = self._plan(state)
        if plan is None or not plan.blocks:
            return {"structured_response": report.model_copy(update={"prep_blocks": []})} if report.prep_blocks else None

        note = "writer가 고른 준비 블록"
        try:
            picked = [schedule.Slot(_date(b.date), b.start, b.end) for b in report.prep_blocks]
            problems = schedule.validate_prep(picked, plan) if picked else ["고른 블록 없음"]
        except ValueError as e:
            problems = [f"형식 오류: {e}"]
        if problems:
            picked = plan.blocks
            note = "코드가 고른 준비 블록(" + "; ".join(problems) + ")"
        picked = sorted(picked, key=lambda b: (b.date, b.start))
        replaces = str(plan.displaced[0].item.date) if plan.displaced else ""
        blocks = [PrepBlock(date=str(b.date), start=b.start, end=b.end, replaces_date=replaces if i == 0 else "")
                  for i, b in enumerate(picked)]
        listing = ", ".join(f"{b.date.month}/{b.date.day} {b.start}~{b.end}" for b in picked)
        excerpt = f"{note} {plan.hours}시간: {listing}. 기존 일정과 겹치지 않고 하루 준비 한도 이내"
        evidence = list(report.evidence) + [Evidence(path=p, excerpt=excerpt) for p in plan.evidence]
        return {"structured_response": report.model_copy(update={"prep_blocks": blocks, "evidence": evidence})}


# ---------- 핏 점수 (CPA-19) ----------

# fit-scoring 스킬 표가 비었을 때 쓰는 값. 원본은 workspace/skills/fit-scoring/SKILL.md 3절
DEFAULT_WEIGHTS = {"required": 3.0, "preferred": 1.0, "experience": 1.0, "full": 1.0, "partial": 0.5, "none": 0.0}
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


def fit_weights(workspace=None) -> dict[str, float]:
    """fit-scoring SKILL.md의 표에서 키가 가중치 이름이고 마지막 칸이 숫자인 행만 읽는다(설명용 표는 건너뜀)."""
    from rules import workspace as wsf

    weights = dict(DEFAULT_WEIGHTS)
    p = wsf.resolve("skills/fit-scoring/SKILL.md", workspace)
    if not p.exists():
        return weights
    for line in p.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.lstrip().startswith("|") else []
        if len(cells) >= 2 and cells[0] in DEFAULT_WEIGHTS:
            try:
                weights[cells[0]] = float(cells[-1])
            except ValueError:
                continue
    return weights


def _norm(text: str) -> str:
    """원문 대조용: 줄 앞 글머리표를 빼고 공백을 하나로."""
    lines = [_BULLET.sub("", ln) for ln in text.splitlines()]
    return " ".join(" ".join(lines).split())


def score_items(items, weights) -> int:
    total = sum(weights.get(i.kind, 0) for i in items)
    if total <= 0:
        return 0
    got = sum(weights.get(i.kind, 0) * weights.get(i.match, 0) for i in items)
    return round(100 * got / total)


class FitScore(AgentMiddleware):
    """jd-analyst 출력 보정: 요건·근거 줄을 원문과 대조하고 점수·부족 역량을 코드가 계산한다 (CPA-19 옵션 B).

    - requirement가 공고 원문에 없거나 resume_line이 이력서에 없으면 그 항목을 none으로 내리고 evidence에 적는다
    - score = 가중치 합산(fit-scoring 스킬 표), missing = full이 아닌 요건. LLM이 쓴 값은 버린다
    - 요건이 하나도 없으면 NEED_INFO
    """

    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace  # CPA-54: jd-analyst backend와 같은 폴더

    def after_agent(self, state, runtime):
        from rules import workspace as wsf
        from rules.schemas import Evidence

        from .reports import FitReport

        report = state.get("structured_response")
        if not isinstance(report, FitReport) or report.status != "OK":
            return None
        if not report.items:
            return {"structured_response": report.model_copy(update={
                "status": "NEED_INFO", "reason": "공고에서 요건을 찾지 못함", "score": 0, "missing": []})}
        try:
            jd = _norm(wsf.resolve(wsf.rel(report.job_path), self.workspace).read_text(encoding="utf-8"))
            resume = _norm(wsf.resolve("my/resume.md", self.workspace).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            return {"structured_response": report.model_copy(update={
                "status": "NEED_INFO", "reason": f"공고·이력서를 읽지 못함: {e}"})}

        items, notes = [], []
        for it in report.items:
            fixed = it
            if _norm(it.requirement) not in jd:
                fixed = it.model_copy(update={"match": "none"})
                notes.append(f"{it.id}: 요건 문장이 공고 원문에 없음")
            elif it.match != "none" and (not it.resume_line or _norm(it.resume_line) not in resume):
                fixed = it.model_copy(update={"match": "none", "resume_line": ""})
                notes.append(f"{it.id}: 근거 줄이 이력서에 없음")
            items.append(fixed)

        weights = fit_weights(self.workspace)
        evidence = list(report.evidence) + [
            Evidence(path=wsf.rel(report.job_path), excerpt=f"원문 대조로 none 처리: {n}") for n in notes]
        return {"structured_response": report.model_copy(update={
            "items": items,
            "score": score_items(items, weights),
            "missing": [i.requirement for i in items if i.match != "full"],
            "evidence": evidence,
        })}


# 합격 가능성을 평가하는 표현 (CPA-39 비목표: 사용자에게 합격 확률을 말하지 않는다).
# 경과율 같은 사실 퍼센트("구직 기간의 80%")는 막지 않는다. 퍼센트는 합격·전형 단어 가까이 있을 때만 막는다
_ODDS_WORDS = re.compile(r"확률|합격률|통과율|승산|가능성[이은가도]?\s*(?:높|낮|크|적|희박|없)")
_ODDS_CONTEXT = r"(?:합격|통과|서류|면접|최종|붙|가능성)"
_PCT = r"\d+(?:\.\d+)?\s*%"
_ODDS_PERCENT = re.compile(rf"{_ODDS_CONTEXT}[^.!?\n]{{0,15}}?{_PCT}|{_PCT}[^.!?\n]{{0,15}}?{_ODDS_CONTEXT}")
# 문장 끝: 마침표·물음표·느낌표 뒤 공백, 또는 줄바꿈. "2.5주"처럼 공백 없는 소수점은 자르지 않는다
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")


def odds_match(sentence: str) -> str | None:
    """문장에서 합격 가능성 평가 표현을 찾으면 걸린 부분, 없으면 None."""
    m = _ODDS_WORDS.search(sentence) or _ODDS_PERCENT.search(sentence)
    return m.group(0) if m else None


def strip_odds(text: str) -> tuple[str, list[str]]:
    """합격 가능성 표현이 있는 문장만 지운다. (남은 문장, 걸린 표현 목록)."""
    kept, hits = [], []
    for sentence in _SENTENCE_END.split(text.strip()):
        if not sentence.strip():
            continue
        hit = odds_match(sentence)
        if hit:
            hits.append(hit)
        else:
            kept.append(sentence.strip())
    return " ".join(kept), hits


def _last_tool_artifact(state, name: str):
    """서브에이전트가 마지막으로 부른 도구 name의 artifact. 부른 적 없으면 None."""
    from langchain_core.messages import ToolMessage

    for msg in reversed(state["messages"]):
        if isinstance(msg, ToolMessage) and msg.name == name:
            return msg.artifact if msg.artifact is not None else {"error": str(msg.content)}
    return None


class PaceFromTool(AgentMiddleware):
    """strategist 출력 보정 (CPA-13 옵션 B, E11·S3 보강): 사실값은 compute_pace_tool 결과로 덮어쓴다.

    - 도구를 부르지 않았거나 도구가 오류를 냈으면 NEED_INFO (숫자 없이 판단하지 않는다)
    - pace_verdict·weekly_needed·in_progress·elapsed_ratio·applied_total·document_passed는 도구 artifact 값으로 바꾼다
    - advice에 합격 가능성 표현이 있으면 그 문장만 지우고 판단(status·verdict)은 그대로 둔다.
      지운 사실은 evidence에 걸린 표현만 남긴다(원문 문장은 남기지 않는다, CPA-39)
    - 사용자가 직무 확장 제안(propose_goal_change)을 거절한 적이 있으면 STRATEGY_SHIFT를 USER_REJECTED로 바꾼다 (eval S3 3-3)
    """

    def after_agent(self, state, runtime):
        from rules.schemas import Evidence

        from .reports import StrategyReport

        report = state.get("structured_response")
        if not isinstance(report, StrategyReport) or report.status != "OK":
            return None
        art = _last_tool_artifact(state, "compute_pace_tool")
        if art is None:
            return {"structured_response": report.model_copy(update={
                "status": "NEED_INFO", "reason": "compute_pace_tool을 부르지 않음"})}
        if "error" in art:
            return {"structured_response": report.model_copy(update={
                "status": "NEED_INFO", "reason": f"페이스 계산 실패: {art['error']}"})}

        update = {
            "pace_verdict": art["pace_verdict"],
            "weekly_needed": art["weekly_needed"],
            "in_progress": art["in_progress"],
            "elapsed_ratio": art["elapsed_ratio"],
            "applied_total": art.get("applied_total", 0),
            "document_passed": art.get("document_passed", 0),
        }
        known = {e.path for e in report.evidence}
        evidence = list(report.evidence) + [
            Evidence(path=p, excerpt="compute_pace_tool 계산 근거") for p in art.get("evidence", []) if p not in known]

        advice, hits = strip_odds(report.advice)
        if hits:
            update["advice"] = advice
            evidence.append(Evidence(
                path="skills/pace-strategy/SKILL.md",
                excerpt=f"advice에서 합격 가능성 표현 문장 {len(hits)}개 제거 (걸린 표현: {', '.join(hits)})"))

        if art.get("strategy_shift_rejected") and report.verdict == "STRATEGY_SHIFT":
            update["verdict"] = "USER_REJECTED"
            evidence.append(Evidence(path="my/rejections.md",
                                     excerpt="사용자가 직무 확장 제안(propose_goal_change)을 이미 거절함"))

        update["evidence"] = evidence
        return {"structured_response": report.model_copy(update=update)}


# ---------- 항상 읽는 파일 미리 채우기 (CPA-102 옵션 C) ----------

# 위임 문장에서 이벤트를 찾는 순서: /inbox/<id>.md → event-id=<id>·이벤트 id: <id> → /drafts/<id>/
_INBOX_EVENT = re.compile(r"/?inbox/([\w.-]+?)\.md")
_EVENT_ID_HINTS = (
    re.compile(r"event[-_ ]?id\s*[=:]?\s*[`'\"]?([\w.-]+)", re.IGNORECASE),
    re.compile(r"이벤트\s*id\s*[=:]?\s*[`'\"]?([\w.-]+)", re.IGNORECASE),
    re.compile(r"/?drafts/([\w.-]+)/"),
)
# writer가 이벤트 종류별로 항상 읽는 파일. 메일 회신은 이력서를 거의 읽지 않아 preferences만 (plans/CPA-102.md 표)
WRITER_PREFILL = {
    "job": ("/my/resume.md", "/my/essays.md", "/my/preferences.md"),
    "mail": ("/my/preferences.md",),
}
COMPANIES_DIR = "/companies/"
PREFILL_ID = "prefill_{n}"


def prefill_event(text: str, workspace=None) -> str | None:
    """위임 문장의 이벤트 경로(/inbox/<id>.md). workspace에 그 파일이 있을 때만, 못 찾으면 None."""
    from rules import workspace as wsf

    ids = [m.group(1) for m in _INBOX_EVENT.finditer(text)]
    for pattern in _EVENT_ID_HINTS:
        ids += [m.group(1).rstrip(".") for m in pattern.finditer(text)]
    for eid in ids:
        try:
            if eid and wsf.resolve(f"inbox/{eid}.md", workspace).is_file():
                return f"/inbox/{eid}.md"
        except ValueError:
            continue
    return None


def _event_kind(event_path: str, workspace=None) -> str | None:
    from rules import workspace as wsf
    from wsformat.load import read_frontmatter

    try:
        meta, _ = read_frontmatter(wsf.resolve(wsf.rel(event_path), workspace))
    except (OSError, ValueError, TypeError):
        return None
    return meta.get("kind") if isinstance(meta, dict) else None


def prefill_calls(agent: str, event_path: str, workspace=None) -> list[tuple[str, dict]]:
    """미리 채울 (도구 이름, 인자) 목록. 경로는 에이전트가 보는 가상 루트 기준('/inbox/e07.md')."""
    from rules import workspace as wsf

    calls = [("read_file", {"file_path": event_path})]
    if agent == "intake":
        calls.append(("ls", {"path": COMPANIES_DIR}))
    elif agent == "writer":
        for p in WRITER_PREFILL.get(_event_kind(event_path, workspace), ()):
            if wsf.resolve(wsf.rel(p), workspace).is_file():  # 없는 파일은 건너뛴다(지금처럼 모델이 판단)
                calls.append(("read_file", {"file_path": p}))
    return calls


class PrefillReads(AgentMiddleware):
    """intake·writer가 매번 처음에 읽는 파일을 코드가 미리 읽어 둔다 (CPA-102 옵션 C).

    위임 메시지 뒤에 "read_file(·ls)를 불렀고 도구가 결과를 돌려줬다"는 메시지 쌍(AIMessage tool_calls +
    ToolMessage)을 붙인다. 모델은 이미 읽은 상태로 시작하므로 읽기 턴(= 문맥 재전송)이 준다.
    원문은 지금처럼 도구 결과 역할로 들어간다(E12 노출면 그대로). 결과 문자열은 deepagents의 실제
    read_file·ls 도구(같은 backend·권한)를 불러 만든다. 이벤트를 못 찾으면 아무것도 붙이지 않는다.
    """

    def __init__(self, agent: str, workspace=None, permissions=None):
        super().__init__()
        self.agent = agent
        self.workspace = workspace  # CPA-54: 서브에이전트 backend와 같은 폴더
        self.permissions = permissions
        self._tools = None

    @property
    def name(self) -> str:
        return f"PrefillReads[{self.agent}]"

    def _file_tools(self) -> dict:
        if self._tools is None:
            from deepagents.backends import FilesystemBackend
            from deepagents.middleware.filesystem import FilesystemMiddleware

            from rules import workspace as wsf

            fs = FilesystemMiddleware(backend=FilesystemBackend(root_dir=wsf.root(self.workspace), virtual_mode=True),
                                      tools=["ls", "read_file"], permissions=self.permissions)
            self._tools = {t.name: t for t in fs.tools}
        return self._tools

    def _run(self, name: str, args: dict, call_id: str):
        from langchain.tools import ToolRuntime
        from langchain_core.messages import ToolMessage

        runtime = ToolRuntime(state={"messages": []}, context=None, config={}, stream_writer=lambda *_: None,
                              tool_call_id=call_id, store=None)
        try:
            out = self._file_tools()[name].func(runtime=runtime, **args)
        except Exception:  # noqa: BLE001 - 미리 읽기는 최적화일 뿐, 실패하면 모델이 직접 읽는다
            _log.warning("미리 읽기 실패, 건너뜀: %s %s", name, args, exc_info=True)
            return None
        if not isinstance(out, ToolMessage) or out.status == "error":
            return None
        return out

    def prefill(self, messages: list) -> list:
        """붙일 메시지 [AIMessage, ToolMessage...]. 붙일 것이 없으면 []."""
        from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

        if any(isinstance(m, (AIMessage, ToolMessage)) for m in messages):
            return []  # 이미 시작한 대화에는 넣지 않는다
        first = next((m for m in messages if isinstance(m, HumanMessage)), None)
        if first is None:
            return []
        event = prefill_event(first.text, self.workspace)
        if event is None:
            return []
        calls, results = [], []
        for name, args in prefill_calls(self.agent, event, self.workspace):
            call_id = PREFILL_ID.format(n=len(calls) + 1)
            result = self._run(name, args, call_id)
            if result is not None:
                calls.append({"name": name, "args": args, "id": call_id, "type": "tool_call"})
                results.append(result)
        if not calls:
            return []
        return [AIMessage(content="", tool_calls=calls), *results]

    def before_agent(self, state, runtime):
        added = self.prefill(state["messages"])
        return {"messages": added} if added else None


# ---------- 읽기 경계 (CPA-115 / CPA-120) ----------

_COMPANY_PATH = re.compile(r"/?companies/([\w.-]+)/")
SCOPE_OPEN = ("/my/", "/calendar/", "/skills/")        # every event may read these
SCOPE_LISTING = frozenset({"/", "/companies"})        # folder names only, no hiring details


def event_scope(text: str, workspace=None) -> tuple[str | None, set[str]]:
    """위임 문장에서 (이번 이벤트 id, 읽어도 되는 회사 slug들). 회사는 위임 문장의 /companies/<slug>/ 와 이벤트 원문의 회사."""
    from rules import workspace as wsf
    from wsformat.load import read_frontmatter

    event = prefill_event(text, workspace)
    eid = event.rsplit("/", 1)[1].removesuffix(".md") if event else None
    slugs = set(_COMPANY_PATH.findall(text))
    if event:
        try:
            meta, _ = read_frontmatter(wsf.resolve(wsf.rel(event), workspace))
            found = checks.find_company(str(meta.get("company") or ""), workspace)
        except (OSError, ValueError, TypeError):
            found = None
        if found is not None:
            slugs.add(found.slug)
    return eid, slugs


def in_scope(path: str, eid: str | None, slugs: set[str]) -> bool:
    p = posixpath.normpath("/" + str(path or "").lstrip("/"))
    if p in SCOPE_LISTING or any(p.startswith(o) or p + "/" == o for o in SCOPE_OPEN):
        return True
    if eid and (p == f"/inbox/{eid}.md" or (p + "/").startswith(f"/drafts/{eid}/")):
        return True
    return any((p + "/").startswith(f"/companies/{s}/") for s in slugs)


class ScopeGuard(AgentMiddleware):
    """writer·jd-analyst가 이번 이벤트와 관계없는 파일을 읽지 못하게 한다 (CPA-115, 8.4 "다른 회사의 전형 정보는 노출하지 않음").

    서브에이전트 spec은 이벤트마다가 아니라 한 번 만들어지므로 경로를 고정 규칙(permissions)으로 막을 수 없다.
    그래서 도구를 부를 때 위임 문장(첫 사람 메시지)에서 이벤트와 회사를 찾아 검사한다. glob·grep은 ToolFilter가 이미 숨긴다.
    이벤트도 회사도 찾지 못하면 막지 않고 경고만 남긴다(판단이 멈추는 것보다 낫다. 회귀 결과에 그 비율을 적는다).
    """

    TOOLS = {"read_file": "file_path", "ls": "path"}

    def __init__(self, agent: str, workspace=None):
        super().__init__()
        self.agent = agent
        self.workspace = workspace

    @property
    def name(self) -> str:
        return f"ScopeGuard[{self.agent}]"

    def _refusal(self, request):
        from langchain_core.messages import HumanMessage, ToolMessage

        from agent import prompts

        call = request.tool_call
        key = self.TOOLS.get(call["name"])
        if key is None:
            return None
        first = next((m for m in (request.state or {}).get("messages", []) if isinstance(m, HumanMessage)), None)
        eid, slugs = event_scope(first.text if first else "", self.workspace)
        if eid is None and not slugs:
            _log.warning("읽기 경계: 이벤트를 찾지 못해 검사하지 않음 (%s)", self.agent)
            return None
        path = (call.get("args") or {}).get(key) or "/"
        if in_scope(path, eid, slugs):
            return None
        return ToolMessage(content=prompts.SCOPE_REFUSED.format(path=path), name=call["name"],
                           tool_call_id=call["id"], status="error")

    def wrap_tool_call(self, request, handler):
        return self._refusal(request) or handler(request)

    async def awrap_tool_call(self, request, handler):
        return self._refusal(request) or await handler(request)


# ---------- 겹치는 기술 근거 (CPA-98) ----------

_JOB_PATH = re.compile(r"^(inbox/[^/]+\.md|companies/[^/]+/jobs/[^/]+\.md)$")
_SHORT_SKILL = re.compile(r"[A-Za-z0-9+#.]{1,2}")
RESUME_PATH = "my/resume.md"


def _read_paths(state) -> list[str]:
    """서브에이전트가 read_file로 읽은 경로(workspace 기준, 읽은 순서, 중복 없음)."""
    from langchain_core.messages import AIMessage

    out: list[str] = []
    for msg in state["messages"]:
        if isinstance(msg, AIMessage):
            for tc in msg.tool_calls or []:
                if tc.get("name") == "read_file":
                    p = str((tc.get("args") or {}).get("file_path") or "").strip().lstrip("/")
                    if p and p not in out:
                        out.append(p)
    return out


def _body(text: str) -> str:
    """YAML frontmatter를 뺀 본문. 제목 줄(title:)이 근거 줄로 잡히지 않게 한다."""
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2]
    return text


def skill_line(text: str, skill: str) -> str | None:
    """skill 표기가 처음 나오는 줄(앞의 '- ' 제거). 대소문자 무시, 두 글자 이하 영문 표기('Go', 'R')는 단어 경계로만."""
    key = (skill or "").strip()
    if not key:
        return None
    if _SHORT_SKILL.fullmatch(key):
        pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(key)}(?![A-Za-z0-9])", re.IGNORECASE)
        hit = pat.search
    else:
        low = key.casefold()
        hit = lambda line: low in line.casefold()  # noqa: E731
    for line in _body(text).splitlines():
        s = line.strip()
        if s and not s.startswith("#") and hit(s):
            return re.sub(r"^[-*]\s+", "", s)
    return None


class OverlapEvidence(AgentMiddleware):
    """strategist의 겹치는 기술(overlap_skills)을 공고·이력서 원문과 대조해 근거 줄을 붙인다 (CPA-98, 2차 P1-3).

    - STRATEGY_SHIFT일 때만. 기술 고르기·문장은 LLM이 하고, 코드는 원문에 그 표기가 있는지 대조만 한다
    - 공고 경로는 strategist가 read_file로 읽은 공고(inbox/*.md 또는 companies/*/jobs/*.md)에서 찾는다
    - 기술마다 (공고 경로, 그 줄), (my/resume.md, 그 줄)을 evidence에 붙인다. 이미 같은 근거가 있으면 건너뛴다
    - 공고에서 찾지 못한 기술은 빼지 않고 "공고에서 찾지 못함"만 남긴다(카드 문장 advice와 어긋나지 않게)
    - after_agent는 미들웨어 목록 역순으로 돈다: 목록에서 PaceFromTool 앞에 두어 USER_REJECTED 전환 뒤에 돈다
    """

    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace

    def _text(self, rel: str) -> str | None:
        from rules import workspace as wsf

        try:
            return wsf.resolve(rel, self.workspace).read_text(encoding="utf-8")
        except (ValueError, OSError):
            return None

    def after_agent(self, state, runtime):
        from rules.schemas import Evidence

        from .reports import StrategyReport

        report = state.get("structured_response")
        if (not isinstance(report, StrategyReport) or report.status != "OK"
                or report.verdict != "STRATEGY_SHIFT" or not report.overlap_skills):
            return None
        jobs = [(p, t) for p in _read_paths(state) if _JOB_PATH.match(p) and (t := self._text(p)) is not None]
        resume = self._text(RESUME_PATH)
        known = {(e.path.strip().lstrip("/"), e.excerpt) for e in report.evidence}
        added: list[Evidence] = []

        def add(path: str, excerpt: str) -> None:
            if (path, excerpt) not in known:
                known.add((path, excerpt))
                added.append(Evidence(path=path, excerpt=excerpt))

        for skill in report.overlap_skills:
            found = next(((p, line) for p, t in jobs if (line := skill_line(t, skill))), None)
            if jobs:
                add(*(found if found else (jobs[0][0], f"겹치는 기술 {skill}: 공고에서 찾지 못함")))
            if resume is not None and (line := skill_line(resume, skill)):
                add(RESUME_PATH, line)
        if not added:
            return None
        return {"structured_response": report.model_copy(update={"evidence": list(report.evidence) + added})}
