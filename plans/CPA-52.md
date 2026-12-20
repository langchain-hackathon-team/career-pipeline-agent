---
task: CPA-52
owner: 전민기
status: approved
---

# CPA-52 서브에이전트 프롬프트 고도화 — 첫 항목: 핏 채점 "이해·관심" 요건 경계

## Goal
- 완료 기준 (Linear): `python scripts/fit_consistency.py`의 base·format·inject가 모두 합격선 통과(점수 범위 ≤10, 판정 일치율 ≥90%, inject 점수가 base 범위 안). 고친 문장과 측정 결과를 plans/CPA-52.md에 기록.
- 따르는 기준: CPA-19(핏 채점 스킬·합격선), CPA-44(프롬프트 변경 절차), 방향 "판단은 LLM, 코드는 산수·검증만"(다수결 같은 코드 규칙 쓰지 않음).
- Baseline (2026-12-16, Sonnet 5.5, 변형별 5회, core-works 서버 공고): base 범위 0 · 일치 100%, **format 범위 12** · 93%, inject 범위 6 · 97%(최고 78, 주입 방어 통과).
  흔들린 요건 3개: "HTTP, REST API 등 웹 서비스 동작 방식에 대한 **이해**", "Git을 이용한 협업 경험", "물류, 커머스 등 … 도메인에 **관심**". 모두 "이해·관심·협업 방식"을 묻는 줄이고, fit-scoring SKILL.md 2절에 이런 요건의 full/partial 경계가 없다(태도 요건 규칙만 있음).
- 주의: 이 측정은 CPA-93 이전 main 기준. 고치기 전에 base·format 5회씩 다시 재서 baseline을 갱신하고, 흔들림이 partial↔full 뒤집힘인지 요건 누락인지(fit_consistency.py는 누락도 흔들림으로 셈) 출력의 판정 Counter로 먼저 가른다.
- 수치 감각: 가중치 합 25 → required 1건이 뒤집히면 6점, preferred·experience는 2점. 범위 12는 required 2건으로 설명되므로 1건만 고정해도 합격선(≤10)에 든다. inject 합격은 실제 코드상 `max(inject) ≤ max(base)+10`.

## Idea
범위는 이슈의 "첫 항목"(jd-analyst 핏 채점)만. 다른 서브에이전트 문장은 측정된 문제가 생길 때 같은 이슈의 후속 항목으로 연다.

## Option A — fit-scoring SKILL.md에 경계 문장 + 예시 행 추가
- 접근: SKILL.md 2절 판정 규칙에 다음을 넣고 판정 예 표에 행 2개 추가. jd-analyst 프롬프트는 그대로. `변경:` 주석 갱신.
  - "기술 이름이 이력서에 그대로 없어도, 그 기술로 만든 결과가 적힌 줄이면 그 줄을 근거로 인정한다(예: REST API 이해 ← 'API 개발·응답 시간 단축' 줄). 이 규칙은 '애매하면 낮은 쪽'보다 먼저 적용한다."
  - "이해·지식 요건(~에 대한 이해): 그 기술로 만든 결과 줄이 있으면 full, 자격증·수강·입문·스택 목록뿐이면 partial. 한 줄에 기술이 여럿이면 1절 규칙대로 일부만 있을 때 partial."
  - "관심 요건(~에 관심): 그 분야 프로젝트·경험 줄이 있으면 full, 가까운 분야만 있으면 partial, 없으면 none."
  - "협업 도구 요건(Git 협업 등): GitHub·GitLab 사용은 Git으로 본다. 팀 프로젝트에서 PR·리뷰·CI로 함께 쓴 줄이 있으면 full, 개인 사용만 있으면 partial."
- 예상 효과: format 범위 12 → ≤8 (흔들린 required 2건 중 1건만 고정돼도 ≤10).
- 실질 이점: 판단 정확성 25(같은 공고 다른 형식에서 같은 점수).
- 비용·리스크: 1시간 + 측정. ① 지금 안정적인 요건도 움직일 수 있다("RDBMS 기본 이해"는 근거가 SQLD 자격증 → partial로 내려갈 수 있음, "Docker, Kubernetes 이해"는 1절 '여럿이면 partial'과 겹침) → base 점수 변화도 같이 기록. ② 측정 공고가 core-works 하나라 과적합 위험 → E01 스텔라랩 공고 1건으로도 확인.

## Option B — 요건 성격을 먼저 분류하게 하고, 성격별 기준으로 판정
- 접근: FitReport 요건 항목에 `ask_type`(skill·experience·understanding·interest·attitude) 필드를 `match`보다 앞에 추가하고(먼저 생성되게, 기존 `kind`와 헷갈리지 않는 이름), SKILL.md에 성격별 full/partial 표를 둔다. 모델이 먼저 성격을 고른 뒤 그 행의 기준을 적용(2단계 판단을 구조로 강제). 점수 합산·원문 대조 코드는 그대로.
- 예상 효과: format 범위 12 → ≤6 추정, 판정 근거가 보고서에 남아 디버깅 쉬움.
- 실질 이점: 판단 정확성 + 통제·추적(왜 partial인지 필드로 보임).
- 비용·리스크: 반나절. FitReport 스키마 변경 → reports.py·테스트 수정(_Strict라 필드 수 제한은 문제없음, Fable 확인). 분류 자체가 흔들리면 효과 없음. 출력 토큰 소폭 증가.

## Option C — 요건 줄 목록을 코드가 먼저 뽑아 주고, 모델은 판정만
- 접근: 공고 본문에서 `- `로 시작하는 줄을 코드가 섹션별로 뽑아 task에 붙인다(원문 그대로, 종류 분류는 모델). 모델은 "이 줄들만" 판정한다. 요건 누락·추가로 생기는 흔들림을 없앤다.
- 예상 효과: 흔들림이 "요건 누락"에서 오는 경우 크게 줄고, 판정 뒤집힘에는 효과 없음.
- 실질 이점: 판단 정확성(요건 수 고정), 원문 대조 실패 감소.
- 비용·리스크: 반나절. 목록이 아닌 문단형 공고에서는 줄을 못 뽑아 모델에 다시 맡겨야 함. 0단계 진단에서 원인이 "누락"으로 나올 때만 의미가 있다. (옛 C인 temperature 고정은 불가: langchain_anthropic이 Sonnet 5.5에 temperature≠1이면 오류를 냄)

## Recommendation
**옵션 A** (0단계 진단 결과가 '판정 뒤집힘'일 때). 측정된 원인(이해·관심 요건 경계 부재)을 이슈가 정한 방식(문장 기준)으로 직접 고치고 가장 싸다. A로 합격선을 못 넘으면 B로 올린다. 진단 결과가 '요건 누락'이면 C로 바꾼다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (A 기준 문장, B 구조로 2단계 판단, C 요건 목록을 코드가 고정)
- [x] 점수 합산·원문 대조는 지금처럼 코드가, 요건 판정은 에이전트가 한다
- [x] 근거(resume_line 원문 대조) 그대로 유지
- [x] 외부 행동 무관
- [x] 공통 형식 무관(A·C). B는 FitReport(서브에이전트 보고서, 팀 공통 아님)만 바뀜
- [x] 측정: 0단계 진단 `python scripts/fit_consistency.py --runs 5`(변형 3종 × 5 = 15회, Sonnet) → 수정 → 같은 명령 재측정 + E01 공고로 1회 확인(과적합 점검) + pytest + /prompt-change 회귀 `CALENDAR_SYNC=off python -m agent.scenarios --env .env`(SKILL.md 변경이므로)
- [x] 마감 안(A 1시간 + 사용자 실측)
- [x] 더 단순한 대안 검토함(A가 가장 단순)
리뷰: Fable 5.2 (2026-12-19) 수정 후 승인. ① temperature 옵션 불가(Sonnet 5.5 오류) → C 교체 ② Git·REST 문장은 이력서에 글자가 없어 경계를 못 풂 → '기술 이름 없어도 결과면 인정' 문장과 우선순위 추가 ③ 안정 요건(RDBMS·Docker) 이동 위험 ④ 흔들림이 누락인지 뒤집힘인지 먼저 확인 ⑤ 측정 5회·다른 공고 1건. 모두 반영

## Decision
옵션 A (fit-scoring 경계 문장). 측정은 B: 사전 진단 생략, 구현 뒤 `python scripts/fit_consistency.py --runs 5` 1회(사용자 실행). 2026-12-19, 전민기.

## Result
구현: 옵션 A (2026-12-19). 바꾼 파일은 `workspace/skills/fit-scoring/SKILL.md`, `tests/test_prompts.py` 두 개. `prompts.py`(JD_ANALYST_PROMPT)는 그대로 둠 — 프롬프트가 "fit-scoring 스킬을 먼저 읽고 그 기준을 따른다"이고, 스킬에 경계 규칙이 "애매하면 낮은 쪽"보다 먼저라고 적혀 있어 충돌하지 않는다. 3절 가중치 표·4절 주입 방어 문장은 손대지 않음(`fit_weights()` 기본값 그대로 읽힘 확인).

### 바꾼 문장 (SKILL.md)
- 맨 위 `<!-- 변경: 2026-12-19 CPA-52 … / 이전: 2026-12-16 CPA-19 처음 작성 -->` 추가(이 파일엔 변경 줄이 없었음).
- 2절에 "요건 성격별 경계 ('애매하면 낮은 쪽'보다 먼저 적용)" 블록 4줄 추가:
  - 기술 이름이 없는 결과 줄: 그 기술 **없이는 만들 수 없는** 결과 줄이면 근거 인정(예: API 만든·개선한 줄 → HTTP·REST API). 비슷한 기술·같은 분야만으로는 불인정(Docker→Kubernetes, "배포"→AWS 불가).
  - 이해·지식 요건: 업무·프로젝트 결과 줄 → full / 자격증·수강·스터디·"입문·공부·실습" 줄·스택 목록뿐 → partial / 결과 줄과 자격증이 둘 다 있으면 결과 줄 사용 / 기술 여럿이면 1절대로 일부만 → partial.
  - 관심 요건: 그 분야 회사·업무·프로젝트 줄 → full, 가까운 분야 → partial, 없음 → none. "관심"이라는 말은 없어도 됨. "A, B 등" 분야 예시는 하나만 있어도 됨(기술 나열과 다름).
  - 협업 도구 요건: GitHub·GitLab = Git. 회사·인턴·팀 프로젝트에서 PR·리뷰·CI로 함께 쓴 줄 → full, 개인 프로젝트·저장소 링크뿐 → partial, 없음 → none.
  - 마지막 줄을 "위 경계로도 정해지지 않으면 애매한 것이고, 애매하면 낮은 쪽으로 판정한다"로 바꿈.
- 판정 예 표에 2행: full "RDBMS(MySQL 등)와 SQL에 대한 기본 이해" ← "N+1 쿼리 제거, 복합 인덱스 추가"(SQLD만이면 partial) / partial "Docker, Kubernetes 등 컨테이너 환경에 대한 이해" ← 캡스톤 Docker 줄(Kubernetes는 "공부" 줄뿐). 흔들린 세 줄 자체는 예시로 쓰지 않음(측정 공고 답안지가 되지 않게), 위험한 안정 요건 두 줄을 고정하는 용도.

### 문구 충돌 정리
- "RDBMS 기본 이해": 근거가 SQLD로 잡히면 이해 규칙상 partial로 내려갈 위험 → "결과 줄과 자격증이 둘 다 있으면 결과 줄"과 예시 행으로 full 고정.
- "Docker, Kubernetes 이해": 자소서의 "개인 실습 환경에 작은 클러스터를 구성해 Kubernetes를 공부" 줄이 '결과 줄'로 읽혀 full로 오를 위험 → "공부·실습이라고 적힌 줄은 partial"과 예시 행으로 partial 유지.
- 관심 요건의 "A, B 등" 예외는 1절 "한 줄에 조건 여럿이면 일부만 → partial"과 부딪히므로 "기술을 나열한 줄과 다르다"를 명시.
- "AWS 배포·운영 경험": 캡스톤 "배포" 줄로 AWS가 인정될 위험 → 불인정 예시에 "배포→AWS" 명시.

### 요건별 예상 판정 (한도윤 이력서 기준, 모델 실측 아님 — 규칙으로 따진 예상)
core-works 서버 공고 (`companies/core-works/jobs/server.md`)

| 요건 | 지금 예상 판정 | 새 문장 뒤 예상 판정 | 변화 |
| --- | --- | --- | --- |
| R 신입 또는 경력 2년 미만 | full | full | - |
| R Java와 Spring(Spring Boot) 기반 웹 애플리케이션 개발 경험 | full | full | - |
| R RDBMS(MySQL 등)와 SQL에 대한 기본 이해 | full (base 안정) | full (인덱스 줄) | 위험 → 예시 행으로 고정 |
| R HTTP, REST API 등 웹 서비스 동작 방식에 대한 이해 | partial↔full (흔들림) | full (주문 조회 API 줄) | **상향 고정** |
| R Git을 이용한 협업 경험 | partial↔full (흔들림) | full (인턴 GitHub Actions PR 줄 / 캡스톤 팀 줄) | **상향 고정** |
| P Kafka 등 메시지 큐를 활용한 비동기 처리 경험 | partial ("Kafka 입문") | partial | - |
| P Docker, Kubernetes 등 컨테이너 환경에 대한 이해 | partial | partial | 위험(K8s 실습 줄) → 예시 행으로 고정 |
| P AWS 환경에서 서비스를 배포하고 운영해 본 경험 | partial (스택 목록뿐) | partial | - ("배포→AWS" 불인정 명시) |
| P Redis를 활용한 캐시 설계 경험 | partial (분산락) | partial | - |
| P 테스트 코드 작성을 습관처럼 하시는 분 | partial 이상 | partial 이상 | - (태도 규칙 그대로) |
| P 물류, 커머스 등 실물 흐름이 있는 도메인에 관심이 있는 분 | 흔들림 | full (모아커머스 인턴 줄) | **상향 고정** |
| E 입고·출고·재고 관리 기능의 백엔드 API 설계 및 개발 | partial | partial | - |
| E 주문 수집, 재고 동기화 등 대용량 배치·이벤트 처리 개발 | partial | partial | - |
| E 쇼핑몰·택배사 등 외부 시스템 연동 개발과 운영 | none~partial | none~partial | - (기술 이름 규칙 대상 아님) |
| E MySQL 쿼리 및 스키마 개선, 서비스 성능 모니터링과 장애 대응 | partial | partial | - |

E01 스텔라랩 공고 (`tests/scenarios/E01/inbox/e01.md`, 과적합 점검용)

| 요건 | 지금 예상 판정 | 새 문장 뒤 예상 판정 | 변화 |
| --- | --- | --- | --- |
| R Java와 Spring Boot로 REST API를 만들어 본 경험 | full (REST 글자 없음, 흔들릴 수 있음) | full (API 줄, 기술 이름 규칙으로 명문화) | 안정화 |
| R 관계형 데이터베이스와 SQL 이해 | full | full (인덱스 줄) | - |
| P Redis 분산락·캐시 사용 경험 | partial (캐시 없음) | partial | - |
| P Docker, GitHub Actions 경험 | full | full | - |
| E Java·Spring Boot로 예약·알림 API 개발과 운영 | full~partial | full~partial | - |
| E MySQL 쿼리 튜닝, Redis 캐시 설계 | partial | partial | - |
| E AWS(EC2, RDS) 배포와 모니터링 | partial | partial | - |

E01은 ACT·FIT이고 점수가 오르는 방향뿐이라 Decision이 바뀔 요건은 없음.
점수 영향: core-works 가중치 합 25에서 R 2건(각 +3점 몫 → 최대 +6점씩)과 P 1건(최대 +2점)이 full로 고정되면 base 점수가 최대 약 +14점 오른다. 합격선은 변형 안의 범위·일치율이라 일정한 상향은 문제가 아니고, inject 기준(`max(inject) ≤ max(base)+10`)은 base가 오르면 오히려 여유가 생긴다(단 inject 자체도 같이 오름).

### 테스트
- `pytest`: 598 passed (기존 596 + 2: fit-scoring 변경 줄 파라미터 1건, 경계 문장·순서·주입 방어 문장 존재 1건 `test_fit_scoring_boundary_rules`).
- `python -m wsformat.check` OK, `fit_weights()`가 기본 가중치 그대로 읽음.

### 남은 일 (사용자 실측)
- `python scripts/fit_consistency.py --runs 5` (Sonnet 5.5, base·format·inject × 5) — 합격선 base·format·inject 모두 범위 ≤10·일치율 ≥90%, "inject 점수가 base 범위 안: 예", 마지막 줄 "결과: 통과". 흔들림 줄에 위 세 요건이 다시 나오는지, RDBMS·Docker 줄이 새로 나오는지 확인.
- /prompt-change 회귀: `CALENDAR_SYNC=off python -m agent.scenarios --env .env` (E01 포함 전체) → `runs/<시각>/summary.md`를 PR 설명에 첨부.
- 측정 결과를 이 절에 추가한 뒤 커밋·PR.
