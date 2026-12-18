---
task: CPA-78
owner: 전민기
status: approved
---

# CPA-78 준비 일정 블록 제안: 코드로 검사한 준비 블록을 add_calendar_event 승인 카드에 (P0-4, 기능 추가)

## Goal
- 완료 기준 (Linear 이슈 그대로)
  - S1 P3, S2 2-3(12/21 재판정), S5 5-5에서 준비 블록이 승인 카드에 나온다
  - 그 블록이 rules/schedule.py 검사를 통과한다 (충돌 0건, 평일, 하루 4시간 이내)
  - 기존 테스트·E01–E14 회귀 유지
- 따르는 기준: CPA-39 Schedule Validity 100%(S1-5·S2-3·S5-6)·Capacity 적합 100%(S2-1·S2-7), CPA-40 7절(일정 계산은 코드, 어느 시간을 고를지는 LLM), eval/README S1·S2·S5 기대 출력
- Baseline (main 6b08367, pytest 438 passed. test_app 2건은 로컬에 streamlit이 없어 실패)
  - 1차 e2e(eval/results/2026-12-18-e2e-1차.md P0-4): 세 곳 모두 준비 블록 0건(3/3회). Schedule Validity 1/3, Capacity 적합 1/2
  - 채점기가 읽는 것 (`src/evals/code_checks.py:78-104` `_prep_plan`)
    - 승인 카드 로그 중 `add_calendar_event`이고 `kind != document`인 카드 전부 (`record.py:97` 판단 로그의 approval 줄. 실행 성공 여부와 무관하게 **카드에 뜬 것** 기준)
    - `kind == "prep"` 카드가 하나도 없으면 0점 "준비 일정 제안 없음" (83-84행)
    - 카드마다 `date`·`start` 필수. 없으면 "시각 확인 불가"로 0점 (89-94행) → 준비 블록은 시각이 있어야 한다
    - 단계 시작 전 workspace 스냅샷의 캘린더와 `schedule.conflicts` 충돌 0건, 쉬는 날·지난 날짜 아님, prep 합계가 날마다 `goal.daily_hours`(4) 이하
    - S1-5·S2-7은 자기 회사 일정도 충돌로 본다(company ""). S5-6만 evernode 일정을 뺀다. S2-7은 2-3이 ACT·FIT인 뒤에만 본다(164-167행)
    - 정답 예시가 이미 테스트에 있다: `tests/test_evals.py:44-46`(s1-3: 12/17·12/18 10:00~13:00 prep 카드 2장), `:53-54`, `:67-68`
  - 지금 코드
    - `add_calendar_event`에 start·end·replaces_date 인자는 이미 있다(`agent/tools.py:20-22`). 설명은 "서류 마감·테스트·면접", start·end는 "원문에 시각이 있을 때만"(`prompts.py:185-193`)
    - AGENTS.md:33 "날짜가 확정된 서류 마감·면접 일정", :66 "지원서 초안과 서류 마감 일정까지만 제안" → 준비 블록을 낼 근거 문장이 없다
    - executor는 일정 형식과 "같은 날·같은 회사·같은 종류" 중복만 본다(`executor.py:279-294`). 충돌·쉬는 날 검사 없음. 실험: 일요일 시각 없는 prep도 그대로 등록됨
    - 같은 날 같은 회사 prep이 이미 있으면 새 prep은 거부(294행). 실험: S5에서 12/17 evernode prep 08:00~09:00 → "같은 날 같은 회사 일정이 이미 있습니다". `replaces_date=12/17`을 주면 10:00~13:00 → 08:00~11:00 교체 성공
    - `candidate_starts`(`schedule.py:176`)는 면접 후보용이다(10~18시, 점심 12~13시 제외, 정시). S1 캘린더로 계산하면 3시간 후보는 12/21 13:00부터만 나오고, README 기대값(12/17·12/18 각 3시간)이 나오지 않는다(10:00~13:00은 점심 규칙, 오후는 15:00 개인 일정에 걸림). 2시간이면 12/17 10:00~12:00부터 나온다 → 준비 블록에 그대로 쓸 수 없다
    - 필요 준비 시간은 공고 본문에만 있다: s1-3.md:32 "예상 준비 시간: 6시간", s2-1.md:31 "5시간". EventFacts(`reports.py:56`)·Job 스키마에 칸이 없다. E01–E14 공고에는 이 문장이 없다(grep 0건)
    - S5 캘린더: evernode prep 12/16 19:00~21:00, 12/17 10:00~13:00, 면접 15:00~16:00. 면접이 11:00~12:00로 옮겨지면 12/17 prep과 겹치지만, `check_schedule`은 자기 회사 일정을 빼므로 conflict=false
    - 메일 이벤트는 strategist를 부르지 않는다(AGENTS.md:29). 세 시나리오 모두 거치는 서브에이전트는 writer뿐이다
  - 시제품(레포 밖 40줄, 08~22시·하루 최대 3시간 연속·다음 날부터): S1 → 12/17·12/18 10:00~13:00, S2(12/21) → 12/22 10:00~13:00 + 12/23 10:00~12:00, S5 → 12/17 08:00~11:00. 세 결과 모두 `_prep_plan` 2점

## 범위
- 코드: `src/rules/schedule.py`(준비 블록용 함수 추가, 기존 함수 불변), `src/agent/subagents/tools.py`(도구 1개)·`reports.py`(DraftReport 칸 1개)·`hooks.py`(훅 1개)·`writer.py`, `src/agent/executor.py`(prep 재검증), tests
- 프롬프트(/prompt-change): `src/agent/prompts.py`(WRITER_PROMPT, 새 도구 설명, ADD_CALENDAR_EVENT), `workspace/AGENTS.md`(30·33·66행 부근 3~4줄)
- 문서: `docs/subagents-spec.md`, `docs/tools-spec.md`
- 범위 밖
  - 면접 확정 메일의 새 준비 블록(필요 시간 데이터가 없음). 메일은 "옮겨야 하는 기존 블록"만 다룬다
  - 준비 시간 부족 공고의 침묵(S1 P2, P0-2), EventFacts에 필요 시간 칸 추가(P0-2 담당과 겹침), 거절 단위 변경(CPA-77·80), 카드 묶어 보여주기(UI)
  - 채점 코드·평가 데이터·Decision 형식
- 다른 이슈와 겹침: CPA-80(tools.py `gate()`, prompts 설명 2곳)·CPA-82(STRATEGIST_PROMPT, AGENTS.md 8-9행)와 고치는 줄이 다르다. `변경:` 줄(prompts.py:2, AGENTS.md:1)만 반드시 충돌한다(한 줄)

## Idea
1. 블록을 내는 곳은 writer. 세 시나리오가 모두 writer를 거치고, 일정 도구(`check_schedule`)와 검사 훅(ScheduleGuard)이 이미 writer에 있다. strategist는 메일에서 안 불리고 CPA-82가 고치는 중이다
2. 빈 시간 계산과 검사는 코드, 어느 구간을 쓸지는 LLM. 면접 후보 규칙(10~18시, 점심 제외)과 준비 블록 규칙은 다르므로 함수를 따로 둔다
3. 블록은 항상 시각이 있다. CPA-71 규칙에서 시각 없는 prep은 그날 종일을 막지만 시각 있는 prep은 그 시간만 막는다(`schedule.py:142-146`)
4. 카드는 메인이 `add_calendar_event(kind=prep, start, end)`로 띄운다. 실행 직전 executor가 같은 함수로 다시 검사한다(검사 두 겹)
5. 필요 시간은 근거가 있을 때만 쓴다. 공고에 "예상 준비 시간"이 있으면 그 값, 메일은 옮겨야 하는 기존 블록의 길이. 없으면 블록을 내지 않는다 → E01·E03 기대값(카드 1장, `scenarios.py:85`가 개수까지 비교)이 그대로다

## Option A — writer가 빈 구간에서 고르고 코드가 검사 (추천)
- `rules/schedule.py`
  - `PREP_START, PREP_END = 8, 22`(가정), `PREP_BLOCK_MAX = 3`(대체안의 하루 연속 시간, 가정)
  - `prep_days(today, until, ...)`: 다음 날부터 마감일까지 평일마다 빈 구간(정시 단위)과 그날 남은 한도(`daily_hours` − 그날 기존 시각 있는 prep). 충돌 판정은 `conflicts()`를 회사 제외 없이 사용
  - `displaced_prep(company, day, start)`: 새 면접 시작 뒤까지 이어지는 그날 자기 회사 prep(S5의 10:00~13:00). 빈 구간 계산에서는 빼고, 필요 시간 = 그 길이
  - `validate_prep(blocks, today, until, ...)`: 시각 필수·정시, 오늘 이후, 쉬는 날 아님, 08~22시 안, 충돌 0건, 블록끼리 안 겹침, 날마다 합계 ≤ 한도, 마감(메일은 면접 시작) 전, 합계 = 필요 시간
  - `plan_prep(hours, days)`: 코드 대체안. 이른 날부터 하루 최대 3시간 연속 구간(10시 이후 우선)
- `find_prep_slots(event_path, hours, until_date, until_time, today)` 도구(writer 전용, 읽기 전용): 날짜별 빈 구간·한도, 필요 시간, 부족 시간, displaced를 준다. 다른 회사 이름은 넣지 않는다
- `DraftReport.prep_blocks: list[PrepBlock(date, start, end, replaces_date)]` (기본 빈 목록, 스키마는 전부 필수 표시 유지)
- `PrepGuard` 훅: 도구 결과로 `validate_prep` → 실패하면 `plan_prep` 결과로 바꾸고 evidence에 적음. `replaces_date`는 코드가 채움. 도구를 안 불렀으면 빈 목록. 근거에 캘린더 파일·`my/goal.md` 추가(S1-6 "캘린더 출처"에도 도움)
- executor: `kind=prep`이면 `validate_prep`으로 재검증(시각 없으면 거부). prep 중복 규칙은 "같은 날·같은 회사·시간이 겹칠 때"로 좁힘(같은 날 두 블록 허용). `_add_calendar_event`에 today 전달
- 프롬프트
  - WRITER_PROMPT: 공고 지원 초안이고 공고에 예상 준비 시간이 있으면 `find_prep_slots`(until = task의 마감일)를 부르고 빈 구간 안에서 고른다. 일정 변경 메일이면 `check_schedule` 뒤에 부르고 displaced가 있을 때만 옮길 블록을 낸다. 준비 시각은 초안 본문에 쓰지 않는다(ScheduleGuard가 본문의 다른 시각을 막음, `hooks.py:208-215`)
  - ADD_CALENDAR_EVENT: 준비 블록은 writer의 prep_blocks 값 그대로 kind=prep·start·end 필수. 서류 마감은 kind=document
  - AGENTS.md: 4단계에 "새 공고면 deadline도 writer에 넘김", 5단계·66행에 "prep_blocks가 있으면 블록마다 add_calendar_event(kind=prep)로, 마감·면접 카드 뒤에 제안. 시각을 바꾸거나 새로 만들지 않는다"
- 결과: S1 P3 카드 = 마감 1 + 준비 2, S2 2-3 = 마감 1 + 준비 2, S5 5-5 = 면접 교체 1 + 준비 교체 1. LLM이 틀려도 훅이 유효한 블록으로 바꾸므로 3회 모두 통과를 기대
- 비용: 코드·테스트 4시간 + 실제 모델 측정 1시간. 구현 순서를 rules → executor → 도구·훅(대체안까지) → LLM 선택으로 두면 시간이 모자랄 때 B 상태에서 멈출 수 있다

## Option B — 코드가 블록을 정하고 writer는 옮기기만
- A에서 LLM 선택을 뺀다. `find_prep_slots`가 빈 구간 대신 `plan_prep`이 정한 블록을 돌려주고, 훅이 `prep_blocks`를 도구 결과로 덮어쓴다. `validate_prep`은 executor 재검증에만 쓴다
- 결과: 세 시나리오 결과는 시제품과 같다(위 Baseline). 흔들림이 가장 적다
  - 한계: 선호(/my/preferences.md, 오전·저녁)나 다른 준비와의 균형을 반영하지 못한다. "어느 시간을 고를지는 LLM"이라는 팀 방향(CPA-40 7절)과 다르다
- 비용: 3.5시간 + 측정 1시간

## Option C — 메인 지시문만 + 카드 전·실행 전 검사
- 도구·훅·DraftReport 변경 없음. AGENTS.md와 ADD_CALENDAR_EVENT에 "ACT·FIT 공고와 일정 변경 메일에서 캘린더를 읽고 준비 블록을 kind=prep으로 제안" 지시. 코드는 `validate_prep`만 만들어 PipelineGuard(카드 전)와 executor(실행 전)에서 무효 블록을 뺀다
- 결과: 가장 적게 고친다. 그러나 빈 시간 계산을 LLM이 하므로 틀리면 카드가 빠져 0점이고, 완료 기준 "세 시나리오"와 지표의 3회 모두 통과를 보장하지 못한다. 메인이 캘린더를 직접 읽어 입력 토큰이 늘고(CPA-89), AGENTS.md 변경이 커서 CPA-82·77과 더 겹친다
- 비용: 2.5시간 + 측정 1시간(재시도 가능성 큼)

## Recommendation
A. 빈 시간·검사는 코드, 고르기는 LLM이라 팀 방향과 맞고, 훅의 대체안이 B와 같은 안전망이 된다. B는 A의 중간 단계라 시간이 모자라면 B로 내도 완료 기준은 채운다. C는 싸지만 계산을 LLM에 맡겨 지난번 실패(0/3)를 다시 볼 위험이 크다.
- 고르기 전에 정할 가정 3개: ① 준비 시간대 08~22시(S5 기존 블록이 19~21시라 저녁 허용, 08시는 S5를 3시간 그대로 옮기려는 값) ② 공고에 예상 준비 시간이 없으면 블록을 내지 않음 ③ 면접 확정 메일의 새 준비 블록은 이번 범위 밖

## Verify
- [x] 세 옵션이 실제로 다르다 (LLM이 고르고 코드 검사 / 코드가 정함 / 지시문 + 검사만)
- [x] 정답이 하나인 것(충돌·평일·하루 한도·마감 전)은 코드, 어느 구간을 쓸지는 LLM
- [x] 근거: 블록 근거로 캘린더 파일·my/goal.md가 evidence에 남음
- [x] 외부 행동 승인 그대로 (블록마다 add_calendar_event 승인 카드, 실행 전 재검증 추가)
- [x] 공통 형식: Decision·GateResult·CalendarItem 그대로. DraftReport에 칸 1개 추가(기본값 있음, subagents-spec 갱신)
- 측정
  - 단위 (A 기준 15개)
    - rules: (1) S1 형태 6시간 → 12/17·12/18 10:00~13:00 (2) S2 형태 12/21·5시간 → 12/22·12/23, 12/25·주말 제외 (3) S5 형태 → displaced 12/17 10:00~13:00, 08:00~11:00 (4) validate_prep 거부 7종(충돌·쉬는 날·지난 날짜·시각 없음·하루 합계 초과(기존 prep 포함)·마감 뒤·블록끼리 겹침) (5) 시각 없는 다른 회사 prep 날은 빈 구간 없음, 시각 있는 prep은 그 시간만 빠짐(CPA-71) (6) 빈 시간이 모자라면 부족 시간 반환(오늘 마감 8시간 → 블록 0)
    - writer: (7) 유효한 선택은 그대로, replaces_date는 코드가 채움 (8) 무효 선택 → 대체안 + evidence (9) 도구 없이 낸 prep_blocks → 빈 목록 (10) 도구 출력에 다른 회사 이름 없음 (11) ScheduleGuard와 함께 돌아도 두 훅의 evidence가 모두 남음
    - executor: (12) 유효 prep 등록 (13) 충돌·쉬는 날·시각 없는 prep 거부 (14) 같은 날 같은 회사 prep 두 블록 허용, 겹치면 거부 (15) S5 교체(replaces_date) 뒤 캘린더에 08:00~11:00만 남음
    - 전체 `pytest`, `python -m wsformat.check`
  - 실제 모델 (사용자)
    - `python -m evals run S1 S2 S5 -k 3 --local --no-judge --env .env` → S1-5·S2-7·S5-6 2점 3/3, Schedule Validity·Capacity 적합 100%
    - 통과하면 `python -m evals run S1 S2 S5 -k 3 --env .env` (심판 포함, LangSmith 기록)
    - 회귀: `CALENDAR_SYNC=off python -m agent.scenarios E01 E03 E07 E13 --env .env` → 카드 수 그대로. PR 직전 `CALENDAR_SYNC=off python -m agent.scenarios --env .env`, summary.md를 PR 설명에 첨부
- [x] 더 단순한 대안(B·C) 검토함
- 리스크
  - 메인이 블록을 옮기며 시각을 바꾸면 executor는 거부하지만 카드에는 떠서 채점 0점(카드 기준). 3회 측정에서 나오면 PipelineGuard에 카드 전 검사를 후속으로 추가
  - 마감 카드를 document가 아닌 kind로, 시각 없이 내면 `_prep_plan`이 "시각 확인 불가"로 0점 → ADD_CALENDAR_EVENT에 "서류 마감은 kind=document" 명시
  - 카드 하나를 거절하면 같은 이벤트의 뒤쪽 add_calendar_event 카드가 모두 거부된다(`executor.py:238`, 실험 확인: 준비 거절 → 면접 교체도 거부). 준비 카드를 맨 뒤에 두어 줄이고, 거절 단위 변경은 CPA-77·80 뒤 후속
  - 승인 카드가 이벤트당 2~3장으로 늘어남(S1 P3 3장)
  - 시각 있는 prep이 그 시간의 다른 회사 면접 제안을 충돌로 만든다(CPA-71 규칙). 조율 메일이 늘 수 있고 L1 장기 시나리오 결과가 달라질 수 있음(루브릭 없음)
  - S1 P2(P0-2 미해결)가 ACT로 남으면 준비 블록 도구도 불린다 → 빈 시간 부족이면 블록 0개로 끝남. P2 판정 자체는 이 이슈로 안 고쳐짐
  - S1-5·S2-7은 앞 판정(P3 ACT, 2-3 ACT·FIT)이 맞아야 점수가 난다. 판정이 흔들리면 이 기능과 무관하게 0~1점
  - 필요 시간·마감을 writer가 공고에서 잘못 읽을 수 있음 → 마감은 intake 값을 task로 받고, 필요 시간은 20시간 상한
  - writer 호출당 도구 1회·출력 칸 1개만큼 토큰·시간 증가
리뷰: Fable 5.2 (2026-12-18) approve with changes (B까지를 병합 기준, LLM 선택은 그 위에)
  - findings
    - Baseline 확인: `_prep_plan`(`evals/code_checks.py:78-104`)은 카드 기준이고 kind≠document 카드 전부에 date·start를 요구, prep 카드 0장이면 0점. executor는 형식·같은 날 같은 회사 같은 종류 중복만 본다(`executor.py:279-294`). writer 도구는 check_schedule 하나(`writer.py:27`). 계획 서술과 일치
    - 4시간은 빠듯하다: rules 함수 4개 + 도구 + 훅 + executor + 프롬프트 3곳 + 테스트 15개. 점수는 코드가 정한 블록(B)만으로 난다(시제품 결과). A의 LLM 선택은 B가 초록인 뒤에만 얹어야 한다
    - 거절 연쇄(`executor.py:238`, `guard.py:131`): 같은 이벤트에서 add_calendar_event 하나를 거절하면 뒤 카드가 모두 거부·치환된다. S1 P3는 준비 블록 1을 거절하면 블록 2도 막히고, S5는 준비 교체가 면접 교체 뒤에 와야 한다. 평가는 approve_all이라 점수 영향은 없고 데모 영향만 있다
    - 같은 날 중복 규칙(`executor.py:293-294`) 완화는 필요 없다: 대체안은 하루 한 구간이고 S5는 replaces_date로 통과한다(계획의 실험). executor 변경을 줄일 수 있다
    - executor 재검증에 계획 그대로 `validate_prep`(합계 = 필요 시간, 회사 제외 없는 충돌)을 쓰면 카드 한 장씩 실행할 때 틀린다: 합계는 카드 단위로 알 수 없고, S5는 교체 대상인 기존 준비 10:00~13:00이 새 08:00~11:00과 겹친다
    - 의미 충돌(CPA-80): 준비 블록 거절 행(`add_calendar_event kind=prep, company`)이 80의 check_rejected에 "공고 거절"로 읽힌다. 80 리뷰에 통과 조건을 적었고, 이쪽은 카드 title에 직무명을 넣지 않아도 되게 80이 title에 기대지 않는지 병합 때 확인
  - 구현 시 반영할 수정
    - 순서와 끊는 지점: rules(prep_days·plan_prep·validate_block) → 도구·PrepGuard(도구 결과로 prep_blocks 덮어쓰기 = B) → 프롬프트 → 측정. 여기까지를 PR 기준으로 하고, 남으면 LLM 선택(A)을 추가
    - executor: 카드 한 장 검사로 한정(시각 있음·정시·쉬는 날 아님·지난 날짜 아님·충돌 0건·그날 합계 ≤ daily_hours). 충돌·합계 계산에서 replaces_date로 지울 항목은 뺀다. 같은 날 중복 규칙은 그대로 두고, validate는 "회사당 하루 한 블록"으로
    - 시각 없는 prep 거부는 새 카드에만. 기존 캘린더의 시각 없는 prep(workspace/calendar/2026-W51.md, tests/test_schedule.py:18,179)은 읽기만 하므로 영향 없음을 테스트 1개로 고정
    - AGENTS.md: 카드 순서 "마감·면접 → 준비", S5는 면접 교체 카드 뒤 준비 교체 카드. ADD_CALENDAR_EVENT에 "서류 마감은 kind=document, 준비 블록은 writer 값 그대로" 명시(계획대로)
    - 가정 3개 기본값(답을 기다리지 않고 진행): ① 08~22시로 하되 대체안은 10시 이후를 먼저 채우고 모자랄 때만 08~10시 사용, 상수 한 곳 ② 공고에 예상 준비 시간이 없으면 블록 없음(E01·E03 카드 수 유지, `scenarios.py:84-86`) ③ 면접 확정 메일의 새 준비 블록은 범위 밖, 옮길 기존 블록만
    - 병합: 마지막(82 → 80 → 78). prompts.py:2·AGENTS.md:1 `변경:` 줄, `docs/subagents-spec.md`(80과 같은 파일), `subagents/tools.py`(80의 gate와 다른 구간) rebase. 전체 회귀·`evals run S1 S2 S5`는 세 PR이 합쳐진 prompt_version에서 한 번 더

## Decision
B 기반 + A(LLM 선택) (사용자 지시 2026-12-18 16:48 KST: 계획·Fable 검토 후 추천안으로 구현, 가정 3개는 리뷰 기본값)
- 병합 기준은 B(코드가 고른 블록이 항상 나오는 경로)다. 그 위에 A(writer가 find_prep_slots 빈 구간에서 고르고, 코드가 검증해 틀리면 코드 블록으로 대체)를 얹었다
- 가정: ① 준비 시간대 08~22시, 코드는 10시 이후를 먼저 채우고 모자랄 때만 08~10시 ② 공고에 예상 준비 시간이 없으면 블록 없음 ③ 면접 확정 메일에 새 준비 블록은 만들지 않고 밀려난 기존 블록만 옮김

## Result
- 기준 main 6b08367. `pytest` 490 passed, 1 skipped (+52: `tests/test_prep.py`). 실패 2개는 streamlit 미설치(기존 환경 문제). `python -m wsformat.check` OK. prompt_version aa28a202
- 만든 것 (B 기반 + A)
  - `rules/schedule.py`: `prep_plan`·`prep_days`·`displaced_prep`·`plan_prep`·`validate_prep`(writer가 고른 블록 검증)·`validate_block`(카드 한 장 검사). 상수는 한 곳(08~22시, 10시 우선, 블록 3시간, 상한 20시간, 탐색 14일). 기존 함수는 그대로
  - writer 도구 `find_prep_slots`: 날짜별 빈 구간·하루 한도·default_blocks·shortage_hours·displaced. 회사 이름·일정 제목은 넣지 않음
  - `DraftReport.prep_blocks`(date, start, end, replaces_date)와 `PrepGuard` 훅: writer가 고른 블록이 검증을 통과하면 그대로(A), 틀리거나 비어 있으면 코드가 고른 블록(B). replaces_date는 코드가 채우고, 캘린더 주 파일·`my/goal.md`를 evidence에 추가
  - executor: `add_calendar_event kind=prep`을 카드 한 장씩 재검증(시각 필수·정시·지난 날짜·쉬는 날·충돌 0건·그날 준비 합계 ≤ daily_hours). replaces_date로 지울 항목은 계산에서 뺌. 같은 날 같은 회사 같은 종류 거부 규칙은 그대로
  - 프롬프트: WRITER_PROMPT·WRITER_DESCRIPTION·FIND_PREP_SLOTS_TOOL·ADD_CALENDAR_EVENT, AGENTS.md 4·5단계와 "제안하지 않는 경우" 첫 줄(카드 순서 마감·면접 → 준비). 문서: docs/subagents-spec.md, docs/tools-spec.md
- 코드가 고른 블록 (시제품과 같음): S1 P3 → 12/17·12/18 10:00~13:00, S2 2-3(12/21) → 12/22 10:00~13:00 + 12/23 10:00~12:00, S5 5-5 → 12/17 08:00~11:00(기존 10:00~13:00 교체)
- 채점기 대조 (실제 모델 호출 없음): 평가 workspace(S1·S2·S5)에서 가짜 모델로 intake → gatekeeper(실제 run_gate) → writer(실제 도구·훅) → 승인 카드 → executor까지 돌리고, `evals.record._run_step`이 만든 기록을 `code_checks._prep_plan`에 넣음 (`tests/test_prep.py::test_grader_*`)
  - S1 1-3: 카드 = 서류 마감(document) 1 + 준비 2, 모두 executed, `_prep_plan` 2점 "일정 2건 모두 유효", Decision evidence에 calendar/ 경로 있음 (B 경로: writer가 블록을 고르지 않음)
  - S2 2-1 → 2-3: 12/16 실제 run_gate가 CAPACITY로 막아 DEFER, 12/21 재판정에서 카드 = 마감 1 + 준비 2(writer가 고른 12/22 19:00~22:00, 12/23 19:00~21:00이 검증 통과, A 경로), `_prep_plan` 2점
  - S5 5-5: 카드 = 회신 1 + 면접 교체 1 + 준비 교체 1(08:00~11:00), 모두 executed, `_prep_plan`(company=evernode) 2점. 실행 뒤 12/17에는 면접 11:00~12:00과 준비 08:00~11:00만 남음
  - 한계: 메인이 prep_blocks를 카드로 옮기는 부분은 가짜 모델이 "값 그대로" 옮긴 것이다. 실제 메인 LLM이 카드를 내는지, 시각을 그대로 쓰는지는 실제 모델 측정으로만 확인된다
- 계획·리뷰와 다르게 한 것
  - 일정 메일은 `PrepGuard`가 `check_schedule` 결과로 직접 계산한다. writer가 `find_prep_slots`를 부르지 않아도 옮길 블록이 나오고, writer가 넘긴 날짜·시각이 아니라 check_schedule 계산값이 기준이다. 충돌(조율 회신)일 때는 옮기지 않는다
  - 가정 ②를 코드로 지킨다: 공고의 hours는 원문에 "N시간"으로 적혀 있어야 한다(`hours_in_text`). 없으면 도구가 error를 주고 블록이 나오지 않는다. E01–E14 공고에는 이 표기가 없고 시각 있는 준비 일정도 없어서, writer 쪽에서는 새 카드가 생기지 않는다
  - 마감 시각을 모르면 마감 당일은 쓰지 않는다(계획은 "마감일까지"). 마감 시각이 있으면 당일 그 시각 전까지 쓴다
  - 빈 시간이 모자라면 일부만 잡지 않고 블록 0개 + shortage_hours
  - `plan_prep`은 3단계다: 10시 이후·하루 3시간 → 08~10시 포함 → 하루 한도(daily_hours)까지
  - 리뷰대로 executor의 같은 날 중복 규칙은 완화하지 않았고(회사당 하루 한 블록), 합계 검사는 훅에서만 한다
  - 새 준비 카드는 기간(end_date) 일정이어도 시각이 있어야 한다. 기존 캘린더의 시각 없는 준비는 읽기만 한다(테스트로 고정)
- 하지 않은 것: PipelineGuard의 카드 전 검사(메인이 시각을 바꿔 카드를 내는 경우), 거절 연쇄 완화, 면접 확정 메일의 새 준비 블록, S1 P2 침묵(P0-2)
- 남은 확인 (사용자, 실제 모델)
  - `python -m evals run S1 S2 S5 -k 3 --local --no-judge --env .env` → S1-5·S2-7·S5-6 2점 3/3인지
  - `CALENDAR_SYNC=off python -m agent.scenarios E01 E03 E07 E13 --env .env` → 카드 수 그대로인지. PR 직전 전체 회귀, summary.md를 PR 설명에 첨부
  - 병합 순서 82 → 80 → 78. prompts.py:2·AGENTS.md:1 `변경:` 줄과 docs/subagents-spec.md는 rebase에서 충돌한다
