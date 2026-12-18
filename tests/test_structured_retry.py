"""CPA-96: 서브에이전트 구조화 출력 파싱이 실패하면 그 모델 호출만 1회 재시도."""
from __future__ import annotations

import json

import pytest
from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy, StructuredOutputValidationError
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from agent.subagents.hooks import StructuredOutputRetry, track_retries


class Report(BaseModel):
    status: str
    summary: str


class ScriptedModel(GenericFakeChatModel):
    calls: int = 0

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, *args, **kwargs):
        self.calls += 1
        return super()._generate(*args, **kwargs)


GOOD = json.dumps({"status": "OK", "summary": "정상"}, ensure_ascii=False)
TRUNCATED = '{"status": "OK", "summa'


def _agent(model, middleware):
    return create_agent(model, tools=[], response_format=ProviderStrategy(Report), middleware=middleware)


def test_truncated_json_then_ok_is_retried_once_and_recorded():
    model = ScriptedModel(messages=iter([AIMessage(content=TRUNCATED), AIMessage(content=GOOD)]))
    with track_retries() as retries:
        out = _agent(model, [StructuredOutputRetry("strategist")]).invoke({"messages": [("user", "분석")]})
    assert out["structured_response"] == Report(status="OK", summary="정상")
    assert model.calls == 2
    assert retries == ["strategist"]


def test_two_failures_raise_so_existing_defer_fallback_applies():
    model = ScriptedModel(messages=iter([AIMessage(content=TRUNCATED), AIMessage(content=TRUNCATED)]))
    with track_retries() as retries, pytest.raises(StructuredOutputValidationError):
        _agent(model, [StructuredOutputRetry("strategist")]).invoke({"messages": [("user", "분석")]})
    assert model.calls == 2          # 재시도는 1회뿐
    assert retries == ["strategist"]


def test_without_middleware_one_bad_output_fails_the_whole_run():
    """재시도가 없던 기존 동작(2차 평가 S3A 3-3)과 비교용."""
    model = ScriptedModel(messages=iter([AIMessage(content=TRUNCATED), AIMessage(content=GOOD)]))
    with pytest.raises(StructuredOutputValidationError):
        _agent(model, []).invoke({"messages": [("user", "분석")]})


def test_good_output_is_not_retried():
    model = ScriptedModel(messages=iter([AIMessage(content=GOOD)]))
    with track_retries() as retries:
        _agent(model, [StructuredOutputRetry("writer")]).invoke({"messages": [("user", "초안")]})
    assert model.calls == 1 and retries == []


def test_structured_subagents_have_retry_first():
    from agent.subagents import build_subagents

    specs = {s["name"]: s for s in build_subagents(None)}
    for name in ("intake", "jd-analyst", "strategist", "writer"):
        mw = specs[name]["middleware"]
        assert isinstance(mw[0], StructuredOutputRetry) and mw[0].agent == name


def test_decision_summary_notes_retry(tmp_path):
    from agent import session

    pend = {"event": "inbox/e.md", "event_id": "e", "thread_id": "t", "history": [], "trace_id": None,
            "retries": ["strategist"]}
    session._log_decision(tmp_path, pend, {"decision": "SILENT", "rule": "USER_REJECTED", "reason": "거절함",
                                           "summary": "이전 거절과 같은 제안", "evidence": []})
    row = json.loads((tmp_path / "logs" / "decisions.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["summary"] == "이전 거절과 같은 제안 (구조화 출력 재시도 strategist 1회)"
    assert "retries" not in row      # 판단 로그 형식은 그대로
