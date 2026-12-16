"""CPA-6: 에이전트 본체가 workspace 파일을 읽고, 승인 대상 도구 앞에서 멈추는지.

API 키 없이 돌도록 정해진 응답을 내는 가짜 모델을 쓴다.
"""
from __future__ import annotations

import pytest

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.types import Command

from agent.build import build_agent


class ScriptedModel(GenericFakeChatModel):
    """정해진 메시지를 순서대로 돌려주는 모델. 도구 바인딩은 무시한다."""

    def bind_tools(self, tools, **kwargs):
        return self


def _workspace(tmp_path):
    (tmp_path / "AGENTS.md").write_text("너는 취업 준비생의 구직 파이프라인 비서다.\n", encoding="utf-8")
    (tmp_path / "skills").mkdir()
    jobs = tmp_path / "companies" / "gasang-tech" / "jobs"
    jobs.mkdir(parents=True)
    (jobs / "backend.md").write_text(
        "---\ncompany: 가상테크\nrole: 백엔드 신입\n---\nPython, FastAPI 경험자 우대\n",
        encoding="utf-8",
    )
    return tmp_path


def _config(thread: str):
    return {"configurable": {"thread_id": thread}}


def test_reads_jd_from_workspace(tmp_path):
    model = ScriptedModel(messages=iter([
        AIMessage(content="", tool_calls=[
            {"name": "read_file", "args": {"file_path": "/companies/gasang-tech/jobs/backend.md"}, "id": "c1"}
        ]),
        AIMessage(content="가상테크 백엔드 신입: Python, FastAPI 우대"),
    ]))
    agent = build_agent(model=model, tools=[], subagents=[], workspace=_workspace(tmp_path))

    result = agent.invoke({"messages": [{"role": "user", "content": "companies/gasang-tech/jobs/backend.md 요약"}]}, _config("t1"))

    tool_outputs = [m.content for m in result["messages"] if m.type == "tool"]
    assert any("FastAPI" in str(c) for c in tool_outputs)
    assert "가상테크" in result["messages"][-1].content


@tool
def send_reply(to: str, body: str) -> str:
    """전형 메일에 회신한다."""
    SENT.append((to, body))
    return "sent"


SENT: list = []


def _reply_model():
    return ScriptedModel(messages=iter([
        AIMessage(content="", tool_calls=[
            {"name": "send_reply", "args": {"to": "hr@example.com", "body": "참석하겠습니다"}, "id": "c1"}
        ]),
        AIMessage(content="끝"),
    ]))


def test_approval_tool_pauses_and_reject_does_not_send(tmp_path):
    SENT.clear()
    agent = build_agent(model=_reply_model(), tools=[send_reply], subagents=[], workspace=_workspace(tmp_path))
    config = _config("t2")

    result = agent.invoke({"messages": [{"role": "user", "content": "회신해 줘"}]}, config)
    assert result.get("__interrupt__"), "승인 대상 도구는 실행 전에 멈춰야 한다"
    assert SENT == []

    agent.invoke(Command(resume={"decisions": [{"type": "reject", "message": "보내지 마"}]}), config)
    assert SENT == []


def test_approve_sends(tmp_path):
    SENT.clear()
    agent = build_agent(model=_reply_model(), tools=[send_reply], subagents=[], workspace=_workspace(tmp_path))
    config = _config("t3")

    agent.invoke({"messages": [{"role": "user", "content": "회신해 줘"}]}, config)
    agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), config)
    assert SENT == [("hr@example.com", "참석하겠습니다")]


def test_default_subagents_come_from_cpa47(tmp_path):
    from agent.subagents import SUBAGENTS

    agent = build_agent(model=ScriptedModel(messages=iter([])), tools=[], workspace=_workspace(tmp_path))

    assert agent is not None
    assert [s["name"] for s in SUBAGENTS] == ["intake", "gatekeeper", "jd-analyst", "strategist", "writer"]


# ---------- CPA-30 안전장치 ----------

def test_general_purpose_subagent_is_blocked(monkeypatch, tmp_path):
    import agent.build as b

    seen = {}
    monkeypatch.setattr(b, "create_deep_agent", lambda **kw: seen.update(kw) or "agent")
    build_agent(model=ScriptedModel(messages=iter([])), workspace=_workspace(tmp_path))

    gp = [s for s in seen["subagents"] if s["name"] == "general-purpose"]
    assert len(gp) == 1 and gp[0]["tools"] == []
    assert "/my/rejections.md" in seen["memory"]
    assert {t.name for t in seen["tools"]} == {"send_reply", "add_calendar_event", "submit_application", "propose_goal_change"}
    assert set(seen["interrupt_on"]) == {"send_reply", "add_calendar_event", "submit_application", "propose_goal_change"}


@pytest.mark.parametrize("path, allowed", [("/drafts/e07/reply.md", True), ("/outbox/actions.jsonl", False),
                                           ("/my/rejections.md", False), ("/calendar/2026-W51.md", False)])
def test_main_agent_writes_only_drafts(tmp_path, path, allowed):
    model = ScriptedModel(messages=iter([
        AIMessage(content="", tool_calls=[{"name": "write_file", "args": {"file_path": path, "content": "x"}, "id": "w1"}]),
        AIMessage(content="끝"),
    ]))
    ws = _workspace(tmp_path)
    agent = build_agent(model=model, tools=[], subagents=[], workspace=ws)
    agent.invoke({"messages": [{"role": "user", "content": "써 봐"}]}, _config("w"))
    assert (ws / path.lstrip("/")).exists() is allowed


def test_approve_flow_executes_through_executor(tmp_path):
    """승인 대기 → executor.apply(재검증·모의 실행) → 재개. 도구 본체는 실행하지 않는다."""
    from agent import executor
    from agent.tools import TOOLS

    ws = _workspace(tmp_path)
    (ws / "inbox").mkdir()
    (ws / "inbox" / "e07.md").write_text(
        "---\nkind: mail\nreceived: '2026-12-14'\nsender: hr@gasang.example\nsubject: 면접\n---\n본문\n", encoding="utf-8")
    (ws / "drafts" / "e07").mkdir(parents=True)
    (ws / "drafts" / "e07" / "reply.md").write_text("참석하겠습니다", encoding="utf-8")
    args = {"to": "hr@gasang.example", "draft_path": "/drafts/e07/reply.md"}
    model = ScriptedModel(messages=iter([
        AIMessage(content="", tool_calls=[{"name": "send_reply", "args": args, "id": "s1"}]),
        AIMessage(content="회신 완료"),
    ]))
    agent = build_agent(model=model, tools=TOOLS, subagents=[], workspace=ws)
    cfg = _config("e07")

    state = agent.invoke({"messages": [{"role": "user", "content": "e07"}]}, cfg)
    reqs = state["__interrupt__"][0].value["action_requests"]
    approvals = [{"index": i, "name": r["name"], "args": r["args"]} for i, r in enumerate(reqs)]
    assert not (ws / "outbox").exists()  # 승인 전에는 아무것도 실행되지 않는다

    snaps = executor.snapshot("e07", approvals, ws)
    hitl, res = executor.apply("e07", approvals, [{"type": "approve"}], workspace=ws, snapshots=snaps)
    agent.invoke(Command(resume={"decisions": hitl}), cfg)

    assert res[0]["status"] == "executed"
    assert (ws / "outbox" / "actions.jsonl").read_text(encoding="utf-8").count("send_reply") == 1
