---
task: CPA-56
owner: 임도유
status: approved
---

# CPA-56 구글 캘린더 연동: 승인된 일정 쓰기 + 기존 일정 가져오기

## Goal
- 완료 기준 (Linear 이슈 그대로):
  - 승인 → md와 구글 캘린더 둘 다 반영, 거절·재검증 실패 → 둘 다 반영 안 됨
  - 연동을 끄면 지금과 같이 md만 (기존 테스트 그대로 통과)
  - 가짜 클라이언트로 쓰기·실패·중복 테스트
  - README에 켜는 방법(인증 절차) 한 단락
- 따르는 기준: CPA-40 가드레일("승인 없는 캘린더 변경 금지", "실행 직전 재검증"), CPA-46 메인 툴 명세 3-1("실제 연동 후보: Google Calendar API"), CPA-43 승인 카드(바뀌는 점에 실제 캘린더 반영 표시)
- 범위 밖: Gmail 실제 발송(`send_reply`는 계속 모의), 지원 제출 자동화, 반복 일정
- 의존: PR #24(CPA-30 후속, `add_calendar_event`의 `start`·`end`·`end_date`). #24 병합 뒤 구현
- Baseline: 승인된 `add_calendar_event`는 `workspace/calendar/<YYYY>-W<ww>.md`와 `outbox/actions.jsonl`에만 모의 기록(`src/agent/executor.py::_add_calendar_event`). 실제 캘린더 반영 0건. 규칙 도구 `check_capacity`(`rules/checks.py`)와 `check_schedule`(`agent/subagents/tools.py`)는 md만 읽음

## Idea
모든 옵션의 공통 원칙:
1. **md는 남긴다.** 규칙 도구·시나리오 정답지·회귀가 `calendar/*.md`를 읽는다. md = 에이전트가 보는 사본.
2. **외부 반영은 executor 한 곳.** 에이전트 도구 본체는 지금처럼 아무것도 하지 않는다(CPA-30 구조 유지).
3. **기본은 꺼짐.** 환경 변수 `CALENDAR_SYNC`(없거나 `off`면 지금과 같음). 회귀·CI·테스트는 항상 꺼짐 또는 가짜 클라이언트.
4. **비밀은 로컬에만.** OAuth 클라이언트 JSON·토큰 파일은 레포 밖(또는 `.gitignore`된 경로)과 `.env` 경로 지정으로만. 레포·채팅·로그에 남기지 않는다.
5. **데모는 전용 캘린더.** 개인 기본 캘린더가 아니라 `GOOGLE_CALENDAR_ID`로 지정한 테스트 캘린더에만 쓴다.

옵션은 "실제 캘린더와 어디까지 연결하느냐"가 다르다.

## Option A — 최소안: .ics 파일 내보내기 (API 없음)
- 접근: 승인되면 md에 쓰는 것과 함께 `outbox/calendar/<event-id>.ics`를 만든다. 사용자가 파일을 열면 구글·애플 캘린더에 추가되고, 화면(CPA-24·25)은 "캘린더에 추가" 링크로 보여 준다. OAuth·새 의존성 없음.
- 예상 효과: 실제 캘린더 반영 0 → 사용자 클릭 1번으로 반영 가능
- 실질 이점: 실제 유용성 30(약간). 인증·비밀 관리 위험 없음, 반나절
- 비용·리스크: "직접 연결"이 아니라 사람이 한 번 더 눌러야 함. 중복 방지·실패 처리는 사용자 몫. 데모에서 자동 반영을 보여 줄 수 없음

## Option B — 균형안: 구글 캘린더 API로 쓰기만 (승인 시 자동 생성)
- 접근: `src/agent/calendar_sync.py`(새 파일)에 `CalendarClient` 인터페이스와 두 구현을 둔다.
  - `GoogleCalendarClient`: `google-api-python-client` + `google-auth-oauthlib`. 처음 한 번 설치형 앱 OAuth 동의 → 토큰을 로컬 파일에 저장(경로는 `.env`). 권한은 일정 쓰기에 필요한 최소 범위.
  - `FakeCalendarClient`: 테스트용(메모리에 기록, 실패·중복 주입 가능).
  - **executor 순서** (`_add_calendar_event`):
    1. `CalendarItem` 검증과 "같은 날·같은 회사·같은 종류" 중복 검사를 **구글 호출 전에** 끝낸다(지금은 md 쓰기 단계에 있음 → 앞으로 옮김)
    2. 구글에 생성
    3. md·outbox 기록. md 쓰기가 실패하면 방금 만든 구글 일정을 delete로 되돌리고 Refused
    - 구글이 **영구 오류**(권한 없음, 잘못된 요청, 캘린더 없음)면 `Refused("캘린더 반영 실패: …")` → 결정이 reject로 바뀌어 재개되고 md도 쓰지 않음
    - **일시 오류**(네트워크, 429·5xx, 토큰 갱신 실패)는 reject로 바꾸지 않는다. 짧게 재시도(최대 2번) 후에도 실패하면 `apply`가 예외를 올려 재개 자체를 멈추고 승인 대기를 유지(PR #12 `pending`이 그대로 남음) → 사용자 승인이 날아가지 않음
  - **중복 방지**: 구글 일정 id를 직접 지정한다. `sha256(event_id|date|kind|company)`를 base32hex(소문자 a–v·숫자 0–9)로 바꾼 문자열을 쓴다. 회사 slug 등 원문 값은 id에 드러나지 않는다. 구글 규칙: 5~1024자, 캘린더 안에서 유일(공식 문서 events 리소스 `id` 항목 확인).
    - 409(이미 있음)를 받으면 그냥 성공으로 치지 않는다. `get`으로 상태와 내용을 비교해서, 같으면 성공, 내용(제목·시간)이 다르면 `update`, 취소된(삭제된) 일정이면 다시 살려 내용을 맞춘다
  - **시간 처리**: `start`·`end`(시간대 없는 "HH:MM")는 `timeZone: Asia/Seoul`로 보낸다. 시각 없는 일정은 종일 일정(`date`), 구글의 종일 `end.date`는 배타적이라 +1일(`end_date` 기간 일정도 끝 날짜 +1일). `start`만 있고 `end`가 없으면 1시간으로 둔다
  - **구글 id 위치**: `CalendarItem`(공통 형식)은 바꾸지 않는다. 구글 일정 id·링크는 `outbox/actions.jsonl`에만 남기고, 화면은 outbox에서 "구글 캘린더에서 보기" 링크를 꺼낸다
  - **의존성·테스트**: 구글 라이브러리는 선택 의존성이라 `CALENDAR_SYNC=google`일 때만 지연 import. executor는 클라이언트를 인자로 주입받고(`apply(..., calendar=...)`), 기본값은 꺼짐(없음). 테스트·CI는 토큰 파일을 절대 읽지 않고 `FakeCalendarClient`만 쓴다
  - **승인 카드 (CPA-43)**: 연동이 켜져 있을 때 "바뀌는 점"에 "구글 캘린더(데모 캘린더)에도 추가" 한 줄. `docs/ux-journey.md` 4절 표에 이 칸의 출처를 적는다
  - **데모 토큰 만료**: 데모 전날 한 번 동의를 새로 받아 둔다. 데모 중 갱신 실패하면 일시 오류로 처리돼 승인 대기가 유지되므로, 연동을 끄고 md만으로 이어 갈 수 있다(README에 적음)
- 예상 효과: 실제 캘린더 반영 0 → 승인 1번에 자동 반영. 중복 0, 실패 시 부분 반영 0
- 실질 이점: 실제 유용성 30, 통제·추적 10(외부 반영도 executor 한 곳·로그 남음). 데모에서 "승인 → 내 캘린더에 바로 생김"을 보여 줄 수 있음
- 한계(명시): 읽기 동기화(C)가 없어서, 사용자가 구글 캘린더에 직접 넣은 일정은 `check_capacity`·`check_schedule`이 보지 못한다. 여력·충돌 판단은 여전히 md 기준
- 비용·리스크: 1일. 새 의존성 2개(`pyproject.toml`의 선택 의존성 `calendar`로 분리, 기본 설치에는 안 들어감). OAuth 동의 화면 설정이 각자 필요(README). 구글 API 지연(승인 직후 1~2초)

## Option C — 고성능안: B + 기존 일정 가져오기 (실제 일정 기준 판단)
(B 위에 쌓는 확장이라, B를 먼저 하고 다음 단계로 고르는 성격이다)
- 접근: B에 더해, 이벤트 처리 전에 구글 캘린더의 이번 주·다음 주 일정(또는 바쁨/한가함 조회 `freebusy`)을 읽어 `calendar/*.md`에 "외부 일정"으로 반영한다. 그러면 `check_capacity`·`check_schedule`이 사용자의 실제 일정 기준으로 여력·충돌을 판단한다.
  - 가져온 항목은 `source: google`로 표시하고, 다음 동기화 때 덮어쓴다(에이전트가 만든 일정과 구분).
  - 동기화는 replay·세션이 이벤트를 넣기 직전에 한 번(CPA-8·50).
- 예상 효과: B + 일정 충돌 판단(E13 핵심 데모)이 실제 캘린더 기준으로 동작
- 실질 이점: 실제 유용성·개인화 15를 가장 크게 올림
- 비용·리스크: 2일 이상. `CalendarItem`(공통 형식, `wsformat/schema.py`)에 `source`·외부 id 필드 추가 → 민기님 `check_schedule`, 호성님 정답지·`wsformat.check` 영향. 개인 일정이 md로 들어와 개인정보가 workspace에 남음(데모는 테스트 캘린더로 한정해야 함). 회귀 재현성 저하(동기화 꺼야 함). 이번 주 일정(CPA-8 12/18, CPA-9·15 12/19)과 겹쳐 마감 위험

## Recommendation
**Option B.** "승인하면 실제 캘린더에 바로 생긴다"를 보여 줄 수 있어 실제 유용성을 가장 싸게 올리고, 공통 형식(`CalendarItem`)을 건드리지 않는다. C의 읽기 동기화는 개인정보·공통 형식·회귀 재현성 비용이 커서 B가 끝나고 시간이 남으면 별도 이슈로. A는 안전하지만 "직접 연결" 요구를 채우지 못한다.

## Verify
- [x] 세 옵션이 실제로 다른 접근이다 (파일 내보내기 / API 쓰기 / API 쓰기+읽기 동기화)
- [x] 정답이 하나인 판정(날짜·중복·쿨타임·여력)은 코드가 하고, 에이전트는 맥락 판단만 한다 (에이전트 쪽 변경 없음, 외부 반영은 executor 코드)
- [x] 모든 판단에 근거 파일 경로가 남는다 (md·outbox에 구글 일정 id 기록)
- [x] 외부 행동(회신·캘린더·지원)은 승인 없이 실행되지 않는다 (executor는 승인·재검증 뒤에만 호출)
- [x] 공통 형식을 깨지 않는다 (A·B는 `CalendarItem` 그대로, 구글 id는 outbox에만. C만 공통 형식 변경)
- [x] 측정 방법: 가짜 클라이언트 단위 테스트(승인→생성, 거절→없음, 재검증·중복 실패→구글 호출 없음, 영구 오류→md 없음·reject, 일시 오류→승인 대기 유지, md 실패→구글 delete, 같은 승인 두 번→1건, 409+내용 다름→update, 삭제된 일정→복구, 종일·기간·시각 없는 끝 시간 변환), 연동 꺼짐 시 기존 테스트 전부 통과, 데모 캘린더로 수동 확인 1회
- [x] 마감 안에 끝난다 (B 1일: CPA-8·9·15 뒤 12/20 이전. C는 위험)
- [x] 더 단순한 대안을 검토했다 (A)
리뷰: Plan 서브에이전트(2026-12-16). 지적 모두 반영
  1. C는 B의 확장 → C 설명에 명시
  2. 구글 생성 뒤 md 단계 실패 시 고아 일정 → 검증·중복 검사를 구글 호출 앞으로, md 실패 시 delete로 되돌림
  3. 409를 무조건 성공 처리하면 수정·삭제를 놓침, id에 slug 노출 → get 비교 후 update·복구, id는 sha256→base32hex
  4. 시간대·종일·배타적 end·끝 시간 없음, 일시 오류를 reject로 바꾸면 승인 유실 → Asia/Seoul, +1일, 기본 1시간, 영구/일시 오류 구분(일시 오류는 승인 대기 유지)
  5. 지연 import·주입식 클라이언트, 구글 id 위치 미정, 승인 카드 범위, 토큰 만료 데모 대응, 읽기 없음 한계 → 모두 B 접근·한계에 명시

## Decision
Option B (구글 캘린더 API로 쓰기). 2026-12-16, 임도유 선택("실제 구글 캘린더에 연동해 보고 싶다" → B 진행 요청). OAuth 클라이언트(데스크톱 앱, `calendar.events`)와 데모 캘린더는 임도유가 직접 만듦. PR #24 위에 쌓음(#24 먼저 병합)

## Result
- `src/agent/calendar_sync.py`: `GoogleCalendarClient`(지연 import, 설치형 OAuth, 토큰 `chmod 600`, 409→`AlreadyExists`, 429·5xx·네트워크·토큰 갱신 실패→`CalendarUnavailable`(2번 재시도), 그 밖→`CalendarRefused`), `FakeCalendarClient`, `google_event_id`(sha256→base32hex), `to_google_body`(Asia/Seoul, 종일 +1일, 끝 없음 1시간), `upsert`(409면 get 비교 → 다르거나 취소면 update), `from_env`(`CALENDAR_SYNC=google`)
- `executor.apply(..., calendar=)`: 기본은 환경 변수. `_add_calendar_event`는 검증·중복 → 구글 → md 순서, md 실패 시 구글 delete. `CalendarUnavailable`은 그대로 올려 승인 대기 유지
- 재실행 안전: outbox에 행동 key(이벤트·도구·인자 해시)를 남겨 같은 승인은 한 번만 실행(일시 오류 뒤 재시도 대비). 기존 테스트 2개를 "같은 승인 두 번 → 한 번 반영, 다른 이벤트의 같은 일정·지원 → 거부"로 바꿈
- 테스트: 228 → 243 passed (`tests/test_calendar_sync.py` 15개). `tests/conftest.py`가 모든 테스트에서 `CALENDAR_SYNC`를 지움(셸에 켜 둬도 실제 캘린더 안 부름, 확인함)
- 문서: README "구글 캘린더 연동" 절, `.env.example`, `pyproject.toml` 선택 의존성 `calendar`, `requirements.lock.txt` 추가분, `docs/ux-journey.md` 승인 카드 "바뀌는 점"
- 실제 확인(2026-12-16, 팀 해커톤 계정의 데모 캘린더): 첫 로그인 → 승인된 일정 1건 생성(12/18 14:00~15:00, Asia/Seoul 그대로), 같은 승인 다시 실행 → 구글 호출 없이 "이미 실행", 같은 일정 다시 넣기(실제 409) → 내용 같아 그대로 둠. 토큰 파일 `-rw-------`
- 남은 것: 세션 API(PR #12)는 `CalendarUnavailable`을 503으로 돌려주면 좋음(호성님)
