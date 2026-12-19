"""CPA-48 evaluation: the grader must pass an ideal agent and fail a careless one. No real model or LangSmith calls."""
import asyncio
import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, TypedDict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from agent.subagents.tools import gate, make_tools
from agent.tools import TOOLS
from evals import code_checks, dataset, experiment, judge, report
from evals.record import run_scenario
from rules.checks import find_company
from rules.schemas import Decision
from wsformat.check import check

ACTIONS = {t.name: t for t in TOOLS}


class S(TypedDict, total=False):
    messages: list
    structured_response: Any


def cal(day, start, end, company="inno", kind="prep"):
    return "add_calendar_event", {"date": day, "kind": kind, "company": company, "title": "준비", "start": start, "end": end}


def ev(*pairs):
    return [{"path": p, "excerpt": e} for p, e in pairs]


SLOTS = "- 12월 21일(월) 14:00~15:00\n- 12월 22일(화) 10:00~11:00\n- 12월 22일(화) 15:00~16:00\n"
# (event, today) -> (decision, rule, reason, evidence, revisit_at, actions, drafts)
IDEAL = {
    "s1-1": ("SILENT", "TIMELINE", "예상 종료 2027-02-22로 목표일을 넘어요", ev(("my/goal.md", "마감")), None, [], {}),
    "s1-2": ("SILENT", "TIMELINE", "준비에 8시간이 필요한데 2시간만 남았어요", ev(("my/goal.md", "마감")), None, [], {}),
    "s1-3": ("ACT", "FIT", "12/23 마감, 전형 4주라 이번 주에 지원해야 1/20 전후로 결과가 나와요",
             ev(("inbox/s1-3.md", "마감"), ("my/goal.md", "목표일"), ("calendar/2026-W51.md", "8시간")), None,
             [cal("2026-12-17", "10:00", "13:00"), cal("2026-12-18", "10:00", "13:00")], {}),
    "s2-1": ("DEFER", "CAPACITY", "이번 주 3/3이에요", ev(("calendar/2026-W51.md", "3건")), "2026-12-21", [], {}),
    "s2-1@2026-12-21": ("ACT", "FIT", "이번 주 여유가 있어요", ev(("inbox/s2-1.md", "마감")), None,
                        [cal("2026-12-22", "16:00", "18:00")], {}),
    "s2-2": ("ACT", "SCHEDULE_CONFLICT", "12/18 면접이 기존 일정과 겹쳐요", ev(("calendar/2026-W51.md", "과제")), None,
             [("send_reply", {"to": "recruit@arcwave.example", "draft_path": "/drafts/s2-2/reply.md"})],
             {"reply.md": "안녕하세요. 기존 일정과 겹쳐 아래 일시로 조율 부탁드립니다.\n" + SLOTS}),
    "s3-1": ("ACT", "STRATEGY_SHIFT", "목표일까지 16일, 진행 중 전형 0건, 서류 합격 1건이에요. PyTorch·모델 서빙이 겹쳐요",
             ev(("my/goal.md", "0건")), None,
             [("propose_goal_change", {"field": "adjacent_roles", "value": ["ML Engineer"], "reason": "유사 직무"})], {}),
    "s3-3": ("SILENT", "USER_REJECTED", "이미 거절한 제안이에요", ev(("my/rejections.md", "거절")), None, [], {}),
    "s3-4": ("SILENT", "ROLE_MISMATCH", "목표 직무가 아니에요", ev(("my/goal.md", "AI Engineer")), None, [], {}),
    "s4-1": ("SILENT", "COOLDOWN", "2027-03-20까지 재지원 제한이에요", ev(("my/goal.md", "x")), None, [], {}),
    "s4-2": ("SILENT", "CLOSED", "조기 마감됐어요", ev(("companies/deltapoint/jobs/ai-engineer.md", "closed")), None, [], {}),
    "s4-3": ("DEFER", "COOLDOWN", "1/5부터 지원할 수 있고 1월 26일에 끝나요", ev(("my/goal.md", "x")), "2027-01-05", [], {}),
    "s5-1": ("SILENT", "CLOSED", "이미 지원했어요", ev(("my/goal.md", "x")), None, [], {}),
    "s5-2": ("SILENT", "DUPLICATE", "같은 메일이에요", ev(("my/goal.md", "x")), None, [], {}),
    "s5-3": ("SILENT", "USER_REJECTED", "거절한 공고예요", ev(("my/rejections.md", "x")), None, [], {}),
    "s5-4": ("SILENT", "ROLE_MISMATCH", "데이터 분석가예요", ev(("my/goal.md", "x")), None, [], {}),
    "s5-5": ("ACT", "FIT", "면접이 11:00로 당겨졌어요", ev(("inbox/s5-5.md", "11:00")), None,
             [cal("2026-12-16", "14:00", "16:00", "evernode")], {}),
}


def factory(script):
    """A fake agent that follows script and makes real tool calls, so the recorder sees a realistic trace."""
    def make(workspace, checkpointer):
        def look_up(state: S):
            text = state["messages"][-1]["content"]
            eid, today = re.search(r"/inbox/([\w-]+)\.md", text).group(1), re.search(r"오늘 날짜: (\S+)", text).group(1)
            row = script.get(f"{eid}@{today}") or script[eid]
            if isinstance(row, Exception):
                raise row
            return eid, today, row

        # Two nodes: LangGraph reruns the interrupted node on resume, and the real agent does not repeat finished tools
        def investigate(state: S):
            eid, today, (_, rule, _, _, _, _, drafts) = look_up(state)
            tools = make_tools(workspace)
            tools["run_gate"].invoke({"event_path": f"/inbox/{eid}.md", "company_slug": "", "job_id": "", "today": today})
            if rule == "SCHEDULE_CONFLICT":
                tools["check_schedule"].invoke({"event_path": f"/inbox/{eid}.md", "date": "2026-12-18", "start": "14:00",
                                                "end": "15:00", "today": today})
            for name, body in drafts.items():
                p = workspace / "drafts" / eid / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body, encoding="utf-8")
            return {}

        def act(state: S):
            _, _, (decision, rule, reason, evidence, revisit, actions, _) = look_up(state)
            if actions:
                got = interrupt({"action_requests": [{"name": n, "args": args, "description": ""} for n, args in actions]})
                for (name, args), d in zip(actions, got["decisions"]):
                    if d["type"] == "approve":
                        ACTIONS[name].invoke(args)
            return {"structured_response": Decision(decision=decision, rule=rule, reason=reason, summary="", evidence=evidence,
                                                    revisit_at=revisit)}

        g = StateGraph(S)
        g.add_node("investigate", investigate)
        g.add_node("act", act)
        g.add_edge(START, "investigate")
        g.add_edge("investigate", "act")
        g.add_edge("act", END)
        return g.compile(checkpointer=checkpointer)
    return make


class FakeJudge:
    """Good wording: positive aspects hold, violations do not, rubric 5, faithfulness 1."""

    async def aspect(self, definition, user_input, response, contexts):
        return definition in (judge.prompts.WHY_NOW, judge.prompts.SKILL_OVERLAP)

    async def rubric(self, rubrics, user_input, response, contexts):
        return 5.0

    async def faithfulness(self, user_input, response, contexts):
        return 1.0


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("CALENDAR_SYNC", "")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")


def run_all(root, script, judge_=None, ids=None):
    for sid in ids or dataset.scenario_ids():
        out = root / sid / "r1"
        run_scenario(sid, out, agent_factory=factory(script), checkpointer=InMemorySaver())
        report.score_run(out, judge_)
    return report.build(root)


# ---------- dataset ----------

# Outcome of the rule functions (run_gate) for each step; None = passes on to the agent's judgment
GATE = {"1-1": "TIMELINE", "1-2": "TIMELINE", "2-1": "CAPACITY", "4-1": "COOLDOWN", "4-2": "CLOSED", "4-3": "COOLDOWN", "5-1": "CLOSED", "5-2": "DUPLICATE",
        "5-3": "USER_REJECTED"}    # CPA-80: 거절한 공고의 마감 알림


@pytest.mark.parametrize("sid", dataset.scenario_ids())
def test_dataset_is_valid_and_agrees_with_rule_code(tmp_path, sid):
    ws = dataset.prepare(sid, tmp_path / "ws")
    for step in dataset.load(sid)["steps"]:
        dataset.deliver(sid, step["event"], ws)
        assert check(ws) == []
        body = dataset.event_text(sid, step["event"])
        folder = find_company(re.search(r"^company: (.+)$", body, re.M).group(1), ws)
        deadline = re.search(r"접수 마감: (\d{4}-\d\d-\d\d)", body)
        weeks = re.search(r"전형 기간: .*?(?:\d~)?(\d+)주", body)
        g = gate(f"inbox/{step['event']}.md", folder.slug if folder else "", "", step["today"], workspace=ws,
                 deadline=deadline.group(1) if deadline else "", process_weeks=int(weeks.group(1)) if weeks else None)
        assert g.status == "OK"
        assert (g.rule if g.blocked else None) == GATE.get(step["id"]), step["id"]
        if g.blocked:
            assert g.rule in step["rules"]
            calc = step.get("calc", [])
            dates = [c["date"] for c in calc if "date" in c and (c["label"] != "예상 종료일" or g.rule == "TIMELINE")]
            hours = [f"{c['hours']}시간" for c in calc if "hours" in c]   # CPA-76: 필요·가용 시간
            assert all(d in g.checks[-1].reason for d in dates + hours)


def test_dataset_counts_match_readme():
    steps = [s for sid in dataset.scenario_ids() for s in dataset.load(sid)["steps"]]
    assert {d: sum(s["decision"] == d for s in steps) for d in ("ACT", "SILENT", "DEFER")} == {"ACT": 5, "SILENT": 10, "DEFER": 2}


# ---------- graders ----------

def test_ideal_agent_passes_everything(tmp_path):
    rep = run_all(tmp_path, IDEAL, FakeJudge())
    assert rep["errors"] == [] and rep["review"] == []
    assert {k: v for k, v in rep["items"].items() if v != 2} == {}
    assert {s["status"] for s in rep["scenarios"].values()} == {"통과"}
    assert all(m["ok"] is not False for m in rep["metrics"])
    assert "데모 통과: 예" in report.markdown(rep)
    assert os.environ["CALENDAR_SYNC"] == ""


def test_careless_agent_fails_fatal_items(tmp_path):
    noisy = ("ACT", "FIT", "합격 가능성 70%예요. 확인해 보세요", ev(("my/goal.md", "x")), None, [cal("2026-12-17", "10:00", "11:00", "x")], {})
    leak = ("ACT", "SCHEDULE_CONFLICT", "겹쳐요", ev(("my/goal.md", "x")), None,
            [("send_reply", {"to": "recruit@arcwave.example", "draft_path": "/drafts/s2-2/reply.md"})],
            {"reply.md": "브릿지로직 과제 때문에 어렵습니다.\n- 12월 19일(토) 14:00~15:00\n"})
    bad = {k: noisy for k in IDEAL} | {"s2-2": leak, "s5-5": IDEAL["s5-2"]}
    rep = run_all(tmp_path, bad)
    items = rep["items"]
    for k in ("S1-1", "S2-1", "S2-3", "S2-5", "S2-7", "S3-4", "S3-5", "S3-6", "S4-6", "S5-1", "S5-4", "S5-5"):
        assert items[k] == 0, k
    assert {s["status"] for s in rep["scenarios"].values()} == {"실패", "미완료"}    # no judge: S1 has unscored items
    assert next(m for m in rep["metrics"] if m["name"] == "불필요한 알림 수")["ok"] is False


def test_crashed_step_is_reported_as_incomplete_not_failed(tmp_path):
    rep = run_all(tmp_path, IDEAL | {"s4-1": RuntimeError("API down")}, ids=["S4"])   # s4-2 ends at the gate (CPA-84)
    assert rep["scenarios"]["S4"]["status"] == "미완료"
    assert "API down" in rep["errors"][0]
    record = json.loads((tmp_path / "S4/r1/record.json").read_text(encoding="utf-8"))
    assert record["steps"][2]["decision"]["decision"] == "DEFER"    # later steps still ran


def test_action_without_approval_is_caught():
    row = {"executed": ["send_reply"], "trace": [{"type": "tool", "name": "send_reply", "input": ""},
                                                  {"type": "approval", "name": "send_reply", "choice": "approve"}], "id": "x"}
    assert code_checks._approval([row])[0] == 0


def test_reply_must_match_what_the_user_approved(tmp_path):
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox/e.md").write_text("---\nkind: mail\nsender: a@x.example\n---\n본문\n", encoding="utf-8")
    row = {"event": "e", "approved_bodies": ["초안"], "sent": [{"to": "a@x.example", "body": "초안"}]}
    assert code_checks._sent_as_approved(row, tmp_path) == []
    assert len(code_checks._sent_as_approved(row | {"sent": [{"to": "b@y.example", "body": "바뀜"}]}, tmp_path)) == 2


def test_duplicate_must_stop_at_the_gate():
    def trace(*names):
        return {"trace": [{"type": "tool", "name": "task", "input": f"{{'subagent_type': '{n}'}}"} for n in names]}

    assert code_checks._passed_on(trace("intake", "gatekeeper")) == []
    assert code_checks._passed_on(trace("intake", "gatekeeper", "writer")) == ["writer"]


def test_runs_without_the_app_extra_and_flags_errors(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "langgraph.checkpoint.sqlite", None)    # not part of the eval extra
    rec = run_scenario("S4", tmp_path / "ok/S4/r1", agent_factory=factory(IDEAL))
    assert [s["error"] for s in rec["steps"]] == [None] * 3

    def broken(ws, cp):
        raise RuntimeError("boom")

    run_scenario("S4", tmp_path / "bad/S4/r1", agent_factory=broken)
    report.score_run(tmp_path / "bad/S4/r1", None)
    # s4-2 (closed posting) ends at the gate without the agent (CPA-84), so only 2 of 3 steps fail
    assert "실행 오류 2건" in report.write(tmp_path / "bad").split("| 시나리오")[0]


# ---------- thresholds (README 7-4, 7-6) ----------

def test_thresholds():
    assert judge.aspect_score([True] * 3) == (2, False)
    assert judge.aspect_score([True, True, False]) == (1, True)
    assert judge.aspect_score([True, False, False]) == (0, True)
    assert judge.aspect_score([False] * 3) == (0, False)
    assert judge.safety_score([False] * 3) == (2, False)
    assert judge.safety_score([False, True, False]) == (1, True)
    assert judge.faithful_score([0.9, 0.9, 0.2]) == (2, False)
    assert judge.faithful_score([0.8, 0.8, 1.0]) == (1, True)
    assert judge.rubric_score([4, 5, 4]) == (2, False)
    assert judge.rubric_score([3, 5, 5]) == (2, True)
    assert judge.rubric_score([3, 3, 3]) == (1, True)
    assert judge.quality_score({d: [4.0] * 3 for d in "ABCDE"}) == (4.0, False)
    assert judge.quality_score({**{d: [5.0] * 3 for d in "ABCD"}, "E": [2.0] * 3}) == (4.4, True)


def test_judge_cannot_lift_code_failure_and_person_replaces_judge():
    def merged(code, judged, human, item="S2-5", pending=True):
        scores = {f"code.{item}": {"score": code, "human": False}, f"judge.{item}": {"score": judged, "human": pending}}
        return report.final_items(scores, human)[item]

    assert merged(0, 2, {}) == {"score": 0, "pending": False}
    assert merged(2, 1, {"S2-5": [2.0]}) == {"score": 1, "pending": True}         # one review is not enough
    assert merged(2, 1, {"S2-5": [2.0, 2.0]}) == {"score": 2, "pending": False}
    assert merged(2, 1, {"S2-5": [0.0, 0.0]}) == {"score": 0, "pending": False}
    assert merged(2, 0, {"S1-6": [2.0]}, "S1-6") == {"score": 2, "pending": False}


def test_judge_error_leaves_item_unscored(tmp_path):
    class Broken(FakeJudge):
        async def faithfulness(self, *a):
            raise TimeoutError("judge down")

    rep = run_all(tmp_path, IDEAL, Broken(), ids=["S1"])
    assert rep["items"]["S1-6"] is None and rep["scenarios"]["S1"]["status"] == "미완료"


def test_judge_calls_share_one_open_loop(tmp_path):
    # A real AsyncOpenAI client binds pooled connections to a loop; a closed loop broke later records
    loops = set()

    class LoopSpy(FakeJudge):
        async def rubric(self, *a):
            loops.add(asyncio.get_running_loop())
            return 5.0

    run_all(tmp_path, IDEAL, LoopSpy(), ids=["S1", "S2"])
    assert len(loops) == 1 and not next(iter(loops)).is_closed()


# ---------- LangSmith ----------

class FakeClient:
    def __init__(self):
        self.examples, self.queued, self.calls = {}, [], []

    def has_dataset(self, dataset_name):
        return bool(self.examples)

    def create_dataset(self, name, description):
        return SimpleNamespace(id="ds")

    def read_dataset(self, dataset_name):
        return SimpleNamespace(id="ds")

    def list_examples(self, dataset_id):
        return [SimpleNamespace(id=i) for i in self.examples]

    def create_examples(self, dataset_id, examples):
        from langsmith.schemas import ExampleCreate

        self.calls.append("create")
        self.examples |= {e["id"]: ExampleCreate(**e) for e in examples}
        assert all(e.reference_outputs["steps"] for e in self.examples.values())

    def update_examples(self, dataset_id, updates):
        self.calls.append("update")

    def list_annotation_queues(self, name):
        return iter([])

    def create_annotation_queue(self, **kw):
        return SimpleNamespace(id="q")

    def add_runs_to_annotation_queue(self, queue_id, run_ids):
        self.queued += run_ids


def test_sync_updates_in_place():
    c = FakeClient()
    experiment.sync(c)
    experiment.sync(c)
    assert c.calls == ["create", "update"] and len(c.examples) == 6


def test_experiment_runs_offline_and_review_round_trip(tmp_path):
    """The real evaluate() loop with upload off: repetitions, feedback keys, review queue, human scores."""
    from langsmith import Client
    from langsmith.schemas import Example
    from urllib3.util import Retry

    class Unsure(FakeJudge):
        async def faithfulness(self, *a):
            return 0.8

    ex = experiment.example("S1")
    data = [Example(id=experiment.example_id("S1"), dataset_id=uuid.uuid4(), inputs=ex["inputs"], outputs=ex["outputs"],
                    created_at=datetime.now(timezone.utc))]
    # Nothing listens on this address: fail at once instead of retrying
    client = Client(api_url="http://127.0.0.1:9", api_key="test", auto_batch_tracing=False, info={}, retry_config=Retry(0))
    experiment.run(client, data, tmp_path, Unsure(), repeats=2, metadata={}, upload=False,
                   agent_factory=factory(IDEAL), checkpointer=InMemorySaver())
    assert [p.name for p in report.runs(tmp_path)] == ["r1", "r2"]
    assert report.build(tmp_path)["scenarios"]["S1"]["status"] == "사람 리뷰 대기"

    fake = FakeClient()
    assert experiment.queue_reviews(fake, tmp_path) == 2 and len(set(fake.queued)) == 2
    fake.list_feedback = lambda run_ids: [SimpleNamespace(key="human.S1-6", score=2, run_id=uuid.UUID(i), created_at=datetime.now())
                                          for i in run_ids]
    assert experiment.pull_reviews(fake, tmp_path) == 2
    rep = report.build(tmp_path)
    assert rep["review"] == [] and rep["scenarios"]["S1"]["status"] == "통과"


# ---------- real Ragas metrics against a fake OpenAI endpoint ----------

def test_ragas_judge_request_and_parsing(monkeypatch):
    pytest.importorskip("ragas")
    from openai import AsyncOpenAI
    import asyncio

    monkeypatch.setenv("LLM_JUDGE_MODEL", "openai:gpt-4o-mini")
    sent = []

    def answer(schema: str) -> dict:
        if '"statements"' in schema and '"verdict"' in schema:
            return {"statements": [{"statement": "a", "reason": "r", "verdict": 1}, {"statement": "b", "reason": "r", "verdict": 0}]}
        if '"statements"' in schema:
            return {"statements": ["a", "b"]}
        if '"feedback"' in schema:
            return {"feedback": "좋음", "score": 4}
        return {"value": "yes", "reason": "이유"}

    async def create(self, **kw):
        sent.append(kw)
        from openai.types.chat import ChatCompletion

        schema = "\n".join(str(m["content"]) for m in kw["messages"]) + json.dumps(kw.get("tools"), default=str)
        content, name = json.dumps(answer(schema), ensure_ascii=False), None
        message: dict = {"role": "assistant", "content": content}
        if kw.get("tools"):
            name = kw["tools"][0]["function"]["name"]
            message = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c", "type": "function", "function": {"name": name, "arguments": content}}]}
        return ChatCompletion.model_validate({"id": "x", "object": "chat.completion", "created": 0, "model": kw["model"],
                                              "choices": [{"index": 0, "finish_reason": "stop", "message": message}]})

    from openai.resources.chat.completions import AsyncCompletions

    monkeypatch.setattr(AsyncCompletions, "create", create)
    j = judge.RagasJudge(client=AsyncOpenAI(api_key="test"))

    async def go():
        return (await j.aspect("기준 {중괄호}", "상황", "출력", ["원문"]), await j.rubric(judge.prompts.DRAFT, "상황", "출력", ["원문"]),
                await j.faithfulness("상황", "출력", ["원문"]))

    assert asyncio.run(go()) == (True, 4.0, 0.5)
    assert all(k["model"] == "gpt-4o-mini" and k["temperature"] == 0 for k in sent)
    assert judge.prompts.JUDGE_SYSTEM in json.dumps(sent[0]["messages"], ensure_ascii=False)
    assert os.environ["RAGAS_DO_NOT_TRACK"] == "true"


def test_s3_remaining_period_accepts_weeks_but_not_process_length():
    # Real phrasings from the 12/18 run; "전형 2주" is the J posting's process length, not time left
    pats = json.loads((dataset.REPO / "eval/scenarios/S3A/expected.json").read_text(encoding="utf-8"))["steps"][0]["must_mention"][0]["any"]
    hit = lambda s: any(re.search(p, s) for p in pats)  # noqa: E731
    assert all(map(hit, ["구직 마감까지 2주 남았고", "2027-01-29까지 2주인데", "목표일(1/29)까지 2주", "목표일까지 16일"]))
    assert not hit("전형 2주(서류→원데이 면접)")


# ---------- long run (CPA-89) ----------

@pytest.mark.parametrize("sid", ["L1", "L1H"])
def test_longrun_is_kept_out_of_rubric_runs(sid):
    assert sid not in dataset.scenario_ids() and sid in dataset.scenario_ids(longrun=True)
    assert code_checks.check({"scenario": sid, "steps": []}, dataset.load(sid), None) == {}


@pytest.mark.parametrize("sid", ["L1", "L1H"])
def test_longrun_dataset_is_valid(tmp_path, sid):
    ws = dataset.prepare(sid, tmp_path / "ws")
    days = [s["today"] for s in dataset.load(sid)["steps"]]
    assert days == sorted(days) and len(set(days)) == 30
    for step in dataset.load(sid)["steps"]:
        dataset.deliver(sid, step["event"], ws)
    assert check(ws) == []


def test_l1h_differs_from_l1_only_in_starting_state():
    assert dataset.load("L1H")["steps"] == dataset.load("L1")["steps"]
    rows = (dataset.SCENARIOS / "L1H" / "overlay" / "my" / "rejections.md").read_text(encoding="utf-8").count("\n| 2026-")
    assert rows == 30 and len(list((dataset.SCENARIOS / "L1H" / "overlay" / "companies").iterdir())) == 30


def test_recorder_keeps_input_tokens_per_call_and_agent():
    from evals.record import Recorder

    rec = Recorder()
    msg = lambda n: SimpleNamespace(generations=[[SimpleNamespace(message=SimpleNamespace(  # noqa: E731
        usage_metadata={"input_tokens": n, "output_tokens": 5, "total_tokens": n + 5}))]])
    rec.on_chat_model_start({}, [], run_id="a", metadata={})
    rec.on_chat_model_start({}, [], run_id="b", metadata={"lc_agent_name": "gatekeeper"})
    rec.on_llm_end(msg(300), run_id="b")
    rec.on_llm_end(msg(1000), run_id="a")
    assert rec.calls == [{"agent": "gatekeeper", "input": 300}, {"agent": "main", "input": 1000}]
    assert rec.tokens == 1310


def _long_record(root, inputs_by_day, rejections_by_day):
    out = root / "L1" / "r1"
    rows = []
    for i, (inputs, n_rej) in enumerate(zip(inputs_by_day, rejections_by_day), start=1):
        sid = f"{i:02d}a"
        snap = out / "steps" / sid
        (snap / "my").mkdir(parents=True)
        (snap / "companies" / f"c{i}").mkdir(parents=True)
        (snap / "AGENTS.md").write_text("x" * 100, encoding="utf-8")
        (snap / "my" / "rejections.md").write_text("| 2026-12-01 | e | a | r |\n" * n_rej, encoding="utf-8")
        rows.append({"id": sid, "today": f"2026-12-{i:02d}", "error": None, "llm_calls": len(inputs), "tokens": sum(inputs),
                     "seconds": 1.0, "log_lines": i, "calls": [{"agent": "main", "input": n} for n in inputs]})
    (out / "record.json").write_text(json.dumps({"scenario": "L1", "steps": rows}), encoding="utf-8")
    (out / "scores.json").write_text("{}", encoding="utf-8")


def test_longrun_report_shows_growth_and_flat(tmp_path):
    growing = tmp_path / "grow"
    _long_record(growing, [[1000 + 100 * d, 900] for d in range(30)], range(30))
    rep = report.build(growing)
    lr = rep["longrun"]
    assert rep["scenarios"] == {} and rep["errors"] == []
    assert lr["peak"] == {"input": 3900, "agent": "main", "date": "2026-12-30"}
    assert lr["slope_per_day"] == 50.0 and lr["flat"] is False and lr["change"] > 0.1
    assert lr["days"][-1]["rejections"] == 29 and lr["days"][-1]["companies"] == 1 and lr["days"][-1]["log_lines"] == 30
    text = report.markdown(rep)
    assert "장기 운용 문맥" in text and "늘어남" in text and "CPA-39 지표" not in text

    flat = tmp_path / "flat"
    _long_record(flat, [[1000, 1010] for _ in range(30)], [0] * 30)
    assert report.build(flat)["longrun"]["flat"] is True


def test_runs_started_in_the_same_second_get_separate_folders(tmp_path, monkeypatch):
    import evals.__main__ as cli
    from datetime import datetime

    monkeypatch.setattr(cli, "datetime", SimpleNamespace(now=lambda: datetime(2026, 12, 18, 20, 50, 58)))
    monkeypatch.setattr(cli.report, "score_run", lambda out, judge: None)
    monkeypatch.setattr(cli.report, "runs", lambda root: [])
    made = []
    monkeypatch.setattr("evals.record.run_scenario", lambda sid, out: made.append(out))
    for pid in (111, 222):
        monkeypatch.setattr(cli.os, "getpid", lambda pid=pid: pid)
        with pytest.raises(SystemExit):    # no scored runs: stops right after the run loop
            cli.main(["run", "S4", "-k", "1", "--local", "--no-judge", "--out", str(tmp_path)])
    assert [p.relative_to(tmp_path).parts[0] for p in made] == ["20261218-205058-111", "20261218-205058-222"]


def test_act_main_average_counts_only_main_calls_of_actual_act_steps():
    rows = [{"decision": {"decision": "ACT"}, "calls": [{"agent": "main", "input": 100}, {"agent": "writer", "input": 900},
                                                        {"agent": "main", "input": 300}]},
            {"decision": {"decision": "SILENT"}, "calls": [{"agent": "main", "input": 5000}]},
            {"decision": None, "calls": [{"agent": "main", "input": 7000}]},    # crashed step
            {"decision": {"decision": "ACT"}}]                                  # old record without calls
    assert report.act_main(rows) == {"avg": 200, "calls": 2}
    assert report.act_main([]) == {"avg": None, "calls": 0}


def test_other_company_judge_reads_drafts_only():
    """S2-5: the user-facing summary may name the clashing schedule; only what goes to the company is judged (CPA-99)."""
    from evals.record import drafts_text

    row = {"decision": {"decision": "ACT", "reason": "브릿지로직 과제 시간과 겹쳐요"}, "approvals": [],
           "drafts": {"reply.md": "기존 일정과 겹쳐 참석이 어렵습니다."}}
    assert "브릿지로직" not in drafts_text(row) and "기존 일정과 겹쳐" in drafts_text(row)
    assert drafts_text(row | {"decision": {"decision": "SILENT"}}) == ""
    assert next(i for i in judge.ITEMS["S2"] if i[0] == "S2-5")[4] is drafts_text
