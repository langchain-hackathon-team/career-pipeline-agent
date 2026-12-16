"""침묵 규칙 4개. 각 함수는 GateResult를 돌려준다.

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
import re
from datetime import date, timedelta
from pathlib import Path

from wsformat.load import CompanyFolder, load_companies, load_goal, load_week, read_frontmatter
from wsformat.schema import SLUG, InboxEvent

from . import workspace as wsf
from .schemas import GateResult

DEFAULT_COOLDOWN_MONTHS = 6
# hiring-timeline 스킬 표가 비었거나 유형이 없을 때 쓰는 값(추정치, 범위 상한). 키 = company.md 의 type
DEFAULT_PROCESS_WEEKS = {"large": 8, "mid": 5, "startup": 4}
FALLBACK_PROCESS_WEEKS = 4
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


def check_cooldown(company: str, today: str, *, workspace=None) -> GateResult:
    """같은 회사 불합격 후 재지원 제한 기간 안인지 확인한다. 기간은 company.md의 cooldown_months,
    없으면 skills/cooldown-rules 표(회사 행, 없으면 (기본값) 행), 그것도 없으면 6개월.

    기준일은 companies/<slug>/applications/*.md 중 result: rejected 인 것의 updated. company 는 slug 또는 표시 이름.
    """
    try:
        t = wsf.parse_date(today)
        if not (company or "").strip():
            raise ValueError("company 가 비어 있음")
        c = find_company(company, workspace)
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
            return _gr(True, "COOLDOWN", f"{a.updated} 불합격, {until}까지 재지원 제한({months}개월)",
                       [company_rel(c, "applications", f"{jid}.md")] + ev)
    return _gr(False, "COOLDOWN", f"{c.company.name} 재지원 제한 없음({months}개월 기준)", ev)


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


def in_progress_company(ev: InboxEvent, workspace=None) -> CompanyFolder | None:
    """메일 이벤트의 frontmatter company 가 result: in_progress 지원이 있는 회사면 그 회사 폴더."""
    if ev.kind != "mail":
        return None
    c = find_company(ev.company, workspace)
    if c and any(a.result == "in_progress" for a in c.applications.values()):
        return c
    return None


def check_capacity(today: str, event_path: str | None = None, *, workspace=None) -> GateResult:
    """calendar/<YYYY>-W<ww>.md의 이번 주 부하(CalendarWeek.load: 서류·테스트·면접)가 weekly_capacity 이상인지 확인한다.

    이번 주 = today 가 속한 월~일. 파일이 없으면 부하 0. 막히면 다음 주 월요일에 재검토(DEFER).
    event_path 가 진행 중 전형 회사의 메일(kind: mail, company 의 지원 result: in_progress)이면 여력과 무관하게 통과한다.
    """
    try:
        t = wsf.parse_date(today)
        base = wsf.root(workspace)
        cap = load_goal(base).weekly_capacity
        mon = t - timedelta(days=t.weekday())
        week = load_week(base, mon)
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
    load = week.load() if week else 0
    blocked = load >= cap
    reason = f"{mon}~{mon + timedelta(days=6)} 주 {load}/{cap}" + (f", 다음 주 큐(재검토 {mon + timedelta(days=7)})" if blocked else "")
    return _gr(blocked, "CAPACITY", reason, ([cal] if week else []) + ["my/goal.md"])
