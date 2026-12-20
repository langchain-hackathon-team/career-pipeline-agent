from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from agent.resume_editor import STYLES, archive, documents, evidence, suggest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = "## 프로젝트\n### 공동 작업 (팀)\n- Redis 적용 (요청 500건 중 중복 0건)"


def test_source_only_and_decisions():
    rows = evidence(SAMPLE, "Redis Python")
    row = rows[0]
    assert row.tags == ("Redis",)
    assert suggest(row, STYLES[1], row.tags)[0].startswith("요청 500건")
    assert suggest(row, STYLES[3], row.tags)[0].startswith("[Redis]")
    assert suggest(row, STYLES[2], row.tags)[0] == "Redis 적용 · 요청 500건 중 중복 0건"
    for value in ["", "Redis 500건 중 5건", "Redis 500명 중 0건"]:
        with pytest.raises(ValueError):
            documents(rows, row.tags, STYLES[1], {3: ("직접 수정", value)})
    with pytest.raises(ValueError):
        documents(rows, ["Python"], STYLES[1], {})
    files = documents(rows, row.tags, STYLES[1], {3: ("원문 유지", "")})
    assert row.text in files["resume-rewrite.md"] and "공동 작업 (팀)" in files["resume-rewrite.md"]
    with ZipFile(BytesIO(archive(files, "demo-e01"))) as z:
        assert len(z.namelist()) == 3
        assert "3행" in z.read("drafts/demo-e01/revision-report.md").decode()


def test_demo_editor(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    monkeypatch.syspath_prepend(str(ROOT / "app"))
    at = AppTest.from_string("""
from backend import DemoBackend
from resume_panel import resume_panel
be = DemoBackend()
be.arrive("demo-e01")
resume_panel(be, "demo-e01")
""", default_timeout=30).run()
    at.checkbox(key="resume-demo-demo-e01").check().run()
    assert not at.exception and at.multiselect[0].value
    next(b for b in at.selectbox if b.label == "문체").select("기술 중심").run()
    assert "preferred-style-demo" not in at.session_state
    next(b for b in at.button if b.label == "다음 공고에도 이 문체 사용").click().run()
    assert not at.exception and at.session_state["preferred-style-demo"] == "기술 중심"
    assert at.get("download_button")


def test_multiword_skill_and_number_order():
    rows = evidence("## 기술 스택\n- GitHub Actions\n## 경력\n- GitHub Actions 적용 5초 → 2초", "GitHub Actions")
    assert rows[0].tags == ("GitHub Actions",)
    with pytest.raises(ValueError):
        documents(rows, rows[0].tags, STYLES[0], {4: ("직접 수정", "GitHub Actions 적용 2초 → 5초")})
    files = documents(rows, rows[0].tags, STYLES[0], {4: ("직접 수정", "GitHub Actions 적용 시간 5초 → 2초")})
    assert "확인 필요" in files["revision-report.md"]


def test_standalone_resume(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    from streamlit.testing.v1 import AppTest
    monkeypatch.syspath_prepend(str(ROOT / "app"))
    at = AppTest.from_string("""
from backend import DemoBackend, subject_of
from resume_panel import resume_workspace
resume_workspace(DemoBackend(), set(), subject_of)
""", default_timeout=30).run()
    assert not at.exception and at.multiselect[0].value
    assert not any(b.label.startswith("AI로") for b in at.button)
    assert at.get("download_button")
    next(r for r in at.radio if r.label == "반영 방법").set_value("직접 수정").run()
    assert at.text_area and not at.exception


def test_submission_ui_without_resume_editor():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app/streamlit_app.py"), default_timeout=30).run()
    assert not at.exception
    assert [b.label for b in at.button] == ["데모로 시작하기", "판단 기록 보기"]
    at.button[0].click().run()
    next(b for b in at.button if b.label == "남은 메일 전부 도착").click().run()
    assert not at.exception and any(t.label == "받은 메일" for t in at.tabs)
    assert not any("이력서 작성" in r.options for r in at.radio)
    assert not any(c.label == "이력서 다듬기" for c in at.checkbox)
