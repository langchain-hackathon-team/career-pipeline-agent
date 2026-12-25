"""워크스페이스 화면(처음 설정)의 읽기·저장 (CPA-132, plans/CPA-132.md). 모델을 부르지 않는다.

- guess_posting: 붙여 넣은 공고 글에서 회사·직무·마감·전형 기간을 규칙으로 읽어 확인 화면의 칸을 채운다. 못 찾은 값은 비운다.
- save_setup: 사용자가 확인 화면에서 확정한 값을 my/goal.md, companies/<slug>/, my/resume.md·essays.md에 쓴다.
  전부 스키마로 검증한 뒤 쓰고, 쓰는 중에 실패하면 이미 쓴 파일을 되돌린다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from common.frontmatter import dump_frontmatter
from rules.checks import find_company, norm_company
from rules.workspace import body_hash
from wsformat.load import load_companies, read_frontmatter
from wsformat.schema import Company, Goal, Job

DEFAULT_CONFIDENCE = 0.8   # 화면에서 묻지 않는 값. 기존 goal.md가 있으면 그 값을 그대로 둔다
GOAL_BODY = "# 구직 목표\n\n마감일까지 목표 직무 1곳 합격. 값은 위 frontmatter가 원본이고, 이 본문은 설명용입니다.\n"

_DATE = re.compile(r"(?:(20\d{2})\s*[-./년]\s*)?(\d{1,2})\s*[-./월]\s*(\d{1,2})(?!\d)")
_DEADLINE_LINE = re.compile(r"마감|접수\s*기간|지원\s*기간|모집\s*기간|서류\s*접수")
_NOT_DEADLINE = re.compile(r"발표|면접|입사")
_WEEKS = re.compile(r"(?:(\d{1,2})\s*[~∼-]\s*)?(\d{1,2})\s*주(?!\s*(?:년|일|\d))")
_LABEL = r"^\s*[-*•]?\s*(?:{})\s*[:：]\s*(.+)$"
_COMPANY = re.compile(_LABEL.format("회사명?|기업명?"), re.M)
_ROLE = re.compile(_LABEL.format(r"모집\s*(?:부문|직무|분야)|직무|포지션"), re.M)


@dataclass
class Posting:
    """확인 화면의 공고 한 건. deadline이 None이면 상시 채용."""

    body: str
    company: str = ""
    role: str = ""
    deadline: date | None = None
    process_weeks: int | None = None


@dataclass
class SaveResult:
    jobs: list[str] = field(default_factory=list)      # 새로 등록한 공고 경로
    skipped: list[str] = field(default_factory=list)   # 원문이 같은 공고가 이미 있어 건너뜀


def is_url_only(text: str) -> bool:
    words = text.split()
    return bool(words) and all(re.match(r"(?:https?://|www\.)", w) for w in words)


def _find_deadline(text: str, today: date) -> date | None:
    for line in text.splitlines():
        if not _DEADLINE_LINE.search(line) or _NOT_DEADLINE.search(line):
            continue
        found = []
        year = None
        for m in _DATE.finditer(line):
            year = int(m.group(1)) if m.group(1) else year   # "2026.12.20 ~ 12.27"은 앞 연도를 잇는다
            try:
                d = date(year or today.year, int(m.group(2)), int(m.group(3)))
                if year is None and d < today:   # 연도가 없고 이미 지난 날이면 다음 해
                    d = d.replace(year=d.year + 1)
                elif not m.group(1) and found and d < found[-1]:   # 해를 넘기는 기간
                    d = d.replace(year=d.year + 1)
            except ValueError:
                continue
            found.append(d)
        if found:
            return found[-1]   # 기간이면 끝 날짜
    return None


def guess_posting(text: str, today: date) -> Posting:
    """공고 글 → 확인 화면의 초깃값. 확실하지 않으면 비워 두고 사용자가 채운다."""
    text = text.replace("\r\n", "\n").strip()
    first = next((x.strip(" #*") for x in text.splitlines() if x.strip(" #*")), "")
    head = re.match(r"\[([^\]]+)\]\s*(.*)", first)
    company = head.group(1).strip() if head else ""
    role = head.group(2) if head else ""
    if m := _COMPANY.search(text):
        company = m.group(1).strip()
    if m := _ROLE.search(text):
        role = m.group(1)
    role = re.sub(r"\s*(?:신규\s*)?(?:채용\s*공고|채용|모집\s*공고|모집|공고)\s*$", "", role.strip())
    weeks = None
    for line in text.splitlines():
        if "전형" in line and (m := _WEEKS.search(line)):
            weeks = int(m.group(2))   # "3~4주"는 상한 (CPA-74와 같은 기준)
            break
    return Posting(body=text, company=company[:80], role=role[:80], deadline=_find_deadline(text, today), process_weeks=weeks)


def _file(model, body: str) -> str:
    return dump_frontmatter(model.model_dump(mode="json")) + "\n\n" + body.strip("\n") + "\n"


def _goal(workspace: Path, roles: list[str], deadline: date, weekly_capacity: int, today: date) -> str:
    roles = list(dict.fromkeys(r.strip() for r in roles if r.strip()))
    if not roles:
        raise ValueError("지원 직무를 하나 이상 넣어 주세요.")
    if deadline <= today:
        raise ValueError("구직 마감일은 오늘보다 뒤여야 해요.")
    path = workspace / "my" / "goal.md"
    meta, body = read_frontmatter(path) if path.is_file() else (
        {"confidence_target": DEFAULT_CONFIDENCE, "started_at": today}, GOAL_BODY)
    goal = Goal(**{**meta, "target_role": roles[0], "adjacent_roles": roles[1:], "job_search_deadline": deadline,
                   "weekly_capacity": weekly_capacity})
    return _file(goal, body)


def save_setup(workspace: Path, *, roles: list[str], deadline: date, weekly_capacity: int, postings: list[Posting],
               today: date, resume_files: dict[str, str] | None = None) -> SaveResult:
    """확정한 설정을 저장한다. resume_files는 {"resume.md": 내용, "essays.md": 내용}(둘 다 있어야 함)."""
    workspace = Path(workspace)
    out = SaveResult()
    files: dict[Path, str] = {workspace / "my" / "goal.md": _goal(workspace, roles, deadline, weekly_capacity, today)}
    if resume_files:
        if set(resume_files) != {"resume.md", "essays.md"}:
            raise ValueError("이력서와 자기소개서 파일은 함께 저장해야 해요.")
        files.update({workspace / "my" / name: text for name, text in resume_files.items()})

    known = {j.source_hash for c in load_companies(workspace).values() for j in c.jobs.values() if j.source_hash}
    new_slugs: dict[str, str] = {}   # 이번에 처음 넣는 회사 (같은 회사 공고 여러 건이면 폴더 하나)
    for n, p in enumerate(postings, 1):
        company, role = p.company.strip(), p.role.strip()
        if not company or not role or not p.body.strip():
            raise ValueError(f"{n}번째 공고의 회사와 직무를 채워 주세요.")
        if p.deadline and p.deadline < today:
            raise ValueError(f"{company} 공고는 마감이 지났어요. 날짜를 확인하거나 목록에서 빼 주세요.")
        body = p.body.strip() + "\n"
        digest = body_hash(body)
        if digest in known:
            out.skipped.append(f"{company} {role}")
            continue
        known.add(digest)
        found = find_company(company, workspace)
        slug = found.slug if found else new_slugs.get(norm_company(company))
        if slug is None:
            slug = new_slugs[norm_company(company)] = f"co-{digest}"
            files[workspace / "companies" / slug / "company.md"] = _file(Company(name=company), f"# {company}")
        job = Job(title=f"{company} {role}", role=role, posted=None, deadline=p.deadline, process_weeks=p.process_weeks,
                  status="open", source_hash=digest)
        path = workspace / "companies" / slug / "jobs" / f"paste-{digest}.md"
        files[path] = _file(job, body)
        out.jobs.append(path.relative_to(workspace).as_posix())
    _write_all(files)
    return out


def _write_all(files: dict[Path, str]) -> None:
    before = {p: p.read_bytes() if p.is_file() else None for p in files}
    new_dirs = {d for p in files for d in p.parents if not d.exists()}
    try:
        for p, text in files.items():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
    except OSError:
        for p, old in before.items():
            if old is None:
                p.unlink(missing_ok=True)
            else:
                p.write_bytes(old)
        for d in sorted(new_dirs, key=lambda x: len(x.parts), reverse=True):   # 빈 회사 폴더도 형식 오류라 지운다
            if d.is_dir():
                d.rmdir()
        raise
