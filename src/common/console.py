"""명령 출력 인코딩 (CPA-106).

한국어 Windows의 콘솔·파이프 출력은 cp949라서, `—`·`→`·이모지 같은 글자를 print하면
UnicodeEncodeError로 명령이 죽는다. 명령 진입점(main) 맨 앞에서 부른다.
"""
from __future__ import annotations

import sys


def use_utf8_output() -> None:
    """stdout·stderr 인코딩이 UTF-8이 아니면 UTF-8로 바꾼다. 표현할 수 없는 글자는 대체 문자로 쓴다."""
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, "encoding", None) or "").lower().replace("-", "").replace("_", "")
        if enc != "utf8" and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):   # 이미 닫혔거나 바꿀 수 없는 스트림은 그대로 둔다
                pass
