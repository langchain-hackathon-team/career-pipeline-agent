"""메일 도착 알림 (CPA-124): 승인 요청과 알림 전용 ACT."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import backend as B  # noqa: E402


def test_arrival_note_announces_notify_only_act():
    """승인할 것 없이 ACT로 끝난 결과(합격·불합격 알림)도 알림 목록에 올린다 (CPA-124). SILENT·DEFER는 알리지 않는다."""
    assert B.arrival_note({"status": "waiting_approval"}, "제목") == "🔔 승인 요청: 제목"
    act = B.arrival_note({"status": "done", "decision": {"decision": "ACT", "reason": "최종 합격 안내예요"}}, "제목")
    assert act.startswith("📬 알림: 제목") and "최종 합격" in act
    for d in ("SILENT", "DEFER"):
        assert B.arrival_note({"status": "done", "decision": {"decision": d}}, "제목") is None
    assert B.arrival_note(None, "제목") is None
