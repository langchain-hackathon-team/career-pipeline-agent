"""브리핑 값 모으기와 워크스페이스 화면 (CPA-132)."""
import shutil
import sys
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import backend as B  # noqa: E402
import briefing  # noqa: E402
import setup_panel  # noqa: E402
from agent.onboarding import Posting, save_setup  # noqa: E402
from wsformat.check import check  # noqa: E402
from wsformat.load import load_goal  # noqa: E402

TODAY = date(2026, 12, 14)
JD = "[가온소프트] 백엔드 개발자 채용\n전형 기간: 4주\n접수 마감: 2026-12-27\n"


def files(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def app(mode="데모", page="워크스페이스"):
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30)
    at.session_state["entered"] = True
    at.session_state["mode"] = mode
    at.session_state["page"] = page
    at.run()
    assert not at.exception
    return at


def click(at, label):
    next(b for b in at.button if b.label == label).click().run()
    assert not at.exception
    return at


def html(at):
    return "\n".join(h.proto.body for h in at.get("html"))


@pytest.fixture
def ws(tmp_path):
    shutil.copytree(ROOT / "workspace", tmp_path / "ws")
    return tmp_path / "ws"


def test_goal_strip_reads_workspace(ws):
    g = briefing.goal_strip(ws, TODAY)
    assert briefing.d_day(g["deadline"], TODAY) == "D-76"
    assert (g["load"], g["cap"], g["in_progress"]) == (1, 3, 3)
    assert g["stages"] == "서류 1 · 1차 면접 1 · 2차 면접 1"


def test_good_jobs_excludes_blocked_and_other_roles(ws):
    posts = [Posting("a", "가온소프트", "백엔드 개발자", date(2026, 12, 27), 4), Posting("b", "나온", "디자이너", None, 4),
             Posting("c", "다온", "백엔드", date(2027, 2, 20), 8), Posting("d", "한빛페이", "백엔드", None, 4),
             Posting("e", "라온", "서버 개발자", date(2026, 12, 20), 4)]
    save_setup(ws, roles=["백엔드 개발자", "서버 개발자"], deadline=date(2027, 2, 28), weekly_capacity=3, postings=posts, today=TODAY)
    # 직무가 다름(나온)·전형이 마감을 넘김(다온)·쿨다운(한빛페이)은 빠지고 마감이 이른 순
    assert [j["company"] for j in briefing.good_jobs(ws, TODAY)] == ["라온", "가온소프트"]


def test_schedule_merges_sources_without_duplicates(ws):
    args = {"date": "2026-12-17", "title": "누리랩 1차 면접"}
    log = [{"kind": "approval", "action": "add_calendar_event", "result": "executed", "args": args},
           {"kind": "approval", "action": "add_calendar_event", "result": "rejected", "args": {"date": "2026-12-18", "title": "거절"}}]
    pend = [{"approvals": [{"name": "add_calendar_event", "args": {"date": "2026-12-18", "title": "대기", "start": "14:00"}}]}]
    got = briefing.schedule(ws, TODAY, log, pend, [])
    assert [(i["title"], i["note"]) for i in got] == [
        ("누리랩 1차 면접 준비", ""), ("누리랩 1차 면접", ""), ("대기", "승인하면 등록")]
    assert [i["title"] for i in briefing.todo_items(got, TODAY)] == ["누리랩 1차 면접 준비"]


def test_briefing_page_shows_goal_schedule_and_links():
    at = app(page="오늘의 브리핑")
    body = html(at)
    assert "D-76" in body and "1 / 3" in body and "누리랩 1차 면접" in body
    click(at, "공고 넣기")
    assert at.session_state["page"] == "워크스페이스"


def test_demo_setup_saves_to_copy_only():
    before = files(ROOT / "workspace")
    at = app()
    at.text_area(key="setup-demo-jd").set_value(JD).run()
    click(at, "목록에 추가")
    assert at.text_area(key="setup-demo-jd").value == ""
    click(at, "분석 시작")
    be = at.session_state["be-데모-2026-12-14"]
    assert not list(be.ws.glob("companies/*/jobs/paste-*.md"))   # 확정하기 전에는 저장하지 않는다
    assert at.text_input(key="setup-demo-post-1-company").value == "가온소프트"
    at.text_input(key="setup-demo-post-1-role").set_value("백엔드 개발자 (신입)").run()
    click(at, "공고 1건 확정하고 저장")
    assert any("1건을 새로 등록" in x.value for x in at.success)
    assert len(list(be.ws.glob("companies/*/jobs/paste-*.md"))) == 1
    click(at, "오늘의 브리핑 보기")
    assert "백엔드 개발자 (신입)" in html(at) and "가온소프트 백엔드 개발자 (신입) 서류 마감" in html(at)
    assert files(ROOT / "workspace") == before
    at.radio(key="page").set_value("워크스페이스").run()
    assert any(b.label == "분석 시작" for b in at.button)   # 저장 완료 화면에 머물지 않는다
    at.radio(key="page").set_value("오늘의 브리핑").run()
    click(at, "처음부터")
    assert "가온소프트" not in html(at)


def test_missing_deadline_blocks_until_confirmed():
    at = app()
    at.text_area(key="setup-demo-jd").set_value("[가온] 서버 개발자 채용\n함께해요").run()
    click(click(at, "목록에 추가"), "분석 시작")
    save = lambda: next(b for b in at.button if b.label.endswith("확정하고 저장"))  # noqa: E731
    assert save().disabled and any("상시 채용" in e.value for e in at.error)
    at.text_input(key="setup-demo-post-1-deadline").set_value("12/27").run()
    assert save().disabled
    at.text_input(key="setup-demo-post-1-deadline").set_value("").run()
    at.checkbox(key="setup-demo-post-1-always").check().run()
    assert not save().disabled


def test_url_is_rejected_and_unadded_text_is_not_dropped():
    at = app()
    at.text_area(key="setup-demo-jd").set_value("https://jobs.example/1").run()
    click(at, "목록에 추가")
    assert any("링크는" in e.value for e in at.error)
    click(at, "분석 시작")
    assert any("남은 글" in e.value for e in at.error)


def test_local_setup_writes_workspace(ws, monkeypatch):
    monkeypatch.setenv("CPA_WORKSPACE", str(ws))
    at = app(mode="실제 에이전트")
    at.number_input(key="setup-local-cap").set_value(5).run()
    click(at, "분석 시작")
    assert load_goal(ws).weekly_capacity == 3
    click(at, "목표 확정하고 저장")
    assert load_goal(ws).weekly_capacity == 5 and check(ws) == []


def test_read_resume_hides_file_name_and_leaves_no_files(monkeypatch):
    import agent.profile_builder as P
    seen = []

    def fake(src, out):
        seen.append(src)
        assert src.read_bytes() == b"x"
        out.parent.mkdir(parents=True)
        out.write_text("이력서", encoding="utf-8")
        (out.parent / "essays.md").write_text("자소서", encoding="utf-8")
    monkeypatch.setattr(P, "ingest_resume", fake)
    assert setup_panel.read_resume("홍길동_이력서.PDF", b"x") == {"resume.md": "이력서", "essays.md": "자소서"}
    assert seen[0].name == "resume.pdf" and not seen[0].exists()


def test_briefing_survives_missing_goal(ws, monkeypatch):
    (ws / "my" / "goal.md").unlink()
    monkeypatch.setenv("CPA_WORKSPACE", str(ws))
    at = app(mode="실제 에이전트", page="오늘의 브리핑")
    assert any("목표·일정을 읽지 못했어요" in w.value for w in at.warning)


def test_demo_backend_has_own_workspace():
    a, b = B.DemoBackend(), B.DemoBackend()
    assert a.ws != b.ws and a.ws != ROOT / "workspace" and (a.ws / "my" / "goal.md").is_file()
