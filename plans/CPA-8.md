---
task: CPA-8
owner: 임도유
status: approved
---

# CPA-8 이벤트 재생 + 시나리오 E01–E14 실행

## Goal
- 완료 기준(Linear): `tests/scenarios`를 기준일 2026-12-14로 재생하고, 결과가 `logs/decisions.jsonl`에 합의한 형식(CPA-4, `docs/decision-format.md`)으로 남는다. 같은 원문은 한 번만 처리한다.
- 추가(CPA-62 결정 12/16): 시작할 때 `revisit_at <= 오늘`인 DEFER를 다시 판단한다. 중복 검사만 건너뛰고, 판단 로그에 새 줄, 재검토 2번까지.
- 따르는 기준: workspace-spec "이벤트 수명" 1~5, CPA-30 executor, CPA-50 세션(PR #27), CPA-4 로그, CPA-42(쓸데없는 알림 없음)
- Baseline: `src/agent/replay.py`는 스텁. 세션(PR #27)은 실행·승인 대기·재개·판단 로그까지 하지만, 처리 끝난 이벤트를 회사 폴더로 옮기기·`seen.jsonl` 기록(수명 4단계)과 시나리오 일괄 실행은 없다. E07 실제 실행에서 합격 메일 뒤 지원 단계가 그대로 남은 것도 이 빈칸 때문.

## Idea
재생은 "이벤트 하나 처리"(handle_event)와 "시나리오 일괄 실행"(run_scenarios) 두 층. 승인은 사람 대신 정해진 결정(시나리오의 `approval.user`)으로 넣는다.

## Option A — 세션(PR #27) 위의 얇은 재생 층
- 접근: `handle_event`가 `session.start_event` → 승인 대기면 `decide(approvals)` 콜백으로 결정 → `session.resume_event`를 끝날 때까지. 끝나면 후처리(이벤트를 `companies/<slug>/jobs|mail/`로 옮기고 `source_hash`, `seen.jsonl` 한 줄). `revisit_due(today)`가 재검토 대상을 찾아 같은 흐름으로 다시 판단. `scripts/run_scenarios.py`: 기본 workspace를 임시 폴더로 복사 → overlay 덮기 → inbox 넣기 → 재생 → `runs/<시각>/E0x/`에 decisions·초안·outbox·요약, 기대값(decision·rule·승인 요청)과 나란히 표로
- 예상 효과: 화면·재생이 같은 실행 경로(같은 로그, 같은 executor, 같은 pending)라 회귀 결과가 데모 동작과 같다
- 실질 이점: 작업 완수 20(회귀 14개 한 번에), 통제·추적 10(승인 없는 실행 경로 없음)
- 비용·리스크: PR #27 위에 쌓아야 함(#27 먼저 병합). 시나리오 데이터는 PR #13

## Option B — 재생이 invoke·Command 루프를 직접
- 접근: 세션을 쓰지 않고 `build_agent`로 invoke → `__interrupt__`면 `Command(resume=...)` → 로그를 직접 기록
- 예상 효과: 다른 PR을 기다리지 않음
- 실질 이점: A와 같은 결과를 더 일찍
- 비용·리스크: 로그·pending·executor 호출이 세션과 두 벌이 되어 어긋남(형식·재검증 누락 위험). 나중에 합쳐야 함

## Option C — 코드 규칙 먼저, 에이전트는 남은 것만
- 접근: 재생이 규칙 도구 4개를 먼저 돌려 막히면 `by: gate`로 바로 기록, 통과한 이벤트만 에이전트에 넣음
- 예상 효과: SILENT 시나리오(E02·E04·E05·E10)는 모델 호출 0 → 비용·시간 감소
- 실질 이점: 비용
- 비용·리스크: gatekeeper 서브에이전트(민기님)와 판정이 두 곳. 데모에서 Deep Agents가 침묵을 판단하는 장면이 사라짐

## Recommendation
Option A. 데모(화면)와 회귀가 같은 경로여야 평가 숫자(CPA-15)가 의미 있다. #27은 테스트가 다 통과한 상태라 쌓아도 위험이 작다. 비용은 `SUBAGENT_MODEL`로 회귀 때 낮춘다.

## Scope (A)
- `src/agent/replay.py`: `handle_event(event_id, today, *, workspace, decide, agent_factory)`, `archive_event`(수명 4단계), `revisit_due`·재검토 실행(CPA-62)
- 재검토 표시: 재검토 실행 때만 이벤트를 `inbox/`에 그대로 두고 `seen.jsonl`에 아직 기록하지 않는다 → DEFER는 옮기지 않고 해시도 남기지 않으므로 `check_duplicate`에 걸리지 않는다. 재검토 횟수는 판단 로그의 같은 event DEFER 줄 수로 센다(2번까지). inbox 일괄 처리 때 DEFER 기록이 있는 이벤트는 `revisit_at`이 될 때까지 건너뛴다(같은 알림 반복 방지)
- `scripts/run_scenarios.py` + `runs/`는 git 제외
- 지원 단계 갱신(합격 메일 → interview1)은 판단이 들어가므로 이번 범위 밖, 기록만(후속)
- 채점(정답 비교의 정식 점수)은 CPA-14(Addie님). 여기서는 나란히 보여 주기만

## Verify
- [x] 세 옵션이 다른 접근이다
- [x] 가짜 모델로: ACT→승인→executed, reject→거절 기록, DEFER→옮기지 않음, 같은 원문 두 번→두 번째 DUPLICATE(해시), 재검토 2번 상한
- [x] 실제 모델로 E01–E14 한 번

## Result
- `src/agent/replay.py`(handle_event·archive_event·revisit_due·pending_events·replay_inbox·CLI), `src/agent/scenarios.py`(시나리오 일괄 실행·비교표), 테스트 8개. 238 passed, #13·#24·#25·#26과 합친 상태 280 passed
- 실제 모델(Sonnet 5.5, 2026-12-16, main+#13·#24·#25·#26·#27 합친 상태): 14개 약 13분. **decision 13/14, rule 13/14, 승인 요청 10/14, 실행 12/14**
  - E01·E03: 새 공고에 `submit_application`까지 제안 → executor가 "공고 경로는 /companies/<slug>/jobs/ 형식" 재검증으로 거부(승인 없는 제출 없음 확인). 기대는 마감 일정만 → 메인 지시문 조정(CPA-9)
  - E13: 확정 전 면접인데 `add_calendar_event`까지 제안·실행 → 조율 중이면 일정 등록 안 함 지시 필요(CPA-9)
  - E14: 기대 SILENT·USER_REJECTED, 실제 ACT(일정만). 회신은 거절 기록을 지켜 다시 제안하지 않았지만, 거절 기록(overlay)에는 send_reply만 있어 일정 제안은 막히지 않음 → 정답지·데이터와 지시문 중 어디를 맞출지 호성님과 결정
- 후속: 공고 jobs/ 기록 만들기, 지원 단계 갱신, 재검토 표시 필드(CPA-4)

## Decision
Option A (세션 PR #27 위에 쌓기). 2026-12-16, 임도유 선택. #27 먼저 병합
