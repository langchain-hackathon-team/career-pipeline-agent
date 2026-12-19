#!/usr/bin/env python3
"""PostToolUse hook (CPA-44): remind the prompt-change rules when a prompt file is edited. Warns only, never blocks."""
import json
import sys

PROMPT_FILES = ("src/agent/prompts.py", "workspace/AGENTS.md")
SKILLS = "workspace/skills/"

MESSAGE = (
    "프롬프트 파일을 고쳤습니다: {path}\n"
    "CPA-44 프롬프트 관리 규칙 (/prompt-change 스킬):\n"
    "1. prompts.py docstring의 '변경:' 줄을 오늘 날짜·CPA 번호·이유로 고친다. 모델이 읽는 문장(상수·AGENTS.md·SKILL.md)에는 이슈 번호·변경 줄을 쓰지 않는다\n"
    "2. 공통 가드레일(prompts.GUARDRAILS)을 지우거나 바꾸지 않는다 → pytest tests/test_prompts.py\n"
    "3. PR 전에 CALENDAR_SYNC=off python -m agent.scenarios --env .env 로 회귀를 돌려 runs/<시각>/summary.md를 PR 설명에 붙인다"
)


def main() -> int:
    data = json.load(sys.stdin)
    path = (data.get("tool_input") or {}).get("file_path") or ""
    rel = path.replace("\\", "/")
    if not (rel.endswith(PROMPT_FILES) or (SKILLS in rel and rel.endswith("/SKILL.md"))):
        return 0
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                             "additionalContext": MESSAGE.format(path=path)}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
