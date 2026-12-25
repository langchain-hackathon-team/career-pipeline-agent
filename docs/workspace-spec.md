# workspace 형식 명세 (CPA-2)

- 상태: 확정 (2026-12-15, PLAN 20261215-workspace-structure 옵션 B)
- 코드: `src/wsformat/` (schema.py, load.py, check.py) · 검사: `python -m wsformat.check`

Deep Agent는 `FilesystemBackend(root_dir=workspace, virtual_mode=True)`로 이 폴더를 `/`로 봅니다.
모든 가상 데이터는 여기에 두고, 실제 개인정보는 넣지 않습니다.

## 원칙

1. 같은 값은 한 파일에 한 번만 적는다. 요약 파일(옛 pipeline.md 같은 것)을 손으로 따로 만들지 않는다.
2. 기계가 읽는 값은 YAML frontmatter, 사람이 읽는 내용은 본문에 적는다. 날짜는 `YYYY-MM-DD`.
3. 폴더·파일 이름은 영문 kebab-case(`hanbit-pay`), 표시 이름은 `name` 필드에 적는다.
4. 에이전트가 쓸 수 있는 곳은 `/drafts/`뿐이다. 상태 변경은 replay 코드나 승인된 도구가 한다.
5. 모르는 필드는 검사에서 오류로 잡는다. 필드를 늘리려면 `schema.py`와 이 문서를 같이 고친다.

## 폴더 구조

```
workspace/
  AGENTS.md                              메인 지시문 (memory로 매번 로드)
  my/
    goal.md                              목표·마감·주간 한도 (frontmatter: Goal)
    resume.md                            이력서 사실 정보 (profile-builder 출력, CPA-45)
    essays.md                            자기소개서 문항별 원문 (profile-builder 출력, writer만 읽음)
    preferences.md                       선호 조건 (자유 형식)
    rejections.md                        거절 기록 (replay 코드가 추가. 세션이 이벤트 회사의 행만 첫 메시지에 넣음, CPA-90)
  companies/<company-slug>/
    company.md                           회사 정보 (Company)
    jobs/<job-id>.md                     공고, 본문은 JD 원문 (Job)
    applications/<job-id>.md             지원 상태, 본문은 진행 기록 표 (Application)
    mail/<YYYY-MM-DD>-<hash8>.md         처리된 메일 원문 (Mail)
  inbox/<event-id>.md                    아직 처리하지 않은 새 이벤트 (InboxEvent)
  calendar/<YYYY>-W<ww>.md               ISO 주 단위 일정 (CalendarWeek)
  skills/<name>/SKILL.md                 규칙 표·채점 기준 (Deep Agents skills)
  drafts/<event-id>/                     writer 초안 (에이전트가 쓰는 유일한 곳)
  outbox/                                승인된 외부 행동 기록 (데모용 발송)
  logs/decisions.jsonl                   이벤트별 Decision 한 줄 (git 제외)
  logs/seen.jsonl                        처리한 원문 해시 (git 제외)
```

## 파일별 필드

| 파일 | 필드 | 형식 | 누가 쓰나 | 누가 읽나 |
| --- | --- | --- | --- | --- |
| my/goal.md | target_role, job_search_deadline, weekly_capacity, confidence_target, regions, started_at, adjacent_roles, daily_hours, rest_days | 날짜·정수·0~1 실수·목록. daily_hours 기본 4(0 초과 24 이하), rest_days 기본 [sat, sun](mon~sun) | 사람·워크스페이스 화면(확정한 값만) | check_timeline, check_capacity, compute_pace, strategist, 일정 충돌·가용 시간 도구 |
| my/resume.md | frontmatter: source, name, target_role(원문 표기), career_level · 본문: 요약, 기술 스택, 경력, 프로젝트, 학력, 자격·어학, 수상, 활동, 링크, 확인 필요 | 문자열, 빈 값은 "" | python -m ingest·워크스페이스 화면 (덮어쓰기) | jd-analyst, writer |
| my/essays.md | frontmatter: source · 본문: `## 문항 제목` + 원문 그대로, 없으면 "(원문에 없음)" | 요약·번역 금지 | python -m ingest (resume.md와 항상 같이 덮어씀) | writer |
| companies/*/company.md | name, type(startup·mid·large·public·unknown), cooldown_months | 없으면 null | 사람·replay·워크스페이스 화면 | check_cooldown, strategist |
| companies/*/jobs/*.md | title, role, posted, deadline, process_weeks, status(open·closed·unknown), source, source_hash | deadline null = 상시. 화면에서 붙여 넣은 공고는 파일 이름이 `paste-<hash>`이고 source가 비어 있음 | replay·워크스페이스 화면 | check_duplicate, check_timeline, jd-analyst |
| companies/*/applications/*.md | stage(document·test·interview1·interview2·final·offer), result(in_progress·rejected·offer·withdrawn), applied, updated, next_step_at | 같은 이름의 jobs 파일 필수. `next_step_at`은 예약 필드(아직 읽는 코드 없음) | replay·사람 | check_cooldown, check_duplicate, check_capacity(이번 주 applied), compute_pace |
| companies/*/mail/*.md | received, sender, subject, job_id, source_hash | job_id는 null 가능, 예약 필드(아직 읽는 코드 없음) | replay | 에이전트(근거) |
| inbox/*.md | kind(mail·job), received, company, sender, subject, title | 본문 = 원문 | 시나리오·재생 | 메인 에이전트 |
| calendar/*.md | week_start(월요일), items[date, kind(document·test·interview·prep·other), company, title, start, end, end_date] | 부하 = document·test·interview 건수(기간 일정도 1건) + 이번 주 applied 지원 건(같은 회사 document 일정이 그 주 캘린더에 있으면 그 지원은 더하지 않음). start·end는 `"HH:MM"`, **따옴표 필수**(따옴표 없는 `14:00`은 YAML이 숫자 840으로 읽어 오류). end_date는 기간 일정의 끝 날짜, 주를 넘으면 시작 주 파일에 둔다 | 사람·승인된 add_calendar_event | check_capacity, 일정 충돌·가용 시간 도구 |

이력서는 영역별로 나누지 않고 사실은 `my/resume.md` 한 파일(약 1~2k 토큰)에 둡니다. 핏 채점이 기술·경력·프로젝트를 한 번에 봐야 하기 때문입니다. 자기소개서 원문만 writer 재료로 `my/essays.md`에 분리합니다(2026-12-15 결정). 희망 직무의 기준값은 `my/goal.md`이고, resume.md의 target_role은 원문 표기일 뿐입니다.

## 이벤트 수명

1. 새 메일·공고가 `inbox/<event-id>.md`로 들어온다.
2. replay가 원문 sha1을 `logs/seen.jsonl`과 비교한다(같으면 DUPLICATE).
3. 에이전트가 판단하고 `Decision`을 낸다. 승인된 외부 행동만 `outbox/`와 상태 파일에 반영된다.
4. replay가 이벤트를 회사 폴더로 옮긴다: 공고는 `jobs/<job-id>.md`, 메일은 `mail/<날짜>-<hash8>.md`. 해시를 `seen.jsonl`에 추가한다.
5. 사용자가 제안을 거절하면 replay가 `my/rejections.md` 표에 한 줄 추가한다.

## 시나리오 (E01–E12)

`tests/scenarios/E0x/overlay/`에 기본 workspace와 달라지는 파일만 같은 경로로 둡니다(예: E03의 `overlay/my/goal.md`).
지원자를 바꾸는 시나리오는 `my/resume.md`와 `my/essays.md`를 반드시 함께 둡니다. 실행할 때 기본 workspace를 임시 폴더로 복사하고 overlay를 덮어쓴 뒤, 그 임시 폴더로 에이전트를 만듭니다. 기준일은 2026-12-14입니다.
