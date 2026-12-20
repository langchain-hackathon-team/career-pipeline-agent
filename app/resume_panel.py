"""독립 작성 화면과 받은 메일에서 공유하는 이력서 편집기."""
from hashlib import sha256
from pathlib import Path

import streamlit as st

from agent.resume_ai import RewriteError, read_style, rewrite, save_style
from agent.resume_editor import STYLES, archive, documents, evidence, intro, suggest


def resume_workspace(be, seen, subject_of):
    st.title("이력서 작성")
    jobs = {eid: (subject_of(be.meta(eid)), be.body(eid)) for eid in sorted(seen)
            if be.meta(eid).get("kind") == "job"}
    if be.mode == "demo":
        # 샘플을 미리 봐도 메일 도착 순서나 승인 상태를 바꾸지 않는다.
        for m in be.mails_left():
            if m["meta"].get("kind") == "job":
                jobs[m["id"]] = (subject_of(m["meta"]), m["body"])
        st.caption("데모 공고와 가상 이력서로 연습해요. 메일 도착과 승인 기록은 바뀌지 않아요.")
    if not jobs:
        st.info("채용공고를 받으면 여기에서 공고에 맞는 이력서를 작성할 수 있어요.")
        return
    settings, preview = st.columns([2, 3], gap="large")
    with settings.container(border=True):
        st.subheader("공고와 문체")
        eid = st.selectbox("지원할 공고", sorted(jobs), format_func=lambda k: jobs[k][0] or k,
                           key=f"resume-{be.mode}-job-select")
        with st.expander("공고 원문 보기"):
            st.text(jobs[eid][1])
        resume_panel(be, eid, job=jobs[eid][1], preview=preview)


def resume_panel(be, eid, *, job=None, preview=None):
    demo = be.mode == "demo"
    mode = be.mode
    source = Path(__file__).parent / "demo/resume.md" if demo else be.ws / "my/resume.md"
    if preview is None and not st.checkbox("이력서 다듬기", key=f"resume-{mode}-{eid}"):
        return
    if not source.is_file():
        st.info("먼저 이력서를 등록해 주세요.")
        return
    resume = source.read_text(encoding="utf-8")
    if job is None:
        job = be.body(eid)
    prefix = f"resume-{mode}-{eid}-{sha256((resume + job).encode()).hexdigest()[:12]}-"
    if preview is not None:
        prefix += "workspace-"
    rows = evidence(resume, job)
    tags = list(dict.fromkeys(t for row in rows for t in row.tags))
    st.caption(("가상 이력서" if demo else "등록한 이력서") + "와 공고에 함께 나온 표현입니다. 실제 경험과 일치하는 키워드만 선택하세요.")
    if not tags:
        st.info("경력·프로젝트 항목에서 공고와 일치하는 키워드를 찾지 못했어요.")
        return
    chosen = st.multiselect("소개 키워드 (최대 3개)", tags, default=tags[:1], max_selections=3, key=prefix+"tags")
    if not chosen:
        st.info("소개할 키워드를 하나 이상 골라 주세요.")
        return
    if preview is None:
        st.text(intro(chosen, rows))
    preference = f"preferred-style-{mode}"
    saved = read_style(mode)
    style = st.selectbox("문체", STYLES, index=STYLES.index(saved or STYLES[0]), key=prefix+"style")
    st.caption("저장하면 앱을 다시 열어도 같은 기기와 실행 모드에서 이 문체를 사용해요. 저장하는 정보는 문체 이름뿐이에요.")
    if st.button("다음 공고에도 이 문체 사용", key=prefix+"save"):
        try:
            save_style(mode, style)
        except OSError:
            st.error("문체를 저장하지 못했어요. 설정 폴더의 쓰기 권한을 확인해 주세요.")
        else:
            saved = style
            st.session_state[preference] = style
            st.success("문체를 저장했어요.")
    if saved and st.button("저장한 문체 지우기", key=prefix+"forget"):
        try:
            save_style(mode, None)
        except OSError:
            st.error("저장한 문체를 지우지 못했어요.")
        else:
            st.session_state.pop(preference, None)
            st.success("다음 공고부터 기본 문체로 돌아가요.")
    if demo:
        st.caption("데모는 무료 규칙 제안만 사용해요. AI 재작성은 실제 에이전트 모드에서 사용할 수 있어요.")
    else:
        st.caption("AI 재작성 버튼을 누르면 해당 원문 한 줄과 문체, 관련 키워드를 모델에 보내요. API 비용이 발생할 수 있어요.")
    target = preview if preview is not None else st
    with target.container(border=preview is not None):
        if preview is not None:
            st.subheader("이력서 미리보기")
            st.caption("한 줄 소개")
            st.text(intro(chosen, rows))
        edit_experience(rows, chosen, style, prefix, demo, eid, preview is not None)


def edit_experience(rows, chosen, style, prefix, demo, eid, standalone):
    ai = {}
    choices = {}
    selected = [r for r in rows if any(t in chosen for t in r.tags)]
    for row in selected:
        suggestion, why = suggest(row, style, chosen)
        key = prefix + str(row.number) + "-" + style + "-" + ",".join(chosen)
        st.divider()
        st.caption(row.source + " · " + " / ".join(t for t in chosen if t in row.tags))
        st.text("원문  " + row.text)
        st.text("제안  " + suggestion)
        st.caption(why)
        options = ["원문 유지", "제안 채택", "직접 수정"]
        if not demo:
            result_key = key + "-ai"
            if st.button("AI로 이 문장 다시 쓰기", key=key+"-generate"):
                try:
                    with st.spinner("문장을 다듬고 있어요…"):
                        result = rewrite(row, style, chosen)
                except RewriteError as error:
                    st.warning(str(error))
                except Exception:
                    st.error("AI 요청에 실패했어요. 모델 설정과 연결을 확인해 주세요. 기존 제안은 유지됩니다.")
                else:
                    st.session_state[result_key] = result
            if result_key in st.session_state:
                ai[row.number] = st.session_state[result_key]
                st.text("AI 제안  " + ai[row.number])
                st.caption("채택 전에 사실관계와 본인 기여도를 확인하세요.")
                options.append("AI 제안 채택")
                key += sha256(ai[row.number].encode()).hexdigest()[:12]
        action = st.radio("반영 방법", options, horizontal=True, key=key)
        edited = st.text_area("수정할 문장", ai.get(row.number, suggestion), key=key+"edit") if action == "직접 수정" else ""
        choices[row.number] = action, edited
    try:
        files = documents(selected, chosen, style, choices, ai)
        payload = archive(files, eid)
    except ValueError as error:
        st.warning(str(error))
        return
    if standalone:
        st.divider()
        st.subheader("최종 경험 초안")
        st.text(files["resume-rewrite.md"].split("\n\n", 2)[-1].replace("## ", ""))
    st.caption("선택한 경험만 담은 검토용 파일 3개입니다. 원본과 제출용 초안은 바뀌지 않아요.")
    st.download_button("소개·이력서·수정 내역 내려받기", payload, "PassPort-resume.zip",
                       "application/zip", key=prefix+"zip", type="primary", width="stretch")
