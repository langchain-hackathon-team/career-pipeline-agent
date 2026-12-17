"""일정 충돌 검사·가용 시간 계산 (CPA-51). LLM 없이 결정적으로 계산한다.

CPA-40 7절: 날짜 계산·가용 시간·일정 충돌은 코드, 어느 대체 일시를 제안할지와 초안 문장은 에이전트.
시간은 모두 한국 시간(KST) 기준 naive 값이다.

- 충돌: 제안 일정이 (a) 시각 있는 기존 일정과 시간이 겹치거나, (b) 다른 회사의 테스트·과제 기간
  (calendar item kind=test, date~end_date) 안에 들어가거나, (c) 시각 없는 면접·테스트·준비 일정이 있는 날이면 충돌.
  시각 없는 준비(prep)는 사용자가 그날을 비워 둔 것으로 본다(예: "과제 마무리 (하루 종일)", CPA-71).
  서류(document)·기타(other)는 마감 표시·메모라 막지 않고, 기간(end_date) 준비 일정도 막지 않는다.
- 가용 시간: 쉬는 요일·공휴일 제외, 하루 daily_hours에서 면접 비용(면접 시간 + 이동 2시간)을 뺀 합.
  판정 임계값이 아니라 근거 수치로만 쓴다(과제에 필요한 시간 데이터가 없음).
- 후보 시각: 평일 10~18시, 점심 12~13시 제외, 정시 시작. 막힌 시간대와 쉬는 날을 뺀다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from wsformat.load import load_goal, load_week
from wsformat.schema import CalendarItem, Goal

from . import workspace as wsf

WORK_START, WORK_END = 10, 18          # 후보 시간대 (시)
LUNCH = (12, 13)                        # 후보에서 빼는 점심 시간 (시)
TRAVEL_HOURS = 2                        # 면접 1건의 이동·준비 부담 (가정)
DEFAULT_MINUTES = 60                    # 끝 시각이 없는 면접의 길이 (가정)
UNTIMED_INTERVIEW_HOURS = 1             # 시각 없는 면접의 길이 (가정)
HOLIDAYS = {date(2026, 12, 25), date(2027, 1, 1)}  # 후보에서 빼는 공휴일 (데모 기간)
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
SEARCH_DAYS = 21                        # 후보를 찾는 최대 기간 (일)
BLOCKING_KINDS = ("interview", "test", "prep")  # 시각 없으면 그날 종일 막는 일정 종류 (prep: CPA-71)


@dataclass
class Entry:
    """캘린더 일정 하나와 그 근거 파일 경로."""
    item: CalendarItem
    path: str

    @property
    def last_day(self) -> date:
        return self.item.end_date or self.item.date

    def covers(self, day: date) -> bool:
        return self.item.date <= day <= self.last_day

    @property
    def is_period(self) -> bool:
        return self.item.end_date is not None and self.item.end_date > self.item.date


@dataclass
class Conflict:
    date: date
    kind: str
    company: str          # 회사 slug (근거용. 초안에 쓰면 안 된다)
    title: str
    path: str
    period_end: date | None = None


@dataclass
class Slot:
    date: date
    start: str
    end: str


@dataclass
class ScheduleResult:
    proposed: Slot
    conflicts: list[Conflict] = field(default_factory=list)
    prep_hours_before: float = 0.0     # 제안 수락 전 가용 시간 (오늘 ~ 기준일)
    prep_hours_after: float = 0.0      # 제안 수락 후 가용 시간
    window_end: date | None = None     # 가용 시간 계산 끝 날짜 (과제 마감 또는 면접일)
    candidates: list[Slot] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    today: date | None = None
    exclude_company: str = ""          # 제안한 회사 slug (자기 일정은 충돌로 보지 않음)

    @property
    def conflict(self) -> bool:
        return bool(self.conflicts)


# ---------- 읽기 ----------

def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def entries_between(start: date, end: date, workspace=None) -> list[Entry]:
    """start~end에 걸친 일정. 기간 일정은 시작 주 파일에 있으므로 2주 앞부터 읽는다. 없는 주는 빈 일정."""
    root = wsf.root(workspace)
    out: list[Entry] = []
    mon = _monday(start) - timedelta(weeks=2)
    while mon <= end:
        week = load_week(root, mon)
        if week:
            year, wk, _ = mon.isocalendar()
            path = f"calendar/{year}-W{wk:02d}.md"
            out += [Entry(i, path) for i in week.items
                    if i.date <= end and (i.end_date or i.date) >= start]
        mon += timedelta(weeks=1)
    return out


def _t(hhmm: str) -> time:
    return datetime.strptime(hhmm, "%H:%M").time()


def _hhmm(t: time) -> str:
    return t.strftime("%H:%M")


def _add(hhmm: str, minutes: int) -> str:
    return _hhmm((datetime.combine(date.min, _t(hhmm)) + timedelta(minutes=minutes)).time())


def _minutes(start: str, end: str) -> int:
    return (datetime.combine(date.min, _t(end)) - datetime.combine(date.min, _t(start))).seconds // 60


def is_rest_day(day: date, goal: Goal) -> bool:
    return WEEKDAYS[day.weekday()] in goal.rest_days or day in HOLIDAYS


# ---------- 계산 ----------

def conflicts(day: date, start: str, end: str, entries: list[Entry], exclude_company: str = "") -> list[Conflict]:
    """제안 일정(day start~end)과 겹치는 기존 일정. exclude_company(제안한 회사 자신)의 일정은 뺀다."""
    out = []
    s, e = _t(start), _t(end)
    for en in entries:
        it = en.item
        if not en.covers(day) or (exclude_company and it.company == exclude_company):
            continue
        hit = False
        if en.is_period:
            hit = it.kind == "test"
        elif it.start:
            it_end = _t(it.end) if it.end else _t(_add(it.start, DEFAULT_MINUTES))
            hit = _t(it.start) < e and s < it_end
        else:
            hit = it.kind in BLOCKING_KINDS
        if hit:
            out.append(Conflict(day, it.kind, it.company, it.title, en.path,
                                it.end_date if en.is_period else None))
    return out


def _interview_hours(it: CalendarItem) -> float:
    if it.start:
        length = _minutes(it.start, it.end) / 60 if it.end else DEFAULT_MINUTES / 60
    else:
        length = UNTIMED_INTERVIEW_HOURS
    return length + TRAVEL_HOURS


def available_hours(start: date, end: date, goal: Goal, entries: list[Entry],
                    extra: list[Slot] = ()) -> float:
    """start~end(양끝 포함) 준비 가능 시간 합. 면접 하루 부담 = 면접 시간 + 이동."""
    total = 0.0
    day = start
    while day <= end:
        if not is_rest_day(day, goal):
            used = sum(_interview_hours(en.item) for en in entries
                       if en.item.kind == "interview" and en.item.date == day)
            used += sum(_minutes(s.start, s.end) / 60 + TRAVEL_HOURS for s in extra if s.date == day)
            total += max(0.0, goal.daily_hours - used)
        day += timedelta(days=1)
    return round(total, 2)


def candidate_starts(after: date, minutes: int, goal: Goal, entries_fn, exclude_company: str = "",
                     n: int = 10, per_day: int = 3) -> list[Slot]:
    """after 다음 날부터 빈 후보 시각(정시 시작) n개, 하루 최대 per_day개(여러 날에 고루). entries_fn(start, end)로 일정을 읽는다."""
    out: list[Slot] = []
    first = after + timedelta(days=1)
    entries = entries_fn(first, first + timedelta(days=SEARCH_DAYS))
    for k in range(SEARCH_DAYS):
        day = first + timedelta(days=k)
        if is_rest_day(day, goal):
            continue
        today_count = 0
        for hour in range(WORK_START, WORK_END):
            if today_count >= per_day:
                break
            start = f"{hour:02d}:00"
            end = _add(start, minutes)
            if _t(end) > time(WORK_END) or end <= start:
                continue
            if hour < LUNCH[1] and _t(end) > time(LUNCH[0]):   # 점심과 겹침
                continue
            if conflicts(day, start, end, entries, exclude_company):
                continue
            out.append(Slot(day, start, end))
            today_count += 1
            if len(out) >= n:
                return out
    return out


def check(day: date, start: str, end: str | None, today: date, exclude_company: str = "",
          workspace=None) -> ScheduleResult:
    """제안 일정(day start~end)이 기존 일정과 충돌하는지, 수락하면 준비 시간이 얼마나 줄어드는지, 대체 후보는 무엇인지."""
    goal = load_goal(wsf.root(workspace))
    end = end or _add(start, DEFAULT_MINUTES)
    minutes = _minutes(start, end)
    if minutes <= 0:
        raise ValueError(f"끝 시각이 시작 시각보다 늦어야 함: {start}~{end}")
    entries = entries_between(today, day + timedelta(days=SEARCH_DAYS), workspace)
    found = conflicts(day, start, end, entries, exclude_company)
    period_end = max((c.period_end for c in found if c.period_end), default=None)
    window_end = max(day, period_end or day)
    proposed = Slot(day, start, end)
    result = ScheduleResult(
        proposed=proposed,
        conflicts=found,
        prep_hours_before=available_hours(today, window_end, goal, entries),
        prep_hours_after=available_hours(today, window_end, goal, entries, [proposed]),
        window_end=window_end,
        today=today,
        exclude_company=exclude_company,
        evidence=sorted({c.path for c in found} | {"my/goal.md"}),
    )
    if found:
        # 과제 기간과 겹치면 기간이 끝난 다음 날부터, 시간만 겹치면 오늘 다음 날부터 후보를 찾는다
        after = max(today, period_end or today)
        result.candidates = candidate_starts(
            after, minutes, goal, lambda a, b: entries_between(a, b, workspace), exclude_company)
    return result


def validate_slots(slots: list[Slot], minutes: int, today: date, exclude_company: str = "",
                   workspace=None) -> list[str]:
    """대체 일시 후보 검증. 문제 목록(비면 통과). Schedule Validity 100%를 코드로 지킨다 (CPA-39)."""
    problems = []
    if not 2 <= len(slots) <= 3:
        problems.append(f"후보는 2~3개여야 함: {len(slots)}개")
    if not slots:
        return problems
    goal = load_goal(wsf.root(workspace))
    entries = entries_between(min(s.date for s in slots), max(s.date for s in slots), workspace)
    for i, s in enumerate(slots):
        label = f"{s.date} {s.start}~{s.end}"
        try:
            length = _minutes(s.start, s.end)
        except ValueError:
            problems.append(f"{label}: 시각 형식 오류")
            continue
        if length != minutes:
            problems.append(f"{label}: 길이 {length}분 ≠ {minutes}분")
        if s.date <= today:
            problems.append(f"{label}: 오늘 이후가 아님")
        if is_rest_day(s.date, goal):
            problems.append(f"{label}: 쉬는 날")
        if _t(s.start) < time(WORK_START) or _t(s.end) > time(WORK_END):
            problems.append(f"{label}: 후보 시간대({WORK_START}~{WORK_END}시) 밖")
        if conflicts(s.date, s.start, s.end, entries, exclude_company):
            problems.append(f"{label}: 기존 일정과 충돌")
        for o in slots[i + 1:]:
            if o.date == s.date and _t(o.start) < _t(s.end) and _t(s.start) < _t(o.end):
                problems.append(f"{label}: 다른 후보와 겹침")
    return problems
