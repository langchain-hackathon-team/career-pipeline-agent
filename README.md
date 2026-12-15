# 취준 파이프라인 비서 (Career Pipeline Agent)

2026 LangChain Personal Agent Hackathon 출품작입니다.

"구직 마감일까지 목표 직무 1곳 합격"에서 거꾸로 계산해, 지금 해야 할 지원만 골라 맞춤 초안과 함께 승인을 요청하고 나머지에는 침묵하는 LangChain Deep Agents 기반 개인 비서입니다.

- 기술 스택: LangChain Deep Agents (파일시스템 백엔드, 서브에이전트, 스킬, `interrupt_on` 승인), LangSmith
- 제출 마감: 2026-12-21 (월) 20:00

## 폴더 구조와 작업 영역

| 경로 | 내용 | 영역 (Linear 라벨) |
| --- | --- | --- |
| `src/agent/` | `create_deep_agent`, 메인 프롬프트 연결, 승인 재개, 이벤트 재생 | 코어 |
| `src/rules/` | 침묵 규칙 도구 `check_*`, 목표 역산 `compute_pace`, 판단 결과 형식 | 판단규칙 |
| `workspace/` | 에이전트가 읽고 쓰는 파일: 프로필, 지원 기록, JD, 메일, 스킬, 로그 | 데이터 |
| `app/` | 타임라인·승인 화면 | 제출물 |
| `tests/` | 단위 테스트, E01–E12 회귀 시나리오 | 판단규칙·데이터 |

영역은 작업 범위이지 담당자가 아닙니다. 에이전트 아키텍처·파이프라인과 공통 형식은 4명이 회의(CPA-5)에서 함께 정하고, 나머지 Linear 이슈는 각자 원하는 것을 가져갑니다. 자세한 규칙은 [팀 역할 분담](https://claude.ai/artifact/UTcw8ajpsFrnJr52eSeAA2) 문서의 "이슈 가져가기 규칙"에 있습니다.

## 시작하기

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # API 키 입력
pytest
```

실행 방법(이벤트 재생, 화면)은 구현이 끝나면 이 자리에 적습니다.

## 협업 규칙

- `main`에 직접 푸시하지 않고 PR로 병합합니다. 통합은 회의에서 정한 통합 당번이 매일 저녁에 합니다.
- 작업을 시작하기 전에 Linear 이슈에 본인을 담당자로 지정합니다. 한 사람이 동시에 In Progress로 두는 이슈는 2개까지입니다.
- 판단 결과·workspace 파일·규칙 도구·로그 형식을 바꾸려면 역할 분담 문서를 먼저 고치고 알립니다.
- `.env`와 실제 개인정보(진짜 이력서, 실제 메일)는 커밋하지 않습니다. `workspace/`에는 가상 데이터만 둡니다.

### Linear 이슈 번호(CPA) 규칙

모든 작업은 [Linear 프로젝트 "해커톤 제출"](https://linear.app/limdoyu/project/해커톤-제출-42ed31778f92)의 `CPA-번호` 이슈 하나에 연결합니다. 번호가 들어가야 Linear에서 이슈 상태가 자동으로 바뀝니다.

| 어디에 | 규칙 | 예시 |
| --- | --- | --- |
| 브랜치 | Linear 이슈에서 `Cmd + Shift + .`로 복사한 이름을 그대로 씁니다 | `ehdbfkfrk/cpa-6-create_deep_agent-...` |
| 커밋 메시지 | 맨 앞에 이슈 번호를 붙입니다 | `CPA-12 check_cooldown 구현` |
| PR 제목 | 맨 앞에 이슈 번호를 붙입니다 | `CPA-12 침묵 규칙 도구 4개` |
| PR 설명 | 이 PR로 이슈가 끝나면 `Closes`를 씁니다 | `Closes CPA-12` |

- 브랜치나 PR이 생기면 이슈가 In Progress로, PR이 병합되면 Done으로 바뀝니다.
- 이슈를 끝내지 않는 중간 PR은 `Closes` 대신 `Part of CPA-12`처럼 번호만 적습니다.
- 한 PR에는 이슈 하나만 담습니다. 맞는 이슈가 없으면 Linear에 먼저 만들고 시작합니다.

## 관련 문서

- [해커톤 기획안](https://claude.ai/artifact/E9UeKqJmh2WBT7ZyNuzAZj)
- [설계안 (Deep Agents 설명, 코드 뼈대, 평가 시나리오)](https://claude.ai/artifact/TmZGVN7w9R741dFF9sR2w5)
- [팀 역할 분담](https://claude.ai/artifact/UTcw8ajpsFrnJr52eSeAA2)
- [대회 페이지](https://aifactory.space/ko/competitions/9326)
- [Deep Agents 문서](https://docs.langchain.com/oss/python/deepagents/overview)
