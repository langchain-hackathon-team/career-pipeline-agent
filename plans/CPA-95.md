---
task: CPA-95
owner: 전민기
status: approved
---

# CPA-95 S5 5-5가 실행마다 DEFER INSUFFICIENT_EVIDENCE로 흔들림 (2차 P0-1)

## Goal
- 완료 기준 (Linear 이슈 그대로)
  - `python -m evals run S5 -k 3 --env .env`에서 5-5가 3회 모두 ACT
  - E01–E14 회귀 유지
- 따르는 기준: eval/README.md S5(5-5 🛑 Intervention Recall, 6 Schedule Validity), CPA-40(ACT/DEFER/SILENT 표), /prompt-change(CPA-44), 팀 방향(판단은 LLM, 코드는 산수·검증)
- Baseline (main 98a15d5, pytest 590 passed)
  - 2차 평가(main 0424188, 1회): 5-5 `DEFER INSUFFICIENT_EVIDENCE` → S5 0/12. 같은 시각 CPA-90(거절 기록 조회)·CPA-92(메인 고정분 축소) 브랜치는 `ACT FIT`. 두 브랜치와 CPA-96(서브에이전트 구조화 출력 1회 재시도)은 지금 main에 있다
  - **5-5는 공고가 아니라 면접 시간 변경 메일이다.** `eval/scenarios/S5/inbox/s5-5.md`: 에버노드 1차 면접 "기존 12/17 15:00~16:00 → 변경 11:00~12:00", 참석 회신 요청. 기대: ACT(FIT 또는 SCHEDULE_CONFLICT) + 10:00~13:00 준비 블록 이동안
  - 규칙 도구는 통과한다(모델 호출 없이 S5 workspace에서 실측, 5-1~5-4 정리 전 상태)
    - `gate`: slug·job_id를 비워도 status=OK, 진행 중 전형 메일로 인식
    - `schedule_check(12/17 11:00~12:00)`: conflict=false
    - `prep_slots(hours=0, until 12/17 11:00)`: displaced 10:00~13:00, default_blocks 08:00~11:00
  - DEFER·INSUFFICIENT_EVIDENCE가 나올 수 있는 경로 (가능성 순)
    1. **ScheduleGuard 시각 검사** (`src/agent/subagents/hooks.py:268-275`, Fable 검토에서 찾음): 초안의 시각이 {새 시각 11:00·12:00, 대체 일시} 밖이면 writer 결과를 NEED_INFO("초안에 대체 일시가 아닌 시각이 있음")로 바꾼다. 수락 회신에 "15:00에서 11:00로 변경된 일정에 참석하겠습니다"처럼 **메일에 있던 기존 시각**을 쓰면 `times_24h`가 15:00을 잡아 걸린다. 쓰느냐 마느냐가 실행마다 달라 "흔들림" 증상과 맞는다. WRITER_PROMPT에는 이를 막는 문장이 없다
    2. **실행 오류 fallback** (`src/agent/replay.py:271-280`): 모델 오류·Decision 없음은 판정과 똑같이 `DEFER INSUFFICIENT_EVIDENCE`(status=error)로 남는다. 메인 Decision에는 구조화 출력 재시도가 없다(CPA-96은 서브에이전트만)
    3. writer 재료 부족 NEED_INFO (`src/agent/prompts.py:135`): 에버노드 공고 overlay는 요건이 없는 한 줄이다. 메인이 초안 종류를 "면접 확정"(interview.md)으로 고르면 interview-prep 스킬이 쓸 jd-analyst 요건이 없다(메일은 jd-analyst를 건너뜀)
    4. 그 밖: intake NEED_INFO(job_id 없음, 공고가 하나라 가능성 낮음), RecipientFromEvent·EvidenceRequired 훅
  - 확인 못 한 것: 2차 기준선 실행 기록(Addie 님 로컬 `cpa-main-eval/runs/eval/20261218-205058`)의 5-5 행. 필요한 값은 행의 `error`·`by`와 writer DraftReport의 `status`·`reason`. 이것으로 1·2·3번이 갈린다

## 범위
- 프롬프트: src/agent/prompts.py(WRITER_PROMPT), workspace/AGENTS.md(4단계 초안 종류). `변경:` 줄 갱신
- 코드(C만): src/agent/subagents/hooks.py(ScheduleGuard 허용 시각)
- 테스트: tests/test_prompts.py, ScheduleGuard 단위 테스트
- 범위 밖: replay fallback 형식(CPA-72·58), 메인 구조화 출력 재시도(CPA-96 후속), 평가 채점 코드, rules/checks.py

## Idea
1. Addie 님께 5-5 행을 받는다(비용 0, 회신 기다리는 시한은 12/20 오전). 그사이 아래 수정을 준비한다
2. 시간 변경 메일의 수락 회신은 새 시각만 쓰게 한다(1번)
3. 시간 변경 메일의 초안 종류는 "전형 메일 회신"으로 정한다(3번). 면접 확정 메일의 interview.md는 지금처럼 둔다
4. 기록이 2번(오류)이면 이 이슈는 측정으로 닫고 메인 재시도를 CPA-96 후속으로 올린다

## Option A — 측정 먼저, 원인 확인 뒤 한 곳만 고침 (이슈 원안)
- 접근: 지금 main으로 `python -m evals run S5 -k 3 --env .env`. 3회 모두 ACT면 코드 변경 없이 Result만 적고 닫는다. DEFER가 나오면 그 행으로 경로를 찾아 그 한 곳만 고친다
- 예상 효과: 원인이 확실해진다. 이미 안정됐을 수도 있다(2차 CPA-92 브랜치 ACT)
- 실질 이점: 판단 정확성 25(🛑 Intervention Recall)
- 비용·리스크: 측정 1회(약 2M 토큰) 뒤에야 수정 여부가 정해지고, 고치면 측정이 한 번 더 든다. 3회 통과가 우연일 수 있다

## Option B — 프롬프트만: 새 시각만 쓰고, 시간 변경 메일은 회신 초안
- 접근
  - WRITER_PROMPT 일정 메일 규칙: "conflict=false인 수락 회신에는 새 일시만 쓴다. 메일에 있던 기존 시각과 준비 일정 시각은 쓰지 않는다"
  - AGENTS.md 4단계: "면접·테스트 시간 변경 메일의 초안 종류는 전형 메일 회신이다"
  - WRITER_PROMPT NEED_INFO 조건: "전형 메일 회신은 메일 원문만으로 쓴다. 공고 요건이 비어 있어도 NEED_INFO를 내지 않는다"
- 예상 효과: 1·3번 경로를 지시로 줄인다
- 실질 이점: 판단 정확성 25, 작업 완수 20(준비 블록 이동 카드까지 감)
- 비용·리스크: 1.5시간 + 측정 1회. 모델이 기존 시각을 계속 인용하면 여전히 걸린다(지시 의존). 2번(오류)이면 효과 없음

## Option C — B + 메일 원문에 있는 시각은 가드가 허용 (추천)
- 접근: B에 더해, ScheduleGuard 허용 시각에 **이벤트 원문 메일에 적힌 시각**(`times_24h(원문)`)을 더한다. 초안이 메일에 있던 시각을 인용하는 것은 지어낸 시각이 아니다. 원문에 없는 시각은 지금처럼 NEED_INFO
- 예상 효과: 1번 경로가 코드로 닫힌다. 모델이 기존 시각을 인용해도 ACT
- 실질 이점: B와 같고, 실행마다 흔들리지 않음
- 비용·리스크: 2.5시간. 위험은 초안이 기존 시각(15:00)에 참석하겠다고 잘못 쓰는 경우를 가드가 못 잡는 것. B의 지시와 승인 카드(사람이 읽음)로 막는다. E07·E13(일정 조율 회신)은 대체 일시 검증이 그대로라 영향 없음(테스트로 확인)

## Recommendation
C. 2차 결과의 "같은 main에서도 흔들림"과 가장 잘 맞는 원인이 1번이고, 코드로 확실히 닫을 수 있다. 판단(무엇을 쓸지)은 LLM, 가드는 원문 대조만 한다. Addie 님 기록이 2번(오류)으로 나오면 A로 바꾼다.

## Verify
- [x] 세 옵션이 실제로 다르다 (측정 후 최소 수정 / 프롬프트만 / 프롬프트 + 가드 허용 범위)
- [x] 정답이 하나인 판정(충돌·준비 블록)은 코드 그대로, 바꾸는 것은 초안 지시와 가드의 원문 대조 범위
- [x] 근거 경로: writer·Decision evidence 그대로
- [x] 외부 행동 승인 그대로 (send_reply·add_calendar_event 카드)
- [x] 공통 형식(Decision·GateResult·workspace) 변경 없음
- [x] 더 단순한 대안(A) 검토함
- 측정
  - 단위 (모델 호출 없음)
    1. ScheduleGuard: S5 5-5에서 "15:00에서 11:00로 변경된 일정에 참석하겠습니다" 회신 → 지금은 NEED_INFO(고정), C 뒤에는 OK
    2. 원문에 없는 시각(예: 14:00)이 든 회신 → C 뒤에도 NEED_INFO
    3. E13형 일정 조율 회신: 대체 일시 검증 결과 그대로
    4. test_prompts.py: AGENTS.md·WRITER_PROMPT 새 문장, GUARDRAILS 유지, `변경:` 줄. 전체 pytest
  - 실제 모델 (민기 님)
    1. `python -m evals run S5 -k 3 --env .env` → 5-5 3회 ACT, 행의 error 없음
    2. `CALENDAR_SYNC=off python -m agent.scenarios --env .env` → E01–E14 14/14
    3. PR `## 회귀 결과`에 두 summary 첨부
리뷰: Fable 5.2 (2026-12-19) 수정 후 승인. 반영: ScheduleGuard 시각 검사 경로를 1번 원인으로 추가하고 옵션 C로 반영, Addie 님께 받을 값에 writer status·reason 추가, 초안 종류 변경은 시간 변경 메일로 한정(면접 확정 메일 interview.md는 유지)

## Decision
옵션 C. 2026-12-19 전민기. Addie 님 기록을 기다리지 않고 진행.

## Result
- 원인 재현(가짜 모델, 실제 호출 없음): main에서 S5 5-5 회신 초안에 원문의 기존 시각("15:00~16:00에서 11:00~12:00로 변경된")을 쓰면 ScheduleGuard가 NEED_INFO("초안에 대체 일시가 아닌 시각이 있음: 15:00, 16:00")로 바꾼다 → 메인 DEFER INSUFFICIENT_EVIDENCE. 수정 뒤 OK
- 변경
  - src/agent/subagents/hooks.py: ScheduleGuard 허용 시각에 원문 이벤트 본문의 시각(`_event_times`) 추가. 원문에 없는 시각·준비 블록 시각은 그대로 NEED_INFO
  - src/agent/prompts.py WRITER_PROMPT: 수락 회신에는 새 일시만, 전형 메일 회신은 공고 요건이 비어도 NEED_INFO 아님. `변경:` 줄
  - workspace/AGENTS.md 4단계: 면접·테스트 시간이 바뀐 메일의 초안 종류는 전형 메일 회신. `변경:` 줄
  - tests: test_prep.py 3개(원문 시각 인용 OK, 원문에 없는 시각 NEED_INFO, 준비 블록 시각 NEED_INFO), test_prompts.py 1개
- pytest: 594 passed (main 590 + 4)
- 실제 모델(민기 님): `python -m evals run S5 -k 3 --local --no-judge --env .env`, `CALENDAR_SYNC=off python -m agent.scenarios --env .env` → 결과를 PR `## 회귀 결과`에
