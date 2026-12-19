"""CPA-108(점검 M-4) 쿨타임 우회: intake slug가 비거나 틀려도 gate가 이벤트 회사 이름으로 쿨타임을 검사한다."""
import pytest

from agent.subagents.tools import gate
from evals import dataset

TODAY = "2026-12-16"


@pytest.fixture
def s4(tmp_path):
    ws = dataset.prepare("S4", tmp_path / "ws")
    for e in ("s4-1", "s4-3"):
        dataset.deliver("S4", e, ws)
    return ws


def _run(ws, event, slug, job_id=""):
    return gate(f"/inbox/{event}.md", slug, job_id, TODAY, workspace=ws)


@pytest.mark.parametrize("slug", ["coral-data", "", "coral", "코랄데이터"])
def test_cooldown_company_blocks_whatever_slug_intake_gave(s4, slug):
    r = _run(s4, "s4-1", slug)
    assert r.blocked and r.rule == "COOLDOWN", r.skipped


def test_cooldown_lifting_in_period_keeps_revisit_reason_with_empty_slug(s4):
    # CPA-79: 막히면 GateReport.reason은 비고, 사유는 마지막 검사 결과에 있다
    # intake가 slug만 비우고 공고 값(접수 마감·전형 기간·회사 유형)은 맞게 넘긴 경우
    r = gate("/inbox/s4-3.md", "", "", TODAY, deadline="2027-01-12", process_weeks=2, company_type="mid", workspace=s4)
    assert r.blocked and r.rule == "COOLDOWN"
    assert "재검토 2027-01-05" in r.checks[-1].reason


def test_other_existing_slug_is_replaced_by_event_company(s4):
    r = _run(s4, "s4-1", "keystone-lab")
    assert r.blocked and r.rule == "COOLDOWN"
    assert any("coral-data" in e.path for e in r.evidence)
    assert any("slug 불일치: intake keystone-lab → 이벤트 회사 coral-data" in s for s in r.skipped)


def test_display_name_variant_in_event_is_resolved(s4):
    p = s4 / "inbox" / "s4-1.md"
    p.write_text(p.read_text(encoding="utf-8").replace("company: 코랄데이터", "company: (주)코랄 데이터"), encoding="utf-8")
    r = _run(s4, "s4-1", "")
    assert r.blocked and r.rule == "COOLDOWN"


def test_new_company_still_passes_and_says_why(s4):
    p = s4 / "inbox" / "s4-1.md"
    p.write_text(p.read_text(encoding="utf-8").replace("코랄데이터", "새솔랩"), encoding="utf-8")
    r = _run(s4, "s4-1", "")
    assert not (r.blocked and r.rule == "COOLDOWN")
    assert "check_cooldown: 처음 보는 회사: 새솔랩" in r.skipped


def test_job_id_with_wrong_or_empty_slug_is_cooldown_not_need_info(s4):
    # 기존 공고(job_id)도 회사를 코드가 정하므로 틀린 slug 때문에 공고를 못 찾아 NEED_INFO가 되지 않는다
    job = next((s4 / "companies" / "coral-data" / "jobs").glob("*.md")).stem
    for slug in ("", "coral"):
        r = _run(s4, "s4-1", slug, job_id=job)
        assert r.status == "OK" and r.blocked and r.rule == "COOLDOWN", (slug, r.reason)


def test_ongoing_application_mail_still_skips_cooldown(tmp_path):
    ws = dataset.prepare("S5", tmp_path / "ws")
    dataset.deliver("S5", "s5-5", ws)
    r = gate("/inbox/s5-5.md", "", "", TODAY, workspace=ws)
    assert r.status == "OK" and not r.blocked
    assert "check_cooldown: 진행 중 전형 메일" in r.skipped
