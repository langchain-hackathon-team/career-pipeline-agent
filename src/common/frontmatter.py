"""YAML frontmatter 쓰기. 읽기는 wsformat.load.read_frontmatter."""
from __future__ import annotations

import yaml


def dump_frontmatter(meta: dict) -> str:
    """'---'로 감싼 YAML 머리말. 값에 ':' '#' 줄바꿈이 있어도 깨지지 않도록 YAML 직렬화기로 쓴다."""
    return "---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False) + "---"
