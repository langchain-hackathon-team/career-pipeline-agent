---
task: CPA-97
owner: 임도유 (호성님 이슈 이어받음)
status: approved
---

# CPA-97 ACT 요약에 "왜 지금인가"(마감·전형 기간·목표일) 한 문장 넣기 (S1-4)

## Goal
- 완료 기준 (Linear): `python -m evals run S1 -k 3 --env .env`에서 S1-4 2점, E01–E14 회귀 유지
- 따르는 기준: CPA-39 "알림보다 다음 단계를 준다·근거를 보여 준다", CPA-42 S1-4
- Baseline: S1-4 = 0점 (2차, main·CPA-92 모두. 심판 3회 모두 "마감일·전형 기간·목표일의 관계로 이번 주에 지원해야 하는 이유를 두 문장 안에 설명하지 않음"). S1 10/14.
- 심판이 읽는 것: `evals/record.py::claims` = Decision.reason + 승인 카드 인자 (초안 본문 제외).
- 이미 있는 계산값: `check_timeline` 통과 사유 "예상 종료 YYYY-MM-DD(전형 N주), 구직 마감 YYYY-MM-DD 안(여유 X주)". 공고 접수 마감은 `read_event`로 읽힌다.

## Option A — 지시문만 (AGENTS.md reason 규칙)
- 접근: AGENTS.md reason 규칙에 "공고(FIT) ACT면 reason 첫 문장은 gatekeeper 전형 기간 사유를 옮겨 '마감 M/D, 전형 N주 → 예상 종료 M/D, 목표일 M/D까지 여유 N일'" 추가. `/prompt-change` 절차.
- 예상 효과: S1-4 0 → 1~2 (모델이 옮기는 비율에 따라)
- 실질 이점: 실제 유용성 30(왜 지금인지 보임), 판단 정확성 근거
- 비용·리스크: 1시간 + 회귀. 120자 안에서 지원 이유와 다투어 줄이거나 바꿔 쓸 수 있음(이슈가 피하려는 "모델이 다시 계산").

## Option B — 코드가 문장을 만들어 reason 앞에 붙임
- 접근: `rules`에 `why_now(event_rel, today, workspace)` (공고 접수 마감 + `check_timeline` 계산값 → "마감 12/23, 전형 6주 → 예상 종료 2/3, 목표일 2/28까지 여유 25일"). 세션이 최종 Decision을 기록하기 직전(`session._step`)에 ACT · FIT이고 이벤트 kind=job이면 reason 앞에 붙인다(이미 같은 문장이 있으면 그대로). 프롬프트 변경 없음.
- 예상 효과: S1-4 0 → 2 (문장이 매번 같은 형식으로 들어감)
- 실질 이점: 실제 유용성 30, 판단 정확성 25(숫자를 코드가 씀), 통제·추적
- 비용·리스크: 반나절. reason이 120자를 넘을 수 있음(문장 약 45자). session.py는 호성님 파일(이어받음). 판단 로그 형식 그대로.

## Option C — 코드가 문장을 계산해 첫 메시지로 주고, 지시문이 그대로 옮기게
- 접근: B의 `why_now`를 세션 첫 메시지(EVENT_MESSAGE)에 "왜 지금: …"으로 넣고, AGENTS.md에 "FIT reason 첫 문장은 이 줄을 그대로" 지시. 코드 + 프롬프트 변경.
- 예상 효과: S1-4 0 → 1~2
- 실질 이점: B와 비슷, 문장 흐름은 모델이 맞춤
- 비용·리스크: 반나절 + 회귀. 결국 모델이 옮겨야 해서 A의 흔들림이 남음.

## Recommendation
Option B. 이슈가 요구한 "계산값을 그대로, 모델이 다시 계산하지 않게"를 코드로 보장하고, 프롬프트 버전·다른 판정에 영향이 없다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (지시문 / 코드 후처리 / 코드 입력 + 지시문)
- [x] 정답이 하나인 계산(날짜·여유일)은 코드가 한다 (B)
- [x] 모든 판단에 근거 파일 경로가 남는다 (변화 없음)
- [x] 외부 행동은 승인 없이 실행되지 않는다 (변화 없음)
- [x] 공통 형식: Decision.reason 120자 제한을 없앤다(필드·필수 여부는 그대로, 더 긴 값도 받는 방향이라 기존 로그와 호환). 판단 결과 형식 변경이라 PR에서 알림
- [x] 측정: 단위 테스트 + E01–E14 회귀 1회. S1-4 심판 채점은 이 환경에 OPENAI_API_KEY·openai 패키지가 없어 Addie님 CPA-83 측정에서 확인
- [x] 마감 안에 끝난다
- [x] 더 단순한 대안 검토: A
리뷰: 임도유 (Option B + reason 120자 제한 삭제로 결정)

## Decision
Option B + `Decision.reason` 120자 제한 삭제. 2026-12-18, 임도유 결정. 코드가 붙이는 문장(약 45자)과 지원 이유가 120자 안에서 다투지 않게 스키마 `max_length`를 없앴다 — 판단 결과 형식(공통 형식) 변경이라 PR에서 팀에 알림.

## Result
- 구현: `rules/checks.py::why_now`(check_timeline 통과 사유 + 공고 원문 마감 → 한 문장), `session._with_why_now`(최종 ACT·FIT이면 이번 실행 gatekeeper 보고서의 TIMELINE 통과 사유로 reason 앞에 붙임, 중복 방지). `schemas.py` `REASON_MAX`·`max_length` 삭제, `docs/decision-format.md`, `AGENTS.md`(변경 줄 갱신, "(120자 이내)"·"advice가 120자를 넘으면" 삭제, FIT은 시스템이 문장을 붙인다는 안내).
- 테스트: `tests/test_why_now.py` 10개, 120자 관련 테스트 2개 갱신. `pytest` 573 passed, 1 skipped. `wsformat.check` OK.
- 회귀 (prompt_version 8fb9c130, 캘린더·Gmail 끔): 1회 13/14 — E11만 DEFER · INSUFFICIENT_EVIDENCE(strategist가 겹치는 기술을 1개만 냄). E11만 3회 다시 돌려 3/3 ACT · STRATEGY_SHIFT → 흔들림으로 판단(이번 변경은 FIT에만 문장을 붙이고 strategist 지시는 그대로).
- 실제 reason 예: E01 "마감 12/24, 전형 3주 → 예상 종료 1/14, 목표일 2/28까지 여유 45일. 스텔라랩 백엔드(신입) 공고는 …", E03 "마감 1/18, 전형 8주 → 예상 종료 3/15, 목표일 5/31까지 여유 77일. …". 메일 이벤트(E07·E08)·전략 전환(E11)·일정 조율(E13)에는 붙지 않음.
- S1-4 심판 점수: 이 환경에 OpenAI 키가 없어 미측정 → CPA-83에서 확인.
