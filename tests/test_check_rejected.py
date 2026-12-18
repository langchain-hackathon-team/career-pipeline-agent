"""check_rejected (CPA-80) 단위 테스트: 거절한 지원 제안과 같은 공고가 다른 이벤트로 다시 온 경우."""
import json
from datetime import date

import pytest
from conftest import _md, add_application, add_company, add_job, assert_valid, inbox_job, inbox_mail, ok_shape, set_week, write

from agent.executor import record_rejection
from agent.subagents.tools import _is_input_error
from rules import workspace as wsf
from rules.checks import check_rejected

D = date(2026, 12, 15)          # 거절일
REASON = "국내 SI는 선호가 아니에요. 이 공고는 다시 제안하지 마세요"
# eval S5 overlay 의 거절 행과 같은 모양
PREP = {"company": "orion-si", "date": "2026-12-17", "kind": "prep", "title": "오리온SI AI Engineer 지원 준비"}
DOC = {"company": "orion-si", "date": "2026-12-19", "kind": "document", "title": "오리온SI AI Engineer 서류 마감"}


def reject(ws, args, *, event="orion-job", action="add_calendar_event", reason=REASON, day=D):
    """실제로 거절 행을 쓰는 코드(executor.record_rejection)로 적는다. 형식이 바뀌면 이 테스트가 먼저 깨진다."""
    record_rejection(ws, event, action, args, reason, day)


def job_file(ws, *, posted=None, job_id="ai-engineer", role="AI Engineer"):
    meta = {"title": f"오리온SI {role}", "role": role, "posted": posted, "deadline": "2026-12-19", "process_weeks": 4,
            "status": "open", "source": "", "source_hash": ""}
    return write(ws, f"companies/orion-si/jobs/{job_id}.md", _md(meta, f"# 오리온SI {role}\n"))


def executed(ws, row):
    """승인되어 실행된 행동 한 줄 (executor._outbox 형식)."""
    p = ws / "outbox" / "actions.jsonl"
    p.parent.mkdir(exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": "2026-12-15T10:00:00", **row}, ensure_ascii=False) + "\n")


@pytest.fixture
def orion(ws):
    """오리온SI 폴더(지원·일정 없음, posted 없음) + 마감 D-3 알림 이벤트 s5-3."""
    add_company(ws, "orion-si", "오리온SI", "mid")
    job_file(ws)
    inbox_job(ws, "s5-3", "오리온SI", "[오리온SI] AI Engineer", body="[스케줄러 알림] 관심 공고 마감 D-3\n", received="2026-12-16")
    return ws


# ---- 막는 경우 ----

def test_rejected_prep_card_blocks_deadline_reminder(orion):
    reject(orion, PREP)
    assert_valid(orion)
    g = ok_shape(check_rejected("inbox/s5-3.md"))
    assert (g.blocked, g.rule) == (True, "USER_REJECTED")
    assert g.evidence == "inbox/s5-3.md, my/rejections.md"
    # 판단 로그에서 "왜 안 알려줬어?"에 답할 수 있게 거절일·이벤트·사유 원문이 들어간다
    assert "2026-12-15" in g.reason and "orion-job" in g.reason and REASON in g.reason


def test_rejected_document_card_and_display_name_block(orion):
    reject(orion, {**DOC, "company": "(주)오리온SI"})
    assert check_rejected("/inbox/s5-3.md").blocked is True


def test_rejected_submit_application_blocks(orion):
    reject(orion, {"job_path": "/companies/orion-si/jobs/ai-engineer.md", "draft_dir": "/drafts/orion-job"},
           action="submit_application")
    g = check_rejected("inbox/s5-3.md")
    assert (g.blocked, g.rule) == (True, "USER_REJECTED")


# ---- 통과: 같은 제안이 아님 ----

def test_no_file_and_empty_table_pass(orion):
    g = ok_shape(check_rejected("inbox/s5-3.md"))
    assert (g.blocked, g.rule, g.evidence) == (False, "USER_REJECTED", "")      # 걸린 행이 없으면 근거를 더하지 않는다
    (orion / "my" / "rejections.md").unlink()
    assert check_rejected("inbox/s5-3.md").blocked is False


def test_other_company_passes(orion):
    reject(orion, {**PREP, "company": "nuri-lab", "title": "누리랩 AI Engineer 지원 준비"})
    assert check_rejected("inbox/s5-3.md").blocked is False


def test_same_company_other_role_passes(orion):
    reject(orion, PREP)
    job_file(orion, job_id="data-analyst", role="데이터 분석가")
    inbox_job(orion, "s9", "오리온SI", "[오리온SI] 데이터 분석가", received="2026-12-16")
    assert check_rejected("inbox/s9.md").blocked is False
    # submit_application 거절도 다른 직무 공고는 막지 않는다
    reject(orion, {"job_path": "/companies/orion-si/jobs/ai-engineer.md"}, action="submit_application")
    assert check_rejected("inbox/s9.md").blocked is False


def test_card_title_without_role_passes(orion):
    # 카드 title 에 직무가 없으면 같은 직무인지 알 수 없다 → 막지 않는다(메인 LLM 판단으로 넘김)
    reject(orion, {**PREP, "title": "오리온SI 지원 준비"})
    assert check_rejected("inbox/s5-3.md").blocked is False


def test_mail_event_is_not_checked(orion):
    reject(orion, PREP)
    inbox_mail(orion, "m1", company="오리온SI", subject="[오리온SI] AI Engineer 마감 임박 안내", sender="hr@orion-si.example")
    g = check_rejected("inbox/m1.md")
    assert (g.blocked, g.rule) == (False, "USER_REJECTED")


def test_new_company_without_folder_passes(ws):
    reject(ws, PREP)
    inbox_job(ws, "n1", "오리온SI", "[오리온SI] AI Engineer")
    assert check_rejected("inbox/n1.md").blocked is False


def test_other_actions_and_handwritten_rows_pass(orion):
    reject(orion, {"to": "hr@orion-si.example", "draft_path": "/drafts/orion-job/reply.md"}, action="send_reply")
    reject(orion, {"field": "adjacent_roles", "value": ["AI Engineer"], "reason": "오리온SI"}, action="propose_goal_change")
    # 면접·테스트 일정 거절은 공고 거절이 아니다
    reject(orion, {**PREP, "kind": "interview", "title": "오리온SI AI Engineer 1차 면접"})
    reject(orion, {**PREP, "kind": "test", "title": "오리온SI AI Engineer 과제"})
    # E14 형식: 사람이 적은 행(JSON 아님)
    p = orion / "my" / "rejections.md"
    p.write_text(p.read_text(encoding="utf-8")
                 + "| 2026-12-14 | inbox/e07.md | add_calendar_event (오리온SI AI Engineer 지원 준비) | 직접 할게요 |\n", encoding="utf-8")
    assert check_rejected("inbox/s5-3.md").blocked is False


def test_moving_existing_block_is_not_a_job_rejection(orion):
    # 기존 준비 블록을 옮기자는 제안(replaces_date)을 거절한 것은 그 시간을 거절한 것
    reject(orion, {**PREP, "start": "19:00", "end": "21:00", "replaces_date": "2026-12-16"})
    assert check_rejected("inbox/s5-3.md").blocked is False


# ---- 통과: 거절 뒤 상황이 달라짐 ----

def test_only_prep_time_rejected_while_deadline_card_approved(orion):
    # CPA-78 형태: 준비 블록(start·end) 1개만 거절하고 같은 이벤트의 마감 카드는 승인 → 공고를 거절한 것이 아니다
    reject(orion, {**PREP, "start": "19:00", "end": "21:00"}, reason="그 시간은 안 돼요")
    assert check_rejected("inbox/s5-3.md").blocked is True          # 승인된 카드가 없으면 막힌다
    executed(orion, {"event_id": "orion-job", "action": "add_calendar_event", **DOC})
    set_week(orion, "2026-12-14", [("2026-12-19", "document", "orion-si", "오리온SI AI Engineer 서류 마감")])
    g = ok_shape(check_rejected("inbox/s5-3.md"))
    assert g.blocked is False and "orion-job" in g.reason
    assert "my/rejections.md" in g.evidence


def test_approved_action_of_another_event_or_company_does_not_reopen(orion):
    reject(orion, PREP)
    executed(orion, {"event_id": "other-job", "action": "add_calendar_event", **DOC})                 # 다른 이벤트
    executed(orion, {"event_id": "orion-job", "action": "add_calendar_event", **DOC, "company": "nuri-lab"})  # 다른 회사
    assert check_rejected("inbox/s5-3.md").blocked is True
    executed(orion, {"event_id": "orion-job", "action": "submit_application",
                     "job_path": "companies/orion-si/jobs/ai-engineer.md"})
    assert check_rejected("inbox/s5-3.md").blocked is False


def test_application_file_reopens(orion):
    reject(orion, PREP)
    add_application(orion, "orion-si", "ai-engineer", result="withdrawn")
    assert_valid(orion)
    g = check_rejected("inbox/s5-3.md")
    assert g.blocked is False and "companies/orion-si/applications/ai-engineer.md" in g.evidence


def test_calendar_item_on_or_after_rejection_reopens(orion):
    reject(orion, PREP)
    set_week(orion, "2026-12-07", [("2026-12-10", "other", "orion-si", "오리온SI 설명회")])       # 거절 전 일정
    set_week(orion, "2026-12-14", [("2026-12-17", "interview", "nuri-lab", "누리랩 1차 면접")])   # 다른 회사
    assert check_rejected("inbox/s5-3.md").blocked is True
    set_week(orion, "2026-12-21", [("2026-12-22", "other", "orion-si", "오리온SI 커피챗")])
    g = check_rejected("inbox/s5-3.md")
    assert g.blocked is False and "calendar/2026-W52.md" in g.evidence


def test_reposted_job_reopens(orion):
    reject(orion, PREP)
    job_file(orion, posted="2026-12-15")        # 거절한 날 등록된 공고(같은 공고)
    assert check_rejected("inbox/s5-3.md").blocked is True
    job_file(orion, posted="2027-03-02")        # 다음 시즌에 다시 올라옴
    g = check_rejected("inbox/s5-3.md")
    assert g.blocked is False and "companies/orion-si/jobs/ai-engineer.md" in g.evidence


def test_any_standing_rejection_blocks(orion):
    # 행마다 따로 본다: 승인으로 풀린 행이 있어도 풀리지 않은 거절이 남아 있으면 막는다
    reject(orion, {**PREP, "start": "19:00", "end": "21:00"}, event="old-job", reason="그 시간은 안 돼요", day=date(2026, 12, 1))
    executed(orion, {"event_id": "old-job", "action": "add_calendar_event", **DOC, "date": "2026-11-30"})
    assert check_rejected("inbox/s5-3.md").blocked is False
    reject(orion, PREP)
    assert check_rejected("inbox/s5-3.md").blocked is True


# ---- 입력 오류·표 읽기 ----

def test_missing_event_is_input_error(ws):
    g = check_rejected("inbox/none.md")
    assert g.blocked is True and g.rule == "USER_REJECTED" and _is_input_error(g)


def test_rejections_table_rows(orion):
    reject(orion, PREP)
    reject(orion, {"to": "a@b.example"}, event="inbox/e07.md", action="send_reply", reason="")
    p = orion / "my" / "rejections.md"
    p.write_text(p.read_text(encoding="utf-8") + "| 2026-12-14 | e08 | send_reply (손으로 적음) | 직접 쓸게요 |\n", encoding="utf-8")
    rows = wsf.rejections(orion)
    assert [(r.date, r.event, r.action) for r in rows] == [
        (D, "orion-job", "add_calendar_event"), (D, "e07", "send_reply"), (date(2026, 12, 14), "e08", "send_reply")]
    assert rows[0].args == PREP and rows[0].reason == REASON
    assert rows[1].reason == "사유 없음" and rows[2].args is None
