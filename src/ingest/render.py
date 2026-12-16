"""Resume → workspace/my/resume.md(사실) + workspace/my/essays.md(자기소개서 원문).

섹션 구조는 항상 같고, 빈 섹션은 '(원문에 없음)'으로 남긴다.
"""
from __future__ import annotations

from common.frontmatter import dump_frontmatter

from .schema import Resume

EMPTY = "- (원문에 없음)"


def render_resume_md(resume: Resume, source_name: str) -> str:
    lines: list[str] = [
        _frontmatter({
            "source": source_name,
            "name": resume.name,
            "target_role": resume.target_role,
            "career_level": resume.career_level,
        }),
        "",
        f"# 이력서{f': {resume.name}' if resume.name else ''}",
        "",
        "## 요약",
        "",
        resume.summary or "(원문에 없음)",
        "",
        "## 기술 스택",
        "",
        *([f"- {s}" for s in resume.skills] or [EMPTY]),
        "",
        "## 경력",
        "",
    ]
    if resume.experiences:
        for e in resume.experiences:
            lines.append(f"### {e.organization}" + (f" · {e.role}" if e.role else ""))
            if e.period:
                lines.append(f"기간: {e.period}")
            lines += [f"- {h}" for h in e.highlights]
            lines.append("")
    else:
        lines += [EMPTY, ""]

    lines += ["## 프로젝트", ""]
    if resume.projects:
        for p in resume.projects:
            lines.append(f"### {p.name}")
            meta = [x for x in (f"기간: {p.period}" if p.period else "", f"역할: {p.role}" if p.role else "") if x]
            if meta:
                lines.append(" · ".join(meta))
            if p.tech:
                lines.append(f"기술: {', '.join(p.tech)}")
            lines += [f"- {h}" for h in p.highlights]
            lines.append("")
    else:
        lines += [EMPTY, ""]

    lines += ["## 학력", ""]
    if resume.education:
        for ed in resume.education:
            parts = [ed.school, ed.major, ed.degree, ed.period, f"학점 {ed.gpa}" if ed.gpa else ""]
            lines.append("- " + " · ".join(x for x in parts if x))
    else:
        lines.append(EMPTY)
    lines.append("")

    for title, items in (
        ("자격·어학", resume.certifications),
        ("수상", resume.awards),
        ("활동", resume.activities),
        ("링크", resume.links),
    ):
        lines += [f"## {title}", "", *([f"- {x}" for x in items] or [EMPTY]), ""]

    if resume.unclear:
        lines += ["## 확인 필요", "", *[f"- {x}" for x in resume.unclear], ""]

    return "\n".join(lines).rstrip() + "\n"


def render_essays_md(resume: Resume, source_name: str) -> str:
    """자기소개서 문항을 원문 그대로 옮긴다. 문항이 없어도 파일은 항상 만든다(이전 지원자 글이 남지 않도록)."""
    lines = [_frontmatter({"source": source_name}), "", "# 자기소개서", ""]
    if resume.essays:
        for e in resume.essays:
            lines += [f"## {e.title}", "", e.body.strip(), ""]
    else:
        lines += ["(원문에 없음)", ""]
    return "\n".join(lines).rstrip() + "\n"


def _frontmatter(meta: dict) -> str:
    return dump_frontmatter(meta)
