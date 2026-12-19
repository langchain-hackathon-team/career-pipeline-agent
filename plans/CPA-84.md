---
task: CPA-84
owner: Addie Lee
status: approved
---

# CPA-84 코드로 판정되는 침묵은 메인 루프 없이 끝내기 (1단계: 원문만으로 판정되는 CLOSED 사전 차단)

## Goal
- 완료 기준 (Linear 이슈 그대로):
  - 해당 침묵 이벤트가 LLM 호출 없이(또는 intake 1회만으로) 끝남
  - Silent Accuracy가 1차(80%)보다 낮아지지 않음
  - E01–E14 회귀 유지, `pytest` 통과
- 이 PR(1단계)의 범위: LLM 호출 없이 이벤트 원문·workspace만으로 판정되는 차단(`check_duplicate`의 DUPLICATE·CLOSED). 2단계(intake 결과가 있어야 하는 COOLDOWN·TIMELINE·CAPACITY·거절 기록)는 메인 에이전트 명세를 바꿔야 하므로 별도 이슈로 분리한다.
- 따르는 기준: CPA-72 D-6(같은 원문 사전 차단), CPA-40 판정 순서(중복·닫힘이 첫 규칙)
- Baseline (`runs/eval/2차-20261218/main-6시나리오/*/r1/record.json`, CPA-90·92·93 반영 후):

| 이벤트 | 판정 | 처리 | LLM | 토큰 | 시간 |
|---|---|---|---|---|---|
| 4-2 | SILENT CLOSED | agent | 11 | 137,361 | 23.4s |
| 5-1 | SILENT CLOSED | agent | 12 | 145,720 | 22.4s |
| 5-2 | SILENT DUPLICATE | gate | 0 | 0 | 0s |

  나머지 코드 판정(1-1·1-2 TIMELINE, 2-1 CAPACITY, 4-1·4-3 COOLDOWN, 5-3 거절 기록)은 모두 agent, 건당 LLM 9–13회·12–17만 토큰.

## Idea
지금 사전 차단은 두 군데에 복사돼 있다: `replay._duplicate`, `session._duplicate_gate`. 둘 다 `check_duplicate`가 막아도 `rule == "DUPLICATE"`일 때만 끝내고, 같은 함수가 돌려준 CLOSED(이미 지원·같은 공고 마감)는 메인 루프로 넘긴다. CLOSED 판정에는 intake 결과가 필요 없다(frontmatter의 company·title과 회사 폴더만 읽음).

또 replay가 `start_event` 전에 자기 `_duplicate`를 먼저 돌려서 session 쪽 차단은 재생 경로에서 실행되지 않고, `replay._duplicate`는 `GateResult.evidence`(", "로 이은 문자열)를 한 글자씩 돌아 판단 로그 evidence가 `[{"path": "i"}, {"path": "n"}, ...]`로 남는다.

## Option A — 조건만 넓히기
- 접근: 두 함수의 조건을 `rule in ("DUPLICATE", "CLOSED")`로 바꾼다. evidence 버그는 replay 쪽만 따로 고친다.
- 예상 효과: 4-2·5-1 LLM 11–12회 → 0회.
- 실질 이점: 판단 정확성(결과 고정), 비용·지연.
- 비용·리스크: 같은 판정이 두 곳에 계속 복사돼 있음. 2단계에서 다시 두 곳을 고쳐야 함.

## Option B — session 한 곳으로 합치고 CLOSED 추가
- 접근: 사전 차단은 `session._start`의 `_pregate` 하나만 둔다(DUPLICATE·CLOSED). 결과에 `by: "gate"`를 싣고, replay는 그 결과를 받아 보관만 한다(DUPLICATE는 `processed=True`, CLOSED는 에이전트 경로와 같은 보관). `replay._duplicate` 삭제 → evidence 버그도 같이 사라짐. CLOSED는 에이전트 경로처럼 `seen.jsonl`에 원문 해시를 남긴다.
- 예상 효과: A와 같음 + 재생·화면 경로 판정이 한 함수에서 나옴.
- 실질 이점: 통제·추적(판단 로그 evidence가 올바른 경로), 2단계가 붙을 자리가 한 곳.
- 비용·리스크: replay 결과 dict 모양이 바뀌지 않게 해야 함(`archived`·`usage`·`updated`).

## Option C — gate() 전체를 frontmatter만으로 미리 돌리기
- 접근: intake 없이 frontmatter company로 slug를 찾아 `gate()`를 통째로 부르고, 막히면 끝낸다.
- 예상 효과: 메일의 COOLDOWN 등도 0회.
- 비용·리스크: 새 공고는 deadline·process_weeks가 비어 기본 전형 기간으로 계산된다. 원문 전형 기간이 더 짧으면 통과할 공고를 침묵시키고(놓친 기회), COOLDOWN은 CPA-79의 DEFER(재검토)를 못 보고 SILENT로 끝낸다. 판정이 에이전트 경로와 달라진다.

## Recommendation
B. A와 같은 효과에 중복과 버그를 함께 없애고, 2단계가 붙을 자리를 하나로 만든다. C는 판정을 바꾸므로 제외.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (조건만 / 한 곳으로 합침 / facts 없이 gate 전체)
- [x] 정답이 하나인 판정은 코드가 한다 (CLOSED는 check_duplicate 결과 그대로)
- [x] 모든 판단에 근거 파일 경로가 남는다 (evidence 버그 수정으로 오히려 바로잡힘)
- [x] 외부 행동과 무관
- [x] 공통 형식 유지: Decision·판단 로그 행 형식 그대로(`by: gate`는 기존 값)
- [x] 측정: 단위 테스트(재생·세션 CLOSED 사전 차단, evidence 경로) + `pytest` + E01–E14 (CLOSED 시나리오 없음, DUPLICATE E05 유지)
- [x] 마감 안에 끝남
- [x] 더 단순한 대안(A) 검토함
리뷰: -

## Decision
B, 2026-12-19, Addie Lee. 2단계(intake 1회 → gate → 막히면 코드가 Decision)는 메인 에이전트 명세(AGENTS.md 1–2단계)를 바꾸므로 별도 이슈 CPA-110(임도유 님 담당).

## Result
- 가짜 모델로 e2e S4·S5 재생(`tests/test_evals.py`의 IDEAL): 4-2·5-1이 `by: gate` SILENT CLOSED로 끝남(에이전트 호출 0). 2차 실측 기준으로 두 건 합계 LLM 23회·283,081 토큰·45.8초 → 0. 나머지 단계 판정은 같음.
- E01–E14: 시나리오마다 inbox 이벤트에 `check_duplicate`를 돌려 확인. 막히는 것은 E05(DUPLICATE)뿐이라 판정 변화 없음. 실모델 회귀는 프롬프트를 바꾸지 않아 돌리지 않음.
- `pytest` 607 passed (작업 트리에 남은 `workspace/inbox/demo-e07.md` 없이 깨끗한 worktree에서).
- 함께 바뀐 것: `replay._duplicate` 삭제(evidence가 한 글자씩 기록되던 버그 제거), eval S4-2·S4-5 채점이 `by: gate`도 규칙 코드 검사로 인정(S5-3과 같은 방식), eval 테스트 2개의 실패 주입 단계를 4-2 → 4-1로.
- 남은 것(2단계, CPA-110): intake 결과가 있어야 하는 COOLDOWN·TIMELINE·CAPACITY·거절 기록(1-1·1-2·2-1·4-1·4-3·5-3).
