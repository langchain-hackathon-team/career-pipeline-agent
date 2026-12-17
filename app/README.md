# 화면 (CPA-24·25)

타임라인·승인 화면입니다. Streamlit 하나로 돌고, 백엔드 HTTP 서버는 없습니다. 화면이 `agent.session`(CPA-50)을 같은 프로세스에서 바로 부릅니다.

```bash
pip install -e ".[app]"
streamlit run app/streamlit_app.py
```

- **데모 모드(기본)**: 모델·키 없이 돈다. 판단은 시나리오 E01~E13 기대값을 `app/demo/mails.json`에 미리 넣어 둔 것이고, 외부 행동은 메모리에만 기록한다.
- **실제 에이전트 모드**: 사이드바에서 고른다. `.env`의 모델 키로 `workspace/`(또는 `CPA_WORKSPACE`)에서 돈다. "메일 도착"은 데모 메일을 `inbox/demo-<id>.md`로 넣고(메일 워커 흉내) `start_event`를 부른다. 판단 기준일은 사이드바(기본 `CPA_TODAY` 또는 2026-12-14).

## 화면

- 사이드바 알림 패널: 승인 대기 건수, 최근 알림. ACT(승인 요청)만 알리고 SILENT·DEFER는 알리지 않는다.
- 승인 카드: 무엇을 하려는지(행동·인자), 초안(읽기 전용), 승인 / 수정 후 승인(행동별 승인·거절, 인자 JSON) / 거절(이유). 버튼은 `resume_event(event_id, decisions)`로 이어진다.
- 타임라인: `logs/decisions.jsonl`의 판단 줄과 승인 줄(CPA-4). 구글 캘린더에 실제로 만들어진 일정은 링크를 붙인다(CPA-56).
- 침묵 기록: 알리지 않은 판단의 사유(rule·reason)와 근거(evidence).
- 구글 캘린더 일시 오류(`CalendarUnavailable`)가 나면 경고만 보여 주고 승인 대기는 남긴다. 같은 결정을 다시 보내도 중복 실행되지 않는다.

## 파일

- `streamlit_app.py`: 화면
- `backend.py`: `DemoBackend`·`LocalBackend`(같은 메서드·반환 모양)와 화면용 순수 함수
- `demo/mails.json`: 데모 메일·공고 9건과 데모 판단
