---
task: CPA-24
owner: 호성
status: approved
---

# CPA-24·25 타임라인·승인 화면 + 승인·수정·거절 버튼을 재개 코드에 연결

## Goal
- 완료 기준(Linear): 판단 목록(ACT/DEFER/SILENT, 사유, 근거 경로)과 승인·수정·거절 버튼이 보임(CPA-24). 화면에서 거절하면 외부 실행 없이 거절이 기록됨, E08 장면(CPA-25).
- 따르는 기준: CPA-43(승인 카드 구성·침묵 기록), CPA-50(세션 함수), CPA-4(판단 로그), CPA-56(캘린더 일시 오류)
- Baseline: 화면 없음(`app/README.md`만)

## Idea
`app/streamlit_app.py` 하나. 백엔드는 `app/backend.py`의 `DemoBackend`(가짜 판단)와 `LocalBackend`(`agent.session`) 두 가지를 같은 모양으로 두고 사이드바에서 고른다.

## Option A — 데모 데이터만
- 접근: 가짜 판단 목록과 버튼만
- 예상 효과: CPA-24 완료, CPA-25는 미완
- 실질 이점: 실제 유용성 30 일부
- 비용·리스크: 실제 에이전트와 다시 연결해야 함

## Option B — 데모·실제 두 백엔드, 같은 화면
- 접근: 세션 함수와 같은 반환 모양의 데모 백엔드 + 실제 세션 백엔드
- 예상 효과: 키 없이도 시연, 키가 있으면 같은 화면으로 실제 에이전트
- 실질 이점: 실제 유용성 30, 통제·추적 10(승인 없이 실행 경로 없음)
- 비용·리스크: 반나절

## Option C — 메일 감시 워커까지
- 접근: B + 실제 메일함 폴링(Gmail)
- 예상 효과: 완전한 proactive 흐름
- 실질 이점: B + 개인화 15
- 비용·리스크: CPA-63(Gmail)과 겹침, 마감 위험

## Recommendation
Option B. 메일 감시는 CPA-63이 생기면 `LocalBackend.arrive` 대신 워커가 `save_event`·`start_event`를 부르면 된다.

## Verify
- [x] 세 옵션이 다른 접근이다
- [x] 화면은 판단하지 않는다(판단은 에이전트·rules, 실행 검증은 executor)
- [x] 근거(evidence)를 침묵 기록에 보여 준다
- [x] 외부 행동은 버튼 → `resume_event`로만. 결정이 빠지면 아무것도 실행하지 않는다
- [x] 공통 형식을 바꾸지 않는다. 프롬프트 문자열 없음
- [x] 테스트(데모 백엔드, 가짜 그래프 세션, Streamlit AppTest)
리뷰: (PR 리뷰에서)

## Decision
Option B, 2026-12-17, 호성("머지 했음 화면 만들어줘", 12/16 FastAPI 대신 Streamlit 결정).

## Result
- `tests/test_app.py` 8 passed: 데모 침묵·보류는 알림 없이 침묵 기록만, 승인·수정(날짜 변경)·거절, 결정 누락 시 실행 없음, 데모 메일 InboxEvent 형식, 잘못된 JSON, 구글 링크 표시, 실제 세션 백엔드(가짜 그래프) 같은 모양, Streamlit 데모 화면 흐름
- 실제 모델로는 아직 안 돌림(키 확인 필요)
