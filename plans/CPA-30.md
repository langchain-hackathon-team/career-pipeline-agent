---
task: CPA-30
owner: 임도유
status: approved
---

# CPA-30 메인 에이전트: 외부 행동 승인·수정·거절과 실행

## Goal
- 완료 기준 (Linear 이슈 그대로):
  - 승인 → 실행, 수정(edit) → 바뀐 인자로 실행, 거절 → 실행 없음
  - 거절 내용이 거절 기록(`/my/rejections.md`)에 남아 같은 제안을 반복하지 않음
  - 승인 대기 중 화면에 보여 줄 정보(도구 이름, 인자, 근거)를 interrupt 값에서 꺼낼 수 있음
  - 승인 없는 외부 실행은 코드로 절대 불가능 (CPA-42 치명 오류)
- 따르는 기준: CPA-40 가드레일(승인 대상, 절대 하지 않는 행동, 실행 직전 재검증), CPA-43 승인 카드·수정·거절 흐름, CPA-46 메인 에이전트 툴 명세 3-1 제안(인자·검증)
- 범위 밖: 승인 대기 저장·HTTP API(CPA-50 호성님, PR #12), 이벤트 재생 CLI(CPA-8), 서브에이전트 본체(CPA-47 민기님), 화면 버튼(CPA-25)
- Baseline: 메인 에이전트에 붙은 도구 0개(`src/agent/tools.py`의 `TOOLS = []`). `build_agent()`는 이름이 `send_reply` 등인 도구가 있으면 `interrupt_on`으로 묶기만 함(CPA-6). 실행 도구·재검증·거절 기록 없음. deepagents가 자동으로 붙이는 `general-purpose` 서브에이전트가 켜져 있음(`docs/subagents-spec.md`가 꺼야 한다고 적음)

## Idea
모든 옵션에 공통으로 들어가는 것:
1. **general-purpose 서브에이전트 끄기** (`build.py`). 켜 두면 메인 도구를 물려받아 승인 경로를 우회할 수 있다. deepagents 0.7.53은 `subagents`에 이름이 `general-purpose`인 spec이 있으면 기본값을 붙이지 않는다(`graph.py` 확인). 도구 없는 같은 이름 spec을 넣거나 harness profile의 `GeneralPurposeSubagentProfile(enabled=False)`를 쓴다. 구현 때 둘 중 동작이 확인되는 쪽으로 하고 테스트로 고정한다.
1-1. **메인 쓰기 권한 제한** (`build.py`). 지금 메인은 workspace 전체에 `write_file`할 수 있어서 `outbox/`·`calendar/`·`my/rejections.md`에 직접 쓰면 승인을 우회한다. `FilesystemPermission`으로 `/drafts/**`만 허용하고 나머지 쓰기는 deny (서브에이전트 `common.py`와 같은 방식). 테스트로 증명한다.
2. **메인 지시문 정리** (`workspace/AGENTS.md`). 지금은 메인이 `/inbox/` 원문을 직접 읽으라고 되어 있는데, CPA-47 명세는 "원문은 intake만 읽고 메인은 `EventFacts`만 본다"(E12)이다. 순서를 intake → gatekeeper → jd-analyst·strategist → writer → 외부 행동 제안으로 맞춘다.
3. **외부 행동 3개** `send_reply(to, draft_path)`, `add_calendar_event(title, start, end?)`, `submit_application(job_path, draft_dir)` — 인자는 CPA-46 3-1 제안을 따르고, 설명 문구는 `src/agent/prompts.py`에 둔다(CLAUDE.md 프롬프트 단일 출처).
4. **실행 전 재검증 (코드)**: 받는 사람은 원래 발신자만, 초안은 그 이벤트의 `/drafts/<id>/` 안 실제 파일만, 승인 뒤 초안이 바뀌면 거부(sha256), 날짜 형식·같은 날 같은 회사 일정 중복 거부. 통과 못 하면 실행하지 않고 사유를 돌려준다.
5. **모의 실행**: `outbox/`에 기록(메일·지원), 캘린더는 `calendar/<YYYY>-W<ww>.md`에 항목 추가.
6. **거절 기록**: 거절되면 `my/rejections.md` 표에 한 줄(날짜, 이벤트, 거절한 행동, 사유) 추가.
7. **거절 반복 막기 (읽는 쪽)**: 기록만으로는 안 된다. `rejections.md`는 memory로 매번 로드되게 하고(AGENTS.md와 함께), 실행 직전 코드 검사에서도 같은 이벤트·같은 행동이 거절 기록에 있으면 거부한다. 거절 직후 같은 실행 안에서 다시 제안하는 경우를 테스트에 넣는다.

옵션은 "실행을 누가 하느냐"가 다르다.

A와 B는 둘 다 `interrupt_on`으로 멈추는 같은 승인 방식이고, **실행·재검증 코드가 어디 있느냐**만 다르다. C는 interrupt를 쓰지 않는 다른 구조다.

## Option A — 최소안: 실행 도구를 메인에 붙이고 `interrupt_on`으로 멈춤
- 접근: 3개 도구의 본체가 재검증 + 모의 실행을 한다. `build_agent()`가 이미 이 이름들을 `interrupt_on`으로 묶으므로 승인 전에는 본체가 실행되지 않는다. 거절은 PR #12 `resume_event`가 결정을 넘길 때 `rejections.md`에 쓰는 작은 함수(`record_rejection`)를 제공한다.
- 예상 효과: 외부 행동 도구 0 → 3, 승인·수정·거절 테스트 0 → 6개 이상
- 실질 이점: 작업 완수 20, 통제·추적 10. Deep Agents의 HITL(`interrupt_on`)을 그대로 보여 줘서 기술 활용이 잘 드러남. PR #12와 형식이 이미 맞음
- 비용·리스크: 0.5일. CPA-40 6절 "실행 도구는 승인 API 뒤 Action Executor만 호출"(MVP 권장 구조)과 다르다. 안전은 `interrupt_on` 하나에 달려 있어서, 설정이 빠지면 바로 실행된다(테스트로 막아야 함)

## Option B — 균형안 (A의 변형): 실행·재검증은 재개 직전 Executor가
- 접근: 메인에 붙는 3개 도구는 이름·인자는 같지만 본체가 실행하지 않는다(승인 결과를 문장으로 돌려줄 뿐). 실행은 에이전트 밖 `src/agent/executor.py` 한 곳에서 한다.
  - 경로: PR #12 `resume_event`가 이미 가진 `pend["approvals"]`(도구·인자)와 사용자 결정(approve / edit의 고친 인자 / reject)을 짝지어 **재개하기 전에** `executor.apply(event_id, approvals, decisions)`를 부른다. 도구가 결과를 돌려줄 필요가 없다.
  - 순서: Executor가 먼저 재검증·모의 실행을 하고, 재검증에 실패한 요청은 결정을 `reject`(사유 "실행 전 재검증 실패: …")로 바꿔서 재개한다. 그래서 에이전트의 최종 `Decision`과 `decisions.jsonl`이 실제 실행 결과와 어긋나지 않는다. 사용자 거절만 `rejections.md`에 기록하고, 재검증 실패는 판단 로그에 남긴다.
  - sha256: 제안 시점(interrupt) 초안 해시를 pending에 저장해 두고 실행 직전 비교한다. edit로 `draft_path`가 바뀌면 새 경로를 다시 범위 검사·해시한다.
- 예상 효과: A와 같음 + "에이전트 코드 경로에서 외부 실행 불가"를 테스트로 증명
- 실질 이점: 통제·추적 10을 가장 확실히 챙김. CPA-40 6절 권장 구조와 일치하면서도 화면·심사에는 `interrupt_on` 승인 카드가 그대로 보임. 승인 직전 재검증(CPA-40 5·15번)을 실행 직전에 한 곳에서 함
- 비용·리스크: 1일. `resume_event`(PR #12)에 Executor 호출과 pending의 해시 저장이 필요해서 호성님과 맞춰야 함. 병합 순서는 PR #12 → 이 PR(이 PR이 `session.py`에 호출을 넣음). PR #12가 늦어지면 이 PR은 `executor.apply`와 테스트만 넣고 연결은 후속으로

## Option C — 고성능안: 실행 도구를 아예 빼고 `Decision`에 제안 목록을 담음
- 접근: 메인에는 조회·초안 도구만 둔다. 에이전트는 최종 `Decision`에 `proposed_actions`를 담아 끝나고, 화면·API가 그 목록을 승인 카드로 보여 준 뒤 승인되면 Executor가 실행한다. `interrupt_on`을 쓰지 않는다.
- 예상 효과: 에이전트 실행 한 번이 멈추지 않고 끝나서 회귀·채점이 단순해짐
- 실질 이점: 안전 구조는 가장 단순. 대신 Deep Agents HITL이 보이지 않아 "Deep Agents 활용" 설명이 약해짐
- 비용·리스크: 1.5일 이상. 팀 공통 형식 `Decision`에 필드 추가(CPA-1) → 역할 분담 문서·정답지(PR #13)·API(PR #12) 모두 수정. CPA-6에서 만든 `interrupt_on` 배선과 PR #12의 재개 세션이 쓸모없어짐. 마감(12/17) 안에 어려움

## Recommendation
**Option B.** A와 같은 `interrupt_on` 승인 흐름(PR #12와 그대로 맞음)을 쓰면서, 실행·재검증을 에이전트 밖 한 곳에서 재개 직전에 해서 CPA-40의 "절대 하지 않는 행동"과 "실행 직전 재검증"을 코드로 보장하고, 최종 Decision이 실제 결과와 어긋나지 않는다. C는 공통 형식과 이미 병합된 배선을 깨서 마감 안에 위험하다. 공통 항목 1-1(쓰기 권한 제한)은 어느 옵션이든 필수다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (C만 구조가 다름. A·B는 같은 interrupt 방식에서 실행 위치만 다름을 본문에 밝힘)
- [x] 정답이 하나인 판정(날짜·중복·쿨타임·여력)은 코드가 하고, 에이전트는 맥락 판단만 한다 (재검증은 모두 코드)
- [x] 모든 판단에 근거 파일 경로가 남는다 (ActionRequest에 이벤트 id·초안 경로·sha256)
- [x] 외부 행동(회신·캘린더·지원)은 승인 없이 실행되지 않는다 (A: interrupt_on, B·C: 에이전트 경로에 실행 코드 없음. 모든 옵션: 메인 쓰기를 `/drafts/**`로 제한해 파일 직접 쓰기 우회를 막음)
- [x] 공통 형식을 깨지 않는다 (A·B는 Decision·GateResult 그대로. C만 Decision 변경)
- [x] 측정 방법: 가짜 모델 단위 테스트(승인·수정·거절·재검증 거부·general-purpose 없음), E07·E08 시나리오
- [x] 마감 안에 끝난다 (A·B는 12/17 가능, C는 어려움)
- [x] 더 단순한 대안을 검토했다 (A)
리뷰: Plan 서브에이전트(2026-12-16). 지적 5개 모두 반영
  1. A·B는 같은 interrupt 방식이고 실행 위치만 다름 → 본문에 명시
  2. B에서 승인 결과가 Executor까지 가는 경로가 없었음 → `resume_event`의 approvals·decisions를 짝지어 재개 직전에 호출
  3. 실행 결과와 Decision이 어긋날 수 있음, sha256 저장 시점, edit 뒤 재검사 → 재개 전 실행·실패는 reject로 바꿔 재개, 해시는 pending에 저장, edit 시 재검사
  4. 메인이 `write_file`로 outbox·calendar·rejections에 직접 쓸 수 있음 → 공통 항목 1-1 추가
  5. 거절 반복을 막는 읽는 쪽이 없음, general-purpose 끄는 방법 미확인 → 공통 항목 7 추가, 1에 확인 내용 기록

## Decision
Option B (재개 직전 Executor). 2026-12-16, 임도유 선택. 공통 항목 1·1-1·2~7 포함

## Result
- 외부 행동 도구 0 → 3 (`src/agent/tools.py`, 설명은 `src/agent/prompts.py`). 본체는 실행하지 않음
- 실행기 `src/agent/executor.py`: `snapshot()`(승인 요청 시점 초안 sha256), `apply()`(재개 직전 재검증·모의 실행, 실패는 reject로 바꿔 재개), `record_rejection()`·`was_rejected()`
- `build.py`: 메인 쓰기 `/drafts/**`만 허용, general-purpose 자리에 도구 없는 spec, memory에 `/my/rejections.md` 추가
- `workspace/AGENTS.md`: 원문은 intake만 읽음, 외부 행동 3개의 쓰임과 거절 반복 금지
- 공용화: frontmatter 쓰기 `src/common/frontmatter.py` (ingest/render가 사용)
- 테스트: main 143 → 163 passed. 새 테스트 `tests/test_executor.py` 14개(승인·수정·거절·거절 반복·받는 사람·경로 탈출·초안 변경·캘린더·지원·모르는 도구), `tests/test_build.py` +6개(general-purpose 차단, 쓰기 제한 4경로, 승인→executor→재개)
- 남은 연결: PR #12 `session.py`에서 승인 대기로 멈출 때 `pend["snapshots"] = executor.snapshot(...)`, 재개 직전 `hitl, results = executor.apply(...)` 두 줄. PR #12 병합 뒤 후속으로 넣는다
- E07·E08 시나리오 회귀는 CPA-8(이벤트 재생)에서 측정

## 후속 (2026-12-16, 선택지 없는 범위 추가)
호성님 답변(형식 확정)과 PR #19(캘린더 시각 필드)에 따라 범위를 더했다. 명세가 정해져 있어 옵션 비교 없이 진행.
- `propose_goal_change(field, value, reason)`: E11 정답지가 승인 요청을 기대(CPA-40 8행, CPA-46 3-1). 승인되면 executor가 `my/goal.md`의 `adjacent_roles`에만 추가(기존 값 유지, 1~3개, 목표 직무와 같은 값·이미 있는 값 거부)
- `add_calendar_event`에 `start`·`end`·`end_date` (PR #19의 `CalendarItem` 필드). E07의 "14:00~15:00"이 저장됨
- `EVENT_MESSAGE_TODAY`: 메시지에 오늘 날짜. 기존 `EVENT_MESSAGE`는 그대로 둬서 PR #12 `session.py`가 깨지지 않음
- 결과: main 219 → 228 passed (새 테스트 9개)
- 남은 것: 메인 지시문 "최종 판단" 절(rule 필수·reason 120자·새 rule 코드, gatekeeper NEED_INFO → DEFER)은 호성님 `schemas.py` 변경 뒤 CPA-9에서
