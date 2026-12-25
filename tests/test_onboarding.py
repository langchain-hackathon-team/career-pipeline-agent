"""워크스페이스 화면의 공고 읽기·저장 (CPA-132)."""
import shutil
from datetime import date
from pathlib import Path

import pytest

from agent import onboarding as O
from agent.records import unapplied_jobs
from rules.checks import check_capacity, check_duplicate, week_load
from wsformat.check import check
from wsformat.load import load_companies, load_goal, read_frontmatter

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 14)
JD = "[가온소프트] 백엔드 개발자 (신입) 채용\n\n- 전형 기간: 3~4주\n- 접수 마감: 2026-12-27 18:00\n\n---\n자격 요건: Java\n"


@pytest.fixture
def ws(tmp_path):
    shutil.copytree(ROOT / "workspace", tmp_path / "ws")
    return tmp_path / "ws"


def save(ws, *postings, **kw):
    args = {"roles": ["백엔드 개발자", "서버 개발자"], "deadline": date(2027, 2, 28), "weekly_capacity": 4, "today": TODAY}
    return O.save_setup(ws, postings=list(postings), **{**args, **kw})


def test_guess_posting():
    p = O.guess_posting(JD, TODAY)
    assert (p.company, p.role, p.deadline, p.process_weeks) == ("가온소프트", "백엔드 개발자 (신입)", date(2026, 12, 27), 4)


@pytest.mark.parametrize("line,expected", [
    ("지원 기간: 2026.12.20 ~ 2027.01.05", date(2027, 1, 5)),
    ("접수 기간 2026.12.20 ~ 01.05", date(2027, 1, 5)),
    ("서류 마감 12월 27일(일)", date(2026, 12, 27)),
    ("마감: 1월 3일", date(2027, 1, 3)),
    ("상시 채용 (채용 시 마감)", None),
    ("마감: 2026-13-45", None),
    ("서류 마감 후 합격 발표 12월 30일", None),
    ("1차 면접: 2026-12-30", None),
])
def test_guess_deadline(line, expected):
    assert O.guess_posting(f"회사: 가온\n직무: 서버\n{line}", TODAY).deadline == expected


def test_guess_leaves_unknown_blank():
    p = O.guess_posting("함께 일할 동료를 찾습니다", TODAY)
    assert (p.company, p.role, p.deadline, p.process_weeks) == ("", "", None, None)
    assert O.is_url_only("https://jobs.example/1") and not O.is_url_only(JD)


def test_save_setup_writes_valid_workspace(ws):
    out = save(ws, O.guess_posting(JD, TODAY))
    assert check(ws) == []
    goal = load_goal(ws)
    assert (goal.target_role, goal.adjacent_roles, goal.weekly_capacity) == ("백엔드 개발자", ["서버 개발자"], 4)
    assert goal.regions == ["서울", "경기"] and goal.started_at == date(2026, 11, 1)   # 화면에서 묻지 않는 값은 그대로
    meta, body = read_frontmatter(ws / out.jobs[0])
    assert meta["title"] == "가온소프트 백엔드 개발자 (신입)" and "자격 요건: Java" in body
    assert [j["title"] for j in unapplied_jobs(workspace=ws)] == ["가온소프트 백엔드 개발자 (신입)"]


def test_saved_posting_is_recognized_as_duplicate_event(ws):
    save(ws, O.guess_posting(JD, TODAY))
    (ws / "inbox" / "again.md").write_text(
        "---\nkind: job\nreceived: 2026-12-14\ncompany: 가온소프트\ntitle: 백엔드 개발자\n---\n\n" + JD, encoding="utf-8")
    assert check_duplicate("inbox/again.md", workspace=ws).rule == "DUPLICATE"


def test_save_skips_same_source_and_reuses_company(ws):
    p = O.guess_posting(JD, TODAY)
    other = O.Posting(body="다른 공고", company="(주)가온소프트", role="데이터 엔지니어")
    known = O.Posting(body="한빛 새 공고", company="한빛페이", role="서버")
    out = save(ws, p, p, other, known)
    assert len(out.jobs) == 3 and len(out.skipped) == 1
    assert len([c for c in load_companies(ws).values() if "가온" in c.company.name]) == 1
    assert out.jobs[-1].startswith("companies/hanbit-pay/jobs/")
    assert save(ws, p).jobs == []
    assert check(ws) == []


@pytest.mark.parametrize("kw,bad", [
    ({"roles": [" "]}, {}), ({"deadline": TODAY}, {}), ({"weekly_capacity": 0}, {}),
    ({}, {"company": ""}), ({}, {"deadline": date(2026, 12, 1)}), ({"resume_files": {"resume.md": "x"}}, {}),
])
def test_invalid_setup_writes_nothing(ws, kw, bad):
    before = {p: p.read_bytes() for p in ws.rglob("*") if p.is_file()}
    p = O.guess_posting(JD, TODAY)
    for k, v in bad.items():
        setattr(p, k, v)
    with pytest.raises(ValueError):
        save(ws, p, **kw)
    assert {p: p.read_bytes() for p in ws.rglob("*") if p.is_file()} == before


def test_write_failure_rolls_back(ws, monkeypatch):
    goal = (ws / "my" / "goal.md").read_text(encoding="utf-8")
    real = Path.write_text

    def fail(self, *a, **k):
        if "jobs" in self.parts:
            raise OSError("디스크 가득 참")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "write_text", fail)
    with pytest.raises(OSError):
        save(ws, O.guess_posting(JD, TODAY))
    assert (ws / "my" / "goal.md").read_text(encoding="utf-8") == goal and check(ws) == []


def test_new_workspace_without_goal(tmp_path):
    save(tmp_path, O.guess_posting(JD, TODAY), resume_files={"resume.md": "이력서\n", "essays.md": "자소서\n"})
    goal = load_goal(tmp_path)
    assert goal.confidence_target == 0.8 and goal.started_at == TODAY
    assert (tmp_path / "my" / "resume.md").read_text(encoding="utf-8") == "이력서\n"


def test_week_load_matches_check_capacity(ws):
    load, cap = week_load(TODAY, workspace=ws)
    assert f"주 {load}/{cap}" in check_capacity("2026-12-14", workspace=ws).reason
