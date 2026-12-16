---
task: CPA-12
owner: 호성
status: approved
---

# CPA-12 침묵 규칙 도구 4개를 CPA-2 workspace 형식으로 옮기기

> 사후 기록: 구현(PR #8)을 먼저 올린 뒤 CPA-2(#6)가 병합돼 충돌이 났습니다. 수정 방향은 전민기 님의 「PR #8 수정 안내서」(2026-12-16)를 따랐습니다.

## Goal
- 완료 기준: CPA-34~37 네 함수가 main 형식(`companies/<slug>/`, `my/goal.md`, `calendar/<YYYY>-W<ww>.md`, `inbox/<id>.md`)을 `wsformat.load`로 읽고, 단위 테스트·`wsformat.check`가 통과한다.
- 따르는 기준: CPA-2 `docs/workspace-spec.md`, CPA-40(개입·침묵·보류 기준), PR #9 gatekeeper 호출 인터페이스
- Baseline: main에 PR #8을 합치면 #8 테스트 72개가 파일을 찾지 못해 오류

## Idea
최신 main에서 브랜치를 다시 만든다. `src/rules/workspace.py`는 경로·날짜·스킬 표·jsonl·해시만 남기고 파일 읽기는 `wsformat.load`로 바꾼다. 판정 로직(날짜 계산, 이름 정규화, 기본값 순서)은 그대로 두고, 테스트 픽스처를 새 폴더 구조 헬퍼로 바꾼다.

## Option A — rebase 하고 충돌만 풀기
- 접근: 커밋 7개를 main 위로 rebase, checks.py 충돌만 해결
- 예상 효과: 충돌 표시 없음. 하지만 테스트 72개 오류 그대로
- 실질 이점: 없음 (동작 안 함)
- 비용·리스크: 낮음. 동작하지 않는 코드가 병합될 위험

## Option B — 새 형식으로 읽기 층 교체 (안내서)
- 접근: main 위에서 다시 커밋. `wsformat.load` 사용, 공고 id `<slug>/<job-id>`, 회사 slug·표시 이름 모두 허용, 새 공고 값 입력(`check_timeline` 키워드 인자), 픽스처 헬퍼 교체
- 예상 효과: #8 테스트 전부 새 형식에서 통과, `wsformat.check` 오류 0
- 실질 이점: 판단 정확성 25 (침묵 규칙이 실제 workspace에서 동작), 통제·추적 10 (evidence가 새 경로)
- 비용·리스크: 반나절. `seen.jsonl` 형식을 CPA-8과 맞춰야 함

## Option C — 규칙을 wsformat 스키마 메서드로 옮기기
- 접근: `Job.is_closed()`, `Company.cooldown_until()` 같은 메서드로 판정을 스키마에 둠
- 예상 효과: B와 같음
- 실질 이점: B와 같음
- 비용·리스크: 공통 형식(wsformat) 변경이라 CPA-2와 다시 맞춰야 함. 마감 위험

## Recommendation
Option B. 안내서와 같고, 공통 형식을 바꾸지 않는다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다
- [x] 정답이 하나인 판정은 코드가 한다
- [x] 모든 판단에 근거 파일 경로가 남는다 (evidence = `my/goal.md`, `companies/<slug>/...`)
- [x] 외부 행동과 무관 (읽기 전용)
- [x] 공통 형식(GateResult, workspace 파일)을 깨지 않는다. `check_timeline`에 키워드 인자 3개 추가(기존 호출 그대로 동작)
- [x] 단위 테스트로 측정
- [x] 12/16 안에 끝남
- [x] 더 단순한 대안(A)은 동작하지 않아 제외
리뷰: 전민기 님 안내서의 체크리스트로 확인

## Decision
Option B, 2026-12-16, 호성(안내서대로 수정 요청). `make_tools()`는 CLAUDE.md(rules에서 LLM 라이브러리 import 금지, 도구 설명은 `agent/prompts.py`)에 맞춰 뺐다. gatekeeper(PR #9)는 함수를 직접 부른다.

## Result
- `pytest tests/test_check_*.py` 81 passed, 전체 121 passed, `python -m wsformat.check` OK
- 한빛페이 쿨타임 2026-12-14 막힘, 사유에 2027-04-20
- 남은 맞출 것: `logs/seen.jsonl` 한 줄 형식(CPA-8), 같은 회사·직무의 closed 공고가 새 공고를 CLOSED로 막는 규칙과 E04(쿨타임 기대) 순서
