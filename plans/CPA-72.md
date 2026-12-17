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
