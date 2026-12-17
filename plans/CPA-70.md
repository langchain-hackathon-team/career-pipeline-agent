---
task: CPA-70
owner: 전민기
status: approved
---

# CPA-70 페이스 계산 보정: 새 공고 전형 기간 반영 + "비현실적" 알림 과다

## Goal
- 완료 기준
  - 새 공고의 전형 기간(EventFacts.process_weeks)이 gatekeeper(check_timeline)와 strategist(compute_pace_tool)에서 같은 값으로 쓰인다
  - 지원 제안(FIT) 카드마다 "목표 기간이 현실적이지 않다"는 같은 경고가 첫 문장에 붙지 않는다
  - 페이스 경고가 판단에 영향을 줄 때(STRATEGY_SHIFT, too_late)는 지금처럼 앞에 쓴다 (CPA-39: 비현실적 목표는 알린다)
- 따르는 기준: CPA-39(목표 기간 비현실 알림, 알림 피로 줄이기), CPA-40(판단은 LLM, 산술은 코드), 12/17 점검 M1·M2
- Baseline (PR #38 cpa-s3-strategist f894139 위, 298 passed)
  - M1: `compute_pace_tool(today, company_slug, job_id)`에 전형 기간 인자가 없다. 새 공고는 회사 폴더가 없어 `expected_weeks(None, "unknown")` → hiring-timeline 표 unknown 행 6주.
    run_gate는 `process_weeks`·`company_type`을 받아 같은 공고를 3주로 본다. 같은 이벤트에서 두 서브에이전트의 전형 기간이 다름
  - M2: 기본 데이터(확신도 0.8, 주 3건, 통과율 가정 0.3×0.4×0.6)면 필요 22건, 진행 중 3건 → 남은 19건.
    오늘 12/14 기준 남은 10주에서 전형 4주면 주 3.2건, 6주면 4.8건 → 둘 다 unrealistic (3주여야 tight 2.7건)
    - 계산 자체는 가정대로 맞다. 문제는 STRATEGIST_PROMPT 4번 "unrealistic·too_late면 첫 문장에 그것부터"가 모든 공고 카드에 같은 경고를 붙이는 것
  - 민감도 (남은 10주, 진행 중 3건)

    | 확신도 | 전형 | 주 3건 | 주 5건 |
    | --- | --- | --- | --- |
    | 0.8 | 3주 | tight 2.7 | relaxed |
    | 0.8 | 4주 | unrealistic 3.2 | relaxed |
    | 0.8 | 6주 | unrealistic 4.8 | tight |
    | 0.7 | 4주 | relaxed 2.3 | relaxed |
    | 0.7 | 6주 | unrealistic 3.5 | relaxed |

## 범위
- 서브에이전트·도구: subagents/tools.py(pace_check·compute_pace_tool), prompts.py(STRATEGIST_PROMPT·COMPUTE_PACE_TOOL), workspace/skills/pace-strategy/SKILL.md, tests/test_strategy.py
- 메인 지시문 한 줄: workspace/AGENTS.md 3번 단계의 strategist 입력에 "새 공고면 EventFacts의 process_weeks·company_type" 추가 (사용자가 AGENTS.md 수정 가능 확인, 12/17) + docs/subagents-spec.md 입력 표
- 범위 밖: rules/pace.py 산술, 페르소나 데이터(my/goal.md), 통과율 가정값 — 바꾸려면 팀 합의(옵션 C)

## Idea
1. 전형 기간 우선순위를 gatekeeper와 똑같이 맞춘다: 공고 파일 process_weeks → task로 받은 process_weeks → 회사 유형 표(task의 company_type) → 기본값. 이미 있는 `checks.expected_weeks`를 그대로 쓴다
2. 페이스 숫자는 정직하게 두고, "언제 사용자에게 말할지"만 LLM 지시로 조정한다 (경고를 지우지 않고 자리만 바꿈)

## Option A — 전형 기간 전달 + 경고 자리 조정 (추천)
- 도구: `compute_pace_tool(today, company_slug="", job_id="", process_weeks=None, company_type="")`
  - 전형 기간 우선순위는 gate(check_timeline, checks.py:235-254)와 똑같이:
    - 공고가 회사 폴더에 있으면(job_id, `slug/job` 형식도 허용) 공고 파일 process_weeks → 그 회사 type 표. task 값은 무시
    - 새 공고(job_id 없음)면 task의 process_weeks → task의 company_type 표(비면 unknown)
  - 입력 검증: process_weeks가 음수·정수가 아니면 error (gate와 같음). company_slug·job_id가 있는데 공고를 못 찾으면 error (지금은 조용히 6주)
  - 근거: content에 `process_weeks_source`("job_file"·"event"·"timeline_table") 칸. evidence 경로는 공고 파일 / company.md / hiring-timeline 표 중 실제로 쓴 것
- 지시문
  - STRATEGIST_DESCRIPTION·STRATEGIST_PROMPT 2번: 새 공고면 task의 process_weeks·company_type을 넘긴다
  - AGENTS.md 3번 strategist 입력에 "새 공고면 EventFacts의 process_weeks·company_type" 추가, docs/subagents-spec.md 입력 표, hiring-timeline 스킬 우선순위 문장
- 경고 자리 (STRATEGIST_PROMPT 4번·pace-strategy 2절 표·AGENTS.md reason 규칙)
  - verdict=STRATEGY_SHIFT 또는 pace_verdict=too_late → 지금처럼 advice 첫 문장에 페이스. 메인 reason도 페이스부터
  - verdict=ok이고 unrealistic·tight → advice 마지막에 사실 한 문장 ("목표일까지 주 N건씩 지원해야 해요"). "비현실적" 단정은 쓰지 않는다. 메인 reason은 지원 이유가 먼저, 페이스 사실은 남는 자리에만
  - relaxed → 페이스 문장 없음
  - 근거: pace-strategy 스킬 2절 "unrealistic → 목표 기간이 현실적이지 않음(CPA-39)"을 바꾸는 것. CPA-39 문서 원문은 "목표 역산 결과가 Capacity 안에 드는지"(15행)까지만 있어 단정 문구 자체가 팀 기준은 아님
- 결과: 새 공고 3주 공고는 tight로 바뀜(gate와 일치). 지원 카드의 반복 경고가 사실 한 문장으로 줄어듦. 숫자·판정 값은 Report와 Decision.summary에 남음
- 비용: 3시간. 테스트: 아래 Verify

## Option B — 전형 기간 전달만 (M1만)
- A의 도구·지시문 변경만. 경고 자리는 그대로
- 결과: gate·pace 불일치는 해결. 기본 데이터에서 4주 이상 공고는 여전히 매 카드 첫 문장에 "비현실적"
- 비용: 1~2시간

## Option C — A + 가정값 재조정 (팀 합의 필요)
- A에 더해 my/goal.md confidence_target 0.8 → 0.7 (또는 weekly_capacity 3 → 5)
- 결과: 기본 데이터에서 4주 공고 relaxed, 6주 공고만 unrealistic. 데모가 자연스러워짐
- 비용: 코드 30분 + 합의. 페르소나 데이터는 팀 공용이라 다른 시나리오 기대값(S1·S2·S3)과 테스트(test_pace_check_on_base_workspace 등)가 바뀜. 숫자를 데모에 맞게 고친다는 인상

## Recommendation
A. 산술과 데이터는 그대로 두고(정직한 숫자), 불일치 버그(M1)는 코드로, 알림 피로(M2)는 LLM 지시로 푼다. B는 데모 카드의 반복 경고가 남고, C는 팀 데이터를 바꿔야 해서 마감 전 합의 비용이 크다. C의 가정값 문제는 회의 안건으로 올린다.

## Verify
- [x] 세 옵션이 실제로 다르다 (도구+문장 자리 / 도구만 / 데이터까지)
- [x] 정답이 하나인 것(전형 기간 우선순위, 산술)은 코드, 언제 말할지는 LLM
- [x] 근거: 쓴 전형 기간의 출처가 evidence에 남음
- [x] 외부 행동 승인 그대로
- [x] 공통 형식: Decision·GateResult·StrategyReport 칸 변화 없음. 도구 인자 2개 추가는 subagents-spec에 반영
- 측정
  - 단위
    - 새 공고 process_weeks=3 → 3주, tight(12/14), process_weeks_source=event
    - 같은 입력으로 gate의 TIMELINE "전형 N주"와 pace_check.process_weeks가 같음 (새 공고·기존 공고·공고 파일에 기간 없는 경우)
    - 기존 회사 + 새 공고(company_slug 있음, job_id ""): task company_type 사용 (gate와 같게)
    - 공고 파일 값이 task 값보다 우선 / process_weeks 0·음수 / `job_id="slug/job"` 단독 / 없는 slug·job → error
    - make_tools의 compute_pace_tool 스키마에 새 인자 2개
  - 실제 모델(사용자): `PYTHONPATH=src python -m agent.scenarios E01 --env .env` → Decision.reason 첫 문장이 페이스 경고가 아닌지, `E11`은 여전히 `ACT STRATEGY_SHIFT`
- [x] 더 단순한 대안(B) 검토함
- 리스크: 경고 자리 조정은 프롬프트라 모델이 안 따를 수 있음 → 실제 실행으로 확인. 코드로 강제하는 것(advice 문장 재배치)은 LLM 중심 방향과 맞지 않아 하지 않음
리뷰: Fable 5.2 (2026-12-17) approve with changes → 반영함
  - gate와 우선순위 완전 일치(기존 공고면 task 값 무시), slug/job 형식·없는 공고 오류, 음수 검증, evidence 대신 process_weeks_source 칸
  - 빠진 수정 대상(STRATEGIST_DESCRIPTION, hiring-timeline 스킬, subagents-spec) 추가
  - 카드 문장은 메인 Decision.reason이므로 AGENTS.md reason 규칙도 함께, 확인 대상을 reason으로
  - CPA-39 원문에 "비현실" 단정 문구 없음 확인 (스킬 문구 변경으로 기록)

## Decision
A (사용자 선택, 2026-12-17 16:57 KST)

## Result
- 기준: PR #38(cpa-s3-strategist f894139) 위. 테스트 310 passed (298 + 12), wsformat check OK
- tools: `_pace_weeks`가 gate의 check_timeline과 같은 순서로 전형 기간을 정함. compute_pace_tool에 process_weeks·company_type 인자, content에 process_weeks_source. 공고를 못 찾거나 음수면 error
  - 동작 변화: 기존 회사의 새 공고(company_slug만 있음)는 전에는 company.md type을 썼고, 이제 gate처럼 task의 company_type을 씀(intake가 company.md에서 채움)
- 지시문: STRATEGIST_DESCRIPTION·PROMPT(전달값, 경고 자리 3단계), COMPUTE_PACE_TOOL, pace-strategy 2절 표, hiring-timeline 우선순위 문장, AGENTS.md 3번 입력·reason 규칙, subagents-spec 입력 표
- 남은 확인(사용자 실제 실행): E01 Decision.reason 첫 문장이 페이스 경고가 아닌지, E11 `ACT STRATEGY_SHIFT` 유지
