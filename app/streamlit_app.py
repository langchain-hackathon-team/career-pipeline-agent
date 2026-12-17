"""타임라인·승인 화면 (CPA-24·25). 실행: streamlit run app/streamlit_app.py

- 데모 모드(기본): 모델·키 없이 미리 정한 판단으로 화면을 보여 준다.
- 실제 에이전트 모드: agent.session(CPA-50)을 직접 불러 workspace/ 에서 돈다. .env 의 모델 키가 필요하다.

에이전트는 할 일이 있을 때만 승인 카드로 알리고, 나머지(SILENT·DEFER)는 알리지 않고 침묵 기록에만 남긴다.
"""
from __future__ import annotations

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

from backend import (ACTION_LABEL, REJECT_REASONS, DemoBackend, LocalBackend, all_decisions,  # noqa: E402
                     approval_text, args_line, badge_of, edited_decisions, event_id_of, reason_of, result_line, sender_of, silence_rows, subject_of)

try:  # CPA-56: 구글 캘린더 일시 오류. 승인 대기는 그대로 남고, 같은 결정을 다시 보내도 안전하다
    from agent.calendar_sync import CalendarUnavailable
except ImportError:  # pragma: no cover
    class CalendarUnavailable(Exception):
        pass

BADGE = {"ACT": "🟢 알림", "DEFER": "🟡 보류", "SILENT": "⚪ 침묵"}
DEFAULT_TODAY = os.environ.get("CPA_TODAY", "2026-12-14")   # 시나리오 기준일

st.set_page_config(page_title="취준 파이프라인 비서", page_icon="📬", layout="wide")


def backend():
    mode = st.session_state.get("mode", "데모")
    key = f"be-{mode}"
    if key not in st.session_state:
        if mode == "데모":
            st.session_state[key] = DemoBackend()
        else:
            from dotenv import load_dotenv

            load_dotenv(ROOT / ".env")
            ws = Path(os.environ.get("CPA_WORKSPACE") or ROOT / "workspace")
            st.session_state[key] = LocalBackend(ws, today=date.fromisoformat(st.session_state.get("today", DEFAULT_TODAY)))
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
    return None


def show_trace(be, eid: str, expanded: bool = False) -> None:
    """에이전트가 이 판단에 이른 과정 (CPA-26): Deep Agents 계획(write_todos)·서브에이전트·읽은 파일·승인."""
    text = be.run_trace(eid)
    if text:
        with st.expander("🧭 에이전트가 한 일 (계획 · 서브에이전트 · 근거)", expanded=expanded):
            body = text.split("\n", 1)[1] if text.startswith("# ") else text
            # 카드 안이라 제목을 작게, 진행 중 항목([~])은 체크박스가 아니라 표시로
            st.markdown(body.replace("\n## ", "\n##### ").replace("- [~] ", "- ⏳ "))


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
    if r and r["status"] == "waiting_approval":
        notes().insert(0, f"🔔 승인 요청: {subject_of(be.meta(mail_id))}")
    # SILENT·DEFER 는 알리지 않는다(침묵 기록에만)


def _raise_or_return(job: dict) -> dict:
    if job["error"] is not None:
        raise job["error"]
    return job["result"]


def finish(be, eid: str, decisions: dict[int, dict], note: str) -> None:
    r = run(be.resume, eid, decisions)
    if r:
        notes().insert(0, f"{note}: {subject_of(be.meta(eid))}")
        st.rerun()


# ---------------- 사이드바: 모드 · 알림 패널 · 메일 도착 ----------------
with st.sidebar:
    st.radio("모드", ["데모", "실제 에이전트"], key="mode", horizontal=True,
             help="데모는 모델 없이 미리 정한 판단을 보여 줘요. 실제 에이전트는 .env 의 키로 workspace/ 에서 돌아요.")
    if st.session_state["mode"] == "실제 에이전트":
        st.text_input("판단 기준일", DEFAULT_TODAY, key="today")
    be = backend()
    st.markdown("### 🔔 알림")
    st.metric("승인 대기", f"{len(be.pending())}건")
    st.caption(f"기준일 {st.session_state.get('today', DEFAULT_TODAY)} · 할 일이 있을 때만 알려요")
    for line in notes()[:6]:
        st.write(line)
    if not notes():
        st.caption("아직 알릴 일이 없어요.")
    st.divider()
    st.markdown("### 📨 메일 도착")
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
        st.session_state.pop("be-데모", None)
        st.session_state.pop("notes-데모", None)
        st.rerun()

show_flash()
st.title("📬 취준 파이프라인 비서")
st.caption("구직 마감일까지 목표 직무 1곳 합격 · 지금 해야 할 일만 승인 요청하고, 나머지는 침묵해요")

log = be.decisions()
quiet = silence_rows(log)
tab_ap, tab_tl, tab_si, tab_in = st.tabs([f"승인 대기 ({len(be.pending())})", "타임라인", f"침묵 기록 ({len(quiet)})", "받은 메일"])

# ---------------- 승인 카드 (CPA-25) ----------------
with tab_ap:
    pend = be.pending()
    if not pend:
        st.info("승인할 일이 없어요. 사이드바에서 메일을 도착시켜 보세요.")
    for p in pend:
        eid, reqs = p["event_id"], p["approvals"]
        meta = be.meta(eid)
        with st.container(border=True):
            st.markdown(f"#### {subject_of(meta)}")
            st.caption(f"{sender_of(meta)} · 받은 날 {meta.get('received', '')}")
            for a in reqs:
                st.markdown(f"**{a['index'] + 1}. {ACTION_LABEL.get(a['name'], a['name'])}** — {approval_text(a)}")
                st.caption(args_line(a))
            for name, text in be.drafts(eid).items():
                with st.expander(f"초안 보기: {name}", expanded=True):
                    st.text(text)   # 초안은 여기서 고치지 않는다(카드 뒤 초안이 바뀌면 executor 가 실행을 멈춤)
            show_trace(be, eid)
            c1, c2, c3 = st.columns(3)
            if c1.button("승인", key=f"ok-{eid}", type="primary", width="stretch"):
                finish(be, eid, all_decisions(reqs, "approve"), "✅ 승인")
            with c2.popover("수정 후 승인", width="stretch"):
                picks, texts = {}, {}
                for a in reqs:
                    i = a["index"]
                    picks[i] = st.radio(ACTION_LABEL.get(a["name"], a["name"]), ["approve", "reject"], key=f"pk-{eid}-{i}",
                                        format_func=lambda v: "승인" if v == "approve" else "거절", horizontal=True)
                    texts[i] = st.text_area("인자(JSON)", json.dumps(a.get("args", {}), ensure_ascii=False, indent=1),
                                            key=f"tx-{eid}-{i}", height=120)
                if st.button("이대로 보내기", key=f"ed-{eid}"):
                    try:
                        finish(be, eid, edited_decisions(reqs, picks, texts, "수정 중 거절"), "✏️ 수정 후 처리")
                    except (ValueError, json.JSONDecodeError) as e:
                        st.error(f"인자 JSON을 확인해 주세요: {e}")
            with c3.popover("거절", width="stretch"):
                why = st.radio("이유", REJECT_REASONS, key=f"why-{eid}")
                if st.button("거절하기", key=f"no-{eid}"):
                    finish(be, eid, all_decisions(reqs, "reject", why), "🚫 거절")

# ---------------- 타임라인 (CPA-24) ----------------
with tab_tl:
    if not log:
        st.info("아직 기록이 없어요.")
    for r in reversed(log):
        eid = event_id_of(r)
        subj = subject_of(be.meta(eid)) or r.get("event", "")
        ts = r.get("ts", "")[11:19]
        if r["kind"] == "decision":
            rule = r.get("rule") or ""
            st.markdown(f"`{ts}` {badge_of(r, BADGE)} **{rule}** · {subj}  \n{reason_of(r)}")
            show_trace(be, eid)
        else:
            st.markdown(f"`{ts}` {result_line(r, be.outbox(eid))}")

# ---------------- 침묵 기록 ----------------
with tab_si:
    st.caption("알리지 않은 메일과 그 이유예요. '왜 안 알려줬어?'에 답하는 곳이에요.")
    if not quiet:
        st.info("아직 침묵한 메일이 없어요.")
    for r in quiet:
        with st.container(border=True):
            extra = f" · {r['revisit_at']}에 다시 봐요" if r.get("revisit_at") else ""
            st.markdown(f"{badge_of(r, BADGE)} **{r.get('rule') or ''}** · {subject_of(be.meta(event_id_of(r)))}")
            st.write(reason_of(r) + extra)
            for ev in r.get("evidence") or []:
                st.caption(f"근거 `{ev.get('path', '')}` — “{ev.get('excerpt', '')}”")
            show_trace(be, event_id_of(r))

# ---------------- 받은 메일 ----------------
with tab_in:
    seen = {event_id_of(r) for r in log} | {p["event_id"] for p in be.pending()}
    if not seen:
        st.info("받은 메일이 없어요.")
    for eid in sorted(seen):
        meta = be.meta(eid)
        with st.expander(f"{sender_of(meta)} · {subject_of(meta)}"):
            st.text(be.body(eid))
