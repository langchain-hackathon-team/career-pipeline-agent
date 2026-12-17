---
task: CPA-54
owner: 전민기
status: approved
---

# CPA-54 서브에이전트 도구·훅이 지정한 workspace를 읽도록 수정

## Goal
- 완료 기준:
  - `build_subagents(workspace)`가 그 workspace에 묶인 도구·훅으로 spec을 만든다. 기존 `SUBAGENTS`는 기본 workspace용으로 남긴다(호환)
  - `CPA_WORKSPACE` 없이, 임시 폴더에만 있는 이벤트로 도구·훅이 맞게 동작하는 테스트가 있다
  - 저장소 `workspace/`는 건드리지 않는다
- 따르는 기준: CPA-40 7절(침묵 규칙은 코드), CLAUDE.md 회귀 시나리오(임시 폴더 복사 후 실행)
- Baseline: 임도유 님 E07 실제 실행(12/16)에서 `run_gate`가 "파일 없음" 입력 오류 2회, gatekeeper 사실상 건너뜀. 지금 테스트가 통과하는 것은 테스트마다 `CPA_WORKSPACE`를 monkeypatch하기 때문

## Idea
기본 workspace를 읽는 곳은 도구 3개만이 아니다. 훅 3개도 같다(임도유 님 문서에 없는 부분).

| 위치 | 기본 workspace를 읽는 곳 | 영향 |
| --- | --- | --- |
| `tools.py` `gate()` | `checks.*` 4개, `read_event`, `in_progress_company` | 이벤트 못 찾음 → 입력 오류 |
| `tools.py` `schedule_check()` | `read_event`, `find_company`, `schedule.check` | 일정 충돌 계산이 저장소 캘린더 기준 |
| `tools.py` `pace_check()`·`pace_assumptions()` | `load_goal`, `load_companies`, `expected_weeks`, 스킬 표 | 목표·지원 현황이 저장소 기준 |
| `hooks.py` RecipientFromEvent | `read_event` | 수신자 고정 실패 |
| `hooks.py` ScheduleGuard | 초안 파일, 다른 회사 이름 | writer가 임시 폴더에 쓴 초안을 못 찾아 `{{SLOTS}}` 채우기·유출 검사가 안 됨 |
| `hooks.py` FitScore·`fit_weights` | 공고·이력서 원문, 가중치 표 | 원문 대조가 저장소 파일 기준 |

## Option A — workspace를 인자로 받는 생성 함수 (임도유 님 제안 + 훅)
- 접근:
  - `make_tools(workspace)`가 도구 3개를 만들어 돌려준다. 안의 모든 `checks.*`·`wsf.*`·`load_*`에 `workspace`를 넘긴다
  - 훅 3개는 `FitScore(workspace)`처럼 생성자로 받는다
  - 각 모듈 `spec(workspace=None)`, `build_subagents(workspace=None)`. `SUBAGENTS = build_subagents()`는 그대로
  - 도구 이름·인자·description은 그대로라 모델이 보는 것과 프롬프트는 바뀌지 않는다
- 예상 효과: 임시 폴더 실행에서 입력 오류 0건. 프로세스 안에서 workspace 여러 개를 동시에 써도 섞이지 않음
- 실질 이점: 판단 정확성 25 (회귀 E01–E14가 제대로 돎), 작업 완수 20
- 비용·리스크: 반나절. `spec()` 시그니처가 바뀌어 테스트 몇 개 수정. tools.py·hooks.py를 고치므로 #17(CPA-13) 위에 쌓아야 함

## Option B — 실행 시점에 backend에서 workspace 읽기
- 접근: 도구는 `ToolRuntime`, 훅은 `runtime`에서 backend 루트를 꺼낸다
- 예상 효과: spec 시그니처를 안 바꿈
- 실질 이점: A와 같음
- 비용·리스크: 하루. deepagents가 backend를 runtime에 넣어 주지 않아서 context_schema를 메인 build.py에 추가해야 함(임도유 님 파일). 내부 구조에 기대서 버전이 바뀌면 깨짐

## Option C — build_agent가 `CPA_WORKSPACE`를 설정
- 접근: 코드는 거의 그대로, 메인이 환경 변수를 바꿈
- 예상 효과: 단일 실행에서는 동작
- 실질 이점: 작음
- 비용·리스크: 1시간. 환경 변수는 프로세스 전체에 하나라 API 서버·병렬 테스트에서 서로 덮어씀(임도유 님 문서 지적). 비추천

## Recommendation
A. 명시적이고 동시 실행에 안전하다. 임도유 님이 build.py 한 줄로 바로 연결할 수 있는 모양이다. 훅까지 같이 고쳐야 E07에서 writer 초안 검사도 제대로 돈다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (생성 시 인자 / 실행 시 runtime / 환경 변수)
- [x] 정답이 하나인 판정은 코드: 변경 없음, 읽는 폴더만 바로잡음
- [x] 근거 경로: 그대로 workspace 기준 상대 경로
- [x] 외부 행동: 해당 없음
- [x] 공통 형식: 바꾸지 않음. `spec()`·`build_subagents()` 인자는 기본값이 있어 기존 호출 호환
- [x] 측정: 새 테스트. `CPA_WORKSPACE`를 지운 상태에서 임시 폴더에만 있는 `inbox/e99.md`로 다음을 확인
  - run_gate·check_schedule·compute_pace_tool에 입력 오류가 없다
  - FitScore·ScheduleGuard·RecipientFromEvent가 임시 폴더 파일을 읽는다
  - 저장소 workspace에 파일이 생기지 않는다
  - 기존 174개도 통과한다
- [x] 마감: 12/17 안 (반나절)
- [x] 더 단순한 대안(C) 검토함
리뷰: 임도유 님 문서(12/16)의 진단·제안을 따름. 훅 범위는 이 plan에서 추가

## Decision
A (사용자 2026-12-16 19:58, "이슈 생성 후 검토하고 바로 구현", 추천안). #17(CPA-13) 위에 쌓음.

## Result
- `tools.py`: `make_tools(workspace)`가 run_gate·check_schedule·compute_pace_tool을 만든다. gate·schedule_check·pace_check와 내부 헬퍼가 모든 `checks.*`·`schedule.check`·`load_*`·스킬 표 읽기에 workspace를 넘긴다. 모듈 전역 도구 3개는 기본 workspace용으로 남김(호환)
- `hooks.py`: RecipientFromEvent·ScheduleGuard·FitScore가 생성자로 workspace를 받는다(초안 파일, 다른 회사 이름, 대체 일시 검증, 공고·이력서, 가중치 표)
- 각 모듈 `spec(workspace=None, tools=None)`, `build_subagents(workspace=None)`. 도구 이름·인자·설명은 그대로
- `docs/subagents-spec.md`: 메인 연결은 `build_subagents(workspace)`, 환경 변수 대신 인자 권장
- 측정: 새 `tests/test_workspace_binding.py` 6개(환경 변수 없이 임시 폴더 전용 이벤트·초안·공고·goal). 전체 174 → 180 passed
  - 변이 검사: build_subagents가 workspace를 넘기지 않게 되돌리면 훅 테스트 2개 실패. 도구 테스트 3개는 workspace 없는 도구가 입력 오류·다른 값을 내는 것을 직접 비교
- `build.py`: subagents를 생략하면 `build_subagents(workspace)`로 만든다(사용자 요청으로 이 PR에 포함). 테스트 `test_build_agent_passes_workspace_to_subagents`: build_agent(workspace=임시 폴더)의 gatekeeper run_gate가 임시 폴더 이벤트를 읽는다. 되돌리면 실패. main 기준 전체 206 passed
- 남은 것: E07 임시 폴더 실제 모델 재실행(임도유 님)
