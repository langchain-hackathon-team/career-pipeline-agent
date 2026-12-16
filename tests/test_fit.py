"""핏 채점 (CPA-19 옵션 B): 요건 찾기·판정은 LLM, 원문 대조와 점수 합산은 코드."""
import pytest
from langchain_core.messages import AIMessage

from test_subagents import call, main_agent, scripted, task_results, with_models, ws  # noqa: F401 (ws는 픽스처)
from agent import prompts
from agent.subagents import build_subagents, reports
from agent.subagents.hooks import DEFAULT_WEIGHTS, fit_weights, score_items

JOB = "/companies/core-works/jobs/server.md"


@pytest.fixture
def fit_ws(ws, monkeypatch):
    monkeypatch.setenv("CPA_WORKSPACE", str(ws))
    return ws


def item(id_, kind, requirement, match, resume_line=""):
    return {"id": id_, "kind": kind, "requirement": requirement, "match": match, "resume_line": resume_line}


GOOD = [
    item("R1", "required", "Java와 Spring(Spring Boot) 기반 웹 애플리케이션 개발 경험 (개인·팀 프로젝트, 인턴 포함)", "full",
         "주문 조회 API 평균 응답 1.2초 → 0.4초 단축 (N+1 쿼리 제거, 복합 인덱스 추가)"),
    item("R2", "required", "- Git을 이용한 협업 경험", "partial", "GitHub Actions로 PR 단위 빌드·테스트 자동화 구성"),
    item("P1", "preferred", "Kafka 등 메시지 큐를 활용한 비동기 처리 경험", "partial",
         "WebSocket 1:1 채팅 구현, 알림을 Kafka로 비동기 처리 (Kafka 입문)"),
    item("E1", "experience", "입고·출고·재고 관리 기능의 백엔드 API 설계 및 개발", "none"),
]


def _run(ws, items, score=99):
    fit = {"status": "OK", "reason": "", "evidence": [{"path": JOB.lstrip("/"), "excerpt": "공고"}],
           "job_path": JOB, "score": score, "items": items, "missing": ["LLM이 쓴 값"]}
    jd = scripted(call("FitReport", fit, "j1"))
    main = scripted(call("task", {"subagent_type": "jd-analyst", "description": JOB}, "m1"), AIMessage(content="끝"))
    result = main_agent(ws, with_models(build_subagents(), {"jd-analyst": jd}), main).invoke(
        {"messages": [{"role": "user", "content": "fit"}]})
    return reports.FitReport.model_validate_json(task_results(result)[0].content)


def test_weights_come_from_skill_table(fit_ws):
    assert fit_weights() == DEFAULT_WEIGHTS          # 설명용 표는 건너뛰고 가중치 표만 읽는다
    p = fit_ws / "skills" / "fit-scoring" / "SKILL.md"
    p.write_text(p.read_text(encoding="utf-8").replace("| 필수 요건 가중치 | 3 |", "| 필수 요건 가중치 | 5 |"), encoding="utf-8")
    assert fit_weights()["required"] == 5


def test_score_math():
    items = [reports.RequirementMatch(**i) for i in GOOD]
    # 가중치 3+3+1+1 = 8, 얻은 값 3·1 + 3·0.5 + 1·0.5 + 1·0 = 5 → 62.5 → 62 (반올림: 짝수 쪽)
    assert score_items(items, DEFAULT_WEIGHTS) == round(100 * 5 / 8)


def test_code_overwrites_score_and_missing(fit_ws):
    out = _run(fit_ws, GOOD)
    assert out.status == "OK"
    assert out.score == round(100 * 5 / 8)            # LLM이 쓴 99는 버린다
    assert len(out.missing) == 3 and "LLM이 쓴 값" not in out.missing
    assert [i.match for i in out.items] == ["full", "partial", "partial", "none"]   # 글머리표 '- '는 대조에서 무시


def test_requirement_not_in_jd_becomes_none(fit_ws):
    fake = item("R9", "required", "Rust 기반 시스템 개발 경험 3년 이상", "full", "Java 17")
    out = _run(fit_ws, GOOD + [fake])
    r9 = [i for i in out.items if i.id == "R9"][0]
    assert r9.match == "none"
    assert any("R9: 요건 문장이 공고 원문에 없음" in e.excerpt for e in out.evidence)


def test_hallucinated_resume_line_becomes_none(fit_ws):
    bad = [dict(GOOD[0], resume_line="대규모 트래픽 MSA 전환을 주도함")] + GOOD[1:]
    out = _run(fit_ws, bad)
    assert out.items[0].match == "none" and out.items[0].resume_line == ""
    assert any("근거 줄이 이력서에 없음" in e.excerpt for e in out.evidence)


def test_no_items_is_need_info(fit_ws):
    assert _run(fit_ws, []).status == "NEED_INFO"


def test_prompts_have_single_source():
    names = {"intake": "INTAKE", "gatekeeper": "GATEKEEPER", "jd-analyst": "JD_ANALYST",
             "strategist": "STRATEGIST", "writer": "WRITER"}
    for s in build_subagents():
        key = names[s["name"]]
        assert s["system_prompt"] is getattr(prompts, f"{key}_PROMPT")
        assert s["description"] is getattr(prompts, f"{key}_DESCRIPTION")


def test_skills_are_filled():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "workspace" / "skills"
    for name in ("fit-scoring", "interview-prep"):
        text = (root / name / "SKILL.md").read_text(encoding="utf-8")
        assert "내용을 채웁니다" not in text and len(text) > 500
