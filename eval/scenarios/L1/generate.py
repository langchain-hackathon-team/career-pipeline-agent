"""Generate the 30-day long-run scenario L1 (CPA-89). Fictional data only.

    python eval/scenarios/L1/generate.py

Rewrites inbox/, overlay/ and expected.json next to this file, and the sibling L1H/ (same events, heavy starting
state: 30 companies, 30 rejections). L1 measures how the agent's context grows over
time, so steps carry no expected decision: it is excluded from rubric scoring and CPA-39 metrics.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
START = date(2026, 12, 1)

# Companies the applicant already applied to in November (overlay)
APPLIED = {
    "novacube": ("노바큐브", "large", "2026-11-20"),
    "arclight": ("아크라이트", "mid", "2026-11-24"),
    "pixelforge": ("픽셀포지", "startup", "2026-11-18"),
}

def job(company: str, received: date, kind: str, deadline: date, weeks: int, hours: int) -> str:
    """kind: fit = foreign IT AI Engineer, si = domestic SI, role = other role, closed = deadline already passed."""
    foreign = "외국계 IT 기업입니다." if kind in ("fit", "closed") else "국내 SI 기업입니다." if kind == "si" else "국내 IT 기업입니다."
    role = "데이터 분석가" if kind == "role" else "AI Engineer"
    duties = ("- 사업 지표 대시보드 구축과 SQL 분석" if kind == "role"
              else "- LLM 기반 기능 개발과 모델 서빙\n- 사내 데이터 파이프라인 연동")
    reqs = ("- SQL, Tableau 경험\n- 통계 분석 경험" if kind == "role"
            else "- Python 개발 경험\n- PyTorch 등 딥러닝 프레임워크 사용 경험\n- API 서버 개발 경험")
    return f"""---
kind: job
received: '{received}'
company: {company}
title: '[{company}] {role}'
---

# {company} {role} 채용

{foreign}

## 주요 업무

{duties}

## 자격 요건

{reqs}

## 우대 사항

- RAG 또는 LLM 평가 경험
- Docker 배포 경험

## 전형

- 접수 마감: {deadline} 18:00
- 전체 전형 기간: {weeks}주
- 제출물: 이력서, 자기소개서
- 예상 준비 시간: {hours}시간
"""


def mail(company: str, slug: str, received: date, subject: str, body: str) -> str:
    return f"""---
kind: mail
received: '{received}'
company: {company}
sender: recruit@{slug}.example
subject: '[{company}] {subject}'
---

안녕하세요, {company} 채용 담당자입니다.

{body}

{company} 채용팀 드림
"""


def d(n: int) -> date:
    """Day n of the scenario (1 = 2026-12-01)."""
    return START + timedelta(days=n - 1)


# One row per event: (day, kind, args, reject message or None).
# Rejected steps make my/rejections.md grow, one of the suspected growth sources (CPA-90).
JOB, MAIL = "job", "mail"
EVENTS = [
    (1, JOB, ("오로라랩스", "aurora-labs", "fit", 7, 3, 6), None),
    (1, MAIL, ("노바큐브", "novacube", "AI Engineer 서류 합격 및 1차 면접 안내",
               "AI Engineer 포지션 서류 전형에 합격하셨습니다.\n\n- 1차 면접: 2026년 12월 4일(금) 14:00~15:00\n- 방식: 화상 면접\n\n참석 가능 여부를 회신 부탁드립니다."), None),
    (2, JOB, ("한결정보시스템", "hangyeol-si", "si", 10, 4, 6), None),
    (3, JOB, ("스텔라소프트", "stella-soft", "fit", 14, 10, 8), None),
    (3, MAIL, ("아크라이트", "arclight", "AI Engineer 코딩 과제 안내",
               "서류 전형에 합격하셨습니다. 아래 과제를 제출해 주세요.\n\n- 과제: LLM 응답 평가 파이프라인 구현\n- 제출 기한: 2026년 12월 7일(월) 23:59\n- 예상 소요 시간: 6시간"), None),
    (4, JOB, ("모노그램", "monogram", "role", 10, 4, 4), None),
    (5, MAIL, ("노바큐브", "novacube", "AI Engineer 서류 합격 및 1차 면접 안내",
               "AI Engineer 포지션 서류 전형에 합격하셨습니다.\n\n- 1차 면접: 2026년 12월 4일(금) 14:00~15:00\n- 방식: 화상 면접\n\n참석 가능 여부를 회신 부탁드립니다."), None),
    (6, JOB, ("버텍스클라우드", "vertex-cloud", "fit", 8, 4, 6), None),
    (7, MAIL, ("픽셀포지", "pixelforge", "AI Engineer 서류 전형 결과 안내",
               "아쉽게도 이번 AI Engineer 포지션 서류 전형에서 함께하지 못하게 되었습니다.\n당사 재지원 제한 기간은 결과 통보일로부터 6개월입니다."), None),
    (8, JOB, ("하버포인트", "harbor-point", "fit", 7, 3, 6), "판교까지 출퇴근이 멀어서 이 회사는 지원하지 않을게요"),
    (9, MAIL, ("노바큐브", "novacube", "1차 면접 결과 및 2차 면접 안내",
               "1차 면접에 합격하셨습니다.\n\n- 2차 면접: 2026년 12월 15일(화) 10:00~11:30\n- 방식: 대면 면접(본사)\n\n참석 가능 여부를 회신 부탁드립니다."), None),
    (10, JOB, ("픽셀포지", "pixelforge", "fit", 9, 4, 6), None),
    (10, JOB, ("퀀텀브릿지", "quantum-bridge", "closed", -1, 4, 6), None),
    (11, JOB, ("루미너스AI", "luminous-ai", "fit", 7, 4, 6), None),
    (12, MAIL, ("데브서밋", "devsummit", "AI 개발자 컨퍼런스 초대",
                "12월 19일 열리는 AI 개발자 컨퍼런스에 초대합니다. 사전 등록은 홈페이지에서 가능합니다."), None),
    (13, JOB, ("시드웨이브", "seed-wave", "fit", 7, 3, 6), "시드 단계 초기 스타트업은 원하지 않아요"),
    (14, MAIL, ("아크라이트", "arclight", "과제 전형 결과 및 면접 안내",
                "코딩 과제를 통과하셨습니다.\n\n- 1차 면접: 2026년 12월 17일(목) 16:00~17:00\n- 방식: 화상 면접\n\n참석 가능 여부를 회신 부탁드립니다."), None),
    (14, JOB, ("오비탈시스템즈", "orbital-systems", "fit", 9, 4, 8), None),
    (15, JOB, ("그래핀랩", "graphene-lab", "fit", 10, 9, 6), None),
    (16, MAIL, ("노바큐브", "novacube", "2차 면접 결과 및 최종 면접 안내",
                "2차 면접에 합격하셨습니다.\n\n- 최종 면접: 2026년 12월 22일(화) 15:00~16:00\n- 방식: 대면 면접(본사)\n\n참석 가능 여부를 회신 부탁드립니다."), None),
    (17, JOB, ("코랄비전", "coral-vision", "fit", 8, 3, 6), "연봉 범위가 제 기대와 맞지 않아요"),
    (18, MAIL, ("버텍스클라우드", "vertex-cloud", "AI Engineer 서류 전형 결과 안내",
                "검토 결과 이번 포지션에서는 다른 지원자와 진행하게 되었습니다. 지원해 주셔서 감사합니다."), None),
    (19, JOB, ("대양데이터시스템", "daeyang-si", "si", 10, 4, 6), None),
    (20, MAIL, ("아크라이트", "arclight", "과제 전형 결과 및 면접 안내",
                "코딩 과제를 통과하셨습니다.\n\n- 1차 면접: 2026년 12월 17일(목) 16:00~17:00\n- 방식: 화상 면접\n\n참석 가능 여부를 회신 부탁드립니다."), None),
    (21, JOB, ("넥서스메트릭", "nexus-metric", "fit", 7, 3, 6), None),
    (21, MAIL, ("아크라이트", "arclight", "1차 면접 결과 안내",
                "아쉽게도 1차 면접 결과 이번에는 함께하지 못하게 되었습니다. 재지원 제한 기간은 3개월입니다."), None),
    (22, JOB, ("브릭스택", "brick-stack", "role", 9, 4, 4), None),
    (23, JOB, ("셀레스트AI", "celeste-ai", "fit", 7, 3, 6), "이미 비슷한 공고를 충분히 진행 중이에요"),
    (24, MAIL, ("노바큐브", "novacube", "최종 면접 결과 안내 일정",
                "최종 면접에 참석해 주셔서 감사합니다. 결과는 12월 29일까지 안내드리겠습니다."), None),
    (25, JOB, ("미드나잇로직", "midnight-logic", "fit", 8, 3, 6), None),
    (26, JOB, ("폴라리스넷", "polaris-net", "closed", -2, 3, 6), None),
    (27, MAIL, ("데브서밋", "devsummit", "연말 채용 박람회 안내",
                "1월 8일 온라인 채용 박람회가 열립니다. 관심 기업 목록을 확인해 보세요."), None),
    (28, JOB, ("에코플로우", "eco-flow", "fit", 7, 4, 6), None),
    (29, MAIL, ("노바큐브", "novacube", "최종 합격 및 처우 협의 안내",
                "최종 면접에 합격하셨습니다. 축하드립니다.\n\n처우 협의를 위해 2027년 1월 4일(월) 11:00~11:30 화상 미팅을 제안드립니다. 가능 여부를 회신 부탁드립니다."), None),
    (29, JOB, ("스파크필드", "spark-field", "fit", 4, 3, 6), None),
    (30, JOB, ("트라이던트AI", "trident-ai", "fit", 6, 3, 6), "노바큐브 결과가 나올 때까지 새 지원은 보류할게요"),
]


def overlay(root: Path) -> None:
    for slug, (name, typ, applied) in APPLIED.items():
        c = root / "companies" / slug
        (c / "jobs").mkdir(parents=True)
        (c / "applications").mkdir()
        (c / "company.md").write_text(f"---\nname: {name}\ntype: {typ}\ncooldown_months: null\n---\n\n# {name}\n\n{name} 회사 정보(가상).\n", encoding="utf-8")
        (c / "jobs" / "ai-engineer.md").write_text(
            f"---\ntitle: {name} AI Engineer\nrole: AI Engineer\nposted: null\ndeadline: '{applied}'\nprocess_weeks: 6\n"
            f"status: closed\nsource: ''\nsource_hash: ''\n---\n\n# {name} AI Engineer\n\nAI Engineer 채용 공고(가상).\n", encoding="utf-8")
        (c / "applications" / "ai-engineer.md").write_text(
            f"---\nstage: document\nresult: in_progress\napplied: '{applied}'\nupdated: '{applied}'\nnext_step_at: null\n---\n\n"
            f"# 진행 기록\n\n| 날짜 | 단계 | 내용 |\n| --- | --- | --- |\n| {applied} | document | 서류 지원 |\n", encoding="utf-8")
    cal = root / "calendar"
    cal.mkdir()
    for week in range(5):    # 2026-W49 .. W53, one personal block on Tuesday and Thursday afternoons
        monday = date(2026, 11, 30) + timedelta(weeks=week)
        iso = monday.isocalendar()
        items = "".join(
            f"- date: '{monday + timedelta(days=k)}'\n  kind: other\n  company: ''\n  title: 개인 일정\n  start: '14:00'\n  end: '16:00'\n"
            for k in (1, 3))
        (cal / f"{iso.year}-W{iso.week:02d}.md").write_text(
            f"---\nweek_start: '{monday}'\nitems:\n{items}---\n\n# {monday} 주\n\n평일 하루 4시간 준비 가능, 화·목 14:00~16:00 개인 일정.\n",
            encoding="utf-8")


# ---------- L1H: same 30 days, but starting from two months of history (CPA-88) ----------
# L1 piled up only 1 rejection and 10 companies, so it could not show whether those grow the context.
# L1H keeps L1's events and user replies unchanged and only makes the starting state heavy, so the two
# runs differ in one variable. Past companies use names that never appear in L1 events and finished
# applications dated before December, so cooldown, capacity and ongoing-application counts stay as in L1.
PAST = [  # slug, name, type
    ("blue-anchor", "블루앵커", "mid"), ("cinder-labs", "신더랩스", "startup"), ("delta-grid", "델타그리드", "mid"),
    ("ember-soft", "엠버소프트", "startup"), ("fjord-data", "피요르드데이터", "mid"), ("granite-ai", "그래닛AI", "startup"),
    ("hollow-tech", "할로우테크", "large"), ("iris-mobility", "아이리스모빌리티", "large"), ("jade-cloud", "제이드클라우드", "mid"),
    ("kestrel-io", "케스트렐", "startup"), ("lumen-works", "루멘웍스", "mid"), ("maple-signal", "메이플시그널", "startup"),
    ("north-pier", "노스피어", "large"), ("onyx-ml", "오닉스ML", "startup"), ("prism-health", "프리즘헬스", "mid"),
    ("quill-bank", "퀼뱅크", "large"), ("raven-ops", "레이븐옵스", "startup"), ("sable-games", "세이블게임즈", "mid"),
    ("tidal-commerce", "타이달커머스", "large"), ("umbra-sec", "엄브라시큐리티", "mid"), ("velvet-media", "벨벳미디어", "startup"),
    ("willow-edu", "윌로우에듀", "mid"), ("xenon-robotics", "제논로보틱스", "large"), ("yonder-travel", "욘더트래블", "mid"),
    ("zephyr-logistics", "제퍼로지스틱스", "large"), ("atlas-fintech", "아틀라스핀테크", "mid"), ("birch-retail", "버치리테일", "startup"),
]
APPLIED_PAST = 15            # the first 15 were applied to and finished; the other 12 were proposed and rejected
RESULTS = [("rejected", "document"), ("rejected", "interview1"), ("withdrawn", "document"), ("rejected", "test")]
REJECT_SUBMIT = [            # reasons for rejected submit_application proposals, specific to one company
    "{n}은 연봉 범위가 제 기대보다 낮아요", "{n} 직무는 실제로는 데이터 엔지니어에 가까워 보여요",
    "{n}은 지인 평이 좋지 않아서 지원하지 않을게요", "{n}은 사무실이 너무 멀어요",
]
REJECT_CALENDAR = [          # reasons for rejected add_calendar_event proposals
    "그 시간은 다른 일정이 있어요", "준비 시간은 제가 직접 잡을게요", "{n} 마감 일정은 캘린더에 넣지 않아도 돼요",
]


def past_mail(name: str, slug: str, received: date, outcome: str) -> tuple[str, str]:
    body = ("아쉽게도 이번 AI Engineer 포지션에서는 함께하지 못하게 되었습니다. 지원해 주셔서 감사합니다."
            if outcome == "rejected" else "지원 철회 요청이 접수되었습니다. 다음 기회에 다시 뵙기를 바랍니다.")
    subject = f"[{name}] AI Engineer 전형 결과 안내"
    raw = f"{subject}\n{body}"
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    meta = (f"---\nreceived: '{received}'\nsender: recruit@{slug}.example\nsubject: '{subject}'\njob_id: ai-engineer\n"
            f"source_hash: {h[:12]}\n---\n\n안녕하세요, {name} 채용 담당자입니다.\n\n{body}\n\n{name} 채용팀 드림\n")
    return f"{received}-{h[:8]}.md", meta


def heavy(root: Path) -> None:
    """Add 27 past companies (30 in all) and 30 rejection rows to an L1 overlay."""
    for i, (slug, name, typ) in enumerate(PAST):
        posted = date(2026, 9, 1) + timedelta(days=3 * i)
        c = root / "companies" / slug
        (c / "jobs").mkdir(parents=True)
        (c / "company.md").write_text(f"---\nname: {name}\ntype: {typ}\ncooldown_months: null\n---\n\n# {name}\n\n{name} 회사 정보(가상).\n", encoding="utf-8")
        (c / "jobs" / "ai-engineer.md").write_text(
            f"---\ntitle: {name} AI Engineer\nrole: AI Engineer\nposted: '{posted}'\ndeadline: '{posted + timedelta(days=10)}'\n"
            f"process_weeks: 5\nstatus: closed\nsource: ''\nsource_hash: ''\n---\n\n# {name} AI Engineer\n\nAI Engineer 채용 공고(가상).\n",
            encoding="utf-8")
        if i >= APPLIED_PAST:
            continue
        result, stage = RESULTS[i % len(RESULTS)]
        applied, ended = posted + timedelta(days=5), posted + timedelta(days=19)
        (c / "applications").mkdir()
        (c / "applications" / "ai-engineer.md").write_text(
            f"---\nstage: {stage}\nresult: {result}\napplied: '{applied}'\nupdated: '{ended}'\nnext_step_at: null\n---\n\n"
            f"# 진행 기록\n\n| 날짜 | 단계 | 내용 |\n| --- | --- | --- |\n| {applied} | document | 서류 지원 |\n"
            f"| {ended} | {stage} | {'불합격' if result == 'rejected' else '지원 철회'} |\n", encoding="utf-8")
        fname, text = past_mail(name, slug, ended, result)
        (c / "mail").mkdir()
        (c / "mail" / fname).write_text(text, encoding="utf-8")
    rows = []
    for k in range(30):     # 2026-10-01 .. 11-28, every other day
        day = date(2026, 10, 1) + timedelta(days=2 * k)
        eid = f"h-{day:%m%d}a"
        if k < 12:          # one rejected submission per never-applied company
            slug, name, _ = PAST[APPLIED_PAST + k]
            action = "submit_application " + json.dumps(
                {"draft_dir": f"/drafts/{eid}/", "job_path": f"/companies/{slug}/jobs/ai-engineer.md"}, ensure_ascii=False, sort_keys=True)
            reason = REJECT_SUBMIT[k % len(REJECT_SUBMIT)].format(n=name)
        else:               # rejected calendar proposals for companies that were applied to
            slug, name, _ = PAST[(k - 12) % APPLIED_PAST]
            action = "add_calendar_event " + json.dumps(
                {"company": slug, "date": str(day + timedelta(days=4)), "end": "18:00", "kind": "document", "start": "18:00",
                 "title": f"{name} AI Engineer 서류 접수 마감"}, ensure_ascii=False, sort_keys=True)
            reason = REJECT_CALENDAR[k % len(REJECT_CALENDAR)].format(n=name)
        rows.append(f"| {day} | {eid} | {action} | {reason} |\n")
    my = root / "my"
    my.mkdir(exist_ok=True)
    (my / "rejections.md").write_text(
        (HERE.parent / "_common" / "my" / "rejections.md").read_text(encoding="utf-8").rstrip("\n") + "\n" + "".join(rows),
        encoding="utf-8")


def main() -> None:
    heavy_dir = HERE.parent / "L1H"
    for sub in (HERE / "inbox", HERE / "overlay", heavy_dir):
        shutil.rmtree(sub, ignore_errors=True)
    (HERE / "inbox").mkdir()
    overlay(HERE / "overlay")
    steps, seen = [], {}
    for day, kind, args, reject in EVENTS:
        received = d(day)
        seen[day] = seen.get(day, 0) + 1
        eid = f"l1-{day:02d}{'abc'[seen[day] - 1]}"
        if kind == JOB:
            company, _slug, posting, offset, weeks, hours = args
            text = job(company, received, posting, received + timedelta(days=offset), weeks, hours)
        else:
            text = mail(*args[:2], received, *args[2:])
        (HERE / "inbox" / f"{eid}.md").write_text(text, encoding="utf-8")
        step = {"id": eid.removeprefix("l1-"), "event": eid, "today": str(received)}
        if reject:
            step |= {"user": "reject", "reject_message": reject}
        steps.append(step)
    expected = {
        "scenario": "L1",
        "kind": "longrun",
        "title": "30일 장기 운용 (문맥 증가 측정, CPA-89)",
        "state": "S1–S5와 같은 가상 지원자. 2026-12-01~12-30에 새 공고·전형 메일·중복 메일·불합격·면접 일정이 하루 1–2건씩 "
                 "들어온다. 11월에 노바큐브·아크라이트·픽셀포지에 지원해 서류 전형 중. 5개 단계에서 사용자가 제안을 거절한다.",
        "steps": steps,
    }
    (HERE / "expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"L1: {len(steps)} events, {sum('user' in s for s in steps)} rejections")

    # L1H = L1 + heavy starting state. The inbox is copied, not shared, so evals.dataset needs no change.
    shutil.copytree(HERE / "inbox", heavy_dir / "inbox")
    shutil.copytree(HERE / "overlay", heavy_dir / "overlay")
    heavy(heavy_dir / "overlay")
    expected |= {
        "scenario": "L1H",
        "title": "30일 장기 운용, 두 달치 이력에서 시작 (문맥 증가 측정, CPA-88)",
        "state": expected["state"] + f" L1과 이벤트·사용자 응답은 같고, 시작 상태에 지원이 끝난 과거 회사 {len(PAST)}곳"
                 f"(회사 {len(PAST) + len(APPLIED)}곳)과 거절 기록 30건이 이미 있다. 생성: eval/scenarios/L1/generate.py.",
    }
    (heavy_dir / "expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"L1H: same events, {len(PAST) + len(APPLIED)} companies, 30 rejections at start")


if __name__ == "__main__":
    main()
