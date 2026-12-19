"""CPA-102 옵션 C: intake·writer가 매번 읽는 파일을 코드가 read_file·ls 호출·결과 쌍으로 미리 넣는다.

가짜 모델만 쓴다(API 호출 없음). `python -m pytest tests/test_prefill_reads.py -s`는 미리 넣기 전·후의
서브에이전트 모델 호출 수와 read_file 호출 수를 찍는다.
"""
from __future__ import annotations

import json

import pytest
from conftest import inbox_job, inbox_mail, write
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

import agent.build as build
from agent import guard
from agent.subagents import build_subagents
from agent.subagents.common import DRAFTS_ONLY, READ_ONLY
from agent.subagents.hooks import PrefillReads, prefill_calls, prefill_event


def _prefill(agent, ws, text, permissions=READ_ONLY):
    return PrefillReads(agent, ws, permissions).prefill([HumanMessage(content=text)])


def _calls(messages):
    return [(tc["name"], tc["args"]) for tc in messages[0].tool_calls] if messages else []


# ---- 이벤트 경로 찾기 ----

def test_event_path_from_inbox_path(ws):
    inbox_mail(ws, "e07")
    assert prefill_event("이벤트 /inbox/e07.md 를 정리해. 오늘 2026-12-14", ws) == "/inbox/e07.md"
    assert prefill_event("event_path=inbox/e07.md", ws) == "/inbox/e07.md"


@pytest.mark.parametrize("text", [
    "event-id=e07, 전형 메일 회신, 오늘 2026-12-14",
    "event-id: e07. 회신 초안",
    "이벤트 id: e07 회신",
    "초안은 /drafts/e07/ 아래에 쓴다",
])
def test_event_path_fallbacks(ws, text):
    inbox_mail(ws, "e07")
    assert prefill_event(text, ws) == "/inbox/e07.md"


def test_event_path_missing_file_or_no_hint(ws):
    assert prefill_event("이벤트 /inbox/nope.md", ws) is None
    assert prefill_event("event-id=nope", ws) is None
    assert prefill_event("오늘 2026-12-14 페이스를 봐 줘", ws) is None


def test_inbox_path_wins_over_hint_and_skips_missing(ws):
    inbox_mail(ws, "e07")
    # 앞의 /inbox/ 경로가 없는 파일이면 다음 단서(event-id)로 간다
    assert prefill_event("/inbox/gone.md 대신 event-id=e07", ws) == "/inbox/e07.md"


# ---- 붙일 파일 고르기 ----

def test_intake_reads_event_and_lists_companies(ws):
    inbox_mail(ws, "e07")
    assert prefill_calls("intake", "/inbox/e07.md", ws) == [
        ("read_file", {"file_path": "/inbox/e07.md"}), ("ls", {"path": "/companies/"})]


def test_writer_job_reads_resume_essays_preferences(ws):
    inbox_job(ws, "e01", "스텔라랩", "백엔드")
    assert [a["file_path"] for _, a in prefill_calls("writer", "/inbox/e01.md", ws)] == [
        "/inbox/e01.md", "/my/resume.md", "/my/essays.md", "/my/preferences.md"]


def test_writer_mail_reads_preferences_only(ws):
    inbox_mail(ws, "e07")
    assert [a["file_path"] for _, a in prefill_calls("writer", "/inbox/e07.md", ws)] == [
        "/inbox/e07.md", "/my/preferences.md"]


def test_writer_skips_missing_files(ws):
    inbox_job(ws, "e01", "스텔라랩", "백엔드")
    (ws / "my" / "essays.md").unlink()
    paths = [a["file_path"] for _, a in prefill_calls("writer", "/inbox/e01.md", ws)]
    assert "/my/essays.md" not in paths and "/my/resume.md" in paths


def test_other_agents_get_event_only(ws):
    inbox_mail(ws, "e07")
    assert prefill_calls("jd-analyst", "/inbox/e07.md", ws) == [("read_file", {"file_path": "/inbox/e07.md"})]


def test_writer_unknown_kind_gets_event_only(ws):
    write(ws, "inbox/odd.md", "frontmatter 없음\n")
    assert prefill_calls("writer", "/inbox/odd.md", ws) == [("read_file", {"file_path": "/inbox/odd.md"})]


# ---- 메시지 쌍 ----

def test_messages_pair_tool_calls_with_results(ws):
    inbox_job(ws, "e01", "스텔라랩", "백엔드", body="Python 3년 이상\n")
    out = _prefill("writer", ws, "event-id=e01 공고 지원", DRAFTS_ONLY)
    ai, results = out[0], out[1:]
    assert isinstance(ai, AIMessage) and all(isinstance(m, ToolMessage) for m in results)
    ids = [tc["id"] for tc in ai.tool_calls]
    assert len(set(ids)) == len(ids) == len(results)
    assert [m.tool_call_id for m in results] == ids
    assert all(m.name == tc["name"] and m.status == "success" for m, tc in zip(results, ai.tool_calls))
    # 결과는 deepagents read_file 실제 출력(상태 줄 + 원문 그대로)
    assert results[0].content.startswith("@@ lines 1-")
    assert "Python 3년 이상" in results[0].content
    resume = (ws / "my" / "resume.md").read_text(encoding="utf-8").splitlines()[0]
    assert resume in results[1].content


def test_intake_ls_result_lists_company_folders(ws):
    inbox_mail(ws, "e07")
    out = _prefill("intake", ws, "/inbox/e07.md 정리")
    ls = next(m for m in out if isinstance(m, ToolMessage) and m.name == "ls")
    assert "/companies/core-works/" in ls.content


def test_nothing_attached_without_event_or_after_start(ws):
    assert _prefill("intake", ws, "아무 이벤트 없음") == []
    inbox_mail(ws, "e07")
    started = [HumanMessage(content="/inbox/e07.md"), AIMessage(content="", tool_calls=[
        {"name": "read_file", "args": {"file_path": "/inbox/e07.md"}, "id": "x", "type": "tool_call"}])]
    assert PrefillReads("intake", ws, READ_ONLY).prefill(started) == []


def test_anthropic_format_accepts_prefilled_pairs(ws):
    """langchain_anthropic 변환이 tool_use·tool_result 쌍을 만든다 (네트워크 없음)."""
    from langchain_anthropic.chat_models import _format_messages

    inbox_job(ws, "e01", "스텔라랩", "백엔드")
    msgs = [HumanMessage(content="event-id=e01 공고 지원"), *_prefill("writer", ws, "event-id=e01 공고 지원", DRAFTS_ONLY)]
    _, formatted = _format_messages(msgs, model="claude-sonnet-5-5")
    assert [m["role"] for m in formatted] == ["user", "assistant", "user"]
    uses = [b for b in formatted[1]["content"] if b["type"] == "tool_use"]
    results = [b for b in formatted[2]["content"] if b["type"] == "tool_result"]
    assert [b["id"] for b in uses] == [b["tool_use_id"] for b in results] == ["prefill_1", "prefill_2", "prefill_3", "prefill_4"]
    assert all(b["name"] == "read_file" for b in uses)


# ---- 배선: 가짜 서브에이전트 모델 ----

class Reader(GenericFakeChatModel):
    """필요한 파일을 아직 읽지 않았으면 하나씩 읽고, 다 읽었으면 끝낸다. 요청마다 메시지·도구를 기록한다."""

    needs: list = []
    requests: list = []
    bound: list = []

    def bind_tools(self, tools, **kwargs):
        self.bound.append({getattr(t, "name", None) or t.get("name") for t in tools})
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.requests.append(list(messages))
        done = {(tc["name"], json.dumps(tc["args"], sort_keys=True))
                for m in messages if isinstance(m, AIMessage) for tc in m.tool_calls}
        todo = [(n, a) for n, a in self.needs if (n, json.dumps(a, sort_keys=True)) not in done]
        if todo:
            name, args = todo[0]
            msg = AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"r{len(self.requests)}"}])
        else:
            msg = AIMessage(content="끝")
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def reads(self) -> int:
        last = self.requests[-1]
        return sum(1 for m in last if isinstance(m, AIMessage) for tc in m.tool_calls
                   if tc["name"] == "read_file" and not tc["id"].startswith("prefill_"))


class Main(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def _main(*messages):
    return Main(messages=iter(messages))


def _run_subagent(ws, monkeypatch, name, description, needs, *, prefill=True) -> Reader:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(guard, "refusal", lambda *_: None)  # gatekeeper 순서 규칙은 여기서 보지 않는다
    sub = Reader(messages=iter([]), needs=needs, requests=[], bound=[])
    specs = build_subagents(ws)
    for s in specs:
        if s["name"] == name:
            s["model"] = sub
            s["response_format"] = None
            if not prefill:
                s["middleware"] = [m for m in s["middleware"] if not isinstance(m, PrefillReads)]
    main = _main(AIMessage(content="", tool_calls=[{"name": "task", "id": "m1",
                                                    "args": {"subagent_type": name, "description": description}}]),
                 AIMessage(content="끝"))
    build.build_agent(model=main, subagents=specs, workspace=ws).invoke(
        {"messages": [{"role": "user", "content": "새 이벤트"}]}, {"configurable": {"thread_id": name}})
    return sub


def test_intake_first_request_already_has_event_and_companies(ws, monkeypatch):
    inbox_mail(ws, "e07", body="1차 면접은 12월 18일 14:00입니다.\n")
    needs = [("read_file", {"file_path": "/inbox/e07.md"}), ("ls", {"path": "/companies/"})]
    after = _run_subagent(ws, monkeypatch, "intake", "/inbox/e07.md 정리, 오늘 2026-12-14", needs)
    before = _run_subagent(ws, monkeypatch, "intake", "/inbox/e07.md 정리, 오늘 2026-12-14", needs, prefill=False)

    first = after.requests[0]
    assert isinstance(first[-1], ToolMessage)  # 첫 요청이 이미 도구 결과로 끝난다
    text = "\n".join(m.text for m in first if isinstance(m, ToolMessage))
    assert "1차 면접은 12월 18일 14:00입니다." in text and "/companies/core-works/" in text
    assert {"read_file", "ls"} <= after.bound[0]  # 미리 넣은 도구 이름이 실제 도구에 있다
    print(f"\nCPA-102 intake calls before={len(before.requests)} after={len(after.requests)}")
    assert len(before.requests) == 3 and len(after.requests) == 1


def test_writer_mail_needs_fewer_reads(ws, monkeypatch):
    inbox_mail(ws, "e07")
    needs = [("read_file", {"file_path": p}) for p in ("/inbox/e07.md", "/my/preferences.md")]
    desc = "event-id=e07, 초안 종류: 전형 메일 회신, 오늘 2026-12-14"
    after = _run_subagent(ws, monkeypatch, "writer", desc, needs)
    before = _run_subagent(ws, monkeypatch, "writer", desc, needs, prefill=False)
    assert {"read_file"} <= after.bound[0]
    print(f"\nCPA-102 writer(mail) calls before={len(before.requests)} after={len(after.requests)} "
          f"reads before={before.reads()} after={after.reads()}")
    assert (before.reads(), after.reads()) == (2, 0)
    assert len(after.requests) == 1


def test_writer_job_first_request_has_resume(ws, monkeypatch):
    inbox_job(ws, "e01", "스텔라랩", "백엔드")
    needs = [("read_file", {"file_path": p}) for p in
             ("/inbox/e01.md", "/my/resume.md", "/my/essays.md", "/my/preferences.md", "/my/goal.md")]
    after = _run_subagent(ws, monkeypatch, "writer", "event-id=e01, 공고 지원 초안", needs)
    before = _run_subagent(ws, monkeypatch, "writer", "event-id=e01, 공고 지원 초안", needs, prefill=False)
    resume = (ws / "my" / "resume.md").read_text(encoding="utf-8").splitlines()[0]
    assert any(resume in m.text for m in after.requests[0] if isinstance(m, ToolMessage))
    # 미리 넣지 않은 파일(goal)은 지금처럼 모델이 읽는다
    assert (before.reads(), after.reads()) == (5, 1)
    assert (len(before.requests), len(after.requests)) == (6, 2)
