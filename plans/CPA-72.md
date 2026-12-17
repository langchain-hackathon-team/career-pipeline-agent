---
task: CPA-72
owner: 임도유
status: approved
---

# CPA-72 파이프라인 점검 후속 (임도유 담당 D-1·D-4·D-5·D-6·D-7)

## Goal
- 12/17 전체 파이프라인 점검(main 6a729fc)에서 나온 임도유 담당 문제를 고친다. 기준: 이슈 CPA-72
- Baseline: PR #34(CPA-64) 위. 실제 모델 E01–E14 14/14 (12/17 14:09)

## Idea
- D-1 재생: 이벤트마다 예외를 잡아 DEFER(INSUFFICIENT_EVIDENCE, by=gate, revisit_at=다음날)로 기록하고 inbox에 둔다. Decision이 없을 때도 같다(보관하지 않음). revisit_at은 앞 10자만 읽고, revisit_at 없는 DEFER는 판단한 날 +1일에 다시 본다
- D-4: EVENT_MESSAGE를 AGENTS.md 1단계와 맞춘다(원문은 intake에게 넘김)
- D-6: 재생이 에이전트를 부르기 전에 check_duplicate로 같은 원문(rule=DUPLICATE)만 막고 SILENT(by=gate)로 기록·보관. 이미 지원한 공고(CLOSED) 같은 판단은 계속 에이전트(gatekeeper)가 한다
- D-5: add_calendar_event에 replaces_date(바꿀 기존 일정 날짜)를 더한다. executor가 같은 회사·종류의 기존 일정이 그날 있는지 다시 확인하고, 있으면 지우고 새 일정을 넣는다(구글 사본도 지움). 없으면 거부
- D-7: replay `--env`(기본 .env가 있으면 읽음), README 실행 4단계, CLAUDE.md "스텁" 문구 정리

## Option A — 높음만 (D-1·D-7)
- 모델 행동이 바뀌지 않음. 1~2시간

## Option B — 높음·중간 전부 (D-1·D-4·D-5·D-6·D-7)
- 반나절~1일. D-4는 모델 행동이 바뀌므로 실제 모델로 다시 확인

## Option C — B + 화면(session) 쪽 중복 차단·보관까지
- session.py·app/은 호성님 코드라 팀 동의가 먼저. 마감 리스크

## Recommendation
Option B. 화면 쪽은 호성님께 같은 방식을 전달한다.

## Verify
- [x] 세 옵션이 범위로 구분된다
- [x] 정답이 하나인 판정(중복·날짜 파싱·예외 처리)은 코드가 한다
- [x] 외부 행동은 승인 없이 실행되지 않는다(교체도 승인 뒤 executor에서만)
- [x] 공통 형식: decisions.jsonl by=gate는 docs/decision-format.md에 이미 있음. CalendarItem 형식은 그대로
- [x] 측정: 단위 테스트 + 실제 모델 E01–E14
리뷰: PR 리뷰로 받음

## Decision
Option B (높음·중간 전부). 2026-12-17, 임도유 선택

## Result
2026-12-17, Option B 구현.

- D-1 `replay.py`: 이벤트마다 예외를 잡아 DEFER(INSUFFICIENT_EVIDENCE, by=gate, revisit_at=다음날)로 기록하고 inbox에 남김. Decision이 없을 때도 같음(보관 안 함). 실행 기록 실패는 판단에 영향 없음. `replay_inbox`는 정리 단계 오류도 다음 이벤트를 막지 않음. revisit_at은 앞 10자만, 없으면 판단한 날 +1일. 시나리오 실행기는 재생이 넘긴 오류를 error 칸에 남김
- D-6 `replay.py`: 에이전트 호출 전 `check_duplicate`가 같은 원문(DUPLICATE)을 찾으면 SILENT(by=gate)로 기록하고 `logs/processed/`로 보관. 이미 지원한 공고(CLOSED) 등은 계속 에이전트가 판단. 화면(session) 경로는 호성님께 전달
- D-4 `prompts.py`: EVENT_MESSAGE를 AGENTS.md 1단계와 맞춤(원문은 intake에게). 메인의 /inbox 읽기 자체는 막지 않음
- D-5 `executor.py`·`tools.py`·`prompts.py`: add_calendar_event `replaces_date`. 승인 직전 기존 일정(같은 회사·종류, 그날)을 다시 확인하고 없으면 거부. 구글 사본(outbox 기록)을 먼저 지운 뒤 md 교체, 결과 문장 "일정 변경: 전 → 후", outbox에 replaces 기록
- D-7: `replay --env`(기본 .env 있으면 읽음), README "실행 방법" 4단계, CLAUDE.md 스텁 문구 정리
- 테스트: 재생 5개, executor 3개 추가. 전체 298 passed (#13 시나리오 합치면 320)
- 실제 모델(Sonnet 5.5, #13 합친 상태) E01–E14 1회: 14/14. E05는 에이전트를 부르지 않고 gate가 SILENT·DUPLICATE (0초)
- 남은 것: CPA-15 측정에서 E13 1회 실패의 원인 중 "메인이 초안 쓰기와 send_reply를 같은 차례에 호출"은 아직 지시문 수준. 도구 병렬 호출을 끄는 방법은 별도 검토
