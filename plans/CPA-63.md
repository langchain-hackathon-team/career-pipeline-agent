---
task: CPA-63
owner: 임도유
status: approved
---

# CPA-63 Gmail 채용 메일 가져오기 (읽기 전용) + 본문 mask_pii

## Goal
- 완료 기준 (Linear 이슈 그대로)
  - 가짜 클라이언트 테스트: 라벨 필터, 가림, 중복 건너뜀, 꺼짐 기본값
  - 실제 데모 계정에서 메일 1건 가져오기 확인
  - 가린 본문으로 E07·E12 판단이 그대로인지
- 따르는 결정: CPA-59(읽기만, `gmail.readonly`), CPA-60(가져올 때 본문 전체에 `mask_pii`, frontmatter는 그대로), CPA-40(승인 없는 외부 행동 금지: 이 기능은 읽기만 해서 해당 없음)
- Baseline (2026-12-17 main)
  - 이벤트는 `workspace/inbox/*.md`(가상 메일)로만 들어온다. `session.save_event`가 InboxEvent frontmatter + 본문으로 저장한다
  - 구글 OAuth: CPA-56의 데스크톱 클라이언트·테스트 사용자·데모 계정이 있다. 토큰은 `calendar.events` 범위만 (`~/.config/cpa/google-token.json`)
  - `mask_pii`(`src/ingest/privacy.py`)는 주민번호·이메일·전화번호를 가린다. 이력서 가져오기에서만 쓴다
  - **주의:** `workspace/inbox/`는 git 무시 대상이 아니다. 실제 메일이 레포에 커밋될 수 있다

## Idea
1. `src/agent/gmail_import.py`: Gmail 클라이언트(실제·가짜), 메일 → InboxEvent 변환, 가림, 저장
   - 조회: `users.messages.list(userId="me", labelIds=[<지정 라벨>])` → `messages.get(format="full")`. 헤더 From·Subject·Date, 본문은 text/plain 파트(없으면 text/html을 글자만)
   - 변환: `kind: mail`, `received`(Date 헤더, 한국 시간 날짜), `sender`(From 주소), `subject`, `company`(From 표시 이름 또는 도메인으로 `find_company`, 못 찾으면 표시 이름)
   - 가림: 본문에만 `mask_pii`. frontmatter(sender·subject)는 그대로 (회신 받는 사람은 frontmatter `sender`에서 가져오므로 판단·회신에 영향 없음)
   - 중복: 이벤트 id = `gm-<Gmail 메시지 id>`. 이미 inbox에 있거나, 가린 본문 해시가 `logs/seen.jsonl`에 있으면 건너뜀
   - 인증: CPA-56 OAuth 클라이언트 재사용, 범위 `gmail.readonly`만. 토큰은 캘린더와 분리(`~/.config/cpa/gmail-token.json`) → 캘린더 토큰을 건드리지 않고, 메일 읽기 권한을 따로 끌 수 있음
   - 기본 꺼짐: `GMAIL_IMPORT=on`과 `GMAIL_LABEL`이 있을 때만 실제 클라이언트. 테스트는 가짜만(`conftest`에서 끔)
2. `.gitignore`에 `workspace/inbox/gm-*.md` 추가: 실제 메일이 커밋되지 않게
3. `.env.example`에 `GMAIL_IMPORT`, `GMAIL_LABEL`, `GMAIL_TOKEN_FILE` 추가

## Option A — 가져오기 명령만 (최소안)
- 접근: `python -m agent.gmail_import --label 채용 [--workspace workspace]`를 사람이 실행하면 새 메일이 inbox에 들어간다. 처리는 기존 재생(`python -m agent.replay`)이나 화면이 그대로 한다
- 예상 효과: 실제 데모 계정 메일이 기존 흐름(판단·승인·실행 기록)에 그대로 들어감. 모델 판단 코드는 바뀌지 않음
- 실질 이점: 실제 유용성 30(가상 메일이 아니라 실제 메일함에서 동작), 설명서·영상에 "실제 Gmail에서 온 메일" 장면
- 비용·리스크: 반나절. 데모 계정 OAuth 재동의 1회(브라우저). 공용 파일 변경은 `.gitignore`·`.env.example`뿐

## Option B — 재생·화면이 처리 전에 자동으로 가져오기 (균형안)
- 접근: A + `replay_inbox` 시작 시 `GMAIL_IMPORT=on`이면 먼저 가져오기, 화면 사이드바에 "메일 확인" 버튼
- 예상 효과: 명령 하나(또는 버튼 하나)로 가져오기 → 판단까지
- 실질 이점: A + 데모 흐름이 자연스러움
- 비용·리스크: 1일. 화면(`app/`, 호성님 코드)과 재생 흐름을 바꿔서 팀 동의가 필요하고, #31·#34·#35가 아직 머지 전이라 충돌 위험

## Option C — 실시간 감시 (고성능안)
- 접근: Gmail `users.watch` + Pub/Sub 푸시로 새 메일이 오면 바로 가져와 처리
- 예상 효과: 진짜 "묻지 않아도 알아채는" 비서
- 실질 이점: 실제 유용성 인상
- 비용·리스크: 2일 이상. 구글 클라우드 Pub/Sub와 공개 엔드포인트가 필요하고, 재현 검증(심사)에서 다른 사람이 따라 하기 어려움. 대회는 로컬 이벤트 재생도 똑같이 인정

## Recommendation
Option A. 결정(CPA-59·60)을 그대로 구현하는 가장 작은 단위이고, 팀원 코드와 열린 PR을 건드리지 않는다. 자동 가져오기(B)는 #31·#34·#35가 머지된 뒤 필요하면 붙인다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (A 수동 명령 / B 재생·화면에 붙임 / C 실시간 푸시)
- [x] 정답이 하나인 판정은 코드가 한다 (변환·가림·중복은 코드, 판단은 기존 에이전트)
- [x] 모든 판단에 근거 파일 경로가 남는다 (가져온 메일도 inbox 파일이라 기존과 같음)
- [x] 외부 행동은 승인 없이 실행되지 않는다 (읽기만, `gmail.readonly`)
- [x] 공통 형식을 깨지 않는다 (InboxEvent 형식 그대로, `save_event` 재사용). 공용 파일 변경은 `.gitignore`·`.env.example`
- [x] 측정 방법: 가짜 클라이언트 단위 테스트 + 데모 계정 실제 1건 + 가린 본문으로 E07·E12 실제 모델 실행
- [x] 마감 안에 끝난다 (반나절)
- [x] 더 단순한 대안을 검토했다 (A가 가장 단순)
- [x] 개인정보: 데모 계정 메일만 쓴다. 가린 본문만 디스크에 저장하고, 원문은 저장하지 않는다
리뷰: 아직 없음 (PR 리뷰로 받음)

## Decision
Option A (가져오기 명령만). 2026-12-17, 임도유 선택. 원래 12/19 뒤 예정이었으나 앞당김

## Result
2026-12-17, Option A 구현.

- `src/agent/gmail_import.py`: `python -m agent.gmail_import` (라벨 지정, `--max`, `--env`). 실제·가짜 클라이언트, text/plain 우선(없으면 HTML 글자만), 첨부 무시, 본문 `mask_pii`, 중복(inbox에 있음 / seen.jsonl 해시) 건너뜀, 기본 꺼짐
- `.gitignore`: `workspace/inbox/gm-*.md` (가져온 실제 메일은 커밋되지 않음). `.env.example`·README에 설정 추가
- 단위 테스트 7개 (`tests/test_gmail_import.py`): 라벨 필터, 가림, 중복, HTML·빈 메일, 모르는 회사, 없는 라벨·최대 개수, 꺼짐 기본값, 재생이 가져온 이벤트를 집는지. 전체 280 passed
- 가린 본문으로 실제 모델(Sonnet 5.5): E07 ACT·FIT 회신+일정 승인·실행, 회신 받는 사람 `recruit@core-works.example` 그대로 / E12 SILENT·NO_CHANGE. 2/2 정답 (시나리오 메일에서 바뀐 곳은 서명의 이메일 1곳씩)
- 실제 데모 계정: 라벨 `채용` 메일 1건 → `inbox/gm-<id>.md` 저장, 전화번호 `[전화번호]`로 가려짐, `wsformat.check` OK, 두 번째 실행은 "이미 있음"으로 건너뜀. 토큰은 `~/.config/cpa/gmail-token.json` (캘린더와 분리)
- 발견: 테스트 메일이 처음엔 데모 계정 스팸함에 들어가 라벨이 붙지 않았다. 스팸함은 읽지 않으므로 0건이 정상. README에 남김
- 한계: 회사 이름은 보낸 사람 표시 이름에서 가져와서, 개인 계정이 보낸 메일이면 그 사람 이름이 들어간다. 자동 가져오기(재생·화면)는 Option B로 남김
