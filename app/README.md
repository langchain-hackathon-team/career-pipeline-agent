# 화면 (담당: 4. 화면·제출물)

타임라인과 승인 화면을 둡니다. 심사 기준에 "화면의 화려함은 가점 없음"이 있어 Streamlit처럼 빨리 만드는 도구를 권장합니다.

- 입력: `workspace/logs/decisions.jsonl`, 승인 대기 중인 interrupt
- 버튼: 승인 · 수정 · 거절 → `src/agent/replay.py`의 재개 코드 호출
- 설치: `pip install -e ".[app]"`
