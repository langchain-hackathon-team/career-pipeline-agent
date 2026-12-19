"""Gmail로 온 공고(kind: mail)도 공고로 등록 (CPA-123)."""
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

NEW_JOB = {"status": "OK", "kind": "job", "company_slug": "", "company_name": "스텔라랩", "job_id": "",
           "role": "백엔드", "company_type": "startup", "deadline": "2026-12-30", "process_weeks": 4,
           "dates": [], "summary": "스텔라랩 백엔드 신입 공고"}

# ---------- Gmail로 온 공고(kind: mail)도 등록 (CPA-123) ----------

def test_mail_event_registers_job_when_intake_says_job(ws):
    ev = InboxEvent(kind="mail", received=TODAY, company="스텔라랩", sender="hr@stella.example",
                    subject="[스텔라랩] 백엔드 개발자 채용 공고")
    path = records.register_job("g01", ev, "# 공고 본문\n", "b" * 40, NEW_JOB, workspace=ws)
    assert path is not None and path.parent.name == "jobs" and path.name == "g01.md"
    meta, _ = read_frontmatter(path)
    assert meta["title"] == "[스텔라랩] 백엔드 개발자 채용 공고" and meta["process_weeks"] == 4


def test_mail_event_not_registered_when_not_job(ws):
    ev = InboxEvent(kind="mail", received=TODAY, company="스텔라랩", sender="hr@stella.example", subject="안내")
    assert records.register_job("g02", ev, "본문\n", "c" * 40, {**NEW_JOB, "kind": "mail_pass"}, workspace=ws) is None
