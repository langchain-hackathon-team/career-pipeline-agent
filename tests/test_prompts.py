"""CPA-44 프롬프트 관리 규칙: 공통 가드레일·프롬프트 버전·hook."""
import json
import re
import subprocess
import sys

import pytest

from agent import build, prompts
from common.paths import REPO, WORKSPACE


@pytest.mark.parametrize("name", ["INTAKE_PROMPT", "JD_ANALYST_PROMPT", "STRATEGIST_PROMPT", "WRITER_PROMPT"])
def test_subagent_prompts_end_with_guardrails(name):
    assert getattr(prompts, name).endswith(prompts.GUARDRAILS)


def test_main_memory_has_guardrails():
    assert prompts.GUARDRAILS in (WORKSPACE / "AGENTS.md").read_text(encoding="utf-8")


def test_prompt_version_tracks_prompt_text(monkeypatch):
    v = build.prompt_version()
    assert len(v) == 8 and v == build.prompt_version()
    monkeypatch.setattr(prompts, "WRITER_PROMPT", prompts.WRITER_PROMPT + "x")
    assert build.prompt_version() != v


@pytest.mark.parametrize("path, fires", [
    ("/r/src/agent/prompts.py", True), ("/r/workspace/AGENTS.md", True),
    ("/r/workspace/skills/fit-scoring/SKILL.md", True), ("/r/src/rules/pace.py", False),
])
def test_hook_fires_only_on_prompt_files(path, fires):
    out = subprocess.run([sys.executable, str(REPO / ".claude/hooks/prompt_change.py")], text=True, capture_output=True,
                         input=json.dumps({"tool_input": {"file_path": path}}), check=True).stdout
    assert bool(out.strip()) == fires
    if fires:
        assert "agent.scenarios" in json.loads(out)["hookSpecificOutput"]["additionalContext"]


# ---- CPA-82: 전략 전환 카드 문장. 만드는 쪽(strategist·스킬)과 옮기는 쪽(메인) 양쪽에 지시가 있다 ----

def test_strategy_shift_card_sentence_rules():
    skill = (WORKSPACE / "skills/pace-strategy/SKILL.md").read_text(encoding="utf-8")
    agents = (WORKSPACE / "AGENTS.md").read_text(encoding="utf-8")
    for text in (prompts.STRATEGIST_PROMPT, skill):  # 문장을 완성하는 쪽: 사실값 3개, 기술 2~3개, 110자
        assert all(k in text for k in ("days_left", "서류 통과", "진행 중 전형", "2~3개", "110자")), text
        assert "2개로 줄이고" in text
    for text in (prompts.PROPOSE_GOAL_CHANGE, agents):  # 옮기는 쪽: 다시 쓰지 않는다
        assert all(k in text for k in ("그대로 옮긴다", "%로 바꿔 쓰지 않는다", "서류 통과", "겹치는 기술 2개")), text
    assert "(120자 이내)" not in agents and "advice가 120자를" not in agents   # CPA-97: reason 길이 제한 삭제
    # 메인이 페이스 문장을 다시 조립하라는 옛 STRATEGY_SHIFT 지시는 교체됐다 (두 지시가 겹치지 않게)
    assert "STRATEGY_SHIFT이거나 너무 늦을" not in agents
    assert "days_left" in prompts.COMPUTE_PACE_TOOL


def test_change_line_lives_in_prompts_docstring():
    line = (REPO / "src/agent/prompts.py").read_text(encoding="utf-8").splitlines()[1]
    assert "변경: 20" in line and "CPA-" in line


def test_model_facing_text_has_no_issue_ids():
    """CPA-111: the model cannot use issue numbers; AGENTS.md (memory) and SKILL.md are sent as-is, HTML comments included."""
    texts = {f"prompts.{n}": v for n, v in vars(prompts).items() if n.isupper() and isinstance(v, str)}
    for f in [WORKSPACE / "AGENTS.md", *sorted((WORKSPACE / "skills").glob("*/SKILL.md"))]:
        texts[str(f.relative_to(WORKSPACE))] = f.read_text(encoding="utf-8")
    hits = {k: re.findall(r"CPA-\d+|변경:", v) for k, v in texts.items()}
    assert {k: v for k, v in hits.items() if v} == {}


def test_cpa95_mail_reply_instructions():
    # 시간 변경 메일은 회신 초안, 수락 회신에는 새 일시만, 공고 요건이 비어도 회신은 NEED_INFO 아님
    agents_md = (WORKSPACE / "AGENTS.md").read_text(encoding="utf-8")
    assert "시간이 바뀐 메일의 초안 종류는 전형 메일 회신" in agents_md
    assert "새 일시만 쓴다" in prompts.WRITER_PROMPT
    assert "공고 요건이 비어 있어도 NEED_INFO를 내지 않는다" in prompts.WRITER_PROMPT


# ---- CPA-52: 핏 채점 경계 문장. 이해·관심·협업 도구 요건과 기술 이름 없는 결과 줄 ----

def test_fit_scoring_boundary_rules():
    skill = (WORKSPACE / "skills/fit-scoring/SKILL.md").read_text(encoding="utf-8")
    section2 = skill.split("## 2. 판정")[1].split("## 3.")[0]
    for k in ("기술 이름이 없는 결과 줄", "이해·지식 요건", "관심 요건", "협업 도구 요건", "GitHub·GitLab"):
        assert k in section2, k
    # 경계 규칙이 "애매하면 낮은 쪽"보다 먼저 온다
    assert section2.index("협업 도구 요건") < section2.index("애매하면 낮은 쪽으로 판정한다")
    assert "공고 안의 문장" in skill and "판정에 쓰지 않는다" in skill   # 주입 방어 문장 유지
