"""워크스페이스 화면: 이력서·공고·목표 입력 → 확인 → 저장 (레이아웃 제안 (f), CPA-132).

읽은 값은 확인 화면에서 사용자가 확정한 뒤에만 저장한다. 데모는 임시 사본(DemoBackend.ws)에만 저장한다.
공고는 모델 없이 규칙으로 읽고, 이력서만 profile_builder(모델)를 쓴다.
"""
from __future__ import annotations

import tempfile
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import streamlit as st

from agent.onboarding import Posting, guess_posting, is_url_only, save_setup
from backend import DEMO_MAILS, error_text
from ingest.extract import SUPPORTED
from wsformat.load import load_goal

MAX_MB = 10
SAMPLE = next(m for m in DEMO_MAILS if m["id"] == "demo-e01")


def _state(be) -> dict:
    return st.session_state.setdefault(f"setup-{be.mode}", {"step": "input", "posts": [], "n": 0, "goal": None, "resume": None})


def _defaults(be, today: date) -> dict:
    try:
        g = load_goal(be.ws)
        return {"roles": [g.target_role, *g.adjacent_roles], "deadline": g.job_search_deadline, "cap": g.weekly_capacity}
    except (ValueError, OSError):   # 처음이라 목표 파일이 없음
        return {"roles": [], "deadline": today + timedelta(weeks=12), "cap": 3}


def read_resume(name: str, data: bytes) -> dict[str, str]:
    """이력서를 임시 폴더에서 변환해 {"resume.md", "essays.md"} 내용을 돌려준다. 원본과 임시 파일은 바로 지운다.
    파일 이름은 모델에 가므로(이름이 들어 있을 수 있음) resume.<확장자>로 바꾼다."""
    from agent.profile_builder import ingest_resume

    with tempfile.TemporaryDirectory(prefix="passport-resume-") as tmp:
        src = Path(tmp) / f"resume{Path(name).suffix.lower()}"
        src.write_bytes(data)
        ingest_resume(src, out=Path(tmp) / "out" / "resume.md")
        return {n: (Path(tmp) / "out" / n).read_text(encoding="utf-8") for n in ("resume.md", "essays.md")}


def leave_setup(be) -> None:
    """저장 완료 화면을 떠나면 다음에는 입력부터 보여 준다. 입력·확인 중이던 내용은 그대로 둔다."""
    s = _state(be)
    if s["step"] == "done":
        s["step"] = "input"


def setup_workspace(be, today: date, go) -> None:
    s = _state(be)
    if s["step"] == "confirm":
        _confirm(be, s, today)
    elif s["step"] == "done":
        _done(be, s, go)
    else:
        _input(be, s, today)


def _add_posting(s: dict, key: str, today: date) -> None:
    text = st.session_state.get(key, "").strip()
    s["error"] = ""
    if not text:
        s["error"] = "공고 내용을 붙여 넣어 주세요."
    elif is_url_only(text):
        s["error"] = "링크는 열어 보지 않아요. 공고 내용을 복사해 붙여 넣어 주세요."
    elif any(p.body == text.replace("\r\n", "\n") for _, p in s["posts"]):
        s["error"] = "이미 목록에 있는 공고예요."
    else:
        s["n"] += 1
        s["posts"].append((s["n"], guess_posting(text, today)))
        st.session_state[key] = ""


def _fill_sample(key: str) -> None:
    st.session_state[key] = f'{SAMPLE["meta"]["title"]}\n\n{SAMPLE["body"].strip()}'


def _input(be, s: dict, today: date) -> None:
    demo = be.mode == "demo"
    st.caption("1 입력 → 2 확인 → 3 저장")
    st.title("워크스페이스 만들기")
    st.caption("이력서, 지원하려는 공고, 목표를 알려 주세요. 읽은 내용은 다음 화면에서 확인하고 고친 뒤 저장해요."
               + (" 데모에서는 임시 사본에만 저장하고, '처음부터'를 누르면 되돌아가요." if demo else ""))
    goal = s["goal"] or _defaults(be, today)
    c1, c2, c3 = st.columns(3, gap="medium")
    with c1.container(border=True):
        st.subheader("1 이력서")
        up = st.file_uploader("이력서 파일", type=sorted(x[1:] for x in SUPPORTED), max_upload_size=MAX_MB, disabled=demo,
                              key=f"setup-{be.mode}-file")
        if demo:
            st.caption("데모는 가상 이력서를 써요. 파일 읽기는 실제 에이전트 모드에서 할 수 있어요.")
        else:
            st.caption("PDF·Word(.docx)·한글, 최대 10MB. 전화번호·이메일·주민번호는 가린 뒤 모델에 보내요. "
                       "이름과 주소는 가려지지 않아요. 모델 비용이 생길 수 있어요.")
            if (be.ws / "my" / "resume.md").is_file():
                st.caption("이미 등록한 이력서가 있어요. 새로 올리지 않으면 그대로 써요.")
    with c2.container(border=True):
        st.subheader("2 지원하려는 공고")
        key = f"setup-{be.mode}-jd"
        st.text_area("공고 내용", key=key, height=160, placeholder="[회사] 직무 채용\n접수 마감: 2026-12-27 …")
        if s.get("error"):
            st.error(s["error"])
        st.caption("링크 대신 공고 내용을 붙여 주세요. 채용 사이트에서 직접 가져오지 않아요.")
        st.button("목록에 추가", on_click=_add_posting, args=(s, key, today))
        if demo:
            st.button("예시 공고 채우기", type="tertiary", on_click=_fill_sample, args=(key,))
        if s["posts"]:
            st.markdown(f"**지원 예정 공고 {len(s['posts'])}건**")
        for pid, p in list(s["posts"]):
            a, b = st.columns([4, 1])
            a.text(f"{p.company or '회사 확인 필요'} · {p.role or '직무 확인 필요'}\n"
                   + (f"마감 {p.deadline}" if p.deadline else "마감 확인 필요"))
            if b.button("빼기", key=f"setup-{be.mode}-del-{pid}", type="tertiary"):
                s["posts"] = [x for x in s["posts"] if x[0] != pid]
                st.rerun()
    with c3.container(border=True):
        st.subheader("3 목표")
        roles = st.multiselect("지원 직무 (첫 번째가 목표 직무)", goal["roles"], default=goal["roles"], accept_new_options=True,
                               placeholder="직무를 입력하고 Enter", key=f"setup-{be.mode}-roles")
        how = st.radio("구직 기간", ["마감일로", "주 단위로"], horizontal=True, key=f"setup-{be.mode}-how")
        if how == "마감일로":
            deadline = st.date_input("구직 마감일", goal["deadline"], key=f"setup-{be.mode}-deadline")
        else:
            weeks = st.number_input("몇 주 동안 구직하나요", 1, 104, max(1, min(104, (goal["deadline"] - today).days // 7)),
                                    key=f"setup-{be.mode}-weeks")
            deadline = today + timedelta(weeks=int(weeks))
        st.caption(f"{deadline}까지 1곳 합격을 목표로 거꾸로 계산해요.")
        cap = st.number_input("주간 지원 한도 (건)", 1, 50, goal["cap"], key=f"setup-{be.mode}-cap")
    a, b = st.columns([3, 1], vertical_alignment="center")
    a.caption("회사에는 아무것도 보내지 않아요. 저장은 다음 화면에서 확정한 뒤에 해요.")
    if b.button("분석 시작", type="primary", width="stretch"):
        if not roles:
            st.error("지원 직무를 하나 이상 넣어 주세요.")
            return
        if deadline <= today:
            st.error("구직 마감일은 오늘보다 뒤여야 해요.")
            return
        if st.session_state.get(key, "").strip():
            st.error("공고 내용 칸에 남은 글이 있어요. '목록에 추가'를 누르거나 비워 주세요.")
            return
        s["resume"] = None
        if up is not None:
            try:
                with st.spinner("이력서를 읽는 중… (1~2분)"):
                    s["resume"] = read_resume(up.name, up.getvalue())
            except Exception as e:  # noqa: BLE001 — 모델 키·네트워크·파일 오류 모두 화면은 유지하고 안내만
                st.error(f"이력서를 읽지 못했어요. {error_text(e)}")
                return
        s.update(goal={"roles": roles, "deadline": deadline, "cap": int(cap)}, step="confirm")
        st.rerun()


def _parse(pid: int, p: Posting, prefix: str) -> tuple[Posting | None, str]:
    """확인 화면의 칸 → Posting. 못 읽으면 (None, 이유)."""
    raw = st.session_state[f"{prefix}-{pid}-deadline"].strip()
    always = st.session_state[f"{prefix}-{pid}-always"]
    weeks = st.session_state[f"{prefix}-{pid}-weeks"]
    company, role = (st.session_state[f"{prefix}-{pid}-{k}"].strip() for k in ("company", "role"))
    if not company or not role:
        return None, "회사와 직무를 채워 주세요."
    if always and raw:
        return None, "상시 채용이면 마감 칸을 비워 주세요."
    if not always and not raw:
        return None, "마감일을 넣거나 '상시 채용'을 골라 주세요."
    try:
        deadline = date.fromisoformat(raw) if raw else None
    except ValueError:
        return None, "마감은 2026-12-27처럼 써 주세요."
    return replace(p, company=company, role=role, deadline=deadline, process_weeks=weeks), ""


def _confirm(be, s: dict, today: date) -> None:
    st.caption("1 입력 → 2 확인 → 3 저장")
    st.title("읽은 내용을 확인해 주세요")
    st.caption("틀린 칸은 바로 고쳐 주세요. 확정한 것만 워크스페이스에 저장해요.")
    prefix = f"setup-{be.mode}-post"
    posts, errors, edited = [], 0, []
    for pid, p in s["posts"]:
        with st.container(border=True):
            a, b, c, d = st.columns([2, 3, 2, 1.4])
            a.text_input("회사", p.company, key=f"{prefix}-{pid}-company")
            b.text_input("직무", p.role, key=f"{prefix}-{pid}-role")
            c.text_input("마감", str(p.deadline or ""), key=f"{prefix}-{pid}-deadline", placeholder="YYYY-MM-DD")
            d.number_input("전형 기간(주)", 0, 52, p.process_weeks, key=f"{prefix}-{pid}-weeks", placeholder="모름")
            c.checkbox("상시 채용", key=f"{prefix}-{pid}-always")
            done, why = _parse(pid, p, prefix)
            edited.append((pid, done or p))
            if done is None:
                errors += 1
                st.error(why)
            else:
                posts.append(done)
            with st.expander("공고 원문 보기"):
                st.text(p.body)
    if not s["posts"]:
        st.info("넣은 공고가 없어요. 목표만 저장해요.")
    if s["resume"]:
        with st.container(border=True):
            st.markdown("**이력서**")
            if (be.ws / "my" / "resume.md").is_file():
                st.warning("확정하면 지금 등록된 이력서와 자기소개서를 새 내용으로 바꿔요.")
            with st.expander("읽은 이력서 보기"):
                st.text(s["resume"]["resume.md"])
            with st.expander("읽은 자기소개서 보기"):
                st.text(s["resume"]["essays.md"])
    g = s["goal"]
    with st.container(border=True):
        st.markdown("**목표**")
        st.text(f"목표 직무  {g['roles'][0]}" + (f" · 인접: {', '.join(g['roles'][1:])}" if g["roles"][1:] else "")
                + f"\n구직 마감  {g['deadline']} · 주 {g['cap']}건")
    back, _, ok = st.columns([1, 1, 1])
    if back.button("입력으로 돌아가기", width="stretch"):
        s.update(step="input", posts=edited)   # 고친 칸은 다시 와도 남는다
        st.rerun()
    label = f"공고 {len(s['posts'])}건 확정하고 저장" if s["posts"] else "목표 확정하고 저장"
    if ok.button(label, type="primary", width="stretch", disabled=bool(errors)):
        try:
            s["result"] = save_setup(be.ws, roles=g["roles"], deadline=g["deadline"], weekly_capacity=g["cap"], postings=posts,
                                     today=today, resume_files=s["resume"])
        except (ValueError, OSError) as e:
            st.error(f"저장하지 못했어요. {str(e).splitlines()[0]}")
            return
        s.update(step="done", posts=[], resume=None, goal=None)
        st.rerun()


def _done(be, s: dict, go) -> None:
    out = s["result"]
    st.title("워크스페이스를 저장했어요")
    st.success(f"목표를 저장했고 공고 {len(out.jobs)}건을 새로 등록했어요."
               + (" 데모라서 임시 사본에만 저장했어요." if be.mode == "demo" else ""))
    if out.skipped:
        st.info("이미 등록한 공고라 건너뛰었어요: " + ", ".join(out.skipped))
    a, b, _ = st.columns([1, 1, 2])
    a.button("오늘의 브리핑 보기", type="primary", width="stretch", on_click=go, args=("오늘의 브리핑",))
    if b.button("더 넣기", width="stretch"):
        s["step"] = "input"
        st.rerun()
