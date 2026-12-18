# 침묵 규칙 도구 5개 (CPA-12: CPA-34~37, CPA-80)

새 이벤트(`inbox/<event-id>.md`, 공고·메일)를 에이전트가 판단하기 전에, **사용자에게 말하지 않아도 되는지**를 코드로 먼저 확인하는 도구 5개다(CPA-12의 4개 + CPA-80 거절 기록). 모두 `src/rules/checks.py`에 있고 `GateResult`(`src/rules/schemas.py`)를 돌려준다. 파일은 `wsformat.load`로 읽는다(형식 기준: `docs/workspace-spec.md`, CPA-2).

| 이슈 | 함수 | 막는 경우 (rule) | 읽는 파일 |
|---|---|---|---|
| CPA-34 | `check_duplicate(event_path)` | 같은 원문을 이미 처리함 (`DUPLICATE`), 같은 회사·직무에 이미 지원해 진행 중이거나 같은 공고가 닫힘 (`CLOSED`) | `inbox/<id>.md`, `logs/seen.jsonl`, `companies/*/jobs·mail/*.md`의 `source_hash`, `companies/<slug>/applications/*.md` |
| CPA-35 | `check_cooldown(company, today)` | 그 회사 불합격 뒤 재지원 제한 기간 안 (`COOLDOWN`) | `companies/<slug>/applications/*.md`, `company.md`, `skills/cooldown-rules/SKILL.md` |
| CPA-36 | `check_timeline(job_id, today, *, deadline, process_weeks, company_type)` | 예상 전형 종료일이 구직 마감일을 넘음 (`TIMELINE`), 서류 마감이 이미 지남 (`CLOSED`) | `companies/<slug>/jobs/<job-id>.md`, `company.md`, `my/goal.md`, `skills/hiring-timeline/SKILL.md` |
| CPA-37 | `check_capacity(today, event_path=None)` | 이번 주 서류·테스트·면접 부하가 주간 한도 이상 (`CAPACITY`) | `calendar/<YYYY>-W<ww>.md`, `my/goal.md` |
| CPA-80 | `check_rejected(event_path)` | 사용자가 지원 제안을 거절한 공고가 다른 이벤트(마감 알림 등)로 다시 옴 (`USER_REJECTED`) | `inbox/<id>.md`, `my/rejections.md`, `outbox/actions.jsonl`, `companies/<slug>/jobs·applications/*.md`, `calendar/*.md` |

`GateResult` 예:

```python
check_timeline("daehan-group/backend", "2026-12-14")
# GateResult(blocked=True, rule="TIMELINE",
#            reason="예상 종료 2027-03-15(전형 8주), 구직 마감 2027-02-28 초과",
#            evidence="companies/daehan-group/jobs/backend.md, companies/daehan-group/company.md, my/goal.md, skills/hiring-timeline/SKILL.md")
```

## 공통 원칙

- 읽기 전용이다. 입력이 같으면 결과도 같다. 막히지 않았을 때도 `rule`에는 검사한 규칙 이름을 넣는다.
- `evidence`는 근거 파일 경로(workspace 기준, 앞에 `/` 없음)를 `, `로 이은 문자열이다.
- **입력이 잘못되면 막는다(fail-closed).** 날짜 형식 오류, workspace 밖 경로, 없는 파일, frontmatter 형식 오류(pydantic 검증 실패 포함)가 해당한다. 이때는 `blocked=True`이고 reason은 `입력 오류: ...`로 시작한다. 호출하는 쪽은 이것을 침묵이 아니라 **보류(DEFER)**로 처리하길 권한다.
- workspace는 키워드 인자를 먼저 쓰고, 없으면 환경 변수 `CPA_WORKSPACE`, 그것도 없으면 저장소 `workspace/`를 쓴다.
- **공고는 `<slug>/<job-id>`로 가리킨다**(예: `nuri-lab/backend`). job-id는 회사 폴더 안에서만 유일하다. `companies/nuri-lab/jobs/backend.md`, 앞 `/`도 받는다.
- **회사는 slug와 표시 이름을 모두 받는다**(`hanbit-pay`, `한빛페이`, `(주)한빛페이`). `find_company()`가 slug 또는 `company.md`의 `name`을 정규화해 찾는다.
- 에이전트 도구로 감싸는 일(`@tool`, 설명 문구)은 `src/agent/`가 맡는다(CLAUDE.md: rules에서 LLM 라이브러리 import 금지). gatekeeper(PR #9)의 `run_gate`가 다섯 함수를 직접 부른다.

## 규칙별 세부

**check_duplicate (CPA-34)**
- 이벤트는 `inbox/<event-id>.md` 하나만 받는다.
- 원문 해시 = frontmatter를 뺀 **본문**의 sha1 앞 12자리(`source_hash`와 같은 모양). `received`가 달라도 재발송은 중복으로 잡는다. 처리된 메일의 `source_hash`와 같은 방식이라 기존 메일과도 비교된다.
- 이미 처리한 원문은 두 곳에서 찾는다. ① `logs/seen.jsonl`의 `hash` ② `companies/*/jobs/*.md`·`mail/*.md`의 `source_hash`.
- `seen.jsonl` 한 줄 형식(제안, **CPA-8 replay 담당과 맞출 것**): `{"hash": "<12자리>", "event": "inbox/e01.md"}`.
- 공고(`kind: job`)는 frontmatter `company`로 회사 폴더를 찾고, `title`(회사 이름·`[...]` 제거)과 같은 직무의 기존 공고를 본다. 그 공고에 `result: in_progress` 지원이 있으면 `CLOSED`(이미 지원), 그 공고가 `status: closed`이면 `CLOSED`(마감).
- 회사·직무는 정규화해서 비교한다(`(주)`·`주식회사`·공백 무시, `백엔드`와 `백엔드 개발자 (신입)`은 같은 직무).

**check_cooldown (CPA-35)**
- 기준일은 그 회사 `applications/*.md` 중 `result: rejected`인 것의 `updated`다.
- 기간은 `company.md`의 `cooldown_months` → cooldown-rules 표(회사 이름·slug 행, 없으면 `(기본값)` 행) → 6개월 순서다.
- 지원 기록이 없는 회사는 통과한다.
- 기본 workspace 확인값: 한빛페이는 `cooldown_months: 6`, `updated: 2026-10-20`이라 2026-12-14에 막히고, 사유에 `2027-04-20까지 재지원 제한`이 나온다.

**check_timeline (CPA-36)**
- 기존 공고: `job_id="nuri-lab/backend"` → `Job.deadline`(날짜 또는 `null`=상시), `Job.process_weeks`, 회사 `type`.
- 새 공고(회사 폴더로 옮기기 전): `job_id=""` + `deadline`(`YYYY-MM-DD` 또는 `None`=상시), `process_weeks`, `company_type`. 셋 다 없으면 입력 오류. 이 값은 intake가 원문에서 뽑아 넘긴다(PR #9).
- 예상 종료일은 `max(오늘, 서류 마감) + 전형 기간`이다. 전형 기간은 공고 `process_weeks` → hiring-timeline 표(회사 `type` 값 행: `startup`·`mid`·`large`·`public`) → `(기본값)` 행 → 기본값(`large` 8, `mid` 5, `startup` 4, 그 밖 4주).
- 서류 마감이 지났으면 `CLOSED`. 통과할 때는 reason에 남은 여유를 적는다(`안(여유 2.3주)`).

**check_capacity (CPA-37)**
- 이번 주 월요일로 `load_week()`를 부르고 `CalendarWeek.load()`(서류·테스트·면접만, 준비·기타 제외)를 부하로 쓴다. 주 파일이 없으면 부하 0이다.
- 한도는 `my/goal.md`의 `weekly_capacity`. 막히면 다음 주 월요일에 다시 보도록 보류(DEFER)하길 권한다.
- `event_path`(선택)가 `kind: mail`이고 frontmatter `company`의 회사 폴더에 `result: in_progress` 지원이 있으면 여력과 상관없이 통과한다. 새 지원만 막는다는 CPA-37 완료 기준이다.

**check_rejected (CPA-80)**
- 같은 이벤트·같은 행동의 반복은 PipelineGuard·executor(`was_rejected`)가 막는다. 이 함수는 거절한 공고가 **다른 이벤트 id**로 다시 온 경우(스케줄러 마감 알림 등)를 본다. 공고 이벤트(`kind: job`)만 검사하고, 메일의 거절 기록(재안내 등)은 메인 LLM이 판단한다.
- 막는 조건(모두 만족): ① 이벤트 frontmatter `company`의 회사 폴더가 있다 ② 거절 행이 지원 제안이다: `add_calendar_event`의 `kind` `document`·`prep`(`replaces_date` 없음) 또는 `submit_application` ③ 그 행의 `company`(또는 `job_path`)가 같은 회사이고 `title`(또는 `job_path`의 공고)이 이벤트 `title`과 같은 직무다(`same_role`).
- 그래도 통과시키는 경우(거절 뒤 상황이 달라짐): 거절한 이벤트에서 같은 회사의 다른 제안은 승인되어 실행됨(`outbox/actions.jsonl`의 `event_id`. 준비 시간 카드만 거절한 경우), 그 회사에 `applications/` 파일이 있거나 거절일 이후 날짜의 그 회사 일정이 캘린더에 있음, 공고 `posted`가 거절일보다 뒤(다시 올라온 공고).
- 사유 문장은 해석하지 않는다. 막을 때 `reason`에 거절일·이벤트·사유 원문을 싣고, `evidence`는 이벤트 경로와 `my/rejections.md`다. 걸린 거절 행이 없으면 `evidence`는 빈 문자열이다(통과한 GateReport의 근거가 늘지 않는다).
- 못 잡는 경우는 통과시킨다(메인 LLM 판단으로 넘어감): 거절 행 인자가 JSON이 아님(사람이 적은 행), 카드 `title`에 직무가 없음, 회사 폴더가 없음.
- 거절 표는 `rules.workspace.rejections()`가 읽는다(쓰는 쪽: `agent.executor.record_rejection`).

## 권장 호출 순서 (회의 안건)

중복(마감·이미 지원 포함) → 거절 기록 → 쿨타임 → 전형 기간(서류 마감 지남이면 CLOSED) → 직무 → 주간 여력

막히면 처음 막힌 규칙 하나로 끝낸다. `CAPACITY`와 입력 오류는 DEFER, 나머지는 SILENT로 처리하길 권한다. 직무 확인(ROLE_MISMATCH)은 이 PR에 없다.

## 테스트

```bash
pytest tests/test_check_duplicate.py tests/test_check_cooldown.py tests/test_check_timeline.py tests/test_check_capacity.py tests/test_check_rejected.py
python -m wsformat.check
```

- 기준일은 2026-12-14로 고정한다. 테스트마다 저장소 `workspace/`를 임시 폴더에 복사해서 쓴다(`tests/conftest.py`의 `ws` fixture). fixture는 E01·E02 공고(`stella-lab/backend`, `daehan-group/backend`)를 더한다.
- 헬퍼(`add_company`·`add_job`·`add_application`·`inbox_job`·`inbox_mail`·`seen`·`set_goal`·`set_week`)는 새 형식으로 파일을 만들고, `assert_valid(root)`로 `wsformat.check` 오류 0개를 확인한다.
- 테스트 수: duplicate 23, cooldown 19, timeline 24, capacity 15, rejected 19.

## 이 PR에 없는 것

- cooldown-rules·hiring-timeline 표의 실제 값과 `compute_pace` 도구(CPA-13). 표가 비어 있어도 위의 기본값으로 동작한다.
- 에이전트 도구 래퍼(`@tool`)와 설명 문구: `src/agent/tools.py`·`prompts.py` 몫(CPA-7, PR #9).
