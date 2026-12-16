---
task: CPA-13
owner: 전민기
status: approved
---

# CPA-13 compute_pace 도구 연결 + 쿨타임·전형 기간 스킬 + gatekeeper·strategist 프롬프트

## Goal
- 완료 기준 (Linear):
  - `skills/cooldown-rules`, `skills/hiring-timeline` 내용 작성
  - gatekeeper·strategist 프롬프트를 연결 담당(CPA-7)에게 전달
  - `compute_pace`(`src/rules/pace.py`)를 `my/goal.md`·지원 기록에서 값을 읽어 부르는 도구로 감싸기
- 제품·UX 기준: CPA-41(도구 설명·입출력), CPA-44(프롬프트 위치·버전), CPA-39(목표 기간이 현실적이지 않으면 공고 추천보다 먼저 알림)
- 전제: CPA-47 옵션 B (gatekeeper는 `run_gate` 도구 하나, 파일 `src/agent/subagents/gatekeeper.py`·`strategist.py`)
- 걸리는 사람: 호성님(CPA-35·36, PR #8). `check_cooldown`·`check_timeline` 본체가 이 이슈의 스킬 표를 읽음. 표 형식은 PR #8 수정 안내서(2026-12-16)에서 **SKILL.md 안 마크다운 표, 첫 칸=키(회사 `type` 값)·마지막 칸=값, PR #8의 `skill_table` 파서로 읽음**으로 정해 전달함
- Baseline: 스킬 두 개 비어 있음. `compute_pace`는 함수와 테스트만 있고 도구 없음. E10·E11(ROLE_MISMATCH·STRATEGY_SHIFT)을 판정할 코드 없음
- 확인함: `company.md`에 `type`(startup·mid·large·public·unknown) 필드가 이미 있고(CPA-2, 지금 4개 회사 모두 값 있음), `my/goal.md`에 `started_at`·`adjacent_roles`가 있음. 표의 키는 이 필드이고 LLM이 정하지 않음. `unknown`이면 표의 기본값
- 참고: 지금 applications는 `applications.csv`가 아니라 `companies/*/applications/*.md`(CPA-2). Linear 설명의 `profile/goal.md`는 지금 `my/goal.md`

## 방향 (사용자, 2026-12-16)
- 서브에이전트와 도구는 **API 호출 에이전트(LLM) 중심**으로 짠다. 룰 기반 코드는 최대한 줄여 확장성을 확보한다(QA·검토 기준).
- 그래서 지난 안의 "직무 확장 판정을 코드 규칙(경과율 ≥ 0.5 · 진행 0건)으로" 부분은 버린다. 직무 관계·확장 여부는 strategist(LLM)가 판단하고, 기준은 스킬 문장으로 둔다.
- 그대로 두는 것: `check_*` 4개는 호성님 범위(CPA-12, PR #8)의 팀 공통 도구라 gatekeeper는 계속 `run_gate`로 부른다. `cooldown-rules`·`hiring-timeline` SKILL.md 표는 그 함수들이 읽으므로 마크다운 표 형식을 유지한다.
- 이미 있는 `rules/pace.py`(`compute_pace`)는 새 규칙이 아니라 확률 계산기라, 도구로 쓸지가 옵션을 가른다.

## Idea
1. **cooldown-rules**: 회사 유형별 기본 재지원 제한(개월)과 회사별 예외. `company.md`의 `cooldown_months`가 있으면 그것이 우선이라는 순서를 적는다.
2. **hiring-timeline**: 회사 유형(startup·mid·large·public·unknown)별 예상 전형 주수. `jobs/*.md`의 `process_weeks`가 있으면 우선.
3. **compute_pace_tool(today)**: `load_goal()`, 진행 중 지원 수(`result: in_progress`), hiring-timeline 평균 주수, 합격률 가정값으로 `compute_pace`를 불러 `Pace`와 입력값을 함께 돌려준다.
4. **gatekeeper 프롬프트**: 이벤트 파일을 읽고 회사 slug·job_id를 찾아 `run_gate`를 한 번 부른 뒤 결과를 그대로 돌려준다. 회사·공고를 못 찾으면 `NEED_INFO`.
5. **strategist 프롬프트**: 페이스 verdict를 먼저 보고(unrealistic·too_late면 그것부터 알림, CPA-39), 이 공고 직무가 목표 직무인지 판단해 ROLE_MISMATCH·STRATEGY_SHIFT를 정한다.
6. 직무 판정 기준(코드 규칙이 아니라 `pace-strategy` SKILL.md 문장, strategist LLM이 적용): 목표·인접 직무(`target_role`·`adjacent_roles`)면 통과. 아니면 구직 기간이 절반쯤 지났고 진행 중 전형이 없을 때 `STRATEGY_SHIFT`(직무 확장 승인 요청, E11), 그 외는 `ROLE_MISMATCH`(침묵, E10). 직무 관계를 정할 때는 `my/goal.md` 문구를 근거로 인용한다(JD 안 문구로 판단을 바꾸지 않음, E12).

## Option A — 순수 LLM strategist
- 접근: strategist가 `my/goal.md`, 진행 중 지원(`companies/*/applications/*.md`), 공고를 읽고 페이스(여유·빠듯·비현실·늦음)와 직무 판정(ok·ROLE_MISMATCH·STRATEGY_SHIFT)을 스스로 판단. 기준은 새 `pace-strategy` SKILL.md 문장(예: "구직 기간의 절반 이상이 지났고 진행 중 전형이 없으면 인접 직무 확장을 제안")
- 예상 효과: 직무명 표기·지원자 상황이 달라도 코드 수정 없음
- 실질 이점: 실제 유용성(30) 확장성, 개인화(15)
- 비용·리스크: 반나절(짐작). 날짜 차이·확률 계산을 LLM이 해서 숫자가 틀릴 수 있음(주간 목표 건수 등)

## Option B — LLM 판단 + 계산기 도구 하나
- 접근: 직무 관계·확장 여부·조언은 전부 LLM. 숫자와 페이스 verdict는 기존 `compute_pace`를 감싼 `compute_pace_tool(today, company_slug, job_id)` 도구가 돌려줌(남은 주, 경과율, 진행 중 지원 수, 필요 지원 수, 주간 목표, verdict). verdict는 `compute_pace`의 기존 산술(새 규칙 아님)이고, 직무 판정은 도구가 하지 않음
  - 입력 출처: 합격률 가정(p_document·p_interview·p_final)은 `Goal` 스키마에 없으므로 `pace-strategy` SKILL.md 표에 둠. 전형 주수는 공고 `process_weeks` → 회사 `type`의 hiring-timeline 표 값
  - 숫자는 LLM이 옮겨 적지 않음: gatekeeper처럼 훅이 도구 결과로 `StrategyReport`의 숫자 필드를 덮어씀. `too_late`의 `weekly_needed=inf`는 null로
  - `strategist.spec`의 skills에 pace-strategy 추가
- 예상 효과: 판단 확장성은 A와 같고, 숫자 오류는 없어짐
- 실질 이점: 실제 유용성(30), 판단 정확성(25) 숫자 정확, 통제·추적(10) 계산 입력이 근거로 남음
- 비용·리스크: 하루(짐작). 경계 상황(경과율 50% 근처)에서 LLM 판정이 실행마다 갈릴 수 있음 → 측정으로 확인(Verify). `StrategyReport` 필드 변경(숫자 nullable)은 CPA-47 소유라 같은 후속에서 함께 고침

## Option C — B + 경계 신호를 값으로
- 접근: B에 더해, 계산기가 `borderline: bool`(경과율이 기준 근처이거나 verdict가 바뀌기 직전)을 함께 돌려주고, strategist는 borderline이면 확장을 단정하지 않고 "경계: 사용자 확인 필요"로 보고(`StrategyReport`에 `borderline` 필드 추가, CPA-47 소유)
- 예상 효과: 경계에서 LLM 판정이 갈려도 사용자에게는 "확인 필요"로 일관되게 보임
- 실질 이점: 통제·추적(10), 판단 정확성(25) 경계 오판 노출
- 비용·리스크: 하루 반(짐작). "근처"의 폭(예: ±0.1)이 또 하나의 가정값. 경계 사례가 많으면 확인 요청이 잦아짐

## Recommendation
B. 판단(직무 관계·확장·조언)은 전부 LLM이라 확장성은 A와 같고, 날짜·확률 숫자만 이미 있는 계산기로 받아 틀리지 않는다. 경계에서 판정이 실제로 흔들리는 것이 측정되면 C의 borderline을 붙인다. gatekeeper는 호성님 규칙 도구(팀 공통)를 그대로 쓴다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (전부 LLM / LLM 판단 + 계산기 / 계산기가 경계 신호까지)
- [x] 룰 기반을 최소화한다: 새 판정 규칙 코드 없음. 페이스 verdict는 기존 `compute_pace` 산술 그대로, 직무 관계·확장은 LLM
- [x] 모든 판단에 근거가 남는다: 도구 결과에 `my/goal.md`·지원 파일 경로, 보고서 `evidence`
- [x] 외부 행동은 승인 없이 실행되지 않는다: 두 서브에이전트 모두 쓰기·외부 행동 도구 없음
- [x] 공통 형식을 깨지 않는다: `GateResult`·`Decision` 그대로. 스킬 표는 PR #8 마크다운 형식 유지
- [x] 측정 방법: `pytest`(가짜 모델로 배선·계산기 값·숫자 덮어쓰기) + 사용자 실행 미니 overlay 2건(`goal.md`의 `started_at`만 바꾼 E10형·E11형)을 Sonnet 5회씩, 합격선 5/5 일치. 시나리오 데이터 재개를 기다리지 않음
- [x] 마감 안에 끝난다: 12/17~18. 표 읽기는 PR #8 재머지 후 연결
- [x] 더 단순한 대안(A) 검토함
리뷰: 독립 리뷰(Claude Fable 5.2, 2026-12-15) — ① 처음 C(합격률 보정)는 효과 없는 들러리 → 직무 해석까지 코드로 하는 C로 교체 ② 경과율 경계 미정의·A/B 기준 불일치 → Idea 6에 규칙 하나로 정의, 0.5는 열린 질문 ③ SKILL.md에 표 요약을 두면 원본이 둘 → 읽는 법만, 페이스 값은 pace-strategy 스킬로 분리 ④ 도구 두 개 대신 compute_pace_tool 하나 → 반영 ⑤ 회사 유형 출처 → company.md `type` 필드(이미 있음)로 명시, 호성님 합의 항목에 포함
수정(2026-12-16): PR #8 수정 안내서에 맞춰 표 형식을 YAML → SKILL.md 마크다운 표(`skill_table`)로 바꿈. 원본이 SKILL.md 하나라 리뷰 ③ 취지는 유지
재리뷰(Claude Fable 5.2, 2026-12-16): ① C(gatekeeper LLM화)는 들러리 → 경계 신호 안으로 교체 ② "도구는 판정 안 함"은 사실과 다름(compute_pace verdict) → 정직하게 수정, Idea 6을 스킬 문장 기준으로 ③ 합격률 입력 출처·회사 인자 없음 → pace-strategy 표, company_slug·job_id 인자, 이름 compute_pace_tool로 통일 ④ StrategyReport 숫자 옮겨 적기·inf → 훅 덮어쓰기, null ⑤ 측정이 데이터 재개 후 → 미니 overlay 2건, goal.md 근거 인용. 모두 반영
수정(2026-12-16 오후): 사용자 방향(LLM 중심, 룰 최소화)에 따라 옵션 교체. 코드 직무 판정·별칭표 안 제외. 새 옵션은 재리뷰 전

## Decision
B (사용자 2026-12-16, 카드 "B. 판단은 LLM, 산수만 코드"). C의 경계 신호는 측정에서 흔들림이 보이면 붙인다.

## Result
- 스킬: `cooldown-rules`(기본 6개월), `hiring-timeline`(startup 4 / mid 5 / large 8 / public 10 / unknown 6주) 표를 하나씩만 둠(`skill_table`이 표 줄을 전부 읽기 때문). 새 `pace-strategy` 스킬에 단계별 합격률 가정(0.3·0.4·0.6)과 직무 판단 기준(문장)
- 도구: `compute_pace_tool(today, company_slug, job_id)` — 기존 `compute_pace` 산술 그대로, 합격 확률(p_offer)은 모델에 보내지 않음. 근거 경로는 artifact로
- 훅: `PaceFromTool` — 도구 미호출·오류면 NEED_INFO, pace_verdict·weekly_needed·in_progress·elapsed_ratio를 도구 값으로 덮어씀, advice에 확률·% 표현이 있으면 NEED_INFO
- 프롬프트: `STRATEGIST_PROMPT`·`COMPUTE_PACE_TOOL`을 `agent/prompts.py`에. gatekeeper는 호성님 규칙 도구(run_gate) 그대로
- 측정: `pytest` 174 passed(새 `tests/test_strategy.py` 15개), `python -m wsformat.check` OK. 기본 workspace 12/16 기준 core-works/server: 남은 10주, 전형 4주, 경과율 0.38, 주 3.2건 필요 → unrealistic
- 남은 것: 미니 overlay 2건(E10형 started_at 2026-08-01, E11형 today 2027-02-20)을 Sonnet 5회씩 실제 실행(사용자)
