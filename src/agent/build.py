"""Deep Agent 생성. 설계안의 '에이전트 생성' 코드를 기준으로 채운다.

참고: https://docs.langchain.com/oss/python/deepagents/customization
"""
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[2] / "workspace"


def build_agent():
    """create_deep_agent에 아래를 연결해 돌려준다.

    - backend: FilesystemBackend(root_dir=WORKSPACE, virtual_mode=True)
    - memory: ["/AGENTS.md"]
    - skills: ["/skills/"]
    - subagents: gatekeeper, jd-analyst, strategist, writer
    - tools: send_reply, add_calendar_event, submit_application (모두 interrupt_on)
    - response_format: rules.schemas.Decision
    - checkpointer: 승인 재개에 필수
    """
    raise NotImplementedError
