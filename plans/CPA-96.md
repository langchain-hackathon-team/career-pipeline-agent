---
task: CPA-96
owner: 임도유
status: approved
---

# CPA-96 서브에이전트 구조화 출력 파싱 실패 시 1회 재시도

## Goal
- 완료 기준 (Linear): 서브에이전트 구조화 출력 파싱이 실패하면 그 서브에이전트만 1회 재시도, 그래도 실패하면 지금처럼 DEFER(CPA-58), 판단 로그에 "구조화 출력 재시도 1회" 기록, 가짜 모델 테스트(첫 응답 잘린 JSON → 두 번째 정상) 통과, `pytest` 통과, E01–E14 회귀 유지
- 따르는 기준: CPA-58 실패 처리 정책, CPA-42 작업 완수·판정 정확도
- Baseline: e2e 2차 S3A 3-3에서 strategist `StrategyReport`가 잘린 JSON → `StructuredOutputValidationError` → 이벤트 전체 fallback DEFER(기대 SILENT · USER_REJECTED), S3-5 0점 (`eval/results/2026-12-18-e2e-2차.md` 4절 P0-2). 같은 단계를 다시 실행하니 정상.

## Idea
- 오류 위치: langchain `create_agent`의 모델 노드 안쪽 `_execute_model_sync/async` → `_handle_model_output`가 `ProviderStrategy` 파싱에 실패하면 `StructuredOutputValidationError`를 던진다. 이 부분은 `wrap_model_call` 미들웨어가 감싸는 handler 안이라, 미들웨어에서 잡고 handler를 한 번 더 부르면 그 서브에이전트의 그 모델 호출만 다시 한다(메인 루프·도구 실행은 다시 하지 않는다).
- 구조화 출력을 쓰는 서브에이전트: intake(EventFacts), jd-analyst(FitReport), strategist(StrategyReport), writer(DraftReport). gatekeeper는 구조화 출력이 아니라 대상 아님.

## Option A — 서브에이전트 미들웨어 1회 재시도 + Decision.summary에 기록 (공통 형식 그대로)
- 접근: `src/agent/subagents/hooks.py`에 `StructuredOutputRetry` 미들웨어(`wrap_model_call`·`awrap_model_call`). `StructuredOutputValidationError`만 잡아 1회 재호출, 두 번째 실패는 그대로 던져 기존 fallback DEFER로. 재시도 사실은 이벤트 단위 `ContextVar` 목록에 쌓고, `session._log_decision`이 `summary` 끝에 "(구조화 출력 재시도 1회: strategist)"를 붙인다. 4개 서브에이전트 middleware 목록 맨 앞에 추가.
- 예상 효과: 한 번의 잘린 JSON으로 생기는 fallback DEFER 0건(두 번 연속 실패만 남음). S3-5 0점 → 2점(재시도 성공 시).
- 실질 이점: 판단 정확성 25, 작업 완수 20(데모 중 한 번의 모델 출력 오류로 판정이 틀어지지 않음), 통제·추적 10(재시도가 로그에 남음)
- 비용·리스크: 반나절. 재시도 때만 모델 호출 1회 추가. 판단 로그 줄 형식은 그대로(summary는 자유 텍스트). session.py는 호성님 파일이라 PR에서 알림.

## Option B — A + 판단 로그에 새 필드 `retries`
- 접근: A와 같은 재시도. 기록은 판단 로그 줄에 선택 필드 `retries: [{"agent": "strategist", "kind": "structured_output"}]`를 추가(기본 없음, 기존 줄과 호환). docs/decision-format.md·wsformat 스키마·화면 표시까지 고친다.
- 예상 효과: A와 같고, 평가·화면에서 재시도 횟수를 기계적으로 셀 수 있음.
- 실질 이점: A + 통제·추적(집계 가능)
- 비용·리스크: 1일. 판단 로그 공통 형식 변경이라 팀 합의 필요, 마감 직전 형식 변경 위험.

## Option C — 구조화 출력을 ToolStrategy(handle_errors)로 바꿈
- 접근: langchain `ToolStrategy(schema, handle_errors=True)`로 바꿔, 파싱 실패 시 오류 메시지를 모델에 돌려주고 다시 쓰게 한다.
- 예상 효과: 재시도는 langchain이 처리.
- 실질 이점: 코드가 가장 적음.
- 비용·리스크: Opus·Sonnet 5.5는 ToolStrategy의 강제 tool_choice를 400으로 거부한다(CPA-45에서 확인, `subagents/common.py::structured` 주석). 쓸 수 없음 — 검토만.

## Recommendation
Option A. 공통 형식을 바꾸지 않고, 오류가 나는 바로 그 모델 호출만 다시 해서 이슈 범위("그 서브에이전트만 1회")와 정확히 맞는다. 결과 문서 5절 4번 권장안과 같다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (기록 위치 / langchain 내장 오류 처리)
- [x] 정답이 하나인 판정은 코드가 하고, 에이전트는 맥락 판단만 한다 (변화 없음)
- [x] 모든 판단에 근거 파일 경로가 남는다 (변화 없음)
- [x] 외부 행동은 승인 없이 실행되지 않는다 (재시도는 모델 호출만, 도구 재실행 없음)
- [x] 공통 형식을 깨지 않는다 (A: summary 텍스트만. B는 판단 로그 필드 추가)
- [x] 측정: 가짜 모델 단위 테스트 + E01–E14 회귀 1회
- [x] 마감 안에 끝난다 (반나절)
- [x] 더 단순한 대안 검토: C(ToolStrategy)는 모델이 거부해서 불가
리뷰: 임도유 확인 (Option A 선택)

## Decision
Option A (서브에이전트 미들웨어 1회 재시도 + summary 기록). 2026-12-18, 임도유 선택. 결과 문서 5절 4번 권장안과 같음 — PR에서 팀 확인.

## Result
- 구현: `subagents/hooks.py`(`StructuredOutputRetry`, `track_retries`), intake·jd-analyst·strategist·writer 미들웨어 맨 앞에 등록, `session.py`(start·resume 재시도 수집 → `_log_decision`이 summary 끝에 "(구조화 출력 재시도 <이름> N회)").
- 테스트: `tests/test_structured_retry.py` 6개 (실제 `ProviderStrategy` + 가짜 모델: 잘린 JSON → 정상 = 2회 호출·재시도 1회 기록 / 두 번 잘림 = 오류 그대로 / 미들웨어 없으면 실패 / 정상은 재시도 없음 / 4개 서브에이전트 등록 / summary 문구·새 필드 없음). `pytest` 569 passed, 1 skipped.
- 회귀: E01–E14 1회 14/14 (decision·rule·requests·executed), prompt_version 1683fbf0, 캘린더·Gmail 끔. 이번 실행에서는 재시도가 일어나지 않음(드문 오류라 회귀로는 재현되지 않고, 가짜 모델 테스트로 확인).
