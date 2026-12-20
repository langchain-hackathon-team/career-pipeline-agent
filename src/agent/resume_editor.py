"""지원서 제출과 분리된 로컬 이력서 편집기. 원문에서 찾은 표현만 추천한다."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import re
from zipfile import ZipFile, ZIP_DEFLATED

STYLES = ("기존 말투 유지", "성과 중심", "간결한 문체", "기술 중심")
TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[.+#-][A-Za-z0-9+#]+)*|[가-힣]{2,}")
STOP = set("개발 프로젝트 업무 지원 경험 이상 활용 사용 서비스 담당 진행 관련 통해 가능 대한 제공 모집 기간 역할 우대 작성 기술 구축 관리 운영".split())


@dataclass(frozen=True)
class Evidence:
    number: int
    section: str
    text: str
    tags: tuple[str, ...]

    @property
    def source(self):
        return f"resume.md {self.number}행 · {self.section}"


def keywords(text):
    for word in TOKEN.findall(text):
        if '가' <= word[0] <= '힣':
            word = re.sub(r"(으로|에서|을|를|와|과|의|로|에|이|가)$", "", word)
        if len(word) >= 2 and word not in STOP:
            yield word


def evidence(resume, job):
    wanted = {w.casefold() for w in keywords(job)}
    section = ""
    heading = ""
    stack = {}
    rows = []
    for n, raw in enumerate(resume.splitlines(), 1):
        line = raw.strip()
        if line.startswith("## "):
            section = heading = line[3:].strip()
        elif line.startswith("### "):
            heading = line[4:].strip()
        elif section == "기술 스택" and line.startswith("- "):
            skill = re.sub(r" +\d+(?:\.\d+)*$", "", line[2:].strip())
            if skill and skill.casefold() in job.casefold():
                stack[skill.casefold()] = skill
        elif section in ("경력", "프로젝트", "경험", "주요 경험", "업무 경험") and line.startswith(("- ", "* ")):
            text = line[2:].strip()
            if not text:
                continue
            tags = [s for s in stack.values() if s.casefold() in text.casefold()]
            parts = {w.casefold() for tag in tags for w in tag.split()}
            tags.extend(w for w in keywords(text) if w.casefold() in wanted and w.casefold() not in parts)
            rows.append(Evidence(n, heading, text, tuple(dict.fromkeys(tags))))
    return rows


def suggest(row, style, chosen):
    raw = row.text
    if style == STYLES[0]:
        return raw, "원문 유지"
    if style == STYLES[1]:
        match = re.fullmatch(r"(.+?) \(([^()]+)\)", raw)
        if match and re.search(r"\d", match[2]) and not re.search(r"\d", match[1]):
            return f"{match[2]} — {match[1]}", "괄호 속 수치를 먼저 표시"
        if re.search(r"\d", raw):
            return "주요 경험 · " + raw, "수치가 있는 경험 강조"
    if style == STYLES[3]:
        tags = [k for k in chosen if k in row.tags]
        if tags:
            return f"[{' · '.join(tags)}] {raw}", "공고와 일치하는 키워드 강조"
    brief = re.sub(r"^(?:자기소개서 기재: |프로젝트 수행 내용: )", "", raw)
    brief = re.sub(r"\s+\(([^()]+)\)$", r" · \1", brief)
    brief = re.sub(r"(구현|개선|구성|개발|단축|설계|작성|적용|도입)(?:하였습니다|했습니다|함)\.?$", r"\1", brief)
    return brief, "불필요한 표기와 어미 정리" if brief != raw else "의미 보존을 위해 원문 유지"


def facts(text):
    return re.findall(r"\d+(?:[.,:]\d+)*(?:%|개월|시간|분|초|건|회|명|배|개사|개|원|일|년|ms|GB|MB|주|만원|억원|점)?", text)


def intro(chosen, rows):
    # 헤드라인에 실제 경험 한 줄을 붙인다. 역할이나 경력 기간은 추론하지 않는다.
    best = max(rows, key=lambda r: (len(set(chosen).intersection(r.tags)), bool(facts(r.text))))
    return f"{' · '.join(chosen)} | {best.section} — {best.text}"


def documents(rows, chosen, style, choices, ai=None):
    if not chosen or not set(chosen) <= {t for r in rows for t in r.tags}:
        raise ValueError("원문 근거가 있는 키워드를 선택해 주세요.")
    summary = ["# 한 줄 소개", intro(chosen, rows), "## 키워드별 근거"]
    for tag in chosen:
        row = next(r for r in rows if tag in r.tags)
        summary.append(f"- {tag} ({row.source}) — {row.text}")
    draft = ["# 이력서 경험 초안", "선택한 경험만 포함합니다."]
    report = ["# 수정 내역", f"선택 문체 — {style}"]
    for row in rows:
        suggestion, why = suggest(row, style, chosen)
        action, edited = choices[row.number]
        alternative = (ai or {}).get(row.number)
        if alternative:
            from agent.resume_ai import validate
            alternative = validate(row.text, alternative)
        final = {"AI 제안 채택": alternative, "원문 유지": row.text, "제안 채택": suggestion, "직접 수정": edited.strip()}[action]
        if not final or (action == "직접 수정" and facts(final) != facts(row.text)):
            raise ValueError(f"{row.number}행의 내용과 수치·단위를 원문과 대조해 주세요.")
        draft.extend([f"## {row.section}", final])
        report.extend([f"## {row.source}", f"원문 — {row.text}", f"제안 — {suggestion}",
                       f"이유 — {why}", f"결정 — {action}", f"최종 — {final}"])
        if alternative:
            report.append(f"AI 제안 — {alternative}")
        if action == "AI 제안 채택":
            report.append("확인 필요 — AI가 기술·역할·성과를 정확히 표현했는지 확인하세요.")
        if action == "직접 수정":
            report.append("확인 필요 — 직접 수정한 기술·역할·성과가 원문과 일치하는지 확인하세요.")
    return {name: "\n\n".join(lines) + "\n" for name, lines in (
        ("profile-summary.md", summary), ("resume-rewrite.md", draft), ("revision-report.md", report))}


def archive(files, event):
    if not re.fullmatch(r"[\w-]+", event):
        raise ValueError("공고 식별자를 확인해 주세요.")
    buf = BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(f"drafts/{event}/{name}", content)
    return buf.getvalue()
