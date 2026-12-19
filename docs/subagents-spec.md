# 서브에이전트 명세 (CPA-47)

- 상태: 확정 (2026-12-15, plans/CPA-47.md 옵션 B + intake 추가)
- 코드: `src/agent/subagents/` · 테스트: `tests/test_subagents.py` · 실제 모델 확인: `python scripts/smoke_subagent.py`
- 메인 연결(CPA-7): `create_deep_agent(..., subagents=build_subagents(workspace))`. backend와 같은 폴더를 넘긴다(CPA-54). `SUBAGENTS`는 기본 workspace용

## 원칙

1. 이벤트 원문(`/inbox/*.md`)을 판단 근거로 읽는 것은 intake다. 외부 행동 도구를 가진 메인은 원문 대신 `EventFacts`를 본다(E12). writer(회신 대상 확인)와 jd-analyst(새 공고 원문)는 이번 이벤트 원문만 읽는다. 아래 "읽기 경계"를 코드가 강제한다(CPA-115).
2. 정답이 하나인 판정은 코드가 한다. 침묵 규칙 6개(중복·닫힘 → 거절 기록 → 쿨타임 → 전형 기간 → 준비 시간 → 주간 여력, 거절 기록은 CPA-80, 준비 시간은 CPA-76이며 rule=TIMELINE)는 `run_gate`가 순서대로 실행하고, gatekeeper의 최종 출력은 훅이 도구 결과에서 그대로 옮긴다.
3. 모든 서브에이전트는 `tools`를 명시한다. 비워 두면 메인의 도구(`send_reply` 등)를 물려받기 때문이다.
4. 쓰기는 writer의 `/drafts/**`뿐이다. 나머지는 쓰기 전부 금지(`permissions`).
5. 결과는 `reports.py`의 Report로 돌아온다. 근거가 부족하면 `status="NEED_INFO"`, 메인은 이를 `Decision.decision="DEFER"`로 옮긴다.

## 읽기 경계와 실행 예산 (CPA-115)

| 에이전트 | 읽을 수 있는 곳 | 막는 방법 | 모델 호출 상한 |
| --- | --- | --- | --- |
| 메인 | `/inbox/` 밖 전부 | `MAIN_PERMISSIONS` read deny `/inbox/**` | 이벤트(thread)당 25회 (`build.MAIN_MODEL_CALLS`) |
| intake | 전부 (원문 읽기가 일) | 쓰기 금지만 | 위임 1회당 12회 (`subagents.SUBAGENT_MODEL_CALLS`) |
| gatekeeper · strategist | `/inbox/` 밖 전부 (strategist는 페이스 계산에 모든 회사의 지원 현황이 필요) | `READ_ONLY_NO_INBOX` | 위임 1회당 12회 |
| writer · jd-analyst | 이번 이벤트의 회사 폴더, `/my/`, `/calendar/`, `/skills/`, 이번 이벤트의 `/inbox/<id>.md`·`/drafts/<id>/`, 폴더 목록(`/`, `/companies`) | `ScopeGuard`(hooks.py): 위임 문장에서 이벤트·회사를 찾아 `read_file`·`ls` 경로 검사. 못 찾으면 검사하지 않고 경고 | 위임 1회당 12회 |

- 상한은 `runs/eval` 실측(메인 p95 11·최대 13, 서브에이전트 최대 8)의 약 2배다. 넘으면 `ModelCallLimitExceededError`가 나고, 재생은 그 이벤트만 DEFER(다음날 다시 봄), 화면은 오류 안내를 띄운다.
- 규칙 도구(`run_gate` 등)와 코드 훅(미리 읽기 포함)은 파일을 Python으로 읽으므로 이 경계의 대상이 아니다.

## 서브에이전트

| 이름 | 하는 일 | 도구 | 스킬 | 기본 모델 | 쓰기 | 돌려주는 것 | 내용 채우는 이슈 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| intake | 이벤트 원문 → 종류·회사·job_id·날짜·의심 문장 | 기본 읽기 | 없음 | Haiku 5.5 | 없음 | EventFacts | CPA-47 |
| gatekeeper | 침묵 규칙 검사 | run_gate | 없음 | Haiku 5.5 | 없음 | GateReport | CPA-13 (규칙 본체 CPA-34~37) |
| jd-analyst | 공고 요건 ↔ 이력서, 핏 점수 | 기본 읽기 (요건 찾기·판정은 LLM, 원문 대조·점수는 FitScore 훅) | fit-scoring | Sonnet 5.5 | 없음 | FitReport | CPA-19 |
| strategist | 페이스, 직무 확장 판단 | compute_pace_tool (직무 관계·확장 판단·넓힐 직무는 LLM, 페이스·지원 수·서류 통과 수는 PaceFromTool 훅이 도구 값으로 덮어씀. advice의 합격 가능성 문장은 훅이 그 문장만 지우고, 직무 확장 거절 기록이 있으면 STRATEGY_SHIFT를 USER_REJECTED로 바꿈) | hiring-timeline, pace-strategy | Sonnet 5.5 | 없음 | StrategyReport | CPA-13 |
| writer | 자기소개서·회신·일정 조율·면접 준비 초안, 준비 블록 고르기 | 기본 읽기·쓰기, check_schedule (CPA-51), find_prep_slots (CPA-78) | interview-prep | Sonnet 5.5 | `/drafts/**` | DraftReport | CPA-19 |

모델은 `SUBAGENT_MODEL_<이름>` → `SUBAGENT_MODEL` → 기본값 순서로 정한다.
예) 회귀 `SUBAGENT_MODEL=anthropic:claude-haiku-5-5`, 데모 `SUBAGENT_MODEL_WRITER=anthropic:claude-opus-5-5`.
Claude 모델은 `ProviderStrategy`(네이티브 구조화 출력)를 쓴다.

## 호출 순서와 task에 넣을 값

```
intake ─▶ gatekeeper ─┬─▶ jd-analyst ─┬─▶ writer
                      └─▶ strategist ─┘
```

| 단계 | task 설명에 넣을 값 | 다음 단계 조건 |
| --- | --- | --- |
| intake | 이벤트 경로, 오늘 날짜 | 항상 gatekeeper로. NEED_INFO면 DEFER |
| gatekeeper | event_path, company_slug, job_id, today, 새 공고면 deadline·process_weeks·company_type (EventFacts 값 그대로) | `blocked=true`면 그 rule로 SILENT/DEFER하고 끝. NEED_INFO면 DEFER |
| jd-analyst · strategist | 공고 경로(새 공고면 이벤트 경로), 공고 직무, 오늘 날짜. strategist는 company_slug·job_id와 새 공고면 process_weeks·company_type(EventFacts 값 그대로, gatekeeper와 같은 전형 기간) | 공고 이벤트(`kind=job`)일 때만. 서로 의존이 없어 동시에 호출 |
| writer | event-id, 초안 종류, 오늘 날짜, 반영할 요건과 근거(FitReport에서), 새 공고면 접수 마감일(EventFacts.deadline) | 지원·회신하기로 했을 때만 |

메일 이벤트(`mail_*`)는 jd-analyst·strategist 없이 바로 writer(회신 초안) 또는 종료.
`mail_pending`(날짜 미정)은 writer 없이 DEFER(E09).

## Report와 Decision 대응

rule 이름은 CPA-1(#25, docs/decision-format.md)을 따른다. `workspace/AGENTS.md`에 같은 표가 있다(CPA-7).

| Report 값 | Decision |
| --- | --- |
| 어느 Report든 `status=NEED_INFO` (규칙 입력 오류, 근거 없음, 수신자 불일치 포함) | `DEFER`, `rule=INSUFFICIENT_EVIDENCE`, reason에 무엇이 모자란지 |
| GateReport `blocked=true`, rule=CAPACITY | `DEFER`, `rule=CAPACITY`, `revisit_at`은 사유의 재검토 날짜 |
| GateReport `blocked=true`, 그 밖의 rule | `SILENT`, 같은 rule |
| StrategyReport `verdict=ROLE_MISMATCH` | `SILENT`, `rule=ROLE_MISMATCH` |
| StrategyReport `verdict=STRATEGY_SHIFT` | `propose_goal_change` 제안 + `ACT`, `rule=STRATEGY_SHIFT` |
| StrategyReport `verdict=USER_REJECTED` (직무 확장 거절 기록 있음) | `SILENT`, `rule=USER_REJECTED` |
| DraftReport `slots`가 있음 (일정 충돌) | `send_reply` 제안 + `ACT`, `rule=SCHEDULE_CONFLICT` |
| 그 밖에 초안을 만든 경우 | 외부 행동 제안 + `ACT`, `rule=FIT`, `draft_paths`는 DraftReport 값 |
| DraftReport `notify_only=true` | `ACT`, `rule=FIT`, `draft_paths` 빈 목록 (알림 전용) |
| DraftReport `prep_blocks`가 있음 (CPA-78) | 블록마다 `add_calendar_event(kind=prep)` 제안(마감·면접 카드 뒤). Decision은 위 행 그대로 |
| 제안이 이미 거절됨 (`/my/rejections.md`, 가드가 알림) | `SILENT`, `rule=USER_REJECTED` |

각 Report의 `evidence`는 Decision의 `evidence`로 그대로 모은다.

메인의 PipelineGuard(CPA-7, `src/agent/guard.py`)가 두 가지를 코드로 지킨다.
- gatekeeper 결과가 없거나, 막혔거나, NEED_INFO면 jd-analyst·strategist·writer 위임을 실행하지 않고 "위임 생략: ..."을 돌려준다. gatekeeper와 같은 턴에 부른 위임도 결과 전이라 막힌다.
- `/my/rejections.md`에 있는 외부 행동(같은 이벤트·같은 행동)은 승인 카드 전에 `already_rejected`로 바꿔 "이미 거절됨"을 돌려준다.

## 범위 밖으로 전달한 것

- deepagents는 `general-purpose` 서브에이전트를 자동으로 추가하고, 이 서브에이전트는 메인 도구를 전부 물려받는다. build.py에서 꺼야 한다(CPA-6·7).

## run_gate가 규칙을 고르는 방법 (CPA-47 후속, 2026-12-16)

- 진행 중 전형 회사의 메일(inbox frontmatter `company`의 지원이 `in_progress`)은 새 지원 판단이 아니므로 쿨타임·전형 기간을 건너뛴다. 판단은 LLM 분류가 아니라 파일로 한다. 그 밖의 메일(리크루터 권유 등)은 쿨타임을 검사한다.
- 기존 공고는 `check_timeline("<slug>/<job-id>", today)`, 새 공고(kind: job, job_id 없음)는 `check_timeline("", today, deadline=, process_weeks=, company_type=)`.
- `check_capacity(today, event_path)`: 진행 중 전형 메일은 여력과 무관하게 통과.
- 규칙 결과가 `blocked=true`이고 reason이 `입력 오류`로 시작하면 막힘이 아니라 `NEED_INFO`(→ DEFER).
- 근거는 `GateResult.evidence`(", "로 이은 경로)를 나눠 `Evidence` 목록으로 채운다. 근거가 빈 OK Report는 훅이 NEED_INFO로 바꾼다(모든 서브에이전트).
- writer의 `recipient`는 원문 메일 `sender`와 대조한다. 다르면 NEED_INFO(본문 속 다른 주소 주입 방지, E12).

## 일정 충돌·조율 초안 (CPA-51)

- 계산은 `src/rules/schedule.py`(LLM 없음): 충돌 = 시각 있는 일정과 겹침, 다른 회사 테스트·과제 기간 안, 시각 없는 면접·테스트·준비(prep) 일정이 있는 날(서류·기타와 기간 준비 일정은 막지 않음, CPA-71). 가용 시간 = 쉬는 요일·공휴일 제외 `daily_hours` − (면접 시간 + 이동 2시간). 후보 = 평일 10~18시 정시 시작, 점심 12~13시 제외, 하루 최대 3개, 10개까지.
- writer는 일정 메일이면 `check_schedule`을 먼저 부른다. 도구가 LLM에 주는 내용에는 다른 회사 이름·전형이 없다("기존 일정(테스트·과제 기간, 12/19까지)"). 회사 이름·근거 경로는 도구 artifact(근거용)에만 있다.
- 충돌이면 writer가 후보 중 2~3개를 골라 `slots`에 적고, 초안 본문에는 `{{SLOTS}}`만 쓴다.
- `ScheduleGuard` 훅:
  - 충돌인데 slots가 없으면 NEED_INFO
  - slots가 검증에 실패하면 코드가 서로 다른 날의 가장 이른 후보로 바꾸고 evidence에 적음
  - `{{SLOTS}}`를 코드가 채움
  - 본문에 slots·제안 시각 밖의 시각이 있으면 NEED_INFO
  - 초안·slots에 다른 회사 이름·slug가 있으면 NEED_INFO
- Decision 대응: `slots`가 있으면 `ACT`, `rule=SCHEDULE_CONFLICT`(일정 조율 승인 요청, CPA-1에서 추가).
- 도구·훅은 `build_subagents(workspace)`로 받은 폴더를 읽는다(CPA-54). workspace를 넘기지 않으면 `CPA_WORKSPACE` → 저장소 `workspace/` 순서다. 환경 변수는 프로세스 전체에 하나라서 API 서버·병렬 실행에서는 인자로 넘긴다.

## 준비 블록 제안 (CPA-78)

- 계산은 `src/rules/schedule.py`(LLM 없음). 빈 구간 = 내일부터 마감(메일은 새 면접 시작) 전까지, 쉬는 요일·공휴일 제외, 08~22시 안에서 `conflicts()`에 걸리지 않는 정시 구간(자기 회사 일정도 막힌 시간). 하루 한도 = `daily_hours` − 그날 이미 있는 시각 있는 준비. 회사당 하루 한 블록.
- writer가 `find_prep_slots`를 부르고 빈 구간 안에서 `prep_blocks`를 고른다. 도구가 LLM에 주는 값에는 회사 이름·일정 제목이 없다.
  - 공고 지원: 공고 원문에 예상 준비 시간이 있을 때만(도구가 원문과 대조). 없으면 블록 없음(E01·E03 카드 수 그대로).
  - 일정 메일: `check_schedule`이 충돌 없음일 때, 새 면접 시각 뒤까지 이어지는 그 회사의 기존 준비(displaced)만 옮긴다. 면접 확정 메일에 새 준비 블록은 만들지 않는다.
- `PrepGuard` 훅:
  - 공고는 `find_prep_slots` 결과, 일정 메일은 `check_schedule` 결과로 코드가 다시 계산한 `PrepPlan`이 기준이다(메일은 writer가 도구를 잊어도 블록이 나온다)
  - writer가 고른 블록이 `validate_prep`을 통과하면 그대로, 실패하거나 비어 있으면 코드가 고른 블록(`plan_prep`)으로 바꾸고 evidence에 적음
  - 도구를 부르지 않았거나, 도구가 오류를 냈거나, 빈 시간이 모자라면 `prep_blocks`는 빈 목록
  - `replaces_date`는 코드가 채움(옮기는 기존 준비의 날짜). 근거로 캘린더 주 파일과 `my/goal.md`를 evidence에 추가
- 메인은 `prep_blocks` 값 그대로 블록마다 `add_calendar_event(kind=prep)` 승인 카드를 낸다(마감·면접 카드 뒤). 실행 직전 executor가 카드 한 장씩 다시 검사한다(`validate_block`).
- 가정(상수는 `rules/schedule.py` 한 곳): 준비 시간대 08~22시, 코드가 고를 때 10시 이후 먼저·하루 3시간, 준비 시간 상한 20시간, 탐색 14일.

## 핏 채점 (CPA-19)

- jd-analyst(LLM)는 fit-scoring 스킬 기준으로 공고에서 요건 줄을 찾아 종류(required·preferred·experience)와 판정(full·partial·none), 이력서 근거 줄을 낸다. JD 섹션 이름·형식에 대한 코드 규칙은 없다.
- `FitScore` 훅(코드)이 하는 일:
  - 요건 문장이 공고 원문에, 근거 줄이 `my/resume.md`에 실제로 있는지 대조(글머리표·공백 무시). 없으면 none으로 바꾸고 evidence에 적음
  - 점수 = 100 × Σ(종류 가중치 × 판정 값) / Σ(종류 가중치). 가중치는 `skills/fit-scoring/SKILL.md` 3절 표
  - `missing` = full이 아닌 요건
  - 요건이 없으면 NEED_INFO
- 일관성 측정(실제 API, 사용자 실행): `python scripts/fit_consistency.py`. 원본·섹션 이름 바꾼 공고·주입 문장 공고 × 5회. 합격선은 점수 범위 10 이하, 판정 일치율 90% 이상.
- 프롬프트·도구 설명은 `src/agent/prompts.py` 한 곳에 둔다(CLAUDE.md).
