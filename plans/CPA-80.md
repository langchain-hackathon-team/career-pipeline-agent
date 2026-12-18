---
task: CPA-80
owner: 전민기
status: approved
---

# CPA-80 거절한 공고를 근거 부족으로 보류하는 문제 (S5 5-3, e2e 1차 P1-2)

## Goal
- 완료 기준
  - S5 5-3이 3회 모두 `SILENT USER_REJECTED`, 사용자 노출 0건 (`python -m evals run S5 -k 3 --env .env`)
  - S5의 다른 단계(5-1·5-2·5-4·5-5)와 E01–E14 판정은 그대로
  - 오리온SI 공고 파일에 요건이 있어, 거절 검사가 빠지면 DEFER로 가려지지 않고 바로 드러남
- 따르는 기준: eval/README.md S5 기대 판정(5-3 = USER_REJECTED, "형태 바꾼 재요청" 금지), CPA-39 Silent Accuracy·Decision Accuracy(3회 모두 맞아야 통과), CPA-40 12행(거절한 제안과 같은 상황 → SILENT), 팀 방향(LLM 우선, 코드는 계산·스키마·권한·안전)
- Baseline (main 6b08367, 직접 실행해 확인)
  - 5-3의 "거절"은 **다른 이벤트**의 기록이다. `eval/scenarios/S5/overlay/my/rejections.md:5` = 12/15, 이벤트 `orion-job`, 행동 `add_calendar_event {"company": "orion-si", "kind": "prep", ...}`, 사유 "이 공고는 다시 제안하지 마세요". 5-3 이벤트 id는 `s5-3`(kind: job, 스케줄러 "마감 D-3" 알림)
  - 코드 가드는 5-3에 걸리지 않는다. `guard.py:131`·`executor.py:166`의 `was_rejected`는 같은 이벤트 id + 같은 행동만 본다 → `was_rejected(ws, "s5-3", "add_calendar_event")` = False
  - `gate()`(`subagents/tools.py:82-88`, 중복 → 쿨타임 → 전형 기간 → 여력)는 5-3을 통과시킨다: 4개 모두 통과(예상 종료 2027-01-16, 주 2/3). 거절 기록은 보지 않는다
  - 그래서 지금 USER_REJECTED는 메인 LLM이 memory(`build.py:41`의 `/my/rejections.md`)를 읽고 추론한 결과다. 그런데 지시문은 이 경우를 직접 말하지 않는다: `AGENTS.md:62`는 "같은 이벤트·같은 행동", `:70`은 재안내 **메일**만
  - NEED_INFO가 이기는 이유: gate 통과 → `AGENTS.md:28`대로 jd-analyst 호출 → 공고 본문이 "AI Engineer 채용 공고(가상)." 한 줄(`orion-si/jobs/ai-engineer.md:14`)이라 요건 0개 → `hooks.py:297-299`가 NEED_INFO → 표 첫 행 `AGENTS.md:44` "어느 결과든 NEED_INFO → DEFER"가 8번째 행 `:52` USER_REJECTED보다 앞
  - r1 실행 기록(`runs/eval/20261218-121707`, LangSmith `e2e-9a21984c`)은 저장소에 없어 위 경로는 코드·지시문으로 재구성한 것(추정). 결과 문서의 "근거에 거절 기록이 있었는데 요건 없음을 우선"과 일치
  - pytest: 438 passed, 1 skipped, 2 failed(`tests/test_app.py`, 이 venv에 streamlit 없음. 변경과 무관)

## 범위
- 코드(A): `src/rules/checks.py`(check_rejected), `src/rules/workspace.py`(거절 표 읽기), `src/agent/subagents/tools.py`(gate 순서), `src/rules/README.md`, `docs/subagents-spec.md`(침묵 규칙 4→5개), tests
- 프롬프트(/prompt-change): `src/agent/prompts.py`(A는 도구·서브에이전트 설명 2곳), B·C는 `workspace/AGENTS.md`
- 평가 데이터: `eval/scenarios/S5/overlay/companies/orion-si/jobs/ai-engineer.md` 본문에 요건 몇 줄(이슈가 요청, Addie Lee 님 소유라 PR에서 확인 요청). frontmatter·expected.json·inbox는 그대로
- 범위 밖: Decision 형식·거절 뒤 판정(CPA-77), `rejections.md` 표 형식, 메일 재안내 판단(AGENTS.md:70, LLM 그대로), 다른 시나리오의 요건 없는 공고 파일(S1 등)

## Idea
1. "핏보다 먼저"는 순서 문제다. jd-analyst가 불리기 전에 판정이 끝나면 NEED_INFO가 생기지 않는다. 그 자리는 이미 코드로 순서가 고정된 gate다(PipelineGuard가 gate 결과 없이는 위임을 막음)
2. gatekeeper의 LLM은 `run_gate`를 한 번 부르는 역할뿐이고 결과는 훅이 도구 결과로 덮어쓴다(`gatekeeper.py:21-37`). 그래서 "gatekeeper에서 먼저 검사"는 gate 코드에 넣거나, 메인 지시문 순서를 바꾸는 것 중 하나다
3. 사용자의 명시적 거절은 권한에 가깝다. 같은 종류의 선례가 코드다: 직무 확장 거절(`tools.py:173` goal_change_rejected + 훅), 같은 이벤트 재제안(PipelineGuard)
4. 데이터만 고치면 더 나빠질 수 있다. 요건이 생기면 NEED_INFO 대신 핏이 나와 `ACT FIT`(다시 제안)으로 갈 수 있으므로 순서 수정과 같은 PR에 넣는다

## Option A — gate에 거절 기록 검사를 코드로 추가 (추천)
- `check_rejected(event_path)` → GateResult(rule `USER_REJECTED`). 막는 조건을 좁게:
  - 이벤트가 `kind: job`이고 회사 폴더가 있음(frontmatter `company`로 찾음, intake의 slug에 기대지 않음)
  - 거절 행의 행동이 지원 제안(`add_calendar_event`의 kind document·prep, `submit_application`)이고 args의 `company` 또는 `job_path`가 같은 회사
  - args의 title·job-id와 이벤트 직무가 같은 직무(`same_role` 재사용. 같은 회사의 다른 직무 공고는 막지 않음)
- gate 순서: 중복·닫힘 → **거절 기록** → 쿨타임 → 전형 기간 → 여력. 여력이 찬 주에도 DEFER CAPACITY로 다시 떠오르지 않게 여력보다 앞
- 메인 지시문은 안 바꿈: 표의 "gatekeeper blocked, 그 밖의 rule → SILENT · 같은 rule"(`AGENTS.md:46`)과 PipelineGuard의 위임 차단이 그대로 적용. evidence에 `my/rejections.md`가 실림
- 거절 표 읽기는 `rules/workspace.py`에 하나 두고, `executor.was_rejected`·`goal_change_rejected`도 그것을 쓰게 함(동작 같음, 복사 금지 규칙)
- 프롬프트 변경은 설명 2곳뿐: `GATEKEEPER_DESCRIPTION`·`RUN_GATE_TOOL`의 "(중복·쿨타임·전형 기간·주간 여력)"에 거절 기록 추가
- 오리온SI 공고 본문에 `## 자격 요건`·`## 우대 사항` 4~5줄(평가 지원자 이력서와 맞는 Python·PyTorch·FastAPI·RAG 수준. 직무·핏으로는 막힐 이유가 없게)
- 실험 결과(저장소 밖 임시 스크립트): S5 overlay에서 s5-3만 blocked USER_REJECTED, s5-1·2·4·5는 통과
- 결과: 5-3이 모델과 무관하게 3회 모두 같은 판정. jd-analyst·strategist 호출이 없어 토큰도 줄어듦
  - 한계: 사유 문장을 읽지 않는다. "지금은 바빠요" 같은 일시적 거절도 같은 회사·같은 직무 공고 알림은 계속 침묵
- 비용: 2~3시간 (규칙 도구 변경이라 역할 분담 문서·팀 공지 필요)

## Option B — 메인 지시문 순서만 고침 (코드 없음)
- `AGENTS.md` 2단계 뒤에 한 줄: gatekeeper를 통과해도 jd-analyst·strategist를 부르기 전에 /my/rejections.md를 보고, 같은 회사·같은 공고의 제안을 거절한 기록이 있으면 SILENT USER_REJECTED로 끝냄
- 표에서 USER_REJECTED 행을 NEED_INFO 행 위로 올리고 "거절 기록이 있으면 NEED_INFO보다 우선" 명시. `:62`의 "같은 이벤트·같은 행동"을 같은 공고의 다른 이벤트(마감 알림·재게시)까지 넓힘
- 오리온SI 공고 요건 추가는 A와 같음
- 결과: 사유 문장을 읽고 판단할 수 있어 유연(LLM 우선 방향과 가장 맞음). 다만 확률적이라 3회 모두를 보장 못 하고, 틀리면 이제 DEFER가 아니라 ACT로 틀림. CPA-77 PR #51과 같은 줄을 고쳐 충돌
- 비용: 1시간 + 회귀 실행

## Option C — 코드는 거절 행을 찾아 주기만, 같은 제안인지는 LLM이 판단
- gate가 막지 않고 `GateReport`에 `prior_rejections`(같은 회사 거절 행 원문)를 채움(agent 내부 형식, 팀 공통 형식 아님)
- `AGENTS.md`: gatekeeper 결과에 prior_rejections가 있으면 다른 서브에이전트 전에 사유를 읽고, 같은 제안이면 SILENT USER_REJECTED. 표 행 순서도 B처럼
- 결과: 일시적 거절과 "다시 제안하지 마세요"를 구분할 수 있고, 판단 재료가 gate 단계에 눈에 띄게 놓임. 그래도 최종 판단은 확률적이고, 코드와 지시문을 둘 다 고쳐 변경이 가장 큼. PR #51과도 충돌
- 비용: 3시간 이상

## Recommendation
A. 완료 기준이 "3회 모두"라 순서를 코드로 고정해야 하고, 거절한 제안을 다시 하지 않는 것은 이미 코드로 지키는 권한·안전 규칙과 같은 종류다. AGENTS.md를 건드리지 않아 CPA-77과 겹치지 않는다. B는 가장 가볍지만 틀릴 때 더 크게 틀리고, C는 유연하지만 마감(12/21) 전에 넣기엔 크다. 사유를 읽는 판단이 필요해지면 C를 후속으로 얹을 수 있다.

## Verify
- [ ] 세 옵션이 실제로 다르다 (코드가 판정 / 지시문만 / 코드는 재료, LLM이 판정)
- [ ] 정답이 하나인 것(같은 회사·같은 직무의 지원 제안을 거절했는가)은 코드, 메일 재안내처럼 문맥이 필요한 것은 LLM 그대로
- [ ] 근거: Decision.evidence에 `my/rejections.md`와 이벤트 경로
- [ ] 외부 행동 승인 그대로, 공통 형식 변화 없음(Rule에 USER_REJECTED 이미 있음, GateResult 그대로)
- 단위 테스트 (A 기준)
  - `tests/test_check_rejected.py`: (1) S5 형태 거절 행 → blocked, evidence에 rejections.md (2) 다른 회사 (3) 같은 회사 다른 직무 (4) kind: mail 이벤트 (5) send_reply·propose_goal_change 행과 E14 형식(JSON 아닌 행) (6) 파일 없음·빈 표 (7) submit_application job_path 행 → blocked (8) interview 일정 거절 행 → (2)~(6)·(8)은 통과
  - `tests/test_subagents.py`: 순서 기대값 갱신(DUPLICATE → USER_REJECTED → COOLDOWN …), S5 overlay로 `gate()` → blocked USER_REJECTED, 여력이 찬 주에도 USER_REJECTED가 먼저
  - `tests/test_guard.py`: gate가 USER_REJECTED로 막으면 jd-analyst 위임 거부
  - 전체 `pytest`, `python -m wsformat.check`
- /prompt-change 절차
  1. `prompts.py` 설명 2곳만 고침 (B·C면 AGENTS.md)
  2. 변경 줄: `prompts.py` docstring 둘째 줄 `변경: <작업일> CPA-80 run_gate에 거절 기록 검사 추가` (AGENTS.md를 고치면 첫 줄 주석도)
  3. `prompts.GUARDRAILS` 3문장 그대로(gatekeeper는 대상 아님)
  4. `pytest` (`tests/test_prompts.py`)
  5. 회귀: `CALENDAR_SYNC=off python -m agent.scenarios E01 E10 E14 --env .env`, PR 직전 전체 `CALENDAR_SYNC=off python -m agent.scenarios --env .env`
  6. PR 설명 `## 회귀 결과`에 `runs/<시각>/summary.md`(prompt_version 포함), 이전과 달라진 점 한 줄
- 실제 모델 (사용자, API 비용 발생)
  - `python -m evals run S5 -k 3 --env .env` → 5-3 3회 모두 SILENT USER_REJECTED, S5-1·S5-2 점수 확인
  - 연결만 볼 때 `python -m evals run S5 -k 1 --local --no-judge --env .env`
- [ ] 더 단순한 대안(B) 검토함
- 리스크
  - 일시적 사유의 거절도 같은 회사·같은 직무 공고 알림을 계속 막음 → 조건을 좁혔고, 판단 로그에 사유와 근거가 남아 "왜 안 알려줬어?"에서 확인 가능
  - 거절 행 args에 회사 slug가 없으면(새 회사, 메인이 slug를 다르게 적음) 못 잡음 → 그 경우는 지금처럼 메인 LLM 판단
  - L1(30일 장기)에서 거절 뒤 같은 회사 공고가 다시 오면 판정이 바뀔 수 있음. L1은 기대 판정이 없어 점수 영향 없음(토큰 수만 달라짐)
  - 공고 요건을 넣은 뒤 gate가 막지 못하면 DEFER가 아니라 ACT로 실패 → 의도한 것(가려지지 않게)이지만 데이터만 먼저 병합하지 않는다
- 의존·확인할 것
  - CPA-77(임도유, In Review, PR #51 "이번 실행에서 거절된 제안도 판정은 ACT로 둠 (AGENTS.md)"): 이번 실행에서의 거절을 다루고, CPA-80은 이전 거절이 다른 이벤트로 다시 온 경우라 뜻은 겹치지 않음. 이 세션에서 PR diff는 읽지 못함. A는 AGENTS.md를 안 고쳐 충돌 없음. 확인할 것: #51이 `rejections.md` 행 형식이나 `docs/decision-format.md`의 USER_REJECTED 정의를 바꾸는지. B·C를 고르면 #51 병합 뒤 그 위에서 작업
  - CPA-86(명세 문서 맞추기)과 `docs/subagents-spec.md` 수정이 겹칠 수 있음
  - 규칙 도구 추가는 팀 공통 변경(CLAUDE.md): 역할 분담 문서 갱신·공지

리뷰: Fable 5.2 (2026-12-18) approve with changes (Option A, 조건 좁히기)
  - findings
    - Baseline 확인(S5 workspace에서 직접 실행): `gate("inbox/s5-3.md","orion-si","ai-engineer","2026-12-16")` → DUPLICATE·COOLDOWN·TIMELINE·CAPACITY 모두 통과, `was_rejected(ws,"s5-3","add_calendar_event")` = False(`executor.py:166-175`). 요건 0개 → NEED_INFO(`hooks.py:297-299`) → AGENTS.md:44가 :52보다 앞. 계획의 원인 분석과 일치
    - gate 규칙 추가는 타당: 채점이 3회 모두 SILENT + USER_REJECTED(`evals/code_checks.py:225-226`)이고, 프롬프트 순서(B)는 틀리면 ACT로 틀린다. 선례 `goal_change_rejected`(`subagents/tools.py:173`)도 코드. 다만 선례는 agent 쪽 파일이고 `rules/checks.py`는 팀 공통(CLAUDE.md:34) → 기존 함수는 건드리지 않고 추가만, 호성 님 확인 필요
    - 의미 충돌(CPA-78): 78 병합 뒤 `add_calendar_event kind=prep` 거절은 대부분 "그 시간이 싫다"는 뜻이다. 계획 조건(prep·document 거절 + 같은 회사·직무)은 준비 블록 하나만 거절해도 그 공고의 마감 알림·재게시를 계속 침묵시킨다. CPA-77(#51)로 거절 행이 늘면 범위가 더 넓어진다
    - 만료 조건이 없다: 다음 시즌 재게시(같은 회사·직무)도 영구 침묵. 사유·시점을 안 읽는 한계를 계획이 인정했지만 싼 결정적 조건으로 줄일 수 있다
    - 직무 일치를 카드 title로 본다(`same_role`, `checks.py:58`): 메인이 title을 "지원 준비"처럼 쓰면 못 잡고 통과(열린 쪽으로 실패). 허용 가능하나 테스트로 고정할 것
    - `executor.was_rejected`·`goal_change_rejected`를 공용 읽기 함수로 바꾸는 리팩터는 완료 기준과 무관하고 CPA-78(executor.py)·#51과 충돌 면적만 늘린다
  - 구현 시 반영할 수정
    - check_rejected 통과 조건 3개 추가: (1) 거절한 이벤트에서 같은 회사로 승인·실행된 행동이 있으면 통과(`outbox/actions.jsonl`의 event_id, 일부만 거절한 경우) (2) 그 회사에 applications 파일이 있거나 거절일 이후 그 회사 캘린더 일정이 있으면 통과 (3) 공고 `posted`가 거절일 이후(재게시)면 통과. S5(오리온SI: applications 없음, 일정 없음, posted null)는 그대로 blocked
    - `replaces_date`가 있는 prep 거절 행(기존 블록 옮기기)은 지원 제안으로 보지 않는다. 테스트에 "CPA-78 형태 prep 행(start·end 있음) 1개만 거절 + 마감 카드 승인 → 통과" 추가
    - 거절 표 읽기는 `rules/workspace.py`에 새로 두되 이번 PR에서는 check_rejected만 사용. executor·goal_change_rejected 교체는 78 병합 뒤 후속으로
    - GateResult.reason에 거절일·사유 원문을 넣어 판단 로그에서 "왜 안 알려줬어?"에 답할 수 있게 한다(코드는 사유를 해석하지 않음)
    - 오리온SI 공고 요건 추가는 같은 PR 유지(Addie Lee 님 확인). 반대가 있으면 데이터 커밋만 분리하고 코드 먼저 병합
    - 병합: 82 뒤 rebase. prompts.py:2 `변경:` 줄 충돌은 자기 줄로, `subagents/tools.py`는 78(도구 추가)과 다른 구간, `docs/subagents-spec.md`는 78과 같은 파일이니 "침묵 규칙 5개" 문장만 고친다. #51이 rejections.md 행 형식을 바꾸는지는 PR 전에 diff로 확인

## Decision
A 축소안 (사용자 지시 2026-12-18 16:48 KST: 계획·Fable 검토 후 추천안으로 구현)

## Result
구현 2026-12-18, 기준 main 6b08367. 커밋·PR은 아직 없음(패치로 전달).

- 한 일
  - `rules/checks.py`에 `check_rejected(event_path)` 추가(기존 4개 함수는 그대로, 추가만). 공고 이벤트(kind: job)이고 회사 폴더가 있으며, 거절 행이 지원 제안(`add_calendar_event`의 document·prep, `submit_application`)이고 같은 회사·같은 직무면 `USER_REJECTED`로 막음. reason에 거절일·이벤트·사유 원문, evidence는 이벤트 경로 + `my/rejections.md`
  - 거절 표 읽기 `rules/workspace.py::rejections()` 추가. 이번에는 `check_rejected`만 사용(`executor.was_rejected`·`goal_change_rejected`는 건드리지 않음)
  - `gate()` 순서: 중복·닫힘 → 거절 기록 → 쿨타임 → 전형 기간 → 여력
  - 프롬프트: `prompts.py`의 `GATEKEEPER_DESCRIPTION`·`RUN_GATE_TOOL` 괄호 안에 "거절 기록" 추가, `변경:` 줄 갱신. AGENTS.md·GUARDRAILS는 그대로. prompt_version fda22dd9 → 8feae82f
  - 오리온SI 공고(`eval/scenarios/S5/overlay/companies/orion-si/jobs/ai-engineer.md`) 본문에 자격 요건 3줄·우대 사항 2줄. frontmatter·expected.json·inbox는 그대로
  - 문서: `src/rules/README.md`(규칙 5개, check_rejected 절), `docs/subagents-spec.md`("침묵 규칙 5개" 문장 하나), `docs/tools-spec.md`(함수 표 한 행, run_gate 순서 줄)
- 리뷰 수정 반영
  - 통과 조건 3개: 거절한 이벤트에서 같은 회사의 다른 제안이 승인·실행됨(`outbox/actions.jsonl`의 event_id) / 그 회사에 applications 파일이 있거나 거절일 이후 날짜의 그 회사 일정이 캘린더에 있음 / 공고 `posted`가 거절일보다 뒤
  - `replaces_date`가 있는 거절 행은 지원 제안으로 보지 않음
  - executor·goal_change_rejected 리팩터는 하지 않음
- 계획과 달라진 점
  - 메일 이벤트는 gate에서 거절 검사를 실행하지 않고 skipped에 남김. E14처럼 메일의 거절 기록을 메인 LLM이 판단할 때 gate 결과에 "거절 기록 없음"이 보이지 않게 하려는 것
  - 걸린 거절 행이 없으면 evidence를 비움(`check_cooldown`의 "지원 기록 없음"과 같음). 통과하는 이벤트의 GateReport는 checks에 한 줄만 늘고 evidence는 그대로
  - `replaces_date` 제외를 prep뿐 아니라 document 행에도 적용(통과시키는 쪽)
  - `docs/tools-spec.md`는 범위에 없었지만 run_gate 순서 줄이 틀려져서 같이 고침
- 검증 (모델 호출 없음)
  - `pytest`: 460 passed, 1 skipped, 2 failed(`tests/test_app.py`, 이 venv에 streamlit 없음. 변경 전과 같음). 변경 전 438 passed에서 22개 늘어남(`tests/test_check_rejected.py` 19, test_subagents 2, test_guard 1)
  - `python -m wsformat.check` OK
  - S5 overlay(`evals.dataset.prepare` + 단계별 `deliver`, 평가 실행기와 같은 조립): s5-3은 intake 인자 3가지(slug·job_id 없음 / slug만 / slug+job_id) 모두 blocked USER_REJECTED. s5-1 CLOSED, s5-2 DUPLICATE, s5-4·s5-5 통과로 변경 전과 같음
  - 변경 전(main 6b08367 사본)·후의 `gate()` 결과 대조: S1~S5·L1 전 단계와 E01~E14 inbox(`agent.scenarios.prepare`) 109건 중 달라진 것은 s5-3의 3건뿐. 나머지 106건은 판정·다른 규칙 결과·skipped가 같음
  - 거절 단계가 있는 시나리오(S3A 3-1, L1 08a·13a·17a·23a·30a): 그 이벤트의 지원 제안이 모두 거절됐다고 가정해도 뒤 이벤트에 같은 회사 공고가 없어 새로 막히는 것 없음. E01~E14는 시나리오당 이벤트 1개
  - `tests/test_evals.py`의 GATE 표에 `"5-3": "USER_REJECTED"` 추가(다른 단계 기대값은 그대로 통과)
- 아직 안 한 것 (사용자·팀)
  - 실제 모델 회귀: `CALENDAR_SYNC=off python -m agent.scenarios E01 E10 E14 --env .env`, PR 직전 전체 `CALENDAR_SYNC=off python -m agent.scenarios --env .env`, `python -m evals run S5 -k 3 --env .env`(5-3 3회 모두 SILENT USER_REJECTED). 결과는 PR 설명 `## 회귀 결과`에 붙임
  - 팀 공통 규칙 도구 추가: 역할 분담 문서 반영과 공지(호성 님 확인)
  - 오리온SI 공고 요건 추가는 Addie Lee 님 확인
  - PR 전에 #51(CPA-77)이 `rejections.md` 행 형식을 바꾸는지 diff 확인, CPA-82 병합 뒤 rebase
- 남은 한계
  - 사유 문장은 읽지 않음. "지금은 바빠요" 같은 일시적 거절도 통과 조건에 안 걸리면 같은 회사·직무 공고 알림은 계속 침묵
  - 못 잡으면 통과(메인 LLM 판단): 거절 카드 title에 직무가 없음, 거절 행 인자가 JSON이 아님, 회사 폴더가 없음
  - `posted` 조건은 회사 폴더의 공고 파일을 봄. 다시 올라온 공고가 새 이벤트로 처음 들어온 시점에는 기존 공고 파일의 `posted`가 옛 날짜라 여전히 막힘(공고 파일이 갱신된 뒤에만 풀림)
  - 직무 비교는 기존 `same_role`(부분 문자열 포함)이라 짧은 직무명은 넓게 맞을 수 있음. `check_duplicate`와 같은 기준
