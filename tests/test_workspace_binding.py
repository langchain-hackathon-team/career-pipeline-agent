"""서브에이전트 도구·훅이 build_subagents(workspace)로 받은 폴더를 읽는지 (CPA-54).

환경 변수 CPA_WORKSPACE를 지운 상태에서, 임시 폴더에만 있는 파일로 확인한다.
회귀 시나리오·API 서버는 workspace를 임시 폴더로 복사해 돌기 때문에 저장소 workspace/를 읽으면 판정이 틀어진다.
"""
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from test_fit import GOOD, JOB
from test_schedule import BODY, DEMO_WEEK, MAIL, _draft, _slot
from test_subagents import call, main_agent, scripted, task_results, with_models, ws  # noqa: F401 (ws는 픽스처)
from agent.subagents import build_subagents, reports
from agent.subagents.tools import make_tools

REPO_WS = Path(__file__).resolve().parents[1] / "workspace"


@pytest.fixture
def tmp_ws(ws, monkeypatch):
    """임시 workspace. 환경 변수가 없으므로 workspace를 넘기지 않으면 저장소 workspace/를 읽게 된다."""
    monkeypatch.delenv("CPA_WORKSPACE", raising=False)
    (ws / "calendar" / "2026-W51.md").write_text(DEMO_WEEK, encoding="utf-8")
    (ws / "inbox" / "m01.md").write_text(MAIL, encoding="utf-8")   # 임시 폴더에만 있는 이벤트
    assert not (REPO_WS / "inbox" / "m01.md").exists()
    return ws


# ---- 도구 ----

def test_run_gate_reads_given_workspace(tmp_ws):
    _, report = make_tools(tmp_ws)["run_gate"].func("/inbox/m01.md", "nuri-lab", "", "2026-12-16")
    assert report.status == "OK"
    assert not any(c.reason.startswith("입력 오류") for c in report.checks)
    # workspace를 넘기지 않으면 저장소 폴더에서 찾다가 입력 오류가 난다 (고치기 전 동작)
    _, default = make_tools()["run_gate"].func("/inbox/m01.md", "nuri-lab", "", "2026-12-16")
    assert default.status == "NEED_INFO" and "입력 오류" in default.reason


def test_check_schedule_reads_given_workspace(tmp_ws):
    _, result = make_tools(tmp_ws)["check_schedule"].func("/inbox/m01.md", "2026-12-18", "14:00", "", "2026-12-16")
    assert result is not None and result.conflict   # 임시 폴더 캘린더의 과제 기간과 충돌
    _, default = make_tools()["check_schedule"].func("/inbox/m01.md", "2026-12-18", "14:00", "", "2026-12-16")
    assert default is None


def test_compute_pace_reads_given_workspace(tmp_ws):
    goal = tmp_ws / "my" / "goal.md"
    goal.write_text(goal.read_text(encoding="utf-8").replace("started_at: 2026-11-01", "started_at: 2026-08-01"),
                    encoding="utf-8")
    _, art = make_tools(tmp_ws)["compute_pace_tool"].func("2026-12-16")
    _, default = make_tools()["compute_pace_tool"].func("2026-12-16")
    assert art["elapsed_ratio"] == 0.65 and default["elapsed_ratio"] == 0.38


# ---- 훅 (서브에이전트를 통해) ----

def _writer(ws):
    args = {"event_path": "/inbox/m01.md", "date": "2026-12-18", "start": "14:00", "end": "", "today": "2026-12-16"}
    wr = scripted(call("check_schedule", args, "w0"),
                  call("write_file", {"file_path": "/drafts/m01/reply.md", "content": BODY}, "w1"),
                  call("DraftReport", _draft([_slot("2026-12-21", "14:00", "15:00"),
                                              _slot("2026-12-22", "10:00", "11:00")]), "w2"))
    main = scripted(call("task", {"subagent_type": "writer", "description": "m01 회신"}, "m1"), AIMessage(content="끝"))
    result = main_agent(ws, with_models(build_subagents(ws), {"writer": wr}), main).invoke(
        {"messages": [{"role": "user", "content": "m01"}]})
    return reports.DraftReport.model_validate_json(task_results(result)[0].content)


def test_writer_hooks_read_given_workspace(tmp_ws):
    out = _writer(tmp_ws)
    assert out.status == "OK", out.reason
    assert out.recipient == "hr@nuri-lab.example"            # RecipientFromEvent: 임시 폴더 inbox
    text = (tmp_ws / "drafts" / "m01" / "reply.md").read_text(encoding="utf-8")
    assert "{{SLOTS}}" not in text and "12월 21일(월) 14:00~15:00" in text   # ScheduleGuard: 임시 폴더 초안
    assert not (REPO_WS / "drafts" / "m01").exists()


def test_fit_score_reads_given_workspace(tmp_ws):
    # 임시 폴더에만 있는 공고 경로. 훅이 저장소 폴더를 읽으면 "공고·이력서를 읽지 못함"으로 NEED_INFO가 된다
    src = tmp_ws / JOB.lstrip("/")
    only_here = src.with_name("server-copy.md")
    only_here.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    job = "/" + only_here.relative_to(tmp_ws).as_posix()
    fit = {"status": "OK", "reason": "", "evidence": [{"path": job.lstrip("/"), "excerpt": "공고"}],
           "job_path": job, "score": 99, "items": GOOD, "missing": []}
    jd = scripted(call("FitReport", fit, "j1"))
    main = scripted(call("task", {"subagent_type": "jd-analyst", "description": job}, "m1"), AIMessage(content="끝"))
    result = main_agent(tmp_ws, with_models(build_subagents(tmp_ws), {"jd-analyst": jd}), main).invoke(
        {"messages": [{"role": "user", "content": "fit"}]})
    out = reports.FitReport.model_validate_json(task_results(result)[0].content)
    assert out.status == "OK", out.reason
    assert out.score != 99 and any(i.match != "none" for i in out.items)


def test_default_subagents_still_work_without_argument():
    names = [s["name"] for s in build_subagents()]
    assert names == ["intake", "gatekeeper", "jd-analyst", "strategist", "writer"]
    tool_names = {t.name for s in build_subagents() for t in s.get("tools", [])}
    assert tool_names == {"run_gate", "check_schedule", "compute_pace_tool", "find_prep_slots"}


# ---- 메인 배선 ----

def test_build_agent_passes_workspace_to_subagents(tmp_ws, monkeypatch):
    """build_agent(workspace=...)가 서브에이전트 도구에도 같은 폴더를 넘기는지 (CPA-54)."""
    import agent.build as b

    seen = {}
    monkeypatch.setattr(b, "create_deep_agent", lambda **kw: seen.update(kw) or "agent")
    b.build_agent(model=scripted(), tools=[], workspace=tmp_ws)

    gatekeeper = next(s for s in seen["subagents"] if s["name"] == "gatekeeper")
    run_gate = next(t for t in gatekeeper["tools"] if t.name == "run_gate")
    _, report = run_gate.func("/inbox/m01.md", "nuri-lab", "", "2026-12-16")
    assert report.status == "OK"   # 저장소 workspace/였다면 입력 오류(NEED_INFO)
