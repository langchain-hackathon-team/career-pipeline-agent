"""strategist (CPA-13 옵션 B): 직무 판단·문장은 LLM, 페이스 숫자는 compute_pace_tool(코드)이 덮어쓴다."""
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from test_subagents import call, main_agent, scripted, task_results, with_models, ws  # noqa: F401 (ws는 픽스처)
from agent import prompts
from agent.subagents import build_subagents, hooks, reports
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
    assert content["days_left"] == 74  # 2026-12-16 → 2027-02-28, "목표일까지 N일" 문장용 (CPA-82)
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


# ---- 훅: 합격 가능성 표현은 그 문장만 지운다 (E11 DEFER 원인, eval S3 루브릭 6) ----

@pytest.mark.parametrize("bad", [
    "합격 확률이 높아요.", "붙을 가능성은 35%예요.", "서류 합격률이 7%예요.", "가능성이 낮습니다.",
    "승산이 있어요.", "합격 확률은 말씀드리지 않지만 서두르세요.", "서류 통과 10% 수준이에요.",
])
def test_odds_sentence_removed_judgment_kept(pace_ws, bad):
    keep = "유사 직무까지 넓혀 볼까요?"
    r = _run(pace_ws, _tool(), call("StrategyReport", report(
        role_relation="other", verdict="STRATEGY_SHIFT", advice=f"{bad} {keep}"), "s1"))
    assert r.status == "OK" and r.verdict == "STRATEGY_SHIFT"
    assert r.advice == keep
    note = [e.excerpt for e in r.evidence if "합격 가능성 표현" in e.excerpt]
    assert len(note) == 1 and bad not in note[0]  # 원문 문장은 남기지 않고 걸린 표현만


@pytest.mark.parametrize("fact", [
    "구직 기간의 80%가 지났어요.", "목표일까지 2주 남았어요.", "지금까지 14건 지원했고 서류 통과는 1건이에요.",
    "주당 2.5건씩 지원하면 돼요.", "새로운 가능성을 열어 볼까요?",
])
def test_fact_sentences_pass(pace_ws, fact):
    r = _run(pace_ws, _tool(), call("StrategyReport", report(advice=fact), "s1"))
    assert r.status == "OK" and r.advice == fact
    assert not any("합격 가능성 표현" in e.excerpt for e in r.evidence)


def test_strip_odds_keeps_order_and_decimals():
    text = "목표일까지 2.5주 남았어요. 합격 확률은 낮아요!\n그래도 이번 주 두 곳 더 지원해 봐요."
    assert hooks.strip_odds(text) == ("목표일까지 2.5주 남았어요. 그래도 이번 주 두 곳 더 지원해 봐요.", ["확률"])


def test_all_sentences_removed_still_ok(pace_ws):
    r = _run(pace_ws, _tool(), call("StrategyReport", report(advice="합격 확률이 낮아요."), "s1"))
    assert r.status == "OK" and r.advice == ""


# ---- 사실값: 지원 수·서류 통과 수 (eval S3 루브릭 2) ----

def _app(ws, slug, stage):
    """기존 회사 폴더(hanbit-pay)를 복사해 지원 1건을 더한다. 단계만 바꾼다."""
    import shutil
    shutil.copytree(ws / "companies" / "hanbit-pay", ws / "companies" / slug)
    f = ws / "companies" / slug / "applications" / "backend.md"
    f.write_text(f.read_text(encoding="utf-8").replace("stage: document", f"stage: {stage}"), encoding="utf-8")


def test_counts_applications_and_document_passes(pace_ws):
    before, _ = pace_check(TODAY)
    assert (before["applied_total"], before["document_passed"]) == (4, 2)  # 기본 데이터: 4건 중 interview까지 간 2건
    _app(pace_ws, "s3-a", "document")
    _app(pace_ws, "s3-b", "interview1")
    after, art = pace_check(TODAY)
    assert (after["applied_total"], after["document_passed"]) == (6, 3)
    assert "companies/s3-b/applications/backend.md" in art["evidence"]


def test_code_overwrites_counts(pace_ws):
    content, _ = pace_check(TODAY, "core-works", "server")
    r = _run(pace_ws, _tool(), call("StrategyReport", report(applied_total=99, document_passed=99), "s1"))
    assert (r.applied_total, r.document_passed) == (content["applied_total"], content["document_passed"])


# ---- 전략 전환 카드 문장 (CPA-82, eval S3-2·S3-3): 근거 수치 3개 + 겹치는 기술 ----

def _skill_example(label):
    """pace-strategy SKILL.md 예시 줄('- 좋음: "..."')의 따옴표 안 문장들."""
    import re
    text = (Path(__file__).resolve().parents[1] / "workspace/skills/pace-strategy/SKILL.md").read_text(encoding="utf-8")
    return re.findall(rf'^- {label}: "([^"]+)"', text, flags=re.M)


def _s3a_must_mention():
    import json
    from evals import dataset
    steps = json.loads((dataset.REPO / "eval/scenarios/S3A/expected.json").read_text(encoding="utf-8"))["steps"]
    return steps[0]["must_mention"]


def _card(reason, decision_reason="직무를 넓히지 않기로 하셔서 제안을 접었어요."):
    """채점되는 글(evals.record.claims): 최종 Decision.reason + 승인 카드 인자 JSON. 거절 뒤에는 카드 인자에만 남는다."""
    from evals.record import claims
    return claims({"decision": {"decision": "ACT", "reason": decision_reason},
                   "approvals": [{"action": "propose_goal_change",
                                  "args": {"field": "adjacent_roles", "value": ["ML Engineer", "MLOps"], "reason": reason}}]})


def test_skill_example_has_all_scored_facts():
    import re
    from evals.code_checks import PROBABILITY
    (good,) = _skill_example("좋음")
    assert len(good) <= 110  # Decision.reason 한도(120자) 안에 들어가도록 스킬이 정한 길이
    assert hooks.strip_odds(good) == (good, [])
    assert _card(good).splitlines()[1].startswith("[승인 요청] propose_goal_change {")
    for text in (good, _card(good).splitlines()[1]):  # Decision.reason 자리, 카드 인자만 남은 자리(거절 뒤)
        missing = [m["label"] for m in _s3a_must_mention() if not any(re.search(pat, text) for pat in m["any"])]
        assert missing == [] and not PROBABILITY.search(text)


def test_skill_example_numbers_match_s3a_tool_values(tmp_path):
    # 예시의 16일·서류 통과 1건·진행 중 0건은 S3A에서 도구가 실제로 주는 값이다
    from evals import dataset
    content, _ = pace_check("2027-01-13", workspace=dataset.prepare("S3A", tmp_path / "ws"))
    assert (content["days_left"], content["weeks_left"]) == (16, 2)
    assert (content["document_passed"], content["in_progress"]) == (1, 0)


def test_example_frame_with_other_counts_is_not_stripped():
    from evals.code_checks import PROBABILITY
    (good,) = _skill_example("좋음")
    before = "서류 통과 1건에 진행 중인 전형이 없어요"
    assert before in good
    other = good.replace(before, "서류 통과 0건에 진행 중인 전형이 1건이에요")
    assert hooks.strip_odds(other) == (other, []) and not PROBABILITY.search(other)


def test_percent_next_to_document_count_is_why_percent_is_banned():
    from evals.code_checks import PROBABILITY
    # strategist 문장이면 코드가 문장째 지운다 (스킬 "나쁨" 예시 포함)
    for bad in [*_skill_example("나쁨"), "서류 합격 1건, 경과율 82%예요."]:
        assert hooks.strip_odds(bad)[0] == "", bad
    # 메인이 %로 바꿔 쓰면 strip_odds를 거치지 않고 채점(S3-6)에서 확률 표현으로 걸린다
    assert PROBABILITY.search(_card("서류 합격 1건, 경과율 82%예요."))


def test_shift_advice_with_facts_survives_hook(pace_ws):
    (good,) = _skill_example("좋음")
    content, _ = pace_check(TODAY)
    r = _run(pace_ws, _tool(slug="", job=""), call("StrategyReport", report(
        role_relation="other", verdict="STRATEGY_SHIFT", advice=good, document_passed=99, in_progress=99,
        proposed_roles=["ML Engineer", "MLOps"], overlap_skills=["Python", "PyTorch", "모델 서빙"]), "s1"))
    assert r.status == "OK" and r.verdict == "STRATEGY_SHIFT"
    assert r.advice == good and r.overlap_skills == ["Python", "PyTorch", "모델 서빙"]
    assert (r.document_passed, r.in_progress) == (content["document_passed"], content["in_progress"])
    assert not any("합격 가능성 표현" in e.excerpt for e in r.evidence)


# ---- 거절 반영: 다른 이벤트에서도 직무 확장을 다시 권하지 않는다 (eval S3 3-3) ----

def _reject(ws, event_id, action):
    from agent.executor import record_rejection
    from datetime import date
    record_rejection(ws, event_id, action, {"add_roles": ["ML Engineer"]}, "지금은 AI Engineer만", date(2027, 1, 13))


def test_goal_change_rejection_seen_for_any_event(pace_ws):
    assert pace_check(TODAY)[0]["strategy_shift_rejected"] is False
    _reject(pace_ws, "s3-j", "send_reply")
    assert pace_check(TODAY)[0]["strategy_shift_rejected"] is False
    _reject(pace_ws, "s3-j", "propose_goal_change")
    content, art = pace_check(TODAY)
    assert content["strategy_shift_rejected"] is True and "my/rejections.md" in art["evidence"]


def test_rejected_shift_becomes_user_rejected(pace_ws):
    _reject(pace_ws, "s3-j", "propose_goal_change")
    r = _run(pace_ws, _tool(slug="", job=""), call("StrategyReport", report(
        role_relation="other", verdict="STRATEGY_SHIFT", proposed_roles=["ML Engineer"]), "s1"))
    assert r.status == "OK" and r.verdict == "USER_REJECTED"
    assert "my/rejections.md" in {e.path for e in r.evidence}


def test_rejection_does_not_touch_other_verdicts(pace_ws):
    _reject(pace_ws, "s3-j", "propose_goal_change")
    r = _run(pace_ws, _tool(), call("StrategyReport", report(role_relation="other", verdict="ROLE_MISMATCH"), "s1"))
    assert r.verdict == "ROLE_MISMATCH"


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


# ---- 전형 기간: gatekeeper와 같은 값 (CPA-70) ----

def _gate_weeks(**kw):
    """gate의 check_timeline이 쓴 전형 기간 (사유 문장 '전형 N주'에서)."""
    import re
    from rules import checks
    r = checks.check_timeline(**kw)
    m = re.search(r"(\d+)\s*주", r.reason)
    return int(m.group(1)) if m else None


def test_new_job_uses_event_process_weeks(pace_ws):
    content, art = pace_check("2026-12-14", process_weeks=3, company_type="startup")
    assert content["process_weeks"] == 3 and content["process_weeks_source"] == "event"
    assert content["pace_verdict"] == "tight"  # 남은 10주 - 3주, 19건 / 7주 = 2.7건 (6주였으면 unrealistic)
    assert "skills/hiring-timeline/SKILL.md" not in art["evidence"]


def test_new_job_without_weeks_uses_company_type_table(pace_ws):
    content, art = pace_check(TODAY, company_type="unknown")
    assert content["process_weeks_source"] == "timeline_table"
    assert "skills/hiring-timeline/SKILL.md" in art["evidence"]


def test_existing_job_file_wins_over_task_value(pace_ws):
    content, _ = pace_check(TODAY, "core-works", "server", process_weeks=1, company_type="large")
    assert content["process_weeks"] == 4 and content["process_weeks_source"] == "job_file"


def test_job_ref_with_slug_in_job_id(pace_ws):
    content, _ = pace_check(TODAY, "", "core-works/server")
    assert content["process_weeks"] == 4


def test_existing_job_without_weeks_uses_company_row(pace_ws):
    f = pace_ws / "companies" / "core-works" / "jobs" / "server.md"
    f.write_text(f.read_text(encoding="utf-8").replace("process_weeks: 4\n", ""), encoding="utf-8")
    content, art = pace_check(TODAY, "core-works", "server", process_weeks=2)
    assert content["process_weeks_source"] == "timeline_table" and content["process_weeks"] != 2
    assert "companies/core-works/company.md" in art["evidence"]


@pytest.mark.parametrize("args", [
    {"job_id": "server", "company_slug": "nope"},
    {"job_id": "ghost", "company_slug": "core-works"},
    {"process_weeks": -1},
])
def test_bad_timeline_input_is_error(pace_ws, args):
    content, art = pace_check(TODAY, **args)
    assert "error" in content and art is None


@pytest.mark.parametrize("pace_kw, gate_kw", [
    ({"process_weeks": 3, "company_type": "startup"}, {"job_id": "", "deadline": "2026-12-20", "process_weeks": 3, "company_type": "startup"}),
    ({"company_type": "large"}, {"job_id": "", "deadline": "2026-12-20", "process_weeks": None, "company_type": "large"}),
    ({"company_slug": "core-works", "job_id": "server", "process_weeks": 9}, {"job_id": "core-works/server"}),
])
def test_same_weeks_as_gatekeeper(pace_ws, pace_kw, gate_kw):
    content, _ = pace_check(TODAY, **pace_kw)
    assert content["process_weeks"] == _gate_weeks(today=TODAY, **gate_kw)


def test_tool_schema_has_timeline_args():
    from agent.subagents.tools import make_tools
    args = make_tools()["compute_pace_tool"].args
    assert {"process_weeks", "company_type"} <= set(args)
