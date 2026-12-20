"""결과 메일: 최종 합격·날짜 없는 합격 기록 (CPA-124)."""
import shutil
from datetime import date
from pathlib import Path

import pytest

from agent import records
from wsformat.check import check
from wsformat.load import read_frontmatter
from wsformat.schema import InboxEvent

REPO_WS = Path(__file__).resolve().parents[1] / "workspace"
TODAY = date(2026, 12, 14)


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "workspace"
    shutil.copytree(REPO_WS, root)
    return root

SCHEDULE = {"status": "OK", "kind": "mail_schedule", "company_slug": "core-works", "job_id": "server",
            "dates": [{"date": "2026-12-18", "time": "14:00", "meaning": "1차 기술면접", "stage": "interview1", "excerpt": "12월 18일"},
                      {"date": "2026-12-16", "time": "", "meaning": "회신 마감", "excerpt": "16일까지"}],
            "summary": "서류 합격, 1차 면접 12/18"}


# ---------- 결과 메일: 최종 합격·날짜 없는 합격 (CPA-124) ----------

def test_offer_mail_sets_offer_without_date(ws):
    facts = {**SCHEDULE, "kind": "mail_pass", "dates": [], "offer": True, "summary": "코어웍스 최종 합격 안내, 처우 협의 예정"}
    path = records.update_application("e30", facts, {"decision": "ACT", "rule": "FIT"}, TODAY, workspace=ws)
    meta, body = read_frontmatter(path)
    assert meta["stage"] == "offer" and meta["result"] == "offer" and "(e30)" in body
    assert check(ws) == []


def test_pass_mail_without_date_is_recorded_but_keeps_stage(ws):
    facts = {**SCHEDULE, "kind": "mail_pass", "dates": [], "summary": "서류 합격, 면접 일정은 추후 안내"}
    path = records.update_application("e31", facts, {"decision": "ACT", "rule": "FIT"}, TODAY, workspace=ws)
    meta, body = read_frontmatter(path)
    assert meta["stage"] == "document" and meta["result"] == "in_progress" and "(e31)" in body


def test_schedule_mail_without_date_still_ignored(ws):
    facts = {**SCHEDULE, "dates": []}
    assert records.update_application("e32", facts, {"decision": "ACT", "rule": "FIT"}, TODAY, workspace=ws) is None


def test_offer_comes_from_intake_not_words(ws):
    """최종 합격 여부는 intake의 offer 값만 본다. 요약에 '최종 합격'·'오퍼'가 들어가도 offer가 false면 offer로 기록하지 않는다."""
    for summary in ("2차 면접 합격, 최종 합격자 발표는 12/30", "오퍼레이션 직무 서류 합격"):
        facts = {**SCHEDULE, "kind": "mail_pass", "dates": [], "offer": False, "summary": summary}
        path = records.update_application("e33", facts, {"decision": "ACT", "rule": "FIT"}, TODAY, workspace=ws)
        meta, _ = read_frontmatter(path)
        assert meta["stage"] == "document" and meta["result"] == "in_progress"


def test_stage_comes_from_intake_date_stage(ws):
    """전형 단계는 dates[].stage만 본다. 설명에 '2차'가 있어도 stage가 test면 test, stage가 비었으면 전형 일정으로 보지 않는다."""
    facts = {**SCHEDULE, "dates": [{"date": "2026-12-20", "meaning": "2차 코딩테스트", "stage": "test", "excerpt": "x"},
                                   {"date": "2026-12-15", "meaning": "2차 서류 제출 마감", "stage": "", "excerpt": "y"}]}
    path = records.update_application("e34", facts, {"decision": "ACT", "rule": "FIT"}, TODAY, workspace=ws)
    meta, _ = read_frontmatter(path)
    assert meta["stage"] == "test" and str(meta["next_step_at"]) == "2026-12-20"
    # 단어 목록이 몰랐던 표현도 intake가 단계를 정하면 그대로 쓴다
    facts = {**SCHEDULE, "dates": [{"date": "2026-12-22", "meaning": "Technical interview", "stage": "interview1", "excerpt": "z"}]}
    path = records.update_application("e35", facts, {"decision": "ACT", "rule": "FIT"}, TODAY, workspace=ws)
    assert read_frontmatter(path)[0]["stage"] == "interview1"


# ---------- PR #99 리뷰에서 재현한 오판 4건 (intake가 offer=false, 발표일 stage="" 로 정리한 facts) ----------

def _apply(ws, eid, facts):
    path = records.update_application(eid, facts, {"decision": "ACT", "rule": "FIT"}, TODAY, workspace=ws)
    return read_frontmatter(path)[0]


def test_review_case1_pass_mail_with_result_announcement_date(ws):
    facts = {**SCHEDULE, "kind": "mail_pass", "offer": False, "summary": "서류 합격, 1차 면접 12/18",
             "dates": [{"date": "2026-12-18", "meaning": "1차 면접", "stage": "interview1", "excerpt": "a"},
                       {"date": "2026-12-30", "meaning": "최종 합격자 발표", "stage": "", "excerpt": "b"}]}
    meta = _apply(ws, "r1", facts)
    assert meta["stage"] == "interview1" and meta["result"] == "in_progress" and str(meta["next_step_at"]) == "2026-12-18"


def test_review_case2_schedule_mail_with_earlier_announcement_date(ws):
    facts = {**SCHEDULE, "offer": False,
             "dates": [{"date": "2026-12-16", "meaning": "최종 합격자 발표", "stage": "", "excerpt": "a"},
                       {"date": "2026-12-18", "meaning": "1차 면접", "stage": "interview1", "excerpt": "b"}]}
    meta = _apply(ws, "r2", facts)
    assert meta["stage"] == "interview1" and str(meta["next_step_at"]) == "2026-12-18"


def test_review_case3_and_4_words_in_summary_are_not_offer(ws):
    for i, summary in enumerate(("오퍼레이션 직무 서류 합격 안내", "서류 합격. 최종 합격 시 처우는 내규에 따름")):
        meta = _apply(ws, f"r{3 + i}", {**SCHEDULE, "kind": "mail_pass", "dates": [], "offer": False, "summary": summary})
        assert meta["stage"] == "document" and meta["result"] == "in_progress"


def test_old_facts_without_new_fields_are_not_offer(ws):
    """offer·stage 필드가 없는 옛 facts(필드 추가 전 기록)는 최종 합격으로 보지 않고, 단계도 추측하지 않는다."""
    old = {**SCHEDULE, "kind": "mail_pass", "summary": "코어웍스 최종 합격 안내",
           "dates": [{"date": "2026-12-18", "meaning": "최종 면접", "excerpt": "a"}]}
    meta = _apply(ws, "r5", old)
    assert meta["stage"] == "document" and meta["result"] == "in_progress"
