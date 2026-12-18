"""Layer B tests. Scripted model responses only: no network, no credentials."""

from types import SimpleNamespace as NS

import pytest

from compliance_investigator.agents import InvestigationAgent, ScriptedAdapter, ToolRegistry
from compliance_investigator.agents.anthropic_adapter import FALLBACK_BETA, AnthropicAdapter
from compliance_investigator.agents.base import ModelError, ModelTurn, ToolCall, ToolResult, ToolResults, UserText
from compliance_investigator.agents.scripted import calls, final
from compliance_investigator.agents.tools import TOOL_DEFINITIONS, UNTRUSTED_OPEN

GOOD = {"narrative": "The calculation measures percent of NAV [E6] but the limit is currency [E2].",
        "cited_evidence": ["E2", "E6"],
        "hypothesis_comments": [{"hypothesis_id": "H1", "comment": "Consistent with the failed test [E30]."}],
        "additional_questions": [{"question": "Who owns the mandate limit for PF_DUNE_MACRO?",
                                  "why_it_matters": "Confirms the currency basis.", "evidence_refs": ["E3"]}]}


def run(loaded_ws, steps, rule="RULE_01025", **kw):
    adapter = ScriptedAdapter(steps)
    agent = InvestigationAgent(loaded_ws.engine, adapter, **kw)
    return agent.investigate(rule), adapter


def test_offline_mode_makes_no_model_call(loaded_ws):
    r = InvestigationAgent(loaded_ws.engine, None).investigate("RULE_01025")
    assert r.model.mode == "offline" and not r.model.model_used and r.narrative is None


def test_llm_mode_adds_narrative_and_questions_but_keeps_engine_decisions(loaded_ws):
    baseline = loaded_ws.engine.investigate("RULE_01025")
    r, adapter = run(loaded_ws, [calls(("get_rule_notes", {"rule_id": "RULE_01025"})), final(GOOD)])
    assert r.model.succeeded and r.model.tool_calls == 1 and r.model.mode == "llm"
    assert r.status == baseline.status
    assert [c.model_dump() for c in r.proposed_corrections] == [c.model_dump() for c in baseline.proposed_corrections]
    assert "[E6]" in r.narrative and "H1:" in r.narrative
    assert r.missing_information[-1].question_id == "MQ1" and "model-suggested" in r.missing_information[-1].why_it_matters
    # the tool result went back to the model inside the untrusted envelope
    tool_msg = adapter.requests[1]["transcript"][-1]
    assert isinstance(tool_msg, ToolResults) and UNTRUSTED_OPEN in tool_msg.results[0].content


def test_model_cannot_change_status_or_invent_evidence(loaded_ws):
    answer = dict(GOOD, narrative="Fixed. See [E999].", cited_evidence=["E999"], status="RESOLVED",
                  proposed_corrections=[{"x": 1}],
                  hypothesis_comments=[{"hypothesis_id": "H42", "comment": "made up"}])
    r, _ = run(loaded_ws, [final(answer)])
    assert r.status.value == "POSSIBLE_RESOLUTION"
    assert "E999" not in r.narrative and "[unverified citation removed]" in r.narrative
    claims = " ".join(r.model.rejected_model_claims)
    assert "'status'" in claims and "'proposed_corrections'" in claims and "E999" in claims and "H42" in claims


def test_tool_failures_are_reported_to_the_model_not_raised(loaded_ws):
    steps = [calls(("get_rule", {"rule_id": "RULE_01025; DROP TABLE records"}),
                   ("read_file", {"path": "/etc/passwd"}),
                   ("search_notes", {"query": "x", "limit": 10_000}),
                   ("get_rule", {"rule_id": "RULE_01025", "extra": 1}),
                   ("get_rule", "not-an-object")),
             final(GOOD)]
    r, adapter = run(loaded_ws, steps)
    results = adapter.requests[1]["transcript"][-1].results
    assert all(x.is_error for x in results)
    assert "not available" in results[1].content
    assert r.model.succeeded and r.status.value == "POSSIBLE_RESOLUTION"


def test_registry_raises_nothing_when_retrieval_breaks(loaded_ws):
    class Broken:
        def get_rule(self, *_):
            raise RuntimeError("database locked")

    reg = ToolRegistry(Broken())  # type: ignore[arg-type]
    res = reg.execute(ToolCall("1", "get_rule", {"rule_id": "RULE_1"}))
    assert res.is_error and "RuntimeError" in res.content and "database locked" not in res.content


@pytest.mark.parametrize("steps,expect", [
    ([ModelError("timeout", "read timed out", "exception=APITimeoutError")], "timeout"),
    ([ModelTurn(stop="incomplete", text='{"narr', provider_stop_reason="max_tokens", usage={"output_tokens": 16000})],
     "max_tokens"),
    ([final("not json"), final("still not json")], "invalid after one correction"),
    ([calls(("get_rule", {"rule_id": "RULE_01025"}))] * 10, "step bound"),
])
def test_model_failures_leave_investigation_incomplete(loaded_ws, steps, expect):
    r, _ = run(loaded_ws, steps, max_steps=4)
    assert r.status.value == "INVESTIGATING"
    assert not any(c.recommended for c in r.proposed_corrections)
    assert r.model.model_used and not r.model.succeeded and expect in r.model.error
    assert r.narrative is None and r.summary.startswith("INCOMPLETE")


def test_invalid_answer_gets_one_correction_request(loaded_ws):
    r, adapter = run(loaded_ws, [final("oops"), final(GOOD)])
    assert r.model.succeeded
    assert isinstance(adapter.requests[1]["transcript"][-1], UserText)


def test_tool_call_bound(loaded_ws):
    many = calls(*[("get_rule", {"rule_id": "RULE_01025"})] * 6)
    r, _ = run(loaded_ws, [many, many, final(GOOD)], max_tool_calls=10)
    assert r.status.value == "INVESTIGATING" and "tool-call bound" in r.model.error


def test_wall_clock_timeout(loaded_ws):
    ticks = iter([0.0, 0.0, 1000.0, 1000.0])
    r, _ = run(loaded_ws, [calls(("get_rule", {"rule_id": "RULE_01025"})), final(GOOD)],
               max_seconds=10, monotonic=lambda: next(ticks))
    assert r.status.value == "INVESTIGATING" and "time bound" in r.model.error


def test_failed_run_can_still_be_saved_and_rendered(fresh_ws, synthetic_dir):
    from compliance_investigator.reporting.markdown import render_markdown

    fresh_ws.ingest_manifest(synthetic_dir / "manifest.json")
    r = fresh_ws.investigate("RULE_01025", adapter=ScriptedAdapter([ModelError("connection", "refused")]))
    paths = fresh_ws.save(r)
    assert "MODEL CALL FAILED" in render_markdown(r) and paths["json"].exists()


# ------------------------------------------------- Anthropic adapter mapping (fake client)
class FakeMessages:
    def __init__(self, response=None, exc=None):
        self.response, self.exc, self.kwargs = response, exc, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if self.exc:
            raise self.exc
        return self.response


def fake_client(response=None, exc=None):
    beta = FakeMessages(response, exc)
    plain = FakeMessages(response, exc)
    return NS(messages=plain, beta=NS(messages=beta)), plain, beta


def resp(content, stop_reason, **extra):
    return NS(content=content, stop_reason=stop_reason, usage=NS(input_tokens=10, output_tokens=5), **extra)


def test_anthropic_request_shape_and_tool_use_mapping():
    content = [NS(type="text", text="Checking."), NS(type="tool_use", id="toolu_1", name="get_rule", input={"rule_id": "R"})]
    client, plain, beta = fake_client(resp(content, "tool_use"))
    ad = AnthropicAdapter(client=client)
    specs = [t.spec for t in TOOL_DEFINITIONS.values()]
    turn = ad.complete("sys", [UserText("hi")], specs)
    assert turn.stop == "tool_calls" and turn.tool_calls[0] == ToolCall("toolu_1", "get_rule", {"rule_id": "R"})
    kw = beta.kwargs
    assert kw["model"] == "claude-opus-5-5" and kw["betas"] == [FALLBACK_BETA] and kw["fallbacks"] == "default"
    assert kw["system"] == "sys" and kw["messages"] == [{"role": "user", "content": "hi"}]
    assert kw["tools"][0].keys() == {"name", "description", "input_schema"}
    assert kw["output_config"] == {"effort": "high"} and "thinking" not in kw
    assert turn.usage == {"input_tokens": 10, "output_tokens": 5}
    # replay: assistant content unchanged, tool results in one user message
    msgs = ad.to_messages([UserText("hi"), turn, ToolResults((ToolResult("toolu_1", "data"),))])
    assert msgs[1] == {"role": "assistant", "content": content}
    assert msgs[2]["content"] == [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "data", "is_error": False}]


def test_anthropic_plain_endpoint_when_fallback_disabled():
    client, plain, beta = fake_client(resp([NS(type="text", text="{}")], "end_turn"))
    turn = AnthropicAdapter(client=client, server_fallback=False, model="claude-sonnet-5-5").complete("s", [UserText("x")], [])
    assert plain.kwargs["model"] == "claude-sonnet-5-5" and beta.kwargs is None
    assert turn.stop == "final"


@pytest.mark.parametrize("stop_reason,content", [
    ("max_tokens", [NS(type="text", text='{"narrative": "trunc')]),
    ("refusal", []),
    ("end_turn", []),
    ("pause_turn", [NS(type="text", text="x")]),
])
def test_anthropic_unusable_responses_are_incomplete(stop_reason, content):
    client, _, _ = fake_client(resp(content, stop_reason, stop_details=NS(category="cyber")))
    turn = AnthropicAdapter(client=client).complete("s", [UserText("x")], [])
    assert turn.stop == "incomplete" and turn.provider_stop_reason == stop_reason
    assert "output_tokens=5" in turn.diagnostics()


def test_anthropic_errors_become_model_errors_with_diagnostics():
    class APITimeoutError(Exception):
        pass

    client, _, _ = fake_client(exc=APITimeoutError("Request timed out."))
    with pytest.raises(ModelError) as ei:
        AnthropicAdapter(client=client).complete("s", [UserText("x")], [])
    assert ei.value.kind == "timeout" and "APITimeoutError" in ei.value.diagnostics


def test_enterprise_stub_exposes_generic_shapes(loaded_ws):
    from compliance_investigator.integrations.enterprise import (
        EnterpriseModelAdapter, output_schema, tool_functions, tool_json_schemas,
    )

    assert {t["name"] for t in tool_json_schemas()} == set(TOOL_DEFINITIONS)
    fns = tool_functions(loaded_ws)
    assert UNTRUSTED_OPEN in fns["get_rule"](rule_id="RULE_01025")
    assert fns["get_rule"](rule_id="../etc").startswith("Error")
    assert output_schema()["title"] == "InvestigationResult"
    with pytest.raises(NotImplementedError):
        EnterpriseModelAdapter().complete("s", [], [])
