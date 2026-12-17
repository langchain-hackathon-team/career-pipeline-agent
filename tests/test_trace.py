"""CPA-64: 메인 에이전트에 플래닝(write_todos)이 붙고, 실행 기록이 하네스 기능 사용을 그대로 담는지.

API 키 없이 정해진 응답을 내는 가짜 모델을 쓴다.
"""
from __future__ import annotations

import json

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.types import Command

from agent.build import build_agent
from agent.trace import render_markdown, summarize, write_trace


class ScriptedModel(GenericFakeChatModel):
    """정해진 메시지를 순서대로 돌려주고, 바인딩된 도구 이름을 기억한다."""

    bound: list = []

    def bind_tools(self, tools, **kwargs):
        ScriptedModel.bound = [getattr(t, "name", None) or t.get("name") for t in tools]
        return self


def _workspace(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "AGENTS.md").write_text("너는 취업 준비생의 구직 파이프라인 비서다.\n", encoding="utf-8")
    (tmp_path / "skills" / "cooldown-rules").mkdir(parents=True)
    (tmp_path / "skills" / "cooldown-rules" / "SKILL.md").write_text("---\nname: cooldown-rules\ndescription: 쿨타임 표\n---\n표\n", encoding="utf-8")
    jobs = tmp_path / "companies" / "gasang-tech" / "jobs"
    jobs.mkdir(parents=True)
    (jobs / "backend.md").write_text("---\ncompany: 가상테크\n---\nPython 우대\n", encoding="utf-8")
    (tmp_path / "drafts").mkdir()
    return tmp_path


def _config(thread: str):
    return {"configurable": {"thread_id": thread}}


PLAN = [
    {"content": "공고 읽기 (/companies/gasang-tech/jobs/backend.md)", "status": "in_progress"},
    {"content": "회신 초안 쓰기 (/drafts/e99/)", "status": "pending"},
    {"content": "회신 승인 요청 (send_reply)", "status": "pending"},
]
DONE = [{**t, "status": "completed"} for t in PLAN]


@tool
def send_reply(to: str, body: str) -> str:
    """전형 메일에 회신한다."""
    return "승인되어 실행했습니다(모의): send_reply"


def _model():
    return ScriptedModel(messages=iter([
        AIMessage(content="", tool_calls=[{"name": "write_todos", "args": {"todos": PLAN}, "id": "p1"}]),
        AIMessage(content="", tool_calls=[
            {"name": "read_file", "args": {"file_path": "/companies/gasang-tech/jobs/backend.md"}, "id": "r1"},
            {"name": "read_file", "args": {"file_path": "/skills/cooldown-rules/SKILL.md"}, "id": "r2"},
        ]),
        AIMessage(content="", tool_calls=[{"name": "ls", "args": {"path": "/companies/"}, "id": "l1"}]),
        AIMessage(content="", tool_calls=[
            {"name": "write_file", "args": {"file_path": "/drafts/e99/reply.md", "content": "참석하겠습니다"}, "id": "w1"}
        ]),
        AIMessage(content="", tool_calls=[
            {"name": "send_reply", "args": {"to": "hr@gasang.example", "body": "참석하겠습니다"}, "id": "s1"}
        ]),
        AIMessage(content="", tool_calls=[{"name": "write_todos", "args": {"todos": DONE}, "id": "p2"}]),
        AIMessage(content="면접 참석 회신을 승인받았습니다."),
    ]))


def test_main_agent_gets_write_todos(tmp_path):
    model = ScriptedModel(messages=iter([AIMessage(content="ok")]))
    agent = build_agent(model=model, tools=[], subagents=[], workspace=_workspace(tmp_path))
    agent.invoke({"messages": [{"role": "user", "content": "안녕"}]}, _config("t0"))
    assert "write_todos" in ScriptedModel.bound
    assert {"read_file", "ls", "task"} <= set(ScriptedModel.bound)


def test_planning_can_be_turned_off(tmp_path):
    model = ScriptedModel(messages=iter([AIMessage(content="ok")]))
    agent = build_agent(model=model, tools=[], subagents=[], workspace=_workspace(tmp_path), planning=False)
    agent.invoke({"messages": [{"role": "user", "content": "안녕"}]}, _config("t0b"))
    assert "write_todos" not in ScriptedModel.bound


def _run(tmp_path, decision):
    ws = _workspace(tmp_path)
    agent = build_agent(model=_model(), tools=[send_reply], subagents=[], workspace=ws)
    config = _config("t1")
    first = agent.invoke({"messages": [{"role": "user", "content": "새 이벤트: /inbox/e99.md"}]}, config)
    assert first.get("__interrupt__"), "send_reply는 승인 전에 멈춰야 한다"
    paused = summarize(agent.get_state(config).values, "e99", ws)
    agent.invoke(Command(resume={"decisions": [decision]}), config)
    return ws, paused, summarize(agent.get_state(config).values, "e99", ws)


def test_trace_records_planning_filesystem_and_approval(tmp_path):
    ws, paused, trace = _run(tmp_path, {"type": "approve"})

    assert [a.outcome for a in paused.approvals] == ["pending"]

    assert len(trace.plans) == 2
    assert trace.plans[0][0].status == "in_progress"
    assert all(t.status == "completed" for t in trace.plans[-1])
    assert trace.files_read == ["/companies/gasang-tech/jobs/backend.md", "/skills/cooldown-rules/SKILL.md"]
    assert trace.skills == ["/skills/cooldown-rules/SKILL.md"]
    assert [(b.tool, b.path) for b in trace.browsed] == [("ls", "/companies/")]
    assert trace.drafts == ["/drafts/e99/reply.md"]
    assert (ws / "drafts" / "e99" / "reply.md").exists()
    assert [(a.tool, a.outcome) for a in trace.approvals] == [("send_reply", "executed")]
    assert trace.usage.planning_updates == 2
    assert trace.usage.approval_requests == 1
    assert "/AGENTS.md" in trace.memory


def test_trace_marks_rejected_approval(tmp_path):
    _, _, trace = _run(tmp_path, {"type": "reject", "message": "직접 보낼게요"})
    assert [(a.tool, a.outcome) for a in trace.approvals] == [("send_reply", "rejected")]
    assert "직접 보낼게요" in trace.approvals[0].message


def test_subagent_status_and_decision_from_state():
    from rules.schemas import Decision

    state = {
        "messages": [
            AIMessage(content="", tool_calls=[
                {"name": "task", "args": {"subagent_type": "gatekeeper", "description": "e05 침묵 규칙 검사"}, "id": "g1"}
            ]),
            ToolMessage(content=json.dumps({"status": "BLOCKED", "rule": "DUPLICATE"}), tool_call_id="g1", name="task"),
        ],
        "structured_response": Decision.model_validate({
            "decision": "SILENT", "rule": "DUPLICATE", "summary": "이미 지원한 공고",
            "evidence": [{"path": "/companies/bada-soft/applications/backend.md", "excerpt": "stage: 서류"}],
        }),
    }
    trace = summarize(state, "e05")
    assert [(s.name, s.status) for s in trace.subagents] == [("gatekeeper", "BLOCKED")]
    assert trace.decision["decision"] == "SILENT"
    md = render_markdown(trace)
    assert "gatekeeper: BLOCKED" in md
    assert "`/companies/bada-soft/applications/backend.md`" in md


def test_write_trace_saves_json_and_markdown(tmp_path):
    _, _, trace = _run(tmp_path / "ws", {"type": "approve"})
    path = write_trace(trace, tmp_path / "out")
    assert path == tmp_path / "out" / "logs" / "runs" / "e99.json"
    assert json.loads(path.read_text(encoding="utf-8"))["usage"]["drafts_written"] == 1
    md = path.with_suffix(".md").read_text(encoding="utf-8")
    assert "플래닝 (write_todos) | 계획 갱신 2회" in md
    assert "## 처음 계획" in md and "- [~] 공고 읽기" in md
    assert "- [x] 회신 승인 요청 (send_reply)" in md


def test_drafts_from_writer_and_decision(tmp_path):
    """writer 서브에이전트가 쓴 초안은 메인 메시지에 없으므로 Decision.draft_paths와 drafts 폴더에서 모은다."""
    from rules.schemas import Decision

    (tmp_path / "drafts" / "e07").mkdir(parents=True)
    (tmp_path / "drafts" / "e07" / "reply.md").write_text("회신", encoding="utf-8")
    (tmp_path / "drafts" / "e07" / "interview-prep.md").write_text("준비", encoding="utf-8")
    state = {"messages": [], "structured_response": Decision.model_validate({
        "decision": "ACT", "rule": "FIT", "summary": "면접 회신", "evidence": [],
        "draft_paths": ["drafts/e07/reply.md"],
    })}
    trace = summarize(state, "e07", tmp_path)
    assert trace.drafts == ["/drafts/e07/reply.md", "/drafts/e07/interview-prep.md"]
    assert summarize(state, "e07").drafts == ["/drafts/e07/reply.md"]
