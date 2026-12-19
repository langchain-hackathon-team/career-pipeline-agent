import struct
import zipfile
import zlib

import docx
import pytest

from ingest.extract import UnsupportedFormat, extract_text, parse_hwp_records
from ingest.privacy import mask_pii
from ingest.render import render_resume_md
from ingest.schema import Experience, Resume

SAMPLE_LINES = ["김가상 이력서", "기술: Python, FastAPI, PostgreSQL", "2025.07 ~ 2025.12 가상테크 백엔드 인턴"]


def test_docx_reads_paragraphs_and_tables(tmp_path):
    d = docx.Document()
    for line in SAMPLE_LINES:
        d.add_paragraph(line)
    table = d.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "학력"
    table.rows[0].cells[1].text = "가상대학교 컴퓨터공학 학사"
    path = tmp_path / "resume.docx"
    d.save(path)

    text = extract_text(path)
    for line in SAMPLE_LINES:
        assert line in text
    assert "학력 | 가상대학교 컴퓨터공학 학사" in text


def test_hwpx_reads_sections_in_order(tmp_path):
    ns = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"'

    def section(*paras):
        body = "".join(f"<hp:p><hp:run><hp:t>{p}</hp:t></hp:run></hp:p>" for p in paras)
        return f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {ns}>{body}</hs:sec>'

    path = tmp_path / "resume.hwpx"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/hwp+zip")
        zf.writestr("Contents/section1.xml", section(SAMPLE_LINES[2]))
        zf.writestr("Contents/section0.xml", section(*SAMPLE_LINES[:2]))

    assert extract_text(path).split("\n") == SAMPLE_LINES


def _record(tag_id: int, payload: bytes) -> bytes:
    return struct.pack("<I", tag_id | (len(payload) << 20)) + payload


def test_hwp_para_text_records_skip_controls():
    ctrl = struct.pack("<H", 11) + b"\x00" * 14  # 확장 제어 문자(표 등): 8 WCHAR
    para1 = "김가상".encode("utf-16-le") + ctrl + "이력서".encode("utf-16-le") + struct.pack("<H", 13)
    para2 = "Python, FastAPI".encode("utf-16-le")
    stream = _record(66, b"\x00" * 22) + _record(67, para1) + _record(68, b"\x00" * 12) + _record(67, para2)

    assert parse_hwp_records(stream) == "김가상이력서\nPython, FastAPI"
    # 실제 파일의 BodyText는 raw deflate로 압축돼 있다.
    comp = zlib.compressobj(wbits=-15)
    packed = comp.compress(stream) + comp.flush()
    assert parse_hwp_records(zlib.decompress(packed, -15)).startswith("김가상")


def test_pdf_text(tmp_path):
    content = b"BT /F1 12 Tf 72 720 Td (Backend Intern Resume) Tj ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path = tmp_path / "resume.pdf"
    path.write_bytes(out)

    assert "Backend Intern Resume" in extract_text(path)


def test_unsupported_format(tmp_path):
    path = tmp_path / "resume.txt"
    path.write_text("x", encoding="utf-8")
    with pytest.raises(UnsupportedFormat):
        extract_text(path)


def test_mask_pii():
    text = "연락처 010-1234-5678 / gasang@example.com / 990101-1234567 / 2025.07 ~ 2025.12"
    masked = mask_pii(text)
    assert "010-1234-5678" not in masked and "[전화번호]" in masked
    assert "[이메일]" in masked and "[주민번호]" in masked
    assert "2025.07 ~ 2025.12" in masked  # 날짜는 건드리지 않는다


def test_render_keeps_fixed_sections():
    md = render_resume_md(
        Resume(
            name="김가상",
            target_role="백엔드 개발자 (신입)",
            skills=["Python", "FastAPI"],
            experiences=[Experience(organization="가상테크", role="백엔드 인턴", period="2025.07 ~ 2025.12",
                                    highlights=["주문 API 응답 시간 40% 단축"])],
        ),
        "resume.pdf",
    )
    headings = [line for line in md.splitlines() if line.startswith("## ")]
    assert headings == ["## 요약", "## 기술 스택", "## 경력", "## 프로젝트", "## 학력",
                        "## 자격·어학", "## 수상", "## 활동", "## 링크"]
    assert "- Python" in md and "주문 API 응답 시간 40% 단축" in md
    assert md.startswith("---\nsource: resume.pdf\n")


def test_essays_rendered_verbatim_and_placeholder():
    from ingest.render import render_essays_md
    from ingest.schema import Essay

    body = "학생회 사물함 신청 페이지를 만들며\n동시 요청 문제를 처음 겪었습니다."
    md = render_essays_md(Resume(essays=[Essay(title="성장과정", body=body)]), "p01.hwpx")
    assert "## 성장과정" in md and body in md
    # 자기소개서가 없어도 파일은 같은 형태로 만든다 (이전 지원자 글이 남지 않도록)
    assert "(원문에 없음)" in render_essays_md(Resume(), "cv.pdf")


def test_frontmatter_survives_yaml_special_chars():
    import yaml

    md = render_resume_md(Resume(name="김가상", target_role="백엔드: 서버 #1"), "이력서 #2: 최종.pdf")
    meta = yaml.safe_load(md.split("---")[1])
    assert meta == {"source": "이력서 #2: 최종.pdf", "name": "김가상",
                    "target_role": "백엔드: 서버 #1", "career_level": ""}


def test_resume_schema_has_no_optional_fields():
    # 구조화 출력은 선택 필드가 24개를 넘으면 400(Schema is too complex)을 낸다 → 전부 필수로 보낸다
    from ingest.schema import Resume

    schema = Resume.model_json_schema()
    for node in [schema, *schema.get("$defs", {}).values()]:
        assert set(node.get("required", [])) == set(node["properties"]), node.get("title")
