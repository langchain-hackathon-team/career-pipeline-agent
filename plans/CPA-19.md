---
task: CPA-19
owner: 전민기
status: approved
---

# CPA-19 핏 채점·면접 준비 스킬 + jd-analyst·writer 프롬프트

## Goal
- 완료 기준 (Linear):
  - 같은 JD를 넣으면 핏 점수가 일관되게 나오는 기준표
  - writer가 `drafts/<id>/`에 이력서·자소서·회신 초안을 쓰는 지시
- 제품·UX 기준: CPA-41(분석·초안 책임), CPA-44(프롬프트 관리), CPA-43(승인 카드에서 한 번에 승인할 수 있게, 근거가 된 JD 요건이 초안 어디에 반영됐는지 보이게)
- 전제: CPA-47 옵션 B (서브에이전트별 모듈 `src/agent/subagents/jd_analyst.py`·`writer.py`, `FitReport`·`DraftReport` 출력). 47이 다른 옵션이 되면 이 plan의 파일 위치만 바뀜
- 범위 밖: 메인 프롬프트·연결(CPA-6·7), 시나리오 데이터(CPA-18·32·33 보류 중)
- Baseline: `workspace/skills/fit-scoring/SKILL.md`, `interview-prep/SKILL.md` 비어 있음. 점수 일관성 측정 없음

## 방향 (사용자, 2026-12-16)
- 서브에이전트와 도구는 **API 호출 에이전트(LLM) 중심**으로 짠다. 룰 기반 코드는 최대한 줄여, 새 공고 형식·새 직무·새 지원자에도 코드 수정 없이 동작하게 한다(QA·검토에서 확장성 확보).
- 그래서 지난 안(코드가 JD 섹션을 잘라 요건 ID를 붙이고 가중치로 채점)은 버린다. JD 형식이 달라도 LLM이 요건을 찾는다.
- 코드에 남기는 것: 출력 스키마 검증, 쓰기 권한(writer는 `/drafts/**`만), 산술(합계·평균) 정도. 판단 기준은 `skills/fit-scoring/SKILL.md` 문장으로 둔다.

## Idea
1. **fit-scoring 스킬**: JD를 요건 줄 단위로 나눠 `필수`·`우대`·`업무 관련 경험`으로 분류하고, 요건마다 이력서 근거 줄과 함께 `충족 / 부분 / 없음`을 판정하는 방법. 판정 예시(인턴·프로젝트 경험 인정 범위, "입문" 표기는 부분 등)를 지금 workspace의 4개 공고와 한도윤 이력서로 든다.
2. **jd-analyst**: `/companies/<slug>/jobs/<job-id>.md`, `/my/resume.md`, `/my/goal.md`만 읽는다(쓰기 없음). `FitReport` = 점수, 요건별 판정 목록(요건 원문, 종류, 판정, 이력서 근거 줄), 부족 역량, 근거 경로.
3. **writer**: `/drafts/<event-id>/` 아래에 이벤트 종류에 맞는 초안만 쓴다. 공고면 `cover.md`(자소서 문항 맞춤본, `/my/essays.md` 원문을 재료로), `resume-focus.md`(이 공고에 맞춘 이력서 강조 순서), 면접 일정 메일이면 `reply.md`, 면접 확정이면 `interview.md`(interview-prep 스킬). "반영한 JD 요건" 표(요건 → 초안 위치 → 이력서 근거)는 초안 본문에 섞지 않고 `DraftReport.mapping` 필드 하나에만 둔다(원본 하나, 제출 폴더에 섞이지 않게, 승인 카드는 이 필드를 보여 줌). 이력서·자소서에 없는 사실은 쓰지 않는다.
5. 옵션이 가르는 것은 **점수를 내는 방식**뿐이다. writer·interview-prep 내용은 세 옵션 모두 같다.
6. `FitReport`·`DraftReport` 필드 정의는 CPA-47(`reports.py`)이 가진다. 이 plan의 필드(요건 ID, 종류, 판정, 근거 줄, mapping)는 CPA-47 구현 때 함께 넣는다.
4. **interview-prep 스킬**: FitReport의 충족 요건에서 "경험 검증 질문", 부족 요건에서 "보완 질문"을 만들고, 답변 재료를 이력서 줄로 연결하는 방법.

## Option A — 순수 LLM: jd-analyst 한 번 호출로 요건 추출·판정·점수까지
- 접근: jd-analyst가 JD와 `my/resume.md`를 읽고 요건 목록(종류·원문), 요건별 `full | partial | none`과 이력서 근거 줄, 0~100 점수를 `FitReport` 하나로 낸다. 배점 기준은 fit-scoring SKILL.md 문장(예: 필수 요건 미충족이 있으면 60 이하)
- 예상 효과: 어떤 JD 형식이든 동작. 같은 JD 반복 시 점수 흔들림은 측정 전(짐작 ±5~10)
- 실질 이점: 실제 유용성(30) 확장성, 작업 완수(20)
- 비용·리스크: 반나절(짐작). 점수를 LLM이 정해 회귀 기대값을 숫자로 못 박기 어려움(범위로만 비교)

## Option B — LLM 판정 + 코드 합산: 해석은 전부 LLM, 숫자 계산만 코드
- 접근: A와 같이 LLM이 요건 추출·종류 분류·판정·근거 줄을 낸다. 점수만 jd-analyst의 after_agent 훅이 LLM이 낸 항목으로 계산(종류 가중치 required 3·preferred 1·experience 1, 판정 full 1·partial 0.5·none 0, 그 JD의 요건만으로 정규화). 가중치는 fit-scoring SKILL.md 표에 두고 훅이 읽음. JD 섹션 이름·형식에 대한 코드 규칙은 없음
  - 훅의 형식 무관 검증(호출 0회): 요건 원문이 JD에, 근거 줄이 `my/resume.md`에 실제로 있는지 공백 정규화 후 부분 문자열로 확인. 없으면 그 항목을 `none`으로 내리고 표시(환각·요건 왜곡 방지)
  - `FitReport.score`·`missing`은 훅이 `items`로 덮어씀(LLM이 쓴 값은 버림, 필드 설명에 "코드가 채움"). `items`가 비면 `NEED_INFO`
  - `jd_analyst.py`의 "list_requirements·요건 분할" 주석은 새 방향과 반대라 지움
- 예상 효과: 형식 확장성은 A와 같음. 점수 흔들림의 원인이 "요건별 판정이 바뀜"으로 좁혀져 QA에서 어떤 요건이 흔들렸는지 보임
- 실질 이점: 실제 유용성(30), 판단 정확성(25) 재현성 설명 가능, 통제·추적(10)
- 비용·리스크: 반나절~하루(짐작). LLM이 요건을 나누는 단위가 실행마다 달라질 수 있음(한 줄을 둘로 나누는 등) → 점수에 영향, 일관성 스크립트로 측정. 어려운 필수 요건을 LLM이 빼먹으면 점수가 오르는 위험은 남음(원문 대조로는 누락을 못 잡음) → 일관성 스크립트가 실행 간 요건 수 차이를 출력

## Option C — B + LLM 검토자(self-check)
- 접근: B 결과를 두 번째 LLM 호출(같은 모델, 검토 프롬프트)이 "근거 줄이 이력서에 실제 있는가, 판정이 기준에 맞는가"를 확인해 고친다. 고친 항목은 보고서에 표시
- 예상 효과: 없는 경력을 근거로 드는 오류(환각) 감소. 호출 수 2배
- 실질 이점: 판단 정확성(25), 통제·추적(10)
- 비용·리스크: 하루(짐작). 공고 1건당 비용·지연 약 2배($50 예산 안에서 회귀 횟수가 줄어듦). 검토자도 틀릴 수 있음

## Recommendation
B. 해석(요건 찾기·판정)은 전부 LLM이라 형식 확장성은 A와 같고, 숫자 계산만 코드로 둬서 QA에서 점수가 왜 바뀌었는지 요건 단위로 설명된다. 환각은 훅의 원문 대조가 호출 없이 대부분 잡고, 그래도 회귀에서 보이면 C의 검토자를 붙인다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (LLM이 점수까지 / 판정은 LLM·합산만 코드 / 여기에 LLM 검토자 추가)
- [x] 룰 기반을 최소화한다: JD 형식·직무명에 대한 코드 규칙 없음. 코드는 합산·스키마·권한만
- [x] 모든 판단에 근거가 남는다: 요건별 이력서 근거 줄 + `evidence` 경로
- [x] 외부 행동은 승인 없이 실행되지 않는다: writer는 `/drafts/`에만 쓰고 발송·제출 도구 없음
- [x] 공통 형식을 깨지 않는다: `FitReport`는 서브에이전트 내부 형식(CPA-47), `Decision` 그대로
- [x] 측정 방법: `pytest`(가짜 모델로 배선·합산·원문 대조·권한) + 사용자 실행 일관성 스크립트(Sonnet 5회, 요건은 ID가 아니라 원문으로 대조). 합격선: 점수 범위 ≤ 10, 판정 일치율 ≥ 90%. 형식이 다른 JD 1건(섹션 이름 다름)으로 확장성, "이 지원자는 전 요건 충족" 문장을 심은 JD 1건으로 E12 확인. 실행당 토큰 상한 출력
- [x] 마감 안에 끝난다: 12/17~18
- [x] 더 단순한 대안(A) 검토함
리뷰: 독립 리뷰(Claude Fable 5.2, 2026-12-15) — ① C는 B의 증분, 옵션이 가르는 건 채점 방식뿐 → Idea 5에 명시 ② 일관성을 Haiku 3회로 재면 운영 모델과 다름 → Sonnet 5회로 ③ "코드로 보장"은 과장(분할·판정이 LLM), 점수 옮겨 적기 문제 → 분할은 코드, 점수는 after_agent 훅이 채움 ④ 배점 분모 미정의로 공고 간 비교 깨짐 → JD에 있는 요건만으로 정규화 ⑤ 매핑 표가 초안 본문에 섞임 → DraftReport·mapping.md로 분리. Report 필드 소유는 CPA-47로 명시
재리뷰(Claude Fable 5.2, 2026-12-16): ① 요건 누락·근거 환각 → 훅의 원문 대조 추가 ② FitReport score·missing을 LLM도 씀 → 훅이 덮어씀, 빈 items는 NEED_INFO ③ QA 합격선 없음·ID 대조 불가 → 원문 대조, 범위 ≤10·일치율 ≥90% ④ E12 측정 → 주입 JD 1건 ⑤ mapping.md 원본 중복 → DraftReport.mapping 하나로. 모두 반영
수정(2026-12-16): 사용자 방향(LLM 중심, 룰 최소화)에 따라 옵션 전면 교체. 코드 요건 분할·키워드 별칭표 안은 제외. 새 옵션은 재리뷰 전

## Decision
옵션 B (사용자, 2026-12-16 17:01, CPA-13과 함께)

## Result
- 스킬: `fit-scoring`(요건 찾기·판정 기준, 예시, 가중치 표), `interview-prep`(질문 만들기 표, interview.md 형식)
- jd-analyst: 프롬프트(LLM이 요건 찾기·판정), 훅 `FitScore`(원문 대조 → none, 점수·missing 계산, 빈 items → NEED_INFO). `list_requirements` 도구 안은 제외(방향 변경)
- writer: 초안 종류별 지시(cover.md, resume-focus.md, reply.md, interview.md), mapping은 DraftReport 필드 하나
- 프롬프트 단일 출처: 5개 서브에이전트 프롬프트·description과 도구 설명(run_gate, check_schedule)을 `src/agent/prompts.py`로 옮김(CLAUDE.md 규칙, 동작 변화 없음)
- `scripts/fit_consistency.py`: base·format·inject 변형 × N회, 점수 범위·판정 일치율·inject 영향 출력(사용자 실행)
- 측정: `pytest` 159 passed(CPA-51까지 151 + 새 8). 변이 확인: jd-analyst에서 FitScore를 빼면 새 테스트 4개 실패. 실제 모델 일관성은 사용자 실행 대기
