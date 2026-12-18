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
- 준비 블록(CPA-78): 내일부터 마감(메일은 면접 시작) 전까지, 쉬는 날 제외, 08~22시 안의 빈 정시 구간.
  충돌은 위와 같은 conflicts()로 보되 자기 회사 일정도 막힌 것으로 본다(회사 제외 없음). 하루 합계는 daily_hours 이하,
  회사당 하루 한 블록. 어느 구간을 쓸지는 writer(LLM)가 고르고, 검증에 실패하면 코드가 고른 블록(plan_prep)을 쓴다.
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
# 준비 블록 (CPA-78). 값은 모두 가정이고 여기 한 곳에서만 정한다
PREP_START, PREP_END = 8, 22            # 준비 블록을 둘 수 있는 시간대 (시)
PREP_PREFERRED_START = 10               # 코드가 고를 때 먼저 채우는 시작 시각. 모자랄 때만 그 전(08~10시)을 쓴다
PREP_BLOCK_MAX = 3                      # 코드가 고르는 블록의 하루 연속 시간. 모자랄 때만 하루 한도까지 늘린다
PREP_HOURS_MAX = 20                     # 한 번에 계획하는 준비 시간 상한 (공고에서 잘못 읽은 값 방어)
PREP_SEARCH_DAYS = 14                   # 빈 구간을 찾는 최대 기간 (일)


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


# ---------- 준비 블록 (CPA-78) ----------

@dataclass
class PrepDay:
    """준비 블록을 둘 수 있는 하루. free의 값 h는 h:00~(h+1):00이 비었다는 뜻이다."""
    date: date
    free: list[int]
    cap: int              # 그날 더 넣을 수 있는 준비 시간 (daily_hours − 이미 있는 시각 있는 준비)

    def ranges(self) -> list[tuple[str, str]]:
        """이어진 빈 시간을 (시작, 끝) 구간으로 묶는다. LLM에 보여 주는 모양."""
        out: list[list[int]] = []
        for h in self.free:
            if out and out[-1][1] == h:
                out[-1][1] = h + 1
            else:
                out.append([h, h + 1])
        return [(_hour(a), _hour(b)) for a, b in out]


@dataclass
class PrepPlan:
    """준비 블록 계산 결과. 도구(find_prep_slots)의 artifact이자 훅(PrepGuard)의 검증 기준."""
    today: date
    until: date                         # 공고 마감일 또는 면접 날짜
    until_time: str = ""                # 그날 이 시각 전에 끝나야 한다. 비면 until 전날까지만 쓴다
    company: str = ""                   # 회사 slug (근거용. LLM에 보내지 않는다)
    hours: int = 0                      # 잡아야 하는 준비 시간
    move: bool = False                  # True면 일정 메일: 옮길 기존 준비(displaced)만 다룬다
    days: list[PrepDay] = field(default_factory=list)
    displaced: list[Entry] = field(default_factory=list)   # 새 면접 시각 때문에 옮겨야 하는 기존 준비
    blocks: list[Slot] = field(default_factory=list)       # 코드가 고른 블록 (LLM 선택이 틀리면 이것을 쓴다)
    shortage: int = 0                   # 빈 시간이 모자라 잡지 못한 시간. 0보다 크면 blocks는 비어 있다
    evidence: list[str] = field(default_factory=list)
    rest_days: list[str] = field(default_factory=list)     # 검증 메시지용 (goal.rest_days)


def _hour(h: int) -> str:
    return f"{h:02d}:00"


def _is_timed_prep(en: Entry, day: date) -> bool:
    return en.item.kind == "prep" and en.item.date == day and not en.is_period and bool(en.item.start)


def _prep_hours(day: date, entries: list[Entry]) -> float:
    """그날 이미 있는 시각 있는 준비 시간 합(회사 무관). 시각 없는 준비는 conflicts()가 종일 막는다."""
    total = 0.0
    for en in entries:
        if _is_timed_prep(en, day):
            it = en.item
            total += _minutes(it.start, it.end) / 60 if it.end else DEFAULT_MINUTES / 60
    return total


def week_paths(start: date, end: date, workspace=None) -> list[str]:
    """start~end에 걸친 주 파일 중 실제로 있는 것의 경로 (근거용)."""
    root = wsf.root(workspace)
    out, mon = [], _monday(start)
    while mon <= end:
        year, wk, _ = mon.isocalendar()
        path = f"calendar/{year}-W{wk:02d}.md"
        if (root / path).is_file():
            out.append(path)
        mon += timedelta(weeks=1)
    return out


def displaced_prep(company: str, day: date, start: str, entries: list[Entry]) -> list[Entry]:
    """새 면접(day start) 시작 뒤까지 이어지는 그날 자기 회사 준비 일정. 면접 전에 끝나는 준비는 그대로 둔다."""
    if not company:
        return []
    out = []
    for en in entries:
        if _is_timed_prep(en, day) and en.item.company == company:
            end = en.item.end or _add(en.item.start, DEFAULT_MINUTES)
            if _t(end) > _t(start):
                out.append(en)
    return sorted(out, key=lambda en: en.item.start)


def prep_days(today: date, until: date, until_time: str, goal: Goal, entries: list[Entry],
              company: str = "", ignore: list[Entry] = ()) -> list[PrepDay]:
    """내일부터 until까지 준비 블록을 둘 수 있는 날과 빈 정시 구간.

    - until_time이 있으면 until 당일은 그 시각 전까지만, 없으면 until 전날까지만 쓴다(마감 시각을 모르면 당일은 쓰지 않는다)
    - 쉬는 날, 빈 시간이 없는 날, 하루 한도가 찬 날은 뺀다
    - company의 준비 일정이 이미 있는 날도 뺀다(회사당 하루 한 블록: executor가 같은 날 같은 회사 같은 종류를 거부)
    - ignore(옮길 기존 준비)는 없는 것으로 본다. 충돌은 회사 제외 없이 본다(자기 회사 면접도 막힌 시간)
    """
    ignored = [en.item for en in ignore]
    entries = [en for en in entries if en.item not in ignored]
    last = until if until_time else until - timedelta(days=1)
    last = min(last, today + timedelta(days=PREP_SEARCH_DAYS))
    limit = _t(until_time) if until_time else None
    out: list[PrepDay] = []
    day = today + timedelta(days=1)
    while day <= last:
        taken = company and any(en.item.kind == "prep" and en.item.company == company and en.item.date == day
                                for en in entries)
        if not is_rest_day(day, goal) and not taken:
            cap = int(goal.daily_hours - _prep_hours(day, entries))
            free = [h for h in range(PREP_START, PREP_END)
                    if not (day == until and limit is not None and (h + 1 > limit.hour + limit.minute / 60))
                    and not conflicts(day, _hour(h), _hour(h + 1), entries)]
            if cap > 0 and free:
                out.append(PrepDay(day, free, cap))
        day += timedelta(days=1)
    return out


def _greedy(hours: int, days: list[PrepDay], starts: list[int], block_max: int) -> tuple[list[Slot], int]:
    """이른 날부터 하루 한 블록씩. 그날 낼 수 있는 가장 긴 구간을, 같은 길이면 starts 순서로 고른다."""
    blocks, left = [], hours
    for d in days:
        if left <= 0:
            break
        free = set(d.free)
        for length in range(min(left, block_max, d.cap), 0, -1):
            start = next((s for s in starts if all(h in free for h in range(s, s + length))), None)
            if start is not None:
                blocks.append(Slot(d.date, _hour(start), _hour(start + length)))
                left -= length
                break
    return blocks, left


def plan_prep(hours: int, days: list[PrepDay]) -> tuple[list[Slot], int]:
    """코드가 고르는 준비 블록. (블록 목록, 부족 시간). 다 잡지 못하면 블록 없이 부족 시간만 돌려준다.

    1) 10시 이후만, 하루 최대 PREP_BLOCK_MAX시간  2) 모자라면 08~10시도 사용  3) 그래도 모자라면 하루 한도까지
    """
    late = list(range(PREP_PREFERRED_START, PREP_END))
    early = list(range(PREP_PREFERRED_START - 1, PREP_START - 1, -1))
    left = hours
    for starts, block_max in ((late, PREP_BLOCK_MAX), (late + early, PREP_BLOCK_MAX), (late + early, PREP_END)):
        blocks, left = _greedy(hours, days, starts, block_max)
        if left <= 0:
            return blocks, 0
    return [], left


def prep_plan(today: date, until: date, until_time: str = "", hours: int = 0, company: str = "",
              move: bool = False, workspace=None) -> PrepPlan:
    """준비 블록 계획. move=True(일정 메일)는 새 면접 시각 때문에 옮길 기존 준비만 다루고 hours는 그 길이로 정한다."""
    if until_time:
        _t(until_time)                                    # 형식 확인 (ValueError)
    if not move and not 1 <= hours <= PREP_HOURS_MAX:
        raise ValueError(f"준비 시간은 1~{PREP_HOURS_MAX}시간(정수): {hours!r}")
    goal = load_goal(wsf.root(workspace))
    entries = entries_between(today, until, workspace)
    displaced: list[Entry] = []
    if move:
        if not until_time:
            raise ValueError("일정 메일은 면접 시작 시각(until_time)이 필요함")
        displaced = displaced_prep(company, until, until_time, entries)[:1]
        # 30분 단위 준비도 정시 블록으로 옮기므로 올림한다
        hours = sum(-(-_minutes(en.item.start, en.item.end or _add(en.item.start, DEFAULT_MINUTES)) // 60)
                    for en in displaced)
    plan = PrepPlan(today=today, until=until, until_time=until_time, company=company, hours=hours,
                    move=move, displaced=displaced, rest_days=list(goal.rest_days),
                    evidence=week_paths(today, until, workspace) + ["my/goal.md"])
    if hours > 0:
        plan.days = prep_days(today, until, until_time, goal, entries, company, displaced)
        plan.blocks, plan.shortage = plan_prep(hours, plan.days)
    return plan


def validate_prep(blocks: list[Slot], plan: PrepPlan) -> list[str]:
    """LLM이 고른 준비 블록 검증. 문제 목록(비면 통과). plan.days(코드가 계산한 빈 구간) 안에서만 고를 수 있다."""
    problems: list[str] = []
    days = {d.date: d for d in plan.days}
    used: dict[date, int] = {}
    total = 0
    for b in blocks:
        label = f"{b.date} {b.start}~{b.end}"
        try:
            s, e = _t(b.start), _t(b.end)
        except (ValueError, TypeError):
            problems.append(f"{label}: 시각 형식 오류")
            continue
        if s.minute or e.minute or e <= s:
            problems.append(f"{label}: 정시 시작·끝이 아니거나 끝이 시작보다 이름")
            continue
        length = e.hour - s.hour
        total += length
        day = days.get(b.date)
        if day is None:
            why = ("오늘 이후가 아님" if b.date <= plan.today
                   else "마감(면접) 뒤" if b.date > plan.until
                   else "쉬는 날" if WEEKDAYS[b.date.weekday()] in plan.rest_days or b.date in HOLIDAYS
                   else "빈 시간이 없는 날")
            problems.append(f"{label}: {why}")
            continue
        if any(h not in day.free for h in range(s.hour, e.hour)):
            problems.append(f"{label}: 기존 일정과 겹치거나 준비 시간대({PREP_START}~{PREP_END}시)·마감 시각 밖")
        if b.date in used:
            problems.append(f"{label}: 같은 날 블록이 둘 이상")
        used[b.date] = used.get(b.date, 0) + length
        if used[b.date] > day.cap:
            problems.append(f"{label}: 하루 한도 {day.cap}시간 초과")
    if total != plan.hours:
        problems.append(f"합계 {total}시간 ≠ 필요 {plan.hours}시간")
    return problems


def validate_block(day: date, start: str | None, end: str | None, today: date, goal: Goal,
                   entries: list[Entry], ignore: list[CalendarItem] = ()) -> list[str]:
    """준비 블록 카드 한 장의 실행 전 검사 (executor). 문제 목록(비면 통과).

    카드는 한 장씩 실행되므로 필요 시간 합계는 보지 않는다. ignore(이 카드가 교체할 기존 일정)는 없는 것으로 본다.
    """
    if not start or not end:
        return ["준비 블록은 시작·끝 시각이 있어야 합니다"]
    s, e = _t(start), _t(end)
    if s.minute or e.minute or e <= s:
        return [f"준비 블록은 정시에 시작하고 끝나야 합니다: {start}~{end}"]
    problems = []
    if day < today:
        problems.append(f"지난 날짜입니다: {day}")
    if is_rest_day(day, goal):
        problems.append(f"쉬는 날입니다: {day}")
    entries = [en for en in entries if en.item not in list(ignore)]
    if conflicts(day, start, end, entries):
        problems.append(f"기존 일정과 겹칩니다: {day} {start}~{end}")
    total = _prep_hours(day, entries) + (e.hour - s.hour)
    if total > goal.daily_hours:
        problems.append(f"그날 준비 시간이 {total:g}시간으로 하루 한도 {goal.daily_hours:g}시간을 넘습니다")
    return problems
