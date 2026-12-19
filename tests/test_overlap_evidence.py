"""CPA-98: strategist의 겹치는 기술을 코드가 공고·이력서 원문과 대조해 근거 줄을 붙인다 (S3-2 근거 충실도)."""
import pytest
from langchain_core.messages import AIMessage

from test_subagents import call, main_agent, scripted, task_results, with_models
from agent import prompts
from agent.subagents import build_subagents, reports
from agent.subagents.hooks import skill_line
from common.paths import WORKSPACE
from evals import dataset

TODAY = "2027-01-13"
SKILLS = ["Python", "PyTorch", "모델 서빙"]
GOOD = "목표일까지 16일 남았고, 서류 통과 1건에 진행 중인 전형이 없어요. Python·PyTorch·모델 서빙이 겹치는 ML Engineer, MLOps까지 넓혀 볼까요?"


@pytest.fixture
def s3a(tmp_path):
    ws = dataset.prepare("S3A", tmp_path / "ws")
    dataset.deliver("S3A", "s3-1", ws)
    return ws


def _report(**over):
    base = {"status": "OK", "reason": "", "evidence": [{"path": "my/goal.md", "excerpt": "target_role: AI Engineer"}],
            "role_relation": "other", "verdict": "STRATEGY_SHIFT", "advice": GOOD,
            "proposed_roles": ["ML Engineer", "MLOps"], "overlap_skills": SKILLS}
    return {**base, **over}


def _run(ws, report, *, read=("/inbox/s3-1.md",)):
    msgs = [call("read_file", {"file_path": p}, f"r{i}") for i, p in enumerate(read)]
    msgs += [call("compute_pace_tool", {"today": TODAY, "company_slug": "", "job_id": ""}, "s0"),
             call("StrategyReport", report, "s1")]
    main = scripted(call("task", {"subagent_type": "strategist", "description": "s3-1"}, "m1"), AIMessage(content="끝"))
    result = main_agent(ws, with_models(build_subagents(ws), {"strategist": scripted(*msgs)}), main).invoke(
        {"messages": [{"role": "user", "content": "s3-1"}]})
    return reports.StrategyReport.model_validate_json(task_results(result)[0].content)


def _excerpts(r, path):
    return [e.excerpt for e in r.evidence if e.path.lstrip("/") == path]


def test_each_skill_gets_job_line_and_resume_line(s3a):
    r = _run(s3a, _report())
    assert r.status == "OK" and r.verdict == "STRATEGY_SHIFT" and r.advice == GOOD
    job = _excerpts(r, "inbox/s3-1.md")
    assert "Python 개발 경험" in job and "PyTorch 사용 경험" in job
    assert any("모델 서빙" in j for j in job)
    resume = _excerpts(r, "my/resume.md")
    assert len(resume) >= 2 and all(any(s.casefold() in x.casefold() for x in resume) for s in SKILLS)


def test_skill_not_in_job_is_kept_and_noted(s3a):
    r = _run(s3a, _report(overlap_skills=SKILLS + ["Kubernetes"]))
    assert r.overlap_skills == SKILLS + ["Kubernetes"]                     # 문장과 어긋나지 않게 빼지 않는다
    assert "겹치는 기술 Kubernetes: 공고에서 찾지 못함" in _excerpts(r, "inbox/s3-1.md")


def test_no_job_read_adds_resume_lines_only(s3a):
    r = _run(s3a, _report(), read=())
    assert not _excerpts(r, "inbox/s3-1.md") and _excerpts(r, "my/resume.md")


def test_not_strategy_shift_is_untouched(s3a):
    r = _run(s3a, _report(role_relation="target", verdict="ok", overlap_skills=[], proposed_roles=[], advice=""))
    assert [e.path for e in r.evidence if not e.excerpt.startswith("compute_pace_tool")] == ["my/goal.md"]


def test_runs_after_user_rejected_conversion(s3a):
    # 직무 확장을 거절한 기록이 있으면 PaceFromTool이 USER_REJECTED로 바꾸고, 이 훅은 그 뒤라 근거를 붙이지 않는다
    from datetime import date
    from agent.executor import record_rejection
    record_rejection(s3a, "s3-0", "propose_goal_change", {"add_roles": ["ML Engineer"]}, "넓히지 않아요", date(2027, 1, 12))
    r = _run(s3a, _report())
    assert r.verdict == "USER_REJECTED"
    assert not _excerpts(r, "inbox/s3-1.md")


@pytest.mark.parametrize("text,skill,expect", [
    ("- Go 개발 경험\n- Google Cloud", "Go", "Go 개발 경험"),
    ("- Google Cloud 경험", "Go", None),
    ("기술: python, pytorch", "PyTorch", "기술: python, pytorch"),
    ("---\ntitle: Python 공고\n---\n본문", "Python", None),     # frontmatter 제목은 근거 줄이 아니다
    ("## Python\n- 없음", "Python", None),                         # 제목 줄은 건너뛴다
])
def test_skill_line(text, skill, expect):
    assert skill_line(text, skill) == expect


def test_prompts_ask_for_resume_overlap_and_lines():
    assert "/my/resume.md를 읽고" in prompts.STRATEGIST_PROMPT
    assert "이력서에도 있는 것" in prompts.STRATEGIST_PROMPT
    skill = (WORKSPACE / "skills" / "pace-strategy" / "SKILL.md").read_text(encoding="utf-8")
    assert "이력서(`my/resume.md`)에도 있어" in skill   # 모델이 읽는 스킬에는 이슈 번호를 쓰지 않는다
