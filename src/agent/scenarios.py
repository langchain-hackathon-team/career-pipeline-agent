"""회귀 시나리오 일괄 실행 (CPA-8): tests/scenarios/E0x 를 각각 임시 workspace 에서 재생하고 결과를 남긴다.

시나리오 하나: 기본 workspace 복사 → overlay 덮기 → inbox 넣기 → replay.replay_inbox(기준일 = expected.today,
승인 = expected.approval.user) → runs/<시각>/<E0x>/ 에 decisions.jsonl·outbox·초안·result.json.
마지막에 기대값(decision·rule·승인 요청·실행)과 실제를 나란히 보여 주는 summary.md 를 쓴다.
정식 채점(근거 문장·초안 검사 등)은 CPA-14 몫이다. 여기서는 맞는지 한눈에 보는 표까지만.

실행: python -m agent.scenarios [E01 E07 ...] [--out runs] [--env .env]
실제 모델을 부르므로 비용이 든다. 회귀 때는 SUBAGENT_MODEL 로 서브에이전트 모델을 낮출 수 있다.
"""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from . import replay, session
from common.console import use_utf8_output

REPO = Path(__file__).resolve().parents[2]
SCENARIOS = REPO / "tests" / "scenarios"
BASE_WS = REPO / "workspace"


def prepare(scenario_dir: Path, dest: Path) -> Path:
    """기본 workspace + overlay + inbox 를 dest/workspace 로 만든다."""
    ws = dest / "workspace"
    shutil.copytree(BASE_WS, ws, ignore=shutil.ignore_patterns("logs", "outbox", "drafts"))
    for sub in ("overlay", "inbox"):
        src = scenario_dir / sub
        if src.is_dir():
            shutil.copytree(src, ws if sub == "overlay" else ws / "inbox", dirs_exist_ok=True)
    return ws


def decider(expected: dict) -> replay.Decider:
    user = (expected.get("approval") or {}).get("user", "approve")
    return replay.reject_all("시나리오: 사용자가 거절") if user == "reject" else replay.approve_all


def _jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def run_one(scenario_dir: Path, out: Path, **kw: Any) -> dict:
    expected = json.loads((scenario_dir / "expected.json").read_text(encoding="utf-8"))
    # Windows: sqlite checkpointer 파일이 아직 열려 있으면 임시 폴더 삭제가 PermissionError로 실패해 실행 전체가 멈춘다 → 정리 오류는 무시
    with tempfile.TemporaryDirectory(prefix=f"cpa8-{scenario_dir.name}-", ignore_cleanup_errors=True) as tmp:
        ws = prepare(scenario_dir, Path(tmp))
        t0 = time.monotonic()
        error = None
        try:
            results = replay.replay_inbox(ws, expected["today"], decide=decider(expected), **kw)
        except Exception as e:  # 한 시나리오 실패가 전체를 멈추지 않게 기록만
            results, error = [], f"{type(e).__name__}: {e}"
        error = error or next((r["error"] for r in results if r.get("error")), None)   # 재생이 DEFER 로 넘긴 오류 (CPA-72)
        logs = _jsonl(ws / "logs" / "decisions.jsonl")
        actions = _jsonl(ws / "outbox" / "actions.jsonl")
        out.mkdir(parents=True, exist_ok=True)
        for rel in ("logs/decisions.jsonl", "outbox/actions.jsonl", "logs/seen.jsonl", "my/rejections.md"):
            if (ws / rel).exists():
                shutil.copy2(ws / rel, out / Path(rel).name)
        if (ws / "logs" / "runs").is_dir():          # 실행 기록 (CPA-64)
            shutil.copytree(ws / "logs" / "runs", out / "runs", dirs_exist_ok=True)
        if (ws / "drafts").is_dir():
            shutil.copytree(ws / "drafts", out / "drafts", dirs_exist_ok=True)
    final = next((r for r in reversed(logs) if r.get("kind") == "decision" and r.get("event") == expected["event"]), {})
    row = {
        "scenario": scenario_dir.name, "seconds": round(time.monotonic() - t0, 1), "error": error,
        "expected": {"decision": expected.get("decision"), "rule": expected.get("rule"),
                     "requests": (expected.get("approval") or {}).get("requests", []),
                     "executed": (expected.get("approval") or {}).get("executed", [])},
        "actual": {"decision": final.get("decision"), "rule": final.get("rule"), "reason": final.get("reason"),
                   "requests": [a["action"] for a in logs if a.get("kind") == "approval"],
                   "executed": [a["action"] for a in actions]},
        "results": [{k: r.get(k) for k in ("event", "status", "archived", "updated")} for r in results],
        "usage": _usage(results),
    }
    e, a = row["expected"], row["actual"]
    row["match"] = {"decision": e["decision"] == a["decision"], "rule": e["rule"] == a["rule"],
                    "requests": sorted(e["requests"]) == sorted(a["requests"]),
                    "executed": sorted(e["executed"]) == sorted(a["executed"])}
    if error:   # 오류 난 이벤트는 재생이 DEFER·INSUFFICIENT_EVIDENCE로 남겨(CPA-72) 정답이 DEFER면 맞은 것처럼 보인다 → 모두 틀림 (CPA-104)
        row["match"] = {k: False for k in row["match"]}
    (out / "result.json").write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    return row


def _usage(results: list[dict]) -> dict:
    """시나리오 안 이벤트들의 하네스 사용 합계 (agent.trace.HarnessUsage)."""
    total: dict[str, int] = {}
    for r in results:
        for k, v in (r.get("usage") or {}).items():
            total[k] = total.get(k, 0) + v
    return total


def summary(rows: list[dict]) -> str:
    ok = lambda b: "O" if b else "X"
    lines = ["| 시나리오 | 기대 | 실제 | decision | rule | 승인 요청 | 실행 | 계획 | 서브에이전트 | 읽은 파일 | 초 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        e, a, m, u = r["expected"], r["actual"], r["match"], r.get("usage") or {}
        got = r["error"] or f"{a['decision']} {a['rule']} 요청{a['requests']} 실행{a['executed']}"
        lines.append(f"| {r['scenario']} | {e['decision']} {e['rule']} 요청{e['requests']} | {got} | {ok(m['decision'])} | "
                     f"{ok(m['rule'])} | {ok(m['requests'])} | {ok(m['executed'])} | {u.get('planning_updates', '-')} | "
                     f"{u.get('subagent_calls', '-')} | {u.get('files_read', '-')} | {r['seconds']} |")
    n = len(rows)
    lines.append("")
    lines.append("맞음: " + ", ".join(f"{k} {sum(r['match'][k] for r in rows)}/{n}" for k in ("decision", "rule", "requests", "executed")))
    errors = [r["scenario"] for r in rows if r["error"]]
    if errors:   # 오류 시나리오는 위에서 모두 틀림으로 셌다 (CPA-104)
        lines.append(f"오류 {len(errors)}건 (모두 틀림으로 셈): {', '.join(errors)}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    use_utf8_output()   # 한국어 Windows(cp949)에서 출력 때문에 죽지 않게 (CPA-106)
    ap = argparse.ArgumentParser(description="회귀 시나리오 일괄 실행 (CPA-8)")
    ap.add_argument("ids", nargs="*", help="예: E01 E07 (생략하면 전부)")
    ap.add_argument("--scenarios", default=str(SCENARIOS))
    ap.add_argument("--out", default=str(REPO / "runs"))
    ap.add_argument("--env", help=".env 경로 (API 키는 출력하지 않는다)")
    a = ap.parse_args(argv)
    if a.env:
        from dotenv import load_dotenv

        load_dotenv(a.env, override=False)
    dirs = sorted(p for p in Path(a.scenarios).iterdir() if (p / "expected.json").exists())
    if a.ids:
        dirs = [p for p in dirs if p.name in set(a.ids)]
    out = Path(a.out) / datetime.now().strftime("%Y%m%d-%H%M%S")
    rows = []
    for d in dirs:
        r = run_one(d, out / d.name)
        rows.append(r)
        print(f"{d.name}: {r['error'] or (r['actual']['decision'], r['actual']['rule'])} ({r['seconds']}s)", flush=True)
    from .build import prompt_version

    text = f"prompt_version: {prompt_version()}\n\n" + summary(rows)   # PR 설명에 붙이는 회귀 결과 (CPA-44)
    (out / "summary.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"결과: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
