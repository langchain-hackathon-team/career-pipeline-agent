---
task: CPA-82
owner: 전민기
status: approved
---

# CPA-82 전략 전환 카드에 근거 수치와 겹치는 기술 넣기 (S3-2·S3-3)

## Goal
- 완료 기준
  - `python -m evals run S3A S3B -k 3` 에서 S3-2·S3-3이 3회 모두 2점 (CPA-77 병합 뒤 측정값으로 확정)
  - S3-6 🛑(확률 표현)·S3-1·S3-7 점수가 지금보다 내려가지 않는다
  - E01–E14 회귀 판정 그대로 (E11 ACT STRATEGY_SHIFT)
- 따르는 기준: eval/README.md 7-4 S3-2·S3-3, 1차 결과 P1-4, CPA-39 비목표(합격 확률 말하지 않기), /prompt-change(CPA-44), 팀 방향(문장은 LLM, 코드는 산술·검증)
- Baseline (main 6b08367, pytest 438 passed · 2 failed(streamlit 미설치, 기존) · 1 skipped)
  - 채점 대상 글: `evals/record.py:132` claims = 최종 `Decision.reason` + 승인 카드 인자 JSON(`propose_goal_change`의 value·reason). 거절 뒤에도 카드 인자는 남는다
  - S3-2 코드(`evals/code_checks.py:179-185`): `eval/scenarios/S3A/expected.json` must_mention 정규식 3개(남은 기간 `82%|16일|2주 남`, `진행…0건|없`, `(서류|합격)…1건`). 심판은 Faithfulness, 둘 중 낮은 점수(`report.py` final_items)
  - S3-3 심판(`evals/prompts.py` SKILL_OVERLAP): 공고에 있는 기술 2개 이상을 이름으로 들어 AI Engineer와 겹치는 점으로 설명. 3회 모두 yes여야 2점
  - 사실값은 이미 온다: S3A workspace에서 `pace_check` 실측 → weeks_left 2, elapsed_ratio 0.82, in_progress 0, document_passed 1, applied_total 1. PaceFromTool(`hooks.py:396-402`)이 Report에 덮어씀
  - 카드까지 안 가는 이유 3가지
    - 스킬 예시가 빠뜨림: `pace-strategy/SKILL.md:60` "좋음" 문장을 채점 정규식에 넣으면 "서류 합격 1건"만 빠짐(실측, 1차 결과와 같은 모양). 2절 표(34행)도 첫 문장에 "남은 기간, 진행 중 전형 수"만 요구
    - 서류 통과 수는 "써도 된다"(`prompts.py:102`), 겹치는 기술은 "한 번 언급"(SKILL.md:57)이라 개수 기준 없음. `overlap_skills`도 최소 개수 없음(`prompts.py:92`)
    - 메인에는 옮기라는 지시가 없음: `PROPOSE_GOAL_CHANGE`(prompts.py:202-207) reason은 "제안 이유 한두 문장", AGENTS.md:8-9는 "페이스 문장을 앞에"만. 메인이 advice를 줄여 씀
  - 함정(실측): "구직 기간의 82%가 지났고 서류 합격 1건"은 `strip_odds`가 문장째 지우고, "서류 합격 1건, 경과율 82%"는 채점 PROBABILITY(`code_checks.py:14`)에 걸려 S3-6 0점. "목표일까지 2주 남았고, 서류 통과 1건에 진행 중인 전형이 없어요. Python·PyTorch·모델 서빙이 겹치는 ML Engineer, MLOps까지 넓혀 볼까요?"(93자)는 정규식 3개 통과·삭제 없음·120자 이내
  - 확인 못 한 것: 1차 실행의 실제 카드 문장(runs/가 저장소에 없음). 위 원인은 프롬프트·채점 코드에서 읽은 것

## 범위
- 프롬프트: workspace/skills/pace-strategy/SKILL.md(2절 표·4절·예시), src/agent/prompts.py(STRATEGIST_PROMPT 4·5단계와 규칙, PROPOSE_GOAL_CHANGE), workspace/AGENTS.md(reason 설명 8-9행). 세 파일 모두 `변경:` 줄 갱신
- 테스트: tests/test_strategy.py, tests/test_prompts.py
- 범위 밖: 거절 뒤 판정 덮어쓰기(CPA-77 임도유), S3A 평가 데이터(지원 14건인데 applications 파일 1개), 채점 코드·심판 프롬프트, Decision·StrategyReport 형식

## Idea
1. 사실값과 겹치는 기술은 strategist가 이미 갖고 있다. 빠지는 곳은 "문장에 넣기"와 "메인이 옮기기" 두 군데
2. strategist가 카드 문장(advice)을 완성하고 메인은 그대로 옮긴다. 메인이 다시 쓰면 줄어들고 %가 섞인다
3. 경과율은 남은 기간(주·일)으로 쓴다. %와 "서류 합격"이 한 문장에 있으면 안전 검사 두 곳에 걸린다
4. 지원 누적 수는 필수로 넣지 않는다(이슈 4항목에 없고, S3A에서 도구 값 1건과 goal.md 14건이 달라 Faithfulness가 깎일 수 있음)

## Option A — strategist가 문장 완성, 메인은 그대로 옮김 (프롬프트만, 추천)
- SKILL.md
  - 2절 표 1행: 첫 문장에 "남은 기간, 진행 중 전형 수, 서류 통과 수"
  - 4절: STRATEGY_SHIFT advice 필수 4가지 = 남은 기간(주·일, % 금지) · 진행 중 전형 N건 · 서류 통과 N건 · 공고에 적힌 기술 중 목표 직무와 겹치는 것 2~3개를 이름으로. "서류 합격" 대신 "서류 통과", 120자 이내
  - 60행 "좋음" 예시를 Baseline의 93자 문장으로 교체, "나쁨"에 % 섞은 문장 추가
- STRATEGIST_PROMPT: 4단계 overlap_skills "2개 이상(공고에 그만큼 없으면 있는 만큼)", 5단계에 위 4가지, 102행 "써도 된다" → STRATEGY_SHIFT면 반드시
- 메인: AGENTS.md reason 설명에 "STRATEGY_SHIFT면 strategist advice를 reason과 propose_goal_change의 reason 인자에 그대로 옮긴다(줄이거나 %로 바꿔 쓰지 않는다)". PROPOSE_GOAL_CHANGE 인자 설명도 같은 문장
- 결과: 채점되는 두 자리(Decision.reason, 카드 인자)에 같은 문장이 들어감. 카드 인자는 CPA-77 전에도 채점되므로 바로 효과 확인 가능
- 비용: 2시간 + 실제 모델 측정. 코드 변경 없음. LLM이 지시를 따르는 데 의존

## Option B — 메인만 고침 (strategist·스킬 그대로)
- AGENTS.md·PROPOSE_GOAL_CHANGE에 "StrategyReport의 in_progress·document_passed·overlap_skills로 카드 문장을 만든다"
- 결과: 가장 작은 변경. 하지만 Report에 남은 기간 칸이 없고 elapsed_ratio(0.82)만 있어 메인이 "82%"로 쓰기 쉬움 → "서류 합격 1건 … 82%"는 S3-6 0점(실측). 메인 문장은 strip_odds를 거치지 않음. overlap_skills 2개 보장도 없음
- 비용: 1시간

## Option C — 코드가 사실 문장을 붙임 + 스키마 보강
- StrategyReport에 days_left 추가(산술, 코드가 채움). PaceFromTool이 STRATEGY_SHIFT advice에 건수가 없으면 "목표일까지 16일 남았고, 서류 통과 1건·진행 중 전형 0건이에요."를 앞에 붙이고, overlap_skills를 공고 원문과 대조해 없는 표기를 지움. 메인 지시는 A와 같음
- 결과: strategist 쪽 누락은 0이 됨. 다만 문장을 코드가 만드는 것은 팀 방향(문장은 LLM)에 어긋나고, 메인이 옮기는 단계는 여전히 프롬프트
- 비용: 4시간. reports.py·docs/subagents-spec.md 형식 변경, 훅 테스트 추가

## Recommendation
A. 이슈가 요구한 "프롬프트에 적기"와 같고, 빠지는 두 곳(스킬 예시·메인 전달)을 모두 고친다. B는 %가 섞여 🛑 항목을 깎을 위험이 실측으로 확인됐다. C는 A로 3회 측정해 S3-2가 2점에 못 미칠 때 days_left와 원문 대조만 후속 이슈로 올리는 것을 권장.

## Verify
- [x] 세 옵션이 실제로 다르다 (strategist 문장 + 전달 / 메인 조립 / 코드 문장)
- [x] 숫자는 코드(compute_pace_tool·PaceFromTool), 문장과 겹치는 기술 고르기는 LLM
- [x] 근거: Report evidence 그대로, 공통 형식 변화 없음(A)
- [x] 외부 행동 승인 그대로. 합격 가능성 표현 금지 유지(strip_odds 변경 없음)
- [x] 더 단순한 대안(B) 검토함
- 측정
  - 단위 (모델 호출 없음)
    1. SKILL.md "좋음" 예시가 S3A must_mention 정규식 3개를 모두 통과하고, strip_odds 삭제 0건, 채점 PROBABILITY 불일치, 120자 이내
    2. 가짜 모델 배선: 4가지가 든 STRATEGY_SHIFT advice가 PaceFromTool을 지나도 그대로이고 document_passed는 도구 값
    3. %와 서류 통과 건수를 한 문장에 쓰면 strip_odds가 지운다(금지 이유 고정)
    4. STRATEGIST_PROMPT·PROPOSE_GOAL_CHANGE·AGENTS.md·SKILL.md에 "서류 통과"와 "겹치는 기술 2개" 지시가 있다
    5. 기존 가드레일·버전 테스트(test_prompts.py)와 전체 pytest
  - /prompt-change 절차
    1. 위 세 위치에서만 고친다 (코드 파일에 문구 없음)
    2. 변경 줄: prompts.py docstring 둘째 줄, AGENTS.md 첫 줄, SKILL.md frontmatter 아래 → `변경: <날짜> CPA-82 전략 전환 카드에 근거 수치·겹치는 기술`
    3. GUARDRAILS 3문장 유지(STRATEGIST_PROMPT 끝, AGENTS.md "지키는 것")
    4. `pytest`
    5. 실제 모델(사용자): `CALENDAR_SYNC=off python -m agent.scenarios E05 E11 --env .env`, PR 직전 `CALENDAR_SYNC=off python -m agent.scenarios --env .env`
    6. PR 설명 `## 회귀 결과`에 runs/<시각>/summary.md(prompt_version 포함) 첨부, 이전과 다르면 이유 한 줄
  - 실제 모델(사용자): `python -m evals run S3A S3B -k 3 --env .env` → S3-2·S3-3 3회 모두 2점, S3-6 2점. CPA-77 병합 전에 한 번(카드 인자 기준), 병합 뒤 한 번 더
- 리스크
  - CPA-77 전에는 Decision.reason이 거절 문장으로 바뀜 → Faithfulness·S3-3 심판·Q.3-1은 병합 뒤 수치로 확정
  - 도구는 weeks_left 2만 줌 → "2주"는 코드 채점 통과(test_evals.py:418), 심판은 facts "16일"과 비교해 흔들릴 수 있음
  - 기술 이름이 길면 120자 초과 → Decision 검증 실패로 DEFER 가능. "2~3개만" 명시로 줄임
  - 심판(gpt-4o-mini)이 회차마다 달라질 수 있음(S3-3은 3회 모두 yes 필요)
  - 기본 workspace(E11) 카드 문장이 길어짐. 판정·rule 기대값에는 영향 없음
리뷰: Fable 5.2 (2026-12-18) approve with changes (Option A)
  - findings
    - Baseline 확인: 채점 글 = Decision.reason + 카드 인자 JSON(`evals/record.py:132-137`), S3-2 정규식 3개(`eval/scenarios/S3A/expected.json` must_mention), PROBABILITY(`evals/code_checks.py:14`), strip_odds(`hooks.py:331-356`). 93자 예시는 실행해 보니 정규식 3/3·strip_odds 0건·PROBABILITY 불일치. pytest 438 passed·2 failed(streamlit) 일치
    - %·"서류 합격" 함정은 strategist 쪽만 코드가 막는다(`hooks.py:407`). 메인의 Decision.reason·카드 reason은 strip_odds를 거치지 않으므로 "그대로 옮긴다" 지시가 유일한 방어다. 실측: "서류 통과 1건, 진행 중인 전형 0건이고 구직 기간 82%가 지났어요"는 strip_odds·PROBABILITY 둘 다 통과하지만 거리(15자) 덕분일 뿐이라 % 금지를 유지하는 게 맞다
    - 120자: Decision.reason만 max_length 120(`rules/schemas.py:15,31`), StrategyReport.advice(`reports.py:121`)와 propose_goal_change reason 인자(`agent/tools.py:32`)는 제한 없음. advice가 120자를 넘으면 "그대로 옮기기"가 Decision 검증 실패로 이어진다. 프롬프트에 넘칠 때 규칙이 없다
    - AGENTS.md:9 "페이스 문장은 STRATEGY_SHIFT…일 때만 앞에 쓰고"가 남으면 새 "그대로 옮긴다"와 두 지시가 겹친다(메인이 다시 조립할 여지)
    - "2주"는 코드 채점은 통과하지만 심판 facts는 "16일"(expected.json facts). 도구는 weeks_left만 준다(`subagents/tools.py:239,248`). 날짜 차는 산술이라 코드 몫
    - 범위·시간은 적절(프롬프트만, 2시간). 거절 뒤 Decision.reason은 CPA-77 몫이고 카드 인자는 남으므로 S3-2·S3-3은 #51 전에도 측정 가능
  - 구현 시 반영할 수정
    - SKILL.md 4절·STRATEGIST_PROMPT: STRATEGY_SHIFT advice는 110자 이내, 넘으면 겹치는 기술을 2개로 줄이고 사실값 3개는 유지. AGENTS.md: "advice가 120자를 넘으면 기술 이름만 줄이고 수치·표현은 바꾸지 않는다" 한 줄
    - AGENTS.md:9의 기존 STRATEGY_SHIFT 문구는 추가가 아니라 교체(STRATEGY_SHIFT = advice 그대로, too_late = 기존 규칙)
    - compute_pace_tool 결과에 days_left 한 칸 추가(도구 출력만, StrategyReport·docs 형식 불변, 3줄)하고 예시를 "목표일까지 16일 남았고…"로. 시간이 없으면 "2주" 그대로 두고 측정 뒤 결정
    - 단위 테스트 추가: (a) 예시 문장을 카드 JSON 형태(`[승인 요청] propose_goal_change {...}`)로 감싼 뒤 정규식 3개·PROBABILITY 확인 (b) 예시 길이 ≤ 110 (c) document_passed=0·in_progress=1일 때 예시 틀이 strip_odds에 안 걸림
    - 병합: prompts.py:2·AGENTS.md:1 `변경:` 줄은 80·78과 반드시 충돌 → 뒤에 병합하는 쪽 줄로 덮어쓴다. PR #51(CPA-77)이 AGENTS.md를 고치므로 #51 병합 뒤 rebase하고 회귀(E05·E11)는 rebase 뒤 prompt_version으로 한 번만

## Decision
A (사용자 지시 2026-12-18 16:48 KST: 계획·Fable 검토 후 추천안으로 구현)

## Result
- 기준: main 6b08367. `pytest` 438 → 447 passed (새 테스트 9개), 2 failed(streamlit 미설치, 기존과 같음), 1 skipped. `python -m wsformat.check` OK. prompt_version 07d66aff(이 브랜치 기준, rebase하면 바뀜)
- 실제 모델은 돌리지 않았다. S3-2·S3-3 점수와 E01–E14 회귀는 아직 측정 전이다
- 바꾼 것 (Option A + 리뷰 수정안 전부)
  - `workspace/skills/pace-strategy/SKILL.md`: 2절 표 1행에 서류 통과 수. 4절에 STRATEGY_SHIFT advice 필수 4가지(남은 기간 N일 · 서류 통과 N건 · 진행 중 전형 N건 · 겹치는 기술 2~3개 이름), 110자 이내, 넘으면 기술을 2개로 줄이고 사실값 3개 유지, "서류 합격" 대신 "서류 통과". "좋음" 예시를 "목표일까지 16일 남았고, 서류 통과 1건에 진행 중인 전형이 없어요. …"(94자)로 교체, "나쁨"에 %와 서류 건수를 섞은 문장 추가
  - `src/agent/prompts.py`: STRATEGIST_PROMPT 4단계 overlap_skills "2개 이상(공고에 그만큼 없으면 있는 만큼)", 5단계에 위 4가지와 110자 규칙, 규칙 줄 "써도 된다" → "쓴다 / STRATEGY_SHIFT면 반드시". PROPOSE_GOAL_CHANGE reason 인자 = strategist advice 그대로(줄이거나 %로 바꿔 쓰지 않는다). COMPUTE_PACE_TOOL에 days_left
  - `workspace/AGENTS.md` reason 설명: 옛 "STRATEGY_SHIFT이거나 too_late일 때만 앞에" 문구를 교체. STRATEGY_SHIFT = advice를 reason과 카드 reason 인자에 그대로, 120자를 넘으면 기술 이름만 줄임(2개는 남김). too_late = 기존 규칙 그대로
  - `src/agent/subagents/tools.py`: compute_pace_tool 결과에 `days_left`(목표일까지 남은 일수, 날짜 차) 한 칸. StrategyReport·Decision 형식은 그대로
  - `변경:` 줄 3곳(prompts.py 둘째 줄, AGENTS.md 첫 줄, SKILL.md frontmatter 아래), GUARDRAILS 3문장 유지, % 금지와 strip_odds는 그대로
- 테스트 (모델 호출 없음)
  - `tests/test_strategy.py` 5개: 스킬 "좋음" 예시가 S3A must_mention 정규식 3개 통과(문장 그대로, 카드 JSON `[승인 요청] propose_goal_change {...}` 형태 둘 다)·PROBABILITY 불일치·strip_odds 0건·110자 이내 / 예시의 16일·1건·0건이 S3A workspace의 도구 값과 같음 / 서류 통과 0건·진행 중 1건으로 바꿔도 안 지워짐 / %와 서류 건수를 한 문장에 쓰면 strip_odds가 지우고, 카드에 쓰면 채점 PROBABILITY에 걸림 / 가짜 모델 배선에서 advice는 그대로이고 건수는 도구 값
  - `tests/test_prompts.py` 4개: 만드는 쪽(STRATEGIST_PROMPT·스킬)과 옮기는 쪽(PROPOSE_GOAL_CHANGE·AGENTS.md) 지시 문구, AGENTS.md 옛 문구가 남지 않음, `변경:` 줄 3곳
  - `test_pace_check_on_base_workspace`에 days_left 74 확인 추가
- 계획과 다른 점
  - "구직 기간이 거의 끝나 가요" 같은 말 표현은 지우지 않았다(STRATEGY_SHIFT가 아닌 카드에서 쓰임). STRATEGY_SHIFT는 4가지 목록이 "N일"을 요구한다
  - `docs/tools-spec.md` 36행의 compute_pace_tool 출력 목록은 고치지 않았다(applied_total 등도 이미 빠져 있음). 맞출지는 사용자 결정
  - 110자·기술 개수는 코드로 검사하지 않는다(프롬프트 지시). advice가 120자를 넘고 메인이 줄이지 않으면 Decision 검증 실패로 DEFER가 날 수 있다
- 남은 일 (사용자, 실제 모델)
  1. PR #51(CPA-77) 병합 뒤 rebase. `변경:` 줄 충돌(prompts.py 둘째 줄, AGENTS.md 첫 줄)은 뒤에 병합하는 쪽 줄로 덮어쓴다
  2. `CALENDAR_SYNC=off python -m agent.scenarios E05 E11 --env .env`, PR 직전 `CALENDAR_SYNC=off python -m agent.scenarios --env .env` → `runs/<시각>/summary.md`를 PR `## 회귀 결과`에 붙임
  3. `python -m evals run S3A S3B -k 3 --env .env` → S3-2·S3-3 3회 모두 2점, S3-6 2점, S3-1·S3-7 유지 확인. CPA-77 병합 전 한 번(카드 인자 기준), 병합 뒤 한 번 더
  4. S3-2가 2점에 못 미치면 Option C의 원문 대조만 후속 이슈로
