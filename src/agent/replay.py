"""로컬 이벤트 재생: workspace/inbox, workspace/jobs에 들어온 파일을 하나씩 에이전트에 넣는다.

흐름: 원문 해시로 중복 확인 → agent.invoke → __interrupt__면 사용자 결정으로
Command(resume={"decisions": [...]}) 재개 → logs/decisions.jsonl에 한 줄 기록.
참고: https://docs.langchain.com/oss/python/deepagents/human-in-the-loop
"""


def handle_event(event_path: str, today: str):
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit("구현 전입니다. src/agent/replay.py의 handle_event를 채우세요.")
