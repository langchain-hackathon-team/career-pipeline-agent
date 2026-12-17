---
task: CPA-7
owner: 전민기
status: approved
---

# CPA-7 서브에이전트 연결 (메인 → intake·gatekeeper·jd-analyst·strategist·writer)

## Goal
- 완료 기준 (Linear):
  - JD 1개를 넣으면 메인이 intake → gatekeeper → (jd-analyst ∥ strategist) → writer 순으로 `task`를 위임
  - gatekeeper가 차단하면 이후 서브에이전트를 부르지 않음
- 추가 (TODO 2026-12-17, eval S3 3-3): 사람이 거절한 제안(같은 이벤트·같은 행동)을 같은 실행에서 다시 승인 카드로 띄우지 않음
- 따르는 기준: CPA-41(오케스트레이션: 분업, 병렬, 실패 시 DEFER), CPA-40(코드·에이전트 경계), CPA-1(#25 Decision 형식)

## Baseline (2026-12-17 갱신: main c98455b + #24·#25·#26 머지 가정)
- 로컬에서 main에 #24 → #25 → #26을 차례로 머지해 봄: 충돌 없음, 테스트 239 passed
- 이미 된 것
  - build.py가 `build_subagents(workspace)` 5개를 넣음(#26 CPA-54). general-purpose 차단, 메인 쓰기 /drafts/**만
  - AGENTS.md 순서 5단계(intake → gatekeeper → jd-analyst·strategist → writer → 외부 행동 제안), 원문은 intake만
  - #24: 외부 행동 도구 4개(send_reply, add_calendar_event(+시각), submit_application, propose_goal_change), 이벤트 메시지에 오늘 날짜(EVENT_MESSAGE_TODAY)
  - #25: Decision에 `rule` 필수(INSUFFICIENT_EVIDENCE·USER_REJECTED·NO_CHANGE·SCHEDULE_CONFLICT 추가), `reason`(사용자용 120자), ACT면 rule은 FIT·STRATEGY_SHIFT·SCHEDULE_CONFLICT만. AGENTS.md에 "최종 판단" 절
  - executor가 거절된 행동을 실행 직전에 막음(was_rejected)
- 아직 없는 것
  - 서브에이전트별 task에 넣을 값(예: gatekeeper에 EventFacts의 deadline·process_weeks·company_type), 메일·공고별 순서 차이
  - Report → Decision 매핑(GateReport.rule → SILENT/DEFER rule, NEED_INFO → DEFER INSUFFICIENT_EVIDENCE, StrategyReport.verdict STRATEGY_SHIFT → propose_goal_change + ACT STRATEGY_SHIFT, writer slots → ACT SCHEDULE_CONFLICT)
  - jd-analyst·strategist를 한 턴에 같이 부르라는 지시
  - gatekeeper 차단 뒤 위임을 막는 장치, 거절된 제안을 다시 띄우지 않는 장치(지금은 승인 카드가 뜬 뒤 executor가 막음)
- deepagents 0.7.53 확인: 메인 `middleware=`로 넣은 것은 HumanInTheLoopMiddleware보다 앞에 놓인다. after_model은 역순이라 HITL이 먼저 멈춘다 → 카드 전에 막으려면 wrap_model_call에서 걸러야 함. `task` 결과는 서브에이전트 structured_response JSON이 ToolMessage 내용으로 온다

## Idea
1. 판단(무엇을 부를지, Decision)은 메인 LLM. 코드는 순서·권한·안전 규칙만
2. AGENTS.md "모든 이벤트에서"를 구체화: 이벤트 종류별 순서, task 입력값, Report → Decision 매핑표(#25 rule 이름 사용)
3. 가짜 모델 테스트로 배선 확인, 실제 모델 확인은 사용자 실행

## Option A — 지시문만
- 접근: AGENTS.md에 순서·입력값·매핑·병렬 지시를 추가. 코드 변경 없음
- 결과: 차단 뒤 위임 금지·거절 반복 금지는 모델이 지시를 따르기만 기대. 가짜 모델 테스트로는 확인 불가, 실제 API로만 확인
- 비용: 반나절. 차단 뒤 writer가 불리면 불필요한 초안이 생기고(CPA-41 위반), 거절한 카드가 다시 뜰 수 있음

## Option B — 지시문 + PipelineGuard 미들웨어 (추천)
- 접근: A + 메인에 `PipelineGuard` 하나 (src/agent/guard.py 새 파일, build.py에는 `middleware=[PipelineGuard()]` 한 줄)
  - wrap_tool_call(`task`): 이번 실행의 gatekeeper 결과(GateReport)를 메시지에서 찾아, gatekeeper 전이거나 blocked·NEED_INFO 뒤의 jd-analyst·strategist·writer 위임은 실행하지 않고 "gatekeeper 차단: <rule>, 위임 생략"을 돌려줌. intake·gatekeeper는 항상 통과
  - wrap_model_call: 모델이 낸 외부 행동 호출 중 /my/rejections.md에 같은 이벤트·같은 행동이 있는 것은 승인 카드 전에 빼고, 메인에 "이미 거절된 제안이라 뺐다"를 알림 → 메인은 USER_REJECTED로 마무리
  - 판단(무엇을 부를지·Decision 내용)은 메인 LLM 그대로
- 결과: 차단 뒤 위임 0건, 거절한 카드 재등장 0건을 코드가 보장. 가짜 모델로 결정적 테스트 가능
- 비용: 하루. build.py(임도유 님 파일)에 한 줄 → 임도유 님께 알림. 가드가 메일 흐름(intake → gatekeeper → writer)을 막지 않는지 테스트로 확인

## Option C — 고정 파이프라인 (LangGraph StateGraph)
- 접근: 코드가 순서대로 서브에이전트를 부르고, 메인 LLM은 최종 Decision만
- 결과: 순서 100% 결정적
- 비용: 1.5일+. Deep Agents 위임을 쓰지 않아 해커톤 취지·LLM 중심 방향과 어긋남. build.py 구조를 바꿔 임도유 님 작업(CPA-6·8·30)과 충돌

## Recommendation
B. 순서 판단은 LLM에 두고, "차단 뒤 위임 금지"와 "거절한 제안 반복 금지" 두 안전 규칙만 코드가 지킨다(사용자 방향: 권한·안전 검사만 코드). A는 확인 수단이 실제 API뿐이고, C는 Deep Agents 위임을 버린다.

## 구현 범위 (B 선택 시)
- src/agent/guard.py (새 파일): PipelineGuard
- src/agent/build.py: middleware 한 줄 + docstring 한 줄
- workspace/AGENTS.md: 이벤트별 순서, task 입력값, Report → Decision 매핑표, 병렬 지시
- docs/subagents-spec.md: 매핑표를 AGENTS.md와 맞춤
- tests/test_guard.py (새 파일): 가짜 모델 4건 이상 — 공고 정상 흐름, 차단 뒤 writer 거절, 메일 흐름(jd-analyst 생략) 통과, jd-analyst∥strategist 한 턴, 거절된 send_reply가 카드 없이 빠짐
- 작업 브랜치: main + #24·#25·#26 머지 가정 위. 실제 PR은 세 PR 머지 후 main에서 다시 쌓음(squash 머지 대비)

## Verify
- [x] 세 옵션이 실제로 다르다 (지시문 / 지시문 + 안전 가드 / 코드 파이프라인)
- [x] 정답이 하나인 판정은 코드: 차단 여부는 run_gate, 거절 여부는 rejections.md. 가드는 그 결과를 따르기만 함
- [x] 근거 경로: 가드가 거절할 때 GateReport evidence·rejections.md 경로를 돌려줌
- [x] 외부 행동은 승인 없이 실행되지 않음: interrupt_on 그대로, 가드는 빼기만 하고 추가하지 않음
- [x] 공통 형식 유지: Decision·GateResult 변경 없음(#25 형식 사용)
- [x] 측정: 가짜 모델 테스트 + 사용자 실제 실행 2건(정상 공고, 쿨타임 차단)
- [x] 더 단순한 대안(A) 검토함
- 리스크: deepagents가 메인 middleware를 forked 서브에이전트에 물려줄 수 있음(is_forked) → general-purpose는 이미 막혀 있지만 테스트로 확인
리뷰: (아직 없음)

## Decision
- 2026-12-17 전민기: 옵션 B 선택 (#24·#25 머지 가정 위에서 시작)

## Result
- 2026-12-17 구현 (main c98455b + #24·#25·#26 로컬 머지 위)
- src/agent/guard.py: PipelineGuard
  - wrap_tool_call(task): gatekeeper 결과 없음·blocked·NEED_INFO면 jd-analyst·strategist·writer 위임을 실행하지 않고 "위임 생략" 문장 반환. gatekeeper와 같은 턴의 위임도 막음
  - wrap_model_call: rejections.md에 있는 외부 행동(같은 이벤트·같은 행동)을 already_rejected 호출로 바꿔 승인 카드 전에 알림. 이벤트 범위 = 마지막 사람 메시지 이후, 이벤트 id = 그 메시지의 /inbox/<id>.md
- build.py: middleware=[PipelineGuard(workspace)] 한 줄 (+ import, docstring)
- workspace/AGENTS.md: 단계별 task 입력값, 공고는 jd-analyst·strategist 한 턴, 메일은 건너뜀, "결과 → Decision" 표(#25 rule), 가드 문장 처리
- docs/subagents-spec.md: 매핑표를 #25 rule로 갱신(SCHEDULE_CONFLICT·INSUFFICIENT_EVIDENCE·USER_REJECTED), 가드 설명
- tests/test_guard.py 9개: 공고 정상(병렬 포함), 차단 뒤 거절(COOLDOWN), gatekeeper 전 거절, 같은 턴 거절, NEED_INFO 뒤 거절, 메일 흐름 통과, 이전 이벤트 결과 무시, 거절된 send_reply 카드 없음, 다른 이벤트 거절은 영향 없음
- pytest 248 passed (머지 기준 239 + 9)
- 2026-12-17 16:30 세 PR과 CPA-8·9·50·56 머지 뒤 main(6a729fc)으로 다시 맞춤: AGENTS.md는 CPA-9의 "제안하지 않는 경우"·submit_application 문구를 살리고 순서·매핑을 합침, 기준일은 메시지의 "오늘 날짜:" 줄을 쓰라는 문장 추가. pytest 282 passed
- 남은 확인(사용자 실제 실행): 정상 공고 1건, 쿨타임 차단 1건
