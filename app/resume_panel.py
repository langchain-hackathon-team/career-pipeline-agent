"""받은 공고에서만 여는 이력서 검토 화면."""
from hashlib import sha256
from pathlib import Path

import streamlit as st

from agent.resume_editor import STYLES, archive, documents, evidence, intro, suggest


def resume_panel(be, eid):
    demo = be.mode == "demo"
    mode = be.mode
    source = Path(__file__).parent / "demo/resume.md" if demo else be.ws / "my/resume.md"
    if not st.checkbox("이력서 다듬기", key=f"resume-{mode}-{eid}"):
        return
    if not source.is_file():
        st.info("먼저 이력서를 등록해 주세요.")
        return
    resume = source.read_text(encoding="utf-8")
    job = be.body(eid)
    prefix = f"resume-{mode}-{eid}-{sha256((resume + job).encode()).hexdigest()[:12]}-"
    rows = evidence(resume, job)
    tags = list(dict.fromkeys(t for row in rows for t in row.tags))
    st.caption(("가상 이력서" if demo else "등록한 이력서") + "와 공고에 함께 나온 표현입니다. 실제 경험과 일치하는 키워드만 선택하세요.")
    if not tags:
        st.info("경력·프로젝트 항목에서 공고와 일치하는 키워드를 찾지 못했어요.")
        return
    chosen = st.multiselect("소개 키워드 (최대 3개)", tags, default=tags[:1], max_selections=3, key=prefix+"tags")
    if not chosen:
        return
    st.text(intro(chosen, rows))
    preference = f"preferred-style-{mode}"
    style = st.selectbox("문체", STYLES, index=STYLES.index(st.session_state.get(preference, STYLES[0])),
                         key=prefix+"style")
    if st.button("다음 공고에도 이 문체 사용", key=prefix+"save"):
        st.session_state[preference] = style
        st.success("이 세션에서 새로 여는 공고에 적용해요.")
    if preference in st.session_state and st.button("저장한 문체 지우기", key=prefix+"forget"):
        st.session_state.pop(preference)
        st.success("다음 공고부터 기본 문체로 돌아가요.")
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
        action = st.radio("반영 방법", ["원문 유지", "제안 채택", "직접 수정"], horizontal=True, key=key)
        edited = st.text_area("수정할 문장", suggestion, key=key+"edit") if action == "직접 수정" else ""
        choices[row.number] = action, edited
    try:
        files = documents(selected, chosen, style, choices)
        payload = archive(files, eid)
    except ValueError as error:
        st.warning(str(error))
        return
    st.caption("선택한 경험만 담은 검토용 파일 3개입니다. 원본과 제출용 초안은 바뀌지 않아요.")
    st.download_button("소개·이력서·수정 내역 내려받기", payload, "PassPort-resume.zip",
                       "application/zip", key=prefix+"zip")
