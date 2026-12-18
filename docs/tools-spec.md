# 규칙 함수·에이전트 도구 입출력 명세 (CPA-3)

규칙 함수(코드)와 그 함수를 감싼 에이전트 도구의 이름·인자·반환을 한곳에 모은 표다. 함수 동작의 세부는 각 모듈 문서가 기준이다. 침묵 규칙은 `src/rules/README.md`, 서브에이전트는 `docs/subagents-spec.md`를 본다.

- 모델이 읽는 도구 설명 문구는 `src/agent/prompts.py` 상수가 단일 출처다(CLAUDE.md). 이 문서는 문구를 옮겨 적지 않고 상수 이름만 적는다.
- 날짜는 `YYYY-MM-DD`, 시각은 `HH:MM`(24시간)이다. 경로는 workspace 기준이고 앞 `/`는 있어도 없어도 된다.
- 규칙 함수는 LLM 없이 결정적으로 돈다. 입력이 잘못되면 막는 쪽으로 끝난다(fail-closed). 도구는 이것을 `NEED_INFO`(메인은 DEFER)로 돌려준다.
- workspace 위치는 키워드 인자 → 환경 변수 `CPA_WORKSPACE` → 저장소 `workspace/` 순서로 정한다. 에이전트 backend를 임시 폴더로 만들면 `CPA_WORKSPACE`도 같은 경로로 넘긴다.

## 1. 규칙 함수 (`src/rules/`, LLM·deepagents import 금지)

| 함수 | 인자 | 반환 | 부르는 곳 |
| --- | --- | --- | --- |
| `checks.check_duplicate` | `event_path` | `GateResult` (DUPLICATE·CLOSED) | `run_gate` |
| `checks.check_rejected` | `event_path` | `GateResult` (USER_REJECTED) | `run_gate` (공고 이벤트만, CPA-80) |
| `checks.check_cooldown` | `company, today` | `GateResult` (COOLDOWN) | `run_gate` |
| `checks.check_timeline` | `job_id, today, *, deadline, process_weeks, company_type` | `GateResult` (TIMELINE·CLOSED) | `run_gate` |
| `checks.check_capacity` | `today, event_path=None` | `GateResult` (CAPACITY) | `run_gate` |
| `pace.compute_pace` | `weeks_left, process_weeks, p_document, p_interview, p_final, confidence, in_progress, weekly_capacity` | `Pace` (p_offer, total_needed, remaining, usable_weeks, weekly_needed, verdict) | `compute_pace_tool` |
| `schedule.check` | `day, start, end, today, exclude_company=""` | `ScheduleResult` (conflict, conflicts, 준비 가능 시간 전·후, candidates) | `check_schedule`, writer 훅 |
| `schedule.validate_slots` | `slots, minutes, today, exclude_company=""` | 통과하지 못한 후보 목록 | writer 훅(ScheduleGuard) |
| `schedule.prep_plan` | `today, until, until_time="", hours=0, company="", move=False` | `PrepPlan` (hours, days[날짜별 빈 정시 구간·하루 한도], displaced, blocks[코드가 고른 블록], shortage, evidence) | `find_prep_slots`, writer 훅(PrepGuard) (CPA-78) |
| `schedule.validate_prep` | `blocks, plan` | 통과하지 못한 이유 목록 (빈 구간 밖·쉬는 날·지난 날짜·마감 뒤·하루 한도 초과·같은 날 2개·합계 ≠ 필요 시간) | writer 훅(PrepGuard) |
| `schedule.validate_block` | `day, start, end, today, goal, entries, ignore=()` | 통과하지 못한 이유 목록 (카드 한 장: 시각 없음·정시 아님·지난 날짜·쉬는 날·충돌·그날 준비 합계 > daily_hours) | executor (`add_calendar_event` kind=prep) |

`GateResult` = `{blocked, rule, reason, evidence}` (`src/rules/schemas.py`, 팀 공통 형식).
- `reason`은 침묵 기록 화면에 보이는 문장이다.
- `evidence`는 근거 경로를 `, `로 이은 문자열이다. 도구가 `Evidence` 목록으로 바꿔 Report에 넣는다.

`Pace.p_offer`(지원 1건당 합격 확률)는 함수 안에서만 쓴다. 도구는 이 값을 모델에 보내지 않는다(CPA-39: 합격 확률을 사용자에게 말하지 않음).

## 2. 서브에이전트 도구 (`src/agent/subagents/tools.py`, 승인 불필요, 읽기 전용)

모두 `response_format="content_and_artifact"`이다. 모델은 JSON 문자열(content)을 읽는다. 훅은 계산 결과 객체(artifact)를 읽어 Report 숫자를 덮어쓴다.

| 도구 | 쓰는 서브에이전트 | 인자 | 모델이 받는 값 | 설명 문구 |
| --- | --- | --- | --- | --- |
| `run_gate` | gatekeeper | `event_path, company_slug, job_id, today, deadline="", process_weeks=None, company_type=""` | `GateReport` (blocked, rule, checks, skipped, evidence) | `prompts.RUN_GATE_TOOL` |
| `check_schedule` | writer | `event_path, date, start, end, today` | conflict, conflicts(다른 회사 이름 가림), prep_hours_before/after, minutes, candidates | `prompts.CHECK_SCHEDULE_TOOL` |
| `find_prep_slots` | writer | `event_path, hours, until_date, until_time, today` | hours, shortage_hours, displaced, days(날짜별 free 구간·max_hours), default_blocks. 회사 이름·일정 제목 없음 | `prompts.FIND_PREP_SLOTS_TOOL` |
| `compute_pace_tool` | strategist | `today, company_slug="", job_id=""` | pace_verdict, weeks_left, process_weeks, elapsed_ratio, in_progress, total_needed, remaining, weekly_needed(계산 불가면 null), weekly_capacity, target_role, adjacent_roles | `prompts.COMPUTE_PACE_TOOL` |

- `run_gate` 순서는 중복·닫힘 → 거절 기록 → 쿨타임 → 전형 기간 → 이번 주 여력이고, 처음 막힌 규칙에서 멈춘다.
  - 거절 기록(`check_rejected`)은 공고 이벤트(kind: job)만 본다. 거절한 공고가 다른 이벤트로 다시 오면 `USER_REJECTED`로 막는다.
  - 진행 중 전형 회사의 메일은 쿨타임·전형 기간을 건너뛴다.
  - 새 공고(job_id 없음)는 deadline·process_weeks·company_type으로 전형 기간을 본다.
- 입력 오류: `run_gate`는 `GateReport(status="NEED_INFO")`를, 나머지는 `{"error": "입력 오류: ..."}`를 돌려준다.
- `find_prep_slots` (CPA-78): 내일부터 마감(메일은 새 면접 시작) 전까지, 쉬는 날을 빼고 기존 일정과 겹치지 않는 08~22시 정시 구간을 준다.
  - 공고: `hours`가 공고 원문에 "N시간"으로 적혀 있어야 한다(원문 대조, 1~20). 없으면 error → 블록 없음. `until_time`이 비면 마감 당일은 쓰지 않는다.
  - 메일: `hours`는 쓰지 않는다. 새 면접 시각 뒤까지 이어지는 그 회사의 기존 준비(displaced)만 옮긴다.
  - `default_blocks`는 코드가 고른 블록이다: 10시 이후를 먼저 채우고(하루 3시간), 모자랄 때만 08~10시, 그래도 모자라면 하루 한도까지. 다 못 잡으면 블록 없이 `shortage_hours`만 준다.

## 3. 메인 외부 행동 도구 (`src/agent/tools.py`, PR #20 CPA-30)

`build.py`가 `interrupt_on`으로 묶어 사람 승인 전에 멈춘다. 도구 본체는 아무것도 실행하지 않는다. 재검증과 모의 실행은 재개 직전에 `agent.executor.apply`가 한다.

| 도구 | 인자 | 실행 전 재검증 (executor) | 모의 실행 | 설명 문구 |
| --- | --- | --- | --- | --- |
| `send_reply` | `to, draft_path` | 받는 사람은 원래 발신자만, 그 이벤트 `/drafts/<id>/` 안 실제 파일만, 승인 뒤 초안 변경 거부 | `outbox/actions.jsonl` | `prompts.SEND_REPLY` |
| `add_calendar_event` | `date, kind, company, title, start, end, end_date, replaces_date` | 날짜·시각 형식, 같은 날 같은 회사 같은 종류 일정 중복 거부, `replaces_date`면 바꿀 기존 일정이 있어야 함. `kind=prep`은 카드 한 장씩 `schedule.validate_block`(시각 필수·정시·지난 날짜·쉬는 날·충돌 0건·그날 준비 합계 ≤ daily_hours, 교체할 기존 일정은 계산에서 뺌, CPA-78) | `calendar/<YYYY>-W<ww>.md` | `prompts.ADD_CALENDAR_EVENT` |
| `submit_application` | `job_path, draft_dir` | 이 이벤트의 공고·drafts만, 이미 진행 중인 지원 거부 | `outbox/actions.jsonl`, `companies/<slug>/applications/<job>.md` | `prompts.SUBMIT_APPLICATION` |

- 준비 블록(CPA-78): writer의 `DraftReport.prep_blocks`가 있으면 메인이 블록마다 `add_calendar_event(kind=prep)`를 부른다. date·start·end·replaces_date는 prep_blocks 값 그대로다. 카드 순서는 마감·면접 → 준비.
- writer는 회신 수신자를 원문 보낸 사람으로 고정해 `DraftReport.recipient`로 넘긴다(RecipientFromEvent 훅). `send_reply`의 `to`는 이 값을 쓴다.
- 사람이 거절하면 `my/rejections.md`에 한 줄 남고, 메인은 이 파일을 memory로 매번 읽는다.

## 4. 열린 항목 (CPA-5 회의 안건)

- Decision `rule`에 SCHEDULE_CONFLICT 등을 추가할지 (CPA-1)
- `GateResult.evidence`를 목록으로 바꿀지: 팀 공통 형식이라 지금은 도구가 변환한다
- 침묵 기록 화면용 reason 문장 다듬기 (예: DUPLICATE reason의 해시값)
- `add_calendar_event`에 시각(start·end)을 받고, 등록 전에 `schedule.check`로 충돌을 다시 볼지 (executor, CPA-30)
