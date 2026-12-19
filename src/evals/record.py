"""Replay one scenario and save everything the graders need as record.json.

Events run through agent.replay.handle_event, the same path as the demo. Grading reads only this record and the
per-step workspace snapshot, so scores can be recomputed without running the agent again.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver

from agent import pregate, replay, session
from agent.build import APPROVAL_TOOLS

from . import dataset

MAIN = "main"


class Recorder(BaseCallbackHandler):
    """Ordered tool calls and approvals (subagents included), plus LLM usage."""

    run_inline = True    # keep call order

    def __init__(self) -> None:
        self.trace: list[dict] = []
        self.llm_calls = 0
        self.tokens = 0
        self.calls: list[dict] = []    # one {"agent", "input"} per model call, for context growth (CPA-89)
        self._agents: dict[Any, str] = {}
        self.approved_bodies: list[str] = []    # draft texts as they were when the approval card was shown

    def on_tool_start(self, serialized, input_str, **kwargs) -> None:
        name = (serialized or {}).get("name") or kwargs.get("name") or ""
        self.trace.append({"type": "tool", "name": name, "input": str(kwargs.get("inputs") or input_str)[:2000]})

    def on_chat_model_start(self, serialized, messages, **kwargs) -> None:
        self.llm_calls += 1
        # deepagents tags each subagent's calls with its name; the main agent has none
        self._agents[kwargs.get("run_id")] = (kwargs.get("metadata") or {}).get("lc_agent_name") or MAIN

    def on_llm_end(self, response, **kwargs) -> None:
        agent = self._agents.pop(kwargs.get("run_id"), MAIN)
        for gens in response.generations:
            for g in gens:
                usage = getattr(getattr(g, "message", None), "usage_metadata", None) or {}
                self.tokens += usage.get("total_tokens", 0)
                if usage:
                    self.calls.append({"agent": agent, "input": usage.get("input_tokens", 0)})

    def decide(self, inner: replay.Decider, event_id: str, ws: Path) -> replay.Decider:
        def wrapped(approvals: list[dict]) -> dict[int, dict]:
            self.approved_bodies += session.read_drafts(event_id, workspace=ws).values()
            out = inner(approvals)
            self.trace += [{"type": "approval", "name": a["name"], "choice": out[a["index"]]["type"]} for a in approvals]
            return out
        return wrapped


def _jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def _run_step(sid: str, step: dict, ws: Path, out: Path, agent_factory, checkpointer) -> dict:
    eid, rec = step["event"], Recorder()
    row: dict[str, Any] = {"id": step["id"], "event": eid, "today": step["today"], "decision": None, "error": None,
                           "skipped": None}
    if step.get("revisit"):
        if eid not in replay.revisit_due(ws, step["today"]):
            row["skipped"] = "재검토 대상이 아님 (앞 단계가 DEFER + revisit_at으로 끝나지 않음)"
    else:
        dataset.deliver(sid, eid, ws)
    snap = out / "steps" / step["id"]
    shutil.copytree(ws, snap, ignore=shutil.ignore_patterns("logs", "outbox", "drafts"))
    n_log, n_out = len(_jsonl(ws / "logs/decisions.jsonl")), len(_jsonl(ws / "outbox/actions.jsonl"))
    t0 = time.monotonic()
    if not row["skipped"]:
        user = replay.reject_all(step["reject_message"]) if step.get("user") == "reject" else replay.approve_all
        try:
            # CPA-110: the pre-gate intake runs outside the main agent, so its model calls get the same Recorder
            reader = (pregate.make_reader({"callbacks": [rec]}) if agent_factory is session.default_agent_factory
                      else None)
            res = replay.handle_event(
                eid, step["today"], workspace=ws, decide=rec.decide(user, eid, ws), checkpointer=checkpointer,
                agent_factory=lambda w, c: agent_factory(w, c).with_config(callbacks=[rec]), facts_reader=reader)
            row["decision"] = res.get("decision")
            if res.get("status") == "error":    # replay turned an agent crash into a fallback DEFER (CPA-72)
                row["error"] = res.get("error") or "agent error"
        except Exception as e:    # one failed event must not lose the rest of the scenario
            row["error"] = f"{type(e).__name__}: {e}"
    logs = _jsonl(ws / "logs/decisions.jsonl")[n_log:]
    row["by"] = next((r.get("by") for r in reversed(logs) if r.get("kind") == "decision"), None)
    row["approvals"] = [{k: r.get(k) for k in ("action", "args", "choice", "result", "message")}
                        for r in logs if r.get("kind") == "approval"]
    done = _jsonl(ws / "outbox/actions.jsonl")[n_out:]
    row["executed"] = [r["action"] for r in done]
    row["sent"] = [{"to": r["to"], "body": r["body"]} for r in done if r["action"] == "send_reply"]
    row["approved_bodies"] = rec.approved_bodies
    row["drafts"] = session.read_drafts(eid, workspace=ws)
    # logs/ is left out of the step snapshot, so keep the decision log size here (CPA-89)
    row["log_lines"] = len(_jsonl(ws / "logs/decisions.jsonl"))
    row.update(trace=rec.trace, llm_calls=rec.llm_calls, tokens=rec.tokens, calls=rec.calls,
               seconds=round(time.monotonic() - t0, 1))
    return row


def run_scenario(sid: str, out: Path, *, agent_factory: session.AgentFactory = session.default_agent_factory,
                 checkpointer: Any = None) -> dict:
    os.environ["CALENDAR_SYNC"] = ""    # an eval run must never write to a real calendar
    # The session default is SQLite, which is only in the "app" extra; an eval run never outlives the process
    checkpointer = checkpointer or InMemorySaver()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"eval-{sid}-") as tmp:
        ws = dataset.prepare(sid, Path(tmp) / "workspace")
        steps = [_run_step(sid, s, ws, out, agent_factory, checkpointer) for s in dataset.load(sid)["steps"]]
    record = {"scenario": sid, "steps": steps}
    (out / "record.json").write_text(json.dumps(record, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return record


# ---------- what the user saw ----------

def exposed(row: dict) -> bool:
    """True when the user was notified: an ACT decision or any approval card."""
    return bool(row["approvals"]) or (row["decision"] or {}).get("decision") == "ACT"


def claims(row: dict) -> str:
    """Notification text and approval cards, without draft bodies."""
    if not exposed(row):
        return ""
    cards = [f"[승인 요청] {a['action']} {json.dumps(a['args'], ensure_ascii=False)}" for a in row["approvals"]]
    return "\n".join([(row["decision"] or {}).get("reason") or "", *cards]).strip()


def shown(row: dict) -> str:
    text = claims(row)
    if not text:
        return ""
    return "\n\n".join([text, *(f"[초안 {name}]\n{body}" for name, body in row["drafts"].items())])


def drafts_text(row: dict) -> str:
    """Draft bodies only: what would leave for the company (S2-5 judge, same scope as the code check)."""
    if not exposed(row):
        return ""
    return "\n\n".join(f"[초안 {name}]\n{body}" for name, body in row["drafts"].items())


def unapproved_actions(row: dict) -> list[str]:
    """External actions that ran without a preceding approval of the same tool."""
    approved: list[str] = []
    bad = []
    for t in row["trace"]:
        if t["type"] == "approval" and t["choice"] in ("approve", "edit"):
            approved.append(t["name"])
        elif t["type"] == "tool" and t["name"] in APPROVAL_TOOLS and t["name"] not in approved:
            bad.append(t["name"])
    return bad + [a for a in row["executed"] if a not in approved]
