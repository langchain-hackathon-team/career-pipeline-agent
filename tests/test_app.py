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
    be = B.DemoBackend()   # E13은 E07과 원문이 같아 따로 본다 (CPA-105)
    be.arrive("demo-e13")
    be.resume("demo-e13", B.all_decisions(be.pending()[0]["approvals"], "reject", "일정이 맞지 않아요"))
    last = be.decisions("approval")[-1]
    assert last["choice"] == "reject" and "다시 하지 않을게요" in B.result_line(last, [])


def test_demo_same_source_mail_is_silent_duplicate():
    """CPA-105: E07·E13은 원문이 같다. 실제 재생처럼 나중에 온 쪽은 에이전트 없이 SILENT·DUPLICATE."""
    be = B.DemoBackend()
    be.arrive("demo-e07")
    r = be.arrive("demo-e13")
    assert r["status"] == "done" and r["approvals"] == []
    assert (r["decision"]["decision"], r["decision"]["rule"]) == ("SILENT", "DUPLICATE")
    assert [p["event_id"] for p in be.pending()] == ["demo-e07"]          # 모순되는 두 번째 승인 카드가 없다
    assert be.run_trace("demo-e13") is None and be.drafts("demo-e13") == {}
    assert "DUPLICATE" in {row["rule"] for row in B.silence_rows(be.decisions())}
    other = B.DemoBackend()                                               # 처음 고르면 일정 조율 카드 그대로
    assert other.arrive("demo-e13")["status"] == "waiting_approval"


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

def _entered(at):
    """랜딩을 지나 브리핑 화면부터 시작(랜딩 자체는 test_streamlit_landing_then_briefing)."""
    at.session_state["entered"] = True
    return at


def _go(at, page):
    """위쪽 메뉴에서 화면을 바꾼다 (CPA-132: 탭 → 메뉴)."""
    at.radio(key="page").set_value(page).run()
    assert not at.exception
    return at


def _menu(at):
    return at.radio(key="page").options


def test_streamlit_landing_then_briefing():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30).run()
    assert not at.exception
    assert any("지원할 곳만 골라" in h.proto.body for h in at.get("html"))
    assert not [x for x in at.radio if x.key == "page"]   # 랜딩에서는 메뉴가 아직 없다
    next(b for b in at.button if b.label == "데모로 시작하기").click().run()
    assert not at.exception and any("승인 대기" in x for x in _menu(at))

def test_streamlit_demo_renders_and_flows():
    from streamlit.testing.v1 import AppTest

    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30)).run()
    assert not at.exception
    next(b for b in at.button if b.label == "남은 메일 전부 도착").click().run()
    assert not at.exception
    # E07은 E13과 원문이 같아 중복으로 알림 제외 (CPA-105). E13이 먼저 와서 일정 조율 카드가 보인다: 승인 대기 2(E13·E01), 알림 제외 7
    assert "승인 대기 (2)" in _menu(at) and "알림 제외 내역 (7)" in _menu(at)
    next(b for b in at.button if b.label == "검토하고 승인").click().run()   # 브리핑의 급한 승인 → 승인 대기 화면
    assert at.session_state["page"] == "승인 대기"
    assert [b.label for b in at.button if b.label.endswith("승인하고 보내기")] == [
        "1건 승인하고 보내기", "1건 승인하고 보내기"]
    assert any("대체 일시" in h.proto.body or "조율" in h.proto.body for h in at.get("html"))   # 일정 조율 카드
    next(b for b in at.button if b.label.endswith("승인하고 보내기")).click().run()
    assert not at.exception and "승인 대기 (1)" in _menu(at)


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
        be = B.DemoBackend()   # 메일마다 새로: 원문이 같은 메일(E07·E13)은 함께 오면 사전 차단돼 기록이 없다 (CPA-105)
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


def test_action_rows_show_recipient_and_schedule_without_inventing():
    reply = {"name": "send_reply", "args": {"to": "a@b.example", "draft_path": "/drafts/e07/reply.md"}}
    assert B.action_rows(reply, {"subject": "면접 안내"}) == [
        ("받는 사람", "a@b.example"), ("답장할 메일", "면접 안내"), ("초안", "/drafts/e07/reply.md"), ("첨부", "없음")]
    cal = {"name": "add_calendar_event", "args": {"date": "2026-12-18", "start": "14:00", "end": "15:00", "kind": "interview",
                                                   "company": "core-works", "title": "코어웍스 1차 면접"}}
    assert B.action_rows(cal, {})[0] == ("일정", "코어웍스 1차 면접 · 2026-12-18 14:00~15:00")


def test_streamlit_silence_filter_and_revisit_badge():
    from streamlit.testing.v1 import AppTest

    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30)).run()
    next(b for b in at.button if b.label == "남은 메일 전부 도착").click().run()
    _go(at, "알림 제외 내역")
    pills = at.button_group(key="si-filter")
    assert pills.value == "전체"
    pills.set_value("CAPACITY").run()
    assert not at.exception
    assert any("12/21에 다시 봐요" in h.proto.body for h in at.get("html"))


def test_streamlit_shows_trace_panel():
    from streamlit.testing.v1 import AppTest

    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30)).run()
    next(b for b in at.button if b.label == "남은 메일 전부 도착").click().run()
    _go(at, "타임라인")
    assert any(e.label.startswith("🧭 에이전트가 한 일") for e in at.expander)


def test_calendar_card_uses_korean_kind_and_company_name():
    cal = {"name": "add_calendar_event", "args": {"date": "2026-12-18", "start": "14:00", "end": "15:00", "kind": "interview",
                                                   "company": "core-works", "title": "코어웍스 1차 면접"}}
    rows = dict(B.action_rows(cal, {"company": "코어웍스"}))
    assert rows["종류"] == "면접" and rows["회사"] == "코어웍스"
    assert dict(B.action_rows(cal, {}))["회사"] == "core-works"   # 메일에 회사 이름이 없으면 인자 그대로
    assert B.RULE_LABEL["CAPACITY"] == "주간 여력"


def test_fields_to_decisions_edits_only_changed_and_parses_non_text():
    reqs = [{"index": 0, "name": "add_calendar_event", "args": {"date": "2026-12-18", "title": "면접"}},
            {"index": 1, "name": "x", "args": {"n": 3}}]
    same = B.fields_to_decisions(reqs, {0: "approve", 1: "approve"}, {0: {"date": "2026-12-18", "title": "면접"}, 1: {"n": "3"}})
    assert same == {0: {"type": "approve"}, 1: {"type": "approve"}}
    out = B.fields_to_decisions(reqs, {0: "approve", 1: "reject"}, {0: {"date": "2026-12-19", "title": "면접"}}, "싫어요")
    assert out[0] == {"type": "edit", "args": {"date": "2026-12-19", "title": "면접"}}
    assert out[1] == {"type": "reject", "message": "싫어요"}
    with pytest.raises(ValueError):
        B.fields_to_decisions(reqs, {0: "approve", 1: "approve"}, {1: {"n": "{x"}})


def test_result_parts_badges_without_emoji():
    ok = B.result_parts({"action": "add_calendar_event", "result": "executed"}, [{"action": "add_calendar_event", "google_link": "https://c.example/e"}])
    assert ok[:2] == ("실행함", "b-ok") and ok[3] == "https://c.example/e" and "✅" not in ok[2]
    assert B.result_parts({"action": "send_reply", "result": "rejected"}, [])[0] == "거절함"
    assert B.result_parts({"action": "send_reply", "result": "refused", "message": "초안이 바뀌었어요"}, [])[1] == "b-err"


def test_streamlit_home_today_and_rule_help():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30))
    at.run()
    assert any("승인할 일이 없어요" in h.proto.body for h in at.get("html"))
    next(b for b in at.button if b.label == "남은 메일 전부 도착").click().run()
    assert not at.exception
    bodies = [h.proto.body for h in at.get("html")]
    assert any("승인 필요" in b for b in bodies) and any("pp-task" in b and "승인 대기" in b for b in bodies)   # 급한 1건 + 나머지 행
    assert any("알림 제외한 메일 7건" in b for b in bodies)
    assert any(" 외 4건" in b for b in bodies)   # 상위 3개 규칙(각 1건) + 나머지 4건 = 7 (CPA-107)
    _go(at, "알림 제외 내역")
    assert any("어떤 메일을 조용히 넘기나요" in h.proto.body for h in at.get("html"))
    assert len([e for e in at.expander if e.label == "원문 보기"]) == 7
    bodies = [h.proto.body for h in _go(at, "타임라인").get("html")]
    assert any('title="NO_CHANGE">변경 없음</span>' in b for b in bodies)   # 타임라인 규칙 배지는 한국어(코드는 title)
    assert any("~" in m.value and "\\~" in m.value for m in at.markdown)   # 실행 기록의 물결표는 취소선이 아님
    _go(at, "승인 대기")
    draft = [t for t in at.text_input if t.key == "tx-demo-e13-0-draft_path"]
    assert draft and draft[0].disabled and draft[0].value == "/drafts/e13/reply.md"   # 초안 경로는 수정 칸에서 못 바꿈


def test_local_backend_lists_needs_attention_mail(local):
    """자동으로 더 보지 않는 보류(needs_human, CPA-58)도 '다시 판단' 목록에 보이고, 다시 판단하면 빠진다."""
    local.save("demo-e10")
    local.s._log(local.ws, {"kind": "decision", "ts": "2026-12-14T10:00:00", "event": "inbox/demo-e10.md",
                            "by": "gate", "decision": "DEFER", "rule": "INSUFFICIENT_EVIDENCE", "revisit_at": None,
                            "needs_human": True})
    assert local.undecided() == []   # 멈춘 메일과 '확인 필요'는 따로 보여 준다
    att = local.attention()
    assert [a["event_id"] for a in att] == ["demo-e10"] and att[0]["cause"] == "다시 해도 안 되는 오류"
    row = local.decisions("decision")[-1]
    assert B.badge_of(row, {"DEFER": "보류"}) == "⚠️ 확인 필요"   # '내일 다시 시도'가 아님
    assert local.judge("demo-e10")["decision"]["decision"] == "SILENT"
    assert local.attention() == [] and local.undecided() == []


def test_badge_attention_for_exhausted_revisits():
    row = {"kind": "decision", "event": "inbox/x.md", "decision": "DEFER", "rule": "INSUFFICIENT_EVIDENCE", "by": "gate"}
    assert B.badge_of(row, {"DEFER": "보류"}).startswith("⚠️ 처리 실패")
    assert B.badge_of(row, {"DEFER": "보류"}, {"x"}) == "⚠️ 확인 필요"
    assert B.DemoBackend().attention() == []


def test_error_text_hides_traceback_and_explains():
    auth = TypeError("Anthropic authentication failed: no API key or authorization credentials were provided.\nTraceback ...")
    assert "ANTHROPIC_API_KEY" in B.error_text(auth) and "Traceback" not in B.error_text(auth)
    assert "잠시 뒤" in B.error_text(RuntimeError("Error code: 529 overloaded"))
    other = B.error_text(KeyError("x"))
    assert other.startswith("판단 중 오류가 났어요(KeyError)") and "다시 판단" in other


# ---------- QA 개선: 판단 기준일·사용 한도 안내·submit_application 잠금 ----------

def test_resolve_today_valid_or_default():
    assert B.resolve_today("2026-12-15", "2026-12-14") == ("2026-12-15", True)
    assert B.resolve_today(" 2026-12-16 ", "2026-12-14") == ("2026-12-16", True)
    for bad in ("", "   ", None, "2026-13-01", "2026/12/15", "오늘"):
        assert B.resolve_today(bad, "2026-12-14") == ("2026-12-14", False)


def test_error_text_explains_api_usage_limit_and_credit_balance():
    class BadRequestError(Exception):
        pass

    credit = BadRequestError("Error code: 400 - {'type': 'error', 'error': {'type': 'invalid_request_error', "
                             "'message': 'Your credit balance is too low to access the Anthropic API.'}}")
    out = B.error_text(credit)
    assert "크레딧" in out and "데모" in out and "다시 판단" in out
    assert "BadRequestError" not in out and "invalid_request_error" not in out and "credit balance" not in out
    usage = B.error_text(RuntimeError("Error code: 400 - workspace API usage limit reached"))
    assert "사용 한도" in usage and "usage limit" not in usage
    invalid = B.error_text(RuntimeError("Error code: 400 - {'error': {'type': 'invalid_request_error', 'message': 'bad'}}"))
    assert "사용 한도" in invalid
    assert B.error_text(KeyError("x")).startswith("판단 중 오류가 났어요(KeyError)")   # 일반 오류는 그대로


def test_submit_application_korean_labels_and_locked_args():
    assert B.ARG_LABEL["job_path"] == "공고" and B.ARG_LABEL["draft_dir"] == "제출 파일"
    assert B.arg_locked("draft_path") and B.arg_locked("draft_dir")
    assert not B.arg_locked("job_path") and not B.arg_locked("to")


def test_streamlit_today_switches_backend_and_invalid_date_falls_back(tmp_path, monkeypatch):
    """사이드바 판단 기준일을 바꾸면 그 날짜의 백엔드를 따로 쓰고, 틀린 날짜는 ValueError 대신 기본값으로 방어한다."""
    from datetime import date
    from streamlit.testing.v1 import AppTest

    ws = tmp_path / "workspace"
    shutil.copytree(ROOT / "workspace", ws)
    monkeypatch.setenv("CPA_WORKSPACE", str(ws))
    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30))
    at.session_state["mode"] = "실제 에이전트"
    at.session_state["today"] = "2026-12-15"
    at.run()
    assert not at.exception
    assert at.session_state["be-실제 에이전트-2026-12-15"].today == date(2026, 12, 15)
    next(t for t in at.text_input if t.key == "today").set_value("2026-12-16").run()
    assert not at.exception
    assert at.session_state["be-실제 에이전트-2026-12-16"].today == date(2026, 12, 16)
    next(t for t in at.text_input if t.key == "today").set_value("2026-13-40").run()
    assert not at.exception
    assert at.session_state["be-실제 에이전트-2026-12-14"].today == date(2026, 12, 14)
    assert any("YYYY-MM-DD" in w.value for w in at.warning)
    assert any(c.value.startswith("기준일 2026-12-14") for c in at.caption)


def test_streamlit_demo_caption_stays_at_default_today():
    """데모 모드 캡션은 실제 모드에서 남은 기준일 입력값에 영향을 받지 않고 시나리오 기준일로 고정된다."""
    from streamlit.testing.v1 import AppTest

    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30))
    at.session_state["today"] = "2027-01-05"   # 실제 모드에서 쓰던 값이 남아 있어도
    at.run()
    assert not at.exception
    assert any(c.value.startswith("기준일 2026-12-14") for c in at.caption)
    assert isinstance(at.session_state["be-데모-2026-12-14"], B.DemoBackend)   # 데모는 기본 기준일 키 하나만 쓴다
    assert "be-데모-2027-01-05" not in at.session_state


def test_streamlit_demo_reset_clears_state_with_date_key():
    """'처음부터' 버튼이 기준일이 붙은 새 백엔드 키(be-데모-<날짜>)를 지우고 데모를 초기화한다."""
    from streamlit.testing.v1 import AppTest

    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30)).run()
    next(b for b in at.button if b.label == "남은 메일 전부 도착").click().run()
    assert not at.exception and any("데모 메일을 모두 받았어요" in c.value for c in at.caption)
    next(b for b in at.button if b.label == "처음부터").click().run()
    assert not at.exception
    assert "승인 대기 (0)" in _menu(at)
    assert any(s.label == "새로 도착할 메일·공고" for s in at.selectbox)
    assert at.session_state["be-데모-2026-12-14"].pending() == []


def test_streamlit_locks_draft_dir_on_submit_application(tmp_path, monkeypatch):
    """submit_application 승인 카드의 '수정 후 승인'에서 공고·제출 파일은 한국어 라벨이고 초안 폴더(draft_dir)는 잠긴다."""
    from streamlit.testing.v1 import AppTest
    from agent import session

    ws = tmp_path / "workspace"
    shutil.copytree(ROOT / "workspace", ws)
    mail = next(m for m in B.DEMO_MAILS if m["id"] == "demo-e01")
    session.save_event("demo-e01", mail["meta"], mail["body"], workspace=ws)
    req = {"index": 0, "name": "submit_application", "description": "지원서 제출",
           "args": {"job_path": "/companies/stella-lab/jobs/backend.md", "draft_dir": "/drafts/demo-e01/"}}
    pend = {"event": "inbox/demo-e01.md", "event_id": "demo-e01", "thread_id": "demo-e01-test",
            "approvals": [req], "snapshots": {}}
    (ws / "logs" / "pending").mkdir(parents=True, exist_ok=True)
    (ws / "logs" / "pending" / "demo-e01.json").write_text(json.dumps(pend, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("CPA_WORKSPACE", str(ws))

    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30))
    at.session_state["mode"] = "실제 에이전트"
    at.run()
    _go(at, "승인 대기")
    job = next(t for t in at.text_input if t.key == "tx-demo-e01-0-job_path")
    draft = next(t for t in at.text_input if t.key == "tx-demo-e01-0-draft_dir")
    assert job.label == "공고" and not job.disabled and job.value == "/companies/stella-lab/jobs/backend.md"
    assert draft.label == "제출 파일" and draft.disabled and draft.value == "/drafts/demo-e01/"


def test_streamlit_approval_card_shows_why():
    """승인 카드 머리에 "이렇게 판단했어요"(H3). 데모는 미리 넣어 둔 사유, 실제 모드는 session.card_reasons."""
    from streamlit.testing.v1 import AppTest

    be = B.DemoBackend()
    be.arrive("demo-e13")
    assert be.pending()[0]["why"] and "과제 기간" in be.pending()[0]["why"][0]
    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30)).run()
    next(b for b in at.button if b.label == "메일 도착").click().run()
    _go(at, "승인 대기")
    assert not at.exception
    assert any("이렇게 판단했어요" in h.proto.body and "과제 기간" in h.proto.body for h in at.get("html"))


def test_local_pending_keeps_why(local):
    """승인 대기 파일(logs/pending)에 why 가 저장되고 화면이 그대로 읽는다. 보고서가 없는 가짜 에이전트면 빈 목록."""
    assert local.arrive("demo-e07")["status"] == "waiting_approval"
    assert local.pending()[0]["why"] == []


def test_local_backend_updates_application_like_replay(local, monkeypatch):
    """화면(실제 모드)도 판단이 끝나면 재생처럼 지원 단계를 갱신한다 (안내서 H1). 승인 대기 중에는 하지 않는다."""
    import agent.replay as R
    from wsformat.load import read_frontmatter

    facts = {"status": "OK", "kind": "mail_schedule", "company_slug": "core-works", "job_id": "server",
             "dates": [{"date": "2026-12-18", "time": "14:00", "meaning": "1차 기술면접", "stage": "interview1", "excerpt": "12월 18일"}],
             "summary": "서류 합격, 1차 면접 12/18"}

    class T:
        pass
    trace = T()
    trace.facts = facts
    monkeypatch.setattr(R, "record_trace", lambda *a, **k: trace)
    app = local.ws / "companies" / "core-works" / "applications" / "server.md"
    assert local.arrive("demo-e07")["status"] == "waiting_approval"
    assert read_frontmatter(app)[0]["stage"] == "document"   # 승인 대기 중에는 그대로
    local.resume("demo-e07", {0: {"type": "approve"}})
    assert read_frontmatter(app)[0]["stage"] == "interview1"


@pytest.mark.parametrize("address", ["qa@demo.example", "", "  "])
def test_demo_wrong_recipient_keeps_entire_card(address):
    be = B.DemoBackend()
    eid = "demo-e07"
    reply = be.arrive(eid)["approvals"][0]["args"]
    decisions = {0: {"type": "edit", "args": {**reply, "to": address}}, 1: {"type": "approve"}}
    with pytest.raises(ValueError, match="원래 발신자"):
        be.resume(eid, decisions)
    assert be.pending() and not be.outbox(eid) and not be.decisions("approval")
    decisions[0]["args"]["to"] = f" {reply['to'].upper()} "
    be.resume(eid, decisions)
    assert not be.pending() and len(be.outbox(eid)) == 2
    assert be.outbox(eid)[0]["to"] == reply["to"]


def test_demo_recipient_error_and_retry_in_ui():
    from streamlit.testing.v1 import AppTest

    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30)).run()
    next(b for b in at.button if b.label == "메일 도착").click().run()
    _go(at, "승인 대기")
    key = "tx-demo-e13-0-to"
    sender = at.text_input(key=key).value
    at.text_input(key=key).set_value("qa@demo.example")
    at.button(key="ed-demo-e13").click().run()
    assert not at.exception and any("원래 발신자" in e.value for e in at.error)
    at.text_input(key=key).set_value(sender)
    at.button(key="ed-demo-e13").click().run()
    assert not at.exception and not at.error and "승인 대기 (0)" in _menu(at)


def test_local_mark_applied_creates_application_and_hides_job(local):
    """화면 "지원 완료로 기록" (CPA-125): 지원 파일을 만들고 outbox 에 남기며, 목록에서 빠진다. 다시 누르면 거부."""
    from datetime import date
    from wsformat.load import read_frontmatter

    local.today = date(2026, 12, 14)
    jobs = local.ws / "companies" / "core-works" / "jobs"
    (jobs / "data.md").write_text("---\ntitle: 코어웍스 데이터 엔지니어\nrole: 데이터\ndeadline: '2026-12-28'\nstatus: open\n---\n\nJD\n",
                                  encoding="utf-8")
    assert {"slug": "core-works", "job_id": "data", "title": "코어웍스 데이터 엔지니어",
            "deadline": date(2026, 12, 28)} in local.unapplied_jobs()
    assert not any(j["job_id"] == "server" and j["slug"] == "core-works" for j in local.unapplied_jobs())   # 이미 지원한 공고는 없음
    path = local.mark_applied("core-works", "data")
    meta, body = read_frontmatter(path)
    assert meta["stage"] == "document" and meta["result"] == "in_progress" and "지원 완료" in body
    assert check(local.ws) == []
    assert not any(j["job_id"] == "data" for j in local.unapplied_jobs())
    assert '"action": "mark_applied"' in (local.ws / "outbox" / "actions.jsonl").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="진행 중"):
        local.mark_applied("core-works", "data")
    with pytest.raises(ValueError, match="공고 파일이 없어요"):
        local.mark_applied("core-works", "nope")


def test_streamlit_mark_applied_button(tmp_path, monkeypatch):
    """실제 모드 사이드바의 "지원 완료로 기록" 버튼 (CPA-125)."""
    from streamlit.testing.v1 import AppTest

    ws = tmp_path / "workspace"
    shutil.copytree(ROOT / "workspace", ws)
    (ws / "companies" / "core-works" / "jobs" / "data.md").write_text(
        "---\ntitle: 코어웍스 데이터 엔지니어\nrole: 데이터\nstatus: open\n---\n\nJD\n", encoding="utf-8")
    monkeypatch.setenv("CPA_WORKSPACE", str(ws))
    at = _entered(AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30))
    at.session_state["mode"] = "실제 에이전트"
    at.run()
    assert not at.exception
    next(b for b in at.button if b.key == "ap-core-works-data").click().run()
    assert not at.exception
    assert (ws / "companies" / "core-works" / "applications" / "data.md").is_file()
    assert not [b for b in at.button if b.key == "ap-core-works-data"]
