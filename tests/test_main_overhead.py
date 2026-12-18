"""CPA-92: the main agent's fixed per-call overhead (tool specs, memory guidelines, skills list) is removed by code.

Uses fake models only (no API calls). The first main request is captured from what the model receives:
the system message and the bound tool specs. `python -m pytest tests/test_main_overhead.py -s` prints the
before/after size used in plans/CPA-92.md.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from deepagents.middleware.memory import MemoryMiddleware
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

import agent.build as build
from agent import guard
from agent.guard import MAIN_HIDDEN_TOOLS, ToolFilter
from agent.subagents import build_subagents

WORKSPACE = Path(__file__).resolve().parents[1] / "workspace"


class Recorder(GenericFakeChatModel):
    """Returns scripted messages and records each request's bound tools and system message."""

    tools: list = []
    systems: list = []

    def bind_tools(self, tools, **kwargs):
        self.tools.append([convert_to_openai_tool(t) for t in tools])
        return self

    def _generate(self, messages, *args, **kwargs):
        self.systems.append(next((m.text for m in messages if isinstance(m, SystemMessage)), ""))
        return super()._generate(messages, *args, **kwargs)


def recorder(*messages) -> Recorder:
    return Recorder(messages=iter(messages), tools=[], systems=[])


def call(name, args, id_):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": id_}])


def names(specs) -> set[str]:
    return {s["function"]["name"] for s in specs}


def est_tokens(text: str) -> int:
    """Rough estimate used in the plan: Korean ~1.3 chars/token, everything else ~4 chars/token."""
    ko = len(re.findall(r"[\uac00-\ud7a3]", text))
    return round(ko / 1.3 + (len(text) - ko) / 4)


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "workspace"
    shutil.copytree(WORKSPACE, root)
    return root


def _legacy(monkeypatch):
    """Rebuild the pre-CPA-92 main agent: default memory template, no tool filter, main skills on."""
    original = build.create_deep_agent

    def legacy(**kw):
        kw["middleware"] = [m for m in kw["middleware"] if not isinstance(m, (ToolFilter, MemoryMiddleware))]
        kw["skills"] = ["/skills/"]
        return original(**kw)

    monkeypatch.setattr(build, "create_deep_agent", legacy)


def first_request(ws, *, legacy=False, monkeypatch=None) -> tuple[str, list]:
    if legacy:
        _legacy(monkeypatch)
    model = recorder(AIMessage(content="끝"))
    agent = build.build_agent(model=model, workspace=ws)
    agent.invoke({"messages": [{"role": "user", "content": "새 이벤트: /inbox/e01.md"}]},
                 {"configurable": {"thread_id": "m"}})
    if legacy:
        monkeypatch.undo()
    return model.systems[0], model.tools[0]


def size(system: str, tools: list) -> dict:
    spec = json.dumps(tools, ensure_ascii=False)
    return {"system_chars": len(system), "tool_chars": len(spec), "chars": len(system) + len(spec),
            "est_tokens": est_tokens(system) + est_tokens(spec)}


def test_main_tools_exclude_hidden_file_tools(ws):
    _, tools = first_request(ws)
    bound = names(tools)
    assert not bound & MAIN_HIDDEN_TOOLS
    assert {"ls", "read_file", "task", "write_todos", "already_rejected", *build.APPROVAL_TOOLS} <= bound


def test_main_system_prompt_has_memory_but_no_guidelines_or_skills(ws):
    system, _ = first_request(ws)
    assert system.count("<agent_memory>") == 1
    assert "파이프라인 비서" in system  # AGENTS.md is still loaded every call
    assert "<memory_guidelines>" not in system
    assert "Skills System" not in system and "/skills/" not in system


def test_main_first_request_shrinks(ws, monkeypatch):
    before = size(*first_request(ws, legacy=True, monkeypatch=monkeypatch))
    after = size(*first_request(ws))
    print(f"\nCPA-92 main first request before={before} after={after}")
    # memory guidelines (~5.1k) + skills list (~2.5k) + five tool specs (~6.6k chars)
    assert before["chars"] - after["chars"] > 12_000


def test_hidden_tool_call_is_rejected(ws):
    model = recorder(call("grep", {"pattern": "x"}, "g1"), AIMessage(content="끝"))
    out = build.build_agent(model=model, tools=[], subagents=[], workspace=ws).invoke(
        {"messages": [{"role": "user", "content": "찾아 봐"}]}, {"configurable": {"thread_id": "g"}})
    msg = next(m for m in out["messages"] if isinstance(m, ToolMessage))
    assert msg.status == "error" and "task" in msg.content


def test_subagents_keep_their_tools_and_skills(ws, monkeypatch):
    """The writer still gets write_file and its own skills, and its draft lands in /drafts/."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(guard, "refusal", lambda *_: None)  # skip the gatekeeper ordering rule here
    draft = {"status": "OK", "reason": "", "evidence": [], "draft_paths": ["/drafts/e01/cover.md"], "mapping": []}
    writer = recorder(call("write_file", {"file_path": "/drafts/e01/cover.md", "content": "초안"}, "w1"),
                      call("DraftReport", draft, "w2"))
    specs = build_subagents(ws)
    for s in specs:
        if s["name"] == "writer":
            s["model"] = writer
            if isinstance(s.get("response_format"), ProviderStrategy):
                s["response_format"] = s["response_format"].schema
    main = recorder(call("task", {"subagent_type": "writer", "description": "e01 초안"}, "m1"), AIMessage(content="끝"))
    build.build_agent(model=main, subagents=specs, workspace=ws).invoke(
        {"messages": [{"role": "user", "content": "e01"}]}, {"configurable": {"thread_id": "w"}})

    assert (ws / "drafts" / "e01" / "cover.md").read_text(encoding="utf-8") == "초안"
    assert {"write_file", "edit_file", "read_file"} <= names(writer.tools[0])
    assert "/skills/interview-prep/" in writer.systems[0]
    assert not names(main.tools[0]) & MAIN_HIDDEN_TOOLS


# ---- CPA-93: subagents get only the file tools they use ----

def _subagent_first_request(ws, name, monkeypatch, *, legacy=False):
    """Capture `name` subagent's first request (bound tools, system message) through a main `task` call."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(guard, "refusal", lambda *_: None)
    sub = recorder(AIMessage(content="끝"))
    specs = build_subagents(ws)
    for s in specs:
        if s["name"] == name:
            s["model"] = sub
            if isinstance(s.get("response_format"), ProviderStrategy):
                s["response_format"] = s["response_format"].schema
            if legacy:
                s["middleware"] = [m for m in s["middleware"] if not isinstance(m, ToolFilter)]
    main = recorder(call("task", {"subagent_type": name, "description": "x"}, "m1"), AIMessage(content="끝"))
    build.build_agent(model=main, subagents=specs, workspace=ws).invoke(
        {"messages": [{"role": "user", "content": "e"}]}, {"configurable": {"thread_id": name}})
    return sub.systems[0], sub.tools[0]


FILE_TOOLS = {"ls", "read_file", "write_file", "edit_file", "delete", "glob", "grep"}
SUBAGENT_FILE_TOOLS = {
    "intake": {"ls", "read_file"},
    "gatekeeper": set(),
    "jd-analyst": {"ls", "read_file"},
    "strategist": {"ls", "read_file"},
    "writer": {"ls", "read_file", "write_file", "edit_file"},
}


@pytest.mark.parametrize("name", sorted(SUBAGENT_FILE_TOOLS))
def test_subagent_gets_only_file_tools_it_uses(ws, monkeypatch, name):
    system, tools = _subagent_first_request(ws, name, monkeypatch)
    before = size(*_subagent_first_request(ws, name, monkeypatch, legacy=True))
    after = size(system, tools)
    print(f"\nCPA-93 {name} first request before={before} after={after}")
    assert names(tools) & FILE_TOOLS == SUBAGENT_FILE_TOOLS[name]
    assert after["chars"] < before["chars"]


def test_subagent_hidden_tool_call_is_rejected(ws, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(guard, "refusal", lambda *_: None)
    facts = recorder(call("grep", {"pattern": "x"}, "g1"), AIMessage(content="끝"))
    specs = build_subagents(ws)
    for s in specs:
        if s["name"] == "intake":
            s["model"] = facts
            s["response_format"] = None
    main = recorder(call("task", {"subagent_type": "intake", "description": "x"}, "m1"), AIMessage(content="끝"))
    build.build_agent(model=main, subagents=specs, workspace=ws).invoke(
        {"messages": [{"role": "user", "content": "e"}]}, {"configurable": {"thread_id": "i"}})
    # the second intake request carries the rejection as the grep tool result
    assert len(facts.systems) == 2
