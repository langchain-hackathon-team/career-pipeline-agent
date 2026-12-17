---
task: CPA-71
owner: 전민기
status: approved
---

# CPA-71 일정 충돌 판정 보강: 종일 준비 일정도 충돌로 (E13 핵심 데모)

## Goal
- 완료 기준
  - E13 형태 캘린더(12/18 `kind: prep` 종일 "과제 마무리", 과제 `kind: test` end_date 없음)에서 12/18 14:00 면접 제안이 `conflict: true`
  - 대체 후보가 12/21(월) 이후로만 나오고, 12/15~12/19 안의 대체 일시는 validate_slots가 막는다 (E13 expected.json alternatives_avoid)
  - 기존 테스트 유지
- 따르는 기준: CPA-39 Schedule Validity 100%, CPA-40 7절(일정 충돌은 코드), 12/17 점검 M-1·M-5
- Baseline (main 6a729fc)
  - `rules/schedule.py` conflicts(): 기간 일정은 kind=test만, 시각 없는 일정은 `BLOCKING_KINDS=("interview","test")`만 그날 종일 막힘
  - E13 overlay로 실제 계산 (cpa-18 브랜치 데이터, 오늘 12/14, 코어웍스 12/18 14:00~15:00):
    - 지금: conflicts [], candidates [] → writer 지시문 "conflict=false면 수락 회신"
    - validate_slots(12/16, 12/21) → 통과 (12/16은 누리랩 면접 준비 prep 종일)
  - 지금 데모가 맞는 이유: workspace/AGENTS.md:63 "하루 종일 비워 둔 일정과 겹치면 충돌" 문장을 메인 모델이 따름. 코드 결과와 지시문이 반대
  - ScheduleGuard(writer 훅)도 같은 conflicts()를 써서 잘못된 대체 일시를 못 막음
  - A 적용 시 기본 workspace 변화: 12/16(누리랩 면접 준비 prep)에 다른 회사가 제안하면 false → true. E07(12/18 14:00)은 그대로 false

## 범위
- 코드: src/rules/schedule.py (BLOCKING_KINDS, 모듈 docstring 7행·30행 주석), tests/test_schedule.py
- 지시문·문서: src/agent/prompts.py writer 일정 단락(M-5), workspace/AGENTS.md:63(충돌 여부는 check_schedule 결과를 따르도록 정합), docs/subagents-spec.md:84
- 범위 밖: E13 캘린더 데이터(임도유 님 cpa-18 브랜치), CalendarItem 스키마

## Idea
1. 사용자가 캘린더에 시각 없이 적은 준비(prep) 일정은 "그날을 비워 둔 것"으로 본다. 면접·테스트와 같은 취급
2. 서류(document)·기타(other)는 마감 표시·메모라 종일 막지 않는다 (과하게 막으면 후보가 사라짐)
3. 코드가 충돌을 확실히 잡으면 writer는 코드 결과를 따르면 된다. 지시문은 보조로 남긴다

## Option A — 종일 준비 일정도 막음 + writer 지시문 정리 (추천)
- `BLOCKING_KINDS = ("interview", "test", "prep")`, docstring (c) 문장 갱신
- 기간 일정(end_date 있음)은 지금처럼 test만 (준비 기간을 길게 적은 경우까지 막지는 않음)
- writer 지시문: "conflict=false면 수락" 앞에 "check_schedule 결과가 판단 기준이다. 결과와 다르게 판단하지 않는다" 한 줄
- AGENTS.md:63: "하루 종일 비워 둔 일정과 겹치면 충돌" → "충돌 여부는 writer의 check_schedule 결과를 따른다(시각 없는 면접·테스트·준비 일정은 그날 종일 막힘)". 메인과 writer가 다르게 판단하지 않게
- 테스트 9개 (E13 형태 fixture): (1) 12/18 14:00 충돌 (2) 후보 첫날 12/21 (3) validate_slots가 12/16 거부 (4) 자기 회사 prep은 막지 않음 (5) 시각 있는 prep은 시간만 막음 (6) 시각 없는 document·other는 막지 않음 (7) 기간 prep(end_date)은 막지 않음 (8) 도구 출력이 "기존 일정(준비)"로 회사명 없이 나옴 (9) writer 훅: slots에 12/16이 오면 12/21 이후로 다시 고름
- 실험 결과: 이 한 줄로 기존 310 테스트 그대로 통과, E13 후보 12/21 10:00부터
- 결과: E13 핵심 데모가 지시문 없이 코드로 맞음
  - 한계: E13에서 후보가 12/21부터인 것은 12/15(test)·12/16(prep)·12/17(면접)·12/18(prep)이 각각 막히고 12/19가 토요일이기 때문. 과제 기간 자체(12/15~12/19)는 캘린더에 end_date가 없어 코드가 모름 → 데이터 정리(B)를 같이 하면 확실
- 비용: 1~2시간

## Option B — 데이터만 (임도유 님께 요청)
- E13 캘린더를 `{date: 12-15, end_date: 12-19, kind: test}` 한 줄로 바꾸도록 요청. 코드 변경 없음
- 결과: E13은 맞지만, 사용자가 실제로 "종일 준비"를 적으면 같은 문제가 재발. 남의 브랜치라 조율 필요

## Option C — 시각 없는 일정은 종류와 상관없이 종일 막음
- `else: hit = True` (document·other 포함)
- 결과: 더 단순하지만 서류 마감일·메모 날도 면접 불가가 되어 후보가 줄어듦 (서류(document)·기타(other) 일정이 있는 날 전부). 다른 시나리오 기대값 변화 위험

## Recommendation
A. 코드 한 줄로 "하루 종일 준비" 일정을 잡아 E13이 지시문 없이도 맞고, 과하게 막지 않는다. B는 다른 데이터에서 재발하고, C는 서류 마감일까지 막는다. 과제 기간을 end_date로 적는 데이터 정리(B)는 임도유 님께 별도로 제안해 병행하는 것을 권장.

## Verify
- [x] 세 옵션이 실제로 다르다 (prep 추가 / 데이터만 / 모든 종류)
- [x] 정답이 하나인 것(충돌 여부)은 코드, 어느 후보를 고를지·문장은 LLM
- [x] 근거: Conflict.path(캘린더 파일)가 evidence에 남음 (기존 그대로)
- [x] 외부 행동 승인 그대로
- [x] 공통 형식 변화 없음 (ScheduleResult·CalendarItem 그대로)
- 측정
  - 단위: 위 5개 + 전체 pytest
  - 실제 모델(사용자, cpa-18 브랜치에 이 변경을 얹어서): `PYTHONPATH=src python -m agent.scenarios E13 --env .env` → ACT SCHEDULE_CONFLICT, 대체 일시 12/21 이후
- [x] 더 단순한 대안(B) 검토함
- 리스크
  - 면접 준비(prep) 종일 일정이 많으면 후보가 줄어듦 → 후보 탐색 21일이라 영향 작음, 시각을 적은 prep은 시간만 막음
  - 하루짜리 prep은 막고 기간 prep(end_date)은 막지 않는 비대칭 (긴 준비 기간 전체를 막지 않으려는 의도)
  - 면접이 옮겨진 뒤 남은 prep 항목이 다른 회사 후보를 계속 막음 (캘린더 갱신은 executor 몫)
  - 회사 매칭 실패로 exclude_company가 ""면 자기 회사 prep도 막음 (기존 동작)
리뷰: Fable 5.2 (2026-12-17) approve with changes → 반영함 (후보 12/21의 실제 이유와 한계, AGENTS.md:63·spec 정합, 테스트 9개, 기본 캘린더 변화, 리스크 추가)

## Decision
A (사용자 선택, 2026-12-17 17:15 KST)

## Result
- 기준: main 6a729fc. 테스트 283 passed (273 + 10), wsformat check OK. 수정 전 코드로 새 테스트를 돌리면 6개 실패 확인
- schedule.py: BLOCKING_KINDS에 prep, docstring에 막는 것·안 막는 것
- writer 지시문: 충돌 여부는 check_schedule 결과로만. AGENTS.md "하루 종일" 문장을 도구 결과를 따르도록 바꿈. subagents-spec 충돌 정의
- 테스트 10개(계획 9 + document·other 둘로 나눔)
- 남은 확인(사용자): cpa-18 브랜치에 얹어 `PYTHONPATH=src python -m agent.scenarios E13 --env .env` → ACT SCHEDULE_CONFLICT, 대체 일시 12/21 이후
