"""규칙 도구가 쓰는 workspace 공통 함수 (읽기 전용). 파일 형식은 docs/workspace-spec.md, 읽기는 wsformat.load.

workspace 위치: 함수 인자 workspace > 환경 변수 CPA_WORKSPACE > 저장소의 workspace/.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import date
from pathlib import Path
from typing import NamedTuple

from wsformat.load import read_frontmatter

DEFAULT_WORKSPACE = Path(__file__).resolve().parents[2] / "workspace"
REJECTIONS = "my/rejections.md"


def root(workspace: str | Path | None = None) -> Path:
    return Path(workspace or os.environ.get("CPA_WORKSPACE") or DEFAULT_WORKSPACE).resolve()


def resolve(rel: str, workspace: str | Path | None = None) -> Path:
    """workspace 기준 경로('inbox/e01.md', '/inbox/e01.md' 모두 허용). workspace 밖이면 ValueError."""
    base = root(workspace)
    p = (base / str(rel).strip().lstrip("/")).resolve()
    if p != base and base not in p.parents:
        raise ValueError(f"workspace 밖 경로: {rel}")
    return p


def rel(p: str) -> str:
    """팀 형식 경로: 앞 '/' 없는 workspace 기준 경로."""
    return str(p).strip().lstrip("/")


def parse_date(s: str | date) -> date:
    if isinstance(s, date):
        return s
    s = str(s).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        raise ValueError(f"날짜는 YYYY-MM-DD 여야 함: {s!r}")
    return date.fromisoformat(s)


def skill_table(name: str, workspace=None) -> dict[str, str]:
    """skills/<name>/SKILL.md 의 마크다운 표 → {첫 칸: 마지막 칸}. 스킬 표가 규칙 코드의 입력이다."""
    p = resolve(f"skills/{name}/SKILL.md", workspace)
    if not p.exists():
        return {}
    out: dict[str, str] = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or set(cells[0]) <= set("-: "):
            continue
        out.setdefault(cells[0], cells[-1])
    return out


def read_jsonl(rel_path: str, workspace=None) -> list[dict]:
    p = resolve(rel_path, workspace)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line) if line.strip() else None
        except json.JSONDecodeError:
            logging.getLogger(__name__).warning("깨진 줄을 건너뜀: %s", rel_path)
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def body_hash(body: str) -> str:
    """원문 해시: sha1 앞 12자리(spec 의 source_hash 와 같은 모양). 본문만 쓰므로 received 가 달라도 재발송은 같다."""
    return hashlib.sha1(body.encode("utf-8")).hexdigest()[:12]


def content_hash(p: Path) -> str:
    """frontmatter 를 뺀 본문의 해시. 처리된 메일의 source_hash 와 같은 방식(read_frontmatter 본문)."""
    return body_hash(read_frontmatter(p)[1])


class Rejection(NamedTuple):
    """my/rejections.md 표의 한 행: | 날짜 | 이벤트 | 거절한 행동 | 사유 |"""

    date: date
    event: str          # 이벤트 id ('inbox/e07.md'로 적힌 행도 'e07')
    action: str         # 도구 이름 (add_calendar_event · submit_application ...)
    args: dict | None   # 행동 인자(JSON). 사람이 손으로 적어 JSON 이 아닌 행은 None
    reason: str         # 사용자가 적은 사유 원문


def event_id(s: str) -> str:
    """'inbox/e07.md'·'/inbox/e07.md'·'e07' → 'e07'."""
    return re.sub(r"^inbox/|\.md$", "", rel(s))


def rejections(workspace=None) -> list[Rejection]:
    """my/rejections.md 표를 읽는다(쓰는 쪽: agent.executor.record_rejection). 파일이 없으면 빈 목록.

    날짜 칸이 YYYY-MM-DD 가 아닌 줄(제목·구분선·설명)은 건너뛴다.
    """
    p = resolve(REJECTIONS, workspace)
    if not p.is_file():
        return []
    out: list[Rejection] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[0]):
            continue
        try:
            day = date.fromisoformat(cells[0])
        except ValueError:
            continue
        name, _, raw = cells[2].partition(" ")
        try:
            args = json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError:
            args = None
        out.append(Rejection(day, event_id(cells[1]), name, args if isinstance(args, dict) else None,
                             cells[3] if len(cells) > 3 else ""))
    return out
