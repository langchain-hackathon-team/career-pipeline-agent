"""workspace 전체 형식 검사. 사용법: python -m wsformat.check [workspace 경로]

문제를 모두 모아 '경로: 필드: 이유'로 출력하고, 하나라도 있으면 exit 1.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from pydantic import BaseModel, ValidationError

from common.console import use_utf8_output

from .load import DEFAULT_ROOT, FormatError, read_frontmatter
from .schema import (SLUG, Application, CalendarWeek, Company, EssaysMeta, Goal, InboxEvent, Job, Mail,
                     ResumeMeta)

_MAIL_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-[0-9a-f]{8}$")
_WEEK_NAME = re.compile(r"^(\d{4})-W(\d{2})$")


def _validate(path: Path, model: type[BaseModel], errors: list[str], root: Path) -> BaseModel | None:
    name = path.relative_to(root).as_posix()
    try:
        meta, _ = read_frontmatter(path)
        return model(**meta)
    except FormatError as e:
        errors.append(f"{name}: {e.message}")
    except ValidationError as e:
        for err in e.errors():
            loc = ".".join(str(x) for x in err["loc"]) or "(전체)"
            errors.append(f"{name}: {loc}: {err['msg']}")
    return None


def check(root: Path = DEFAULT_ROOT) -> list[str]:
    errors: list[str] = []
    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731

    # 필수 파일
    for need, model in (("my/goal.md", Goal), ("my/resume.md", ResumeMeta), ("my/essays.md", EssaysMeta)):
        if (root / need).exists():
            _validate(root / need, model, errors, root)
        else:
            errors.append(f"{need}: 파일이 없습니다")
    if not (root / "AGENTS.md").exists():
        errors.append("AGENTS.md: 파일이 없습니다")

    # 회사 폴더
    for folder in sorted((root / "companies").glob("*/")) if (root / "companies").is_dir() else []:
        if not re.match(SLUG, folder.name):
            errors.append(f"{rel(folder)}: 폴더 이름은 영문 kebab-case여야 합니다")
        if not (folder / "company.md").exists():
            errors.append(f"{rel(folder)}/company.md: 파일이 없습니다")
        else:
            _validate(folder / "company.md", Company, errors, root)
        jobs = {p.stem for p in (folder / "jobs").glob("*.md")}
        for p in sorted((folder / "jobs").glob("*.md")):
            if not re.match(SLUG, p.stem):
                errors.append(f"{rel(p)}: 파일 이름은 영문 kebab-case여야 합니다")
            _validate(p, Job, errors, root)
        for p in sorted((folder / "applications").glob("*.md")):
            _validate(p, Application, errors, root)
            if p.stem not in jobs:
                errors.append(f"{rel(p)}: 같은 이름의 jobs/{p.stem}.md가 없습니다")
        for p in sorted((folder / "mail").glob("*.md")):
            if not _MAIL_NAME.match(p.stem):
                errors.append(f"{rel(p)}: 파일 이름은 YYYY-MM-DD-<hash8>.md여야 합니다")
            mail = _validate(p, Mail, errors, root)
            if mail and mail.job_id and mail.job_id not in jobs:
                errors.append(f"{rel(p)}: job_id: jobs/{mail.job_id}.md가 없습니다")

    # 처리 전 이벤트
    for p in sorted((root / "inbox").glob("*.md")):
        _validate(p, InboxEvent, errors, root)

    # 주간 일정: 파일 이름의 ISO 주와 week_start가 맞아야 한다
    for p in sorted((root / "calendar").glob("*.md")):
        m = _WEEK_NAME.match(p.stem)
        if not m:
            errors.append(f"{rel(p)}: 파일 이름은 YYYY-Www.md여야 합니다")
            continue
        week = _validate(p, CalendarWeek, errors, root)
        if week:
            y, w, d = week.week_start.isocalendar()
            if (y, w) != (int(m[1]), int(m[2])) or d != 1:
                errors.append(f"{rel(p)}: week_start: 파일 이름의 주 월요일이어야 합니다")

    return errors


def main(argv: list[str] | None = None) -> int:
    use_utf8_output()   # 한국어 Windows(cp949)에서 출력 때문에 죽지 않게 (CPA-106)
    argv = sys.argv[1:] if argv is None else argv
    root = Path(argv[0]) if argv else DEFAULT_ROOT
    errors = check(root)
    for e in errors:
        print(e)
    print(f"workspace check: {'OK' if not errors else f'{len(errors)}건 문제'} ({root})")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
