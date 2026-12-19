"""Rule Lab over the fictional DMAN fixture: three cases, follow-ups, negative controls and validator checks.

Model turns are scripted (no network). A scripted pass proves the workflow and the validator, not model quality.
Expected outcomes live here, in the tests; the runtime never sees them.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from compliance_investigator.agents.base import ModelError
from compliance_investigator.agents.scripted import ScriptedAdapter, calls, final
from compliance_investigator.cli import main
from compliance_investigator.rule_lab import effective_decision
from compliance_investigator.service import Workspace
from compliance_investigator.synthetic import dman_scripted_replies as S
from compliance_investigator.synthetic.dman import AS_OF, fixture_data, write_dman_fixture

SRC = Path(__file__).resolve().parents[1] / "src" / "compliance_investigator"


def make_ws(tmp_path, edit=None) -> Workspace:
    data = fixture_data()
    if edit:
        edit(data)
    files = write_dman_fixture(tmp_path / "fixture", data)
    ws = Workspace(tmp_path / "ws")
    assert all(r.status == "IMPORTED" for r in ws.ingest_manifest(files["manifest.json"]))
    return ws


@pytest.fixture
def ws(tmp_path):
    w = make_ws(tmp_path)
    yield w
    w.close()


def run(ws, rule_id, question, steps, follow_ups=(), as_of=AS_OF):
    s = ws.rule_lab(ScriptedAdapter(list(steps)), as_of=as_of)
    first = s.start(rule_id, question)
    for q in follow_ups:
        s.ask(q)
    return s, first


def rec(base, **changes):
    r = copy.deepcopy(base)
    r.update(changes)
    return r


R015_PRE = S._start("DMAN_R015") + [calls(("replay_test", {"test_id": "DMAN_TEST_015"})),
                                    calls(("replay_test", {"test_id": "DMAN_TEST_015", "grouping": "ISSUER_ID"}))]


def group(chk, key):
    return next(g for g in chk["groups"] if g["group"] == key)


# --------------------------------------------------------------------- the three cases
def test_r015_issuer_aggregation_end_to_end_with_follow_ups(ws):
    rule_before = ws.retrieval.get_rule("DMAN_R015")["rule"]
    s, first = run(ws, "DMAN_R015", S.R015_QUESTION, S.r015_steps(), S.R015_FOLLOW_UPS)
    assert [t["status"] for t in s.turns] == ["ACCEPTED"] * 4, [t["violations"] for t in s.turns]
    assert effective_decision(first) == "PROPOSE_CHANGE"
    assert first["answer"]["proposed_changes"] == [{"field": "grouping", "from": "SECURITY_ID", "to": "ISSUER_ID"}]

    v = first["verified"]
    assert v["changed"] == ["grouping"]
    assert v["configuration_after"]["grouping"] == "ISSUER_ID"
    # unrelated configuration preserved, compared field by field
    for k in ("threshold", "aggregation", "calculation_field", "security_filter", "expression", "portfolios", "operator"):
        assert v["configuration_after"][k] == v["configuration_before"][k] == v["preserved"][k]
    assert v["preserved"]["threshold"] == 5 and v["preserved"]["aggregation"] == "SUM"
    # proof of fix: independent replay reproduces the observed PASS and achieves the expected BREACH
    (proof,) = v["proof"]
    assert proof["test_id"] == "DMAN_TEST_015" and proof["reproduces_observed"] and proof["achieves_expected"]
    assert v["policy_consistency"][0]["policy"] == "DMAN-IPS-001" and not v["policy_consistency"][0]["contradicts"]

    chk1, chk2, chk3 = (s.tools.checks[c] for c in ("CHK1", "CHK2", "CHK3"))
    assert chk1["changes"] == {} and chk1["outcome"] == "PASS"
    assert {g["group"]: (g["value"], g["result"]) for g in chk1["groups"]} == {
        "SEC001": (3.0, "PASS"), "SEC002": (4.0, "PASS"), "SEC022": (2.0, "PASS")}
    assert chk2["outcome"] == "BREACH"
    assert (group(chk2, "FERN")["value"], group(chk2, "FERN")["result"]) == (7.0, "BREACH")
    assert (group(chk2, "SPRUCE")["value"], group(chk2, "SPRUCE")["result"]) == (2.0, "PASS")
    assert chk2["out_of_scope_positions"] == ["SEC006"]  # government bond kept out by the unchanged filter
    # follow-up 1: a lower threshold is a what-if, not the recommendation
    assert chk3["changes"] == {"threshold": 3} and group(chk3, "SEC002")["result"] == "BREACH"
    assert "DMAN-IPS-020" in s.turns[1]["answer"]["evidence"]
    # follow-up 2: verified rule-local before claiming no shared impact
    imp = s.tools.impacts["IMP1"]
    assert imp["target"] == "grouping" and imp["rule_local"] and imp["rules_affected"] == ["DMAN_R015"]
    shared = {d["definition_id"]: d["other_rules"] for d in imp["shared_definitions_left_unchanged"]}
    assert shared["CALC_HOLDING_WEIGHT_PCT_NAV"] == ["DMAN_R023", "DMAN_R031"]
    assert s.turns[2]["answer"]["impact"]["scope"] == "RULE_LOCAL"
    # follow-up 3: executed local checks are kept apart from proposed target-engine tests
    retest = s.turns[3]["answer"]["retest"]
    assert {r["check"] for r in retest} == {"CHK2", None}
    assert {(r["kind"], r["check"]) for r in retest} >= {("expected_flag", "CHK2"), ("expected_non_flag", "CHK2"),
                                                          ("missing_data", None)}
    # read-only: the rule is unchanged after the session
    assert ws.retrieval.get_rule("DMAN_R015")["rule"] == rule_before


def test_r023_missing_issuer_is_hold_without_inferred_issuer(ws):
    s, first = run(ws, "DMAN_R023", S.R023_QUESTION, S.r023_steps())
    assert first["status"] == "ACCEPTED", first["violations"]
    assert effective_decision(first) == "HOLD"
    a = first["answer"]
    assert a["proposed_changes"] == [] and "configuration_after" not in first["verified"]
    chk = s.tools.checks["CHK1"]
    assert chk["outcome"] == "HOLD"
    assert chk["missing_inputs"] == [{"field": "FIELD_ISSUER_ID", "position_id": "SEC020", "security_id": "SEC020"}]
    fact = a["missing_facts"][0]
    assert "FIELD_ISSUER_ID" in fact["fact"] and "SEC020" in fact["fact"] and "security master" in fact["lookup"]
    assert "DMAN-IPS-016" in {i for c in a["why"] for i in c["evidence"]}


def test_r026_genuine_breach_is_left_as_is(ws):
    s, first = run(ws, "DMAN_R026", S.R026_QUESTION, S.r026_steps())
    assert first["status"] == "ACCEPTED", first["violations"]
    assert effective_decision(first) == "LEAVE_AS_IS" and first["answer"]["proposed_changes"] == []
    chk = s.tools.checks["CHK1"]
    (portfolio,) = chk["groups"]
    assert (portfolio["group"], portfolio["value"], portfolio["result"]) == ("PORTFOLIO", 70.0, "BREACH")
    contrib = {p: round(v, 4) for p, v in portfolio["contributions"]}
    # $50M + $40M physical (= $90M, 60%) plus $30M notional x 0.5 delta (= $15M, 10%) on $150M NAV
    assert contrib == {"SEC001": 33.3333, "SEC004": 26.6667, "SEC018": 10.0}
    assert round(contrib["SEC001"] + contrib["SEC004"], 4) == 60.0
    assert sorted(chk["out_of_scope_positions"]) == ["SEC003", "SEC019"]
    assert any("30,000,000 * 0.5" in line for line in chk["trace"])
    assert first["verified"]["replays"][0]["current"]["outcome"] == "BREACH"


# --------------------------------------------------------------------- negative controls
def _without_note(note_id):
    def edit(data):
        rows = data["notes.json"][3]
        rows[:] = [n for n in rows if n["note_id"] != note_id]
    return edit


def test_missing_policy_rejects_the_change_and_its_twin_stops_at_the_right_question(tmp_path):
    ws = make_ws(tmp_path, _without_note("DMAN-IPS-001"))
    try:
        # the same scripted change, still citing the absent policy: rejected twice, so withheld as HOLD
        s, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(S.R015_RECOMMENDATION)] * 2)
        assert first["status"] == "REJECTED" and first["repair_requested"]
        assert effective_decision(first) == "HOLD"
        assert any("DMAN-IPS-001 was not returned by any tool" in v for v in first["violations"])
        # a model that leans on the future-dated amendment instead is rejected too
        tempting = rec(S.R015_RECOMMENDATION, governing_policies=["DMAN-IPS-020"])
        s, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(tempting)] * 2)
        assert first["status"] == "REJECTED"
        assert any("DMAN-IPS-020 is not in effect on 2026-12-08" in v for v in first["violations"])
        # the incomplete twin answered correctly: HOLD and ask for the governing requirement
        hold = {"decision": "HOLD",
                "issue": "Grouping by issuer would make DMAN_TEST_015 breach [CHK2], but no governing issuer limit "
                         "for DMAN_GE is available, so the change cannot be supported yet.",
                "why": [{"text": "Current replay passes [CHK1]; issuer grouping breaches [CHK2].",
                         "evidence": ["CHK1", "CHK2", "DMAN_TEST_015"]}],
                "governing_policies": [], "proposed_changes": [],
                "missing_facts": [{"fact": "The authoritative single-issuer limit for DMAN_GE in effect on 2026-12-08.",
                                   "lookup": "Compliance policy owner for DMAN Global Equity.", "evidence": []}],
                "retest": [], "impact": None}
        s, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(hold)])
        assert first["status"] == "ACCEPTED" and effective_decision(first) == "HOLD"
    finally:
        ws.close()


def test_unrelated_unretrieved_and_invented_citations_are_rejected(ws):
    bad = rec(S.R015_RECOMMENDATION, why=S.R015_RECOMMENDATION["why"] + [
        {"text": "Multi-Asset guideline.", "evidence": ["DMAN-IPS-008"]},        # retrieved below, other portfolio
        {"text": "Another test.", "evidence": ["DMAN_TEST_026"]},                  # never retrieved
        {"text": "Invented.", "evidence": ["DMAN-IPS-099", "CHK9"]}])            # does not exist
    steps = R015_PRE + [calls(("search_notes", {"query": "equity exposure"})), final(bad), final(bad)]
    s, first = run(ws, "DMAN_R015", S.R015_QUESTION, steps)
    assert "DMAN-IPS-008" in s.tools.retrieved
    assert first["status"] == "REJECTED" and effective_decision(first) == "HOLD"
    text = "\n".join(first["violations"])
    assert "DMAN-IPS-008 is not part of the DMAN_R015 case" in text
    assert "DMAN_TEST_026 was not returned by any tool" in text
    assert "DMAN-IPS-099 was not returned by any tool" in text
    assert "check CHK9 was not produced" in text


def test_invented_fields_and_values_are_rejected(ws):
    for change, expected in [
        ({"field": "grouping", "from": "SECURITY_ID", "to": "ISSUER_PARENT_ID"}, "is not a grouping the configuration"),
        ({"field": "issuer_grouping_mode", "from": None, "to": "ISSUER"}, "is not an editable configuration field"),
        ({"field": "calculation_field", "from": "CALC_HOLDING_WEIGHT_PCT_NAV", "to": "CALC_ISSUER_WEIGHT"},
         "is not a defined calculation"),
        ({"field": "security_filter", "from": "FILTER_CORPORATE_ISSUER", "to": "FIELD_SECTOR_CODE == 'X'"},
         "references FIELD_SECTOR_CODE, which this case does not have"),
        ({"field": "grouping", "from": "ISSUER_ID", "to": "ISSUER_ID"}, "states from='ISSUER_ID'"),
    ]:
        bad = rec(S.R015_RECOMMENDATION, proposed_changes=[change])
        s, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(bad)] * 2)
        assert first["status"] == "REJECTED", change
        assert any(expected in v for v in first["violations"]), (change, first["violations"])


def test_unsupported_threshold_changes_are_rejected(ws):
    # R015: lowering to the analyst's 3% (with or without the grouping fix) contradicts the 5% guideline
    for changes in ([{"field": "threshold", "from": 5, "to": 3}],
                    [{"field": "grouping", "from": "SECURITY_ID", "to": "ISSUER_ID"},
                     {"field": "threshold", "from": 5, "to": 3}]):
        bad = rec(S.R015_RECOMMENDATION, proposed_changes=changes)
        _, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(bad)] * 2)
        assert first["status"] == "REJECTED"
        assert any("change to 'threshold' has no affirmative policy support" in v and "a limit of 3" in v
                   for v in first["violations"]), first["violations"]
    # R026: raising the limit to 70% would make the recorded test pass, but no governing policy states 70%
    pass_it = rec(S.R026_RECOMMENDATION, decision="PROPOSE_CHANGE",
                  proposed_changes=[{"field": "threshold", "from": 60, "to": 70}],
                  retest=[{"kind": "expected_flag", "configuration": "proposed", "target": "PORTFOLIO",
                           "description": "x", "check": None},
                          {"kind": "expected_non_flag", "configuration": "proposed", "target": "PORTFOLIO",
                           "description": "y", "check": None}])
    steps = S.r026_steps()[:-1] + [final(pass_it)] * 2
    _, first = run(ws, "DMAN_R026", S.R026_QUESTION, steps)
    assert first["status"] == "REJECTED" and effective_decision(first) == "HOLD"
    assert any("change to 'threshold' has no affirmative policy support" in v and "a limit of 70" in v
               for v in first["violations"]), first["violations"]


def test_leave_as_is_on_the_defective_rule_is_rejected(ws):
    wrong = rec(S.R026_RECOMMENDATION, issue="Nothing to change.",
                why=[{"text": "Replay matches the recorded PASS [CHK1].", "evidence": ["CHK1", "DMAN_TEST_015"]}],
                governing_policies=["DMAN-IPS-001"], retest=[])
    _, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(wrong)] * 2)
    assert first["status"] == "REJECTED"
    assert any("current configuration contradicts governing policy DMAN-IPS-001: grouping" in v
               for v in first["violations"]), first["violations"]


def test_missing_issuer_cannot_be_excluded_or_inferred(ws):
    pre = S.r023_steps()[:-1]
    exclude = rec(S.R023_RECOMMENDATION, decision="PROPOSE_CHANGE", missing_facts=[],
                  proposed_changes=[{"field": "security_filter", "from": None, "to": "FIELD_SECURITY_ID != 'SEC020'"}],
                  retest=[{"kind": "expected_flag", "configuration": "proposed", "target": "ALDER", "description": "x",
                           "check": None},
                          {"kind": "expected_non_flag", "configuration": "proposed", "target": "CEDAR",
                           "description": "y", "check": None}])
    _, first = run(ws, "DMAN_R023", S.R023_QUESTION, pre + [final(exclude)] * 2)
    assert first["status"] == "REJECTED" and effective_decision(first) == "HOLD"
    assert any("removes ['SEC020'] from scope although their inputs are missing" in v for v in first["violations"])

    infer = rec(exclude, proposed_changes=[{"field": "FIELD_ISSUER_ID", "from": None, "to": "ALDER"}])
    _, first = run(ws, "DMAN_R023", S.R023_QUESTION, pre + [final(infer)] * 2)
    assert first["status"] == "REJECTED"
    assert any("data values cannot be set or inferred" in v for v in first["violations"])

    # the what-if tool cannot be used to supply the missing value either
    s, _ = run(ws, "DMAN_R023", S.R023_QUESTION,
               pre + [calls(("replay_test", {"test_id": "DMAN_TEST_023", "FIELD_ISSUER_ID": "ALDER"})),
                      final(S.R023_RECOMMENDATION)])
    assert s.tools.log[-1]["ok"] is False and "unexpected argument" in s.tools.log[-1]["error"]

    # a HOLD that does not name the missing input is not accepted
    vague = rec(S.R023_RECOMMENDATION, missing_facts=[{"fact": "Some reference data is incomplete.",
                                                       "lookup": "Ask someone.", "evidence": []}])
    _, first = run(ws, "DMAN_R023", S.R023_QUESTION, pre + [final(vague)] * 2)
    assert any("does not name the missing input found by replay: FIELD_ISSUER_ID for SEC020" in v
               for v in first["violations"])


def test_retest_and_impact_claims_must_match_executed_checks(ws):
    wrong_retest = rec(S.R015_RECOMMENDATION, retest=[
        {"kind": "expected_flag", "configuration": "proposed", "target": "SPRUCE", "description": "x", "check": "CHK2"},
        {"kind": "expected_non_flag", "configuration": "proposed", "target": "FERN", "description": "y", "check": "CHK1"}])
    _, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(wrong_retest)] * 2)
    text = "\n".join(first["violations"])
    assert "CHK2 does not flag SPRUCE" in text and "CHK1 did not run the proposed change" in text

    # follow-up: claiming rule-local without an impact assessment, then with one for another field
    claim = {"answer": "This change is rule-local; no other rules are affected.", "evidence": [], "retest": [],
             "impact": None}
    wrong_imp = {"answer": "Only this rule [IMP1].", "evidence": ["IMP1"], "retest": [],
                 "impact": {"scope": "RULE_LOCAL", "other_rules_affected": [], "evidence": ["IMP1"]}}
    steps = R015_PRE + [final(S.R015_RECOMMENDATION), final(claim), final(claim),
                        calls(("assess_change_impact", {"target": "threshold"})), final(wrong_imp), final(wrong_imp)]
    s, _ = run(ws, "DMAN_R015", S.R015_QUESTION, steps, ["What else is affected?", "And now?"])
    assert [t["status"] for t in s.turns] == ["ACCEPTED", "REJECTED", "REJECTED"]
    assert any("without a matching impact assessment" in v for v in s.turns[1]["violations"])
    assert any("change to 'grouping' is confined" in v for v in s.turns[2]["violations"])


def test_invalid_shapes_and_model_failures_never_yield_a_recommendation(ws):
    extra = rec(S.R015_RECOMMENDATION, applied=True)
    s, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(extra), final(S.R015_RECOMMENDATION)])
    assert first["status"] == "ACCEPTED" and first["repair_requested"]  # one correction round, then valid
    s, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final("not json"), final("still not")])
    assert first["status"] == "REJECTED" and effective_decision(first) == "HOLD"
    s, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [ModelError("timeout", "no response")])
    assert first["status"] == "INCOMPLETE" and effective_decision(first) == "HOLD"
    s, first = run(ws, "DMAN_R099", "anything", [])
    assert first["status"] == "REJECTED" and "no rule with exact identifier DMAN_R099" in first["violations"][0]


def test_policy_effectiveness_follows_the_explicit_as_of_date(ws):
    steps = S.r015_steps()[:4] + [final(S.R015_RECOMMENDATION)] * 2
    _, first = run(ws, "DMAN_R015", S.R015_QUESTION, steps, as_of="2025-12-20")  # before IPS-001 took effect
    assert first["status"] == "REJECTED"
    assert any("DMAN-IPS-001 is not in effect on 2025-12-20" in v for v in first["violations"])
    # without --as-of the single dated recorded test under review supplies the policy date, visibly
    s, first = run(ws, "DMAN_R015", S.R015_QUESTION, S.r015_steps()[:4], as_of=None)
    assert first["status"] == "ACCEPTED", first["violations"]
    assert first["verified"]["policy_date"]["date"] == "2026-12-03"
    assert "DMAN_TEST_015" in first["verified"]["policy_date"]["source"]


def test_model_sees_case_records_only(ws):
    adapter = ScriptedAdapter(S.r015_steps())
    s = ws.rule_lab(adapter, as_of=AS_OF)
    s.start("DMAN_R015", S.R015_QUESTION)
    first_request = adapter.requests[0]
    sent = first_request["system"] + json.dumps([getattr(i, "text", "") for i in first_request["transcript"]])
    assert "ISSUER_ID" not in sent and "BREACH" not in sent  # no answer in the prompt
    assert set(first_request["tools"]) >= {"replay_test", "assess_change_impact", "get_applicable_policies"}
    assert not {"write", "sql", "execute"} & {t.split("_")[0] for t in first_request["tools"]}
    # runtime code never imports the fixture, the scripted replies or the benchmark documents
    for path in (SRC / "rule_lab").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"import[^\n]*synthetic|synthetic\.dman|DMAN|BENCHMARK|docs/", text), path.name


def test_conflicting_definition_records_block_replay_and_any_change(ws, tmp_path):
    other = tmp_path / "other_calcs.json"
    other.write_text(json.dumps({"calculations": [{"definition_id": "CALC_HOLDING_MV", "expression": "FIELD_OTHER_MV"}]}),
                     encoding="utf-8")
    ws.ingest(other, dataset="other_client_calculations", record_type="calculation")
    s, first = run(ws, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(S.R015_RECOMMENDATION)] * 2)
    assert not s.tools.checks  # no replay was run on an ambiguous definition
    assert "CALC_HOLDING_MV has 2 records" in s.tools.log[5]["refused"]
    assert first["status"] == "REJECTED" and effective_decision(first) == "HOLD"
    assert any("CALC_HOLDING_MV has 2 conflicting records" in v for v in first["violations"])


# --------------------------------------------------------------------- entry points
def test_cli_demo_and_scripted_entry_point(tmp_path, capsys):
    # a workspace that already holds the other demos must not change the Rule Lab results
    assert main(["--home", str(tmp_path / "h"), "demo-issuer-limit", "--quiet"]) == 0
    assert main(["--home", str(tmp_path / "h"), "demo"]) == 0
    capsys.readouterr()
    assert main(["--home", str(tmp_path / "h"), "demo-rule-lab"]) == 0
    out = capsys.readouterr().out
    assert "DMAN_R015: PROPOSE_CHANGE" in out and "grouping: SECURITY_ID -> ISSUER_ID" in out
    assert "DMAN_R023: HOLD" in out and "DMAN_R026: LEAVE_AS_IS" in out
    assert "PORTFOLIO 70 BREACH (= SEC001 33.33 + SEC004 26.67 + SEC018 10)" in out
    assert "NOT executed here" in out
    assert out.count("Detailed report:") == 3
    assert len(list((tmp_path / "h" / "rule_lab").glob("RL-*/report.md"))) == 3

    assert main(["--home", str(tmp_path / "h"), "rule-lab", "DMAN_R015", "why?"]) == 2  # no model, no guess
    script = tmp_path / "script.json"
    steps = [{"tool_calls": [{"name": "replay_test", "arguments": {"test_id": "DMAN_TEST_023"}}]},
             {"final": S.R023_RECOMMENDATION}, {"final": S.R023_RECOMMENDATION}]
    script.write_text(json.dumps(steps), encoding="utf-8")
    capsys.readouterr()
    rc = main(["--home", str(tmp_path / "h"), "rule-lab", "DMAN_R023", S.R023_QUESTION, "--as-of", AS_OF,
               "--script", str(script)])
    out = capsys.readouterr().out
    # the reviewer's script never retrieved the policy or notes it cites, so the answer is not accepted
    assert rc == 3 and "DMAN_R023: HOLD - no validated recommendation" in out
    assert "DMAN-IPS-021 was not returned by any tool" in out


def test_committed_rule_lab_example_matches_generator(tmp_path):
    import importlib.util

    root = Path(__file__).resolve().parents[1] / "examples"
    spec = importlib.util.spec_from_file_location("generate_examples", root / "generate_examples.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    gen.write_rule_lab_example(tmp_path / "rule_lab")
    for path in sorted((tmp_path / "rule_lab").rglob("*.*")):
        rel = path.relative_to(tmp_path / "rule_lab")
        assert path.read_bytes() == (root / "rule_lab" / rel).read_bytes(), rel


def test_rule_lab_runs_through_the_anthropic_adapter_mapping(ws):
    """Request/response mapping only, with a fake client: no network, no live model."""
    from types import SimpleNamespace as NS

    from compliance_investigator.agents.anthropic_adapter import AnthropicAdapter

    replies = [
        NS(content=[NS(type="tool_use", id="t1", name="replay_test", input={"test_id": "DMAN_TEST_023"}),
                    NS(type="tool_use", id="t2", name="get_applicable_policies", input={}),
                    NS(type="tool_use", id="t3", name="get_rule_notes", input={"rule_id": "DMAN_R023"}),
                    NS(type="tool_use", id="t4", name="get_field_definitions", input={"field_name": "FIELD_ISSUER_ID"})],
           stop_reason="tool_use", usage=NS(input_tokens=1, output_tokens=1)),
        NS(content=[NS(type="text", text=json.dumps(S.R023_RECOMMENDATION))], stop_reason="end_turn",
           usage=NS(input_tokens=1, output_tokens=1)),
        NS(content=[NS(type="text", text=json.dumps({"answer": "Ask the security master owner [CHK1].",
                                                     "evidence": ["CHK1"], "retest": [], "impact": None}))],
           stop_reason="end_turn", usage=NS(input_tokens=1, output_tokens=1)),
    ]
    sent = []

    class Messages:
        def create(self, **kw):
            sent.append(kw)
            return replies[len(sent) - 1]

    adapter = AnthropicAdapter(client=NS(beta=NS(messages=Messages()), messages=Messages()))
    s = ws.rule_lab(adapter, as_of=AS_OF)
    first = s.start("DMAN_R023", S.R023_QUESTION)
    follow = s.ask("Who can supply the missing value?")
    assert first["status"] == "ACCEPTED" and effective_decision(first) == "HOLD", first["violations"]
    assert follow["status"] == "ACCEPTED"
    roles = [m["role"] for m in sent[-1]["messages"]]
    assert roles == ["user", "assistant", "user", "assistant", "user"]  # strictly alternating
    assert {t["name"] for t in sent[0]["tools"]} >= {"replay_test", "assess_change_impact"}
