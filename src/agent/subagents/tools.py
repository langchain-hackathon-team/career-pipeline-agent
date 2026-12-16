"""서브에이전트 전용 도구. 메인의 외부 행동 도구(send_reply 등)는 CPA-46 범위라 여기 두지 않는다."""
from __future__ import annotations

from langchain_core.tools import tool

from rules import checks
from rules.schemas import Evidence, GateResult

from .reports import GateReport, require_evidence

# 규칙 함수가 입력 오류를 알리는 접두 (src/rules/README.md, CPA-12의 약속)
INPUT_ERROR_PREFIX = "입력 오류"


def _is_input_error(r: GateResult) -> bool:
    """규칙 함수는 입력이 잘못되면 막는 쪽(blocked=True)으로 끝낸다. 이것은 근거 부족이라 침묵이 아니라 보류다."""
    return r.blocked and r.reason.startswith(INPUT_ERROR_PREFIX) and not r.evidence


def _evidence(r: GateResult) -> list[Evidence]:
    """GateResult.evidence(", "로 이은 경로 문자열)를 Evidence 목록으로 나눈다."""
    return [Evidence(path=p, excerpt=f"{r.rule}: {r.reason}") for p in r.evidence.split(", ") if p]


def _ongoing_mail(event_path: str) -> bool:
    """진행 중 전형이 있는 회사에서 온 메일인지 (LLM 분류가 아니라 inbox·지원 파일로 판단).

    읽기에 실패하면 False: 그 오류는 check_duplicate가 입력 오류로 다시 알린다.
    """
    if not event_path:
        return False
    try:
        ev, _, _ = checks.read_event(event_path)
    except (ValueError, FileNotFoundError, OSError, TypeError, KeyError):
        return False
    return checks.in_progress_company(ev) is not None


def _is_job_event(event_path: str) -> bool:
    try:
        ev, _, _ = checks.read_event(event_path)
    except (ValueError, FileNotFoundError, OSError, TypeError, KeyError):
        return False
    return ev.kind == "job"


def _timeline_step(event_path, company_slug, job_id, today, deadline, process_weeks, company_type):
    """전형 기간 검사 인자. 기존 공고는 '<slug>/<job-id>', 새 공고는 EventFacts 값으로 판단한다."""
    if job_id:
        ref = job_id if "/" in job_id else (f"{company_slug}/{job_id}" if company_slug else "")
        if ref:
            return (ref, today), {}, True, ""
        return (), {}, False, "job_id는 있는데 회사 폴더를 찾지 못함"
    if _is_job_event(event_path):
        kwargs = {"deadline": deadline or None, "process_weeks": process_weeks,
                  "company_type": company_type or "unknown"}
        return ("", today), kwargs, True, ""
    return (), {}, False, "공고가 아닌 이벤트이고 job_id 없음"


def gate(event_path: str, company_slug: str, job_id: str, today: str, *,
         deadline: str = "", process_weeks: int | None = None, company_type: str = "") -> GateReport:
    """침묵 규칙 4개를 정해진 순서로 실행하고 처음 막힌 규칙에서 멈춘다. LLM 없이 결정적으로 돈다.

    순서: 중복·닫힘 → 쿨타임 → 전형 기간 → 이번 주 여력 (CPA-40 판정 순서).
    - 진행 중 전형 회사의 메일은 새 지원 판단이 아니므로 쿨타임·전형 기간을 건너뛴다(면접 메일을 마감 지남으로 침묵하지 않게).
    - 새 공고(job_id 없음)는 deadline·process_weeks·company_type으로 전형 기간을 본다.
    - 입력이 비어 실행할 수 없는 규칙은 skipped에 남긴다.
    - 규칙의 입력 오류와 미구현(NotImplementedError)은 NEED_INFO로 돌려 메인이 DEFER하게 한다.
    """
    ongoing = _ongoing_mail(event_path)
    t_args, t_kwargs, t_ready, t_why = _timeline_step(
        event_path, company_slug, job_id, today, deadline, process_weeks, company_type)
    steps = [
        ("check_duplicate", (event_path,), {}, bool(event_path), "이벤트 경로 없음"),
        ("check_cooldown", (company_slug, today), {}, bool(company_slug) and not ongoing,
         "진행 중 전형 메일" if ongoing else "회사 폴더를 찾지 못함"),
        ("check_timeline", t_args, t_kwargs, t_ready and not ongoing, "진행 중 전형 메일" if ongoing else t_why),
        ("check_capacity", (today, event_path or None), {}, True, ""),
    ]
    results: list[GateResult] = []
    skipped: list[str] = []
    for name, args, kwargs, ready, why in steps:
        if not ready:
            skipped.append(f"{name}: {why}")
            continue
        try:
            result = getattr(checks, name)(*args, **kwargs)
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


@tool(response_format="content_and_artifact")
def run_gate(event_path: str, company_slug: str, job_id: str, today: str,
             deadline: str = "", process_weeks: int | None = None, company_type: str = ""):
    """새 이벤트가 침묵 규칙(중복·쿨타임·전형 기간·주간 여력)에 막히는지 한 번에 검사한다.

    event_path: /inbox/ 이벤트 경로. company_slug: /companies/ 폴더 이름(모르면 "").
    job_id: 기존 공고 id(새 공고면 ""). today: YYYY-MM-DD.
    deadline·process_weeks·company_type: 새 공고일 때 EventFacts 값 그대로(없으면 "", null, "").
    """
    report = gate(event_path, company_slug, job_id, today, deadline=deadline,
                  process_weeks=process_weeks, company_type=company_type)
    return report.model_dump_json(), report


# ---------- 일정 충돌·가용 시간 (CPA-51) ----------

_KIND_LABEL = {"test": "테스트·과제", "interview": "면접", "document": "서류", "prep": "준비", "other": "기타"}


def _masked(c) -> str:
    """LLM이 보는 충돌 설명. 다른 회사 이름·전형은 넣지 않는다(CPA-39: 다른 회사 전형 정보 노출 금지)."""
    what = f"기존 일정({_KIND_LABEL.get(c.kind, '기타')}"
    return what + (f" 기간, {c.period_end}까지)" if c.period_end else ")")


def schedule_check(event_path: str, date_: str, start: str, end: str, today: str):
    """(LLM에 보낼 dict, ScheduleResult | None). 입력 오류면 결과 없이 error만."""
    from rules import schedule
    from rules import workspace as wsf

    try:
        ev, _, _ = checks.read_event(event_path)
        company = checks.find_company(ev.company)
        result = schedule.check(wsf.parse_date(date_), start, end or None, wsf.parse_date(today),
                                exclude_company=company.slug if company else "")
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


@tool(response_format="content_and_artifact")
def check_schedule(event_path: str, date: str, start: str, end: str, today: str):
    """면접·테스트 일정 제안이 기존 일정과 충돌하는지 계산하고, 충돌이면 대체 후보 시각을 돌려준다.

    event_path: 일정을 제안한 메일(/inbox/...). date: 제안 날짜 YYYY-MM-DD. start·end: HH:MM(끝을 모르면 "").
    today: YYYY-MM-DD. 결과의 candidates는 모두 충돌 검사를 통과한 시각이다. 이 목록 밖의 시각은 제안하지 않는다.
    """
    import json

    content, result = schedule_check(event_path, date, start, end, today)
    return json.dumps(content, ensure_ascii=False), result
