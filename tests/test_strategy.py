"""strategist (CPA-13 옵션 B): 직무 판단·문장은 LLM, 페이스 숫자는 compute_pace_tool(코드)이 덮어쓴다."""
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from test_subagents import call, main_agent, scripted, task_results, with_models, ws  # noqa: F401 (ws는 픽스처)
from agent import prompts
from agent.subagents import build_subagents, reports
from agent.subagents.tools import PACE_DEFAULTS, pace_assumptions, pace_check
from rules import workspace as wsf

TODAY = "2026-12-16"


@pytest.fixture
def pace_ws(ws, monkeypatch):
    monkeypatch.setenv("CPA_WORKSPACE", str(ws))
    return ws


def report(**over):
    base = {"status": "OK", "reason": "", "evidence": [{"path": "my/goal.md", "excerpt": "목표"}],
            "role_relation": "target", "verdict": "ok",
            "pace_verdict": "relaxed", "weekly_needed": 0.1, "in_progress": 99, "elapsed_ratio": 0.01,
            "advice": "이번 주에 두 곳 더 지원하면 마감까지 페이스를 맞출 수 있어요."}
    return {**base, **over}


def _run(ws, *strategist_messages):
    st = scripted(*strategist_messages)
    main = scripted(call("task", {"subagent_type": "strategist", "description": "core-works server"}, "m1"),
                    AIMessage(content="끝"))
    result = main_agent(ws, with_models(build_subagents(), {"strategist": st}), main).invoke(
        {"messages": [{"role": "user", "content": "pace"}]})
    return reports.StrategyReport.model_validate_json(task_results(result)[0].content)


def _tool(today=TODAY, slug="core-works", job="server"):
    return call("compute_pace_tool", {"today": today, "company_slug": slug, "job_id": job}, "s0")


# ---- 계산 도구 ----

def test_assumptions_come_from_skill_table(pace_ws):
    assert pace_assumptions() == PACE_DEFAULTS == {"p_document": 0.3, "p_interview": 0.4, "p_final": 0.6}
    skill = pace_ws / "skills" / "pace-strategy" / "SKILL.md"
    skill.write_text(skill.read_text(encoding="utf-8").replace("| 0.3 |", "| 0.5 |", 1), encoding="utf-8")
    assert pace_assumptions()["p_document"] == 0.5


def test_pace_check_on_base_workspace(pace_ws):
    content, art = pace_check(TODAY, "core-works", "server")
    assert content["weeks_left"] == 10 and content["process_weeks"] == 4
    assert content["in_progress"] == 3 and content["elapsed_ratio"] == 0.38
    assert content["pace_verdict"] == "unrealistic" and content["weekly_needed"] == 3.2
    assert "p_offer" not in content  # 합격 확률은 모델에 보내지 않는다 (CPA-39)
    assert "my/goal.md" in art["evidence"] and "companies/core-works/jobs/server.md" in art["evidence"]


def test_pace_check_uses_timeline_table_without_job(pace_ws):
    content, art = pace_check(TODAY)
    assert content["process_weeks"] == 6
    assert "skills/hiring-timeline/SKILL.md" in art["evidence"]


def test_too_late_has_no_weekly_number(pace_ws):
    content, _ = pace_check("2027-02-20")
    assert content["pace_verdict"] == "too_late" and content["weekly_needed"] is None


def test_bad_input_is_error(pace_ws):
    content, art = pace_check("bad")
    assert "error" in content and art is None


# ---- 훅: 숫자 덮어쓰기 ----

def test_code_overwrites_pace_numbers(pace_ws):
    r = _run(pace_ws, _tool(), call("StrategyReport", report(), "s1"))
    assert r.status == "OK"
    assert (r.pace_verdict, r.weekly_needed, r.in_progress, r.elapsed_ratio) == ("unrealistic", 3.2, 3, 0.38)
    assert "companies/core-works/jobs/server.md" in {e.path for e in r.evidence}


def test_no_tool_call_is_need_info(pace_ws):
    r = _run(pace_ws, call("StrategyReport", report(), "s1"))
    assert r.status == "NEED_INFO" and "compute_pace_tool" in r.reason


def test_tool_error_is_need_info(pace_ws):
    r = _run(pace_ws, _tool(today="bad"), call("StrategyReport", report(), "s1"))
    assert r.status == "NEED_INFO" and "페이스 계산 실패" in r.reason


@pytest.mark.parametrize("advice", ["합격 확률이 높아요.", "붙을 가능성은 35%예요.", "약 0.5 % 정도"])
def test_probability_in_advice_is_need_info(pace_ws, advice):
    r = _run(pace_ws, _tool(), call("StrategyReport", report(advice=advice), "s1"))
    assert r.status == "NEED_INFO" and "확률" in r.reason


# ---- 시나리오 배선 (E10 역할 확장, E11 너무 늦음): 판단은 LLM, 숫자는 goal.md 변경을 따라간다 ----

def _set_started(ws, started_at):
    goal = ws / "my" / "goal.md"
    goal.write_text(goal.read_text(encoding="utf-8").replace("started_at: 2026-11-01", f"started_at: {started_at}"),
                    encoding="utf-8")


def test_late_search_numbers_follow_goal(pace_ws):
    _set_started(pace_ws, "2026-08-01")  # 경과율이 0.5를 넘는 막판 상황
    content, _ = pace_check(TODAY)
    assert content["elapsed_ratio"] == 0.65
    r = _run(pace_ws, _tool(slug="", job=""),
             call("StrategyReport", report(role_relation="other", verdict="STRATEGY_SHIFT",
                                           advice="유사 직무까지 넓혀 보는 걸 제안해요."), "s1"))
    assert r.verdict == "STRATEGY_SHIFT" and r.elapsed_ratio == 0.65


def test_too_late_wiring(pace_ws):
    r = _run(pace_ws, _tool(today="2027-02-20", slug="", job=""), call("StrategyReport", report(), "s1"))
    assert r.pace_verdict == "too_late" and r.weekly_needed is None


# ---- 정의·스킬 ----

def test_strategist_spec():
    s = next(s for s in build_subagents() if s["name"] == "strategist")
    assert [t.name for t in s["tools"]] == ["compute_pace_tool"]
    assert "/skills/pace-strategy/" in s["skills"] and "/skills/hiring-timeline/" in s["skills"]
    assert "compute_pace_tool" in prompts.STRATEGIST_PROMPT


def test_skills_are_filled_and_tables_single():
    root = Path(__file__).resolve().parents[1] / "workspace" / "skills"
    for name in ("cooldown-rules", "hiring-timeline", "pace-strategy"):
        text = (root / name / "SKILL.md").read_text(encoding="utf-8")
        assert "내용을 채웁니다" not in text and len(text) > 300
    # skill_table은 표 줄을 전부 읽으므로 쿨타임·전형 기간 스킬에는 표가 하나뿐이어야 한다
    for name in ("cooldown-rules", "hiring-timeline"):
        text = (root / name / "SKILL.md").read_text(encoding="utf-8")
        assert sum(1 for line in text.splitlines() if line.strip().startswith("|") and set(line.strip()) <= set("|-: ")) == 1
