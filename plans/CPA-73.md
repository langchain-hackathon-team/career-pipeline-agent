---
task: CPA-73
owner: 전민기
status: approved
---

# CPA-73 E12 재안내 메일 오판 수정: 초안 시각 검사의 오전/오후 + 이미 캘린더에 있는 일정은 NO_CHANGE

## Goal
- 완료 기준: E12(누리랩 12/17 오후 2:00 면접 접속 재안내, 캘린더에 이미 있음)가 SILENT·NO_CHANGE, 3회 중 3회
- Baseline (main 0d59546, 414 passed + streamlit 미설치 2개)
  - `hooks._TIME`이 오전/오후를 보지 않음: `_TIME.findall("오후 2:00 ~ 3:00")` → 02:00, 03:00 (직접 확인). ScheduleGuard가 허용값(14:00·15:00) 밖이라며 정상 초안을 NEED_INFO → 메인 DEFER
  - AGENTS.md "제안하지 않는 경우"에 "이미 캘린더에 같은 일정이면 NO_CHANGE" 줄이 없음. 3단계 "메일이면 건너뛴다" 다음 4단계에서 writer를 부름
  - 임도유 님 측정: 민기님 PR(#36 표·단계) 들어간 뒤 0/3, 전에는 writer를 부르지 않았음

## 범위
- 서브에이전트: src/agent/subagents/hooks.py(`_TIME`, 시각 추출 함수), tests/test_schedule.py
- 메인 지시문 한 줄: workspace/AGENTS.md "제안하지 않는 경우" + 결과 표 한 행 (사용자 수정 가능 확인됨)

## Option A — 오전/오후 해석 + 지시문 한 줄 (추천)
- hooks: `_TIME`에 앞의 `오전|오후`(공백 허용)를 같이 잡는 `_times(text)` 함수. 오후 1~11시는 +12, 오후 12시는 12, 오전 12시는 0. ScheduleGuard는 이 함수를 씀
- AGENTS.md "제안하지 않는 경우": "면접·테스트 안내 메일의 일정(같은 회사·같은 날짜·같은 시각)이 이미 /calendar/에 있으면 writer를 부르지 않고 SILENT·NO_CHANGE. 접속 정보·장소 재안내도 같다." 결과 표에 "이미 캘린더에 있는 일정의 재안내 → SILENT · NO_CHANGE" 행
- 테스트: 오후 2:00 → 14:00, 오후 12:30 → 12:30, 오전 9:00 → 09:00, 오전 12:00 → 00:00, 24시간 표기 그대로 / writer 훅 통합: 본문 "오후 2:00 ~ 3:00", 제안 14:00~15:00 → OK
- 결과: 코드 버그가 사라지고(다른 메일에서도 재발 안 함), E12는 writer 없이 끝남
- 비용: 1시간

## Option B — 지시문만
- AGENTS.md 줄만 추가. E12는 writer를 안 부르니 통과
- 결과: "오후 N:MM" 초안 오판 버그는 남음. 다른 일정 메일 회신(E07류)에서 "오후"로 쓰면 재발

## Option C — A + 코드 신호
- A에 더해 check_schedule 결과에 `already_on_calendar`(자기 회사·같은 날짜·같은 시각 일정 있음)를 넣고, writer가 notify_only로 끝내게
- 결과: 판단을 코드가 보장. 다만 메인이 writer를 먼저 불러야 해서 E12 흐름이 길어지고, 지시문·표·writer 프롬프트까지 바꿀 곳이 늘어남

## Recommendation
A. 버그는 코드로 고치고, "이미 있는 일정이면 할 일 없음"은 메인 판단(LLM)으로 둔다. B는 버그가 남고, C는 마감 전 바꿀 곳이 많다.

## Verify
- 단위: 위 테스트, 전체 pytest
- 실제 모델(사용자 또는 임도유 님): `PYTHONPATH=src python -m agent.scenarios E12 --env .env` → SILENT NO_CHANGE, `submit_application` 요청 없음. E07·E13 회귀
- 리스크: 메인이 캘린더를 잘못 읽어 새 일정 메일까지 NO_CHANGE로 볼 수 있음 → "같은 회사·같은 날짜·같은 시각" 세 조건을 명시

## Decision
A (사용자 선택, 2026-12-18 14:35 KST)

## Result
- 기준 main 0d59546. 423 passed (+9), 실패 2개는 streamlit 미설치(기존 환경 문제)
- hooks: `times_24h()` — 오전/오후 해석, "오후 2:00 ~ 3:00"처럼 범위 뒤 시각은 앞의 오전/오후를 물려받음. ScheduleGuard가 사용
- AGENTS.md: "제안하지 않는 경우"에 이미 캘린더에 있는 일정의 재안내 → writer 없이 SILENT·NO_CHANGE(같은 회사·날짜·시각), 결과 표 1행
- 남은 확인: E12 실제 실행 3회 (임도유 님 재측정)
