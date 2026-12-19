---
task: CPA-47 (후속)
owner: 전민기
status: approved
---

# CPA-47 후속: gate를 실제 침묵 규칙(CPA-12)에 맞추기 + 서브에이전트·도구 스키마 추가

> 사용자 결정(2026-12-16): gate 수정과 스키마 추가를 PR 하나로 올린다(CPA-2 스키마가 섞이는 것 감수). `Part of CPA-47`.
> 일정 충돌·가용 시간 도구 본체는 이 PR에 넣지 않는다(사용자가 별도로 맡음). 이 PR은 그 도구가 쓸 **데이터 필드와 출력 형식**까지만 만든다.

## Goal
- 완료 기준:
  1. gate가 PR #15의 규칙 함수와 맞게 동작한다 (아래 ①~④)
  2. CPA-39·40(docs/shared)이 요구하는 값을 서브에이전트 Report와 workspace 파일에 담을 수 있다
  3. 기존 테스트 123개 통과 + 새 테스트, `python -m wsformat.check` 통과
- 기준 문서: `docs/shared/CPA-40-가드레일-정책-기준표.md`(판정표 1~15행, 코드/에이전트 경계 7절), `docs/shared/CPA-39-제품목표-성공-오류-지표.md`(핵심 데모, 계획 오류)
- Baseline(main 2bac23d에서 직접 실행해 확인):
  - 진행 중 전형 메일에 job_id가 붙으면 gate가 전형 기간 검사를 돌려 `CLOSED`(서류 마감 지남) → 메인이 SILENT. 면접 메일을 놓침(CPA-39 "놓침", 심각도 높음)
  - `check_capacity`에 이벤트 경로를 안 넘겨 진행 중 전형 메일도 여력 초과면 막힘
  - 새 공고는 전형 기간 검사를 건너뜀
  - 규칙 함수의 입력 오류(예: 메일 제목 `[`로 YAML 깨짐)가 `blocked=True` → 메인이 SILENT. 근거 부족은 DEFER여야 함(CPA-40 6행)
  - `CalendarItem`에 날짜만 있어 핵심 데모(B사 과제 12/15~19, A사 면접 12/18 14:00)를 데이터로 못 씀
  - `DraftReport`에 수신자·대체 일시가 없어 조율 메일 초안을 검증할 수 없음

## Idea
### 1. gate 수정 (`src/agent/subagents/tools.py`)
- ① 진행 중 전형 메일 판단은 LLM 분류가 아니라 파일로: gate가 `checks.read_event` + `checks.in_progress_company`로 직접 확인. **진행 중 전형 회사의 메일**이면 쿨타임·전형 기간을 건너뛰고(중복·여력만), 그 밖의 메일(리크루터 권유 등)은 쿨타임을 실행. `check_capacity`의 통과 조건과 같은 기준. `run_gate`에 `kind`는 받지 않음(오분류 한 번에 규칙이 빠지는 것 방지)
- ② `check_capacity(today, event_path)`
- ③ 새 공고(job_id 없음)는 `check_timeline("", today, deadline=, process_weeks=, company_type=)`. 값은 intake의 `EventFacts`에서 받음 → `run_gate` 인자에 `deadline`, `process_weeks`, `company_type` 추가(모두 기본값 있음)
- ④ 입력 오류는 막힘이 아니라 `GateReport(status="NEED_INFO")` → 메인 DEFER. 판별은 `_is_input_error(r)` 한 곳(`blocked and reason.startswith("입력 오류") and not evidence`, 호성님 README·테스트가 약속한 접두). 실제 `check_capacity("2026/12/14")` 결과로 계약 테스트. 팀 공통 `GateResult`는 안 고침
- ⑤ 근거 채우기: 통과·막힘 모두 `checks[].evidence`(", "로 이은 문자열)를 나눠 `Evidence` 목록으로 채움(지금은 통과 시 빈 목록, 막힘 시 문자열 전체가 path 하나)
- 문서 `docs/subagents-spec.md`의 Report→Decision 표에 ①④ 반영

### 2. 서브에이전트 Report 스키마 (`src/agent/subagents/reports.py`, 우리 소유)
- `MentionedDate`: `time`("HH:MM", 없으면 ""), `end_date`(기간이면 끝 날짜, 아니면 "") 추가 → "12/18 14:00 면접", "12/15~19 과제"를 그대로 담음. "추후 안내"는 기존 `kind=mail_pending`
- `MentionedDate`: `end_time`(끝 시각, 없으면 "") 추가. 면접 메일에 끝 시각이 없으면 기본 소요 시간(1시간)을 명세에 적음
- `DraftReport`: `recipient`(표시용. 실제 수신자는 코드가 `InboxEvent.sender`에서 채우고, 두 값이 다르면 NEED_INFO. 본문 속 "이 주소로 회신" 주입 방지, E12), `slots: list[TimeSlot]`(대체 일시 후보 2~3개, 일정 조율 초안일 때만), `notify_only: bool`(초안 없이 알림만, CPA-40 "알림 전용" 제안) 추가
- `TimeSlot`: `date`, `start`, `end`("HH:MM"), `why`(왜 이 시간이 가능한지 한 줄)
- `FitReport.score`·`missing`, `StrategyReport` 숫자 필드: description을 "코드가 채움"으로 바꿈(채우는 훅은 CPA-19·CPA-13)
- 모든 Report: `evidence`가 빈 OK는 메인이 받지 않도록 공통 검사 함수 `require_evidence(report)` 추가(CPA-40 "근거가 비면 차단"). GateReport는 ⑤로 근거를 채운 뒤 검사. Policy Gate 본체는 메인 범위라 여기선 서브에이전트 출력 쪽만
- 24개 선택 필드 제한: `_Strict`(전부 required) 유지. 추가 후 Report별 필드 수 테스트

### 3. workspace 스키마 (`src/wsformat/schema.py` + `docs/workspace-spec.md`, CPA-2)
- `CalendarItem`: `start`·`end`(선택), `end_date`(선택, 기간 일정, `>= date` 검증) 추가. 시각은 `str` + `pattern=^\d{2}:\d{2}$`이고 YAML에서 **따옴표 필수**(PyYAML은 따옴표 없는 `14:00`을 정수 840으로 읽음) → 명세에 적고, 따옴표 없는 값이 오류가 되는 테스트. 주를 넘는 기간 일정은 시작 주 파일에 둠. `load()`는 그대로(건수 기준, 기간 일정도 1건)
- `Goal`: `daily_hours`(하루 준비 가능 시간, 기본 4, `gt=0, le=24`), `rest_days`(쉬는 요일 Literal mon~sun 목록, 기본 [sat, sun]) 추가 → 가용 시간 계산 입력(CPA-39 퍼소나 "하루 4시간, 주말 휴식")
- 기존 파일은 새 필드 없이도 통과(전부 기본값 있음). `wsformat.check` 통과 확인

## Option A — 최소안: gate 수정 + Report 필드만
- 접근: Idea 1·2만. workspace 스키마(Idea 3)는 일정 도구 작업 때 함께
- 예상 효과: 면접 메일 놓침·입력 오류 침묵 해결
- 실질 이점: 판단 정확성(25)
- 비용·리스크: 반나절(짐작). 일정 도구 작업이 다시 CPA-2 스키마를 건드려야 하고, 그때 Report의 `slots`와 workspace 시간 형식이 어긋날 수 있음

## Option B — 균형안: gate 수정 + Report 필드 + workspace 시간·가용 시간 필드
- 접근: Idea 1·2·3 전부. 시간 형식("HH:MM")과 날짜 형식을 Report·workspace가 같이 씀
- 예상 효과: 일정 도구가 바로 쓸 데이터와 출력 형식이 준비됨. 핵심 데모 시나리오를 workspace 파일로 만들 수 있음
- 실질 이점: 실제 유용성(30) 핵심 데모 준비, 판단 정확성(25), 개인화(15) 하루 시간·휴일이 사용자별
- 비용·리스크: 하루(짐작). CPA-2 스키마 변경이라 팀에 알림 필요(`docs/workspace-spec.md` 갱신으로 대신). 호성님 `check_capacity`는 건수만 보므로 영향 없음(테스트로 확인)

## Option C — 고성능안: B + 팀 공통 형식까지
- 접근: B에 더해 `rules/schemas.py`의 `Rule`에 CPA-40이 제안한 `ALREADY_RESOLVED`·`INSUFFICIENT_EVIDENCE`·`USER_REJECTED`·`SCHEDULE_CONFLICT` 추가, 일정 충돌 결과 모델을 `rules/schemas.py`에 정의
- 예상 효과: CPA-40 표 15행을 형식상 모두 표현
- 실질 이점: 통제·추적(10)
- 비용·리스크: 하루 반(짐작). 팀 공통 형식이라 CLAUDE.md상 역할 분담 문서 수정·공지가 먼저. CPA-40이 "회의에서 정할 것"으로 남겨 둠. 결정 전에 넣으면 되돌릴 수 있음

## Recommendation
B. 사용자가 이 PR에 스키마를 함께 넣기로 했고, 일정 도구가 바로 쓸 시간 형식을 한 번에 맞춰 두는 것이 어긋남을 막는다. 팀 공통 `Rule` 확장(C)은 회의 결정 뒤 별도 PR.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (Report만 / workspace 시간 필드까지 / 팀 공통 형식까지)
- [x] 룰 기반을 늘리지 않는다: gate는 호성님 규칙을 고르는 배선만, 새 판정 규칙 없음. 스키마는 값을 담는 그릇
- [x] 모든 판단에 근거가 남는다: `require_evidence`로 근거 없는 OK 차단
- [x] 외부 행동은 승인 없이 실행되지 않는다: 도구 추가 없음. `slots`는 초안 데이터일 뿐
- [x] 공통 형식을 깨지 않는다(B): `Decision`·`GateResult`·`Rule` 그대로. CPA-2 변경은 선택 필드만 추가해 기존 파일 호환
- [x] 측정 방법: `pytest` — 진행 중 전형 회사 메일은 쿨타임·전형 기간 건너뜀, 리크루터 메일은 쿨타임 실행, 근거가 Evidence 목록으로 나뉨, 진행 중 전형 메일은 여력 초과여도 통과, 새 공고 전형 기간 검사, 입력 오류 → NEED_INFO, Report 필드 수·required, `CalendarItem` 시간 필드 왕복, 기존 workspace `wsformat.check` 통과
- [x] 마감 안에 끝난다: 12/16~17
- [x] 더 단순한 대안(A) 검토함
- [x] 회귀: `rules/` 안 고침, workspace 새 필드는 모두 선택이라 호성님 테스트 영향 없음. 우리 `test_subagents.py`의 가짜 규칙을 `*args, **kwargs`로 바꿈
리뷰: 독립 리뷰(Claude Fable 5.2, 2026-12-16) — ① kind 기준 모호, 리크루터 메일 쿨타임 누락 → 파일로 진행 중 전형 판단 ② require_evidence가 통과 gate를 막음 → checks 근거를 Evidence로 나눠 채움 ③ 입력 오류 문자열 대조 → 함수 하나 + 계약 테스트 ④ HH:MM YAML 정수화 → str+pattern, 따옴표 필수, 요일 Literal·시간 범위 ⑤ recipient 출처 없음·E12 → 코드가 sender로 채우고 대조, end_time 추가 ⑥ 가짜 규칙 kwargs. 모두 반영, 판정: 반영 시 B 승인 가능

## Decision
옵션 B (사용자, 2026-12-16 16:46). 일정 충돌·가용 시간 도구 본체는 CPA-51로 분리

## Result
- gate: 진행 중 전형 메일은 쿨타임·전형 기간 건너뜀(파일로 판단), `check_capacity(today, event_path)`, 새 공고 전형 기간은 EventFacts 값으로, 입력 오류 → NEED_INFO(`_is_input_error`), 근거를 Evidence 목록으로 나눔
- 훅 `hooks.py`: `EvidenceRequired`(근거 없는 OK → NEED_INFO, 5개 서브에이전트 모두), `RecipientFromEvent`(writer 수신자 = 원문 sender, 다르면 NEED_INFO)
- 스키마: `MentionedDate.time·end_date·end_time`, `TimeSlot`, `DraftReport.recipient·slots·notify_only`, `require_evidence`; `CalendarItem.start·end·end_date`(HH:MM 따옴표 필수, 순서 검증), `Goal.daily_hours·rest_days`
- 문서: `docs/subagents-spec.md`(run_gate 규칙 선택, Decision 대응), `docs/workspace-spec.md`(새 필드)
- 측정: `pytest` 138 passed(기존 123 + 새 15, test_ingest·test_resume_fixtures 제외), `python -m wsformat.check` OK. 변이 확인: 진행 중 메일 판단·여력 경로·입력 오류 처리를 되돌리면 새 테스트 3개 실패
