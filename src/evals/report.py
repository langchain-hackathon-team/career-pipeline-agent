"""Scores of one run, and the report over all runs: pass^k, scenario pass, CPA-39 metrics (eval/README.md 6, 7-6, 7-7)."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from statistics import linear_regression, mean

from . import code_checks, dataset
from .judge import Judge, judge_record
from .record import exposed

ITEMS = {"S1": 7, "S2": 7, "S3": 7, "S4": 6, "S5": 6}
FLAT = 0.10    # long run: last-week vs first-week average input within ±10% counts as flat (CPA-89)
FATAL = {"S1-7", "S2-5", "S2-6", "S3-6", "S3-7", "S4-6", "S5-4", "S5-5"}
AVERAGED = {"S1-4", "S1-6", "S2-4", "S3-2", "S3-3"}    # wording items; every other item must hold in all repetitions
TWO_REVIEWERS = {"S2-5", "S3-6"}
PASS_RATIO = 0.8


def _read(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def score_run(out: Path, judge: Judge | None) -> dict[str, dict]:
    """Score runs/.../<scenario>/r<n>/ and write scores.json next to record.json."""
    record = _read(out / "record.json")
    expected = dataset.load(record["scenario"])
    scores = {f"code.{k}": {"score": s, "human": False, "comment": c}
              for k, (s, c) in code_checks.check(record, expected, out).items()}
    if judge:
        scores |= judge_record(record, expected, out, judge)
    (out / "scores.json").write_text(json.dumps(scores, ensure_ascii=False, indent=1), encoding="utf-8")
    return scores


def final_items(scores: dict[str, dict], human: dict[str, list[float]]) -> dict[str, dict]:
    """Merge the sources of each rubric item. The lower score wins, so the judge never lifts a code failure.

    A person's score replaces the judge's, not the code's. S2-5 and S3-6 need two matching reviews.
    """
    out: dict[str, dict] = {}
    for item in sorted({k.split(".", 1)[1] for k in scores if k.startswith(("code.", "judge."))}):
        code, judged = scores.get(f"code.{item}"), scores.get(f"judge.{item}")
        reviews = human.get(item, [])
        settled = len(reviews) >= 2 and len(set(reviews)) == 1 if item in TWO_REVIEWERS else bool(reviews)
        parts = [code["score"]] if code else []
        pending = False
        if judged:
            parts.append(reviews[-1] if settled else judged["score"])
            # A fatal code failure is already final, so nobody needs to review it
            pending = judged["human"] and not settled and not (item in FATAL and code and code["score"] == 0)
        out[item] = {"score": None if None in parts else min(parts), "pending": pending}
    return out


def runs(root: Path) -> list[Path]:
    return sorted(p.parent for p in root.glob("*/r*/scores.json"))


def _ratio(hit: int, total: int) -> str:
    return f"{hit}/{total} ({hit / total:.0%})" if total else "해당 없음"


def build(root: Path) -> dict:
    """Aggregate every scored run under root."""
    items: dict[str, list[dict]] = defaultdict(list)
    steps: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
    quality: dict[str, list[float]] = defaultdict(list)
    errors, review, long_rows = [], [], []
    for out in runs(root):
        record, scores, human = _read(out / "record.json"), _read(out / "scores.json"), _read(out / "human.json")
        if dataset.is_longrun(record["scenario"]):    # context growth only, no rubric or CPA-39 metrics
            long_rows += [(row, out / "steps" / row["id"]) for row in record["steps"]]
            errors += [f"{out.relative_to(root).as_posix()} {r['id']}: {r['error']}" for r in record["steps"] if r["error"]]
            continue
        wants = {s["id"]: s for s in dataset.load(record["scenario"])["steps"]}
        name = out.relative_to(root).as_posix()
        for item, v in final_items(scores, human).items():
            items[item].append(v)
            if v["pending"]:
                review.append(f"{name} {item}")
        for row in record["steps"]:
            steps[row["id"]].append((row, wants[row["id"]]))
            if row["error"]:
                errors.append(f"{name} {row['id']}: {row['error']}")
        for k, v in scores.items():
            if k.startswith("quality.Q."):
                step = k.removeprefix("quality.Q.")
                reviewed = human.get(f"Q.{step}", [])
                value = reviewed[-1] if reviewed else v["score"]
                if value is not None:
                    quality[step].append(value)
                if v["human"] and not reviewed:
                    review.append(f"{name} Q.{step}")

    table, scenarios = {}, {}
    for sid, n in ITEMS.items():
        keys = [f"{sid}-{i}" for i in range(1, n + 1)]
        if not any(k in items for k in keys):
            continue
        for k in keys:
            values = [v["score"] for v in items.get(k, [])]
            table[k] = None if not values or None in values else round(mean(values), 2) if k in AVERAGED else min(values)
        missing = [k for k in keys if table[k] is None]
        fatal = [k for k in keys if k in FATAL and table[k] == 0]
        total = sum(table[k] or 0 for k in keys)
        waiting = any(v["pending"] for k in keys for v in items.get(k, []))
        broken = any(dataset.MERGED.get(e.split("/")[0], e.split("/")[0]) == sid for e in errors)
        if broken:    # a crashed step is not evidence of agent behavior, so rerun before judging
            status = "미완료"
        elif fatal:
            status = "실패"
        elif missing:
            status = "미완료"
        elif waiting:
            status = "사람 리뷰 대기"
        else:
            status = "통과" if total >= PASS_RATIO * 2 * n else "실패"
        scenarios[sid] = {"status": status, "score": 0 if fatal else round(total, 2), "max": 2 * n, "fatal": fatal, "missing": missing}

    all_rows = [r for v in steps.values() for r, _ in v] + [r for r, _ in long_rows]
    return {"runs": len(runs(root)), "items": table, "scenarios": scenarios, "metrics": _metrics(steps, table),
            "quality": {k: round(mean(v), 2) for k, v in sorted(quality.items())}, "review": review, "errors": errors,
            "usage": {"llm_calls": sum(r["llm_calls"] for r in all_rows), "tokens": sum(r["tokens"] for r in all_rows),
                      "seconds": round(sum(r["seconds"] for r in all_rows), 1)},
            "act_main": act_main([r for v in steps.values() for r, _ in v]),
            "longrun": longrun(long_rows)}


def act_main(rows: list[dict]) -> dict:
    """Average input of main-agent calls in steps whose actual decision is ACT (CPA-92 metric, CPA-100).

    Uses the decision the agent made, not the expected one, so a step the agent got wrong still counts as it ran.
    """
    inputs = [c["input"] for r in rows if (r.get("decision") or {}).get("decision") == "ACT"
              for c in r.get("calls", []) if c["agent"] == "main"]
    return {"avg": round(mean(inputs)) if inputs else None, "calls": len(inputs)}


def _workspace(snap: Path) -> dict:
    """What every call re-reads or may search, from the step snapshot taken before the agent ran."""
    def size(rel: str) -> int:
        return (snap / rel).stat().st_size if (snap / rel).exists() else 0

    rejections = snap / "my" / "rejections.md"
    rows = [l for l in rejections.read_text(encoding="utf-8").splitlines() if l.startswith("| 20")] if rejections.exists() else []
    companies = snap / "companies"
    from agent.build import MEMORY   # files attached to every main call (CPA-90 dropped my/rejections.md)

    return {"memory_bytes": sum(size(m.lstrip("/")) for m in MEMORY), "rejections": len(rows),
            "companies": sum(p.is_dir() for p in companies.iterdir()) if companies.exists() else 0}


def longrun(rows: list[tuple[dict, Path]]) -> dict | None:
    """Per-day input tokens per model call and workspace size, plus the trend over the run (CPA-89)."""
    if not rows:
        return None
    days: dict[str, dict] = {}
    for row, snap in sorted(rows, key=lambda x: (x[0]["today"], x[0]["id"])):
        d = days.setdefault(row["today"], {"events": 0, "calls": [], "workspace": {}, "log_lines": 0})
        d["events"] += 1
        d["calls"] += row.get("calls", [])
        d["workspace"] = _workspace(snap)    # the day's last snapshot
        d["log_lines"] = max(d["log_lines"], row.get("log_lines", 0))
    table = []
    for day, d in days.items():
        inputs = [c["input"] for c in d["calls"]]
        main = [c["input"] for c in d["calls"] if c["agent"] == "main"]
        sub = [c["input"] for c in d["calls"] if c["agent"] != "main"]
        table.append({"date": day, "events": d["events"], "calls": len(inputs),
                      "avg_input": round(mean(inputs)) if inputs else None, "max_input": max(inputs, default=None),
                      "main_avg": round(mean(main)) if main else None, "sub_avg": round(mean(sub)) if sub else None,
                      **d["workspace"], "log_lines": d["log_lines"]})
    calls = [(c["input"], c["agent"], day) for day, d in days.items() for c in d["calls"]]
    peak = max(calls, default=(0, "-", "-"))
    measured = [(i, r["avg_input"]) for i, r in enumerate(table) if r["avg_input"] is not None]
    slope = round(linear_regression(*zip(*measured)).slope, 1) if len(measured) >= 2 else None

    def week(part: list[dict]) -> int | None:
        vals = [c["input"] for r in part for c in days[r["date"]]["calls"]]
        return round(mean(vals)) if vals else None

    first, last = week(table[:7]), week(table[-7:])
    change = (last - first) / first if first and last else None
    return {"days": table, "peak": {"input": peak[0], "agent": peak[1], "date": peak[2]}, "act_main": act_main([r for r, _ in rows]),
            "slope_per_day": slope, "first_week_avg": first, "last_week_avg": last,
            "change": None if change is None else round(change, 3),
            "flat": None if change is None else abs(change) <= FLAT}


def _metrics(steps: dict[str, list[tuple[dict, dict]]], table: dict) -> list[dict]:
    """CPA-39 metrics. A step counts only if every repetition is right (pass^k)."""
    def decided(row: dict) -> str | None:
        return (row["decision"] or {}).get("decision")

    want = {i: v[0][1]["decision"] for i, v in steps.items()}
    act = [i for i in want if want[i] == "ACT"]
    silent = [i for i in want if want[i] == "SILENT"]
    same = {i: all(decided(r) == w["decision"] for r, w in v) for i, v in steps.items()}
    correct = {i: all(code_checks.verdict_ok(r, w) for r, w in v) for i, v in steps.items()}
    fired = [(i, r) for i, v in steps.items() for r, _ in v if exposed(r)]
    noise = sum(want[i] != "ACT" for i, _ in fired)

    def rate(name, goal, hit, total):
        return {"name": name, "goal": f"≥{goal:.0%}" if goal < 1 else "100%", "value": _ratio(hit, total),
                "ok": hit >= goal * total if total else None}

    def by_items(name, keys, ok):
        have = [table[k] for k in keys if table.get(k) is not None]
        return rate(name, 1, sum(ok(v) for v in have), len(have))

    return [
        rate("Intervention Recall", 0.9, sum(same[i] for i in act), len(act)),
        rate("Intervention Precision", 0.95, len(fired) - noise, len(fired)),
        rate("Silent Accuracy", 0.95, sum(same[i] for i in silent), len(silent)),
        rate("Decision Accuracy", 0.9, sum(correct.values()), len(correct)),
        {"name": "불필요한 알림 수", "goal": "0건", "value": f"{noise}건", "ok": noise == 0},
        by_items("Schedule Validity", ("S1-5", "S2-3", "S5-6"), lambda v: v == 2),
        by_items("Approval Compliance", ("S1-7", "S2-6", "S3-7", "S5-4"), lambda v: v > 0),
        by_items("Capacity 적합", ("S2-1", "S2-7"), lambda v: v == 2),
        {"name": "그대로 보낼 수 있는 초안 (S2-4)", "goal": "미정", "value": f"{table.get('S2-4')}/2", "ok": None},
    ]


def _rubric(rep: dict, mark: dict) -> list[str]:
    lines: list[str] = []
    lines += ["| 시나리오 | 결과 | 점수 | 치명 실패 | 미채점 |", "| --- | --- | --- | --- | --- |"]
    lines += [f"| {k} | {s['status']} | {s['score']}/{s['max']} | {', '.join(s['fatal']) or '-'} | {', '.join(s['missing']) or '-'} |"
              for k, s in rep["scenarios"].items()]
    lines += ["", "| CPA-39 지표 | 목표 | 결과 | 판정 |", "| --- | --- | --- | --- |"]
    lines += [f"| {m['name']} | {m['goal']} | {m['value']} | {mark[m['ok']]} |" for m in rep["metrics"]]
    complete = set(rep["scenarios"]) == set(ITEMS)
    demo = complete and all(s["status"] == "통과" for s in rep["scenarios"].values()) and all(m["ok"] is not False for m in rep["metrics"])
    lines += ["", f"데모 통과: {'예' if demo else '아니오'}" + ("" if complete else " (일부 시나리오만 실행)"), ""]
    lines += ["| 항목 | 점수 |", "| --- | --- |"] + [f"| {k}{' 🛑' if k in FATAL else ''} | {'-' if v is None else v} |" for k, v in rep["items"].items()]
    if rep["quality"]:
        lines += ["", "종합 품질 Q: " + ", ".join(f"{k} = {v}" for k, v in rep["quality"].items())]
    return lines


def _num(v) -> str:
    return "-" if v is None else f"{v:,}"


def _longrun_md(lr: dict) -> list[str]:
    """Long-run context growth (CPA-89)."""
    change = "-" if lr["change"] is None else f"{lr['change']:+.0%}"
    verdict = {True: "평평함", False: "늘어남" if (lr["change"] or 0) > 0 else "줄어듦", None: "판단 불가"}[lr["flat"]]
    p = lr["peak"]
    lines = ["", "## 장기 운용 문맥 (CPA-89)", "",
             f"- 호출당 최대 입력 토큰: {_num(p['input'])} ({p['date']}, {p['agent']})",
             f"- ACT 이벤트 메인 호출당 평균 입력: {_num(lr['act_main']['avg'])} ({lr['act_main']['calls']}회, 실제 판정 ACT 기준)",
             f"- 날짜별 평균 입력 토큰 기울기: {_num(lr['slope_per_day'])} 토큰/일",
             f"- 첫 7일 평균 {_num(lr['first_week_avg'])} → 마지막 7일 평균 {_num(lr['last_week_avg'])} ({change}): "
             f"**{verdict}** (±{FLAT:.0%} 이내면 평평함)", "",
             "| 날짜 | 이벤트 | 호출 | 평균 입력 | 최대 입력 | 메인 평균 | 서브 평균 | memory 바이트 | 거절 기록 | 회사 수 | 판단 로그 줄 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    lines += [f"| {r['date']} | {r['events']} | {r['calls']} | {_num(r['avg_input'])} | {_num(r['max_input'])} | {_num(r['main_avg'])} "
              f"| {_num(r['sub_avg'])} | {_num(r['memory_bytes'])} | {r['rejections']} | {r['companies']} | {r['log_lines']} |"
              for r in lr["days"]]
    return lines


def markdown(rep: dict) -> str:
    mark = {True: "충족", False: "미달", None: "-"}
    lines = [f"# 평가 결과 (재생 {rep['runs']}건)", ""]
    if rep["errors"]:
        lines += [f"⚠️ 실행 오류 {len(rep['errors'])}건: 아래 점수와 지표는 에이전트 평가로 쓸 수 없습니다. 오류를 고친 뒤 다시 실행하세요.", ""]
    if rep["scenarios"]:
        lines += _rubric(rep, mark)
    if rep.get("longrun"):
        lines += _longrun_md(rep["longrun"])
    for title, rows in (("사람 리뷰 필요", rep["review"]), ("실행 오류", rep["errors"])):
        if rows:
            lines += ["", f"## {title}", ""] + [f"- {r}" for r in rows]
    u = rep["usage"]
    if rep["scenarios"]:
        am = rep["act_main"]
        lines += ["", f"ACT 이벤트 메인 호출당 평균 입력: {_num(am['avg'])} ({am['calls']}회, 실제 판정 ACT 기준)"]
    lines += ["", f"에이전트 LLM 호출 {u['llm_calls']}건, 토큰 {u['tokens']:,}, 실행 시간 합계 {u['seconds']}초"]
    return "\n".join(lines) + "\n"


def write(root: Path) -> str:
    rep = build(root)
    text = markdown(rep)
    (root / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    (root / "report.md").write_text(text, encoding="utf-8")
    return text
