"""지원 기록 공용 함수 (CPA-125)."""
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



# ---------- 지원 기록 (CPA-125) ----------

def test_create_application_and_refuses_duplicate(ws):
    path = records.create_application("core-works", "data", TODAY, "지원 완료 | 화면", workspace=ws)
    meta, body = read_frontmatter(path)
    assert meta["stage"] == "document" and meta["result"] == "in_progress" and "지원 완료 / 화면" in body
    with pytest.raises(ValueError):
        records.create_application("core-works", "data", TODAY, "다시", workspace=ws)
