---
task: CPA-74
owner: 전민기
status: approved
---

# CPA-74 intake가 범위 전형 기간("3~4주")을 null로 두는 문제: 상한으로 읽기

## Goal
- 완료 기준: 원문 "3~4주" → process_weeks 4, "7~8주" → 8. S1 1-3(12/23 마감, 3~4주) ACT FIT, 1-1 예상 종료일 2027-02-22
- Baseline (main 0d59546)
  - reports.EventFacts.process_weeks 설명 "원문에 적힌 전체 전형 기간(주). 없으면 null". INTAKE_PROMPT에 전형 기간 줄 없음
  - intake 기록: `process_weeks=null(원문: 서류 마감 후 3~4주)` → gate·pace가 표 기본값 6주 → S1 1-3 SILENT TIMELINE(틀림), S1-3~6 0점
  - 평가 README 가정 2번: "전형 기간 범위는 상한으로 판단"

## 범위
- 서브에이전트: src/agent/subagents/reports.py(EventFacts 설명), src/agent/prompts.py(INTAKE_PROMPT), tests

## Option A — 설명·지시문 (추천)
- EventFacts.process_weeks: "원문에 적힌 전체 전형 기간(주). '3~4주'처럼 범위면 큰 값(4). '약 한 달'은 4. 없으면 null"
- INTAKE_PROMPT 순서 5: "전형 기간(주)이 있으면 process_weeks에. 범위면 큰 값, 개월이면 4주×개월. 근거 문장을 evidence에"
- 테스트: 스키마 설명·프롬프트에 규칙 문구가 있는지(가짜 모델 테스트는 LLM 행동을 검증하지 못함)
- 결과: 임도유 님 제안과 같음. 타입·다른 코드 변화 없음
- 비용: 30분

## Option B — A + 코드 안전장치
- intake 훅: process_weeks가 null인데 원문에 `N~M주`·`N-M주`가 있으면 M으로 채우고 evidence에 적음
- 결과: 모델이 지시를 안 따라도 확실. 원문 정규식 파싱이라 "LLM 중심, 최소 규칙 코드" 방향과는 거리가 있음
- 비용: 1~2시간

## Option C — 도구가 범위를 받게
- process_weeks를 `int | str`로 바꾸고 규칙 도구가 상한 처리
- 결과: 타입 변경이 gate·pace·check_timeline(호성 님 코드)까지 번짐. 마감 전 위험 큼

## Recommendation
A. 마감 전 가장 작고, 팀이 정한 가정(상한)을 그대로 지시로 준다. 실제 실행에서 그래도 null이 나오면 B를 추가한다.

## Verify
- 단위: 문구 테스트, 전체 pytest
- 실제 모델(사용자): `python -m evals run S1 -k 1 --local --no-judge --env .env` → 1-3 ACT FIT, 1-1 종료일 2027-02-22. E01–E14 회귀
- 리스크: 모델이 범위를 작은 값으로 읽을 수 있음 → 실제 실행으로 확인, 실패하면 B

## Decision
A (사용자 선택, 2026-12-18 14:35 KST)

## Result
- 기준 main 0d59546. 415 passed (+1), 실패 2개는 streamlit 미설치(기존 환경 문제)
- EventFacts.process_weeks 설명: 범위면 큰 값, 약 한 달 4, N개월 4×N
- INTAKE_PROMPT 순서 5: 전형 기간 → process_weeks(범위면 상한), 근거 문장 evidence
- 남은 확인(사용자): `python -m evals run S1 -k 1 --local --no-judge --env .env`, E01–E14 회귀. null이 또 나오면 옵션 B(코드 안전장치) 추가
