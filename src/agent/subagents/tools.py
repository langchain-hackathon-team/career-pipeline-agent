"""서브에이전트 전용 도구. 메인의 외부 행동 도구(send_reply 등)는 CPA-46 범위라 여기 두지 않는다.

도구는 workspace에 묶어 만든다(CPA-54): make_tools(workspace)가 그 폴더를 읽는 도구를 돌려준다.
build_agent(workspace=...)로 만든 임시 폴더와 같은 곳을 읽어야 하므로 환경 변수에 기대지 않는다.
모듈 전역 run_gate·check_schedule·compute_pace_tool·find_prep_slots는 기본 workspace용(기존 import 호환)이다.
"""
from __future__ import annotations

from datetime import date

from langchain_core.tools import tool

from agent import prompts

from rules import checks
from rules import workspace as wsf
from rules.schemas import Evidence, GateResult
from wsformat.load import load_goal

from .reports import GateReport, require_evidence

# 규칙 함수가 입력 오류를 알리는 접두 (src/rules/README.md, CPA-12의 약속)
INPUT_ERROR_PREFIX = "입력 오류"


def _is_input_error(r: GateResult) -> bool:
    """규칙 함수는 입력이 잘못되면 막는 쪽(blocked=True)으로 끝낸다. 이것은 근거 부족이라 침묵이 아니라 보류다."""
    return r.blocked and r.reason.startswith(INPUT_ERROR_PREFIX) and not r.evidence


def _evidence(r: GateResult) -> list[Evidence]:
    """GateResult.evidence(", "로 이은 경로 문자열)를 Evidence 목록으로 나눈다."""
    return [Evidence(path=p, excerpt=f"{r.rule}: {r.reason}") for p in r.evidence.split(", ") if p]


def _ongoing_mail(event_path: str, workspace=None) -> bool:
    """진행 중 전형이 있는 회사에서 온 메일인지 (LLM 분류가 아니라 inbox·지원 파일로 판단).

    읽기에 실패하면 False: 그 오류는 check_duplicate가 입력 오류로 다시 알린다.
    """
    if not event_path:
        return False
    try:
        ev, _, _ = checks.read_event(event_path, workspace)
    except (ValueError, FileNotFoundError, OSError, TypeError, KeyError):
        return False
    return checks.in_progress_company(ev, workspace) is not None


def _is_job_event(event_path: str, workspace=None) -> bool:
    try:
        ev, _, _ = checks.read_event(event_path, workspace)
    except (ValueError, FileNotFoundError, OSError, TypeError, KeyError):
        return False
    return ev.kind == "job"


def _resolve_company(event_path: str, company_slug: str, workspace=None) -> tuple[str, str]:
    """쿨타임·전형 기간 검사에 쓸 회사 slug를 코드가 정한다 (CPA-108, 점검 M-4 쿨타임 우회). (slug, 기록할 사유).

    intake(LLM)가 준 slug가 비거나 틀려도 쿨타임 검사를 건너뛰지 않도록, 이벤트 frontmatter의 회사 이름을 먼저 본다.
    - 이벤트 회사 이름으로 회사 폴더를 찾으면 그 slug. intake slug와 다르면 사유에 불일치를 남긴다
    - 못 찾으면 intake slug로 찾은 회사 폴더
    - 둘 다 없으면 "" (처음 보는 회사는 지금처럼 통과)
    """
    name = ""
    try:
        ev, _, _ = checks.read_event(event_path, workspace) if event_path else (None, "", "")
        name = (ev.company if ev else "") or ""
    except (ValueError, FileNotFoundError, OSError, TypeError, KeyError):
        pass
    by_event = checks.find_company(name, workspace) if name.strip() else None
    by_slug = checks.find_company(company_slug, workspace) if (company_slug or "").strip() else None
    if by_event is not None:
        if company_slug and (by_slug is None or by_slug.slug != by_event.slug):
            return by_event.slug, f"slug 불일치: intake {company_slug} → 이벤트 회사 {by_event.slug}"
        return by_event.slug, ""
    if by_slug is not None:
        return by_slug.slug, ""
    if name.strip():
        return "", f"처음 보는 회사: {name}"
    return "", f"회사 폴더 없음: {company_slug}" if company_slug else "회사 이름 없음"


def _deadline_outside_search(deadline, today, workspace=None) -> bool:
    """서류 마감이 오늘보다 이르거나 my/goal.md의 구직 마감일보다 늦은지. 날짜를 읽지 못하면 False."""
    if not deadline:
        return False
    try:
        d, t = date.fromisoformat(str(deadline)), date.fromisoformat(str(today))
        goal = load_goal(wsf.root(workspace))
    except (ValueError, TypeError, OSError):
        return False
    return d < t or d > goal.job_search_deadline


def _timeline_step(event_path, company_slug, job_id, today, deadline, process_weeks, company_type, workspace=None):
    """전형 기간 검사 인자. 기존 공고는 '<slug>/<job-id>', 새 공고는 EventFacts 값으로 판단한다."""
    if job_id:
        ref = job_id if "/" in job_id else (f"{company_slug}/{job_id}" if company_slug else "")
        if ref:
            return (ref, today), {}, True, ""
        return (), {}, False, "job_id는 있는데 회사 폴더를 찾지 못함"
    if _is_job_event(event_path, workspace):
        kwargs = {"deadline": deadline or None, "process_weeks": process_weeks,
                  "company_type": company_type or "unknown"}
        return ("", today), kwargs, True, ""
    if process_weeks or _deadline_outside_search(deadline, today, workspace):
        # Gmail로 온 공고는 kind: mail로 저장된다. 원문에 전형 기간이 적혀 있어 intake가 뽑았으면 새 공고처럼 전형 기간을 본다.
        # 마감만 있는 메일도 마감이 이미 지났거나 구직 마감일보다 늦으면 기본 전형 기간 추정 없이 결론이 나므로 검사한다
        # (공고 파일로 온 같은 공고와 판단을 맞춘다). 그 밖의 마감만 있는 메일은 지금처럼 메인 판단에 맡긴다.
        # (진행 중 전형 메일은 gate가 따로 건너뛴다)
        kwargs = {"deadline": deadline or None, "process_weeks": process_weeks,
                  "company_type": company_type or "unknown"}
        return ("", today), kwargs, True, ""
    return (), {}, False, "공고가 아닌 이벤트이고 job_id 없음"


def _cooldown_kwargs(t_args, t_kwargs, t_ready) -> dict:
    """쿨타임 검사에 넘기는 공고 정보(CPA-79): 전형 기간 검사와 같은 공고. 기존 공고는 job_id, 새 공고는 EventFacts 값."""
    if not t_ready:
        return {}
    if t_args and t_args[0]:
        return {"job_id": t_args[0]}
    return dict(t_kwargs)


def gate(event_path: str, company_slug: str, job_id: str, today: str, *,
         deadline: str = "", process_weeks: int | None = None, company_type: str = "",
         workspace=None) -> GateReport:
    """침묵 규칙 6개를 정해진 순서로 실행하고 처음 막힌 규칙에서 멈춘다. LLM 없이 결정적으로 돈다.

    순서: 중복·닫힘 → 거절 기록 → 쿨타임 → 전형 기간 → 준비 시간(CPA-76, rule=TIMELINE) → 이번 주 여력 (CPA-40 판정 순서).
    - 거절 기록(CPA-80)은 공고 이벤트(kind: job)만 본다. 여력이 찬 주에도 DEFER로 다시 떠오르지 않게 여력보다 앞에 둔다.
      메일의 거절 기록(재안내 등)은 메인 LLM이 첫 메시지의 거절 기록(CPA-90, 같은 회사 행만)으로 판단한다.
    - 진행 중 전형 회사의 메일은 새 지원 판단이 아니므로 쿨타임·전형 기간을 건너뛴다(면접 메일을 마감 지남으로 침묵하지 않게).
    - 새 공고(job_id 없음)는 deadline·process_weeks·company_type으로 전형 기간을 본다.
    - 입력이 비어 실행할 수 없는 규칙은 skipped에 남긴다.
    - 쿨타임·전형 기간 검사의 회사는 코드가 이벤트 회사 이름으로 다시 정한다(CPA-108). intake slug와 다르면 skipped에 남긴다.
    - 규칙의 입력 오류와 미구현(NotImplementedError)은 NEED_INFO로 돌려 메인이 DEFER하게 한다.
    """
    ongoing = _ongoing_mail(event_path, workspace)
    is_job = bool(event_path) and _is_job_event(event_path, workspace)
    slug, slug_note = _resolve_company(event_path, company_slug, workspace)
    t_args, t_kwargs, t_ready, t_why = _timeline_step(
        event_path, slug, job_id, today, deadline, process_weeks, company_type, workspace)
    steps = [
        ("check_duplicate", (event_path,), {}, bool(event_path), "이벤트 경로 없음"),
        ("check_rejected", (event_path,), {}, is_job, "공고가 아닌 이벤트(메일의 거절 기록은 검사하지 않음)" if event_path else "이벤트 경로 없음"),
        ("check_cooldown", (slug, today), _cooldown_kwargs(t_args, t_kwargs, t_ready),
         bool(slug) and not ongoing,
         "진행 중 전형 메일" if ongoing else slug_note),
        ("check_timeline", t_args, t_kwargs, t_ready and not ongoing, "진행 중 전형 메일" if ongoing else t_why),
        ("check_prep", (event_path, today), {}, is_job and not ongoing,
         "진행 중 전형 메일" if ongoing else "공고가 아닌 이벤트"),
        ("check_capacity", (today, event_path or None), {}, True, ""),
    ]
    results: list[GateResult] = []
    skipped: list[str] = [f"company_slug: {slug_note}"] if slug and slug_note else []
    for name, args, kwargs, ready, why in steps:
        if not ready:
            skipped.append(f"{name}: {why}")
            continue
        try:
            result = getattr(checks, name)(*args, **kwargs, workspace=workspace)
        except NotImplementedError:
            return GateReport(status="NEED_INFO", reason=f"규칙 미구현: {name}", blocked=False,
                              checks=results, skipped=skipped)
        results.append(result)
        if _is_input_error(result):
            return GateReport(status="NEED_INFO", reason=f"{name} {result.reason}", blocked=False,
                              checks=results, skipped=skipped)
        if result.blocked:
            return GateReport(status="OK", blocked=True, rule=result.rule, checks=results,
                              skipped=skipped, evidence=_evidence(result))
    evidence = [e for r in results for e in _evidence(r)]
    return require_evidence(GateReport(status="OK", blocked=False, checks=results, skipped=skipped,
                                       evidence=evidence))


# ---------- 일정 충돌·가용 시간 (CPA-51) ----------

_KIND_LABEL = {"test": "테스트·과제", "interview": "면접", "document": "서류", "prep": "준비", "other": "기타"}


def _masked(c) -> str:
    """LLM이 보는 충돌 설명. 다른 회사 이름·전형은 넣지 않는다(CPA-39: 다른 회사 전형 정보 노출 금지)."""
    what = f"기존 일정({_KIND_LABEL.get(c.kind, '기타')}"
    return what + (f" 기간, {c.period_end}까지)" if c.period_end else ")")


def schedule_check(event_path: str, date_: str, start: str, end: str, today: str, workspace=None):
    """(LLM에 보낼 dict, ScheduleResult | None). 입력 오류면 결과 없이 error만."""
    from rules import schedule
    from rules import workspace as wsf

    try:
        ev, _, _ = checks.read_event(event_path, workspace)
        company = checks.find_company(ev.company, workspace)
        result = schedule.check(wsf.parse_date(date_), start, end or None, wsf.parse_date(today),
                                exclude_company=company.slug if company else "", workspace=workspace)
    except (ValueError, FileNotFoundError, OSError, TypeError, KeyError) as e:
        return {"error": f"입력 오류: {str(e).splitlines()[0] if str(e) else type(e).__name__}"}, None
    content = {
        "conflict": result.conflict,
        "conflicts": [{"date": str(c.date), "what": _masked(c)} for c in result.conflicts],
        "prep_hours_before": result.prep_hours_before,
        "prep_hours_after": result.prep_hours_after,
        "prep_window_end": str(result.window_end),
        "minutes": schedule._minutes(result.proposed.start, result.proposed.end),
        "candidates": [{"date": str(s.date), "start": s.start, "end": s.end} for s in result.candidates],
    }
    return content, result


# ---------- 준비 블록 (CPA-78) ----------

_WEEKDAY_KO = "월화수목금토일"


def hours_in_text(text: str, hours: int) -> bool:
    """공고 원문에 'N시간'(N = hours)이 적혀 있는지. 원문에 없는 준비 시간으로 블록을 만들지 않는다."""
    import re

    return bool(re.search(rf"(?<![\d.]){hours}\s*(?:시간|h\b|hours?\b)", text, re.IGNORECASE))


def prep_slots(event_path: str, hours: int, until_date: str, until_time: str, today: str, workspace=None):
    """(LLM에 보낼 dict, PrepPlan | None). 입력 오류·근거 없음이면 결과 없이 error만.

    - 공고(kind=job): hours는 공고 원문에 적힌 예상 준비 시간이어야 한다(원문 대조). until = 접수 마감
    - 메일: 새 면접 시각(until) 때문에 옮겨야 하는 그 회사의 기존 준비만 다룬다. hours는 쓰지 않는다
    LLM이 보는 값에는 회사 이름·일정 제목이 없다(빈 구간만).
    """
    from rules import schedule
    from rules import workspace as wsf

    try:
        ev, body, _ = checks.read_event(event_path, workspace)
        company = checks.find_company(ev.company, workspace)
        move = ev.kind != "job"
        if not move:
            if isinstance(hours, bool) or not isinstance(hours, int):
                raise ValueError(f"hours 는 정수(시간): {hours!r}")
            if not hours_in_text(body, hours):
                raise ValueError(f"공고 원문에 준비 시간 {hours}시간이 적혀 있지 않음. 준비 블록을 내지 않는다")
        plan = schedule.prep_plan(wsf.parse_date(today), wsf.parse_date(until_date), (until_time or "").strip(),
                                  hours=0 if move else hours, company=company.slug if company else "",
                                  move=move, workspace=workspace)
    except (ValueError, FileNotFoundError, OSError, TypeError, KeyError) as e:
        return {"error": f"입력 오류: {str(e).splitlines()[0] if str(e) else type(e).__name__}"}, None
    slot = lambda d, s, e: {"date": str(d), "weekday": _WEEKDAY_KO[d.weekday()], "start": s, "end": e}  # noqa: E731
    content = {
        "hours": plan.hours,
        "shortage_hours": plan.shortage,
        "displaced": [slot(en.item.date, en.item.start, en.item.end) for en in plan.displaced],
        "days": [{"date": str(d.date), "weekday": _WEEKDAY_KO[d.date.weekday()], "max_hours": d.cap,
                  "free": [{"start": a, "end": b} for a, b in d.ranges()]} for d in plan.days] if plan.blocks else [],
        "default_blocks": [slot(b.date, b.start, b.end) for b in plan.blocks],
    }
    return content, plan


# ---------- 페이스 계산 (CPA-13) ----------

PACE_DEFAULTS = {"p_document": 0.3, "p_interview": 0.4, "p_final": 0.6}


def pace_assumptions(workspace=None) -> dict[str, float]:
    """pace-strategy SKILL.md 표에서 통과율 가정값을 읽는다(키가 맞고 마지막 칸이 숫자인 행만)."""
    from rules import workspace as wsf

    values = dict(PACE_DEFAULTS)
    p = wsf.resolve("skills/pace-strategy/SKILL.md", workspace)
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.lstrip().startswith("|") else []
            if len(cells) >= 2 and cells[0] in values:
                try:
                    values[cells[0]] = float(cells[-1])
                except ValueError:
                    continue
    return values


REJECTIONS = "my/rejections.md"
GOAL_CHANGE = "propose_goal_change"


def goal_change_rejected(workspace=None) -> bool:
    """my/rejections.md에 직무 확장 제안(propose_goal_change) 거절이 있는지. 이벤트는 보지 않는다 (eval S3 3-3).

    표 형식은 executor.record_rejection과 같다: | 날짜 | 이벤트 | 거절한 행동 | 사유 |
    """
    from rules import workspace as wsf

    p = wsf.resolve(REJECTIONS, workspace)
    if not p.is_file():
        return False
    for line in p.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[2].split(" ", 1)[0] == GOAL_CHANGE:
            return True
    return False


def _pace_weeks(company_slug, job_id, process_weeks, company_type, companies, workspace=None):
    """전형 기간 (주, 출처, 근거 경로들). 우선순위는 gate의 check_timeline과 같다 (CPA-70).

    - 회사 폴더에 있는 공고(job_id, '<slug>/<job-id>'도 허용): 공고 파일 process_weeks → 그 회사 type 표. task 값은 무시
    - 새 공고(job_id 없음): task의 process_weeks(EventFacts) → task의 company_type 표(비면 unknown)
    """
    if (job_id or "").strip():
        ref = job_id if "/" in job_id else f"{company_slug}/{job_id}"
        slug, jid = checks.job_ref(ref)
        c = companies.get(slug)
        if c is None or jid not in c.jobs:
            raise FileNotFoundError(f"공고 파일 없음: companies/{slug}/jobs/{jid}.md")
        weeks, used_table = checks.expected_weeks(c.jobs[jid].process_weeks, c.company.type, workspace)
        if not used_table:
            return weeks, "job_file", [f"companies/{slug}/jobs/{jid}.md"]
        return weeks, "timeline_table", [f"companies/{slug}/company.md", "skills/hiring-timeline/SKILL.md"]
    if process_weeks is not None and (isinstance(process_weeks, bool) or not isinstance(process_weeks, int)
                                      or process_weeks < 0):
        raise ValueError(f"process_weeks 는 0 이상 정수: {process_weeks!r}")
    weeks, used_table = checks.expected_weeks(process_weeks, company_type or "unknown", workspace)
    return (weeks, "timeline_table", ["skills/hiring-timeline/SKILL.md"]) if used_table else (weeks, "event", [])


def pace_check(today: str, company_slug: str = "", job_id: str = "", process_weeks: int | None = None,
               company_type: str = "", workspace=None):
    """(LLM에 보낼 dict, 근거 포함 dict | None). 판정은 기존 compute_pace 산술 그대로, 직무 판단은 하지 않는다."""
    import math

    from rules import workspace as wsf
    from rules.pace import compute_pace
    from wsformat.load import load_companies, load_goal

    try:
        t = wsf.parse_date(today)
        root = wsf.root(workspace)
        goal = load_goal(root)
        companies = load_companies(root)
        weeks, weeks_source, weeks_evidence = _pace_weeks(company_slug, job_id, process_weeks, company_type,
                                                          companies, workspace)
        in_progress = [f"companies/{s}/applications/{j}.md" for s, cf in companies.items()
                       for j, a in cf.applications.items() if a.result == "in_progress"]
        apps = {f"companies/{s}/applications/{j}.md": a for s, cf in companies.items()
                for j, a in cf.applications.items()}
        # 서류를 통과했다 = 지금 단계가 서류(document)보다 뒤 (불합격·진행 중 상관없이)
        document_passed = sum(1 for a in apps.values() if a.stage != "document")
        rejected_shift = goal_change_rejected(workspace)
        a = pace_assumptions(workspace)
        span = (goal.job_search_deadline - goal.started_at).days
        elapsed = round(min(1.0, max(0.0, (t - goal.started_at).days / span)), 2) if span > 0 else 1.0
        days_left = (goal.job_search_deadline - t).days  # 문장에 "목표일까지 N일"로 옮길 값 (CPA-82)
        weeks_left = days_left // 7
        pace = compute_pace(weeks_left, weeks, a["p_document"], a["p_interview"], a["p_final"],
                            goal.confidence_target, len(in_progress), goal.weekly_capacity)
    except (ValueError, FileNotFoundError, OSError, TypeError, KeyError) as e:
        return {"error": f"입력 오류: {str(e).splitlines()[0] if str(e) else type(e).__name__}"}, None
    weekly = None if math.isinf(pace.weekly_needed) else round(pace.weekly_needed, 1)
    # 합격 확률(p_offer)은 사용자 문장에 쓰지 않으므로 LLM에 보내지 않는다 (CPA-39 비목표)
    content = {
        "pace_verdict": pace.verdict,
        "days_left": days_left,
        "weeks_left": weeks_left,
        "process_weeks": weeks,
        "process_weeks_source": weeks_source,  # job_file(공고 파일) · event(새 공고 원문, EventFacts) · timeline_table(표)
        "elapsed_ratio": elapsed,
        "in_progress": len(in_progress),
        "total_needed": pace.total_needed,
        "remaining": pace.remaining,
        "weekly_needed": weekly,
        "weekly_capacity": goal.weekly_capacity,
        "applied_total": len(apps),
        "document_passed": document_passed,
        "strategy_shift_rejected": rejected_shift,
        "target_role": goal.target_role,
        "adjacent_roles": goal.adjacent_roles,
    }
    evidence = ["my/goal.md", "skills/pace-strategy/SKILL.md"] + in_progress
    evidence += [p for p in weeks_evidence if p not in evidence]
    evidence += [p for p in apps if p not in evidence]  # 지원 수·서류 통과 수 근거
    if rejected_shift:
        evidence.append(REJECTIONS)
    return content, {**content, "evidence": evidence}


# ---------- workspace에 묶인 도구 (CPA-54) ----------

def make_tools(workspace=None) -> dict:
    """workspace를 읽는 서브에이전트 도구 4개. 모델이 보는 이름·인자·설명은 workspace와 무관하게 같다.

    workspace=None이면 rules.workspace.root() 규칙(환경 변수 CPA_WORKSPACE → 저장소 workspace/)을 따른다.
    """
    import json

    @tool("run_gate", response_format="content_and_artifact", description=prompts.RUN_GATE_TOOL)
    def run_gate(event_path: str, company_slug: str, job_id: str, today: str,
                 deadline: str = "", process_weeks: int | None = None, company_type: str = ""):
        report = gate(event_path, company_slug, job_id, today, deadline=deadline,
                      process_weeks=process_weeks, company_type=company_type, workspace=workspace)
        return report.model_dump_json(), report

    @tool("check_schedule", response_format="content_and_artifact", description=prompts.CHECK_SCHEDULE_TOOL)
    def check_schedule(event_path: str, date: str, start: str, end: str, today: str):
        content, result = schedule_check(event_path, date, start, end, today, workspace=workspace)
        return json.dumps(content, ensure_ascii=False), result

    @tool("compute_pace_tool", response_format="content_and_artifact", description=prompts.COMPUTE_PACE_TOOL)
    def compute_pace_tool(today: str, company_slug: str = "", job_id: str = "", process_weeks: int | None = None,
                          company_type: str = ""):
        content, artifact = pace_check(today, company_slug, job_id, process_weeks, company_type, workspace=workspace)
        return json.dumps(content, ensure_ascii=False), artifact

    @tool("find_prep_slots", response_format="content_and_artifact", description=prompts.FIND_PREP_SLOTS_TOOL)
    def find_prep_slots(event_path: str, hours: int, until_date: str, until_time: str, today: str):
        content, plan = prep_slots(event_path, hours, until_date, until_time, today, workspace=workspace)
        return json.dumps(content, ensure_ascii=False), plan

    return {"run_gate": run_gate, "check_schedule": check_schedule, "compute_pace_tool": compute_pace_tool,
            "find_prep_slots": find_prep_slots}


# 기본 workspace용 (기존 import 호환)
_DEFAULT_TOOLS = make_tools()
run_gate = _DEFAULT_TOOLS["run_gate"]
check_schedule = _DEFAULT_TOOLS["check_schedule"]
compute_pace_tool = _DEFAULT_TOOLS["compute_pace_tool"]
find_prep_slots = _DEFAULT_TOOLS["find_prep_slots"]
