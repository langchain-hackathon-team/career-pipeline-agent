---
task: CPA-98
owner: 전민기
status: approved
---

# CPA-98 전략 전환 카드의 겹치는 기술에 JD·이력서 발췌 근거 남기기 (2차 P1-3, S3-2)

## Goal
- 완료 기준 (Linear 이슈 그대로)
  - `python -m evals run S3A -k 3 --env .env`에서 S3-2가 2점(충실도 중앙값 ≥ 0.9)
  - S3-1·S3-3 유지
- 따르는 기준: eval/README.md 7-4 S3-2·S3-3, CPA-82(전략 전환 카드 근거 수치) Result, CPA-87(규칙 도구 계산값을 코드가 evidence에 붙이기, Addie 님)과 겹치지 않게, /prompt-change(CPA-44), 팀 방향(문장은 LLM, 코드는 산수·검증)
- Baseline (main 98a15d5, pytest 590 passed)
  - 2차 평가: S3-2는 main·CPA-92(메인 고정분 축소) 모두 1점. 코드 검사(사실값 3개)는 통과, 심판 충실도 0.7–0.9
  - **심판이 보는 근거**(`src/evals/judge.py:111-122` `_contexts`): 이벤트 원문 + expected의 facts + `Decision.evidence` **경로마다 파일 전체**. excerpt 문장은 심판에게 가지 않는다. 그래서 "발췌를 남기는 것" 자체는 점수를 바꾸지 않고, **경로가 들어가는지와 어떤 주장을 하는지**가 점수를 정한다
  - 채점 문장(`src/evals/record.py:132-137` claims): Decision.reason + 승인 카드 인자 JSON 전부
  - 기술 이름은 뒷받침된다: 이벤트 `eval/scenarios/S3A/inbox/s3-1.md` 자격 요건에 Python·PyTorch·모델 서빙이 그대로 있다
  - 이력서도 이미 근거에 들어갈 가능성이 크다: jd-analyst가 evidence에 `/my/resume.md`를 적고(`src/agent/prompts.py:70`), 메인은 서브에이전트 evidence를 모은다(AGENTS.md). 그러면 "겹친다"는 관계도 이력서로 확인된다
  - 원문으로 확인되지 않는 주장 후보 (Fable 검토에서 찾음)
    1. **거절 문장**: S3A 3-1은 `user: reject`라 Decision.reason에 "제안했지만 거절돼 실행하지 않음"이 들어간다(AGENTS.md 6단계, CPA-77). 거절 사실은 contexts에 없다
    2. 카드 JSON의 직무 목록(`value: ["ML Engineer","MLOps"]`)과 "넓혀 볼까요?" 제안
    3. "목표 직무와 겹치는" 관계(스킬 문구 `workspace/skills/pace-strategy/SKILL.md:63`). strategist는 이력서를 읽지 않고 evidence에 goal.md만 적는다(`prompts.py:92,100`)
    - 주장 8개 안팎 중 1개만 미지원이어도 0.7–0.9 구간이 된다
  - 확인 못 한 것: 2차 실행의 실제 Decision.evidence 경로, reason·카드 원문, 심판이 미지원으로 본 문장(실행 기록이 저장소에 없음). 이것이 없으면 어느 후보가 원인인지 정할 수 없다

## 범위
- 진단: 실제 모델 1회(민기 님)
- 프롬프트(B): src/agent/prompts.py(STRATEGIST_PROMPT 4·6단계), workspace/skills/pace-strategy/SKILL.md(4절 4번). `변경:` 줄 갱신
- 코드(B): src/agent/subagents/hooks.py 새 훅, strategist spec 미들웨어 목록
- 평가(C): src/evals/judge.py(Addie 님 영역, 동의 필요)
- 범위 밖: Decision 형식(rules/schemas.py), CPA-87, CPA-77(거절 뒤 판정)

## Idea
1. 먼저 무엇이 미지원 주장인지 기록으로 특정한다
2. 겹치는 기술 근거가 문제면 strategist 쪽을 고친다(B)
3. 거절 문장이 문제면 에이전트가 아니라 평가 쪽 근거 누락이다(C)

## Option A — 진단 먼저, 그 결과로 B 또는 C (추천)
- 접근: `python -m evals run S3A -k 1 --env .env`(심판 포함)를 한 번 돌려 결과 폴더의 3-1 행에서 Decision.evidence 경로, reason, 카드 인자, 심판 S3-2 코멘트를 본다. 그 결과를 이 plan Baseline에 적고 B·C 중 맞는 쪽만 한다
- 예상 효과: 헛수정을 피한다. 이력서가 이미 근거에 있으면 B는 점수를 못 올린다
- 실질 이점: 판단 정확성 25(근거 충실도)
- 비용·리스크: 진단 1회(S3A 한 번, S5×3보다 작음) + 결과 정리 30분. 실제 수정은 그다음

## Option B — strategist 근거 보강: 프롬프트 + 원문 대조 훅
- 접근
  - STRATEGIST_PROMPT 4단계: STRATEGY_SHIFT면 공고 파일과 `/my/resume.md`를 읽고, overlap_skills는 공고 요건 중 이력서에도 있는 기술 2개 이상. 6단계: 기술마다 (공고 경로, 그 줄), (`my/resume.md`, 그 줄)을 evidence로
  - `OverlapEvidence` 훅(검증만 함): overlap_skills마다 공고 원문과 이력서에서 그 표기를 찾아 줄을 Evidence로 붙인다. 공고 경로는 strategist의 read_file 호출 기록에서 찾는다(새 공고는 task에 이벤트 경로가 없으므로 AGENTS.md 3단계에 "strategist에도 이벤트 경로를 넘긴다"를 추가). 훅에는 workspace를 넘긴다
  - 공고에 없는 기술은 빼지 않고 evidence에 "공고에서 찾지 못함"만 남긴다(advice와 어긋나지 않게). 두 글자 이하 표기("Go", "R")는 단어 경계로만 찾는다
  - after_agent는 미들웨어 목록 역순으로 돈다. PaceFromTool(USER_REJECTED 전환) 다음에 돌도록 목록에서는 그 앞에 둔다
  - 카드 문장 형태("… 겹치는 ML Engineer, MLOps까지")는 S3-3(`SKILL_OVERLAP`)을 위해 그대로 둔다
- 예상 효과: 3번 후보가 원인이면 S3-2 1 → 2점. 경로를 코드가 보장해 실행마다 흔들리지 않음
- 비용·리스크: 3.5시간. 1·2번 후보가 원인이면 효과 없음

## Option C — 평가 근거 보강: 심판 contexts에 승인·거절 기록 추가 (Addie 님 동의 필요)
- 접근: `_contexts`에 그 단계의 승인 결정(승인·거절과 사유)을 한 덩어리로 넣는다. "거절돼 실행하지 않음"이 근거를 갖는다
- 예상 효과: 1번 후보가 원인이면 S3-2 1 → 2점. 에이전트 코드 변경 없음
- 실질 이점: 평가 신뢰도(같은 문제가 거절 단계가 있는 모든 faithfulness 항목에 있음)
- 비용·리스크: 1시간. 평가 코드라 Addie 님 영역이다. 점수를 맞추려고 평가를 바꾸는 것처럼 보일 수 있어 근거(사용자가 실제로 거절한 사실)를 PR에 적어야 한다

## Recommendation
A. 미지원 주장 후보가 셋이고 실행 기록이 없어 지금 고치면 헛수정일 수 있다. 진단 1회로 원인을 정한 뒤, 겹치는 기술이면 B, 거절 문장이면 C(Addie 님께 제안)로 간다. 마감이 급하면 진단과 함께 B의 프롬프트 부분만 먼저 준비해 둔다.

## Verify
- [x] 세 옵션이 실제로 다르다 (진단 후 선택 / strategist 근거 보강 / 평가 근거 보강)
- [x] 기술 고르기·문장은 LLM, 원문에 있는지 대조만 코드(B)
- [x] 근거 경로가 Decision.evidence까지 남는다
- [x] 외부 행동 승인 그대로(propose_goal_change 카드)
- [x] 공통 형식 변경 없음(Evidence path·excerpt, StrategyReport 필드 그대로)
- [x] 더 단순한 대안 검토함
- 측정
  - 진단 (민기 님): `python -m evals run S3A -k 1 --env .env` → 결과 폴더의 3-1 행(decision.evidence, reason, approvals, judge S3-2 comment)을 이 plan에 붙인다
  - 단위 (B, 모델 호출 없음)
    1. S3A workspace에서 overlap_skills ["Python","PyTorch","모델 서빙"] → 공고 줄 3개 + 이력서 줄 붙음
    2. 공고에 없는 기술 → 빼지 않고 "찾지 못함" evidence
    3. "Go" 같은 짧은 표기가 "Google"에 걸리지 않음
    4. USER_REJECTED로 바뀐 Report는 훅이 건드리지 않음(순서 테스트), STRATEGY_SHIFT가 아니면 그대로
    5. test_prompts.py, 전체 pytest
  - 실제 모델 (민기 님)
    1. `python -m evals run S3A -k 3 --env .env` → S3-2 2점, S3-1·S3-3 유지
    2. `CALENDAR_SYNC=off python -m agent.scenarios E05 E11 --env .env`, PR 직전 `CALENDAR_SYNC=off python -m agent.scenarios --env .env`(E01–E14)
리뷰: Fable 5.2 (2026-12-19) 수정 후 승인. 반영: "이력서 경로 누락" 결론을 미검증으로 내리고 진단을 옵션 A로, 거절 문장·카드 직무 목록을 미지원 후보로 추가, 훅의 공고 경로 얻는 법·workspace 인자·미들웨어 역순·advice 불일치·짧은 표기 오탐·S3-3 유지를 B에 명시

## Decision
옵션 B. 2026-12-19 전민기. 진단(옵션 A) 결과를 본 뒤에도 실행마다 근거가 빠지지 않게 보장하는 쪽을 골랐다.

## Result
- 진단 (main 98a15d5, `runs/eval/20261219-192444`, 심판 없이 1회, 토큰 44만): 3-1 ACT STRATEGY_SHIFT. 카드 문장은 스킬 좋음 예시와 같다. Decision.evidence에 공고 줄 2개(`inbox/s3-1.md`)와 이력서 줄 1개(`my/resume.md`)가 이미 있다. "거절돼 실행하지 않음"은 reason이 아니라 summary에만 있어 채점 대상이 아니다. 코드 채점 S3-1·2·5·6·7 모두 2점, 심판 점수는 없음
- 변경
  - src/agent/subagents/hooks.py `OverlapEvidence`: STRATEGY_SHIFT면 overlap_skills마다 strategist가 읽은 공고와 `my/resume.md`에서 그 표기가 있는 줄을 evidence로 붙인다. 공고에 없는 기술은 빼지 않고 "공고에서 찾지 못함"만 남긴다. 두 글자 이하 영문 표기는 단어 경계로만 찾는다
  - src/agent/subagents/strategist.py: 미들웨어 목록에서 PaceFromTool 앞(after_agent는 역순이라 USER_REJECTED 전환 뒤에 돈다)
  - STRATEGIST_PROMPT 4·6단계, pace-strategy SKILL.md 4절 4번: 겹치는 기술은 공고 요건 중 이력서에도 있는 것, 기술마다 공고 줄·이력서 줄 근거. `변경:` 줄
  - tests/test_overlap_evidence.py 11개 (훅을 빼면 3개 실패)
- pytest 601 passed (main 590 + 11)
- 실제 모델(민기 님): `python -m evals run S3A -k 3 --local --no-judge --env .env` 뒤 새 심판으로 `python -m evals score <결과 폴더> --env .env` → S3-2 2점, S3-1·S3-3 유지. `CALENDAR_SYNC=off python -m agent.scenarios --env .env`
