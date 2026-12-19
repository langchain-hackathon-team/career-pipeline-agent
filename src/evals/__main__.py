"""CLI: python -m evals run | score | report (see eval/README.md 7-9).

run calls real models and costs money. score re-judges saved records without running the agent.
"""
from __future__ import annotations

import argparse
import os
import subprocess
from datetime import datetime
from pathlib import Path

from . import dataset, report
from common.console import use_utf8_output


def _commit() -> str:
    git = lambda *a: subprocess.run(["git", *a], cwd=dataset.REPO, capture_output=True, text=True).stdout.strip()  # noqa: E731
    return git("rev-parse", "--short", "HEAD") + ("-dirty" if git("status", "--porcelain") else "")


def main(argv: list[str] | None = None) -> int:
    use_utf8_output()   # 한국어 Windows(cp949)에서 출력 때문에 죽지 않게 (CPA-106)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--env", help=".env path (API keys are never printed)")
    ap = argparse.ArgumentParser(prog="python -m evals", description="CPA-48 e2e 평가")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", parents=[common], help="시나리오 재생 + 채점")
    p.add_argument("ids", nargs="*", help="예: S1 S3A (생략하면 S1-S5 전부). 장기 시나리오 L1은 이름을 줘야 돈다")
    p.add_argument("-k", type=int, default=3, help="재생 횟수 (기본 3)")
    p.add_argument("--local", action="store_true", help="LangSmith 실험 없이 로컬에서만 실행")
    p.add_argument("--no-judge", action="store_true", help="코드 채점만")
    p.add_argument("--out", default=str(dataset.REPO / "runs" / "eval"))
    p = sub.add_parser("score", parents=[common], help="저장된 기록을 다시 채점 (로컬 결과만 갱신)")
    p.add_argument("dir")
    p.add_argument("--no-judge", action="store_true")
    p = sub.add_parser("report", parents=[common], help="집계만 다시")
    p.add_argument("dir")
    p.add_argument("--human", action="store_true", help="LangSmith의 human.* 점수를 가져와 반영")
    a = ap.parse_args(argv)
    if a.env:
        from dotenv import load_dotenv

        load_dotenv(a.env, override=False)

    judge = None
    if a.cmd != "report" and not a.no_judge:
        from .judge import RagasJudge

        judge = RagasJudge()    # fail on a missing key before any agent run

    if a.cmd == "run":
        ids = a.ids or dataset.scenario_ids()
        if unknown := set(ids) - set(dataset.scenario_ids(longrun=True)):
            ap.error(f"없는 시나리오: {', '.join(sorted(unknown))}")
        if a.k < 1:
            ap.error("-k는 1 이상이어야 합니다")
        # pid keeps two runs started in the same second apart (CPA-100)
        root = Path(a.out) / f"{datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}"
        # Long-run scenarios are not in the LangSmith dataset (no rubric), so they always run locally
        if a.local or any(dataset.is_longrun(s) for s in ids):
            from .record import run_scenario

            for n in range(1, a.k + 1):
                for sid in ids:
                    out = root / sid / f"r{n}"
                    run_scenario(sid, out)
                    report.score_run(out, judge)
                    print(f"{sid} r{n} 완료", flush=True)
        else:
            from langsmith import Client

            from . import experiment

            from agent.build import DEFAULT_MODEL, prompt_version
            from .judge import DEFAULT_MODEL as JUDGE_MODEL

            client = Client()
            ds = experiment.sync(client)
            data = list(client.list_examples(dataset_id=ds.id, example_ids=[experiment.example_id(s) for s in ids]))
            name = experiment.run(client, data, root, judge, repeats=a.k, metadata={
                "commit": _commit(), "prompt_version": prompt_version(), "AGENT_MODEL": os.environ.get("AGENT_MODEL") or DEFAULT_MODEL,
                "LLM_JUDGE_MODEL": (os.environ.get("LLM_JUDGE_MODEL") or JUDGE_MODEL) if judge else "없음"})
            client.flush()
            print(f"LangSmith 실험: {name}, 사람 리뷰 큐에 추가: {experiment.queue_reviews(client, root)}건")
    else:
        root = Path(a.dir)
        if a.cmd == "score":
            for rec in sorted(root.glob("*/r*/record.json")):
                report.score_run(rec.parent, judge)
        elif a.human:
            from langsmith import Client

            from . import experiment

            print(f"사람 점수 {experiment.pull_reviews(Client(), root)}건 반영")
    if not report.runs(root):
        ap.error(f"채점된 기록이 없습니다: {root}")
    print(report.write(root))
    print(f"결과: {root}")
    return int(bool(report.build(root)["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
