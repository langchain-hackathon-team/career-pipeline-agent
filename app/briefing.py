"""오늘의 브리핑에 보여 줄 값 (CPA-132). workspace 파일과 규칙(rules)의 결과를 모으기만 하고 새로 판단하지 않는다."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from agent.records import unapplied_jobs
from rules.checks import check_cooldown, check_timeline, same_role, week_load
from wsformat.load import load_companies, load_goal, read_frontmatter
from wsformat.schema import CalendarWeek

WEEKDAY = "월화수목금토일"
STAGE_LABEL = {"document": "서류", "test": "테스트", "interview1": "1차 면접", "interview2": "2차 면접",
               "final": "최종", "offer": "합격"}


def day_label(d: date) -> str:
    return f"{d.month}/{d.day} ({WEEKDAY[d.weekday()]})"


def d_day(d: date, today: date) -> str:
    n = (d - today).days
    return "D-day" if n == 0 else f"D-{n}" if n > 0 else f"D+{-n}"


def goal_strip(ws: Path, today: date) -> dict:
    goal = load_goal(ws)
    load, cap = week_load(today, workspace=ws)
    stages: dict[str, int] = {}
    companies = set()
    for c in load_companies(ws).values():
        for a in c.applications.values():
            if a.result == "in_progress":
                companies.add(c.slug)
                stages[STAGE_LABEL[a.stage]] = stages.get(STAGE_LABEL[a.stage], 0) + 1
    order = list(STAGE_LABEL.values())
    return {"deadline": goal.job_search_deadline, "role": goal.target_role, "load": load, "cap": cap,
            "in_progress": len(companies),
            "stages": " · ".join(f"{k} {stages[k]}" for k in sorted(stages, key=order.index))}


def good_jobs(ws: Path, today: date) -> list[dict]:
    """아직 지원하지 않은 공고 중 직무가 맞고 마감·쿨다운 규칙을 통과한 것. 마감이 이른 순."""
    goal = load_goal(ws)
    companies = load_companies(ws)
    out = []
    for j in unapplied_jobs(workspace=ws):
        c = companies[j["slug"]]
        ref = f'{j["slug"]}/{j["job_id"]}'
        if not any(same_role(c.jobs[j["job_id"]].role, r) for r in [goal.target_role, *goal.adjacent_roles]):
            continue
        if (check_timeline(ref, today.isoformat(), workspace=ws).blocked
                or check_cooldown(j["slug"], today.isoformat(), job_id=ref, workspace=ws).blocked):
            continue
        out.append({**j, "company": c.company.name, "role": c.jobs[j["job_id"]].role})
    return out


def _item(d, title: str, start=None, end=None, note: str = "", kind: str = "") -> dict:
    return {"date": d, "title": title, "start": start or "", "end": end or "", "note": note, "kind": kind}


def schedule(ws: Path, today: date, log: list[dict], pending: list[dict], jobs: list[dict]) -> list[dict]:
    """오늘 이후 일정: 캘린더 파일 + 승인한 일정(데모는 파일에 쓰지 않아 기록에서) + 승인 대기 일정 + 공고 마감."""
    items = []
    for p in sorted((ws / "calendar").glob("*.md")):
        items += [_item(i.date, i.title, i.start, i.end, kind=i.kind) for i in CalendarWeek(**read_frontmatter(p)[0]).items]

    def action(args: dict, note: str) -> None:
        try:
            d = date.fromisoformat(str(args.get("date")))
        except ValueError:
            return
        items.append(_item(d, args.get("title") or "일정", args.get("start"), args.get("end"), note, args.get("kind") or ""))
    for r in log:
        if r.get("kind") == "approval" and r.get("action") == "add_calendar_event" and r.get("result") == "executed":
            action(r.get("args") or {}, "")
    for p in pending:
        for a in p["approvals"]:
            if a["name"] == "add_calendar_event":
                action(a.get("args") or {}, "승인하면 등록")
    items += [_item(j["deadline"], f'{j["title"]} 서류 마감', kind="document") for j in jobs if j["deadline"]]
    seen, out = set(), []
    for i in sorted(items, key=lambda x: (x["date"], x["start"])):
        key = (i["date"], i["title"], i["start"])
        if i["date"] >= today and key not in seen:
            seen.add(key)
            out.append(i)
    return out


def todo_items(sched: list[dict], today: date) -> list[dict]:
    """7일 안에 직접 해야 하는 등록된 일정(준비·테스트·서류). 면접은 일정 칸에만 둔다."""
    return [i for i in sched if i["kind"] in ("prep", "test", "document") and not i["note"]
            and i["date"] <= today + timedelta(days=7)]
