from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from streamlit.testing.v1 import AppTest

from agent.resume_ai import RewriteError, read_style, rewrite, save_style, style_path
from agent.resume_editor import STYLES, documents, evidence

ROW = evidence("## 프로젝트\n- Redis 적용으로 5초에서 2초로 단축", "Redis")[0]
GOOD = "Redis 적용으로 5초에서 2초로 단축했습니다."


def test_rewrite_and_export():
    requests = []
    client = SimpleNamespace(invoke=lambda messages: requests.append(messages) or AIMessage(content=GOOD))
    result = rewrite(ROW, STYLES[1], ["Redis", "공고만"], client=client)
    assert len(requests) == 1 and "공고만" not in str(requests)
    for action, expected in [("원문 유지", ROW.text), ("AI 제안 채택", GOOD)]:
        files = documents([ROW], ["Redis"], STYLES[1], {2: (action, "")}, {2: result})
        assert files["resume-rewrite.md"].strip().endswith(expected)
        assert GOOD in files["revision-report.md"]


@pytest.mark.parametrize("answer", ["", "5초에서 1초로 단축", "5건에서 2건으로 감소", "AWS 사용 5초에서 2초로 단축"])
def test_bad_output(answer):
    with pytest.raises(RewriteError):
        rewrite(ROW, STYLES[0], [], client=SimpleNamespace(invoke=lambda _: AIMessage(content=answer)))


def test_pii_blocked_before_call():
    row = evidence("## 프로젝트\n- Redis qa@demo.example", "Redis")[0]
    with pytest.raises(RewriteError):
        rewrite(row, STYLES[0], [], client=object())


def test_persistence(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    save_style("local", STYLES[1])
    assert read_style("demo") is None
    assert style_path("local").read_text() == STYLES[1]
    save_style("local", None)
    assert not style_path("local").exists()


PANEL = """
import streamlit as st
from pathlib import Path
from types import SimpleNamespace
from app import resume_panel as panel
from unittest.mock import patch
be = SimpleNamespace(mode='local', ws=Path.home(), body=lambda eid: 'Redis')
with patch.object(panel, "rewrite", return_value="Redis 적용으로 5초에서 2초로 단축했습니다."):
    panel.resume_panel(be, "job")
"""


def test_new_session_and_ai_ui(monkeypatch, tmp_path):
    # AppTest 임시 스크립트에서도 실행 위치와 무관하게 app 패키지를 찾도록 한다.
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "my").mkdir()
    (tmp_path / "my/resume.md").write_text("## 프로젝트\n- " + ROW.text)

    def opened():
        app = AppTest.from_string(PANEL, default_timeout=15).run()
        assert not app.exception
        app.checkbox(key="resume-local-job").check().run()
        assert not app.exception
        return app

    at = opened()
    at.selectbox[0].select("성과 중심").run()
    assert read_style("local") is None
    at.button[0].click().run()
    at = opened()
    assert at.selectbox[0].value == "성과 중심"
    next(b for b in at.button if b.label.startswith("AI로")).click().run()
    assert at.radio[0].value == "원문 유지"
    at.radio[0].set_value("AI 제안 채택").run()
    assert not at.exception and at.get("download_button")
    next(b for b in at.button if b.label == "저장한 문체 지우기").click().run()
    assert opened().selectbox[0].value == STYLES[0]


def test_model_factory_without_real_request(monkeypatch):
    import langchain.chat_models
    calls = []

    def create(name, **kw):
        calls.append((name, kw))
        return SimpleNamespace(invoke=lambda _: AIMessage(content=GOOD))

    monkeypatch.setattr(langchain.chat_models, "init_chat_model", create)
    monkeypatch.setenv("AGENT_MODEL", "anthropic:test")
    assert rewrite(ROW, STYLES[1], ["Redis"]) == GOOD
    assert calls[0][0] == "anthropic:test" and calls[0][1]["max_retries"] == 0
