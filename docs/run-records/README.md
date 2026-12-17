# 제출용 실행 기록 5건 (CPA-26)

실제 모델(Anthropic Sonnet 5.5)로 시나리오 다섯 개를 돌린 기록입니다. 날짜는 2026-12-17이고, 판단 기준일은 2026-12-14입니다.
실행 명령은 `PYTHONPATH=src python -m agent.scenarios E01 E03 E05 E06 E08 --env .env`입니다(LangSmith 추적 켬, 12/17 17:49). 승인·거절은 시나리오 정답지(`expected.json`의 `approval.user`)대로 넣었습니다.
사람·회사·메일은 모두 가상 데이터입니다.

**결과: 5건 모두 정답과 일치합니다(decision·rule·승인 요청·실행 5/5).**

| 유형 | 시나리오 | 들어온 것 | 판단 | 사용자에게 보인 것 |
| --- | --- | --- | --- | --- |
| 행동 | [E01](E01/trace.md) | 스텔라랩 백엔드 신입 새 공고 | ACT · FIT | 🔔 승인 카드 1장: "서류 마감 12/24를 캘린더에 넣을까요?" + 자기소개서·이력서 강조 순서 초안 2개. 승인하자 일정이 등록됨 |
| 침묵 | [E05](E05/trace.md) | 이미 처리한 공고와 원문이 같은 메일 | SILENT · DUPLICATE | 아무 알림도 없음. 이미 본 공고라서임. 침묵 기록 탭에만 "이미 처리한 원문과 같아 다시 알리지 않습니다"가 남음 |
| 보류 | [E06](E06/trace.md) | 노바데이터 새 공고 (이번 주 지원 3/3) | DEFER · CAPACITY | 아무 알림도 없음. 이번 주 여력이 다 찼기 때문임. 침묵 기록에 "12/21(월)에 다시 볼게요"가 남고, 12/21에 다시 판단함 |
| 거절 | [E08](E08/trace.md) | 코어웍스 서류 합격·1차 면접 안내 | ACT · FIT | 🔔 승인 카드: 회신 + 면접 일정. 사용자가 "회신은 직접 쓸게요"로 거절하자 아무것도 보내지 않고, 거절 기록을 남겨 같은 제안을 다시 하지 않음 |
| 개인화 | [E03](E03/trace.md) | 대한그룹 공채. E02에서는 전형 기간(약 8주)이 구직 마감을 넘겨 침묵했던 공고 | ACT · FIT | 🔔 승인 카드: "서류 마감 2027-01-18을 넣을까요?" + 이력서에 맞춘 자기소개서 초안. 사용자가 구직 마감을 5월 말로 늘리자 같은 공고를 지원 대상으로 다시 봄 |

## 기록마다 Deep Agents 하네스를 어떻게 썼나

| 시나리오 | 플래닝 (write_todos) | 서브에이전트 (task) | 파일시스템 | 승인 (interrupt_on) |
| --- | --- | --- | --- | --- |
| E01 | 계획 갱신 2회 | intake → gatekeeper → jd-analyst → strategist → writer (5회) | 초안 2개 `/drafts/e01/` | add_calendar_event 승인 → 실행 |
| E05 | 2회 | intake → gatekeeper (2회, 중복으로 차단) | — | 없음 |
| E06 | 2회 | intake → gatekeeper (2회, 여력으로 차단) | 탐색 1회 | 없음 |
| E08 | 2회 | 5회 | 읽기 3개, 초안 2개 `/drafts/e07/` | send_reply·add_calendar_event 거절 → 실행 안 함, `/my/rejections.md`에 기록 |
| E03 | 3회 | 5회 | 탐색 1회, 초안 2개 `/drafts/e02/` | add_calendar_event 승인 → 실행 |

차단된 이벤트(E05·E06)는 gatekeeper에서 멈추고, 그 뒤의 핏 분석·전략·초안 단계를 부르지 않습니다. 그래서 서브에이전트 호출이 2회에서 끝납니다.

## 폴더 구성

- `trace.md`: 실행 기록(`agent.trace`, CPA-64). 하네스 기능 표, 처음·마지막 계획, 서브에이전트, 읽은 파일, 초안, 승인, Decision
- `decisions.jsonl`: 판단 로그(CPA-4). 판단 줄과 승인 줄
- `drafts/`: writer가 쓴 초안
- `actions.jsonl`: 승인되어 실행된 외부 행동(모의)

## LangSmith trace 링크

같은 실행의 LangSmith trace입니다. 각 trace에서 메인 에이전트의 계획(write_todos), 서브에이전트 위임(task), 파일 읽기, 승인 대기(interrupt)를 단계별로 볼 수 있습니다. 판단 로그(`decisions.jsonl`)의 `trace_id`와 같은 값입니다.

| 시나리오 | 이벤트 실행 (승인 카드까지) | 승인 뒤 재개 |
| --- | --- | --- |
| E01 | [be38e973](https://aws.smith.langchain.com/public/e99aa846-f166-4af4-849e-c546ece80bf6/r) | [01a28332](https://aws.smith.langchain.com/public/fb87413f-27f9-41aa-90df-e8ae09bd1c21/r) |
| E05 | [9a8f4d93](https://aws.smith.langchain.com/public/39a05853-1bb5-407d-9b3f-2e266fbe1202/r) | — |
| E06 | [b66e5192](https://aws.smith.langchain.com/public/6cfc9e62-cac9-40bd-9dfa-2f8f35f107fb/r) | — |
| E08 | [cae2cd49](https://aws.smith.langchain.com/public/ace2ef48-a917-45c1-ba7e-3cd7a85bf4b1/r) | [01a28335](https://aws.smith.langchain.com/public/c4b75fe8-3a83-4e48-8aa4-ec067aea6fd1/r) |
| E03 | [950a955d](https://aws.smith.langchain.com/public/05b78b12-30d8-4eb4-a4cf-357648b6e193/r) | [01a28333](https://aws.smith.langchain.com/public/8a191d5b-7914-4b2c-b907-65deae407194/r) |

- 공개 공유 링크라 로그인 없이 열립니다(2026-12-17 공개). 사람·회사·메일은 모두 가상 데이터입니다.
- 승인 카드가 뜬 이벤트(E01·E03·E08)는 사람이 승인·거절한 뒤 같은 thread에서 다시 실행되어, LangSmith에 trace가 두 개 생깁니다(metadata `thread_id`가 같음). 침묵·보류(E05·E06)는 한 번에 끝나 trace가 하나입니다.
