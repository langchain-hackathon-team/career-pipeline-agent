"""CPA-106: 한국어 Windows(cp949) 출력에서 명령이 UnicodeEncodeError로 죽지 않는다."""
import io
import sys

import pytest

from common.console import use_utf8_output


def _cp949():
    return io.TextIOWrapper(io.BytesIO(), encoding="cp949")


def test_cp949_print_fails_without_fix():
    out = _cp949()
    with pytest.raises(UnicodeEncodeError):
        print("예상 종료 — 2027-01-14 → 여유 45일", file=out)
        out.flush()


def test_use_utf8_output_switches_cp949_streams(monkeypatch):
    out, err = _cp949(), _cp949()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    use_utf8_output()
    print("예상 종료 — 2027-01-14 → 여유 45일 ✅")
    print("경고 —", file=sys.stderr)
    out.flush()
    assert out.encoding.lower() == "utf-8" and err.encoding.lower() == "utf-8"
    assert "—" in out.buffer.getvalue().decode("utf-8")


def test_use_utf8_output_leaves_utf8_streams_alone(monkeypatch):
    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    monkeypatch.setattr(sys, "stdout", out)
    use_utf8_output()
    assert sys.stdout is out and out.encoding == "utf-8"


def test_ingest_text_only_survives_cp949_console(monkeypatch, tmp_path):
    """호성님 QA 결함 2: docx·pdf 텍스트에 '—'가 있으면 cp949 콘솔에서 죽던 명령."""
    import ingest.__main__ as cli
    import ingest.extract
    import ingest.privacy

    out = _cp949()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(ingest.extract, "extract_text", lambda src: "경력 — 백엔드 개발 → 2년")
    monkeypatch.setattr(ingest.privacy, "mask_pii", lambda text: text)
    assert cli.main([str(tmp_path / "cv.docx"), "--text-only"]) == 0
    sys.stdout.flush()
    assert "경력 — 백엔드" in out.buffer.getvalue().decode("utf-8")
