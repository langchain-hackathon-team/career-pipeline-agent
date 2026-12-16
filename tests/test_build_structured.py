"""메인 에이전트 최종 Decision 구조화 출력 (CPA-6 후속). Claude 모델은 ProviderStrategy를 쓴다."""
from __future__ import annotations

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

from agent.build import build_agent


def _workspace(tmp_path):
    (tmp_path / "AGENTS.md").write_text("너는 취업 준비생의 구직 파이프라인 비서다.\n", encoding="utf-8")
    (tmp_path / "skills").mkdir()
    return tmp_path


def _fake():
    return GenericFakeChatModel(messages=iter([]))


def _captured(monkeypatch, **kw):
    import agent.build as b

    seen = {}
    monkeypatch.setattr(b, "create_deep_agent", lambda **a: seen.update(a) or "agent")
    build_agent(tools=[], subagents=[], **kw)
    return seen


@pytest.mark.parametrize("model", ["anthropic:claude-sonnet-5-5", "anthropic:claude-opus-5-5"])
def test_claude_gets_provider_strategy(monkeypatch, tmp_path, model):
    from langchain.agents.structured_output import ProviderStrategy
    from rules.schemas import Decision

    seen = _captured(monkeypatch, model=model, workspace=_workspace(tmp_path), response_format=Decision)
    assert isinstance(seen["response_format"], ProviderStrategy)
    assert seen["response_format"].schema is Decision
    assert seen["model"] == model


def test_env_model_is_used_for_strategy(monkeypatch, tmp_path):
    from langchain.agents.structured_output import ProviderStrategy
    from rules.schemas import Decision

    monkeypatch.setenv("AGENT_MODEL", "anthropic:claude-haiku-5-5")
    seen = _captured(monkeypatch, workspace=_workspace(tmp_path), response_format=Decision)
    assert seen["model"] == "anthropic:claude-haiku-5-5"
    assert isinstance(seen["response_format"], ProviderStrategy)


def test_fake_model_keeps_plain_schema_and_explicit_strategy_passes(monkeypatch, tmp_path):
    from langchain.agents.structured_output import ToolStrategy
    from rules.schemas import Decision

    fake = _fake()
    ws = _workspace(tmp_path)
    assert _captured(monkeypatch, model=fake, workspace=ws, response_format=Decision)["response_format"] is Decision
    explicit = ToolStrategy(Decision)
    assert _captured(monkeypatch, model=fake, workspace=ws, response_format=explicit)["response_format"] is explicit


def test_claude_decision_agent_builds_without_api_key(monkeypatch, tmp_path):
    from rules.schemas import Decision

    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")  # 조립만 확인 (모델 호출 없음)
    agent = build_agent(model="anthropic:claude-sonnet-5-5", workspace=_workspace(tmp_path), response_format=Decision)
    assert agent is not None
