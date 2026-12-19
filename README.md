# 취준 파이프라인 비서 (Career Pipeline Agent)

2026 LangChain Personal Agent Hackathon 출품작입니다.

"구직 마감일까지 목표 직무 1곳 합격"에서 거꾸로 계산해, 지금 해야 할 지원만 골라 맞춤 초안과 함께 승인을 요청하고 나머지에는 침묵하는 LangChain Deep Agents 기반 개인 비서입니다.

- 작품명: **패스포트 (PassPort)**: 서류·면접 합격(Pass)으로 가는 여권 · 팀명: 알아서할게
- 기술 스택: LangChain Deep Agents (파일시스템 백엔드, 서브에이전트, 스킬, `interrupt_on` 승인), LangSmith
- 제출 마감: 2026-12-21 (월) 20:00

## 빠른 시작 (처음 보는 분)

Python 3.12 이상(권장 3.13), 저장소 루트에서 실행합니다. 1번은 API 키가 없어도 됩니다. 고정 버전(`requirements.lock.txt`)의 numpy 등이 3.12 이상만 지원해 3.11에서는 설치가 실패합니다.

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -c requirements.lock.txt -e ".[dev,app]"
pytest                                                 # 모델을 부르지 않는 테스트 (1분 안쪽)
```

1. **화면 보기 (키 없이, 데모 모드):** `streamlit run app/streamlit_app.py`
   사이드바에서 "새로 도착할 메일·공고"를 고르고 **메일 도착**을 누르면, 판단 결과와 승인 카드가 뜹니다. 승인 대기 탭에서 승인·수정·거절을 해 볼 수 있고, 카드의 "에이전트가 한 일"에서 계획·서브에이전트·근거 파일을 봅니다. 데모 모드의 판단은 미리 실행해 둔 결과입니다.
2. **실제 모델로 회귀 시나리오 채점:** `.env.example`을 `.env`로 복사하고 `ANTHROPIC_API_KEY`를 넣은 뒤
   `python -m agent.scenarios --env .env` (시나리오 14개, 10~15분, API 비용 발생). 결과는 `runs/<시각>/summary.md`에 정답과 나란히 표로 남습니다.
3. **예제 inbox 재생:** `workspace/inbox/`는 처음에 비어 있으니, 시나리오의 메일을 하나 넣고 재생합니다(키 필요).
   `cp tests/scenarios/E07/inbox/*.md workspace/inbox/ && python -m agent.replay --workspace workspace --today 2026-12-14`
   Windows(명령 프롬프트): `copy tests\scenarios\E07\inbox\*.md workspace\inbox\` 후 같은 재생 명령. 처음 상태로 되돌리기도 아래 `git` 명령 그대로 됩니다.
   승인 요청은 모두 승인한 것으로 처리하고(거절은 `--reject "이유"`), 회신·지원은 `workspace/outbox/`에 기록만 하는 모의 실행입니다. 재생은 `workspace/`의 파일을 옮기므로, 처음 상태로 되돌리려면 `git restore workspace && git clean -fdx workspace`.

구글 캘린더·Gmail 연동은 선택이며 기본은 꺼져 있습니다(아래 각 절). LangSmith 추적은 기본으로 꺼져 있고, `.env`에 `LANGSMITH_API_KEY`를 넣고 `LANGSMITH_TRACING=true`로 바꾸면 켜집니다.

## 폴더 구조와 작업 영역

```
career-pipeline-agent/
├─ src/
│  ├─ agent/       에이전트 조립·실행 (메인, 서브에이전트, 이벤트 재생, 이력서 변환 에이전트)
│  ├─ rules/       결정적 판단 코드 (침묵 규칙, 목표 역산, 판단 결과 형식)
│  ├─ ingest/      이력서 원본(PDF·Word·한글) 추출·개인정보 가림·md 렌더링
│  └─ wsformat/    workspace 파일 형식 (스키마, 로더, 검사)
├─ workspace/      에이전트가 읽고 쓰는 가상 데이터 (Deep Agent의 "/")
├─ data/           가상 지원자 이력서 원본과 정답지 (변환기 입력)
├─ tests/          단위 테스트, scenarios/ E01–E14 회귀 시나리오
├─ app/            타임라인·승인 화면
├─ plans/          이슈별 plan 문서 (옵션 3개 → 검증 → 결정 → 결과)
└─ docs/           workspace 형식 명세, 설계·UX 문서
```

| 경로 | 역할 | 주요 파일 | 영역 (Linear 라벨) |
| --- | --- | --- | --- |
| `src/agent/` | `create_deep_agent`로 메인 에이전트와 서브에이전트를 조립하고, 이벤트를 넣어 실행·승인 재개·기록한다 | `build.py`, `replay.py`, `profile_builder.py` | 코어 |
| `src/rules/` | 정답이 하나인 판단을 LLM 없이 계산한다. 서브에이전트가 도구로 호출한다 | `checks.py`(check_*), `pace.py`(compute_pace), `schemas.py`(Decision·GateResult) | 판단규칙 |
| `src/ingest/` | 지원자 이력서 파일에서 텍스트를 뽑고 연락처를 가린 뒤 `resume.md`로 렌더링한다 (`python -m ingest`) | `extract.py`, `privacy.py`, `schema.py`, `render.py` | 데이터 |
| `src/wsformat/` | workspace 파일의 frontmatter 스키마와 로더. 규칙 도구·채점 코드가 이것으로 읽는다 (`python -m wsformat.check`) | `schema.py`, `load.py`, `check.py` | 데이터 |
| `workspace/` | 에이전트의 기억이자 작업대. 목표·이력서, 회사별 공고·지원·메일, 새 이벤트, 일정, 스킬, 초안, 로그 | [workspace/README.md](workspace/README.md) | 데이터 |
| `data/` | 가상 지원자 이력서 원본 3건과 정답지, 생성 스크립트 | [data/README.md](data/README.md) | 데이터 |
| `tests/` | 단위 테스트와 E01–E14 회귀 시나리오(입력 이벤트, overlay, 기대 Decision) | `test_*.py`, `scenarios/` | 판단규칙·데이터 |
| `app/` | 판단 타임라인과 승인·거절 화면 | `README.md` | 제출물 |
| `plans/` | 이슈별 plan 문서. 옵션 3개를 비교·검증하고 결정과 결과를 남긴다 | [plans/README.md](plans/README.md), `TEMPLATE.md` | 모두 |
| `docs/` | workspace 형식 명세, 설계·UX 문서 | `workspace-spec.md` | 공통 |

영역은 작업 범위이지 담당자가 아닙니다. 에이전트 아키텍처·파이프라인과 공통 형식은 4명이 회의(CPA-5)에서 함께 정하고, 나머지 Linear 이슈는 각자 원하는 것을 가져갑니다. 자세한 규칙은 [팀 역할 분담](https://claude.ai/artifact/UTcw8ajpsFrnJr52eSeAA2) 문서의 "이슈 가져가기 규칙"에 있습니다.

## 시작하기

위 "빠른 시작"(venv + pip)이 기본입니다. conda를 쓴다면 아래처럼 `job-agent`(Python 3.13) 환경을 만들어도 됩니다. 저장소 루트에서 실행합니다.

```bash
conda env create -f environment.yml    # 처음 한 번
conda activate job-agent
copy .env.example .env                 # Windows (macOS·Linux: cp). API 키 입력
python -m wsformat.check               # workspace 형식 확인
pytest                                 # 모델 호출 없는 테스트
```

- 의존성은 `pyproject.toml`(하한), 고정 버전은 `requirements.lock.txt`에 있습니다. 라이브러리를 바꾸면 `conda env update -f environment.yml --prune`.
- conda 없이: `python -m venv .venv` → 활성화 → `pip install -c requirements.lock.txt -e ".[dev,app]"`.

| 묶음 | 라이브러리 | 용도 |
| --- | --- | --- |
| 에이전트 | deepagents, langgraph, langchain, langchain-anthropic | Deep Agent, 서브에이전트, 승인, Claude 호출 |
| 추적 | langsmith | 실행 trace (`.env`의 LANGSMITH_*, `python -m agent.replay --env .env`) |
| 형식 | pydantic, pyyaml, python-dotenv | Decision·Resume·workspace 스키마, frontmatter, `.env` |
| 이력서 | pypdf, python-docx, olefile | PDF·Word·한글 텍스트 추출 |
| app | streamlit | 타임라인·승인 화면 |
| dev | pytest, reportlab | 테스트, `data/generators` PDF 생성 |
| calendar (선택) | google-api-python-client, google-auth-oauthlib | 승인된 일정을 구글 캘린더에도 만들기 (CPA-56) |

### workspace 형식 (CPA-2)

폴더 구조와 파일별 필드는 [docs/workspace-spec.md](docs/workspace-spec.md)에 있습니다. workspace 파일을 고친 뒤에는 검사를 돌립니다.

```bash
python -m wsformat.check            # 문제가 있으면 "경로: 필드: 이유"를 출력하고 exit 1
```

### 이력서 가져오기 (CPA-45)

지원자 이력서(`.pdf`, `.docx`, `.hwp`, `.hwpx`)를 `workspace/my/resume.md`(사실 정보)와 `workspace/my/essays.md`(자기소개서 원문)로 바꿉니다. 원본 파일은 `workspace/` 밖에 두고, 연락처·이메일·주민번호는 모델에 보내기 전에 가립니다. 변환 에이전트(`profile-builder`)는 workspace를 읽기만 하고, 파일 저장은 코드가 합니다.

```bash
python -m ingest ~/Documents/내이력서.hwp            # → workspace/my/resume.md
python -m ingest 이력서.pdf -o /tmp/resume.md          # 출력 경로 지정
python -m ingest 이력서.docx --text-only               # 모델 없이 추출 텍스트만 확인
```

### 구글 캘린더 연동 (CPA-56, 선택)

기본은 꺼져 있고, 승인된 일정은 `workspace/calendar/*.md`에만 기록됩니다. 켜면 승인된 `add_calendar_event`가 **데모 캘린더**에도 만들어집니다. 외부 반영은 승인 뒤 `src/agent/executor.py`에서만 하고, 테스트는 항상 꺼진 상태로 돕니다.

1. Google Cloud 콘솔에서 Google Calendar API를 켜고, OAuth 동의 화면(대상: 외부, 게시 상태: 테스트, 범위: `.../auth/calendar.events`)과 **데스크톱 앱** OAuth 클라이언트를 만든다. 쓸 구글 계정을 **테스트 사용자**에 추가한다.
2. 클라이언트 JSON을 레포 밖에 둔다: `~/.config/cpa/google-oauth-client.json` (`chmod 600`). 레포·채팅에 올리지 않는다.
3. 구글 캘린더에 데모용 캘린더를 만들고 `설정 → 캘린더 통합 → 캘린더 ID`를 복사한다.
4. `pip install -c requirements.lock.txt -e ".[calendar]"` 후 `.env`에 `CALENDAR_SYNC=google`, `GOOGLE_CALENDAR_ID=...`를 넣는다.
5. 처음 실행할 때 브라우저 로그인 창이 뜨면 동의한다. 토큰은 `~/.config/cpa/google-token.json`에 저장된다(공유 금지). 테스트 모드 토큰은 기간이 지나면 만료되므로 데모 전날 한 번 다시 로그인해 둔다.

구글이 일시 오류(네트워크, 5xx, 토큰 만료)를 내면 실행을 거부하지 않고 승인 대기를 유지하므로, 문제를 고친 뒤 같은 승인을 다시 보내면 됩니다(한 번만 반영). 연동을 끄면(`CALENDAR_SYNC=`) md만으로 계속할 수 있습니다. 사용자가 구글 캘린더에 직접 넣은 일정은 아직 여력·충돌 판단에 들어가지 않습니다.

### Gmail 채용 메일 가져오기 (CPA-63, 선택, 읽기 전용)

데모 계정의 **지정 라벨** 메일만 `workspace/inbox/gm-<메시지 id>.md`로 가져옵니다. 처리(판단·승인)는 이벤트 재생이나 화면이 그대로 합니다. 범위는 `gmail.readonly` 하나라 메일을 보내거나 지우지 않습니다. 본문의 주민번호·이메일·전화번호는 저장하기 전에 가리고(보낸 사람·제목은 그대로), 가져온 파일은 git이 무시합니다.

1. 캘린더 연동과 같은 OAuth 클라이언트를 씁니다. Google Cloud 콘솔에서 **Gmail API**를 켜고, 동의 화면 범위에 `.../auth/gmail.readonly`를 추가합니다.
2. 데모 계정 Gmail에서 라벨(예: `채용`)을 만들고 가져올 메일에 붙입니다.
3. `pip install -c requirements.lock.txt -e ".[calendar]"` 후 `.env`에 `GMAIL_IMPORT=on`, `GMAIL_LABEL=채용`을 넣습니다.
4. 실행합니다. 처음 한 번 브라우저 로그인 창이 뜨면 데모 계정으로 동의합니다. 토큰은 캘린더와 따로 `~/.config/cpa/gmail-token.json`에 저장됩니다(공유 금지).

```bash
python -m agent.gmail_import --env .env            # 라벨 메일 → inbox (이미 있거나 처리한 메일은 건너뜀)
```

가져온 뒤에는 이벤트 재생이나 화면으로 처리합니다. 스팸함 메일은 읽지 않으니, 테스트 메일이 스팸으로 가면 "스팸 아님"으로 옮긴 뒤 라벨을 붙이세요.

### 실행 방법 (이벤트 재생)

1. 설치: `pip install -c requirements.lock.txt -e ".[dev,app]"` (위 "시작하기")
2. `.env`: `.env.example`을 복사해 `ANTHROPIC_API_KEY`를 넣습니다. `AGENT_MODEL`을 비우면 `anthropic:claude-sonnet-5-5`
3. inbox 이벤트 재생: `workspace/inbox/`는 비어 있으니 `tests/scenarios/<E번호>/inbox/*.md`를 복사해 넣습니다(예: E07 면접 안내). 예제 데이터는 2026-12-14 주 기준이라 기준일을 꼭 넣습니다. `.env`는 자동으로 읽습니다(`--env`로 경로 지정)

```bash
python -m agent.replay --workspace workspace --today 2026-12-14            # 승인 요청은 모두 승인
python -m agent.replay --workspace workspace --today 2026-12-14 --reject "직접 할게요"
python -m agent.scenarios --env .env                                        # 회귀 시나리오 E01–E14 일괄 채점
```

   - 이벤트마다 `logs/decisions.jsonl`(판단 로그), `logs/runs/<이벤트 id>.md`(계획·서브에이전트·근거·승인 실행 기록), `outbox/actions.jsonl`(모의 실행)이 남습니다
   - 같은 원문은 에이전트를 부르지 않고 침묵합니다. 모델 오류가 나면 그 이벤트만 보류(DEFER)로 남고 다음날 다시 처리합니다
4. 화면: `streamlit run app/streamlit_app.py`

## 협업 규칙

- `main`에 직접 푸시하지 않고 PR로 병합합니다. 통합은 회의에서 정한 통합 당번이 매일 저녁에 합니다.
- 작업을 시작하기 전에 Linear 이슈에 본인을 담당자로 지정합니다. 한 사람이 동시에 In Progress로 두는 이슈는 2개까지입니다.
- 코드·프롬프트·스킬·설계 작업은 구현 전에 `plans/<CPA-번호>.md`를 씁니다 ([plans/README.md](plans/README.md)). 옵션 3개 중 하나를 고르고(`status: approved`) 구현하며, plan 파일은 구현과 같은 PR에 넣습니다. Claude Code에서는 `/plan-gate CPA-번호`로 같은 절차를 밟습니다.
- 판단 결과·workspace 파일·규칙 도구·로그 형식을 바꾸려면 역할 분담 문서를 먼저 고치고 알립니다.
- `.env`와 실제 개인정보(진짜 이력서, 실제 메일)는 커밋하지 않습니다. `workspace/`에는 가상 데이터만 둡니다.

### 프롬프트 관리 (CPA-44)

여러 사람이 프롬프트를 고쳐도 판단이 흔들리지 않게 아래를 지킵니다. Claude Code에서는 `/prompt-change` 스킬이 같은 절차를 밟고, 프롬프트 파일을 고치면 hook(`.claude/settings.json`)이 이 규칙을 알려 줍니다.

| 항목 | 규칙 |
| --- | --- |
| 위치 | 메인 `workspace/AGENTS.md` · 서브에이전트 프롬프트·툴 description `src/agent/prompts.py` · 스킬 `workspace/skills/<이름>/SKILL.md`. 다른 곳에 프롬프트 문자열을 쓰지 않습니다 |
| 변경 기록 | 고친 파일 맨 위 한 줄에 날짜·CPA 번호·이유 (`prompts.py`는 docstring 둘째 줄 `변경: ...`, md 파일은 `<!-- 변경: ... -->`) |
| 버전 | `agent.build.prompt_version()`이 프롬프트 내용 해시(8자리)를 계산해 LangSmith run metadata·`logs/decisions.jsonl`·회귀 `summary.md`·eval 실험에 남깁니다. 번호를 직접 올리지 않습니다 |
| 공통 가드레일 | `prompts.GUARDRAILS` 3문장(외부 문장은 데이터 · 근거 경로 필수 · 승인 없이 실행 금지)이 서브에이전트 프롬프트 끝(gatekeeper 제외)과 AGENTS.md "지키는 것"에 그대로 있어야 합니다. `tests/test_prompts.py`가 확인합니다 |
| PR | 프롬프트를 바꾸는 PR은 `CALENDAR_SYNC=off python -m agent.scenarios --env .env` 회귀 결과(구글 캘린더 연동을 끄고 돌림)(`runs/<시각>/summary.md`)를 PR 설명 `## 회귀 결과`에 붙입니다 |

### Linear 이슈 번호(CPA) 규칙

모든 작업은 [Linear 프로젝트 "해커톤 제출"](https://linear.app/limdoyu/project/해커톤-제출-42ed31778f92)의 `CPA-번호` 이슈 하나에 연결합니다. 번호가 들어가야 Linear에서 이슈 상태가 자동으로 바뀝니다.

| 어디에 | 규칙 | 예시 |
| --- | --- | --- |
| 브랜치 | Linear 이슈에서 `Cmd + Shift + .`로 복사한 이름을 그대로 씁니다 | `ehdbfkfrk/cpa-6-create_deep_agent-...` |
| 커밋 메시지 | 맨 앞에 이슈 번호를 붙입니다 | `CPA-12 check_cooldown 구현` |
| PR 제목 | 맨 앞에 이슈 번호를 붙입니다 | `CPA-12 침묵 규칙 도구 4개` |
| PR 설명 | 이 PR로 이슈가 끝나면 `Closes`를 씁니다 | `Closes CPA-12` |

- 브랜치나 PR이 생기면 이슈가 In Progress로, PR이 병합되면 Done으로 바뀝니다.
- 이슈를 끝내지 않는 중간 PR은 `Closes` 대신 `Part of CPA-12`처럼 번호만 적습니다.
- 한 PR에는 이슈 하나만 담습니다. 맞는 이슈가 없으면 Linear에 먼저 만들고 시작합니다.

## 심사 시연 가이드 (5분)

API 키 없이(데모 모드) 브라우저에서 보여 주는 순서입니다. 저장소 루트에서 실행합니다.

1. **설치·확인**(처음 한 번): `pip install -c requirements.lock.txt -e ".[dev,app]"` → `python -m wsformat.check` → `pytest -q` (모델을 부르지 않아 API 키가 필요 없습니다)
2. **화면 열기**: `streamlit run app/streamlit_app.py` → 랜딩에서 **데모로 시작하기**
3. **E07 먼저 도착**: 사이드바 "새로 도착할 메일·공고"에서 `E07 · [코어웍스] 서류 전형 합격 및 1차 면접 일정 안내`를 고르고 **메일 도착** → 승인 카드(회신 보내기 + 캘린더 일정), 초안, "에이전트가 한 일"(계획 · 서브에이전트 · 근거)을 보여 줍니다.
   - 여러 건을 한 번에 보려면 **남은 메일 전부 도착**을 누릅니다. 승인이 필요한 메일은 승인 대기 탭에, 나머지는 "알림 제외 내역"에 규칙·근거와 함께 남습니다.
   - E13(일정 조율) 카드를 따로 보려면 사이드바 **처음부터**를 누르고 E13을 먼저 도착시킵니다(E07과 E13은 원문이 같아 함께 도착하면 나중 쪽은 중복으로 알림 제외).
4. **승인·거절 체험**: 카드의 "2건 승인하고 보내기" / "수정 후 승인"(날짜·받는 사람 등은 고칠 수 있고 초안 파일 경로는 잠김) / "거절…" → 타임라인과 "알림 제외 내역"(규칙 칩 필터, "다시 봐요" 배지)을 확인합니다.
5. **실제 에이전트 모드(선택)**: 켜기 전에 Anthropic workspace의 **API 사용 한도·크레딧**이 남아 있는지 확인하세요. 한도가 소진되면 화면에 한국어 안내가 뜨고, 데모 모드는 그대로 볼 수 있습니다. 판단 기준일은 사이드바 "판단 기준일"(기본 2026-12-14)에서 바꿉니다.
6. **되돌리기**: 실제 에이전트 모드와 `agent.replay`는 `workspace/` 파일을 바꿉니다(데모 모드는 바꾸지 않음). 처음 상태로 되돌리려면 `git restore workspace && git clean -fdx workspace`.

## 관련 문서

- [해커톤 기획안](https://claude.ai/artifact/E9UeKqJmh2WBT7ZyNuzAZj)
- [설계안 (Deep Agents 설명, 코드 뼈대, 평가 시나리오)](https://claude.ai/artifact/TmZGVN7w9R741dFF9sR2w5)
- [팀 역할 분담](https://claude.ai/artifact/UTcw8ajpsFrnJr52eSeAA2)
- [대회 페이지](https://aifactory.space/ko/competitions/9326)
- [Deep Agents 문서](https://docs.langchain.com/oss/python/deepagents/overview)
