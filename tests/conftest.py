"""침묵 규칙 도구 테스트 공통: 기준일 2026-12-14, 저장소 workspace/ 복사본(CPA_WORKSPACE)에서 실행한다.

헬퍼는 docs/workspace-spec.md 형식(회사 폴더 + YAML frontmatter)으로 파일을 만든다.
"""
import json
import shutil
from pathlib import Path

import pytest
import yaml

from rules.schemas import GateResult
from wsformat.check import check

T = "2026-12-14"
REPO_WS = Path(__file__).resolve().parents[1] / "workspace"


def _md(meta: dict, body: str = "") -> str:
    return "---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False) + "---\n" + body


def write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return rel


def add_company(root, slug, name, type="unknown", cooldown_months=None):
    return write(root, f"companies/{slug}/company.md", _md({"name": name, "type": type, "cooldown_months": cooldown_months}, f"# {name}\n"))


def add_job(root, slug, job_id, *, role, deadline, title=None, process_weeks=None, status="open", source_hash="",
            name=None, type="unknown"):
    """companies/<slug>/jobs/<job-id>.md (+ company.md 가 없으면 만든다)."""
    if not (root / "companies" / slug / "company.md").exists():
        add_company(root, slug, name or slug, type)
    meta = {"title": title or f"{name or slug} {role}", "role": role, "deadline": deadline, "process_weeks": process_weeks,
            "status": status, "source_hash": source_hash}
    return write(root, f"companies/{slug}/jobs/{job_id}.md", _md(meta, "JD 원문\n"))


def add_application(root, slug, job_id, *, stage="document", result="in_progress", applied="2026-12-01", updated="2026-12-01"):
    """같은 이름의 jobs/<job-id>.md 가 있어야 wsformat.check 를 통과한다."""
    meta = {"stage": stage, "result": result, "applied": applied, "updated": updated, "next_step_at": None}
    return write(root, f"companies/{slug}/applications/{job_id}.md", _md(meta, "# 진행 기록\n"))


def inbox_job(root, event_id, company, title, body="JD 원문\n", received=T):
    meta = {"kind": "job", "received": received, "company": company, "title": title}
    return write(root, f"inbox/{event_id}.md", _md(meta, body))


MAIL_BODY = "1차 면접 일정을 회신 부탁드립니다.\n"


def inbox_mail(root, event_id, company="코어웍스", subject="[코어웍스] 서류 합격 안내", body=MAIL_BODY, received=T,
               sender="recruit@core-works.example"):
    meta = {"kind": "mail", "received": received, "company": company, "sender": sender, "subject": subject}
    return write(root, f"inbox/{event_id}.md", _md(meta, body))


def seen(root, h, event="inbox/old.md"):
    with (root / "logs" / "seen.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"hash": h, "event": event}, ensure_ascii=False) + "\n")


def set_goal(root, key, value):
    p = root / "my" / "goal.md"
    lines = [f"{key}: {value}" if l.startswith(f"{key}:") else l for l in p.read_text(encoding="utf-8").splitlines()]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


def set_week(root, week_start, items):
    """calendar/<YYYY>-W<ww>.md. items = [(date, kind, company, title)]."""
    from datetime import date

    y, w, _ = date.fromisoformat(week_start).isocalendar()
    meta = {"week_start": week_start, "items": [{"date": d, "kind": k, "company": c, "title": t} for d, k, c, t in items]}
    return write(root, f"calendar/{y}-W{w:02d}.md", _md(meta, f"# {week_start} 주\n"))


def assert_valid(root):
    assert check(root) == []


def ok_shape(g):
    assert isinstance(g, GateResult)
    assert not g.evidence.startswith("/")
    return g


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    shutil.copytree(REPO_WS, root)
    # 시나리오 E01·E02 의 공고를 기존 공고로도 둔다(check_timeline 의 '<slug>/<job-id>' 입력)
    add_job(root, "stella-lab", "backend", role="백엔드", deadline="2026-12-24", process_weeks=3, name="스텔라랩", type="startup")
    add_job(root, "daehan-group", "backend", role="백엔드", deadline="2027-01-18", name="대한그룹", type="large")
    monkeypatch.setenv("CPA_WORKSPACE", str(root))
    return root


@pytest.fixture(autouse=True)
def _no_real_calendar(monkeypatch):
    """테스트는 실제 구글 캘린더를 절대 부르지 않는다 (CPA-56). 셸에 CALENDAR_SYNC=google이 있어도 끈다."""
    monkeypatch.delenv("CALENDAR_SYNC", raising=False)
