---
task: CPA-3
owner: 전민기
status: approved
---

# CPA-3 [형식] 규칙 도구 입력·출력 확정

## Goal
- 완료 기준 (Linear): 함수 시그니처 합의, `checks.py` 독스트링 갱신
- 제품·UX 기준: CPA-41 도구 명세 문구를 그대로 씀, `GateResult.reason`은 침묵 기록 화면에 그대로 보이는 문장
- Baseline:
  - check_* 4개 시그니처·독스트링·명세는 PR #15(CPA-12)로 main에 있음 (`src/rules/README.md`, `checks.py` 모듈 독스트링)
  - compute_pace는 `rules/pace.py`에 있고, 에이전트 도구는 strategist의 `compute_pace_tool`(PR #17)
  - 서브에이전트 도구 run_gate·check_schedule·compute_pace_tool은 `docs/subagents-spec.md`와 `agent/prompts.py`에만 있음
  - 남은 차이: GateResult.evidence는 ", " 문자열, Decision.evidence는 목록. compute_pace가 합격 확률 p_offer를 반환(CPA-39 비노출). DUPLICATE reason에 해시값이 섞임("hash abc..."), 화면 문장으로 어색함
  - CPA-46(메인 툴 명세) 2절에 compute_pace를 메인 도구 `pace_today`로 두는 안이 남아 있음

## Idea
규칙 함수(코드)와 에이전트 도구(래퍼)의 입출력을 한 표로 확정한다. 함수 본체는 호성 님 코드라 바꾸지 않는 것이 기본이다.

## Option A — 명세 문서만 확정
- 접근:
  - 새 문서 `docs/tools-spec.md`에 "규칙 함수 ↔ 에이전트 도구" 표를 둔다 (기존 문서와 충돌하지 않게 새 파일)
    - 함수 이름, 인자, 반환, 부르는 쪽, 도구 설명 문구 출처(prompts.py 상수)
  - `checks.py` 독스트링은 이미 맞으므로 링크만
  - CPA-46 2절은 "compute_pace는 strategist 도구로 연결됨"으로 정리하도록 댓글
- 예상 효과: 완료 기준 2개 충족. 코드 변경 0
- 실질 이점: 통제·추적 10 (명세 단일 출처)
- 비용·리스크: 1~2시간. reason 문장·evidence 형식 차이는 그대로 남음

## Option B — A + 화면용 reason 문장 다듬기
- 접근: A + `checks.py`의 reason 중 화면에 어색한 것만 문장으로 고침 (예: DUPLICATE "이미 받은 같은 공고라 다시 알리지 않음", 해시는 evidence 쪽으로)
- 예상 효과: 침묵 기록 화면(CPA-43)의 문장 품질
- 실질 이점: 실제 유용성 30 (사용자가 읽는 문장)
- 비용·리스크: 반나절. 호성 님 파일·테스트를 건드림 → 호성 님 동의 필요. reason 문자열을 검사하는 테스트 수정

## Option C — A + 형식 통일
- 접근: A + `GateResult.evidence`를 `list[str]`로, compute_pace의 p_offer를 내부 값으로 숨김
- 예상 효과: 변환 코드 제거, 형식 일관성
- 실질 이점: 작은 유지보수 이점
- 비용·리스크: 하루. 팀 공통 형식 변경이라 역할 분담 문서 수정·공지가 먼저(CLAUDE.md). check_* 테스트 다수 수정, 마감 직전 충돌 위험

## 재검토 (PR #20 CPA-30 반영, 2026-12-16 18:00)
- PR #20이 메인 외부 행동 도구 3개(send_reply·add_calendar_event·submit_application)의 인자와 설명 문구를 `agent/prompts.py`에 넣었다. 명세 표에 이 3개도 넣는다(설명 문구 출처 = prompts 상수)
- add_calendar_event 인자는 `date, kind, company, title`(CalendarItem 기준)로 확정됨. CPA-46 3-1의 `title, start, end?` 안은 쓰이지 않음 → 표에 그대로 적는다
- 옵션 판단은 바뀌지 않음

## Recommendation
A. 시그니처는 이미 main에 있어 문서로 확정하면 이슈가 끝난다. B의 문장 다듬기와 C의 형식 통일은 오후 회의(CPA-5)에서 호성 님과 합의되면 따로 진행한다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (문서 / 문서 + 문장 / 문서 + 형식 변경)
- [x] 정답이 하나인 판정은 코드: 변경 없음
- [x] 근거 경로: 변경 없음
- [x] 외부 행동: 해당 없음
- [x] 공통 형식: A는 깨지 않음. C는 깨므로 영향 범위(GateResult 쓰는 곳: checks.py, subagents/tools.py, 테스트 5개 파일)를 적음
- [x] 측정: pytest 그대로 통과(A는 코드 변경 없음)
- [x] 마감 안에 끝난다
- [x] 더 단순한 대안: A가 가장 단순
리뷰: (아직 없음)

## Decision
A (사용자 2026-12-16 18:07, "메인과 충돌 없는 작업부터, CPA-3 작업"). main과 열린 PR 어느 것과도 겹치지 않게 새 파일 하나로 한다.

## Result
- `docs/tools-spec.md` 새로 작성. 규칙 함수 7개, 서브에이전트 도구 3개(run_gate·check_schedule·compute_pace_tool), 메인 외부 행동 도구 3개(PR #20)의 인자·반환·설명 문구 출처를 표로 정리. 열린 항목 4개는 CPA-5 회의 안건으로 남김
- `checks.py` 독스트링은 PR #15에서 이미 시그니처와 맞음(변경 없음)
- 코드 변경 없음 → pytest 결과 영향 없음. main 기준 새 파일 2개라 열린 PR(#16~#20)과 충돌 없음
