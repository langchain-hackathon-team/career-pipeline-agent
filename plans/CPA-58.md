---
task: CPA-58
owner: Addie Lee
status: approved
---

# CPA-58 실패 시 재시도 정책 (UX)

## Goal
- 완료 기준 (Linear 이슈 그대로): 워커 실행 실패 시 재시도 정책 (CPA-57 명세서 "11. 미정 사항" 2번)
- 따르는 기준: CPA-72 D-1(실패한 이벤트는 DEFER로 남기고 다음날 다시 봄), CPA-62(DEFER 재검토 MAX_REVISITS=2)
- Baseline (12/18 origin/main af1cd0b):
  - 모델 호출: `ChatAnthropic.max_retries=2`(SDK 기본, 429·5xx·연결 오류에 backoff 재시도)가 이미 있다
  - 재생(`replay.handle_event`): 어떤 오류든 DEFER(INSUFFICIENT_EVIDENCE) + revisit_at=다음날. 오류 종류를 구분하지 않는다
  - 인증 실패(401)·잘못된 요청(400)처럼 다시 해도 안 되는 오류도 다음날·그다음날 다시 돌려 2번 더 실패한다
  - 재검토 상한(첫 판단 + 2번)을 다 쓴 DEFER는 inbox에 남은 채 어디에도 보이지 않는다
  - 화면: 판단 기록이 없는 메일만 "🔁 다시 판단" 버튼에 보인다
  - 외부 행동(executor): 구글 캘린더 일시 오류면 승인 대기를 유지하고, 같은 승인을 다시 실행해도 outbox key로 한 번만 실행된다 → 이번 범위 밖

## Idea
판단 단계(모델 호출)의 실패만 다룬다. 정책:

| 실패 | 그 자리 | 그 뒤 |
| --- | --- | --- |
| 일시 오류(429·5xx·타임아웃·연결) | SDK가 2번 재시도 (지금 그대로) | 그래도 실패하면 DEFER, 다음날 다시 봄 (지금 그대로) |
| Decision 없음 | 없음 | DEFER, 다음날 다시 봄 (지금 그대로) |
| 전역 원인이 많은 오류(HTTP 400·401·403·404: 지출 한도·설정 불일치·키·권한·모델 이름) | SDK가 재시도하지 않음 | DEFER, 다음날 다시 봄 (지금 그대로. 고치면 저절로 풀림) |
| 영구 오류(모델 API HTTP 413) | 재시도 안 함 | **DEFER + `needs_human: true`, 재검토 안 함 → "확인 필요"** |
| 재검토 상한 소진 | - | **"확인 필요"** |

- `src/agent/replay.py`: `_permanent(e)`(`anthropic.APIStatusError`의 status, 감싼 예외까지), `_fallback_defer(needs_human=)`, `revisit_due`가 `needs_human` 줄은 건너뜀, `needs_attention(workspace)`(확인 필요 목록), CLI가 목록을 출력
- `src/rules/schemas.py` `DecisionLog.needs_human: bool = False`, `docs/decision-format.md` 표에 한 줄 (판단 로그 형식 변경 → 팀 공지)
- `app/backend.py` `undecided()`에 확인 필요 이벤트를 더해 기존 "🔁 다시 판단" 버튼에 보이게 함. 버튼 도움말 문구 보강

## Option A — 문서화만
- 접근: 위 표의 "지금 그대로" 동작을 명세서 11-2의 답으로 적는다
- 예상 효과: 코드 변화 없음
- 실질 이점: 통제·추적 10 (정책이 문서로 남음)
- 비용·리스크: 30분. 영구 오류 반복 실행, 상한 소진 이벤트 유실은 그대로

## Option B — 오류 분리 + 확인 필요 표시 (선택)
- 접근: Idea 그대로. 그 자리 재시도는 SDK 기본값을 쓰고 새로 만들지 않는다
- 예상 효과: 영구 오류 이벤트의 헛된 재실행 2번 → 0번. 상한 소진·영구 오류 이벤트가 화면·CLI에 보임(0 → 전부)
- 실질 이점: 실제 유용성 30(조용히 묻히는 메일 없음), 통제·추적 10
- 비용·리스크: 반나절. 판단 로그 필드 하나 추가(기본값 false라 기존 줄은 그대로 읽힘)

## Option C — B + 백그라운드 워커·재검토 스케줄러
- 접근: 미정 사항 1번(스레드/프로세스)·3번(revisit_at 스케줄러)까지 함께 정하고 만든다
- 예상 효과: 재검토가 사람이 재생을 돌리지 않아도 자동으로 됨
- 실질 이점: 작업 완수 20
- 비용·리스크: 1~2일. session.py·app/은 호성님 코드라 합의 필요. 마감(12/21) 리스크

## Recommendation
Option B. 일시 오류 재시도는 SDK가 이미 하므로 `ModelRetryMiddleware`를 더 붙이지 않는다(재시도가 겹쳐 지연만 늘어남).

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (문서화 / 오류 분리·표시 / 실행 구조 변경)
- [x] 정답이 하나인 판정(오류 종류, 상한 소진)은 코드가 한다
- [x] 모든 판단에 근거 파일 경로가 남는다 (실패 DEFER는 지금처럼 summary에 오류를 남김)
- [x] 외부 행동은 승인 없이 실행되지 않는다 (executor는 건드리지 않음)
- [x] 공통 형식: `DecisionLog`에 `needs_human`(기본 false) 추가. 기존 줄·Decision 형식은 그대로. 문서와 PR에 적고 팀에 알림
- [x] 측정: `tests/test_replay.py`에 영구 오류·상한 소진 단위 테스트, `pytest` 전체. 모델 행동은 바뀌지 않아 E01–E12 실제 모델 회귀는 생략
- [x] 마감 안에 끝난다 (반나절)
- [x] 더 단순한 대안 검토: 재시도 middleware 추가 → SDK와 중복이라 뺌. 새 Rule 코드 추가 → Decision 형식을 깨므로 로그 필드로 대신함
리뷰: Plan 서브에이전트 (12/18)
- 401·403은 전역 오류라 이벤트별로 막으면 키를 고쳐도 inbox 전체가 굳음 → 반영: 영구 오류에서 뺌
- 도유님 PR 리뷰(12/18): 400도 지출 한도·설정 불일치(thinking·tool_choice) 같은 전역 원인이 많아 같은 문제 → 반영: 영구 오류는 413만. 이벤트 탓 400(입력이 너무 김)은 재검토 상한을 다 쓴 뒤 "확인 필요"로 들어감. 메시지 문구로 400을 좁히는 안은 문구가 바뀌면 깨져서 택하지 않음
- `status_code`만 보면 구글 캘린더 HttpError도 잡힘 → 반영: `anthropic.APIStatusError`로 좁히고 `__cause__`·`__context__`까지 봄
- 앱 경로(`start_event`)는 실패해도 needs_human 줄을 남기지 않음 → 그대로: 앱은 예외를 화면에 띄우고 판단 기록이 없어 이미 "다시 판단"에 보임
- 상한 소진 뒤 앱에서 다시 판단해 또 DEFER면 버튼이 계속 남음 → 그대로: 사람이 계속 봐야 하는 상태가 맞음. 보관·무시 버튼은 필요해지면 추가
- 로그 형식 호환(기본값 false, 마지막 줄만 봄) → 확인, 테스트로 고정

## Decision
Option B, 2026-12-18, Addie Lee 선택. replay.py는 도유님(CPA-72), app/은 호성님 코드라 PR 리뷰 요청

## Result
2026-12-18, Option B 구현.

- `src/agent/replay.py`: `PERMANENT_STATUS={413}`, `_permanent`, `_fallback_defer(needs_human=)`(revisit_at null), `revisit_due`가 마지막 줄이 needs_human이면 건너뜀, `needs_attention()`(마지막이 DEFER이고 needs_human이거나 DEFER가 MAX_REVISITS보다 많음), CLI 끝에 "확인 필요" 목록 출력
- `src/rules/schemas.py`·`docs/decision-format.md`: `DecisionLog.needs_human`(기본 false). **판단 로그 형식 변경 → 팀 공지 필요**
- `app/backend.py` `undecided()`가 확인 필요 이벤트도 돌려줘 기존 "🔁 다시 판단" 버튼에 보임(승인 대기 중인 것은 뺌). 버튼 도움말 문구 보강
- 일시 오류 재시도는 SDK 기본(`ChatAnthropic.max_retries=2`)을 그대로 씀. `ModelRetryMiddleware`는 중복이라 붙이지 않음
- 테스트: replay 3개(413 → 확인 필요·CLI 출력 / 400·401·529 → 다음날 재검토 / 상한 소진 → 확인 필요, 새 판단 줄로 해제), app 1개. `pytest` 431 passed
- E01–E12 실제 모델 회귀: 프롬프트·모델 행동을 바꾸지 않아 생략
- 남은 것: 명세서 11-1(워커 스레드/프로세스)·11-3(재검토 스케줄러)는 이번 범위 밖
