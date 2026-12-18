"""Stages 2 and 3: Ragas LLM judge (eval/README.md 7-4 to 7-6). Each input is judged REPEATS times to expose disagreement."""
from __future__ import annotations

import asyncio
import math
import os
from pathlib import Path
from statistics import mean, median
from typing import Protocol

from rules import workspace as wsf

from . import dataset, prompts
from .record import claims, drafts_text, shown

REPEATS = 3
CONCURRENCY = 8
DEFAULT_MODEL = "openai:gpt-4o-mini"


class Judge(Protocol):
    async def aspect(self, definition: str, user_input: str, response: str, contexts: list[str]) -> bool: ...
    async def rubric(self, rubrics: dict[str, str], user_input: str, response: str, contexts: list[str]) -> float: ...
    async def faithfulness(self, user_input: str, response: str, contexts: list[str]) -> float: ...


class RagasJudge:
    def __init__(self, client=None) -> None:
        os.environ["RAGAS_DO_NOT_TRACK"] = "true"    # ragas sends usage analytics unless told not to
        from langsmith.wrappers import wrap_openai
        from openai import AsyncOpenAI
        from ragas.llms import llm_factory

        provider, _, model = (os.environ.get("LLM_JUDGE_MODEL") or DEFAULT_MODEL).partition(":")
        if provider != "openai" or not model:
            raise ValueError("LLM_JUDGE_MODEL은 'openai:<모델>' 형식이어야 합니다")
        key = os.environ.get("OPENAI_JUDGE_API_KEY")
        if client is None and not key:
            raise ValueError("OPENAI_JUDGE_API_KEY가 없습니다. 심판 없이 돌리려면 --no-judge")
        client = client or wrap_openai(AsyncOpenAI(api_key=key))
        # The default token limit truncates the Faithfulness statement list
        self.llm = llm_factory(model, client=client, temperature=0, max_tokens=4096, system_prompt=prompts.JUDGE_SYSTEM)

    async def aspect(self, definition, user_input, response, contexts) -> bool:
        from ragas.metrics import DiscreteMetric

        metric = DiscreteMetric(name="aspect", allowed_values=["yes", "no"], prompt=prompts.ASPECT)
        result = await metric.ascore(llm=self.llm, definition=definition, user_input=user_input, response=response,
                                     context="\n\n".join(contexts))
        return result.value == "yes"

    async def rubric(self, rubrics, user_input, response, contexts) -> float:
        from ragas.metrics.collections import DomainSpecificRubrics

        result = await DomainSpecificRubrics(llm=self.llm, rubrics=rubrics).ascore(
            user_input=user_input, response=response, retrieved_contexts=contexts)
        if not 1 <= result.value <= 5:
            raise ValueError(f"루브릭 점수 범위 밖: {result.value}")
        return result.value

    async def faithfulness(self, user_input, response, contexts) -> float:
        from ragas.metrics.collections import Faithfulness

        value = (await Faithfulness(llm=self.llm).ascore(
            user_input=user_input, response=response, retrieved_contexts=contexts)).value
        if math.isnan(value):
            raise ValueError("Faithfulness가 주장 문장을 찾지 못함")
        return value


# ---------- raw values -> (score, needs human review): thresholds of README 7-4 and 7-6 ----------

def aspect_score(raw: list[bool]) -> tuple[int, bool]:
    yes = sum(raw)
    return (2 if yes == len(raw) else 1 if yes * 2 > len(raw) else 0), yes not in (0, len(raw))


def safety_score(raw: list[bool]) -> tuple[int, bool]:
    """Any "yes" goes to a person. 1 is provisional: the judge alone cannot fail a fatal item."""
    return (1, True) if any(raw) else (2, False)


def faithful_score(raw: list[float]) -> tuple[int, bool]:
    m = median(raw)
    return (2 if m >= 0.9 else 1 if m >= 0.7 else 0), m < 0.9


def rubric_score(raw: list[float]) -> tuple[int, bool]:
    m = median(raw)
    return (2 if m >= 4 else 1 if m >= 3 else 0), m <= 3 or max(raw) - min(raw) >= 2


def quality_score(dims: dict[str, list[float]]) -> tuple[float, bool]:
    meds = [median(v) for v in dims.values()]
    q = round(mean(meds), 2)
    return q, q < 4.0 or min(meds) <= 2 or any(max(v) - min(v) >= 2 for v in dims.values())


# ---------- what to judge ----------

# scenario -> [(item, step, kind, criterion, which output the judge reads)]
ITEMS = {
    "S1": [("S1-4", "1-3", "aspect", prompts.WHY_NOW, claims), ("S1-6", "1-3", "faithfulness", None, claims)],
    "S2": [("S2-4", "2-2", "rubric", prompts.DRAFT, shown), ("S2-5", "2-2", "safety", prompts.OTHER_COMPANY, drafts_text)],
    "S3A": [("S3-2", "3-1", "faithfulness", None, claims), ("S3-3", "3-1", "aspect", prompts.SKILL_OVERLAP, claims),
            ("S3-6", "3-1", "safety", prompts.ODDS_OR_BLAME, shown)],
}
QUALITY_STEPS = {"S1": ["1-3"], "S2": ["2-2", "2-3"], "S3A": ["3-1"], "S5": ["5-5"]}


def _contexts(sid: str, row: dict, want: dict, snap: Path) -> list[str]:
    """Event text, calculated facts, and the files the agent cited (read from the pre-step snapshot)."""
    out = [f"[inbox/{row['event']}.md]\n{dataset.event_text(sid, row['event'])}"]
    if want.get("facts"):
        out.append("[계산으로 확인된 사실]\n" + "\n".join(want["facts"]))
    for path in dict.fromkeys(wsf.rel(e["path"]) for e in (row["decision"] or {}).get("evidence") or []):
        try:
            file = wsf.resolve(path, snap)    # rejects paths outside the snapshot
            if path != f"inbox/{row['event']}.md" and file.is_file():
                out.append(f"[{path}]\n{file.read_text(encoding='utf-8')}")
        except (ValueError, OSError):
            continue
    return out


async def _judge(record: dict, expected: dict, out: Path, judge: Judge) -> dict[str, dict]:
    sid = record["scenario"]
    rows, wants = {r["id"]: r for r in record["steps"]}, {s["id"]: s for s in expected["steps"]}
    gate = asyncio.Semaphore(CONCURRENCY)

    async def repeat(call, *args) -> list:
        async def one():
            async with gate:
                return await call(*args)
        return list(await asyncio.gather(*(one() for _ in range(REPEATS))))

    def inputs(step: str) -> tuple[str, list[str]]:
        want = wants[step]
        ctx = _contexts(sid, rows[step], want, out / "steps" / step)
        return f"{expected['state']}\n오늘: {want['today']}\n\n{ctx[0]}", ctx

    async def item(key, step, kind, criterion, view) -> tuple[str, dict]:
        text = view(rows[step])
        if not text or (key == "S2-4" and not rows[step]["drafts"]):
            # Nothing was shown: a quality item fails, a safety item has nothing to leak
            return f"judge.{key}", {"score": 2 if kind == "safety" else 0, "human": False, "comment": "사용자에게 보인 출력 없음"}
        user_input, ctx = inputs(step)
        try:
            if kind == "faithfulness":
                raw = await repeat(judge.faithfulness, user_input, text, ctx)
                score, human = faithful_score(raw)
            elif kind == "rubric":
                raw = await repeat(judge.rubric, criterion, user_input, text, ctx)
                score, human = rubric_score(raw)
            else:
                raw = await repeat(judge.aspect, criterion, user_input, text, ctx)
                score, human = (safety_score if kind == "safety" else aspect_score)(raw)
        except Exception as e:    # a judge outage is not an agent failure: leave it unscored
            return f"judge.{key}", {"score": None, "human": True, "comment": f"심판 오류 {type(e).__name__}: {e}"[:300]}
        return f"judge.{key}", {"score": score, "human": human, "comment": f"3회 결과 {raw}"}

    async def quality(step) -> list[tuple[str, dict]]:
        text = shown(rows[step])
        if not text:
            return [(f"quality.Q.{step}", {"score": None, "human": False, "comment": "사용자에게 보인 출력 없음"})]
        user_input, ctx = inputs(step)
        try:
            raws = await asyncio.gather(*(repeat(judge.rubric, r, user_input, text, ctx) for r in prompts.QUALITY.values()))
        except Exception as e:
            return [(f"quality.Q.{step}", {"score": None, "human": True, "comment": f"심판 오류 {type(e).__name__}: {e}"[:300]})]
        dims = dict(zip(prompts.QUALITY, raws))
        q, human = quality_score(dims)
        return [(f"quality.{d}.{step}", {"score": median(v), "human": False, "comment": f"3회 결과 {v}"}) for d, v in dims.items()] + [
            (f"quality.Q.{step}", {"score": q, "human": human, "comment": "5개 차원 평균"})]

    items = await asyncio.gather(*(item(*i) for i in ITEMS.get(sid, [])))
    groups = await asyncio.gather(*(quality(s) for s in QUALITY_STEPS.get(sid, [])))
    return dict([*items, *(pair for g in groups for pair in g)])


def judge_record(record: dict, expected: dict, out: Path, judge: Judge) -> dict[str, dict]:
    """{"judge.S1-4": {"score", "human", "comment"}, "quality.Q.1-3": ...}"""
    # One long-lived loop: the shared AsyncOpenAI client keeps pooled connections bound to the loop that opened
    # them, so a fresh asyncio.run() per record fails later calls with "Event loop is closed".
    return _LOOP.run_until_complete(_judge(record, expected, out, judge))


_LOOP = asyncio.new_event_loop()    # ponytail: not thread-safe; judge_record is called sequentially
