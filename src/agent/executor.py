"""외부 행동 실행기 (CPA-30, plans/CPA-30.md Option B).

에이전트는 send_reply·add_calendar_event·submit_application을 "제안"만 한다(interrupt_on으로 멈춤).
실제 실행은 이 모듈 한 곳에서, 사람이 결정한 뒤 에이전트를 재개하기 **직전에** 한다.

    pend["snapshots"] = snapshot(event_id, approvals, workspace)          # 승인 대기로 멈출 때
    hitl, results = apply(event_id, approvals, hitl, workspace=..., snapshots=pend["snapshots"])  # 재개 직전
    agent.invoke(Command(resume={"decisions": hitl}), cfg)

- approve·edit: 실행 직전 재검증(CPA-40 5·15번) → 통과하면 모의 실행, 실패하면 결정을 reject로 바꿔 재개한다.
  그래서 에이전트의 최종 Decision이 실제 결과와 어긋나지 않는다.
- reject(사람): 실행하지 않고 my/rejections.md에 한 줄 남긴다. 재검증 실패는 거절 기록에 넣지 않는다.
- 준비 블록(add_calendar_event kind=prep, CPA-78)은 카드 한 장씩 rules.schedule.validate_block으로 다시 검사한다.
- 모의 실행: 메일·지원은 outbox/actions.jsonl, 캘린더는 calendar/<YYYY>-W<ww>.md, 지원은 applications/<job-id>.md도 만든다.
  목표 변경(propose_goal_change)은 my/goal.md의 adjacent_roles에 추가한다(기존 값은 유지).
- 구글 캘린더(CPA-56): CALENDAR_SYNC=google이면 add_calendar_event를 구글 캘린더에도 만든다(agent.calendar_sync).
  검증·중복 검사 → 구글 생성 → md 기록 순서. md 기록이 실패하면 구글 일정을 지운다.
  구글 일시 오류(CalendarUnavailable)는 reject로 바꾸지 않고 그대로 올린다 → 재개가 멈추고 승인 대기가 남는다.
- 같은 승인을 다시 실행해도 한 번만 실행된다(outbox의 key로 확인). 일시 오류 뒤 재시도가 안전하다.

규칙 판단(LLM 없음)과 파일 쓰기만 한다. 에이전트는 이 모듈을 부르지 않는다.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from common.frontmatter import dump_frontmatter

from . import calendar_sync
from wsformat.load import FormatError, read_frontmatter
from wsformat.schema import Application, CalendarItem, CalendarWeek, Goal, InboxEvent

ACTIONS = ("send_reply", "add_calendar_event", "submit_application", "propose_goal_change")
REJECTIONS = "my/rejections.md"
OUTBOX = "outbox/actions.jsonl"


FROM_ENV = object()  # apply(calendar=...) 기본값: 환경 변수(CALENDAR_SYNC)로 정함


class Refused(ValueError):
    """재검증 실패. 메시지는 사용자·에이전트가 읽는 문장."""


# ---------- 경로 ----------

def _rel(path: str) -> str:
    """에이전트 경로("/drafts/e07/reply.md")를 workspace 상대 경로로. '..'·절대 경로 탈출은 거부."""
    p = PurePosixPath("/" + str(path or "").lstrip("/"))
    if ".." in p.parts:
        raise Refused(f"허용되지 않는 경로: {path}")
    return str(p)[1:]


def _drafts_dir(event_id: str) -> str:
    return f"drafts/{event_id}"


def _in_drafts(event_id: str, rel: str) -> bool:
    return rel == _drafts_dir(event_id) or rel.startswith(_drafts_dir(event_id) + "/")


def _sha256(ws: Path, rel: str) -> str:
    p = ws / rel
    h = hashlib.sha256()
    files = sorted(f for f in p.rglob("*") if f.is_file()) if p.is_dir() else [p]
    for f in files:
        h.update(str(f.relative_to(ws)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def _draft_target(name: str, args: dict) -> str | None:
    if name == "send_reply":
        return args.get("draft_path")
    if name == "submit_application":
        return args.get("draft_dir")
    return None


# ---------- 공개 함수 ----------

def snapshot(event_id: str, approvals: list[dict], workspace: Path) -> dict[str, str]:
    """승인 카드를 띄우는 시점의 초안 해시. {index: sha256}. 실행 직전 비교에 쓴다."""
    ws = Path(workspace)
    out: dict[str, str] = {}
    for r in approvals:
        target = _draft_target(r.get("name"), r.get("args") or {})
        if not target:
            continue
        try:
            rel = _rel(target)
        except Refused:
            continue
        if (ws / rel).exists():
            out[str(r["index"])] = _sha256(ws, rel)
    return out


def apply(event_id: str, approvals: list[dict], decisions: list[dict], *, workspace: Path,
          snapshots: dict[str, str] | None = None, today: date | None = None,
          calendar: Any = FROM_ENV, slots: dict | None = None) -> tuple[list[dict], list[dict]]:
    """사람의 결정(deepagents HITL 형식)을 받아 실행하고, 에이전트에 넘길 결정을 돌려준다.

    approvals[i] = {"index", "name", "args"} (session._approvals), decisions[i] = {"type": approve|edit|reject, ...}
    반환: (재개에 쓸 decisions, 결과 목록 [{index, name, status: executed|refused|rejected, detail}])
    slots: 승인 대기 때 회신 초안에 넣은 대체 일시 {"slots": [{date,start,end}], "company"} (안내서 M4).
      초안을 고치지 않은 send_reply면 발송 직전에 그사이 바뀐 일정과 다시 대조하고, 겹치면 실행하지 않는다.
    calendar: 구글 캘린더 클라이언트. 기본은 환경 변수로 정하고(꺼져 있으면 None), 테스트는 가짜나 None을 넘긴다.
    구글 일시 오류면 calendar_sync.CalendarUnavailable을 그대로 올린다(재개하지 말고 승인 대기 유지).
    """
    cal_box: list = []

    def cal():
        if not cal_box:
            cal_box.append(calendar_sync.from_env() if calendar is FROM_ENV else calendar)
        return cal_box[0]

    if len(approvals) != len(decisions):
        raise ValueError("approvals와 decisions 개수가 다릅니다")
    ws = Path(workspace)
    today = today or date.today()
    snapshots = snapshots or {}
    out_decisions: list[dict] = []
    results: list[dict] = []
    for req, d in zip(approvals, decisions):
        name, kind = req.get("name"), d.get("type")
        if kind == "reject":
            record_rejection(ws, event_id, name, req.get("args") or {}, d.get("message") or "", today)
            out_decisions.append(d)
            results.append({"index": req["index"], "name": name, "status": "rejected", "detail": d.get("message") or ""})
            continue
        if kind not in ("approve", "edit"):
            raise ValueError(f"알 수 없는 결정: {kind!r}")
        args = (d.get("edited_action") or {}).get("args") if kind == "edit" else req.get("args")
        args = dict(args or {})
        expected = None if kind == "edit" and args != (req.get("args") or {}) else snapshots.get(str(req["index"]))
        try:
            if name == "send_reply" and expected is not None:
                _recheck_slots(ws, slots, today)
            detail = _execute(ws, event_id, name, args, expected, today, cal)
        except (Refused, FormatError, calendar_sync.CalendarRefused) as e:
            msg = f"실행 전 재검증 실패: {e}"
            out_decisions.append({"type": "reject", "message": msg})
            results.append({"index": req["index"], "name": name, "status": "refused", "detail": msg})
            continue
        out_decisions.append(d)
        results.append({"index": req["index"], "name": name, "status": "executed", "detail": detail})
    return out_decisions, results


def _recheck_slots(ws: Path, slots: dict | None, today: date) -> None:
    """회신 초안의 대체 일시를 발송 직전에 다시 검증한다 (안내서 M4). 승인을 기다리는 동안 다른 일정이 들어왔으면 Refused."""
    if not slots or not slots.get("slots"):
        return
    from rules import schedule

    try:
        cand = [schedule.Slot(date.fromisoformat(str(s["date"])), s["start"], s["end"]) for s in slots["slots"]]
        minutes = schedule._minutes(cand[0].start, cand[0].end)
    except (KeyError, TypeError, ValueError) as e:
        raise Refused(f"대체 일시 형식 오류: {e}") from e
    problems = schedule.validate_slots(cand, minutes, today, slots.get("company") or "", workspace=ws)
    if problems:
        raise Refused("대체 일시가 그사이 바뀐 일정과 맞지 않아요. 다시 판단해 주세요: " + "; ".join(problems))


def record_rejection(workspace: Path, event_id: str, name: str, args: dict, reason: str, today: date) -> None:
    """my/rejections.md 표에 한 줄 추가 (docs/workspace-spec.md: 날짜 | 이벤트 | 거절한 행동 | 사유)."""
    p = Path(workspace) / REJECTIONS
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("# 거절 기록\n\n| 날짜 | 이벤트 | 거절한 행동 | 사유 |\n| --- | --- | --- | --- |\n", encoding="utf-8")
    cell = lambda s: str(s).replace("|", "/").replace("\n", " ").strip()  # noqa: E731
    action = f"{name} {json.dumps(args, ensure_ascii=False, sort_keys=True)}"
    text = p.read_text(encoding="utf-8")
    if not text.endswith("\n"):
        text += "\n"
    text += f"| {today.isoformat()} | {cell(event_id)} | {cell(action)} | {cell(reason) or '사유 없음'} |\n"
    p.write_text(text, encoding="utf-8")


def was_rejected(workspace: Path, event_id: str, name: str) -> bool:
    """같은 이벤트의 같은 행동을 사람이 이미 거절했는지."""
    p = Path(workspace) / REJECTIONS
    if not p.exists():
        return False
    for line in p.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[1] == event_id and cells[2].split(" ", 1)[0] == name:
            return True
    return False


# ---------- 실행 ----------

def _event(ws: Path, event_id: str) -> InboxEvent:
    p = ws / "inbox" / f"{event_id}.md"
    if not p.is_file():
        raise Refused(f"이벤트 원문이 없습니다: inbox/{event_id}.md")
    meta, _ = read_frontmatter(p)
    return InboxEvent(**meta)


def _action_key(event_id: str, name: str, args: dict) -> str:
    return hashlib.sha256(json.dumps([event_id, name, args], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _already_done(ws: Path, key: str) -> dict | None:
    p = ws / OUTBOX
    if not p.exists():
        return None
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("key") == key:
            return row
    return None


_current_key: list[str] = []


def _outbox(ws: Path, row: dict) -> None:
    if _current_key:
        row = {"key": _current_key[-1], **row}
    p = ws / OUTBOX
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"), **row}, ensure_ascii=False) + "\n")


def _check_draft(ws: Path, event_id: str, target: Any, expected: str | None, *, is_dir: bool) -> tuple[str, str]:
    if not target:
        raise Refused("초안 경로가 없습니다")
    rel = _rel(target)
    if not _in_drafts(event_id, rel):
        raise Refused(f"이 이벤트의 초안 폴더(/{_drafts_dir(event_id)}/) 밖 경로입니다: {target}")
    p = ws / rel
    if is_dir and not (p.is_dir() and any(f.is_file() for f in p.rglob("*"))):
        raise Refused(f"초안 폴더가 비어 있거나 없습니다: {target}")
    if not is_dir and not p.is_file():
        raise Refused(f"초안 파일이 없습니다: {target}")
    digest = _sha256(ws, rel)
    if expected is not None and digest != expected:
        raise Refused("승인 요청 뒤 초안이 바뀌었습니다. 다시 승인을 받아야 합니다")
    return rel, digest


def _execute(ws: Path, event_id: str, name: str, args: dict, expected: str | None, today: date, cal=lambda: None) -> str:
    if name not in ACTIONS:
        raise Refused(f"실행할 수 없는 도구: {name}")
    if was_rejected(ws, event_id, name):
        raise Refused("같은 이벤트에서 이미 거절된 행동입니다")
    key = _action_key(event_id, name, args)
    if _already_done(ws, key):
        return f"이미 실행한 승인입니다(다시 실행하지 않음): {name}"
    _current_key.append(key)
    try:
        return _dispatch(ws, event_id, name, args, expected, today, cal)
    finally:
        _current_key.pop()


def _dispatch(ws: Path, event_id: str, name: str, args: dict, expected: str | None, today: date, cal) -> str:
    if name == "send_reply":
        return _send_reply(ws, event_id, args, expected)
    if name == "add_calendar_event":
        return _add_calendar_event(ws, event_id, args, cal, today)
    if name == "propose_goal_change":
        return _propose_goal_change(ws, event_id, args)
    return _submit_application(ws, event_id, args, expected, today)


def _send_reply(ws: Path, event_id: str, args: dict, expected: str | None) -> str:
    ev = _event(ws, event_id)
    if ev.kind != "mail" or not ev.sender:
        raise Refused("회신할 메일 이벤트가 아닙니다")
    to = str(args.get("to") or "").strip().lower()
    if to != ev.sender.strip().lower():
        raise Refused(f"받는 사람은 원래 발신자({ev.sender})만 허용합니다: {args.get('to')}")
    rel, digest = _check_draft(ws, event_id, args.get("draft_path"), expected, is_dir=False)
    _outbox(ws, {"event_id": event_id, "action": "send_reply", "to": ev.sender, "draft_path": rel, "sha256": digest,
                 "body": (ws / rel).read_text(encoding="utf-8")})
    return f"모의 발송: {ev.sender} ← /{rel}"


def _week_file(ws: Path, d: date) -> tuple[Path, date]:
    start = d - timedelta(days=d.weekday())
    y, w, _ = d.isocalendar()
    return ws / "calendar" / f"{y}-W{w:02d}.md", start


def _check_prep(ws: Path, item: CalendarItem, old: CalendarItem | None, today: date) -> None:
    """준비 블록 카드 한 장의 실행 전 재검증 (CPA-78). 카드에 뜬 뒤 캘린더가 바뀌었거나 시각이 고쳐졌을 수 있다.

    시각 있음·정시·지난 날짜 아님·쉬는 날 아님·기존 일정과 충돌 0건·그날 준비 합계 ≤ daily_hours.
    이 카드가 교체할 기존 일정(old)은 계산에서 뺀다. 필요 시간 합계는 카드 한 장으로 알 수 없어 보지 않는다.
    """
    from rules import schedule
    from wsformat.load import load_goal

    try:
        goal = load_goal(ws)
        entries = schedule.entries_between(item.date, item.date, ws)
        problems = schedule.validate_block(item.date, item.start, item.end, today, goal, entries,
                                           ignore=[old] if old is not None else [])
    except (OSError, ValueError) as e:
        raise Refused(f"준비 블록을 검사하지 못했습니다: {str(e).splitlines()[0] if str(e) else type(e).__name__}") from e
    if problems:
        raise Refused("준비 블록 재검증 실패: " + "; ".join(problems))


def _one_time(args: dict) -> dict:
    """마감처럼 시각이 하나뿐인 일정을 start=end 로 제안한 경우 end 를 비운다 (CPA-101).
    스키마는 end 생략(그 시각 하나짜리 일정)을 허용하지만 end<=start 는 거절한다. 준비 블록은 길이가 있어야 해서 그대로 둔다."""
    if (args.get("kind") != "prep" and not args.get("end_date") and args.get("start")
            and args.get("end") == args.get("start")):
        return {**args, "end": None}
    return args


def _add_calendar_event(ws: Path, event_id: str, args: dict, cal=lambda: None, today: date | None = None) -> str:
    args = _one_time(args)
    try:
        item = CalendarItem(**{k: args.get(k) for k in ("date", "kind", "company", "title", "start", "end", "end_date")
                               if args.get(k) not in (None, "")})
    except ValueError as e:
        raise Refused(f"일정 형식 오류: {e}") from e
    old = _replaced_item(ws, item, args.get("replaces_date"))      # 일정 교체 (CPA-72 D-5). 없으면 None
    if item.kind == "prep":                                        # 새 준비 카드만 검사 (CPA-78). 기존 일정은 읽기만 한다
        _check_prep(ws, item, old[1] if old else None, today or date.today())
    path, start = _week_file(ws, item.date)
    if path.exists():
        meta, body = read_frontmatter(path)
        week = CalendarWeek(**meta)
    else:
        week, body = CalendarWeek(week_start=start), f"# {start.isoformat()} 주\n"
    for it in week.items:
        if it.date == item.date and it.company == item.company and it.kind == item.kind and (old is None or it != old[1]):
            raise Refused(f"같은 날 같은 회사 일정이 이미 있습니다: {it.date} {it.title}")
    # 여기까지 검증·중복 검사. 이제 실제 캘린더(켜져 있으면) → md 순서로 반영한다
    client = cal()
    google: dict = {}
    if old is not None:
        _remove_item(ws, old, client)
        if old[0] == path:                        # 같은 주 파일이면 지운 뒤 상태로 다시 읽는다
            meta, body = read_frontmatter(path)
            week = CalendarWeek(**meta)
    if client is not None:
        gid = calendar_sync.google_event_id(event_id, item)
        ev = calendar_sync.upsert(client, calendar_sync.to_google_body(item, gid, description=f"취준 비서 승인 일정 (이벤트 {event_id})"))
        google = {"google_event_id": gid, "google_link": ev.get("htmlLink", "")}
    week.items.append(item)
    meta = {"week_start": week.week_start.isoformat(),
            "items": [i.model_dump(mode="json", exclude_none=True) for i in week.items]}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dump_frontmatter(meta) + "\n\n" + body.lstrip("\n"), encoding="utf-8")
    except OSError as e:
        if google:
            client.delete(google["google_event_id"])  # 사본(md)과 실제가 어긋나지 않게 되돌린다
        raise Refused(f"일정 파일 기록 실패: {e}") from e
    replaced = {"replaces": old[1].model_dump(mode="json", exclude_none=True)} if old else {}
    _outbox(ws, {"event_id": event_id, "action": "add_calendar_event", **item.model_dump(mode="json", exclude_none=True),
                 **google, **replaced})
    when = f"{item.date} {item.start}~{item.end}" if item.start else str(item.date)
    where = " + 구글 캘린더" if google else ""
    if old:
        before = f"{old[1].date} {old[1].start}~{old[1].end}" if old[1].start else str(old[1].date)
        return f"일정 변경: {before} → {when} {item.title} → /{path.relative_to(ws)}{where}"
    return f"일정 추가: {when} {item.title} → /{path.relative_to(ws)}{where}"


def _replaced_item(ws: Path, item: CalendarItem, replaces_date) -> tuple[Path, CalendarItem] | None:
    """replaces_date 가 있으면 그날의 같은 회사·같은 종류 일정을 찾는다. 없으면 거부 (승인 직전 재검증)."""
    if replaces_date in (None, ""):
        return None
    try:
        d = date.fromisoformat(str(replaces_date)[:10])
    except ValueError as e:
        raise Refused(f"replaces_date 형식 오류: {replaces_date}") from e
    path, _ = _week_file(ws, d)
    if path.exists():
        for it in CalendarWeek(**read_frontmatter(path)[0]).items:
            if it.date == d and it.company == item.company and it.kind == item.kind:
                return path, it
    raise Refused(f"바꿀 기존 일정이 없습니다: {d} {item.company} {item.kind}")


def _remove_item(ws: Path, old: tuple[Path, CalendarItem], client) -> None:
    """기존 일정을 md 에서 지우고, 구글 사본이 있으면(outbox 기록) 그것도 지운다."""
    path, it = old
    if client is not None:          # 구글 먼저: 일시 오류면 md 를 건드리기 전에 멈춰, 같은 승인을 다시 보낼 수 있게 한다
        key = it.model_dump(mode="json", exclude_none=True)
        for row in reversed(_outbox_rows(ws)):
            if (row.get("action") == "add_calendar_event" and row.get("google_event_id")
                    and all(row.get(k) == v for k, v in key.items())):
                client.delete(row["google_event_id"])
                break
    meta, body = read_frontmatter(path)
    week = CalendarWeek(**meta)
    week.items = [x for x in week.items if x != it]
    path.write_text(dump_frontmatter({"week_start": week.week_start.isoformat(),
                                      "items": [i.model_dump(mode="json", exclude_none=True) for i in week.items]})
                    + "\n\n" + body.lstrip("\n"), encoding="utf-8")


def _outbox_rows(ws: Path) -> list[dict]:
    p = ws / "outbox" / "actions.jsonl"
    if not p.is_file():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def _submit_application(ws: Path, event_id: str, args: dict, expected: str | None, today: date) -> str:
    job_rel = _rel(args.get("job_path") or "")
    parts = PurePosixPath(job_rel).parts
    if len(parts) != 4 or parts[0] != "companies" or parts[2] != "jobs" or not parts[3].endswith(".md"):
        raise Refused(f"공고 경로는 /companies/<slug>/jobs/<job-id>.md 형식이어야 합니다: {args.get('job_path')}")
    if not (ws / job_rel).is_file():
        raise Refused(f"공고 파일이 없습니다: /{job_rel}")
    slug, job_id = parts[1], parts[3][:-3]
    app_path = ws / "companies" / slug / "applications" / f"{job_id}.md"
    if app_path.exists():
        meta, _ = read_frontmatter(app_path)
        if Application(**meta).result == "in_progress":
            raise Refused(f"이미 지원해 진행 중인 공고입니다: /{app_path.relative_to(ws)}")
    rel, digest = _check_draft(ws, event_id, args.get("draft_dir"), expected, is_dir=True)
    app = Application(stage="document", result="in_progress", applied=today, updated=today)
    app_path.parent.mkdir(parents=True, exist_ok=True)
    app_path.write_text(
        dump_frontmatter(app.model_dump(mode="json")) + "\n\n# 진행 기록\n\n| 날짜 | 단계 | 내용 |\n| --- | --- | --- |\n"
        f"| {today.isoformat()} | document | 지원서 제출 (승인, 초안 /{rel}) |\n", encoding="utf-8")
    _outbox(ws, {"event_id": event_id, "action": "submit_application", "job_path": job_rel, "draft_dir": rel, "sha256": digest})
    return f"모의 지원: /{job_rel} (초안 /{rel})"


GOAL_FIELDS = ("adjacent_roles",)


def _propose_goal_change(ws: Path, event_id: str, args: dict) -> str:
    field = str(args.get("field") or "").strip()
    if field not in GOAL_FIELDS:
        raise Refused(f"바꿀 수 있는 목표 항목은 {', '.join(GOAL_FIELDS)}뿐입니다: {field or '(없음)'}")
    value = args.get("value")
    if isinstance(value, str):
        value = [value]
    roles = [str(v).strip() for v in (value or []) if str(v).strip()]
    if not 1 <= len(roles) <= 3:
        raise Refused("추가할 유사 직무는 1~3개여야 합니다")
    path = ws / "my" / "goal.md"
    meta, body = read_frontmatter(path)
    goal = Goal(**meta)
    if goal.target_role in roles:
        raise Refused(f"목표 직무와 같은 값은 추가할 수 없습니다: {goal.target_role}")
    added = [r for r in roles if r not in goal.adjacent_roles]
    if not added:
        raise Refused("이미 목표에 있는 유사 직무입니다")
    meta["adjacent_roles"] = [*goal.adjacent_roles, *added]
    Goal(**meta)  # 형식 확인
    path.write_text(dump_frontmatter(meta) + "\n\n" + body.lstrip("\n"), encoding="utf-8")
    _outbox(ws, {"event_id": event_id, "action": "propose_goal_change", "field": field, "added": added,
                 "reason": str(args.get("reason") or "")})
    return f"목표에 유사 직무 추가: {', '.join(added)} → /my/goal.md"
