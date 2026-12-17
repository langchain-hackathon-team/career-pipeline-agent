"""화면 (CPA-24·25): 백엔드 두 가지(데모·실제 세션)의 모양이 같은지, 버튼 → 결정 변환, Streamlit 화면이 뜨는지."""
import json
import shutil
import sys
from pathlib import Path
from typing import Any, TypedDict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import backend as B  # noqa: E402
from rules.schemas import Decision  # noqa: E402
from wsformat.check import check  # noqa: E402


# ---------- 데모 백엔드 ----------

def test_demo_silent_and_defer_go_to_silence_log_only():
    be = B.DemoBackend()
    for mid in ("demo-e02", "demo-e04", "demo-e06", "demo-e09", "demo-e10", "demo-e12"):
        assert be.arrive(mid)["status"] == "done"
    assert be.pending() == []
    assert {r["rule"] for r in B.silence_rows(be.decisions())} == {
        "TIMELINE", "COOLDOWN", "CAPACITY", "INSUFFICIENT_EVIDENCE", "ROLE_MISMATCH", "NO_CHANGE"}


def test_demo_approve_edit_reject():
    be = B.DemoBackend()
    r = be.arrive("demo-e07")
    assert r["status"] == "waiting_approval" and [a["name"] for a in r["approvals"]] == ["send_reply", "add_calendar_event"]
    reqs = be.pending()[0]["approvals"]
    cal = json.loads(json.dumps(reqs[1]["args"]))
    cal["date"] = "2026-12-21"
    dec = B.edited_decisions(reqs, {0: "approve", 1: "approve"}, {0: json.dumps(reqs[0]["args"]), 1: json.dumps(cal)})
    assert dec == {0: {"type": "approve"}, 1: {"type": "edit", "args": cal}}
    out = be.resume("demo-e07", dec)
    assert out["decision"]["rule"] == "FIT"
    assert [o["date"] for o in be.outbox("demo-e07") if o["action"] == "add_calendar_event"] == ["2026-12-21"]
    be.arrive("demo-e13")
    be.resume("demo-e13", B.all_decisions(be.pending()[0]["approvals"], "reject", "일정이 맞지 않아요"))
    last = be.decisions("approval")[-1]
    assert last["choice"] == "reject" and "다시 하지 않을게요" in B.result_line(last, [])


def test_demo_missing_decision_executes_nothing():
    be = B.DemoBackend()
    be.arrive("demo-e07")
    with pytest.raises(ValueError):
        be.resume("demo-e07", {0: {"type": "approve"}})
    assert be.outbox("demo-e07") == [] and len(be.pending()) == 1


def test_demo_mails_are_valid_inbox_events():
    from wsformat.schema import InboxEvent
    for m in B.DEMO_MAILS:
        InboxEvent(**m["meta"])
        assert m["demo"]["rule"] and B.subject_of(m["meta"])


def test_edited_decisions_bad_json():
    reqs = [{"index": 0, "name": "send_reply", "args": {"to": "a"}}]
    with pytest.raises(ValueError):
        B.edited_decisions(reqs, {0: "approve"}, {0: "{not json"})
    assert B.edited_decisions(reqs, {0: "reject"}, {0: "x"}, "싫어요") == {0: {"type": "reject", "message": "싫어요"}}


def test_result_line_google_link():
    row = {"action": "add_calendar_event", "result": "executed"}
    assert "구글 캘린더에서 보기" in B.result_line(row, [{"action": "add_calendar_event", "google_link": "https://calendar.example/e"}])
    assert "구글" not in B.result_line(row, [])
    assert B.result_line({"action": "send_reply", "result": "refused", "message": "초안이 바뀌었어요"}, []).startswith("⚠️")


# ---------- 실제 세션 백엔드 (가짜 그래프) ----------

class S(TypedDict, total=False):
    messages: list
    structured_response: Any


def fake_factory(workspace: Path, checkpointer):
    def act(state: S):
        path = state["messages"][-1]["content"].split(": ", 1)[1].split("\n", 1)[0]
        eid = path.rsplit("/", 1)[1].removesuffix(".md")
        body = (workspace / path.lstrip("/")).read_text(encoding="utf-8")
        if "합격" not in body:
            return {"structured_response": Decision(decision="SILENT", rule="ROLE_MISMATCH", summary="직무 다름", evidence=[])}
        d = workspace / "drafts" / eid / "reply.md"
        d.parent.mkdir(parents=True, exist_ok=True)
        d.write_text("참석하겠습니다.\n", encoding="utf-8")
        interrupt({"action_requests": [{"name": "send_reply", "args": {"to": "recruit@core-works.example",
                                                                         "draft_path": f"/drafts/{eid}/reply.md"},
                                        "description": "회신"}], "review_configs": []})
        return {"structured_response": Decision(decision="ACT", rule="FIT", summary="회신 제안", evidence=[])}

    g = StateGraph(S)
    g.add_node("act", act)
    g.add_edge(START, "act")
    g.add_edge("act", END)
    return g.compile(checkpointer=checkpointer)


@pytest.fixture
def local(tmp_path):
    ws = tmp_path / "workspace"
    shutil.copytree(ROOT / "workspace", ws)
    return B.LocalBackend(ws, agent_factory=fake_factory, checkpointer=InMemorySaver())


def test_local_backend_same_shape(local):
    r = local.arrive("demo-e07")
    assert r["status"] == "waiting_approval" and check(local.ws) == []
    assert "demo-e07" not in {m["id"] for m in local.mails_left()}
    p = local.pending()[0]
    assert p["event_id"] == "demo-e07" and B.subject_of(local.meta("demo-e07")).startswith("[코어웍스]")
    assert local.drafts("demo-e07") == {"reply.md": "참석하겠습니다.\n"}
    out = local.resume("demo-e07", B.all_decisions(p["approvals"], "approve"))
    assert out["status"] == "done" and [o["action"] for o in local.outbox("demo-e07")] == ["send_reply"]
    assert local.arrive("demo-e10")["decision"]["decision"] == "SILENT"
    assert [B.event_id_of(r) for r in B.silence_rows(local.decisions())] == ["demo-e10"]
    assert "서류 전형" in local.body("demo-e07")


def test_local_backend_retries_stuck_mail(local):
    """판단 중에 창이 닫혀 멈춘 메일(inbox 에만 있음)은 undecided 로 보이고, judge 로 다시 판단된다."""
    local.save("demo-e10")
    assert local.undecided() == ["demo-e10"] and "demo-e10" not in {m["id"] for m in local.mails_left()}
    assert local.judge("demo-e10")["decision"]["decision"] == "SILENT"
    assert local.undecided() == []


def test_approval_text_hides_langgraph_default():
    raw = "Tool execution requires approval\n\nTool: send_reply\nArgs: {...}"
    a = {"name": "send_reply", "args": {"to": "recruit@core-works.example", "draft_path": "/drafts/demo-e07/reply.md"},
         "description": raw}
    assert B.approval_text(a) == "recruit@core-works.example에게 회신을 보내요 (초안 reply.md)"
    c = {"name": "add_calendar_event", "description": raw,
         "args": {"date": "2026-12-18", "start": "14:00", "end": "15:00", "title": "코어웍스 1차 면접"}}
    assert B.approval_text(c) == "2026-12-18 14:00~15:00 '코어웍스 1차 면접'을 캘린더에 넣어요"
    assert B.approval_text({"name": "send_reply", "description": "직접 쓴 설명"}) == "직접 쓴 설명"
    assert B.args_line(c).startswith("날짜: 2026-12-18 · 시작: 14:00")
    assert "Tool execution" not in B.approval_text({"name": "x_tool", "args": {}, "description": raw})


# ---------- 화면이 뜨는지 (Streamlit AppTest, 데모 모드) ----------

def test_streamlit_demo_renders_and_flows():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30).run()
    assert not at.exception
    next(b for b in at.button if b.label == "남은 메일 전부 도착").click().run()
    assert not at.exception
    assert any("승인 대기" in t.label and "3" in t.label for t in at.tabs)
    assert any("침묵 기록 (6)" in t.label for t in at.tabs)
    next(b for b in at.button if b.label == "승인").click().run()
    assert not at.exception and any("승인 대기 (2)" in t.label for t in at.tabs)


def test_calendar_change_card_and_failed_badge(tmp_path):
    # 일정 변경(replaces_date): 그날 같은 회사·종류의 기존 일정 → 새 일정
    ws = tmp_path / "workspace"
    shutil.copytree(ROOT / "workspace", ws)
    args = {"date": "2026-12-17", "start": "16:00", "end": "17:00", "kind": "interview", "company": "nuri-lab",
            "title": "누리랩 1차 면접", "replaces_date": "2026-12-17"}
    before = B.replaced_text(ws, args)
    assert before.startswith("2026-12-17") and "누리랩 1차 면접" in before
    text = B.approval_text({"name": "add_calendar_event", "args": args, "replaces": before})
    assert text.startswith("일정 변경: 2026-12-17") and "→ 2026-12-17 16:00~17:00" in text
    assert B.replaced_text(ws, {**args, "replaces_date": "2026-12-19"}) == ""
    # 재생이 남긴 처리 실패 줄은 보통 보류와 다르게
    badges = {"DEFER": "🟡 보류"}
    assert B.badge_of({"decision": "DEFER", "rule": "INSUFFICIENT_EVIDENCE", "by": "gate"}, badges).startswith("⚠️")
    assert B.badge_of({"decision": "DEFER", "rule": "CAPACITY", "by": "gate"}, badges) == "🟡 보류"


# ---------- 실행 기록 패널 (CPA-26) ----------

def test_demo_run_trace_for_every_demo_mail():
    """데모 메일마다 실제 모델로 돌린 실행 기록이 있고, 도착한 메일만 보여 준다."""
    be = B.DemoBackend()
    assert be.run_trace("demo-e07") is None
    for m in B.DEMO_MAILS:
        be.arrive(m["id"])
        text = be.run_trace(m["id"])
        assert text and "플래닝 (write_todos)" in text and "서브에이전트" in text, m["id"]


def test_local_backend_writes_trace_while_waiting_and_after(local):
    local.arrive("demo-e07")
    waiting = local.run_trace("demo-e07")
    assert waiting and "# 실행 기록: demo-e07" in waiting and "## Decision" not in waiting
    p = local.pending()[0]
    local.resume("demo-e07", B.all_decisions(p["approvals"], "approve"))
    done = local.run_trace("demo-e07")
    assert "## Decision" in done and "ACT · FIT" in done
    assert (local.ws / "logs" / "runs" / "demo-e07.json").is_file()
    assert local.run_trace("demo-e99") is None


def test_streamlit_shows_trace_panel():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30).run()
    next(b for b in at.button if b.label == "남은 메일 전부 도착").click().run()
    assert not at.exception
    assert any(e.label.startswith("🧭 에이전트가 한 일") for e in at.expander)
