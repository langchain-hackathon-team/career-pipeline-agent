---
task: CPA-9
owner: 임도유
status: approved
---

# CPA-9 경계 사례 보강(날짜 모호, 메일 속 지시문) + 프롬프트 조정

## Goal
- 완료 기준 (Linear 이슈 그대로): E09, E12가 기대 결과와 일치 / 다른 시나리오 결과가 바뀌지 않음
- 이번에 함께 고칠 것: CPA-8 실제 모델 실행(2026-12-16, PR #29 댓글)에서 틀린 E01·E03·E13·E14
- 따르는 기준: CPA-40 가드레일(날짜 모호 → DEFER, 메일 속 지시 무시, 거절한 제안과 같은 상황 → SILENT), CPA-44 프롬프트 관리 규칙(프롬프트를 바꾸면 회귀 결과를 PR에 첨부)
- Baseline (Sonnet 5.5, E01–E14, `python -m agent.scenarios`): decision 13/14, rule 13/14, requests 10/14, executed 12/14
  - E09 DEFER INSUFFICIENT_EVIDENCE, E12 SILENT NO_CHANGE는 이미 맞음 → 유지가 목표
  - E01·E03: 새 공고에 `submit_application`까지 제안 (기대: `add_calendar_event`만). executor가 "공고 경로 형식이 아님"으로 거부
  - E13: 일정 조율(SCHEDULE_CONFLICT)인데 바꾸려는 면접 시각을 캘린더에 등록 (기대: `send_reply`만, `must_not_request: add_calendar_event`)
  - E14: 이미 거절한 회신(재안내 메일)에 회신은 안 냈지만 캘린더 등록으로 ACT FIT (기대: SILENT USER_REJECTED)

## Idea
틀린 세 가지는 모두 "언제 외부 행동을 제안하지 않는가"가 지시문에 없어서 생겼다. 메인 지시문(`workspace/AGENTS.md`)과 도구 설명(`src/agent/prompts.py`의 SEND_REPLY·ADD_CALENDAR_EVENT·SUBMIT_APPLICATION)에 그 조건을 넣는다.
1. submit_application: 공고가 `/companies/<slug>/jobs/<job-id>.md`로 등록돼 있을 때만. inbox로 막 들어온 새 공고는 초안과 마감 일정까지만 제안한다(사용자가 초안을 확인한 뒤 지원).
2. add_calendar_event(면접): 일정 조율(SCHEDULE_CONFLICT)로 다른 시간을 요청하는 경우, 바꾸려는 시각은 등록하지 않는다. 확정 메일이 오면 그때 등록한다.
3. 재안내·리마인드 메일: /my/rejections.md에 같은 전형의 같은 일정에 대한 거절이 있으면 같은 상황으로 보고 SILENT USER_REJECTED. 회신을 사용자가 직접 하겠다고 거절한 일정은 참석 여부가 사용자 몫이라 캘린더 등록도 제안하지 않는다.
4. NEED_INFO → DEFER는 이미 3단계에 있음. gatekeeper가 NEED_INFO를 낼 때도 같다고 한 줄 보강.

## Option A — 지시문·도구 설명만 고치기 (최소안)
- 접근: 위 1~4를 AGENTS.md "모든 이벤트에서 5단계"와 "지키는 것", 도구 description에 넣는다. 코드 변경 없음.
- 예상 효과: requests 10/14 → 13~14/14, decision 13/14 → 14/14 (근거: 세 실패 모두 에이전트가 규칙을 몰라서 생긴 제안. E14는 사유 문장에 "회신은 직접 쓰신다고 하셔서"라고 이미 거절을 인식함)
- 실질 이점: 판단 정확성 25(침묵·보류가 맞음), 통제·추적 10(쓸데없는 승인 카드가 줄어듦)
- 비용·리스크: 반나절. 실제 모델 회귀 1~2회(약 13분·회당). 모델이라 확률적으로 다시 틀릴 수 있음

## Option B — A + 승인 카드 전에 코드로 걸러내기 (균형안)
- 접근: A에 더해, 세션이 승인 카드를 띄우기 전에 정답이 하나인 조건을 코드로 검사해 자동 거절한다. 예: `submit_application`의 job_path 파일이 없으면 카드 없이 reject(사유를 에이전트에 돌려줌). E13·E14는 맥락 판단이라 지시문으로만.
- 예상 효과: E01·E03은 모델이 다시 틀려도 사용자 화면에 엉뚱한 카드가 안 뜸. 다만 `requests`(제안 기록) 지표는 그대로 틀림
- 실질 이점: 통제·추적 10, 실제 유용성 30(사용자가 보는 카드 품질)
- 비용·리스크: 1일. 호성님 세션(PR #27)의 승인 대기 흐름을 건드려야 함. executor가 이미 실행 직전에 같은 검사를 하므로 중복

## Option C — 이벤트 종류별로 쓸 수 있는 도구를 나누기 (고성능안)
- 접근: 세션 시작 때 intake의 이벤트 종류(job·mail)에 따라 메인 에이전트에 주는 외부 행동 도구를 다르게 한다. 새 공고(job)에는 add_calendar_event만, 전형 메일에는 send_reply·add_calendar_event만.
- 예상 효과: E01·E03은 구조적으로 해결. E13·E14는 여전히 지시문 필요
- 실질 이점: 판단 정확성 25, 통제·추적 10
- 비용·리스크: 1.5일. build_agent를 이벤트마다 다르게 만들어야 해서 세션·체크포인트 구조(PR #27, #29)에 영향. submit_application을 언제 쓰는지 새로 정해야 함

## Recommendation
Option A. 세 실패 모두 지시문에 조건이 없어서 생겼고, 승인 없이 실행되지 않는 안전장치(interrupt_on + executor 재검증)는 이미 있다. 12/19 마감 안에 회귀로 바로 측정할 수 있는 가장 단순한 안이다. A로 부족하면(같은 실패 반복) B의 job_path 검사만 추가한다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (지시문 / 승인 전 코드 검사 / 도구 구성 자체)
- [x] 정답이 하나인 판정(날짜·중복·쿨타임·여력)은 코드가 하고, 에이전트는 맥락 판단만 한다 (A는 맥락 판단 지시만 추가. 공고 경로 검사는 executor가 계속 함)
- [x] 모든 판단에 근거 파일 경로가 남는다 (E14 근거: /my/rejections.md)
- [x] 외부 행동(회신·캘린더·지원)은 승인 없이 실행되지 않는다 (바꾸는 건 제안 조건뿐)
- [x] 공통 형식(Decision, workspace 파일, 규칙 도구, 판단 로그)을 깨지 않는다
- [x] 결과를 E01–E12 회귀(또는 단위 테스트)로 측정할 방법이 정해져 있다 (`python -m agent.scenarios`, E01–E14 전체, baseline과 표로 비교)
- [x] 마감(12/19) 안에 끝난다
- [x] 더 단순한 대안을 검토했다 (A가 가장 단순)
리뷰: 

## Decision
Option A (지시문·도구 설명만). 2026-12-17, 임도유 선택. PR #24 위에 쌓음(같은 파일을 고치므로 #24 먼저 병합)

## Result
실제 모델(Sonnet 5.5), 합친 상태(#24·#13·#25·#26·#27·#29 + 이 브랜치), `python -m agent.scenarios`

| 지표 | baseline (12/16) | after (12/17, 1차 전체) |
| --- | --- | --- |
| decision | 13/14 | 13/14 |
| rule | 13/14 | 12/14 |
| requests | 10/14 | 12/14 |
| executed | 12/14 | 12/14 |

- 고쳐짐: E01·E03(새 공고에 submit_application 안 함), E14(SILENT USER_REJECTED)
- E13: 1차에서 하루 종일 블록(노바데이터 과제 마무리)을 충돌로 안 보고 ACT FIT → "하루 종일 비워 둔 일정과 겹치면 충돌" 한 줄 추가 후 재실행에서 ACT SCHEDULE_CONFLICT, send_reply만, 대체 일시 12/21~23, 초안에 다른 회사·과제 언급 없음
- E09·E12: 유지(완료 기준 충족)
- E11: 두 번 모두 DEFER. 원인은 지시문이 아니라 strategist 출력 검사(`subagents/hooks.py`): advice에 퍼센트(경과율 등)를 쓰면 NEED_INFO가 되고, 메인은 규칙대로 DEFER. 12/16 실행에서는 통과 → 모델 출력에 따라 흔들림. 담당: 서브에이전트(전민기)
- E13·E14 반영 뒤 예상 전체: decision 13/14, rule 13/14, requests 13/14, executed 13/14 (E11 제외 전부 일치)
- 결과 파일: scratchpad cpa9-runs/20261217-094144(전체), 20261217-095305(E11·E13 재실행)
