"""python -m ingest <이력서 파일> [-o 출력 경로]"""
import argparse
import sys

from dotenv import load_dotenv
from common.console import use_utf8_output


def main(argv: list[str] | None = None) -> int:
    use_utf8_output()   # 한국어 Windows(cp949)에서 출력 때문에 죽지 않게 (CPA-106)
    parser = argparse.ArgumentParser(prog="python -m ingest", description="이력서(PDF·Word·한글)를 resume.md로 변환")
    parser.add_argument("source", help=".pdf / .docx / .hwp / .hwpx 파일")
    parser.add_argument("-o", "--out", help="resume.md 출력 경로 (기본: workspace/my/resume.md, essays.md는 같은 폴더)")
    parser.add_argument("--text-only", action="store_true", help="LLM 없이 추출 텍스트(개인정보 마스킹)만 출력")
    args = parser.parse_args(argv)

    if args.text_only:
        from ingest.extract import extract_text
        from ingest.privacy import mask_pii

        print(mask_pii(extract_text(args.source)))
        return 0

    load_dotenv()
    from agent.profile_builder import ingest_resume

    path = ingest_resume(args.source, args.out)
    print(f"저장: {path}, {path.parent / 'essays.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
