"""PipelineGuard (CPA-7 옵션 B): 차단 뒤 위임 금지, 거절한 제안 반복 금지.

메인·서브에이전트 모두 정해진 응답을 내는 가짜 모델을 쓴다. gatekeeper의 run_gate는 실제 규칙 코드로 돈다.
"""
import pytest
import yaml
from langchain_core.messages import AIMessage, ToolMessage

from test_subagents import call, scripted, with_models, ws  # noqa: F401 (ws는 픽스처)
from agent import prompts
from agent.build import build_agent
from agent.executor import record_rejection
from agent.guard import REJECTED_TOOL, event_id, last_gate
from agent.subagents import build_subagents
from agent.tools import TOOLS

T = "2026-12-14"
DOWNSTREAM_DONE = "분석 완료"


def _inbox(ws, name, meta, body="원문\n"):
    head = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
    (ws / "inbox" / f"{name}.md").write_text(f"---\n{head}---\n{body}", encoding="utf-8")


@pytest.fixture
def events(ws, monkeypatch):
    monkeypatch.delenv("CPA_WORKSPACE", raising=False)
    # 새 공고: 침묵 규칙 모두 통과 (전형 3주, 이번 주 1/3)
    _inbox(ws, "e01", {"kind": "job", "received": T, "company": "새싹테크", "title": "[새싹테크] 백엔드 개발자 (신입)"})
    # 불합격 6개월 안의 회사: COOLDOWN
    _inbox(ws, "e04", {"kind": "mail", "received": T, "company": "한빛페이", "sender": "hr@hanbit-pay.example",
                       "subject": "[한빛페이] 포지션 제안"})
    # 진행 중 전형 회사의 면접 메일: 통과
    _inbox(ws, "e07", {"kind": "mail", "received": T, "company": "코어웍스", "sender": "recruit@core-works.example",
                       "subject": "[코어웍스] 1차 면접 일정"})
    return ws


def _gate_call(event, slug="", job="", **facts):
    args = {"event_path": f"/inbox/{event}.md", "company_slug": slug, "job_id": job, "today": T, **facts}
    return scripted(call("run_gate", args, "g1"), AIMessage(content="검사 완료"))


def _simple(name):
    """판단 내용은 보지 않는 서브에이전트 대역. 가드는 이름만 본다."""
    return {"name": name, "description": f"{name} 대역", "system_prompt": "대역", "tools": [],
            "model": scripted(AIMessage(content=DOWNSTREAM_DONE))}


def _specs(ws, gatekeeper_model):
    specs = with_models(build_subagents(ws), {"gatekeeper": gatekeeper_model})
    return [s for s in specs if s["name"] in ("intake", "gatekeeper")] + [
        _simple("jd-analyst"), _simple("strategist"), _simple("writer")]


def _task(sub, id_):
    return {"name": "task", "args": {"subagent_type": sub, "description": f"{sub} 작업"}, "id": id_}


def _run(ws, gk, main_msgs, event, thread="t"):
    agent = build_agent(model=scripted(*main_msgs), tools=list(TOOLS), subagents=_specs(ws, gk), workspace=ws)
    msg = prompts.EVENT_MESSAGE_TODAY.format(path=f"/inbox/{event}.md", today=T)
    return agent.invoke({"messages": [{"role": "user", "content": msg}]}, {"configurable": {"thread_id": thread}})


def _task_out(result):
    """task 위임 결과를 서브에이전트 이름별로."""
    names = {tc["id"]: tc["args"].get("subagent_type") for m in result["messages"] if isinstance(m, AIMessage)
             for tc in m.tool_calls if tc["name"] == "task"}
    return {names[m.tool_call_id]: str(m.content) for m in result["messages"]
            if isinstance(m, ToolMessage) and m.tool_call_id in names}


# ---- 1. 차단 뒤 위임 금지 ----

def test_job_passes_gate_then_parallel_analysis_and_writer(events):
    gk = _gate_call("e01", deadline="2026-12-26", process_weeks=3, company_type="startup")
    main = [
        AIMessage(content="", tool_calls=[_task("gatekeeper", "m1")]),
        AIMessage(content="", tool_calls=[_task("jd-analyst", "m2"), _task("strategist", "m3")]),  # 한 턴에 둘
        AIMessage(content="", tool_calls=[_task("writer", "m4")]),
        AIMessage(content="끝"),
    ]
    out = _task_out(_run(events, gk, main, "e01"))
    assert '"blocked":false' in out["gatekeeper"]
    assert out["jd-analyst"] == out["strategist"] == out["writer"] == DOWNSTREAM_DONE


def test_blocked_gate_refuses_later_delegation(events):
    gk = _gate_call("e04", slug="hanbit-pay")
    main = [
        AIMessage(content="", tool_calls=[_task("gatekeeper", "m1")]),
        AIMessage(content="", tool_calls=[_task("writer", "m2"), _task("strategist", "m3")]),
        AIMessage(content="끝"),
    ]
    out = _task_out(_run(events, gk, main, "e04"))
    for name in ("writer", "strategist"):
        assert out[name].startswith("위임 생략: gatekeeper 차단(COOLDOWN)")
        assert "2027-04-20" in out[name] and "companies/hanbit-pay/company.md" in out[name]


def test_rejected_job_reminder_stops_before_fit_analysis(events):
    # CPA-80 (eval S5 5-3): 거절한 공고의 마감 알림은 gate가 USER_REJECTED로 막아 jd-analyst(→ 요건 부족 NEED_INFO)까지 가지 않는다
    from datetime import date

    from conftest import add_job

    add_job(events, "orion-si", "ai-engineer", role="AI Engineer", deadline="2026-12-19", process_weeks=4, name="오리온SI", type="mid")
    _inbox(events, "s53", {"kind": "job", "received": T, "company": "오리온SI", "title": "[오리온SI] AI Engineer"})
    record_rejection(events, "orion-job", "add_calendar_event",
                     {"company": "orion-si", "date": "2026-12-17", "kind": "prep", "title": "오리온SI AI Engineer 지원 준비"},
                     "이 공고는 다시 제안하지 마세요", date(2026, 12, 13))
    gk = _gate_call("s53", slug="orion-si", job="ai-engineer")
    main = [
        AIMessage(content="", tool_calls=[_task("gatekeeper", "m1")]),
        AIMessage(content="", tool_calls=[_task("jd-analyst", "m2"), _task("strategist", "m3")]),
        AIMessage(content="끝"),
    ]
    out = _task_out(_run(events, gk, main, "s53"))
    assert '"blocked":true' in out["gatekeeper"] and '"rule":"USER_REJECTED"' in out["gatekeeper"]
    for name in ("jd-analyst", "strategist"):
        assert out[name].startswith("위임 생략: gatekeeper 차단(USER_REJECTED)")
        assert "이 공고는 다시 제안하지 마세요" in out[name] and "my/rejections.md" in out[name]


def test_delegation_before_gate_is_refused(events):
    main = [AIMessage(content="", tool_calls=[_task("writer", "m1")]), AIMessage(content="끝")]
    out = _task_out(_run(events, _gate_call("e01"), main, "e01"))
    assert out["writer"] == prompts.GUARD_NO_GATE.format(name="writer")


def test_same_turn_as_gate_is_refused(events):
    """gatekeeper와 같은 턴에 부른 위임은 결과를 보기 전이라 막는다."""
    gk = _gate_call("e01", deadline="2026-12-26", process_weeks=3, company_type="startup")
    main = [AIMessage(content="", tool_calls=[_task("gatekeeper", "m1"), _task("writer", "m2")]),
            AIMessage(content="끝")]
    out = _task_out(_run(events, gk, main, "e01"))
    assert out["writer"].startswith("위임 생략: gatekeeper 결과가 아직 없습니다")


def test_gate_need_info_refuses_delegation(events):
    gk = scripted(AIMessage(content="검사 완료"))   # run_gate를 부르지 않음 → NEED_INFO
    main = [AIMessage(content="", tool_calls=[_task("gatekeeper", "m1")]),
            AIMessage(content="", tool_calls=[_task("strategist", "m2")]), AIMessage(content="끝")]
    out = _task_out(_run(events, gk, main, "e01"))
    assert out["strategist"].startswith("위임 생략: gatekeeper가 판단을 보류했습니다")


def test_mail_flow_goes_straight_to_writer(events):
    gk = _gate_call("e07", slug="core-works", job="server")
    main = [AIMessage(content="", tool_calls=[_task("intake", "m0")]),
            AIMessage(content="", tool_calls=[_task("gatekeeper", "m1")]),
            AIMessage(content="", tool_calls=[_task("writer", "m2")]), AIMessage(content="끝")]
    out = _task_out(_run(events, gk, main, "e07"))
    assert out["writer"] == DOWNSTREAM_DONE


def test_gate_result_of_previous_event_does_not_count():
    from langchain_core.messages import HumanMessage

    gate_msg = AIMessage(content="", tool_calls=[_task("gatekeeper", "a")])
    gate_out = ToolMessage(content='{"status":"OK","reason":"","evidence":[],"blocked":false,"rule":null,'
                                   '"checks":[],"skipped":[]}', tool_call_id="a", name="task")
    first = [HumanMessage(content="새 이벤트가 들어왔습니다: /inbox/e01.md"), gate_msg, gate_out]
    assert last_gate(first) is not None
    assert last_gate([*first, HumanMessage(content="새 이벤트가 들어왔습니다: /inbox/e02.md")]) is None
    assert event_id([*first, HumanMessage(content="새 이벤트가 들어왔습니다: /inbox/e02.md\n오늘 날짜: 2026-12-14")]) == "e02"


# ---- 2. 거절한 제안 반복 금지 ----

def _reply_main(event):
    args = {"to": "recruit@core-works.example", "draft_path": f"/drafts/{event}/reply.md"}
    return [AIMessage(content="", tool_calls=[{"name": "send_reply", "args": args, "id": "s1"}]),
            AIMessage(content="끝")]


def test_rejected_action_is_not_proposed_again(events):
    from datetime import date

    record_rejection(events, "e07", "send_reply", {"to": "recruit@core-works.example"}, "답장 보류", date(2026, 12, 14))
    result = _run(events, _gate_call("e07"), _reply_main("e07"), "e07")
    assert "__interrupt__" not in result                      # 승인 카드가 뜨지 않음
    notes = [m for m in result["messages"] if isinstance(m, ToolMessage) and m.name == REJECTED_TOOL]
    assert len(notes) == 1 and "이미 거절" in str(notes[0].content)


def test_not_rejected_action_still_waits_for_approval(events):
    from datetime import date

    # 다른 이벤트의 거절은 영향이 없다
    record_rejection(events, "e99", "send_reply", {}, "다른 이벤트", date(2026, 12, 14))
    result = _run(events, _gate_call("e07"), _reply_main("e07"), "e07")
    assert "__interrupt__" in result
