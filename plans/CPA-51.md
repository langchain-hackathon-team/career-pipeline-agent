---
task: CPA-51
owner: 전민기
status: approved
---

# CPA-51 일정 충돌 검사·가용 시간 계산 도구 (핵심 데모)

## Goal
- 완료 기준 (Linear CPA-51):
  - `calendar/*.md`의 시각·기간 일정과 `my/goal.md`의 `daily_hours`·`rest_days`로 일정 충돌과 가용 시간을 계산하는 도구
  - 대체 일시 후보 2~3개는 모두 충돌 검사를 통과 (CPA-39 Schedule Validity 100%)
  - 초안·후보에 다른 회사 이름·전형 정보 없음
  - CPA-40 기준표 11행(SCHEDULE_CONFLICT)과 연결. 사유 코드 추가는 팀 회의 결정을 따름
- 따르는 기준: CPA-39 핵심 사용 시나리오(B사 과제 12/15~19 진행 중, A사 면접 제안 12/18 14:00), CPA-40 7절(충돌·가용 시간은 코드, 후보 선택·초안은 에이전트), 사용자 방향(LLM 중심, 룰 최소화)
- 선행: CPA-47 후속(`CalendarItem.start·end·end_date`, `Goal.daily_hours·rest_days`, `DraftReport.slots·recipient`, writer 수신자 대조 훅)
- Baseline: 일정 충돌을 계산하는 코드 없음. writer는 대체 일시를 낼 근거가 없음 → 핵심 데모 불가

## Idea
1. **계산 함수** `src/rules/schedule.py` (LLM import 없음, 결정적, 시간은 모두 KST naive):
   - 충돌 정의: 제안 일정이 (a) 시각 있는 일정과 시간이 겹치거나, (b) 다른 회사 `test` 기간 일정(`date`~`end_date`) 안에 들어가면 충돌. 시각 없는 하루 일정(기본 W51 누리랩 면접 등)은 그날 종일 막힘
   - `available_hours(from, to)`: 쉬는 요일 제외, 하루 `daily_hours`에서 면접 비용(면접 시간 + 이동 2시간)을 뺀 합. 판정 임계값이 아니라 근거 수치로만 씀(과제에 필요한 시간 데이터가 없음). 예: 12/16~18 기준 12시간 → 면접 수락 시 9시간
   - `candidate_starts(after, length, n<=10)`: 후보 시작 시각 목록(정시 시작, 평일 10~18시, 점심 12~13시 제외, 쉬는 요일·공휴일 12/25 제외, 막힌 시간대 제외). 과제 기간이 있으면 기간이 끝난 다음 영업일부터. 여러 주 파일을 읽고 없는 주는 빈 일정으로. LLM이 시간 계산을 하지 않도록 연속 구간이 아니라 후보 목록으로 줌
   - `validate_slots(slots, length, today)`: 후보 개수 2~3, 길이가 면접 길이와 같음, today 이후, 서로 겹치지 않음, 모두 충돌 없음
2. **도구** `check_schedule(event_path, date, start, end, today)` (`src/agent/subagents/tools.py`): 충돌 여부, 겹치는 일정은 회사 이름 대신 "기존 일정(테스트 기간)"처럼 가린 문구로, 준비 시간 변화, 후보 시작 시각 목록. 회사 이름·근거 경로는 도구 artifact(근거용)에만 두고 LLM이 보는 content에는 넣지 않음. `end`가 비면 60분
3. **연결 (판정 위치)**: 메일 이벤트는 gate 통과 후 writer로 간다(`docs/subagents-spec.md` 흐름). writer에게 `check_schedule` 하나를 주고, 프롬프트를 "intake가 준 면접 일시(`EventFacts.dates`의 date·time·end_time)로 check_schedule을 먼저 부른다 → 충돌이면 후보 중 2~3개를 골라 조율 메일, 충돌이 없으면 수락 회신"으로 바꿈(CPA-47 후속의 "task에 적힌 가능한 시간 중" 문구 교체). 메인은 DraftReport에 `slots`가 있으면 ACT(일정 조율), 없으면 ACT(회신)로 옮김
4. **훅 강제** (writer):
   - `validate_slots` 실패 시 1회 재시도 요청 대신 코드가 후보 목록에서 가장 이른 3개로 바꿔 넣고 표시(A 방식 폴백, 초안이 아예 안 나오는 일 방지)
   - 초안 파일 본문과 `slots.why`에서 `/companies`의 다른 회사 이름·slug(수신 회사 제외)를 찾으면 NEED_INFO
   - 초안 본문의 시각 표기(`MM/DD HH:MM` 등)가 slots와 다르면 NEED_INFO
5. **데이터**: 테스트 픽스처 — today 12/16, 코어웍스 과제 12/15~19(`test`, end_date), 누리랩 1차 면접 메일(발신자 있음, 12/18 14:00 제안), 누리랩 `in_progress` 지원. 시나리오 번호·폴더는 호성님 PR #13(CPA-18) 범위라 회의 결정을 따름
6. **rule 값**: `rule=FIT`은 뜻이 틀림. `Rule`에 `SCHEDULE_CONFLICT` 추가(기존 값 불변)를 역할 분담 문서 수정과 함께 팀에 제안하고, 결정 전까지 메인 매핑은 문서에 "임시 ACT, rule=null"로 적음

## Option A — 코드가 후보까지 정함
- 접근: `check_schedule`이 빈 시간대에서 후보 3개를 직접 골라 반환(가장 이른 순). writer는 그대로 옮겨 메일 문장만 씀
- 예상 효과: Schedule Validity 100%, 후보가 항상 같음
- 실질 이점: 판단 정확성(25)
- 비용·리스크: 반나절(짐작). "가장 이른 시간"은 사용자 선호(오전·오후, 준비 여유)를 반영 못 함 → 개인화 약함. 사용자 방향(룰 최소화)과 거리가 있음

## Option B — 코드는 계산·검증, LLM은 후보 선택
- 접근: Idea 1~3 그대로. 코드는 충돌·가용 시간·빈 시간대를 계산하고 마지막에 검증만. 빈 시간대 중 무엇을 고를지(과제 마감 직후, 준비 시간 확보, 선호)는 writer가 `preferences.md`와 맥락으로 판단
- 예상 효과: Schedule Validity 100%(훅 검증), 후보 선택은 맥락 반영
- 실질 이점: 실제 유용성(30) 핵심 데모, 판단 정확성(25), 개인화(15)
- 비용·리스크: 하루(짐작). LLM이 빈 시간대 밖을 고르면 훅이 NEED_INFO로 막아 초안이 안 나옴 → 프롬프트에 "도구가 준 시간대에서만" 명시, 측정

## Option C — LLM이 캘린더를 직접 읽고 후보 제안, 코드는 검증만
- 접근: 도구 없이 writer가 캘린더 파일을 읽어 충돌을 판단하고 후보를 제안. 훅의 `validate_slots`만 코드
- 예상 효과: 코드 최소. 날짜·시간 계산을 LLM이 해 후보가 자주 검증에 걸릴 수 있음(측정 전)
- 실질 이점: 확장성(형식 변경에 강함)
- 비용·리스크: 반나절(짐작). CPA-40 7절 "날짜 계산·가용 시간·충돌은 코드"와 어긋남. 검증 실패 시 재시도 루프가 필요해 비용·지연 증가

## Recommendation
B. 정답이 하나인 계산(충돌·가용 시간·빈 시간대)과 마지막 검증은 코드라 CPA-40 경계와 Schedule Validity 100%를 지키고, 어느 시간을 제안할지는 LLM이 맥락으로 정해 사용자 방향과 개인화를 살린다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (코드가 후보 결정 / 코드 계산·LLM 선택·코드 검증 / LLM 계산·코드 검증)
- [x] 정답이 하나인 판정(충돌·가용 시간)은 코드, 에이전트는 후보 선택·문장만
- [x] 모든 판단에 근거 파일 경로가 남는다: 도구 결과에 `calendar/<주>.md`, `my/goal.md`, 메일 경로
- [x] 외부 행동은 승인 없이 실행되지 않는다: 도구는 계산만. 발송·캘린더 추가는 메인의 승인 도구(CPA-46)
- [x] 공통 형식을 깨지 않는다: `Rule`에 SCHEDULE_CONFLICT 추가는 팀 제안만. 결정 전까지 `ACT`, `rule=null`. 영향: CPA-1·3
- [x] 측정 방법: `pytest` — 데모 데이터(과제 12/15~19, 면접 12/18 14:00)에서 충돌 검출, 주말 제외, 하루 4시간 계산, 후보 검증 실패 시 폴백, 다른 회사 이름이 초안에 있으면 NEED_INFO, 본문 시각 ≠ slots면 NEED_INFO, 충돌 없는 면접은 수락 회신(비충돌 분기). 사용자 실행: 실제 모델로 데모 1건 5회, 검증 통과율
- [x] 마감 안에 끝난다: CPA-47 후속 머지 뒤 12/17~18
- [x] 더 단순한 대안(A·C) 검토함
- 기본값(리뷰 제안, 바꿀 수 있음): 후보 시간대 평일 10~18시·점심 제외, 면접 비용 = 면접 시간 + 이동 2시간, 과제 기간 안 = 충돌
리뷰: 독립 리뷰(Claude Fable 5.2, 2026-12-16) — ① 검증 실패 시 초안 없음 → A 방식 폴백 ② 충돌 기준 미정으로 데모 불성립(과제는 시각 없는 기간) → 기간 안 = 충돌, 후보는 기간 끝난 다음 영업일부터, 여러 주 로드 ③ 판정 위치·writer 프롬프트 불일치 → writer가 EventFacts 일시로 도구 호출, 메인 매핑 명시 ④ 회사명 노출 → 도구 content에서 가리고 훅이 초안 검색 ⑤ 본문·slots 불일치 → 훅 대조, 검증 항목 확대 ⑥ 후보는 시작 시각 목록 ⑦ rule=FIT 틀림 → SCHEDULE_CONFLICT 팀 제안 ⑧ KST naive, 픽스처 ⑨ 기본값. 모두 반영

## Decision
옵션 B (사용자, 2026-12-16 16:53)

## Result
- `src/rules/schedule.py`: `check`(충돌·준비 시간 전후·후보), `conflicts`, `available_hours`, `candidate_starts`(하루 최대 3개, 10개), `validate_slots`, 여러 주 읽기(없는 주는 빈 일정)
- 도구 `check_schedule`(`src/agent/subagents/tools.py`): LLM에는 다른 회사를 가린 내용, artifact에는 근거
- writer: `check_schedule` 연결, 프롬프트(일정 메일이면 먼저 호출, 본문에는 `{{SLOTS}}`), 훅 `ScheduleGuard`
- 폴백 변경: 리뷰 ①의 "1회 재시도"는 넣지 않고 바로 코드가 후보를 고름(본문은 `{{SLOTS}}` 자리표시자라 본문·slots 불일치가 생기지 않음)
- 데모 수치: 12/18 14:00 제안 → 충돌(과제 기간 ~12/19), 준비 시간 12 → 9시간, 후보 12/21(월)부터
- 측정: `pytest` 151 passed(CPA-47 후속 138 + 새 13), 변이 확인: writer에서 ScheduleGuard를 빼면 새 테스트 5개 실패
- 남은 것: 실제 모델로 데모 1건 5회(사용자 실행), `Rule`에 SCHEDULE_CONFLICT 추가는 팀 회의, 데모 시나리오 overlay는 CPA-18(호성님 PR #13)과 번호 맞춘 뒤
