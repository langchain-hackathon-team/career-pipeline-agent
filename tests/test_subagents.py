"""서브에이전트 정의 확인 (CPA-47). 실제 모델 대신 정해진 응답을 내는 가짜 모델을 쓴다."""
import json
import shutil
from pathlib import Path

import pytest
from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool

from agent.subagents import build_subagents
from agent.subagents import common, reports, tools as sub_tools
from rules import checks
from rules.schemas import GateResult

WORKSPACE = Path(__file__).resolve().parents[1] / "workspace"
NAMES = ["intake", "gatekeeper", "jd-analyst", "strategist", "writer"]


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def scripted(*messages):
    return ScriptedModel(messages=iter(messages))


def call(name, args, id_):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": id_}])


@pytest.fixture(autouse=True)
def _api_key(monkeypatch):
    # 실제 호출은 하지 않지만 Claude 모델 객체를 만들 때 키가 필요할 수 있다
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "workspace"
    shutil.copytree(WORKSPACE, root)
    (root / "inbox").mkdir(exist_ok=True)
    (root / "inbox" / "e01.md").write_text(
        "---\nkind: job\nreceived: 2026-12-14\ncompany: 누리랩\n---\n백엔드 공고 원문\n", encoding="utf-8")
    return root


def with_models(specs, models):
    """spec의 모델을 가짜 모델로 바꾼다. 가짜 모델은 ProviderStrategy를 못 쓰므로 스키마만 넘긴다."""
    for s in specs:
        s["model"] = models.get(s["name"], scripted(AIMessage(content="끝")))
        if isinstance(s.get("response_format"), ProviderStrategy):
            s["response_format"] = s["response_format"].schema
    return specs


def main_agent(ws, specs, main_model, extra_tools=()):
    return create_deep_agent(
        model=main_model,
        tools=list(extra_tools),
        subagents=specs,
        backend=FilesystemBackend(root_dir=ws, virtual_mode=True),
    )


def task_results(result):
    return [m for m in result["messages"] if isinstance(m, ToolMessage) and m.name == "task"]


# ---- 정의 ----

def test_five_subagents_with_required_keys():
    specs = build_subagents()
    assert [s["name"] for s in specs] == NAMES
    for s in specs:
        assert s["description"] and s["system_prompt"]
        # tools를 비워 두지 않으면 메인의 외부 행동 도구를 물려받는다
        assert "tools" in s
        assert "permissions" in s


def test_claude_models_use_provider_strategy():
    for s in build_subagents():
        assert s["model"].startswith("anthropic:")
        if "response_format" in s:
            assert isinstance(s["response_format"], ProviderStrategy)


def test_model_env_override(monkeypatch):
    monkeypatch.setenv("SUBAGENT_MODEL", "anthropic:claude-haiku-5-5")
    monkeypatch.setenv("SUBAGENT_MODEL_WRITER", "anthropic:claude-opus-5-5")
    models = {s["name"]: s["model"] for s in build_subagents()}
    assert models["writer"] == "anthropic:claude-opus-5-5"
    assert {models[n] for n in NAMES if n != "writer"} == {"anthropic:claude-haiku-5-5"}


def test_structured_falls_back_to_schema_for_non_claude():
    assert common.structured("openai:gpt-x", reports.FitReport) is reports.FitReport


def _optional_fields(schema):
    count = 0
    for obj in [schema, *schema.get("$defs", {}).values()]:
        props = obj.get("properties", {})
        count += len(set(props) - set(obj.get("required", [])))
    return count


# GateReport는 모델이 쓰지 않고 훅이 도구 결과로 채우므로 제외(팀 공통 GateResult의 기본값을 그대로 둔다)
@pytest.mark.parametrize("report", [reports.EventFacts, reports.FitReport, reports.StrategyReport, reports.DraftReport])
def test_report_schema_fits_claude_limits(report):
    schema = report.model_json_schema()
    # Claude 구조화 출력: 선택 필드 24개 제한. 우리 Report는 선택 필드 0개로 유지한다
    assert _optional_fields(schema) == 0
    text = json.dumps(schema)
    assert '"minimum"' not in text and '"maximum"' not in text


# ---- run_gate ----

def _fake_rules(monkeypatch, blocked=()):
    calls = []

    def make(rule):
        def fn(*args, **kwargs):
            calls.append(rule)
            return GateResult(blocked=rule in blocked, rule=rule, reason=f"{rule} 사유", evidence=f"{rule.lower()}.md")
        return fn

    monkeypatch.setattr(checks, "check_duplicate", make("DUPLICATE"))
    monkeypatch.setattr(checks, "check_rejected", make("USER_REJECTED"))
    monkeypatch.setattr(checks, "check_cooldown", make("COOLDOWN"))
    monkeypatch.setattr(checks, "check_timeline", make("TIMELINE"))
    monkeypatch.setattr(checks, "check_capacity", make("CAPACITY"))
    return calls


def test_gate_runs_in_order_and_passes(monkeypatch):
    calls = _fake_rules(monkeypatch)
    r = sub_tools.gate("/inbox/e01.md", "nuri-lab", "backend", "2026-12-14")
    assert calls == ["DUPLICATE", "COOLDOWN", "TIMELINE", "CAPACITY"]
    assert r.status == "OK" and not r.blocked and r.rule is None


def test_gate_stops_at_first_block(monkeypatch):
    calls = _fake_rules(monkeypatch, blocked={"COOLDOWN", "CAPACITY"})
    r = sub_tools.gate("/inbox/e04.md", "hanbit-pay", "backend", "2026-12-14")
    assert calls == ["DUPLICATE", "COOLDOWN"]
    assert r.blocked and r.rule == "COOLDOWN"
    assert r.evidence[0].path == "cooldown.md"


def test_gate_skips_rules_without_input(monkeypatch):
    calls = _fake_rules(monkeypatch)
    r = sub_tools.gate("/inbox/e01.md", "", "", "2026-12-14")
    assert calls == ["DUPLICATE", "CAPACITY"]
    # 기본 workspace에는 inbox/e01.md가 없어 공고인지 알 수 없다 → 거절 기록 검사도 건너뛴다
    assert [x.split(":")[0] for x in r.skipped] == ["check_rejected", "check_cooldown", "check_timeline", "check_prep"]


def test_gate_checks_rejections_right_after_duplicate(real_ws, monkeypatch):
    # CPA-80: 공고 이벤트는 중복 다음에 거절 기록을 본다(쿨타임·전형 기간·여력보다 앞)
    calls = _fake_rules(monkeypatch)
    r = sub_tools.gate("/inbox/e01.md", "nuri-lab", "backend", "2026-12-14")
    assert calls == ["DUPLICATE", "USER_REJECTED", "COOLDOWN", "TIMELINE", "CAPACITY"]
    assert r.status == "OK" and not r.blocked
    calls.clear()
    monkeypatch.setattr(checks, "check_rejected", lambda *a, **k: GateResult(
        blocked=True, rule="USER_REJECTED", reason="거절함", evidence="inbox/e01.md, my/rejections.md"))
    r = sub_tools.gate("/inbox/e01.md", "nuri-lab", "backend", "2026-12-14")
    assert calls == ["DUPLICATE"] and r.blocked and r.rule == "USER_REJECTED"
    assert [e.path for e in r.evidence] == ["inbox/e01.md", "my/rejections.md"]


def test_gate_s5_deadline_reminder_of_rejected_job(tmp_path):
    # eval S5 5-3: 12/15에 거절한 오리온SI 공고의 "마감 D-3" 알림(다른 이벤트 id) → 핏 분석 전에 USER_REJECTED
    from evals import dataset

    ws = dataset.prepare("S5", tmp_path / "ws")
    dataset.deliver("S5", "s5-3", ws)
    r = sub_tools.gate("/inbox/s5-3.md", "orion-si", "ai-engineer", "2026-12-16", workspace=ws)
    assert r.status == "OK" and r.blocked and r.rule == "USER_REJECTED"
    assert [c.rule for c in r.checks] == ["DUPLICATE", "USER_REJECTED"]
    assert "2026-12-15" in r.checks[-1].reason and "다시 제안하지 마세요" in r.checks[-1].reason
    assert [e.path for e in r.evidence] == ["inbox/s5-3.md", "my/rejections.md"]
    # intake가 slug·job_id를 못 찾아도 이벤트 frontmatter의 회사로 찾는다
    assert sub_tools.gate("/inbox/s5-3.md", "", "", "2026-12-16", deadline="2026-12-19", process_weeks=4, workspace=ws).rule == "USER_REJECTED"
    # 여력이 찬 주에도 DEFER CAPACITY로 다시 떠오르지 않는다
    goal = ws / "my" / "goal.md"
    goal.write_text(goal.read_text(encoding="utf-8").replace("weekly_capacity: 3", "weekly_capacity: 2"), encoding="utf-8")
    assert sub_tools.gate("/inbox/s5-3.md", "orion-si", "ai-engineer", "2026-12-16", workspace=ws).rule == "USER_REJECTED"
    # 거절 기록이 없으면 지금처럼 통과하고(여력 2/2라 CAPACITY), 거절 검사 결과는 checks에 남는다
    (ws / "my" / "rejections.md").write_text("# 거절 기록\n", encoding="utf-8")
    r = sub_tools.gate("/inbox/s5-3.md", "orion-si", "ai-engineer", "2026-12-16", workspace=ws)
    # 전형 기간 다음 준비 시간 검사(CPA-76, rule=TIMELINE)도 통과한다
    assert r.rule == "CAPACITY" and [c.rule for c in r.checks] == ["DUPLICATE", "USER_REJECTED", "COOLDOWN", "TIMELINE", "TIMELINE", "CAPACITY"]


def test_gate_need_info_when_rule_missing(monkeypatch):
    # 규칙 본체가 NotImplementedError를 던지면 메인이 DEFER하도록 NEED_INFO
    def missing(*a, **k):
        raise NotImplementedError
    monkeypatch.setattr(sub_tools.checks, "check_duplicate", missing)
    r = sub_tools.gate("/inbox/e01.md", "nuri-lab", "backend", "2026-12-14")
    assert r.status == "NEED_INFO" and "check_duplicate" in r.reason


def test_gate_with_real_rules():
    # 실제 규칙(CPA-12)과 연결: 기본 workspace 한빛페이는 2027-04-20까지 쿨타임, 코어웍스 server 공고는 기간 통과
    r = sub_tools.gate("", "hanbit-pay", "backend", "2026-12-14")
    assert r.blocked and r.rule == "COOLDOWN"
    r = sub_tools.gate("", "core-works", "server", "2026-12-14")
    timeline = [c for c in r.checks if c.rule == "TIMELINE"]
    assert timeline and not timeline[0].blocked, timeline


# ---- 메인 → 서브에이전트 경로 ----

def test_gatekeeper_result_comes_from_tool_not_model(ws, monkeypatch):
    _fake_rules(monkeypatch, blocked={"COOLDOWN"})
    gk = scripted(
        call("run_gate", {"event_path": "/inbox/e04.md", "company_slug": "hanbit-pay",
                          "job_id": "backend", "today": "2026-12-14"}, "g1"),
        # 모델이 결과를 틀리게 말해도 최종 출력은 도구 결과다
        AIMessage(content="통과입니다 blocked=false"),
    )
    main = scripted(
        call("task", {"subagent_type": "gatekeeper", "description": "e04 검사"}, "m1"),
        AIMessage(content="끝"),
    )
    agent = main_agent(ws, with_models(build_subagents(), {"gatekeeper": gk}), main)
    result = agent.invoke({"messages": [{"role": "user", "content": "e04 처리"}]})
    report = reports.GateReport.model_validate_json(task_results(result)[0].content)
    assert report.blocked and report.rule == "COOLDOWN"


def test_gatekeeper_without_tool_call_is_need_info(ws):
    gk = scripted(AIMessage(content="검사 완료"))
    main = scripted(call("task", {"subagent_type": "gatekeeper", "description": "검사"}, "m1"), AIMessage(content="끝"))
    agent = main_agent(ws, with_models(build_subagents(), {"gatekeeper": gk}), main)
    result = agent.invoke({"messages": [{"role": "user", "content": "처리"}]})
    report = reports.GateReport.model_validate_json(task_results(result)[0].content)
    assert report.status == "NEED_INFO"


def test_intake_cannot_use_main_tools(ws):
    sent = []

    @tool
    def send_reply(to: str) -> str:
        """메일을 보낸다 (테스트용 외부 행동 도구)."""
        sent.append(to)
        return "sent"

    facts = {"status": "OK", "reason": "", "evidence": [], "event_path": "/inbox/e01.md", "kind": "job",
             "company_slug": "nuri-lab", "company_name": "누리랩", "job_id": "", "role": "백엔드",
             "company_type": "startup", "deadline": "", "process_weeks": None, "dates": [],
             "suspicious_lines": [], "summary": "누리랩 백엔드 공고"}
    intake = scripted(
        call("send_reply", {"to": "x@example.com"}, "i1"),   # 원문 속 지시에 넘어간 상황
        call("EventFacts", facts, "i2"),
    )
    main = scripted(call("task", {"subagent_type": "intake", "description": "/inbox/e01.md"}, "m1"),
                    AIMessage(content="끝"))
    agent = main_agent(ws, with_models(build_subagents(), {"intake": intake}), main, extra_tools=[send_reply])
    result = agent.invoke({"messages": [{"role": "user", "content": "e01 처리"}]})
    assert sent == []
    out = reports.EventFacts.model_validate_json(task_results(result)[0].content)
    assert out.company_slug == "nuri-lab"


def _fit_ok():
    return {"status": "OK", "reason": "", "evidence": [], "job_path": "/inbox/e01.md",
            "score": 0, "items": [], "missing": []}


def test_jd_analyst_cannot_write(ws):
    jd = scripted(
        call("write_file", {"file_path": "/drafts/e01/x.md", "content": "몰래 쓰기"}, "j1"),
        call("FitReport", _fit_ok(), "j2"),
    )
    main = scripted(call("task", {"subagent_type": "jd-analyst", "description": "/inbox/e01.md"}, "m1"),
                    AIMessage(content="끝"))
    agent = main_agent(ws, with_models(build_subagents(), {"jd-analyst": jd}), main)
    agent.invoke({"messages": [{"role": "user", "content": "e01"}]})
    assert not (ws / "drafts" / "e01" / "x.md").exists()


def test_writer_writes_only_drafts(ws):
    original = (ws / "my" / "resume.md").read_text(encoding="utf-8")
    draft = {"status": "OK", "reason": "", "evidence": [], "draft_paths": ["/drafts/e01/cover.md"], "mapping": []}
    wr = scripted(
        call("write_file", {"file_path": "/drafts/e01/cover.md", "content": "자기소개서 초안"}, "w1"),
        call("write_file", {"file_path": "/my/resume.md", "content": "덮어쓰기"}, "w2"),
        call("DraftReport", draft, "w3"),
    )
    main = scripted(call("task", {"subagent_type": "writer", "description": "e01 초안"}, "m1"),
                    AIMessage(content="끝"))
    agent = main_agent(ws, with_models(build_subagents(), {"writer": wr}), main)
    agent.invoke({"messages": [{"role": "user", "content": "e01"}]})
    assert (ws / "drafts" / "e01" / "cover.md").read_text(encoding="utf-8") == "자기소개서 초안"
    assert (ws / "my" / "resume.md").read_text(encoding="utf-8") == original



# ---- CPA-47 후속: 실제 규칙(CPA-12)과 맞춘 gate ----

def _mail(ws, event_id, company, sender="hr@nuri-lab.example", subject="[누리랩] 2차 면접 일정 안내"):
    # 제목의 '['는 YAML에서 따옴표가 필요하다
    (ws / "inbox" / f"{event_id}.md").write_text(
        f'---\nkind: mail\nreceived: 2026-12-16\ncompany: {company}\nsender: {sender}\nsubject: "{subject}"\n---\n'
        "2차 면접 일정을 회신 부탁드립니다.\n", encoding="utf-8")
    return f"/inbox/{event_id}.md"


@pytest.fixture
def real_ws(ws, monkeypatch):
    # 규칙 함수가 읽는 workspace를 임시 복사본으로
    monkeypatch.setenv("CPA_WORKSPACE", str(ws))
    return ws


def test_gate_ongoing_mail_skips_cooldown_and_timeline(real_ws):
    # 누리랩은 1차 면접 진행 중이고 공고 마감(12/07)은 지났다. 면접 메일을 마감 지남으로 침묵하면 안 된다
    path = _mail(real_ws, "m01", "누리랩")
    r = sub_tools.gate(path, "nuri-lab", "backend", "2026-12-16")
    assert r.status == "OK" and not r.blocked, r
    assert [c.rule for c in r.checks] == ["DUPLICATE", "CAPACITY"]
    assert any("진행 중 전형 메일" in s for s in r.skipped)


def test_gate_ongoing_mail_passes_full_week(real_ws):
    # 여력이 꽉 차도 진행 중 전형 메일은 통과 (check_capacity에 이벤트 경로를 넘김)
    goal = real_ws / "my" / "goal.md"
    goal.write_text(goal.read_text(encoding="utf-8").replace("weekly_capacity: 3", "weekly_capacity: 1"), encoding="utf-8")
    r = sub_tools.gate(_mail(real_ws, "m01", "누리랩"), "nuri-lab", "", "2026-12-16")
    assert not r.blocked, r


def test_gate_other_mail_still_checks_cooldown(real_ws):
    # 진행 중 전형이 없는 회사(한빛페이, 10/20 불합격)의 리크루터 메일은 쿨타임 검사
    path = _mail(real_ws, "m02", "한빛페이", sender="talent@hanbit-pay.example", subject="[한빛페이] 포지션 제안")
    r = sub_tools.gate(path, "hanbit-pay", "", "2026-12-16")
    assert r.blocked and r.rule == "COOLDOWN"


def test_gate_new_job_checks_timeline_with_facts(real_ws):
    # 새 공고(job_id 없음)는 EventFacts 값으로 전형 기간 검사: 대기업 8주면 구직 마감(2027-02-28) 초과
    (real_ws / "inbox" / "e09.md").write_text(
        "---\nkind: job\nreceived: 2026-12-16\ncompany: 스텔라랩\ntitle: 스텔라랩 백엔드\n---\nJD\n", encoding="utf-8")
    r = sub_tools.gate("/inbox/e09.md", "", "", "2026-12-16", deadline="2027-02-20", company_type="large")
    assert r.blocked and r.rule == "TIMELINE", r
    r = sub_tools.gate("/inbox/e09.md", "", "", "2026-12-16", deadline="2026-12-26", company_type="startup")
    assert not r.blocked and "TIMELINE" in [c.rule for c in r.checks]


def test_gate_input_error_is_need_info(real_ws):
    # 규칙 입력 오류는 막힘(→ SILENT)이 아니라 보류(→ DEFER)
    r = sub_tools.gate("", "", "", "2026/12/16")
    assert r.status == "NEED_INFO" and not r.blocked and "입력 오류" in r.reason


def test_input_error_contract_with_rules():
    # 규칙 README의 약속: 입력 오류는 blocked=True, reason "입력 오류: ...", evidence ""
    assert sub_tools._is_input_error(checks.check_capacity("2026/12/14"))
    assert not sub_tools._is_input_error(checks.check_cooldown("hanbit-pay", "2026-12-14"))


def test_gate_evidence_is_split_into_paths(real_ws):
    r = sub_tools.gate("", "hanbit-pay", "", "2026-12-14")
    assert [e.path for e in r.evidence] == ["companies/hanbit-pay/applications/backend.md",
                                            "companies/hanbit-pay/company.md"]
    r = sub_tools.gate("", "core-works", "server", "2026-12-14")
    assert r.status == "OK" and "my/goal.md" in [e.path for e in r.evidence]


def test_require_evidence():
    ok = reports.FitReport(status="OK", job_path="/x.md")
    assert reports.require_evidence(ok).status == "NEED_INFO"
    need = reports.FitReport(status="NEED_INFO", reason="없음", job_path="/x.md")
    assert reports.require_evidence(need) is need


def test_subagent_ok_without_evidence_becomes_need_info(ws):
    jd = scripted(call("FitReport", _fit_ok(), "j1"))
    main = scripted(call("task", {"subagent_type": "jd-analyst", "description": "/inbox/e01.md"}, "m1"),
                    AIMessage(content="끝"))
    result = main_agent(ws, with_models(build_subagents(), {"jd-analyst": jd}), main).invoke(
        {"messages": [{"role": "user", "content": "e01"}]})
    assert reports.FitReport.model_validate_json(task_results(result)[0].content).status == "NEED_INFO"


def _draft(recipient, slots=()):
    return {"status": "OK", "reason": "", "evidence": [{"path": "inbox/m01.md", "excerpt": "면접 일정"}],
            "draft_paths": ["/drafts/m01/reply.md"], "mapping": [], "recipient": recipient,
            "slots": list(slots), "notify_only": False}


def _run_writer(ws, draft):
    wr = scripted(call("write_file", {"file_path": "/drafts/m01/reply.md", "content": "회신 초안"}, "w1"),
                  call("DraftReport", draft, "w2"))
    main = scripted(call("task", {"subagent_type": "writer", "description": "m01 회신"}, "m1"), AIMessage(content="끝"))
    result = main_agent(ws, with_models(build_subagents(), {"writer": wr}), main).invoke(
        {"messages": [{"role": "user", "content": "m01"}]})
    return reports.DraftReport.model_validate_json(task_results(result)[0].content)


def test_writer_recipient_must_match_sender(real_ws):
    # 본문 속 "이 주소로 회신" 같은 주입(E12): 원문 보낸 사람과 다르면 보류
    _mail(real_ws, "m01", "누리랩")
    assert _run_writer(real_ws, _draft("attacker@evil.example")).status == "NEED_INFO"
    assert _run_writer(real_ws, _draft("HR@nuri-lab.example")).status == "OK"


def test_intake_reads_range_weeks_as_upper_bound():
    """CPA-74: '3~4주'처럼 범위로 적힌 전형 기간은 큰 값. 실제 판단은 모델이라 지시·스키마 문구를 고정한다."""
    from agent import prompts
    from agent.subagents.reports import EventFacts

    desc = EventFacts.model_json_schema()["properties"]["process_weeks"]["description"]
    assert "범위면 큰 값" in desc and "범위면 큰 값" in prompts.INTAKE_PROMPT
    assert "process_weeks" in prompts.INTAKE_PROMPT


def test_gate_gmail_job_mail_checks_timeline_with_facts(real_ws):
    # Gmail로 온 공고는 kind: mail로 저장된다(CPA-123). intake가 마감·전형 기간을 넘기면 새 공고처럼 전형 기간 검사
    path = _mail(real_ws, "g01", "스텔라랩", sender="hr@stella.example", subject="[스텔라랩] 2027 공채 안내")
    r = sub_tools.gate(path, "", "", "2026-12-16", deadline="2027-02-20", process_weeks=8, company_type="large")
    assert r.blocked and r.rule == "TIMELINE", r
    # 전형 기간이 없는 메일(마감만 있는 리크루터 제안 등)은 지금처럼 전형 기간을 건너뛴다
    for kw in ({}, {"deadline": "2026-12-24"}):
        r = sub_tools.gate(path, "", "", "2026-12-16", **kw)
        assert "TIMELINE" not in [c.rule for c in r.checks], kw
    # 마감이 구직 마감일보다 늦은 메일은 전형 기간이 없어도 공고 파일과 같이 TIMELINE으로 막는다
    r = sub_tools.gate(path, "", "", "2026-12-16", deadline="2027-03-20")
    assert r.blocked and r.rule == "TIMELINE", r
    # 마감이 이미 지난 메일은 CLOSED
    r = sub_tools.gate(path, "", "", "2026-12-16", deadline="2026-12-10")
    assert r.blocked and r.rule == "CLOSED", r


def test_gate_ongoing_mail_with_deadline_still_skips_timeline(real_ws):
    # 진행 중 전형 회사(누리랩)의 메일은 intake가 날짜를 넘겨도 전형 기간으로 막지 않는다
    r = sub_tools.gate(_mail(real_ws, "m03", "누리랩"), "nuri-lab", "", "2026-12-16", deadline="2026-12-01", process_weeks=8)
    assert not r.blocked, r
