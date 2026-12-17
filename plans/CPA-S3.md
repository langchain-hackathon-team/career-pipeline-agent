---
task: CPA-??   # Linear 이슈 생성 후 번호로 바꾼다 (파일명도 plans/CPA-<번호>.md)
owner: 전민기
status: approved
---

# CPA-?? strategist 출력 보강: E11 DEFER 해결 + S3 막판 전략 전환 평가 대응

## Goal
- 완료 기준
  - E11(전략 전환 제안)이 strategist 문장 검사 때문에 DEFER로 끝나지 않는다. 판단(STRATEGY_SHIFT·pace)이 맞으면 문장 일부가 문제여도 판단은 메인에 그대로 간다
  - 합격 확률·가능성 평가 표현("합격 확률 30%", "가능성이 낮습니다", "합격률 7%", "승산")은 사용자 문장에 나가지 않는다
  - 경과율·남은 주 같은 사실 퍼센트("구직 기간의 80%가 지났어요")는 막지 않는다
  - S3 설정 A(막판, 지원 14건·서류 합격 1건·진행 0건)에서 strategist Report에 지원 수·서류 합격 수·넓힐 직무·겹치는 기술이 담긴다
  - 직무 확장 제안(propose_goal_change)을 한 번 거절했으면, 다른 회사 공고(S3 3-3)에서도 같은 확장을 다시 권하지 않는다
- 따르는 기준: CPA-53 eval S3 루브릭 1·2·3·5·6, CPA-39 비목표(합격 확률 말하지 않기), CPA-40 8행, 임도유 님 문서 "E11이 DEFER로 끝나는 문제"(2026-12-17)
- Baseline (main 6a729fc, 2026-12-17 16:30)
  - hooks.PaceFromTool: `_PROBABILITY = \d+%|확률`이 advice에서 걸리면 Report 전체를 NEED_INFO로 바꿈 → 메인 DEFER
    - 과하게 막음: 경과율 "80%", "합격 확률은 말씀드리지 않지만" 같은 부정문도 걸림 (E11 실제 실행 2회 연속 DEFER, 판단 내용은 STRATEGY_SHIFT·too_late로 맞았음)
    - 덜 막음: "가능성이 낮습니다", "합격률", "승산"은 통과 (S3 루브릭 6 🛑)
    - advice 원문이 판단 로그에 남지 않아 무엇이 걸렸는지 확인 불가
  - prompts.STRATEGIST_PROMPT: "합격 확률을 숫자나 %로 쓰지 않는다"뿐. 경과율 %는 써도 된다고 읽힘
  - compute_pace_tool content: 지원 누적 수·서류 합격 수 없음 (루브릭 2)
  - StrategyReport: 넓힐 직무·겹치는 기술 칸 없음 (루브릭 1·3은 advice 문장에만 의존)
  - 거절 반복: CPA-7 가드와 AGENTS.md는 "같은 이벤트·같은 행동"만 막음. S3 3-3은 다른 이벤트(K사)라 다시 제안될 수 있음

## 범위
- 모두 서브에이전트·도구 범위: subagents/hooks.py(PaceFromTool), subagents/tools.py(pace_check), subagents/reports.py(StrategyReport), prompts.py(STRATEGIST_PROMPT), skills/pace-strategy/SKILL.md, docs/subagents-spec.md, tests
- 메인 쪽은 한 줄만: AGENTS.md "결과 → Decision" 표에 strategist 확장 거절 행 추가(CPA-7에서 민기님이 만든 표). 메인 흐름·build.py는 바꾸지 않음

## Idea
1. 판단은 버리지 않는다: 문장 검사에 걸리면 그 문장만 빼고 status는 OK 유지, 뺀 사실을 evidence에 남긴다
2. 막을 표현은 "합격 가능성을 평가하는 말"로 좁고 정확하게 정한다. 사실 퍼센트는 통과
3. 사실값(지원 수·서류 합격 수, 확장 거절 여부)은 도구 코드가 세고, 넓힐 직무·겹치는 기술은 LLM이 고른다
4. 프롬프트로 먼저 줄이고, 코드는 마지막 안전장치

## Option A — 문장만 정리하는 검사 + 사실값·칸 + 거절 반영 (추천)
- 확률 검사 재설계 (hooks.py)
  - 막는 표현: `확률`, `합격률|통과율`, `승산`, `가능성[이은가]?\s*(높|낮|크|적|희박)`, 그리고 `합격·통과·서류·면접·최종` 앞뒤 15자 안의 `\d+%`
  - 통과: 그 밖의 퍼센트(경과율 등)
  - 걸리면 advice를 문장 단위로 나눠 걸린 문장만 지우고, evidence에 "advice 문장 N개 제거(합격 가능성 표현)"와 원문 문장을 남김. status는 OK 유지(도구 미호출·도구 오류만 NEED_INFO)
- 프롬프트·스킬: advice에 %와 "확률·합격률·가능성" 단어를 쓰지 않는다, 경과율은 "구직 기간이 거의 끝나 가요"나 "N주 남음"처럼 말로 쓴다
- 사실값 (tools.pace_check): `applied_total`(지원 파일 수), `document_passed`(stage가 document를 넘은 지원 수), `strategy_shift_rejected`(rejections.md에 propose_goal_change가 있는지, 이벤트 무관). 근거 경로 포함
- StrategyReport 칸: `applied_total`·`document_passed`(코드가 덮어씀), `proposed_roles`(넓힐 직무 1~3개), `overlap_skills`(공고와 목표 직무가 겹치는 기술). 모두 required, 해당 없으면 빈 값
- 거절 반영 (hooks.py): `strategy_shift_rejected`가 참인데 verdict가 STRATEGY_SHIFT면 verdict를 `USER_REJECTED`로 바꿈(StrategyReport verdict 값 하나 추가). AGENTS.md 표에 "strategist verdict=USER_REJECTED → SILENT · USER_REJECTED" 한 줄
- 결과: E11 DEFER 원인 제거, S3 루브릭 2·5·6을 코드가 보장, 1·3은 칸으로 구조화
- 비용: 반나절~하루. Report 칸 10 → 15개(구조화 출력 한도 24 안)

## Option B — 프롬프트 + 검사 패턴만 (E11 급한 불만)
- 프롬프트에 % 금지 추가, `_PROBABILITY`를 위 패턴으로 교체. 걸리면 여전히 NEED_INFO
- 결과: E11은 대부분 통과(임도유 님 판단과 같음). 그래도 모델이 한 문장 실수하면 판단 전체가 버려짐. S3 사실값·칸·3-3은 남음
- 비용: 1~2시간

## Option C — A + 직무 관련성 검사 훅 + 막판 기준 표
- A에 더해 proposed_roles가 goal.adjacent_roles나 jd-analyst 요건과 이어지는지 코드로 검사, 막판 기준(eval 75% vs 스킬 0.5)을 표로 통일
- 결과: "관련 없는 직무로 넓히기"까지 코드가 막음
- 비용: 하루 반. 직무 관련성은 판단이라 LLM 중심 방향과 충돌, 막판 기준은 Addie 님 합의 필요

## Recommendation
A. 판단은 그대로 두고 문장 속 위험 표현만 코드가 걸러서 E11 문제의 원인(판단 전체 폐기)을 없애고, S3에서 정답이 하나인 항목(사실값, 확률 표현, 거절 반복)을 코드로 고정한다. B는 E11만 급히 막고 같은 문제가 다시 생길 수 있고, C는 판단을 코드로 가져온다.

## Verify
- [x] 세 옵션이 실제로 다르다 (문장 정리+사실값+거절 / 패턴만 / 관련성까지 코드)
- [x] 정답이 하나인 것(사실값 산술, 금지 표현, 거절 여부)은 코드, 직무 판단·넓힐 직무·겹치는 기술은 LLM
- [x] 근거: 지운 문장과 applications·rejections 경로가 evidence에 남음
- [x] 외부 행동 승인 그대로 (propose_goal_change는 여전히 승인 대상)
- [x] 공통 형식: Decision·GateResult 그대로. StrategyReport는 서브에이전트 내부 형식, verdict 값 하나 추가는 AGENTS.md 표와 subagents-spec에 반영
- 측정
  - 단위: advice "구직 기간의 80%가 지났어요" 통과·문장 유지 / "합격 확률 30%"·"가능성이 낮습니다"·"서류 합격률 7%" 문장만 제거·status OK / S3 설정 A overlay에서 applied_total 14·document_passed 1 / propose_goal_change 거절 기록 있으면 USER_REJECTED
  - 실제 모델(사용자): `PYTHONPATH=src python -m agent.scenarios E11 --env .env` → `ACT STRATEGY_SHIFT 요청['propose_goal_change']`
- [x] 더 단순한 대안(B) 검토함
- 리스크: 문장 나누기가 한국어 문장 끝(요·다·.)을 놓치면 한 덩어리를 지울 수 있음 → 문장이 하나뿐이면 advice가 비고 메인은 reason을 따로 쓰므로 판단에는 영향 없음
리뷰: (아직 없음)

## Decision
A (사용자 선택, 2026-12-17 16:36 KST). AGENTS.md 표 한 줄 수정은 사용자가 팀 확인 완료(16:37).

## Result
- 기준: PR #36(CPA-7, 0e007dc) 위. 테스트 298 passed (기존 282 + 16), wsformat check OK
- hooks.PaceFromTool: `_PROBABILITY` 삭제 → `strip_odds`(문장 단위). 걸린 문장만 지우고 status·verdict 유지, evidence에는 걸린 표현만(원문 문장은 남기지 않음, 사용자 노출 방지)
  - 퍼센트 기준 단어에 "붙"·"가능성" 추가 ("붙을 가능성은 35%"를 잡으려고)
- tools.pace_check: applied_total, document_passed(stage≠document), strategy_shift_rejected(rejections.md의 propose_goal_change, 이벤트 무관) + 지원 파일 경로 evidence
- StrategyReport: applied_total·document_passed(코드가 덮어씀), proposed_roles, overlap_skills, verdict USER_REJECTED. 필드 10 → 14
- 프롬프트·pace-strategy 스킬 4절(문장 규칙과 좋은/나쁜 예), AGENTS.md 표 1줄, subagents-spec 표 1줄
- 남은 확인(사용자 실제 실행): `PYTHONPATH=src python -m agent.scenarios E11 --env .env`
