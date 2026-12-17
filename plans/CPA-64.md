---
task: CPA-64
owner: 임도유
status: approved
---

# CPA-64 메인 에이전트 고도화: Deep Agents 하네스(파일시스템·플래닝·승인) 활용과 실행 기록 + inbox 처리 마무리

## Goal
- 완료 기준 (Linear 이슈 그대로)
  - 메인이 이벤트마다 `write_todos`로 계획을 세우고 단계별로 갱신한다
  - 이벤트마다 실행 기록이 남는다: 계획 변화, 읽은 파일, 부른 서브에이전트, 쓴 초안, 승인 요청과 결정, 최종 Decision
  - 실제 모델로 E01–E14를 다시 돌려 결과가 나빠지지 않았는지 확인한다
- 목적: "Deep Agents의 어떤 기능을 써서 이런 결과가 나왔다"를 실행 기록으로 보여 준다. 심사 필수 조건(Deep Agents 사용)과 설명서 CPA-38(Deep Agents 수행 단계)의 근거, 화면 CPA-26의 표시 내용이 된다
- 따르는 기준: CPA-40 가드레일(승인 없는 외부 행동 금지, 근거 경로), CPA-44 프롬프트 관리(프롬프트를 바꾸면 회귀 결과 첨부), CPA-4 판단 로그 형식(깨지 않음)
- Baseline (2026-12-17 main, deepagents 0.7.53)
  - 파일시스템: 사용 중. `FilesystemBackend(virtual_mode=True)`, 메인 쓰기는 `/drafts/**`만
  - 승인: 사용 중. `interrupt_on` 4개 도구, 승인 뒤 executor 실행(CPA-30)
  - **플래닝: 없음.** v0.7부터 `TodoListMiddleware`가 opt-in으로 바뀌었다(공식 changelog "Planning todos are opt-in"). 가짜 모델로 확인한 메인 도구 목록: `delete, edit_file, glob, grep, ls, read_file, task, write_file`
  - 실행 기록: 없음. `logs/decisions.jsonl`(PR #27·#29)에는 Decision과 승인 결과만 남고, 무엇을 읽고 누구를 불렀는지는 안 남는다
  - inbox: main의 `replay.py`는 스텁. 재생·정리(seen.jsonl, inbox 밖으로 옮기기, DEFER 재검토)는 PR #29(CPA-8)에 있고 #27(CPA-50) 머지를 기다린다. 새 공고의 `companies/<slug>/jobs/` 등록, 합격 메일 뒤 지원 단계 갱신은 CPA-8 후속으로 남아 있다
  - 회귀(CPA-9 뒤, Sonnet 5.5): decision 13/14, rule 13/14, requests 13/14, executed 13/14 (E11만 틀림, 민기님 strategist 검사 문제)

## Idea
세 가지 하네스 기능을 "켜고, 쓰게 하고, 기록한다".
1. 플래닝: `build_agent`에 `TodoListMiddleware()`를 넣고, `workspace/AGENTS.md`에 "이벤트를 받으면 먼저 write_todos로 계획을 세우고, 단계가 끝날 때마다 갱신한다"를 넣는다. 계획 항목은 실제 흐름(사실 확인 → 침묵 규칙 → 핏·페이스 → 초안 → 승인 요청 → Decision)을 따르되, 차단되면 남은 항목을 그 자리에서 정리한다
2. 실행 기록: 에이전트가 끝난 뒤의 상태(messages, todos)에서 코드가 요약을 뽑는다(`src/agent/trace.py`, LLM 없음). 기록 항목은 계획 변화, 읽은 파일(read_file·ls·glob·grep 경로), 로드한 스킬, 부른 서브에이전트와 결과 상태, 쓴 초안, 승인 요청과 결정, 최종 Decision. `logs/runs/<event-id>.json`에 저장한다(새 파일, `decisions.jsonl` 형식은 그대로)
3. inbox 처리 마무리: 이벤트 하나를 끝낸 뒤 코드가 상태 파일을 갱신한다. 새 공고를 ACT로 처리했으면 `companies/<slug>/jobs/<job-id>.md`로 등록, 합격·다음 전형 메일이면 `applications/<job-id>.md`의 단계 갱신. inbox 전체를 돌린 뒤 "N건 처리: ACT a · DEFER b · SILENT c, 쓴 하네스 기능" 요약을 출력한다

## Option A — 지시문만 (최소안)
- 접근: 코드 변경 없이 `AGENTS.md`에 단계 체크리스트를 넣고, Decision의 reason에 "무엇을 확인했는지"를 적게 한다. 플래닝 도구와 실행 기록 코드는 만들지 않는다
- 예상 효과: 판단 결과는 그대로. 설명은 모델이 쓴 문장뿐이라 "어떤 기능을 썼다"를 증명할 근거가 없다
- 실질 이점: 거의 없음. 통제·추적 10에서 약간
- 비용·리스크: 1~2시간. 플래닝이 여전히 꺼져 있어 "Deep Agents 플래닝을 썼다"고 말할 수 없다. 심사 설명과 실제가 어긋날 위험

## Option B — 하네스 기능을 켜고 코드가 기록 (균형안)
- 접근: Idea 1~3 전부. 두 PR로 나눈다
  - PR 1 (main에서 바로): 플래닝 켜기 + AGENTS.md 계획 지시 + `trace.py`(상태 → 실행 기록) + 단위 테스트. 세션·재생과 무관하게 동작
  - PR 2 (#27·#29 머지 뒤): 재생에서 이벤트마다 `logs/runs/<event-id>.json` 저장, 새 공고 등록·지원 단계 갱신, inbox 일괄 처리 요약, 시나리오 비교표에 "계획 단계 수·읽은 파일 수·서브에이전트 호출" 열 추가
- 예상 효과
  - 하네스 기능 3개 모두 실행 기록에 남음: 플래닝 0 → 이벤트마다 계획 1개 이상, 기록 항목 0 → 7개
  - 회귀 정확도는 유지 목표(13/14). 계획 단계 때문에 판단이 바뀔 수 있어 실제 모델로 다시 잰다
- 실질 이점: 통제·추적 10(무엇을 근거로 했는지 파일 경로로 남음), 작업 완수 20(inbox가 끝까지 정리됨), 설명서 CPA-38과 화면 CPA-26에 그대로 쓸 수 있는 근거
- 비용·리스크
  - PR 1 반나절, PR 2 반나절~1일. 회귀 실행 1~2회(약 13~16분·회당)
  - write_todos 호출만큼 모델 턴이 늘어 비용·시간이 이벤트당 약 20~30% 늘 것으로 예상(추정, 실행으로 확인)
  - PR 2는 #27 머지가 먼저 필요. 새 공고 등록·단계 갱신은 workspace 형식(applications `stage`)을 쓰는 쪽이라 호성님 형식(CPA-1·CPA-2)과 맞춰야 함

## Option C — inbox 전체를 한 번의 장기 실행으로 (고성능안)
- 접근: 이벤트마다 따로 실행하지 않고, 메인에게 "inbox를 처리하라"는 작업 하나를 준다. 메인이 write_todos에 이벤트 전부를 올리고, 이벤트별 메모를 `/drafts/_run/`에 남기며(컨텍스트 덜어내기) 차례로 처리하고, 승인은 끝에 한 번에 묻는다
- 예상 효과: Claude Code 같은 "하네스가 일하는 모습"이 가장 잘 보인다. 이벤트 사이 맥락(같은 주 부하, 같은 회사)을 한 번에 본다
- 실질 이점: 데모 인상(실제 유용성 30)
- 비용·리스크: 2일 이상. 이벤트별 Decision·세션(#27)·시나리오 채점(CPA-14)·판단 로그가 모두 "이벤트 하나 = 실행 하나"를 전제로 해서 전부 고쳐야 한다. 컨텍스트가 길어져 판단이 흔들릴 위험. 12/18 회귀·12/19 수정 일정과 충돌

## Recommendation
Option B. 지금 빠져 있는 플래닝을 실제로 켜고, 세 기능을 쓴 흔적을 코드가 남겨야 "이 기능으로 이런 결과"를 말할 수 있다. PR 1은 다른 PR을 기다리지 않고 오늘 끝낼 수 있고, PR 2는 #27·#29가 들어가는 대로 붙인다. C는 효과가 크지만 공통 형식과 팀원 코드 전체를 흔들어 마감 안에 어렵다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (A 지시문만 / B 하네스 기능 켜기 + 코드 기록 / C 장기 실행 하나로 구조 변경)
- [x] 정답이 하나인 판정(날짜·중복·쿨타임·여력)은 코드가 하고, 에이전트는 맥락 판단만 한다 (실행 기록·새 공고 등록·단계 갱신도 코드)
- [x] 모든 판단에 근거 파일 경로가 남는다 (B는 읽은 파일 경로까지 남김)
- [x] 외부 행동(회신·캘린더·지원)은 승인 없이 실행되지 않는다 (interrupt_on·executor 그대로. 메인 쓰기 범위 `/drafts/**` 그대로)
- [x] 공통 형식을 깨지 않는다. `Decision`·`decisions.jsonl`은 그대로, 실행 기록은 새 파일 `logs/runs/`. 새 공고 등록·단계 갱신은 기존 workspace 형식(wsformat)으로 쓰고 `python -m wsformat.check`로 확인
- [x] 측정 방법: 단위 테스트(가짜 모델로 write_todos 호출·기록 항목 확인) + 실제 모델 E01–E14(`python -m agent.scenarios`, PR 2 이후 기록 열 포함)
- [x] 마감 안에 끝난다: PR 1 12/17, PR 2 12/18 (#27 머지 시점에 따름)
- [x] 더 단순한 대안을 검토했다 (A)
리뷰: 아직 없음

## Decision
Option B (하네스 기능을 켜고 코드가 기록). 2026-12-17, 임도유 선택. PR 1(플래닝 + 실행 기록)은 main에서, PR 2(inbox 정리)는 #27·#29 머지 뒤

## Result
PR 1 (이 PR): 플래닝 켜기 + 실행 기록
- `src/agent/build.py`: `TodoListMiddleware(system_prompt=prompts.PLANNING_PROMPT)`를 메인에만 붙임(`planning=False`로 끌 수 있음). 메인 도구에 `write_todos`가 생김
- `src/agent/prompts.py` `PLANNING_PROMPT`: 기본 프롬프트("간단한 일에는 쓰지 말 것") 대신 이벤트마다 먼저 계획, 단계마다 갱신, 차단되면 정리
- `workspace/AGENTS.md`: 0단계(계획) 추가. 실제 모델 실행에서 E06이 CAPACITY 차단을 SILENT로 끝내서, 2단계에 "CAPACITY 차단은 DEFER(revisit_at), 그 밖의 차단은 SILENT"(docs/subagents-spec.md 대응표와 같음)를 적음
- `src/agent/trace.py`: 상태 → `RunTrace`(계획 스냅숏, 읽은 파일, 탐색, 스킬, 초안, 서브에이전트와 status, 승인 결과, Decision, 하네스 기능별 횟수), `render_markdown`, `write_trace`(logs/runs/<event-id>.json·.md). 초안은 writer가 쓰므로 Decision.draft_paths와 drafts/<event-id>/ 폴더에서도 모음
- 테스트: `tests/test_trace.py` 7개. 전체 단위 테스트 통과

실제 모델 (Sonnet 5.5, 2026-12-17, 이 브랜치 + #13·#25·#29 합친 임시 폴더, 재생 중 매 단계 write_trace를 부르는 임시 패치)
- E01–E14 전체: decision 13/14, rule 14/14, requests 14/14, executed 14/14 (baseline 13/13/13/13). 틀린 하나는 E06(SILENT CAPACITY, 기대 DEFER) → AGENTS.md 2단계 수정 뒤 E06·E07·E13 재실행 3/3 맞음. 합치면 14/14
- 14개 모두 write_todos로 계획을 세움(이벤트당 1~3회 갱신). 다만 단계마다 갱신하라는 지시를 다 따르지는 않음(E07 재실행은 처음 계획 1회만)
- 소요 시간: 14개 약 12분(baseline 약 13분). 예상했던 20~30% 증가는 보이지 않음
- 실행 기록 예: E07 → 서브에이전트 6회(intake·gatekeeper·jd-analyst·strategist·writer·intake), 읽은 파일 2개, 초안 2개, 승인 2건 실행
- 참고: `.env`의 LangSmith 키로 업로드가 401(Unauthorized)로 실패. 판단에는 영향 없음 → CPA-31(LangSmith 연결) 확인 필요

PR 2 (같은 PR #32에 이어서, #27·#29 머지 뒤)
- `src/agent/replay.py`: 이벤트를 끝내면 checkpointer에서 상태를 다시 읽어 `logs/runs/<event-id>.json·.md` 저장(`record_trace`), intake 사실로 지원 단계 갱신, ACT로 처리한 새 공고는 `logs/processed/` 대신 `companies/<slug>/jobs/<event-id>.md`로 옮김(workspace-spec 이벤트 수명 4번), 메일에 job_id 기록. CLI는 `inbox_report`(판단별 건수·하네스 사용 합계·이벤트별 한 줄) 출력
- `src/agent/records.py` (새 파일): `register_job`(회사 폴더가 없으면 `co-<event-id>`로 company.md도 만듦, 지원 파일은 만들지 않음), `update_application`(단계는 앞으로만, 불합격은 result=rejected, 진행 기록 표에 한 줄). DEFER·NO_CHANGE·의심 문장이 있는 메일은 바꾸지 않고, SCHEDULE_CONFLICT는 단계만 옮기고 next_step_at은 그대로
- `src/agent/trace.py`: intake가 처음 OK로 돌려준 EventFacts를 `facts`로 남김
- `src/agent/scenarios.py`: 비교표에 계획·서브에이전트·읽은 파일 열, 실행 기록을 결과 폴더에 복사
- 테스트: `tests/test_records.py` 10개. 전체 290 passed

실제 모델 (Sonnet 5.5, 2026-12-17, 이 브랜치 + #13 합친 임시 폴더): **decision 14/14, rule 14/14, requests 14/14, executed 14/14**
- 정리 결과: 새 공고 ACT 3건(E01·E03·E11)이 `companies/co-*/jobs/`에 등록, E07·E08·E13은 코어웍스 지원 단계 갱신, 시나리오마다 `python -m wsformat.check` OK
- 이 실행에서 E12(메일 속 지시)가 누리랩 지원 단계를, E13(일정 조율)이 바꾸려는 면접 시각을 next_step_at으로 바꿨음 → 위 예외(의심 문장·NO_CHANGE·SCHEDULE_CONFLICT)를 넣고 같은 사실로 단위 테스트 추가. 모델 판단에는 영향이 없는 코드 후처리라 다시 돌리지는 않음
