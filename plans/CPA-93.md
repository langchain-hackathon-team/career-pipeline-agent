---
task: CPA-93
owner: Addie Lee
status: approved
---

# CPA-93 서브에이전트에 관련 파일만 넘기기 (범위 축소: 현황 요약·끝난 지원 보관 제외)

## Goal
- 완료 기준 (Linear 이슈 그대로): 장기 시나리오 후반 날짜의 평균 입력 토큰이 초반과 비슷함(CPA-89 지표), `python -m wsformat.check` 통과, 회귀 유지.
- 범위 (12/18 결정): "관련 파일만 골라 서브에이전트에 넘기기"만 합니다.
  - "끝난 지원 보관"은 뺍니다. 회사 수가 입력 토큰에 영향이 없었습니다.
  - "현황 요약 파일"도 뺍니다. 메인이 직접 읽는 양이 거의 없어 대신할 읽기가 없고, CPA-92 plan에서 오히려 +0.3~0.6k로 추정됐습니다.
  - CPA-94는 보류(Backlog)입니다.
- 따르는 기준: CPA-88 장기 운용 문맥 증가 방지, CPA-89 지표, CPA-92 패턴(`MainToolFilter`)
- Baseline (L1H, CPA-90·91·92 머지 뒤 main `2cf7c88`, `runs/eval/2차-20261218/merged-L1H`):
  - 전체 토큰 6.17M. 메인 호출당 평균 입력 15,340 (238회, 입력의 61%).
  - 서브에이전트는 271회로 입력의 39%입니다.

    | 서브에이전트 | 입력 비중 | 호출 | 호출당 평균 | 호출 수 / 위임 1회 |
    | --- | --- | --- | --- | --- |
    | intake | 15% | 107 | 8,445 | 3.1 |
    | writer | 13% | 60 | 13,039 | 4.6 |
    | gatekeeper | 5% | 68 | 4,549 | 2.0 |
    | strategist | 3% | 18 | 10,658 | 2.0 |
    | jd-analyst | 2% | 18 | 8,111 | 2.0 |

  - 오프라인으로 잰 첫 요청(가짜 모델, `tests/test_main_overhead.py`와 같은 어림)을 보면, 모든 서브에이전트가 파일 도구 7개 명세를 받습니다. 그중 읽기 전용 서브에이전트가 쓰지 않는 `write_file`·`edit_file`·`delete`·`glob`·`grep`가 어림 1,650토큰입니다. CPA-92에서 어림 3.6k가 실제 4.5k였으므로, 실제로는 호출당 약 2.0k입니다. gatekeeper는 시스템 프롬프트가 126토큰뿐이라 첫 요청의 대부분이 이 명세입니다.
  - L1H trace의 `read_file` 155회 중 다음이 매번 같은 파일입니다.
    - 이벤트 원문 57회
    - `/my/resume.md` 18회, `/my/preferences.md` 13회, `/my/goal.md` 9회, `/my/essays.md` 8회
    - 스킬 SKILL.md 22회
    - intake는 회사 slug를 맞추려고 `ls /companies/`를 부릅니다(54회 중 대부분).
  - 이 읽기 한 턴마다 그때까지의 문맥 전체가 다시 전송됩니다.

## Idea
서브에이전트 입력은 두 가지로 줄일 수 있습니다.
1. **고정분:** 쓰지 않는 도구 명세를 뺍니다. CPA-92의 `MainToolFilter`를 서브에이전트별 숨김 목록으로 재사용합니다.
2. **읽기 턴:** 매번 같은 파일을 코드가 골라 첫 메시지에 붙여, 읽기 턴을 없앱니다.

## Option A — 쓰지 않는 도구 명세를 서브에이전트에서 숨김 (고정분)
- 접근:
  - `guard.MainToolFilter`를 서브에이전트에도 씁니다. 이름을 `ToolFilter`로 바꾸고 `hidden`을 인자로 받습니다.
  - 각 `spec()`의 `middleware`에 숨김 목록을 넣습니다.

    | 서브에이전트 | 숨기는 도구 |
    | --- | --- |
    | intake | `write_file`·`edit_file`·`delete`·`glob`·`grep` |
    | gatekeeper | 위 5개 + `ls`·`read_file` (run_gate만 씀) |
    | jd-analyst·strategist | 위 5개 |
    | writer | `delete`·`glob`·`grep` (`write_file`·`edit_file`은 초안 쓰기에 필요) |

  - 권한(`READ_ONLY`/`DRAFTS_ONLY`)은 그대로 두어 두 번째 방어선으로 남깁니다.
  - 숨긴 도구를 부르면 서브에이전트용 거부 문구(`prompts.SUBAGENT_TOOL_HIDDEN`, "이 도구는 쓸 수 없다, read_file로 읽어라")를 돌려줍니다.
- 예상 효과:
  - 읽기 전용 서브에이전트는 호출당 약 −2.0k, writer는 약 −1.5k입니다.
  - L1H 기준으로 211회 × 2.0k + 60회 × 1.5k ≈ **−0.5M(전체 6.17M의 −8%)**, 서브에이전트 호출당 평균 8.6k → 약 6.7k입니다.
  - 판정 문장은 바뀌지 않습니다.
  - 지표(`input_tokens`)는 캐시 읽기를 포함합니다. 서브에이전트 프롬프트도 캐시되므로 실제 요금 절감은 −8%보다 작습니다.
- 실질 이점: 작업 완수(비용·지연)가 좋아집니다. 판정에는 영향이 없을 것으로 봅니다(같은 프롬프트, 같은 도구 결과).
- 비용·리스크:
  - 작업은 1–2시간입니다. 기존 패턴과 테스트를 재사용합니다.
  - 리스크: 서브에이전트가 숨긴 `grep`·`glob`으로 찾던 경우가 있습니다. L1H에서 `grep` 20회, `glob` 6회였습니다. 이때는 거부 메시지를 받고 `read_file`로 돌아갑니다. 메인에서 같은 방식으로 문제가 없었습니다(CPA-92 E01–E14 14/14).

## Option B — 매번 읽는 파일을 코드가 첫 메시지에 붙임 (읽기 턴)
- 접근:
  - 서브에이전트마다 "항상 읽는 파일" 목록을 둡니다. `before_agent` 훅이 위임 메시지에서 이벤트 경로(`/inbox/*.md`)를 찾아, 그 파일 내용을 첫 메시지 뒤에 붙입니다.

    | 서브에이전트 | 붙이는 내용 |
    | --- | --- |
    | intake | 이벤트 원문 + `/companies/` 폴더 이름 목록 |
    | jd-analyst | 이벤트 원문 + `resume.md` + fit-scoring SKILL.md |
    | strategist | `goal.md` + pace-strategy SKILL.md |
    | writer | 이벤트 원문 + `resume.md`·`essays.md`·`preferences.md` |
    | gatekeeper | 없음 (run_gate가 파일을 직접 읽음) |

  - 프롬프트에는 "첫 메시지에 붙은 파일은 다시 읽지 않는다"를 추가합니다(/prompt-change).
- 예상 효과:
  - 읽기 턴이 줄어 위임 1회당 호출이 intake 3.1 → 약 1.5, jd-analyst·strategist 2 → 1, writer 4.6 → 약 3이 됩니다.
  - L1H 기준 약 −0.7M(−11%)입니다. 다만 붙인 파일 내용은 호출마다 실리므로, 남는 호출의 입력은 조금 늘어납니다.
- 실질 이점: 작업 완수(지연이 줄어 이벤트당 턴이 감소)가 좋아집니다. intake가 `ls`로 회사 slug를 추측하던 단계가 목록 대조로 바뀌어, 회사 slug 오판이 줄 수 있습니다.
- 비용·리스크:
  - 작업은 반나절이고, 프롬프트 변경 절차와 E01–E14 회귀가 필요합니다.
  - 리스크 1: 서브에이전트 프롬프트 4개를 바꿔 판정 문장이 달라질 수 있습니다.
  - 리스크 2: 이벤트 원문이 intake 외 서브에이전트에도 코드로 붙습니다. 지금도 jd-analyst·writer는 원문을 직접 읽으므로 E12 노출면은 같습니다.
  - 리스크 3: 어느 파일이 "항상 필요한지"가 이벤트 종류마다 다릅니다(예: 면접 메일에는 essays가 불필요). 목록이 틀리면 오히려 늘어납니다.

## Option C — A + B
- 접근: A의 도구 숨김과 B의 파일 첨부를 함께 합니다.
- 예상 효과: 약 −1.1M(−18%), 서브에이전트 호출당 평균과 호출 수가 함께 줄어듭니다.
- 실질 이점: A + B
- 비용·리스크: B의 리스크와 작업 시간을 그대로 집니다. 마감(이슈 12/20, 제출 12/21)까지 L1H를 두 번(구현 뒤, 문제 시 재측정) 돌릴 여유가 빠듯합니다. 약 6M 토큰 × 2회입니다.

## Recommendation
**옵션 A.**
- 기대 효과(−0.5M)가 B(−0.7M)와 크게 다르지 않습니다.
- 판정 문장과 프롬프트를 바꾸지 않습니다. CPA-92에서 이미 검증한 패턴을 서브에이전트에 넓히는 것뿐이라, 마감 전 회귀 위험이 가장 작습니다.
- B는 이벤트 종류별 파일 목록을 정해야 하고 프롬프트 4개를 고쳐야 합니다. 효과도 붙인 파일이 호출마다 실리는 만큼 상쇄됩니다. A 결과를 본 뒤 writer(입력 13%, 위임당 4.6회)에 대해서만 B를 따로 검토합니다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다: A는 도구 명세(고정분), B는 파일 읽기 턴(가변분), C는 둘 다
- [x] 정답이 하나인 판정은 코드가 하고, 에이전트는 맥락 판단만 한다: 판정 로직 변경 없음
- [x] 모든 판단에 근거 파일 경로가 남는다: A는 evidence 경로를 바꾸지 않음. B는 붙인 파일 경로를 evidence에 그대로 쓰게 해야 함(EvidenceRequired 유지)
- [x] 외부 행동은 승인 없이 실행되지 않는다: 승인 도구는 메인에만 있고 변경 없음
- [x] 공통 형식(Decision, workspace 파일, 규칙 도구, 판단 로그)을 깨지 않는다: workspace 형식·스키마 변경 없음. A는 `wsformat`을 건드리지 않음
- [x] 측정 방법: 오프라인 첫 요청 크기(`tests/test_main_overhead.py` 방식으로 서브에이전트별), pytest, E01–E14, L1H `-k 1 --no-judge`로 서브에이전트 호출당 평균·전체 토큰을 merged-L1H와 비교
- [x] 마감 안에 끝난다: A는 12/19 안에 구현과 L1H 1회
- [x] 더 단순한 대안을 검토했다: 서브에이전트 모델을 전부 Haiku로 바꾸는 안은 비용은 줄지만 토큰은 줄지 않고 판정 품질이 바뀌어 제외
리뷰: Plan 서브에이전트(12/18)
- (1) 서브에이전트 spec의 `middleware`는 기본 Filesystem 미들웨어 안쪽에 붙으므로(deepagents graph.py `_apply_custom_middleware`), `wrap_model_call` 필터로 도구 명세를 뺄 수 있다. → 확인, A 그대로.
- (2) 숨길 도구를 지시하는 프롬프트·SKILL.md는 없다. 다만 거부 문구 `MAIN_TOOL_HIDDEN`은 "task로 맡겨라"라는 메인용 문장이라 서브에이전트용 문구가 따로 필요하다. → 반영: `prompts.SUBAGENT_TOOL_HIDDEN` 추가.
- (3) 서브에이전트에도 프롬프트 캐싱이 붙어 있어 줄어드는 몫은 주로 캐시 읽기다. CPA-89 지표(`usage_metadata.input_tokens`)는 캐시 읽기를 포함하므로 지표상 −0.5M은 맞지만, 실제 비용 절감은 그보다 작다. → 예상 효과에 명시.
- 대안: 4개는 spec에 `FilesystemMiddleware(tools=[...])`를 넣어 빌드 때부터 빼고, gatekeeper만 필터. → 이 방식은 기본 미들웨어를 이름으로 교체하는 데 기대므로, 다섯 개를 같은 `ToolFilter` 한 방식으로 통일한다(CPA-92와 같은 패턴, 테스트 재사용).

## Decision
옵션 A, 2026-12-18, Addie Lee. A를 먼저 하고, B(파일 첨부)는 A 결과를 본 뒤 전민기 담당 Linear 이슈로 남긴다.

## Result
구현 (옵션 A):
- `src/agent/guard.py`: `MainToolFilter`를 `ToolFilter(hidden, message)`로 일반화. 서브에이전트용 숨김 목록 `UNUSED_FILE_TOOLS`·`GATEKEEPER_HIDDEN_TOOLS`·`WRITER_HIDDEN_TOOLS` 추가. 메인은 그대로 `MAIN_HIDDEN_TOOLS`.
- `src/agent/subagents/{intake,gatekeeper,jd_analyst,strategist,writer}.py`: spec `middleware` 맨 앞에 `ToolFilter(...)`. 권한(`READ_ONLY`/`DRAFTS_ONLY`)은 그대로.
- `src/agent/prompts.py`: `SUBAGENT_TOOL_HIDDEN`(서브에이전트용 거부 문장) 추가, `변경:` 줄 갱신. 판정 문장 변경 없음.

오프라인 첫 요청 (`pytest tests/test_main_overhead.py -s`, 글자 수):
| 서브에이전트 | 전 | 후 | 남은 파일 도구 |
| --- | --- | --- | --- |
| gatekeeper | 9,728 | 1,046 (−89%) | 없음 (run_gate만) |
| intake | 12,372 | 5,762 (−53%) | ls·read_file |
| jd-analyst | 12,953 | 6,343 (−51%) | ls·read_file |
| strategist | 15,862 | 9,252 (−42%) | ls·read_file |
| writer | 16,979 | 12,183 (−28%) | ls·read_file·write_file·edit_file |

테스트:
- `pytest -q`: 570 passed (새 6건: 서브에이전트별 남은 파일 도구 5건, 숨긴 도구 호출 거부 1건)
- `python -m wsformat.check`: OK
- `CALENDAR_SYNC=off python -m agent.scenarios`: **E01–E14 decision·rule·requests·executed 14/14** (`runs/20261218-225338`). E12 SILENT NO_CHANGE, E14 SILENT USER_REJECTED

L1H (`-k 1 --no-judge`, `runs/eval/l1h-cpa93/20261218-225338`): **24단계(01a–20a)까지 측정, 21a부터는 workspace API 사용 한도 소진으로 중단**(400 "workspace API usage limits"). 같은 24단계를 머지 후 main(`runs/eval/2차-20261218/merged-L1H`)과 비교:
| 호출당 평균 입력 | 머지 후 main | CPA-93 | 차이 |
| --- | --- | --- | --- |
| intake | 8,424 (68회) | 6,268 (75회) | −2,156 |
| gatekeeper | 4,533 (44회) | 1,524 (45회) | −3,009 (−66%) |
| jd-analyst | 8,109 (8회) | 5,800 (8회) | −2,309 |
| strategist | 10,634 (8회) | 8,425 (8회) | −2,209 |
| writer | 13,122 (37회) | 11,229 (39회) | −1,893 |
| **서브에이전트 전체** | **8,532 (165회)** | **6,231 (175회)** | **−2,301 (−27%)** |
| 메인 (변경 없음) | 15,054 | 15,137 | +83 |
- 같은 24단계 전체 토큰 3.78M → 3.50M(−7%). 서브에이전트 입력 합 1.41M → 1.09M.
- 예상(서브에이전트 호출당 8.6k → 약 6.7k, 전체 −8%)과 맞음. 36단계 전체로 늘리면 약 −0.45M.
- 판정은 24단계 중 1개만 다름(12a DEFER CAPACITY → DEFER INSUFFICIENT_EVIDENCE, 둘 다 DEFER). 숨긴 도구(grep·glob·delete)는 24단계 동안 한 번도 호출되지 않음(머지 후 main은 36단계에 grep 20·glob 6회). 그 자리를 read_file·ls가 대신함.
- 승인 후 거절 3건은 마감 일정 start=end(CPA-101, 기존 문제).
- 남은 12단계는 한도가 풀린 뒤 다시 돌려 채운다. 옵션 B(파일 첨부)는 별도 이슈(전민기)로 넘긴다.
