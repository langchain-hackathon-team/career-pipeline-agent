"""타임라인·승인 화면 (CPA-24·25). 실행: streamlit run app/streamlit_app.py

- 데모 모드(기본): 모델·키 없이 미리 정한 판단으로 화면을 보여 준다.
- 실제 에이전트 모드: agent.session(CPA-50)을 직접 불러 workspace/ 에서 돈다. .env 의 모델 키가 필요하다.

에이전트는 할 일이 있을 때만 승인 카드로 알리고, 나머지(SILENT·DEFER)는 알리지 않고 알림 제외 내역에만 남긴다.
"""
from __future__ import annotations

import base64
import html
import json
import os
import sys
import threading
import time
from datetime import date
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from briefing import d_day, day_label, goal_strip, good_jobs, schedule, todo_items  # noqa: E402
from resume_panel import resume_panel, resume_workspace  # noqa: E402
from setup_panel import leave_setup, setup_workspace  # noqa: E402
from backend import (ACTION_LABEL, ARG_LABEL, REJECT_REASONS, RULE_HELP, RULE_LABEL, DemoBackend, LocalBackend,  # noqa: E402
                     action_rows, all_decisions, approval_text, arg_locked, arrival_note, badge_of, error_text, event_id_of, fields_to_decisions,
                     reason_of, resolve_today, result_parts, sender_of, silence_rows, subject_of)

try:  # CPA-56: 구글 캘린더 일시 오류. 승인 대기는 그대로 남고, 같은 결정을 다시 보내도 안전하다
    from agent.calendar_sync import CalendarUnavailable
except ImportError:  # pragma: no cover
    class CalendarUnavailable(Exception):
        pass

BADGE = {"ACT": "알림", "DEFER": "보류", "SILENT": "알림 제외"}
BADGE_CLASS = {"ACT": "b-act", "DEFER": "b-defer", "SILENT": "b-silent"}
DEFAULT_TODAY = os.environ.get("CPA_TODAY", "2026-12-14")   # 시나리오 기준일
ASSETS = Path(__file__).resolve().parent / "assets"

st.set_page_config(page_title="PassPort · 오늘의 브리핑", page_icon=str(ASSETS / "passport-mark.svg"), layout="wide")
st.logo(str(ASSETS / "passport.svg"), icon_image=str(ASSETS / "passport-mark.svg"), size="large")

# 보여 주기만 하는 카드·배지·표는 아래 pp- 클래스로 st.html 에 그린다(색은 .streamlit/config.toml 테마와 같은 값).
# Streamlit 내부 요소를 건드리는 규칙은 맨 아래에 모았다. .st-key-page 는 위쪽 메뉴(라디오)를 내비게이션 바 모양으로 바꾼다:
# 동그라미를 숨기고 고른 메뉴만 옅은 라임 바탕, 좁은 화면에서는 옆으로 민다. 나머지는 글씨색이다: 라임 주 버튼 위 글씨는 검정(라임 위 검은
# 글씨 규칙), 여러 개 고르기 태그·선택된 칩 글씨도 검정(테마 primary 인 라임 글씨는 흰 바탕에서 안 읽힘). 테두리·밑줄은 라임 그대로.
st.html("""<style>
.pp{--lime:#BBFF00;--black:#10110E;--canvas:#F6F7F3;--muted:#555A50;--line:#DFE2D9;--warning:#895000;--error:#B42318;
  color:var(--black);font-size:16px;line-height:26px}
.pp h3{font-size:20px;line-height:28px;font-weight:700;margin:12px 0 0;padding:0;letter-spacing:-0.025em}
.pp p{margin:0}
.pp .meta{font-size:14px;line-height:20px;font-weight:500;color:var(--muted)}
.pp .row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.pp-badge{display:inline-flex;align-items:center;height:24px;padding:0 8px;border-radius:6px;font-size:13px;font-weight:700;
  line-height:18px;white-space:nowrap;font-variant-numeric:tabular-nums}
.b-act{background:#BBFF00;color:#10110E}.b-defer{background:#FFF4E0;color:#895000}.b-err{background:#FDECEA;color:#B42318}
.b-silent{background:#F6F7F3;color:#555A50;border:1px solid #DFE2D9}.b-ok{background:#E7F3EC;color:#21633C}
.pp-act{display:grid;grid-template-columns:28px 1fr;gap:12px;padding:16px;border:1px solid var(--line);border-radius:12px;margin-top:12px}
.pp-act .no{width:28px;height:28px;border-radius:8px;background:var(--black);color:#fff;font-weight:700;font-size:14px;
  display:flex;align-items:center;justify-content:center}
.pp-why{margin-top:12px;padding:12px 16px;border-radius:12px;background:var(--line)}.pp-why ul{margin:6px 0 0 18px;font-size:14px;line-height:20px}
.pp-kv{display:grid;grid-template-columns:88px 1fr;gap:4px 12px;font-size:14px;line-height:20px;margin:8px 0 0}
.pp-kv dt{color:var(--muted);font-weight:500}.pp-kv dd{margin:0;font-weight:500;word-break:break-all}
.pp-draft{background:var(--canvas);border-radius:12px;padding:16px;font-size:15px;line-height:24px;margin-top:12px;white-space:pre-wrap}
.pp code{font-size:13px;color:var(--black);background:var(--canvas);padding:1px 6px;border-radius:4px}
.pp-srow{display:grid;grid-template-columns:minmax(auto,168px) minmax(0,1fr) auto;overflow-wrap:anywhere;gap:16px}
.pp-srow .lhs{display:flex;flex-direction:column;align-items:flex-start;gap:6px}
@media(max-width:1200px){.pp-srow{grid-template-columns:1fr;gap:8px}.pp-srow .lhs{flex-flow:row wrap;align-items:center}}
.pp-srow .s{font-weight:700;line-height:22px}
.pp-srow .r{margin-top:4px}
.pp-evi{font-size:14px;line-height:20px;color:var(--muted);padding-left:12px;border-left:3px solid var(--line);margin-top:6px}
.pp-goal{display:grid;grid-template-columns:repeat(4,1fr);border:1px solid var(--line);border-radius:16px;margin:8px 0 16px}
.pp-goal>div{padding:16px 20px;border-left:1px solid var(--line)}.pp-goal>div:first-child{border-left:0}
.pp-goal .v{font-size:28px;line-height:36px;font-weight:750;font-variant-numeric:tabular-nums}
.pp-bar{height:6px;border-radius:3px;background:var(--line);margin:4px 0}.pp-bar i{display:block;height:6px;border-radius:3px;background:var(--black)}
.pp-task{display:grid;grid-template-columns:1.3fr 104px 1.5fr;gap:16px;padding:12px 0;border-top:1px solid var(--line)}
.pp-task:first-child{border-top:0}.pp-task p{font-size:14px;line-height:20px}
.pp-sched{display:grid;grid-template-columns:48px 1fr;gap:12px;padding:10px 0;border-top:1px solid var(--line)}
.pp-sched:first-child{border-top:0}.pp-sched b{line-height:22px}
.pp-sched .d{height:48px;border-radius:10px;background:var(--canvas);text-align:center;font-weight:700;line-height:20px;padding-top:4px}
.pp-sched .d small{display:block;font-size:12px;line-height:16px;font-weight:500;color:var(--muted)}
@media(max-width:800px){.pp-goal{grid-template-columns:1fr 1fr}.pp-goal>div:nth-child(3){border-left:0}
  .pp-goal>div:nth-child(n+3){border-top:1px solid var(--line)}.pp-task,.pp-srow{grid-template-columns:1fr;gap:4px}}
.stButton button[kind="primary"] p,.stButton button[kind="primary"]{color:#10110E}
[data-testid="stMultiSelect"] [data-tag],[data-testid="stMultiSelect"] [data-tag] *{color:#10110E}
button[data-variant="pills"][aria-checked="true"] p{color:#10110E}
.st-key-page,.st-key-page .stRadio{width:100%!important;max-width:100%}
.st-key-page [role="radiogroup"]{position:relative;flex-wrap:wrap;gap:4px;padding:3px}
@media(max-width:640px){.st-key-page [role="radiogroup"]{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none}}
.st-key-page [data-testid="stRadioOption"]{position:relative;padding:10px 16px;border-radius:12px;white-space:nowrap;cursor:pointer}
.st-key-page [data-testid="stRadioOption"]>div>div:first-child{display:none}
.st-key-page [data-testid="stRadioOption"] p{font-size:16px;line-height:24px;font-weight:600;color:#10110E;white-space:nowrap}
.st-key-page [data-testid="stRadioOption"]:hover{background:#F6F7F3}
.st-key-page [data-testid="stRadioOption"][data-selected="true"]{background:#EEFFC2}
.st-key-page [data-testid="stRadioOption"][data-focus-visible]{outline:2px solid #10110E}
</style>""")


def esc(v) -> str:
    return html.escape(str(v or ""))


_ATTENTION: set[str] | None = None   # 스크립트가 다시 돌 때마다 처음부터 계산(판단 로그를 배지마다 다시 읽지 않게)


def attention_ids() -> set[str]:
    global _ATTENTION
    if _ATTENTION is None:
        _ATTENTION = {a["event_id"] for a in backend().attention()}
    return _ATTENTION


def badge_html(row: dict) -> str:
    """판단 배지. 재생이 남긴 처리 실패(badge_of 가 ⚠️ 로 표시)는 빨간 배지."""
    text = badge_of(row, BADGE, attention_ids())
    if text.startswith("⚠️"):
        return f'<span class="pp-badge b-err">{esc(text.removeprefix("⚠️").strip())}</span>'
    return f'<span class="pp-badge {BADGE_CLASS.get(row.get("decision"), "b-silent")}">{esc(text)}</span>'


def short_ts(ts: str) -> str:
    """2026-12-14T09:05:00 → 12/14 09:05"""
    return f"{ts[5:7]}/{ts[8:10]} {ts[11:16]}" if len(ts) >= 16 else ts


def revisit_html(r: dict) -> str:
    d = str(r.get("revisit_at") or "")[:10]
    return f'<span class="pp-badge b-defer">{d[5:7]}/{d[8:10]}에 다시 봐요</span>' if len(d) == 10 else ""


def approval_html(meta: dict, reqs: list[dict], drafts: dict[str, str], why: list[str] | None = None) -> tuple[str, set[str]]:
    """승인 카드의 보여 주기 부분(머리·판단 근거·행동별 표·초안). 카드에 넣은 초안 이름도 돌려준다.
    why: 서브에이전트 보고서에서 코드가 뽑은 "이렇게 판단했어요" 줄(메일에서 온 글자가 섞일 수 있어 모두 esc)."""
    used: set[str] = set()
    acts = []
    for a in reqs:
        rows = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in action_rows(a, meta))
        name = Path(str((a.get("args") or {}).get("draft_path") or "")).name
        draft = ""
        if name in drafts:
            used.add(name)
            draft = f'<div class="pp-draft">{esc(drafts[name].strip())}</div>'
        acts.append(f'<div class="pp-act"><div class="no">{a["index"] + 1}</div><div>'
                    f'<b>{esc(ACTION_LABEL.get(a["name"], a["name"]))}</b><p class="meta">{esc(approval_text(a))}</p>'
                    f'<dl class="pp-kv">{rows}</dl>{draft}</div></div>')
    head = (f'<div class="row"><span class="pp-badge b-act">승인 필요</span>'
            f'<span class="meta">받은 날 {esc(meta.get("received", ""))}</span></div>'
            f'<h3>{esc(subject_of(meta))}</h3><p class="meta">{esc(sender_of(meta))}</p>'
            f'<p style="margin-top:16px">아래 {len(reqs)}가지를 하려고 해요. 누르기 전에는 아무것도 보내지 않아요.</p>')
    if why:
        head += ('<div class="pp-why"><b>이렇게 판단했어요</b><ul>'
                 + "".join(f"<li>{esc(w)}</li>" for w in why) + "</ul></div>")
    return f'<div class="pp">{head}{"".join(acts)}</div>', used


def effective_today() -> tuple[str, bool]:
    """사이드바 판단 기준일. 데모 모드는 시나리오 기준일(DEFAULT_TODAY)로 고정하고, 실제 모드만 입력을 검사한다."""
    if st.session_state.get("mode", "데모") == "데모":
        return DEFAULT_TODAY, True
    return resolve_today(st.session_state.get("today", DEFAULT_TODAY), DEFAULT_TODAY)


def backend():
    mode = st.session_state.get("mode", "데모")
    today_iso, _ = effective_today()
    key = f"be-{mode}-{today_iso}"   # 기준일이 바뀌면 그 날짜의 백엔드를 따로 만든다
    if key not in st.session_state:
        if mode == "데모":
            st.session_state[key] = DemoBackend()
        else:
            from dotenv import load_dotenv

            load_dotenv(ROOT / ".env")
            ws = Path(os.environ.get("CPA_WORKSPACE") or ROOT / "workspace")
            st.session_state[key] = LocalBackend(ws, today=date.fromisoformat(today_iso))
    return st.session_state[key]


def notes() -> list[str]:
    return st.session_state.setdefault(f"notes-{st.session_state.get('mode', '데모')}", [])


def run(fn, *args):
    """에이전트 호출 공통 처리: 캘린더 일시 오류·입력 오류는 경고로 보여 주고 화면은 유지한다."""
    try:
        with st.spinner("에이전트가 판단하는 중…"):
            return fn(*args)
    except CalendarUnavailable as e:
        flash("warning", f"구글 캘린더에 잠시 연결할 수 없어요. 승인은 그대로 남아 있으니 잠시 후 같은 결정을 다시 보내 주세요. ({e})")
    except (ValueError, FileExistsError, RuntimeError) as e:
        flash("error", str(e).splitlines()[0])
    except Exception as e:  # noqa: BLE001  모델 키·네트워크 등 예상 못 한 오류도 화면은 유지하고 안내만
        flash("error", error_text(e))
    return None


def show_trace(be, eid: str, expanded: bool = False) -> None:
    """에이전트가 이 판단에 이른 과정 (CPA-26): Deep Agents 계획(write_todos)·서브에이전트·읽은 파일·승인."""
    text = be.run_trace(eid)
    if text:
        with st.expander("🧭 에이전트가 한 일 (계획 · 서브에이전트 · 근거)", expanded=expanded):
            body = text.split("\n", 1)[1] if text.startswith("# ") else text
            # 카드 안이라 제목을 작게, 진행 중 항목([~])은 체크박스가 아니라 표시로
            # 물결표(14:00~15:00)가 짝을 이루면 마크다운이 취소선으로 그리므로 글자 그대로 보이게 막는다
            st.markdown(body.replace("\n## ", "\n##### ").replace("- [~] ", "- ⏳ ").replace("~", "\\~"))


def flash(level: str, text: str) -> None:
    """경고·오류를 다음 화면까지 남긴다(arrive 뒤 st.rerun 이 바로 지워 버리지 않게)."""
    st.session_state.setdefault("flash", []).append((level, text))


def show_flash() -> None:
    for level, text in st.session_state.pop("flash", []):
        (st.warning if level == "warning" else st.error)(text)


@st.cache_resource
def jobs() -> dict[str, dict]:
    """실제 에이전트 판단을 돌리는 백그라운드 작업(브라우저 연결이 끊겨도 판단은 끝까지 간다). event_id → 상태."""
    return {}


def _judge_in_background(be, eid: str) -> dict:
    job = {"done": False, "result": None, "error": None}
    jobs()[eid] = job

    def work():
        try:
            job["result"] = be.judge(eid)
        except Exception as e:  # noqa: BLE001 — 화면에 보여 줄 오류
            job["error"] = e
        finally:
            job["done"] = True

    threading.Thread(target=work, name=f"judge-{eid}", daemon=True).start()
    return job


def judging(eid: str) -> bool:
    j = jobs().get(eid)
    return bool(j) and not j["done"]


def arrive(be, mail_id: str, *, saved: bool = False) -> None:
    if be.mode == "demo":
        r = run(be.arrive, mail_id)
    else:
        if not saved and run(be.save, mail_id) is None:
            return
        job = _judge_in_background(be, mail_id)
        with st.spinner("에이전트가 판단하는 중… (1~2분, 창을 닫아도 판단은 계속돼요)"):
            while not job["done"]:
                time.sleep(0.5)
        r = run(_raise_or_return, job)
    line = arrival_note(r, subject_of(be.meta(mail_id)))   # 승인 요청 + 알림 전용 ACT (CPA-124). SILENT·DEFER 는 알리지 않는다
    if line:
        notes().insert(0, line)


def _raise_or_return(job: dict) -> dict:
    if job["error"] is not None:
        raise job["error"]
    return job["result"]


def finish(be, eid: str, decisions: dict[int, dict], note: str) -> None:
    r = run(be.resume, eid, decisions)
    if not r and st.session_state.get("flash"):
        st.rerun()  # 승인 실패 안내를 다음 클릭까지 미루지 않는다.
    if r:
        notes().insert(0, f"{note}: {subject_of(be.meta(eid))}")
        st.rerun()


# ---------------- 랜딩 (레이아웃 제안 (a)) ----------------
# 처음 들어오면 블랙 바탕 첫 화면을 보여 주고, "데모로 시작하기"를 누르면 브리핑으로 들어간다.
# 랜딩에서만 Streamlit 배경·사이드바를 바꾸는 규칙을 넣는다(들어간 뒤 화면에는 영향 없음).
LANDING_CSS = """<style>
[data-testid="stAppViewContainer"],[data-testid="stHeader"]{background:#10110E}
[data-testid="stSidebar"],[data-testid="stSidebarCollapsedControl"]{display:none}
.stButton button[kind="secondary"]{background:transparent;border:1px solid #4A4D45}
.stButton button[kind="secondary"] p{color:#FFFFFF}
.pp-land{color:#fff;font-size:16px;line-height:26px}
.pp-land h1{font-size:56px;line-height:66px;font-weight:800;letter-spacing:-0.03em;color:#fff;margin:40px 0 0;padding:0}
.pp-land .lead{font-size:20px;line-height:30px;color:#C9CCC3;margin:24px 0 8px}
.pp-land .proof{display:flex;gap:12px;flex-wrap:wrap;margin-top:8px}
.pp-land .proof span{border:1px solid #2F322B;border-radius:999px;padding:6px 12px;font-size:14px;color:#D8DBD1}
.pp-land .steps{display:grid;grid-template-columns:repeat(3,1fr);gap:24px;padding:32px 0 24px;margin-top:40px;border-top:1px solid #2A2C27}
.pp-land .steps .n{font-size:14px;font-weight:700;color:#BBFF00}
.pp-land .steps h3{font-size:20px;line-height:28px;font-weight:700;margin:8px 0;padding:0;color:#fff}
.pp-land .steps p{margin:0;color:#A9AD9F;font-size:14px;line-height:20px}
.pp-land .mascot{display:flex;align-items:center;justify-content:center;height:100%;padding-top:48px}
</style>"""


def show_landing() -> None:
    st.html(LANDING_CSS)
    # st.html 은 인라인 svg 를 걸러내서 data URI 이미지로 넣는다. 마스코트는 다크 로고에서 글자 부분을 잘라 낸 것.
    svg = (ASSETS / "passport-dark.svg").read_text(encoding="utf-8")
    uri = lambda t: "data:image/svg+xml;base64," + base64.b64encode(t.encode("utf-8")).decode("ascii")  # noqa: E731
    logo = f'<img src="{uri(svg)}" alt="PassPort" style="height:32px">'
    mark = svg.replace('viewBox="59 114 2112 502"', 'viewBox="59 114 490 502"')
    mascot = f'<img src="{uri(mark)}" alt="PassPort 마스코트" style="width:100%;max-width:260px">'
    left, right = st.columns([2, 1])
    with left:
        st.html(f'<div class="pp-land"><div>{logo}</div>'
                '<h1>지원할 곳만 골라<br>초안까지 준비해요</h1>'
                '<p class="lead">구직 마감일에서 거꾸로 계산해 지금 할 지원만 승인을 요청해요.<br>'
                '나머지 메일에는 조용히 있고, 왜 조용했는지 기록해 둬요.</p></div>')
        b1, b2, b3 = st.columns(3)
        if b1.button("데모로 시작하기", type="primary", width="stretch"):
            st.session_state["entered"] = True
            st.session_state["mode"] = "데모"
            st.rerun()
        if b3.button("이력서 작성", width="stretch"):
            st.session_state.update(entered=True, mode="데모", page="이력서 작성")
            st.rerun()
        if b2.button("판단 기록 보기", width="stretch"):
            st.session_state.update(entered=True, page="타임라인")
            st.rerun()
        st.html('<div class="pp-land"><div class="proof"><span>회귀 시나리오 14건으로 판단 확인</span>'
                '<span>보내기 전 수신처·파일 확인</span><span>외부 행동은 모두 승인 후</span></div></div>')
    with right:
        st.html(f'<div class="pp-land"><div class="mascot" style="max-width:280px;margin:0 auto">{mascot}</div></div>')
    st.html('<div class="pp-land"><div class="steps">'
            '<div><span class="n">01 메일을 읽어요</span><h3>받은 메일·공고 정리</h3><p>채용 메일과 공고를 읽고 같은 원문은 미리 걸러요.</p></div>'
            '<div><span class="n">02 거꾸로 계산해요</span><h3>마감일 역산·알림 제외 규칙</h3><p>중복·쿨다운·일정·주간 여력을 코드로 확인해요.</p></div>'
            '<div><span class="n">03 승인을 받아요</span><h3>초안과 함께 한 번에</h3><p>회신·일정 등록은 누르기 전까지 보내지 않고, 지원서는 초안까지만 준비해요.</p></div>'
            '</div></div>')


if not st.session_state.get("entered"):
    show_landing()
    st.stop()


# ---------------- 사이드바: 모드 · 알림 패널 · 메일 도착 ----------------
with st.sidebar:
    st.radio("모드", ["데모", "실제 에이전트"], key="mode", horizontal=True,
             help="데모는 모델 없이 미리 정한 판단을 보여 줘요. 실제 에이전트는 .env 의 키로 workspace/ 에서 돌아요.")
    if st.session_state["mode"] == "실제 에이전트":
        st.text_input("판단 기준일", DEFAULT_TODAY, key="today",
                      help="YYYY-MM-DD 형식이에요. 바꾸면 그 날짜를 기준으로 판단해요.")
    today_iso, today_ok = effective_today()
    if not today_ok:   # 잘못된 날짜는 기본값으로 판단하고 화면은 유지한다
        st.warning(f"판단 기준일은 YYYY-MM-DD 형식이어야 해요. 기본값 {DEFAULT_TODAY}로 판단해요.")
    be = backend()
    st.markdown("### 알림")
    st.metric("승인 대기", f"{len(be.pending())}건")
    st.caption(f"기준일 {today_iso} · 할 일이 있을 때만 알려요")
    for line in notes()[:6]:
        st.write(line)
    if not notes():
        st.caption("아직 알릴 일이 없어요.")
    st.divider()
    st.markdown("### 메일 도착")
    left = be.mails_left()
    if left:
        pick = st.selectbox("새로 도착할 메일·공고", left,
                            format_func=lambda m: f'{m["scenario"]} · {m.get("label") or subject_of(m["meta"])}')
        if st.button("메일 도착", type="primary", width="stretch"):
            arrive(be, pick["id"])
            st.rerun()
        if be.mode == "demo" and st.button("남은 메일 전부 도착", width="stretch"):
            for m in left:
                arrive(be, m["id"])
            st.rerun()
    else:
        st.caption("데모 메일을 모두 받았어요.")
    if be.mode != "demo" and be.attention():
        st.divider()
        st.markdown("### 확인 필요")
        st.caption("자동으로는 더 보지 않는 메일이에요. 원인을 보고, 고친 뒤 다시 판단해 주세요.")
        for a in be.attention():
            eid = a["event_id"]
            subj = subject_of(be.meta(eid)) or eid
            with st.container(border=True):
                st.markdown(f"**{subj}**")
                st.caption(f'{a["cause"]} · {a["reason"]}' if a["reason"] else a["cause"])
                if judging(eid):
                    st.caption("⏳ 판단 중")
                elif st.button("다시 판단", key=f"ra-{eid}", width="stretch",
                               help="원인을 고치지 않았으면 같은 오류가 날 수 있어요."):
                    arrive(be, eid, saved=True)
                    st.rerun()
    if be.mode != "demo" and be.unapplied_jobs():   # CPA-125: 사용자가 직접 지원한 공고를 기록
        st.divider()
        st.markdown("### 지원할 공고")
        st.caption("지원서를 직접 냈으면 기록해 주세요. 지원 수·페이스와 이후 전형 메일 처리에 쓰여요.")
        for j in be.unapplied_jobs()[:8]:
            due = f' · 마감 {j["deadline"].strftime("%m/%d")}' if j["deadline"] else " · 상시"
            st.caption(f'{j["title"]}{due}')
            if st.button("지원 완료로 기록", key=f'ap-{j["slug"]}-{j["job_id"]}', width="stretch"):
                try:
                    be.mark_applied(j["slug"], j["job_id"])
                    notes().insert(0, f'✅ 지원 완료 기록: {j["title"]}')
                except ValueError as e:
                    st.warning(str(e))
                st.rerun()
    if be.mode != "demo":
        for eid in be.undecided():
            subj = subject_of(be.meta(eid)) or eid
            if judging(eid):
                st.caption(f"⏳ 판단 중: {subj}")
                if st.button("새로고침", key=f"rf-{eid}", width="stretch"):
                    st.rerun()
            elif st.button(f"🔁 다시 판단: {subj}", key=f"rj-{eid}", width="stretch",
                           help="판단이 중간에 멈춘 메일이에요(창이 닫혔거나 오류). 다시 판단해요."):
                arrive(be, eid, saved=True)
                st.rerun()
    if be.mode == "demo" and st.button("처음부터", width="stretch"):
        for k in [k for k in st.session_state if str(k).startswith(("be-데모-", "resume-demo-", "preferred-style-demo", "setup-demo"))]:
            st.session_state.pop(k, None)
        st.session_state.pop("notes-데모", None)
        st.rerun()

show_flash()
log = be.decisions()
seen = {event_id_of(r) for r in log} | {p["event_id"] for p in be.pending()}
quiet = silence_rows(log)
PAGES = ["오늘의 브리핑", "승인 대기", "타임라인", "알림 제외 내역", "받은 메일", "이력서 작성", "워크스페이스"]
page_counts = {"승인 대기": len(be.pending()), "알림 제외 내역": len(quiet)}
page = st.radio("작업 선택", PAGES, key="page", horizontal=True, label_visibility="collapsed",
                format_func=lambda p: f"{p} ({page_counts[p]})" if p in page_counts else p)


def go(name: str) -> None:
    """버튼의 on_click 에서만 부른다(메뉴를 그린 뒤에는 page 를 바꿀 수 없다)."""
    st.session_state["page"] = name


# ---------------- 오늘의 브리핑 (레이아웃 제안 (b), CPA-132) ----------------
def rule_counts(rows: list[dict]) -> str:
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.get("rule") or ""] = counts.get(r.get("rule") or "", 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    rest = sum(n for _, n in ranked[3:])   # 합계가 건수와 맞게 (CPA-107)
    return " · ".join(f"{RULE_LABEL.get(k, k)} {n}" for k, n in ranked[:3]) + (f" 외 {rest}건" if rest else "")


def goal_html(g: dict, today: date) -> str:
    width = min(100, round(100 * g["load"] / g["cap"]))
    cells = [("구직 마감", d_day(g["deadline"], today), f'{g["deadline"]} · 목표: {g["role"]} 1곳 합격', ""),
             ("주간 페이스", f'{g["load"]} / {g["cap"]}', "이번 주 지원·테스트·면접",
              f'<div class="pp-bar"><i style="width:{width}%"></i></div>'),
             ("진행 중 전형", f'{g["in_progress"]}곳', g["stages"] or "아직 없어요", ""),
             ("알림 제외", f"{len(quiet)}건", rule_counts(quiet) or "아직 없어요", "")]
    return '<div class="pp"><div class="pp-goal">' + "".join(
        f'<div><div class="meta">{k}</div><div class="v">{esc(v)}</div>{bar}<div class="meta">{esc(m)}</div></div>'
        for k, v, m, bar in cells) + "</div></div>"


def task_html(title: str, sub: str, when: str, dday: str, why: str) -> str:
    return (f'<div class="pp-task"><div><b>{esc(title)}</b><p class="meta">{esc(sub)}</p></div>'
            f'<div><b>{esc(when)}</b><p class="meta">{esc(dday)}</p></div><p>{esc(why)}</p></div>')


def actions_text(p: dict) -> str:
    return " · ".join(ACTION_LABEL.get(a["name"], a["name"]) for a in p["approvals"])


def show_briefing() -> None:
    today = date.fromisoformat(today_iso)
    st.caption(f"기준일 {today_iso} · 구직 마감일에서 거꾸로 계산해 지금 할 일만 승인을 요청해요")
    st.title("오늘의 브리핑")
    pend = be.pending()
    try:
        goal, jobs_ = goal_strip(be.ws, today), good_jobs(be.ws, today)
        sched = schedule(be.ws, today, log, pend, jobs_)
    except (ValueError, OSError) as e:   # 목표가 아직 없거나 파일 형식이 깨졌을 때도 승인할 일은 보여 준다
        st.warning(f"목표·일정을 읽지 못했어요. 워크스페이스에서 목표를 저장해 주세요. ({str(e).splitlines()[0]})")
        goal, jobs_, sched = None, [], []
    if goal:
        st.html(goal_html(goal, today))
    left, right = st.columns([2, 1], gap="medium")
    with left:
        st.subheader("오늘의 할 일")
        with st.container(border=True):
            if pend:
                p = pend[0]
                meta = be.meta(p["event_id"])
                why = f'<p style="margin-top:8px">{esc(p["why"][0])}</p>' if p.get("why") else ""
                st.html(f'<div class="pp"><span class="pp-badge b-act">승인 필요</span><h3>{esc(subject_of(meta))}</h3>'
                        f'<p class="meta">{esc(sender_of(meta))} · {esc(actions_text(p))}</p>{why}</div>')
                st.button("검토하고 승인", type="primary", on_click=go, args=("승인 대기",))
            else:
                st.html('<div class="pp"><span class="pp-badge b-silent">지금 할 일 없음</span><h3>승인할 일이 없어요</h3>'
                        '<p class="meta">할 일이 생기면 그때만 알려 드릴게요.</p></div>')
        rows = [task_html(subject_of(be.meta(p["event_id"])), sender_of(be.meta(p["event_id"])), "승인 대기", "",
                          actions_text(p)) for p in pend[1:]]
        rows += [task_html(i["title"], "등록된 일정", day_label(i["date"]), d_day(i["date"], today), "")
                 for i in todo_items(sched, today)]
        if rows:
            with st.container(border=True):
                st.html(f'<div class="pp">{"".join(rows)}</div>')
        st.subheader("지금 지원할 만한 공고")
        with st.container(border=True):
            if jobs_:
                room = max(0, goal["cap"] - goal["load"])
                why = "구직 마감 전에 전형이 끝나요 · " + (f"이번 주 {room}자리 남음" if room else "이번 주는 가득 찼어요")
                st.html('<div class="pp">' + "".join(
                    task_html(j["role"], j["company"], day_label(j["deadline"]) if j["deadline"] else "상시",
                              d_day(j["deadline"], today) if j["deadline"] else "", why) for j in jobs_[:3]) + "</div>")
            else:
                st.html('<div class="pp"><p>아직 지원하지 않은 공고 중에 조건에 맞는 것이 없어요.</p>'
                        '<p class="meta">지원하려는 공고를 워크스페이스에 넣으면 마감이 이른 순으로 보여 드려요.</p></div>')
                st.button("공고 넣기", on_click=go, args=("워크스페이스",))
    with right:
        st.subheader("일정")
        with st.container(border=True):
            st.html('<div class="pp">' + ("".join(
                f'<div class="pp-sched"><div class="d"><small>{d_day(i["date"], today)}</small>{i["date"].day}</div><div>'
                f'<b>{esc(i["title"])}</b><p class="meta">{day_label(i["date"])}'
                + (f' {esc(i["start"])}' + (f'~{esc(i["end"])}' if i["end"] else "") + " KST" if i["start"] else "")
                + (f' · {esc(i["note"])}' if i["note"] else "") + "</p></div></div>" for i in sched[:5])
                or '<p class="meta">다가오는 일정이 없어요.</p>') + "</div>")
        st.subheader("조용히 넘긴 메일")
        with st.container(border=True):
            st.html(f'<div class="pp"><b>알림 제외한 메일 {len(quiet)}건</b>'
                    f'<p class="meta">{esc(rule_counts(quiet)) or "아직 없어요"}</p></div>')
            st.button("이유 보기", on_click=go, args=("알림 제외 내역",), disabled=not quiet)


if page != "워크스페이스":
    leave_setup(be)
if page == "오늘의 브리핑":
    show_briefing()
elif page == "이력서 작성":
    resume_workspace(be, seen, subject_of)
elif page == "워크스페이스":
    setup_workspace(be, date.fromisoformat(today_iso), go)

# ---------------- 승인 카드 (CPA-25) ----------------
if page == "승인 대기":
    st.title("승인 대기")
    pend = be.pending()
    if not pend:
        st.info("승인할 일이 없어요. 사이드바에서 메일을 도착시켜 보세요.")
    for p in pend:
        eid, reqs = p["event_id"], p["approvals"]
        meta = be.meta(eid)
        with st.container(border=True):
            drafts = be.drafts(eid)
            card, used = approval_html(meta, reqs, drafts, p.get("why"))
            st.html(card)   # 초안은 여기서 고치지 않는다(카드 뒤 초안이 바뀌면 executor 가 실행을 멈춤)
            for name, text in drafts.items():
                if name not in used:
                    with st.expander(f"초안 보기: {name}", expanded=True):
                        st.text(text)
            show_trace(be, eid)
            c1, c2, _, c3 = st.columns([1.4, 1.2, 1.4, 0.8])
            if c1.button(f"{len(reqs)}건 승인하고 보내기", key=f"ok-{eid}", type="primary", width="stretch"):
                finish(be, eid, all_decisions(reqs, "approve"), "✅ 승인")
            with c2.popover("수정 후 승인", width="stretch"):
                picks, fields = {}, {}
                for a in reqs:
                    i = a["index"]
                    picks[i] = st.radio(ACTION_LABEL.get(a["name"], a["name"]), ["approve", "reject"], key=f"pk-{eid}-{i}",
                                        format_func=lambda v: "승인" if v == "approve" else "거절", horizontal=True)
                    fields[i] = {}
                    for k, v in (a.get("args") or {}).items():
                        val = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
                        # 초안 파일·폴더 경로는 여기서 바꾸지 않는다(카드 뒤 초안이 바뀌면 executor 가 실행을 멈춤)
                        fields[i][k] = st.text_input(ARG_LABEL.get(k, k), val, key=f"tx-{eid}-{i}-{k}",
                                                     disabled=(arg_locked(k) or picks[i] == "reject"))
                if st.button("이대로 보내기", key=f"ed-{eid}"):
                    try:
                        finish(be, eid, fields_to_decisions(reqs, picks, fields, "수정 중 거절"), "✏️ 수정 후 처리")
                    except ValueError as e:
                        st.error(str(e))
            with c3.popover("거절…", type="tertiary", width="stretch"):
                why = st.radio("이유", REJECT_REASONS, key=f"why-{eid}")
                if st.button("거절하기", key=f"no-{eid}"):
                    finish(be, eid, all_decisions(reqs, "reject", why), "🚫 거절")

# ---------------- 타임라인 (CPA-24) ----------------
if page == "타임라인":
    st.title("타임라인")
    if not log:
        st.info("아직 기록이 없어요.")
    for r in reversed(log):
        eid = event_id_of(r)
        subj = subject_of(be.meta(eid)) or r.get("event", "")
        ts = r.get("ts", "")[11:19]
        if r["kind"] == "decision":
            st.html(f'<div class="pp"><div class="row"><span class="meta">{esc(ts)}</span>{badge_html(r)}'
                    f'<span class="pp-badge b-silent" title="{esc(r.get("rule"))}">{esc(RULE_LABEL.get(r.get("rule"), r.get("rule")))}</span>'
                    f'<b>{esc(subj)}</b></div>'
                    f'<p style="margin-top:4px">{esc(reason_of(r))}</p></div>')
            show_trace(be, eid)
        else:
            text, cls, line, link = result_parts(r, be.outbox(eid))
            a = f' · <a href="{esc(link)}" target="_blank">구글 캘린더에서 보기</a>' if link else ""
            st.html(f'<div class="pp"><div class="row"><span class="meta">{esc(ts)}</span>'
                    f'<span class="pp-badge {cls}">{esc(text)}</span><span>{esc(line)}{a}</span></div></div>')

# ---------------- 침묵 기록 ----------------
ALL, LATER = "전체", "다시 볼 예정"


def silence_filter(rows: list[dict]) -> list[dict]:
    """규칙 칩 필터(전체 · 규칙별 · 다시 볼 예정). 칩은 한국어, 행 배지는 규칙 코드 그대로."""
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.get("rule") or ""] = counts.get(r.get("rule") or "", 0) + 1
    later = sum(1 for r in rows if r.get("revisit_at"))
    order = list(RULE_LABEL)
    opts = [ALL, *sorted(counts, key=lambda k: order.index(k) if k in order else len(order))] + ([LATER] if later else [])
    label = {ALL: f"전체 {len(rows)}", LATER: f"다시 볼 예정 {later}",
             **{k: f"{RULE_LABEL.get(k, k)} {n}" for k, n in counts.items()}}
    pick = st.pills("규칙으로 거르기", opts, default=ALL, format_func=label.get, key="si-filter",
                    label_visibility="collapsed") or ALL
    if pick == ALL:
        return rows
    return [r for r in rows if r.get("revisit_at")] if pick == LATER else [r for r in rows if r.get("rule") == pick]


if page == "알림 제외 내역":
    st.title("알림 제외 내역")
    st.caption(f"알리지 않은 메일 {len(quiet)}건과 그 이유예요. '왜 안 알려줬어?'에 답하는 곳이에요.")
    shown = silence_filter(quiet) if quiet else []
    rows_col, rules_col = st.columns([2, 1], gap="medium")
    with rules_col.container(border=True):
        st.html('<div class="pp"><b>어떤 메일을 조용히 넘기나요</b><ul style="margin:12px 0 0;padding-left:18px">' + "".join(
            f"<li><b>{esc(RULE_LABEL[k])}</b> {esc(v)}</li>" for k, v in RULE_HELP.items())
            + '</ul><p class="meta" style="margin-top:12px">중복·쿨다운·전형 일정·주간 여력은 모델이 아니라 코드로 계산해요.</p></div>')
    with rows_col:
        if not quiet:
            st.info("아직 알림에서 뺀 메일이 없어요.")
        for r in shown:
            eid = event_id_of(r)
            evi = "".join(f'<div class="pp-evi">근거 <code>{esc(ev.get("path"))}</code> “{esc(ev.get("excerpt"))}”</div>'
                          for ev in r.get("evidence") or [])
            with st.container(border=True):
                st.html(f'<div class="pp pp-srow"><div class="lhs"><span class="pp-badge b-silent">{esc(r.get("rule"))}</span>'
                        f'{revisit_html(r)}<span class="meta">{esc(short_ts(r.get("ts", "")))}</span></div>'
                        f'<div><div class="s">{esc(subject_of(be.meta(eid)))}</div><div class="r">{esc(reason_of(r))}</div>{evi}</div>'
                        f'<div>{badge_html(r)}</div></div>')
                with st.expander("원문 보기"):
                    st.text(be.body(eid) or "원문 파일이 없어요.")
                show_trace(be, eid)

# ---------------- 받은 메일 ----------------
if page == "받은 메일":
    st.title("받은 메일")
    if not seen:
        st.info("받은 메일이 없어요.")
    for eid in sorted(seen):
        meta = be.meta(eid)
        with st.expander(f"{sender_of(meta)} · {subject_of(meta)}"):
            st.text(be.body(eid))
            if meta.get("kind") == "job":
                resume_panel(be, eid)
