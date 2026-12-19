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
            "dates": [{"date": "2026-12-18", "time": "14:00", "meaning": "1차 기술면접", "excerpt": "12월 18일"},
                      {"date": "2026-12-16", "time": "", "meaning": "회신 마감", "excerpt": "16일까지"}],
            "summary": "서류 합격, 1차 면접 12/18"}


# ---------- 결과 메일: 최종 합격·날짜 없는 합격 (CPA-124) ----------

def test_offer_mail_sets_offer_without_date(ws):
    facts = {**SCHEDULE, "kind": "mail_pass", "dates": [], "summary": "코어웍스 최종 합격 안내, 처우 협의 예정"}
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
