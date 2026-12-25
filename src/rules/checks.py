"""침묵 규칙 6개(4개 + 거절 기록 CPA-80 + 준비 시간 CPA-76). 각 함수는 GateResult를 돌려준다.

에이전트에 연결할 때는 langchain의 @tool로 감싼다 (CPA-7, src/agent/tools.py).
파일 읽기는 wsformat.load를 쓴다 (형식 명세: docs/workspace-spec.md).

- 읽기 전용, 같은 입력이면 같은 결과. 막히지 않아도 rule 에는 검사한 규칙 이름이 들어간다.
- evidence 는 근거 파일 경로(workspace 기준, 앞 '/' 없음)를 ', '로 이은 문자열.
- 입력이 잘못되면(날짜 형식, workspace 밖 경로, 없는 파일, frontmatter 형식 오류) 막는 쪽으로 끝낸다:
  blocked=True, reason "입력 오류: ...".
- workspace 는 키워드 인자 > 환경 변수 CPA_WORKSPACE > 저장소 workspace/ 순서로 정한다.
- 공고는 '<slug>/<job-id>'(예: 'nuri-lab/backend')로 가리킨다. job-id 는 회사 폴더 안에서만 유일하다.
- 회사는 slug('hanbit-pay')와 표시 이름('한빛페이', '(주)한빛페이') 모두 받는다.
"""
from __future__ import annotations

import calendar
import json
import re
from datetime import date, timedelta
from pathlib import Path

from wsformat.load import CompanyFolder, load_companies, load_goal, load_week, read_frontmatter
from wsformat.schema import SLUG, CalendarItem, CalendarWeek, InboxEvent

from . import workspace as wsf
from .schemas import GateResult

DEFAULT_COOLDOWN_MONTHS = 6
# hiring-timeline 스킬 표가 비었거나 유형이 없을 때 쓰는 값(추정치, 범위 상한). 키 = company.md 의 type
# 스킬 표(workspace/skills/hiring-timeline/SKILL.md)와 같은 값. 표가 정본이고, 표를 못 읽을 때만 쓴다.
DEFAULT_PROCESS_WEEKS = {"large": 8, "mid": 5, "startup": 4, "public": 10, "unknown": 6}
FALLBACK_PROCESS_WEEKS = 6
# 입력 오류로 볼 예외. pydantic ValidationError·wsformat FormatError 는 ValueError 의 하위 클래스다.
_INPUT_ERRORS = (ValueError, FileNotFoundError, KeyError, TypeError, OSError)


# ---------- 공통 ----------
def _gr(blocked: bool, rule: str, reason: str, evidence: list[str]) -> GateResult:
    return GateResult(blocked=blocked, rule=rule, reason=reason, evidence=", ".join(dict.fromkeys(wsf.rel(e) for e in evidence)))


def _invalid(rule: str, err: Exception) -> GateResult:
    msg = str(err).splitlines()[0] if str(err) else type(err).__name__
    return GateResult(blocked=True, rule=rule, reason=f"입력 오류: {msg}", evidence="")


def norm_company(name: str) -> str:
    """'(주)한빛페이'·'한빛페이 주식회사'·'한빛 페이'를 같은 회사로 본다."""
    return re.sub(r"\(주\)|㈜|주식회사|\s", "", name or "").lower()


def norm_role(role: str) -> str:
    """'백엔드 개발자 (신입)'·'백엔드'·'Backend Engineer'를 같은 직무로 본다."""
    r = (role or "").lower()
    r = re.sub(r"\(.*?\)|\[.*?\]|개발자|엔지니어|engineer|developer|신입|경력|\s", "", r)
    return {"backend": "백엔드", "frontend": "프론트엔드", "server": "서버"}.get(r, r)


def same_role(a: str, b: str) -> bool:
    x, y = norm_role(a), norm_role(b)
    return bool(x) and bool(y) and (x == y or x in y or y in x)


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _first_int(s: str) -> int | None:
    m = re.search(r"\d+", s or "")
    return int(m.group()) if m else None


def company_rel(c: CompanyFolder, *parts: str) -> str:
    return "/".join(("companies", c.slug) + parts)


def find_company(company: str, workspace=None) -> CompanyFolder | None:
    """slug 가 같거나 company.md 의 name 을 정규화한 값이 같은 회사 폴더. 없으면 None."""
    key = (company or "").strip()
    if not key:
        return None
    companies = load_companies(wsf.root(workspace))
    if key.lower() in companies:
        return companies[key.lower()]
    n = norm_company(key)
    for c in companies.values():
        if norm_company(c.company.name) == n or norm_company(c.slug) == n:
            return c
    return None


def event_file(event_path: str, workspace=None) -> tuple[Path, str]:
    """처리 전 이벤트 inbox/<event-id>.md 만 받는다('/inbox/e01.md' 도 허용)."""
    s = wsf.rel(event_path or "")
    if ".." in s or not re.fullmatch(r"inbox/[^/\\]+\.md", s):
        raise ValueError(f"이벤트는 inbox/<event-id>.md 이어야 함: {event_path!r}")
    p = wsf.resolve(s, workspace)
    if not p.is_file():
        raise FileNotFoundError(f"파일 없음: {s}")
    return p, s


def read_event(event_path: str, workspace=None) -> tuple[InboxEvent, str, str]:
    """(InboxEvent, 본문, workspace 기준 경로)."""
    p, s = event_file(event_path, workspace)
    meta, body = read_frontmatter(p)
    return InboxEvent(**meta), body, s


def job_ref(job_id: str) -> tuple[str, str]:
    """'nuri-lab/backend', '/nuri-lab/backend', 'companies/nuri-lab/jobs/backend.md' → ('nuri-lab', 'backend')."""
    s = wsf.rel(job_id or "")
    m = re.fullmatch(r"(?:companies/)?([^/]+)/(?:jobs/)?([^/]+?)(?:\.md)?", s)
    if not m or not re.match(SLUG, m.group(1)) or not re.match(SLUG, m.group(2)):
        raise ValueError(f"job_id 는 '<slug>/<job-id>' 이어야 함: {job_id!r}")
    return m.group(1), m.group(2)


def cooldown_months(c: CompanyFolder, workspace=None) -> tuple[int, bool]:
    """company.md cooldown_months > cooldown-rules 표(회사 이름·slug 행, 없으면 (기본값) 행) > 6개월.
    (개월, 스킬 표를 봤는지)."""
    if c.company.cooldown_months is not None:
        return c.company.cooldown_months, False
    table = {norm_company(k): v for k, v in wsf.skill_table("cooldown-rules", workspace).items()}
    for key in (norm_company(c.company.name), norm_company(c.slug), "(기본값)", "기본값", "기본"):
        n = _first_int(table.get(key, ""))
        if n is not None:
            return n, True
    return DEFAULT_COOLDOWN_MONTHS, True


def expected_weeks(weeks: int | None, company_type: str, workspace=None) -> tuple[int, bool]:
    """공고 process_weeks > hiring-timeline 표(회사 type 행) > (기본값) 행 > 기본값. (주, 스킬 표를 봤는지)."""
    if weeks:
        return weeks, False
    ctype = (company_type or "unknown").strip()
    table = wsf.skill_table("hiring-timeline", workspace)
    for key in (ctype, "(기본값)"):
        n = _first_int(table.get(key, ""))
        if n:
            return n, True
    return DEFAULT_PROCESS_WEEKS.get(ctype, FALLBACK_PROCESS_WEEKS), True


def seen_hashes(workspace=None) -> set[str]:
    """이미 처리한 원문 해시. ① logs/seen.jsonl 의 hash ② 회사 폴더 jobs·mail 의 source_hash.

    seen.jsonl 한 줄 형식(제안, CPA-8 과 맞출 것): {"hash": "<sha1 앞 12자리>", "event": "inbox/e01.md"}.
    처리된 이벤트는 replay 가 회사 폴더로 옮기므로 이벤트 파일을 다시 열지 않는다.
    """
    out = {str(r["hash"]) for r in wsf.read_jsonl("logs/seen.jsonl", workspace) if r.get("hash")}
    for c in load_companies(wsf.root(workspace)).values():
        out |= {j.source_hash for j in c.jobs.values() if j.source_hash}
        out |= {m.source_hash for m in c.mail.values() if m.source_hash}
    return out


def _without_company(title: str, ev: InboxEvent, c: CompanyFolder | None) -> str:
    t = re.sub(r"\[.*?\]", "", title or "")
    for name in filter(None, (ev.company, c.company.name if c else "")):
        t = t.replace(name, "")
    return t


# ---------- 규칙 도구 4개 ----------
def check_duplicate(event_path: str, *, workspace=None) -> GateResult:
    """같은 원문(해시)이 이미 처리됐거나(logs/seen.jsonl, 회사 폴더 source_hash), 이미 지원한 공고이거나
    (companies/<slug>/applications/ result: in_progress), 같은 공고가 닫혔는지(jobs/*.md status: closed) 확인한다.

    - event_path 는 inbox/<event-id>.md. 해시는 frontmatter 를 뺀 본문 sha1 앞 12자리(received 가 달라도 재발송은 중복).
    - 공고(kind: job)는 frontmatter company 로 회사 폴더를 찾고, title 과 같은 직무의 기존 공고를 본다.
    """
    try:
        ev, body, r = read_event(event_path, workspace)
        h = wsf.body_hash(body)
        seen = seen_hashes(workspace)
        c = find_company(ev.company, workspace) if ev.kind == "job" else None
    except _INPUT_ERRORS as e:
        return _invalid("DUPLICATE", e)
    if h in seen:
        return _gr(True, "DUPLICATE", f"이미 처리한 원문과 같음(hash {h})", [r, "logs/seen.jsonl"])
    if c is not None:
        role = _without_company(ev.title or ev.subject, ev, c)
        same = [(jid, j) for jid, j in c.jobs.items() if same_role(j.role, role) or same_role(_without_company(j.title, ev, c), role)]
        for jid, _ in same:
            a = c.applications.get(jid)
            if a is not None and a.result == "in_progress":
                return _gr(True, "CLOSED", f"{a.applied} 이미 지원, {a.stage} 진행 중({c.slug}/{jid})",
                           [r, company_rel(c, "applications", f"{jid}.md")])
        for jid, j in same:
            if j.status == "closed":
                return _gr(True, "CLOSED", f"같은 공고 마감(status=closed, {c.slug}/{jid})", [r, company_rel(c, "jobs", f"{jid}.md")])
    return _gr(False, "DUPLICATE", "처음 보는 원문", [r])


def check_cooldown(company: str, today: str, *, job_id: str = "", deadline: str | date | None = None,
                   process_weeks: int | None = None, company_type: str | None = None, workspace=None) -> GateResult:
    """같은 회사 불합격 후 재지원 제한 기간 안인지 확인한다. 기간은 company.md의 cooldown_months,
    없으면 skills/cooldown-rules 표(회사 행, 없으면 (기본값) 행), 그것도 없으면 6개월.

    기준일은 companies/<slug>/applications/*.md 중 result: rejected 인 것의 updated. company 는 slug 또는 표시 이름.

    공고 정보(job_id='<slug>/<job-id>' 또는 새 공고의 deadline·process_weeks·company_type)를 주면, 막힐 때
    "구직 기간 중 풀리는지"도 본다(CPA-79, 팀 결정 4번): 해제일 ≤ 접수 마감(없으면 상시)이고
    예상 종료일 = max(해제일, 접수 마감) + 전형 기간 ≤ 구직 마감일이면 사유에 "재검토 <해제일>, 예상 종료 <날짜>"를 붙인다.
    여전히 blocked=True 이고, 메인이 이 사유를 보고 DEFER(revisit_at = 해제일)로 옮긴다.
    """
    try:
        t = wsf.parse_date(today)
        if not (company or "").strip():
            raise ValueError("company 가 비어 있음")
        c = find_company(company, workspace)
        job = _cooldown_job(job_id, deadline, process_weeks, company_type, c, workspace)
    except _INPUT_ERRORS as e:
        return _invalid("COOLDOWN", e)
    if c is None:
        return _gr(False, "COOLDOWN", f"{company} 지원 기록 없음", [])
    months, used_skill = cooldown_months(c, workspace)
    ev = [company_rel(c, "company.md")] + (["skills/cooldown-rules/SKILL.md"] if used_skill else [])
    for jid, a in sorted(c.applications.items(), key=lambda x: x[1].updated, reverse=True):
        if a.result != "rejected":
            continue
        until = add_months(a.updated, months)
        if t < until:
            reason = f"{a.updated} 불합격, {until}까지 재지원 제한({months}개월)"
            extra: list[str] = []
            if job is not None:
                apply_deadline, weeks, ctype, src = job
                goal = load_goal(wsf.root(workspace))
                weeks, used_skill = expected_weeks(weeks, ctype, workspace)
                end = max(until, apply_deadline or until) + timedelta(weeks=weeks)
                if (apply_deadline is None or until <= apply_deadline) and end <= goal.job_search_deadline:
                    reason += f", 재검토 {until}, 예상 종료 {end}(전형 {weeks}주, 구직 마감 {goal.job_search_deadline} 안)"
                    extra = src + ["my/goal.md"] + (["skills/hiring-timeline/SKILL.md"] if used_skill else [])
            return _gr(True, "COOLDOWN", reason, [company_rel(c, "applications", f"{jid}.md")] + ev + extra)
    return _gr(False, "COOLDOWN", f"{c.company.name} 재지원 제한 없음({months}개월 기준)", ev)


def _cooldown_job(job_id, deadline, process_weeks, company_type, c, workspace=None):
    """check_cooldown 의 공고 정보 → (접수 마감 | None, 전형 주 | None, 회사 유형, 근거 경로) 또는 None(공고 정보 없음)."""
    if (job_id or "").strip():
        slug, jid = job_ref(job_id)
        folder = c if c is not None and c.slug == slug else load_companies(wsf.root(workspace)).get(slug)
        if folder is None or jid not in folder.jobs:
            raise FileNotFoundError(f"공고 파일 없음: companies/{slug}/jobs/{jid}.md")
        j = folder.jobs[jid]
        return j.deadline, j.process_weeks, folder.company.type, [company_rel(folder, "jobs", f"{jid}.md")]
    if deadline in (None, "") and process_weeks is None and company_type in (None, ""):
        return None
    if process_weeks is not None and (not isinstance(process_weeks, int) or process_weeks < 0):
        raise ValueError(f"process_weeks 는 0 이상 정수: {process_weeks!r}")
    ctype = company_type if company_type not in (None, "", "unknown") else (c.company.type if c is not None else "unknown")
    return (wsf.parse_date(deadline) if deadline not in (None, "") else None), process_weeks, ctype, []


def check_timeline(job_id: str, today: str, *, deadline: str | date | None = None, process_weeks: int | None = None,
                   company_type: str | None = None, workspace=None) -> GateResult:
    """오늘 + 예상 전형 기간이 my/goal.md의 구직 마감일을 넘는지 확인한다.

    - 기존 공고: job_id='<slug>/<job-id>' → companies/<slug>/jobs/<job-id>.md 의 deadline·process_weeks, company.md 의 type.
    - 새 공고(회사 폴더로 옮기기 전): job_id='' + deadline('YYYY-MM-DD', 없으면 상시)·process_weeks·company_type.
    예상 종료일 = max(오늘, 서류 마감) + 전형 기간(공고 process_weeks > hiring-timeline 표 > 기본값).
    서류 마감이 이미 지났으면 rule=CLOSED 로 막는다.
    """
    try:
        t = wsf.parse_date(today)
        goal = load_goal(wsf.root(workspace))
        if (job_id or "").strip():
            slug, jid = job_ref(job_id)
            c = load_companies(wsf.root(workspace)).get(slug)
            if c is None or jid not in c.jobs:
                raise FileNotFoundError(f"공고 파일 없음: companies/{slug}/jobs/{jid}.md")
            job = c.jobs[jid]
            apply_deadline, weeks, ctype = job.deadline, job.process_weeks, c.company.type
            src = [company_rel(c, "jobs", f"{jid}.md")] + ([] if weeks else [company_rel(c, "company.md")])
        else:
            if deadline is None and process_weeks is None and company_type is None:
                raise ValueError("job_id 가 비면 deadline·process_weeks·company_type 중 하나는 있어야 함")
            apply_deadline = wsf.parse_date(deadline) if deadline not in (None, "") else None
            if process_weeks is not None and (not isinstance(process_weeks, int) or process_weeks < 0):
                raise ValueError(f"process_weeks 는 0 이상 정수: {process_weeks!r}")
            weeks, ctype, src = process_weeks, company_type or "unknown", []
    except _INPUT_ERRORS as e:
        return _invalid("TIMELINE", e)
    if apply_deadline and apply_deadline < t:
        return _gr(True, "CLOSED", f"서류 마감 {apply_deadline} 지남", src[:1])
    weeks, used_skill = expected_weeks(weeks, ctype, workspace)
    end = max(t, apply_deadline or t) + timedelta(weeks=weeks)
    blocked = end > goal.job_search_deadline
    slack = (goal.job_search_deadline - end).days / 7
    reason = f"예상 종료 {end}(전형 {weeks}주), 구직 마감 {goal.job_search_deadline}" + (" 초과" if blocked else f" 안(여유 {slack:.1f}주)")
    ev = src + ["my/goal.md"] + (["skills/hiring-timeline/SKILL.md"] if used_skill else [])
    return _gr(blocked, "TIMELINE", reason, ev)


# check_timeline 통과 사유 형식. 위 reason f-string 과 함께 고친다 (why_now 가 읽는다)
_TIMELINE_OK_RE = re.compile(r"예상 종료 (\d{4}-\d{2}-\d{2})\(전형 (\d+)주\), 구직 마감 (\d{4}-\d{2}-\d{2}) 안")


def _md(d: date) -> str:
    return f"{d.month}/{d.day}"


def why_now(timeline_reason: str, event_path: str | None = None, *, workspace=None) -> str | None:
    """'왜 지금인가' 한 문장 (CPA-97, S1-4). check_timeline 이 이미 계산한 통과 사유를 그대로 옮긴다(다시 계산하지 않음).

    예: '마감 12/23, 전형 6주 → 예상 종료 2/3, 목표일 2/28까지 여유 25일'
    서류 마감은 공고 원문의 '마감: YYYY-MM-DD'(없으면 '상시 채용'). 통과 사유가 아니면 None.
    """
    m = _TIMELINE_OK_RE.search(timeline_reason or "")
    if not m:
        return None
    end, weeks, goal = wsf.parse_date(m.group(1)), int(m.group(2)), wsf.parse_date(m.group(3))
    head = "상시 채용"
    if event_path:
        try:
            _, body, _ = read_event(event_path, workspace)
        except _INPUT_ERRORS:
            body = ""
        dl = _DEADLINE_RE.search(body)
        if dl:
            head = f"마감 {_md(wsf.parse_date(dl.group(1)))}"
    return f"{head}, 전형 {weeks}주 → 예상 종료 {_md(end)}, 목표일 {_md(goal)}까지 여유 {(goal - end).days}일"


_PREP_HOURS_RE = re.compile(r"준비\s*시간\s*[:：]?\s*(?:약\s*)?(\d{1,2})\s*시간")
_DEADLINE_RE = re.compile(r"마감\s*[:：]?\s*(\d{4}-\d{2}-\d{2})(?:\s+(\d{1,2}:\d{2}))?")


def check_prep(event_path: str, today: str, *, workspace=None) -> GateResult:
    """공고 원문의 예상 준비 시간이 접수 마감 전 가용 시간보다 많은지 확인한다 (CPA-76, 팀 결정 2번: TIMELINE 확장).

    원문에 '예상 준비 시간: N시간'과 '마감: YYYY-MM-DD [HH:MM]'가 둘 다 있고, 마감이 오늘~14일 안일 때만 계산한다.
    가용 시간 = schedule.hours_before_deadline(오늘 10~18시 빈 시간 + 내일부터 마감 전 빈 시간, 하루 한도·쉬는 날 반영).
    필요 > 가용이면 blocked, rule=TIMELINE. 계산하지 않으면 통과(사유에 이유).
    """
    from . import schedule   # schedule 은 checks 를 import 하지 않는다(순환 없음)

    try:
        t = wsf.parse_date(today)
        ev, body, rel = read_event(event_path, workspace)
        goal = load_goal(wsf.root(workspace))
    except _INPUT_ERRORS as e:
        return _invalid("TIMELINE", e)
    hours_m, dl_m = _PREP_HOURS_RE.search(body), _DEADLINE_RE.search(body)
    if ev.kind != "job" or not hours_m or not dl_m:
        return _gr(False, "TIMELINE", "원문에 예상 준비 시간·접수 마감이 없어 준비 시간 검사 안 함", [rel])
    try:
        need = int(hours_m.group(1))
        until = wsf.parse_date(dl_m.group(1))
        until_time = dl_m.group(2) or ""
        if until_time:
            until_time = f"{int(until_time.split(':')[0]):02d}:{until_time.split(':')[1]}"
    except _INPUT_ERRORS as e:
        return _invalid("TIMELINE", e)
    if until < t or until > t + timedelta(days=schedule.PREP_SEARCH_DAYS) or not 1 <= need <= schedule.PREP_HOURS_MAX:
        return _gr(False, "TIMELINE", f"마감 {until}·준비 {need}시간은 준비 시간 검사 범위 밖", [rel])
    entries = schedule.entries_between(t, until, workspace)
    have = schedule.hours_before_deadline(t, until, until_time, goal, entries)
    when = f"{until} {until_time}".strip()
    ev_paths = [rel] + schedule.week_paths(t, until, workspace) + ["my/goal.md"]
    if need > have:
        return _gr(True, "TIMELINE", f"준비 시간 부족: 필요 {need}시간 > 마감({when}) 전 가용 {have}시간", ev_paths)
    return _gr(False, "TIMELINE", f"준비 시간 충분: 필요 {need}시간 ≤ 마감({when}) 전 가용 {have}시간", ev_paths)


def in_progress_company(ev: InboxEvent, workspace=None) -> CompanyFolder | None:
    """메일 이벤트의 frontmatter company 가 result: in_progress 지원이 있는 회사면 그 회사 폴더."""
    if ev.kind != "mail":
        return None
    c = find_company(ev.company, workspace)
    if c and any(a.result == "in_progress" for a in c.applications.values()):
        return c
    return None


def _week_load(t: date, base, companies: dict) -> tuple[int, list[str], CalendarWeek | None, date]:
    """(캘린더 부하, 이번 주 지원 파일들, 주 파일, 월요일). check_capacity·week_load 가 같이 쓴다."""
    mon = t - timedelta(days=t.weekday())
    week = load_week(base, mon)
    doc_cos = {i.company for i in week.items if i.kind == "document"} if week else set()
    applied = [company_rel(c, "applications", f"{j}.md")
               for c in companies.values() for j, a in c.applications.items()
               if mon <= a.applied <= mon + timedelta(days=6) and c.slug not in doc_cos]
    return week.load() if week else 0, applied, week, mon


def week_load(today: str | date, *, workspace=None) -> tuple[int, int]:
    """(이번 주 부하, 주간 한도). 화면의 "주간 페이스"가 check_capacity 와 같은 값을 보이게 한다 (CPA-132)."""
    base = wsf.root(workspace)
    cal_load, applied, _, _ = _week_load(wsf.parse_date(today), base, load_companies(base))
    return cal_load + len(applied), load_goal(base).weekly_capacity


def check_capacity(today: str, event_path: str | None = None, *, workspace=None) -> GateResult:
    """이번 주 부하가 weekly_capacity 이상인지 확인한다.

    부하 = calendar/<YYYY>-W<ww>.md의 서류·테스트·면접(CalendarWeek.load)
         + 이번 주에 지원한 건(applications/*.md 의 applied). 같은 회사의 서류(document) 일정이 이번 주 캘린더에 있으면
           그 지원은 이미 캘린더로 센 것으로 보고 더하지 않는다.
    이번 주 = today 가 속한 월~일. 파일이 없으면 캘린더 부하 0. 막히면 다음 주 월요일에 재검토(DEFER).
    event_path 가 진행 중 전형 회사의 메일(kind: mail, company 의 지원 result: in_progress)이면 여력과 무관하게 통과한다.
    """
    try:
        t = wsf.parse_date(today)
        base = wsf.root(workspace)
        cap = load_goal(base).weekly_capacity
        companies = load_companies(base)
        cal_load, applied, week, mon = _week_load(t, base, companies)
        hit = None
        if event_path:
            ev, _, r = read_event(event_path, workspace)
            hit = in_progress_company(ev, workspace)
    except _INPUT_ERRORS as e:
        return _invalid("CAPACITY", e)
    year, wk, _ = mon.isocalendar()
    cal = f"calendar/{year}-W{wk:02d}.md"
    if hit is not None:
        apps = [company_rel(hit, "applications", f"{j}.md") for j, a in hit.applications.items() if a.result == "in_progress"]
        return _gr(False, "CAPACITY", f"{hit.company.name} 진행 중 전형 메일이라 주간 여력과 무관하게 통과", [r] + apps)
    sun = mon + timedelta(days=6)
    load = cal_load + len(applied)
    blocked = load >= cap
    detail = f" (일정 {cal_load} + 이번 주 지원 {len(applied)})" if applied else ""
    reason = f"{mon}~{sun} 주 {load}/{cap}{detail}" + (f", 다음 주 큐(재검토 {mon + timedelta(days=7)})" if blocked else "")
    return _gr(blocked, "CAPACITY", reason, ([cal] if week else []) + applied + ["my/goal.md"])


# ---------- 거절 기록 (CPA-80, 위 4개는 그대로 두고 추가만 함) ----------
# 지원을 권하는 승인 카드의 일정 종류: 서류 마감(document)·지원 준비(prep). 면접·테스트 일정 거절은 공고 거절이 아니다.
PROPOSAL_KINDS = ("document", "prep")
ACTIONS_LOG = "outbox/actions.jsonl"


def _is_company(c: CompanyFolder, name) -> bool:
    key = str(name or "").strip()
    return bool(key) and (key.lower() == c.slug or norm_company(key) in (norm_company(c.company.name), norm_company(c.slug)))


def _rejected_proposal(row: wsf.Rejection, ev: InboxEvent, c: CompanyFolder, role: str, jobs: dict) -> bool:
    """거절 행이 이 회사·이 직무 공고에 지원하자는 제안이었는지. 인자가 JSON 이 아닌 행은 판단하지 않는다."""
    a = row.args
    if a is None:
        return False
    if row.action == "add_calendar_event":
        # 기존 일정을 옮기는 제안(replaces_date, CPA-72·78)은 그 시간을 거절한 것이지 공고를 거절한 것이 아니다
        if a.get("kind") not in PROPOSAL_KINDS or a.get("replaces_date"):
            return False
        return _is_company(c, a.get("company")) and same_role(_without_company(str(a.get("title") or ""), ev, c), role)
    if row.action == "submit_application":
        try:
            slug, jid = job_ref(str(a.get("job_path") or ""))
        except ValueError:
            return False
        return slug == c.slug and jid in jobs
    return False


def _company_calendar(c: CompanyFolder, workspace=None) -> list[tuple[str, CalendarItem]]:
    """(주 파일 경로, 일정). calendar/ 의 모든 주에서 그 회사 일정만."""
    base = wsf.root(workspace) / "calendar"
    out: list[tuple[str, CalendarItem]] = []
    for p in sorted(base.glob("*.md")) if base.is_dir() else []:
        week = CalendarWeek(**read_frontmatter(p)[0])
        out += [(f"calendar/{p.name}", it) for it in week.items if _is_company(c, it.company)]
    return out


def _reopened(row: wsf.Rejection, c: CompanyFolder, jobs: dict, workspace=None) -> tuple[str, list[str]]:
    """거절 뒤에도 다시 검토해야 하는 사유와 근거 경로. 없으면 ("", []). 사유 문장(row.reason)은 해석하지 않는다."""
    # (1) 거절한 이벤트에서 같은 회사의 다른 제안은 승인해 실행됨 → 공고가 아니라 그 카드(예: 준비 시간)만 거절한 것
    for done in wsf.read_jsonl(ACTIONS_LOG, workspace):
        if wsf.event_id(str(done.get("event_id") or "")) != row.event:
            continue
        if _is_company(c, done.get("company")) or wsf.rel(str(done.get("job_path") or "")).startswith(f"companies/{c.slug}/"):
            return f"거절한 이벤트({row.event})에서 같은 회사의 다른 제안은 승인함", [ACTIONS_LOG]
    # (2) 그 회사에 지원했거나, 거절일 이후 날짜의 그 회사 일정이 캘린더에 있음 → 사용자가 이 회사를 진행 중
    if c.applications:
        return "그 회사에 지원 기록이 있음", [company_rel(c, "applications", f"{sorted(c.applications)[0]}.md")]
    for path, it in _company_calendar(c, workspace):
        if (it.end_date or it.date) >= row.date:
            return f"거절일 이후 그 회사 일정이 캘린더에 있음({it.date} {it.title})", [path]
    # (3) 거절 뒤에 다시 올라온 공고(posted 가 거절일보다 뒤)
    for jid, j in jobs.items():
        if j.posted and j.posted > row.date:
            return f"거절 뒤 다시 올라온 공고(posted {j.posted})", [company_rel(c, "jobs", f"{jid}.md")]
    return "", []


def check_rejected(event_path: str, *, workspace=None) -> GateResult:
    """사용자가 지원 제안을 이미 거절한 공고의 알림(마감 임박·재안내 등)인지 my/rejections.md 로 확인한다 (rule=USER_REJECTED).

    같은 이벤트·같은 행동의 반복은 PipelineGuard·executor 가 막는다. 여기서는 **다른 이벤트**로 같은 공고가 다시 온 경우를 본다.
    막는 조건(모두 만족):
    - 이벤트가 kind: job 이고 frontmatter company 의 회사 폴더가 있다.
    - 거절 행이 지원 제안이다: add_calendar_event 의 kind document·prep(replaces_date 없음) 또는 submit_application.
    - 그 행의 company(또는 job_path)가 같은 회사이고, title(또는 job_path 의 공고)이 이벤트 title 과 같은 직무다(same_role).
    그래도 통과시키는 경우(거절 뒤 상황이 달라짐): 거절한 이벤트에서 같은 회사의 다른 제안은 승인됨(outbox/actions.jsonl),
    그 회사에 applications 파일이 있거나 거절일 이후 날짜의 그 회사 일정이 캘린더에 있음, 공고 posted 가 거절일보다 뒤.
    사유 문장은 해석하지 않고 reason 에 거절일·사유 원문을 그대로 싣는다. 메일(kind: mail)은 검사하지 않는다(메인 LLM 판단).
    evidence: 막으면 이벤트 경로 + my/rejections.md, 거절 행이 있는데 통과시키면 그 근거 파일도, 걸린 행이 없으면 빈 문자열.
    """
    try:
        ev, _, r = read_event(event_path, workspace)
        if ev.kind != "job":
            return _gr(False, "USER_REJECTED", "공고 이벤트가 아니라 거절 기록을 검사하지 않음", [])
        c = find_company(ev.company, workspace)
        if c is None:
            return _gr(False, "USER_REJECTED", "회사 폴더가 없어 같은 공고의 거절 기록 없음", [])
        role = _without_company(ev.title or ev.subject, ev, c)
        jobs = {jid: j for jid, j in c.jobs.items()
                if same_role(j.role, role) or same_role(_without_company(j.title, ev, c), role)}
        waived: tuple[str, list[str]] | None = None
        for row in wsf.rejections(workspace):
            if not _rejected_proposal(row, ev, c, role, jobs):
                continue
            why, src = _reopened(row, c, jobs, workspace)
            if not why:
                return _gr(True, "USER_REJECTED",
                           f"{row.date} 같은 공고의 지원 제안을 거절함(이벤트 {row.event}, 사유: {row.reason or '사유 없음'})",
                           [r, wsf.REJECTIONS])
            waived = waived or (why, src)
    except _INPUT_ERRORS as e:
        return _invalid("USER_REJECTED", e)
    if waived:
        return _gr(False, "USER_REJECTED", f"거절 기록은 있으나 {waived[0]}", [r, wsf.REJECTIONS] + waived[1])
    # 걸린 행이 없으면 근거 경로를 더하지 않는다(check_cooldown 의 '지원 기록 없음'과 같음). 통과한 GateReport 의 evidence 가 늘지 않는다
    return _gr(False, "USER_REJECTED", "같은 회사·직무의 지원 제안을 거절한 기록 없음", [])


# ---------- Rejection rows for one event (CPA-90) ----------
# my/rejections.md is no longer attached to every main call as memory. The session puts only the rows about the
# event's company into the first message, so the cost grows with that company's rows, not with the whole table.

def _domain(addr: str) -> str:
    return (addr or "").rpartition("@")[2].strip().lower()


def related_rejections(event_path: str, *, workspace=None) -> list[str]:
    """Raw my/rejections.md table lines about the event's company, in file order. Empty when nothing matches.

    A row matches when any of these holds (rules.workspace.rejections() is not reused: it drops the raw text of
    non-JSON rows, and send_reply rows carry only {to, draft_path}):
    1. JSON args name the company: `company`, or the company folder of `job_path`
    2. send_reply `to` has the same domain as the event `sender`
    3. a non-JSON action cell contains the event company name (hand-written rows such as the E14 fixture)
    The same event id always matches. Unreadable events or a missing table give an empty list.
    """
    try:
        ev, _, rel = read_event(event_path, workspace)
        c = find_company(ev.company, workspace)
    except _INPUT_ERRORS:
        return []
    p = wsf.resolve(wsf.REJECTIONS, workspace)
    if not p.is_file():
        return []
    names = {n for n in (norm_company(ev.company), *((norm_company(c.company.name), c.slug) if c else ())) if n}
    sender = _domain(ev.sender)
    eid = wsf.event_id(rel)
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        cells = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(cells) < 3 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[0]):
            continue
        action, _, raw = cells[2].partition(" ")
        try:
            args = json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError:
            args = None
        if not isinstance(args, dict):
            hit = any(n in norm_company(cells[2]) for n in names)
        else:
            slug = ""
            if args.get("job_path"):
                try:
                    slug = job_ref(str(args["job_path"]))[0]
                except ValueError:
                    pass
            hit = (norm_company(str(args.get("company") or "")) in names or slug in names
                   or (action == "send_reply" and bool(sender) and _domain(str(args.get("to") or "")) == sender))
        if hit or wsf.event_id(cells[1]) == eid:
            out.append(line.strip())
    return out
