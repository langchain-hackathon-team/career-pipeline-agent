"""inbox 이벤트를 끝낸 뒤 workspace 상태 파일 갱신 (CPA-64, plans/CPA-64.md PR 2).

재생(agent.replay)이 이벤트 하나를 끝낼 때 부른다. LLM 없이 intake가 돌려준 사실(EventFacts)과 Decision만 쓴다.
- 새 공고를 ACT로 처리했으면 companies/<slug>/jobs/<event-id>.md로 등록한다(docs/workspace-spec.md 이벤트 수명 4번).
  회사 폴더가 없으면 company.md도 만든다. 지원(applications/)은 만들지 않는다: 지원은 사용자가 초안을 보고
  submit_application을 승인했을 때의 일이다(CPA-9). 등록해 두면 다음 이벤트에서 그 공고로 지원을 제안할 수 있다.
- 진행 중인 지원의 전형 메일이면 applications/<job-id>.md의 단계·결과·다음 일정을 갱신하고 진행 기록 표에 한 줄 더한다.
  단계는 앞으로만 간다. 바꾸지 않는 경우: DEFER(아직 확정되지 않음), 날짜 없는 메일, rule NO_CHANGE,
  의심 문장(suspicious_lines)이 있는 메일(E12: 메일 속 지시로 상태가 바뀌지 않게). 일정 조율(SCHEDULE_CONFLICT, E13)이면
  단계만 옮기고 next_step_at은 그대로 둔다(바꾸려는 시각이라 확정 일정이 아니다).
쓰는 파일은 wsformat 스키마(Job·Company·Application)로 검증한 뒤 쓴다.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from common.frontmatter import dump_frontmatter
from rules.checks import find_company, read_event
from rules.workspace import body_hash
from wsformat.load import read_frontmatter
from wsformat.schema import Application, Company, InboxEvent, Job

STAGES = ["document", "test", "interview1", "interview2", "final", "offer"]
SLUG_OK = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _iso(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _slug(facts: dict, ev: InboxEvent, event_id: str, workspace: Path) -> tuple[str, bool]:
    """(회사 slug, 이미 있는 폴더인지). intake가 찾은 slug → 이름으로 찾은 폴더 → 새 폴더 co-<event-id>."""
    slug = facts.get("company_slug") or ""
    if slug and (workspace / "companies" / slug / "company.md").is_file():
        return slug, True
    found = find_company(facts.get("company_name") or ev.company, workspace)
    if found is not None:
        return found.slug, True
    return (slug if SLUG_OK.match(slug) else f"co-{event_id}"), False


def register_job(event_id: str, ev: InboxEvent, body: str, source_hash: str, facts: dict,
                 *, workspace: Path) -> Path | None:
    """새 공고를 jobs/<event-id>.md로 쓴다. 이미 있는 공고(job_id가 있음)면 쓰지 않고 None.
    Gmail로 온 공고(kind: mail)도 intake가 공고(kind=job)라고 정리했으면 등록한다."""
    if (ev.kind != "job" and facts.get("kind") != "job") or facts.get("job_id"):
        return None
    slug, exists = _slug(facts, ev, event_id, workspace)
    folder = workspace / "companies" / slug
    if not exists:
        company = Company(name=facts.get("company_name") or ev.company or slug,
                          type=facts.get("company_type") or "unknown")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "company.md").write_text(
            dump_frontmatter(company.model_dump(mode="json")) + f"\n\n# {company.name}\n", encoding="utf-8")
    job = Job(
        title=ev.title or ev.subject or facts.get("summary") or event_id,
        role=facts.get("role") or "",
        posted=ev.received,
        deadline=_iso(facts.get("deadline")),
        process_weeks=facts.get("process_weeks"),
        status="open",
        source=f"inbox/{event_id}.md",
        source_hash=source_hash[:12],
    )
    path = folder / "jobs" / f"{event_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_frontmatter(job.model_dump(mode="json")) + "\n\n" + body.lstrip("\n"), encoding="utf-8")
    return path


def _stage_from(facts: dict) -> tuple[str | None, date | None]:
    """메일에 나온 날짜들 중 가장 이른 전형 일정의 단계와 날짜.
    단계는 intake가 원문을 읽고 정한 dates[].stage만 쓴다 (단어 목록으로 추측하지 않음, CPA-124)."""
    best: tuple[str | None, date | None] = (None, None)
    for d in facts.get("dates") or []:
        when = _iso(d.get("date"))
        stage = d.get("stage") if d.get("stage") in STAGES else None
        if stage and when and (best[1] is None or when < best[1]):
            best = (stage, when)
    return best


def update_application(event_id: str, facts: dict, decision: dict | None, today: date,
                       *, workspace: Path) -> Path | None:
    """진행 중인 지원의 전형 메일이면 applications/<job-id>.md를 갱신한다. 바꾼 파일 경로, 안 바꾸면 None."""
    kind = facts.get("kind")
    decision = decision or {}
    if (kind not in ("mail_pass", "mail_schedule", "mail_reject") or decision.get("decision") == "DEFER"
            or decision.get("rule") == "NO_CHANGE" or facts.get("suspicious_lines")):
        return None
    slug, job_id = facts.get("company_slug") or "", facts.get("job_id") or ""
    path = workspace / "companies" / slug / "applications" / f"{job_id}.md"
    if not (slug and job_id and path.is_file()):
        return None
    meta, body = read_frontmatter(path)
    app = Application(**meta)
    if app.result != "in_progress":
        return None

    if kind == "mail_reject":
        app.result, note = "rejected", "불합격 안내"
    elif kind == "mail_pass" and facts.get("offer") is True:   # intake가 원문으로 판단한 최종 합격 여부
        app.stage, app.result, note = "offer", "offer", "최종 합격 안내"   # CPA-124: 날짜가 없어도 기록
    else:
        stage, when = _stage_from(facts)
        if stage is None or when is None:
            if kind != "mail_pass":
                return None
            note = "합격 안내 (다음 일정 미정)"   # CPA-124: 날짜 없는 합격 메일도 진행 기록에 남긴다(단계는 그대로)
        else:
            if STAGES.index(stage) > STAGES.index(app.stage):
                app.stage = stage
            if decision.get("rule") == "SCHEDULE_CONFLICT":
                note = f"{when.isoformat()} 일정 조율 요청"
            else:
                app.next_step_at = when
                note = f"{when.isoformat()} 일정 안내"
    app.updated = today
    summary = (facts.get("summary") or note).replace("|", "/").replace("\n", " ")
    row = f"| {today.isoformat()} | {app.stage} | {summary} ({event_id}) |"
    text = body.strip("\n") + "\n" + row + "\n"
    path.write_text(dump_frontmatter(app.model_dump(mode="json")) + "\n\n" + text, encoding="utf-8")
    return path


def after_decision(event_id: str, facts: dict, decision: dict | None, today: date, *, workspace: Path) -> list[Path]:
    """화면(실제 모드)이 판단을 끝낸 뒤, 재생(replay._run·archive_event)과 같은 기록을 남긴다 (안내서 H1).
    진행 중 지원의 단계·결과 갱신(update_application), ACT 새 공고 등록(register_job). 바꾼 파일 목록을 돌려준다.
    inbox 파일은 옮기지 않는다(화면이 inbox 에서 제목을 읽음). 같은 원문 재판단은 사전 차단으로 끝나 다시 불리지 않는다."""
    out = []
    updated = update_application(event_id, facts, decision, today, workspace=workspace)
    if updated:
        out.append(updated)
    if (decision or {}).get("decision") == "ACT":
        rel = f"inbox/{event_id}.md"
        if (workspace / rel).is_file():
            ev, body, _ = read_event(rel, workspace)
            job = register_job(event_id, ev, body, body_hash(body), facts, workspace=workspace)
            if job:
                out.append(job)
    return out


# ---------- 지원 기록 (CPA-125) ----------

APPLICATION_HEADER = "# 진행 기록\n\n| 날짜 | 단계 | 내용 |\n| --- | --- | --- |\n"


def create_application(slug: str, job_id: str, today: date, note: str, *, workspace: Path) -> Path:
    """applications/<job-id>.md를 서류 단계·진행 중으로 새로 쓴다. 승인된 지원 제출(executor)과 화면의 "지원 완료로 기록"이 같이 쓴다.
    같은 공고에 진행 중인 지원이 있으면 ValueError (호출한 쪽이 거부 사유로 바꾼다)."""
    path = workspace / "companies" / slug / "applications" / f"{job_id}.md"
    if path.exists():
        meta, _ = read_frontmatter(path)
        if Application(**meta).result == "in_progress":
            raise ValueError(f"이미 지원해 진행 중인 공고입니다: /{path.relative_to(workspace).as_posix()}")
    app = Application(stage="document", result="in_progress", applied=today, updated=today)
    path.parent.mkdir(parents=True, exist_ok=True)
    note = note.replace("|", "/").replace("\n", " ")
    path.write_text(dump_frontmatter(app.model_dump(mode="json")) + "\n\n" + APPLICATION_HEADER
                    + f"| {today.isoformat()} | document | {note} |\n", encoding="utf-8")
    return path


def unapplied_jobs(*, workspace: Path) -> list[dict]:
    """지원 기록이 아직 없는 열린 공고 (화면의 "지원할 공고" 목록). 마감이 이른 순, 상시 채용은 뒤."""
    out = []
    for jp in sorted((workspace / "companies").glob("*/jobs/*.md")):
        slug, job_id = jp.parent.parent.name, jp.stem
        if (jp.parent.parent / "applications" / f"{job_id}.md").exists():
            continue
        try:
            job = Job(**read_frontmatter(jp)[0])
        except Exception:  # noqa: BLE001 — 형식이 깨진 공고는 목록에서 뺀다(wsformat.check가 따로 알린다)
            continue
        if job.status == "closed":
            continue
        out.append({"slug": slug, "job_id": job_id, "title": job.title, "deadline": job.deadline})
    return sorted(out, key=lambda j: (j["deadline"] is None, j["deadline"] or date.max, j["slug"], j["job_id"]))
