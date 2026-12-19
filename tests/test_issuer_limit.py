"""Issuer-concentration limits: issuer totals, exact boundaries, missing inputs and the threshold review of a
limit rule whose operator lives in its expression.

Fictional fixtures only (invented portfolio, issuers, policy and amounts). Each behavior is shown from both
sides. Nothing here refers to a case id or an answer key."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from compliance_investigator.cli import main
from compliance_investigator.expressions.evaluator import Definitions, RuleConfig, evaluate_rule
from compliance_investigator.investigation.threshold_review import extract_statements
from compliance_investigator.investigation.validation import check_scenarios
from compliance_investigator.models.investigation import BlockerType
from compliance_investigator.reporting.markdown import render_markdown
from compliance_investigator.service import Workspace
from compliance_investigator.synthetic import issuer_limit as demo

CALCS = {"CALC_POSITION_MV": "FIELD_POSITION_VALUE",
         "CALC_POSITION_WEIGHT_PCT_NAV": "CALC_POSITION_MV / FIELD_PORTFOLIO_NAV * 100"}
DEFS = Definitions(calculation=CALCS.get, filter=lambda _: None, reference_list=lambda _: None)


def limit(pct: float) -> RuleConfig:
    return RuleConfig("CALC_POSITION_WEIGHT_PCT_NAV", None, "<=", pct, aggregation="SUM", grouping="ISSUER")


def pos(pid, issuer, value):
    p = {"position_id": pid, "FIELD_POSITION_VALUE": value}
    if issuer is not None:
        p["FIELD_ISSUER_ID"] = issuer
    return p


def scenario(*positions, nav=1_000_000):
    return {"portfolio": {} if nav is None else {"FIELD_PORTFOLIO_NAV": nav}, "positions": list(positions)}


# ---------------------------------------------------------------- evaluator
def test_issuer_total_decides_not_each_position():
    sc = scenario(pos("P1", "ISS_X", 30_000), pos("P2", "ISS_X", 30_000))
    old, new = evaluate_rule(limit(7), sc, DEFS), evaluate_rule(limit(5), sc, DEFS)
    assert (old.outcome, new.outcome) == ("PASS", "BREACH")
    (g,) = new.groups
    assert g.key == "ISS_X" and g.value == pytest.approx(6.0) and g.compliant is False
    assert g.contributions == [("P1", pytest.approx(3.0)), ("P2", pytest.approx(3.0))]
    trace = "\n".join(new.trace)
    assert "CALC_POSITION_WEIGHT_PCT_NAV = FIELD_POSITION_VALUE / FIELD_PORTFOLIO_NAV * 100" in trace
    assert "P1 [FIELD_ISSUER_ID=ISS_X]: 30,000 / 1,000,000 * 100 = 3" in trace
    assert "issuer ISS_X: SUM(P1 3, P2 3) = 6; passes if 6 <= 5 -> BREACH" in trace
    assert "each position alone: P1 3 within the limit, P2 3 within the limit" in trace
    # other side: the same two positions under different issuers do not breach the 5% limit
    split = evaluate_rule(limit(5), scenario(pos("P1", "ISS_X", 30_000), pos("P2", "ISS_Y", 30_000)), DEFS)
    assert split.outcome == "PASS"


def test_exact_boundary_passes_and_just_above_breaches():
    # 35,000 + 35,000 on 1,000,000 is 7.000000000000001 in binary floating point; at the limit it must pass
    at = evaluate_rule(limit(7), scenario(pos("P1", "ISS_X", 35_000), pos("P2", "ISS_X", 35_000)), DEFS)
    assert at.outcome == "PASS"
    assert evaluate_rule(limit(5), scenario(pos("P1", "ISS_X", 20_000), pos("P2", "ISS_X", 30_000)), DEFS).outcome == "PASS"
    # the tolerance is not a margin: one unit of currency above the limit breaches
    above = evaluate_rule(limit(5), scenario(pos("P1", "ISS_X", 20_000), pos("P2", "ISS_X", 30_001)), DEFS)
    assert above.outcome == "BREACH"


def test_missing_nav_is_a_hold_not_a_result():
    sc = scenario(pos("P1", "ISS_X", 30_000), pos("P2", "ISS_X", 30_000), nav=None)
    ev = evaluate_rule(limit(5), sc, DEFS)
    assert ev.outcome == "HOLD" and ev.missing_inputs == ["FIELD_PORTFOLIO_NAV"] and ev.groups == []
    assert "no value is assumed" in "\n".join(ev.trace)
    assert ev.summary().startswith("HOLD (missing input: FIELD_PORTFOLIO_NAV")
    # other side: supplying the NAV gives a computed result
    assert evaluate_rule(limit(5), scenario(pos("P1", "ISS_X", 30_000), pos("P2", "ISS_X", 30_000)), DEFS).outcome == "BREACH"


def test_missing_issuer_is_a_hold_not_a_separate_group():
    ev = evaluate_rule(limit(5), scenario(pos("P1", "ISS_X", 30_000), pos("P2", None, 30_000)), DEFS)
    assert ev.outcome == "HOLD" and ev.missing_inputs == ["FIELD_ISSUER_ID"]
    assert evaluate_rule(limit(5), scenario(pos("P1", "ISS_X", 30_000), pos("P2", "ISS_X", 30_000)), DEFS).outcome == "BREACH"


# ---------------------------------------------------------------- statement reading
def test_boundary_statement_takes_direction_from_the_source():
    def read(text):
        return [(s.amount, s.operator, s.complete) for s in extract_statements("S", text)]

    cap = "No issuer may exceed 5% of NAV."
    assert read(cap + " An issuer at exactly 5% of NAV passes.") == [(5.0, ">", True), (5.0, ">", True)]
    assert read("Issuer exposure at or above 5% of NAV is a breach. An issuer at exactly 5% of NAV breaches.") == [
        (5.0, ">=", True), (5.0, ">=", True)]
    # contradictory boundary: the cap says 5% fires, the boundary says it passes; both are kept for the review
    assert read("Issuer exposure at or above 5% of NAV is a breach. An issuer at exactly 5% of NAV passes.") == [
        (5.0, ">=", True), (5.0, ">", True)]
    # a boundary alone gives no direction (cap or floor), so no operator is guessed
    (alone,) = extract_statements("S", "An issuer at exactly 5% of NAV passes.")
    assert alone.operator is None and not alone.complete and "direction" in alone.problem


# ---------------------------------------------------------------- the demo through the engine
def build_demo(tmp_path: Path, notes=None, rule_over=None) -> tuple[Workspace, list]:
    files = demo.write_issuer_limit_demo(tmp_path / "data")
    if notes is not None or rule_over:
        if notes is not None:
            files["sources.json"].write_text(json.dumps({"notes": notes}), encoding="utf-8")
        if rule_over:
            rules = copy.deepcopy(demo.RULES)
            rules["rules"][0].update(rule_over)
            files["rules.json"].write_text(json.dumps(rules), encoding="utf-8")
    ws = Workspace(tmp_path / "ws")
    assert all(r.status == "IMPORTED" for r in ws.ingest_manifest(files["manifest.json"]))
    ws.engine.clock = lambda: "2026-12-02T00:00:00+00:00"
    scenarios = check_scenarios(json.loads(files["scenarios.json"].read_text(encoding="utf-8")))
    return ws, scenarios


def investigate(tmp_path, notes=None, rule_over=None, scenarios=True):
    ws, sc = build_demo(tmp_path, notes, rule_over)
    try:
        return ws.investigate(demo.RULE_ID, review_date=demo.REVIEW_DATE, scenarios=sc if scenarios else None)
    finally:
        ws.close()


def policy(text, **over):
    note = dict(demo.SOURCES["notes"][0], text=text)
    note.update(over)
    return [note]


def by_scenario(r):
    out = {}
    for v in r.validation_tests:
        if v.basis.startswith("supplied synthetic scenario "):
            sid = v.basis.split()[3]
            out[sid] = {o.label: o for o in v.results}
    return out


def test_demo_proposes_only_the_threshold_and_shows_the_difference(tmp_path):
    r = investigate(tmp_path)
    tr = r.threshold_review
    assert r.status.value == "POSSIBLE_RESOLUTION"
    assert tr.decision.value == "CHANGE_SUPPORTED" and tr.comparison == "LESS_STRICT"
    assert tr.justifying_source_ids == [demo.GOVERNING_SOURCE_ID]
    assert tr.next_step.type == "SUBMIT_CHANGE_FOR_REVIEW" and tr.next_step.source_ids == [demo.GOVERNING_SOURCE_ID]
    assert (tr.configured.operator, tr.target.operator, tr.target.amount) == (">", ">", 5.0)
    (c,) = [c for c in r.proposed_corrections if c.recommended]
    assert [(x.field, x.current, x.proposed) for x in c.changes] == [
        ("threshold", 7.0, 5.0),
        ("expression", "CALC_POSITION_WEIGHT_PCT_NAV <= 7", "CALC_POSITION_WEIGHT_PCT_NAV <= 5")]
    assert "grouping ISSUER" in c.behavioral_impact and "FIELD_PORTFOLIO_NAV" in c.behavioral_impact
    ev = {e.evidence_id: e for e in r.evidence}
    assert any(ev[x].record_id == demo.GOVERNING_SOURCE_ID for x in c.supporting_evidence)
    # the boundary sentence is read as "5% passes", consistent with the cap
    assert all(s.complete and s.value.operator == ">" for s in tr.statements)

    out = by_scenario(r)
    cid = c.correction_id
    assert (out["S1_ISSUER_AT_6_PCT"]["current"].outcome, out["S1_ISSUER_AT_6_PCT"][cid].outcome) == ("PASS", "BREACH")
    assert (out["S2_ISSUER_AT_5_PCT_BOUNDARY"]["current"].outcome, out["S2_ISSUER_AT_5_PCT_BOUNDARY"][cid].outcome) == ("PASS", "PASS")
    for label in ("current", cid):
        hold = out["S3_NAV_MISSING"][label]
        assert hold.outcome == "HOLD" and hold.missing_inputs == ["FIELD_PORTFOLIO_NAV"]
    # the supplied 6% scenario already separates the configurations; no generated scenario is added
    assert len(r.validation_tests) == 3
    s1 = out["S1_ISSUER_AT_6_PCT"][cid]
    assert "issuer ISS_FERN: SUM(P1 3, P2 3) = 6; passes if 6 <= 5 -> BREACH" in s1.calculation

    md = render_markdown(r)
    assert "Portfolio: FIELD_PORTFOLIO_NAV=1,000,000" in md
    assert "Portfolio: no portfolio-level inputs supplied." in md
    assert "| P1 | EQUITY | ISS_FERN | 30,000 | SEC_FERN_ORD |" in md
    assert "passes if 6 <= 7 -> PASS" in md and "passes if 5 <= 5 -> PASS" in md
    assert "HOLD: FIELD_PORTFOLIO_NAV is missing (needed by P1, P2, P3)" in md
    assert "Run one exactly at the target and one just above it" in md


def test_rule_already_at_or_below_the_cap_is_left_alone(tmp_path):
    text = demo.SOURCES["notes"][0]["text"]
    same = investigate(tmp_path / "a", notes=policy(text), rule_over={"threshold": 5, "expression": "CALC_POSITION_WEIGHT_PCT_NAV <= 5"})
    assert same.threshold_review.decision.value == "CONFIGURATION_CORRECT"
    assert not [c for c in same.proposed_corrections if c.recommended]
    stricter = investigate(tmp_path / "b", notes=policy(text), rule_over={"threshold": 4, "expression": "CALC_POSITION_WEIGHT_PCT_NAV <= 4"})
    assert stricter.threshold_review.decision.value == "CONFIGURATION_CORRECT"
    assert stricter.threshold_review.comparison == "STRICTER" and stricter.threshold_review.stricter_allowed is True


def test_exactly_only_requires_the_value_when_the_text_says_so(tmp_path):
    rule4 = {"threshold": 4, "expression": "CALC_POSITION_WEIGHT_PCT_NAV <= 4"}
    boundary = investigate(tmp_path / "a", rule_over=rule4)  # "exactly 5% ... passes" describes the boundary
    assert boundary.threshold_review.decision.value == "CONFIGURATION_CORRECT"
    required = investigate(tmp_path / "b", rule_over=rule4, notes=policy(
        "No single issuer may exceed 5% of NAV. The limit must be set to exactly 5% of NAV, not lower."))
    assert required.threshold_review.decision.value == "CHANGE_SUPPORTED"
    assert required.threshold_review.stricter_allowed is False


def test_contradictory_boundary_in_the_governing_source_holds(tmp_path):
    r = investigate(tmp_path, notes=policy(
        "Issuer exposure at or above 5% of NAV is a breach. An issuer at exactly 5% of NAV passes."))
    tr = r.threshold_review
    assert tr.decision.value == "HOLD" and r.status.value == "NEEDS_INFORMATION"
    assert not [c for c in r.proposed_corrections if c.recommended]
    f = [f for f in r.findings if f.check == "threshold_review" and f.severity == "BLOCKER"]
    assert len(f) == 1 and f[0].blocker_type == BlockerType.CONFLICTING_EVIDENCE


def test_typed_operator_must_agree_with_the_expression(tmp_path):
    agree = investigate(tmp_path / "a", rule_over={"threshold_operator": ">"})
    assert agree.threshold_review.decision.value == "CHANGE_SUPPORTED"
    disagree = investigate(tmp_path / "b", rule_over={"threshold_operator": ">="})  # expression "<= 7" fires above 7
    assert disagree.threshold_review.decision.value == "HOLD"
    assert not [c for c in disagree.proposed_corrections if c.recommended]
    assert any("expression" in m for m in disagree.threshold_review.missing)


def test_without_supplied_scenarios_a_generated_scenario_is_still_built(tmp_path):
    r = investigate(tmp_path, scenarios=False)
    assert r.threshold_review.decision.value == "CHANGE_SUPPORTED"
    assert [v.basis.split(" (")[0] for v in r.validation_tests] == ["generated synthetic scenario"]


# ---------------------------------------------------------------- scenario input checks
@pytest.mark.parametrize("data, message", [
    ({"scenarios": []}, "non-empty"),
    ({"scenarios": [{"scenario_id": "A", "positions": [{"position_id": "P1"}]},
                    {"scenario_id": "A", "positions": [{"position_id": "P1"}]}]}, "duplicate"),
    ({"scenarios": [{"scenario_id": "A", "positions": []}]}, "position"),
    ({"scenarios": [{"scenario_id": "A", "positions": [{"position_id": "P1"}, {"position_id": "P1"}]}]}, "duplicate"),
    ({"scenarios": [{"scenario_id": "A", "positions": [{"position_id": "P1", "FIELD_X": [1, 2]}]}]}, "single value"),
    ({"scenarios": [{"scenario_id": "A", "expected": "PASS", "positions": [{"position_id": "P1"}]}]}, "unknown"),
])
def test_bad_scenarios_are_rejected(data, message):
    with pytest.raises(ValueError, match=message):
        check_scenarios(data)


# ---------------------------------------------------------------- CLI
def test_cli_demo_and_scenarios_flag(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    home = str(tmp_path / "ws")
    assert main(["--home", home, "demo-issuer-limit"]) == 0
    out = capsys.readouterr().out
    assert "POSSIBLE_RESOLUTION" in out and "CHANGE_SUPPORTED" in out and demo.GOVERNING_SOURCE_ID in out
    assert "passes if 6 <= 7 -> PASS" in out and "passes if 6 <= 5 -> BREACH" in out
    assert "HOLD: FIELD_PORTFOLIO_NAV is missing" in out

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"scenarios": [{"scenario_id": "A", "positions": []}]}), encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["--home", home, "investigate", demo.RULE_ID, "--model", "offline", "--scenarios", str(bad)])
    assert exc.value.code == 2
    capsys.readouterr()
    sc = Path(home) / "issuer_limit_demo" / "scenarios.json"
    assert main(["--home", home, "investigate", demo.RULE_ID, "--model", "offline", "--review-date", demo.REVIEW_DATE,
                 "--scenarios", str(sc)]) == 0
    inv_id = capsys.readouterr().out.split(":")[0].strip()
    assert main(["--home", home, "show", inv_id, "--format", "json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    calc = {v["test_id"]: v["results"] for v in shown["validation_tests"]}
    assert calc["VT3"][0]["outcome"] == "HOLD" and calc["VT3"][0]["missing_inputs"] == ["FIELD_PORTFOLIO_NAV"]
    assert any("SUM(P1 3, P2 3) = 6" in line for line in calc["VT1"][1]["calculation"])


def test_currency_code_attaches_to_the_number_after_it_when_one_follows():
    def read(text):
        return [(s.amount, s.unit, s.operator) for s in extract_statements("S", text)]

    assert read("Alerts fire for payments at or above Tier 1 USD 5,000,000.") == [(5_000_000.0, "USD", ">=")]
    # other side: a trailing code with no number after it still belongs to the number before it
    assert read("Alerts fire for payments of 5,000 USD or more.") == [(5000.0, "USD", ">=")]


# ---------------------------------------------------------------- blank issuer ids (offline CLI, end to end)
_ABSENT = object()


def _cli_issuer_run(tmp_path, capsys, second_issuer, p2_value=30_000):
    """Through the CLI: ingest the demo rule set to a 5% issuer cap, then evaluate one scenario with P1
    $30,000 on ISS_FERN and P2 on ``second_issuer`` (absent, null, blank or named), NAV $1,000,000."""
    home = str(tmp_path / "ws")
    files = demo.write_issuer_limit_demo(tmp_path / "data")
    rules = copy.deepcopy(demo.RULES)
    rules["rules"][0].update(threshold=5, expression="CALC_POSITION_WEIGHT_PCT_NAV <= 5")
    files["rules.json"].write_text(json.dumps(rules), encoding="utf-8")
    p2 = {"position_id": "P2", "FIELD_ASSET_CLASS": "EQUITY", "FIELD_POSITION_VALUE": p2_value}
    if second_issuer is not _ABSENT:
        p2["FIELD_ISSUER_ID"] = second_issuer
    sc = tmp_path / "sc.json"
    sc.write_text(json.dumps({"scenarios": [{"scenario_id": "S", "portfolio": {"FIELD_PORTFOLIO_NAV": 1_000_000},
                                             "positions": [{"position_id": "P1", "FIELD_ASSET_CLASS": "EQUITY",
                                                            "FIELD_ISSUER_ID": "ISS_FERN", "FIELD_POSITION_VALUE": 30_000},
                                                           p2]}]}), encoding="utf-8")
    assert main(["--home", home, "ingest", str(files["manifest.json"]), "--manifest"]) == 0
    assert main(["--home", home, "investigate", demo.RULE_ID, "--model", "offline", "--scenarios", str(sc)]) == 0
    return home


def _current_result(home, capsys):
    capsys.readouterr()
    assert main(["--home", home, "investigations"]) == 0
    inv_id = capsys.readouterr().out.split()[0]
    assert main(["--home", home, "show", inv_id, "--format", "json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    (vt,) = [v for v in shown["validation_tests"] if v["basis"].startswith("supplied synthetic scenario S ")]
    (cur,) = [o for o in vt["results"] if o["label"] == "current"]
    return cur


@pytest.mark.parametrize("second_issuer", ["", "   ", "\t \n", None, _ABSENT], ids=["empty", "spaces", "whitespace", "null", "absent"])
def test_cli_blank_issuer_id_is_a_hold_not_a_pass(tmp_path, capsys, monkeypatch, second_issuer):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    cur = _current_result(_cli_issuer_run(tmp_path, capsys, second_issuer), capsys)
    assert cur["outcome"] == "HOLD", cur
    assert cur["missing_inputs"] == ["FIELD_ISSUER_ID"]
    assert any("FIELD_ISSUER_ID is missing (needed by P2)" in line for line in cur["calculation"])
    assert "PASS" not in cur["detail"] and not any("issuer :" in line or "issuer  " in line for line in cur["calculation"])


@pytest.mark.parametrize("second_issuer, p2_value, outcome, total", [
    ("ISS_FERN", 30_000, "BREACH", "= 6;"),  # same issuer: 3% + 3% = 6% breaches the 5% cap
    ("ISS_FERN", 20_000, "PASS", "= 5;"),    # exactly 5% passes
    ("ISS_ALDER", 30_000, "PASS", "= 3;"),   # different issuers: each 3%, valid grouping unchanged
])
def test_cli_named_issuers_still_group_and_aggregate(tmp_path, capsys, monkeypatch, second_issuer, p2_value, outcome, total):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    cur = _current_result(_cli_issuer_run(tmp_path, capsys, second_issuer, p2_value), capsys)
    assert cur["outcome"] == outcome and cur["missing_inputs"] == []
    assert any(line.startswith("issuer ISS_FERN: SUM(") and total in line for line in cur["calculation"])


# ---------------------------------------------------------------- portfolio NAV scope (offline CLI, end to end)
def _cli_scenario(tmp_path, capsys, portfolio, positions):
    """Through the CLI: the demo rule set to a 5% issuer cap, one supplied scenario; returns the current
    configuration's saved result."""
    home = str(tmp_path / "ws")
    files = demo.write_issuer_limit_demo(tmp_path / "data")
    rules = copy.deepcopy(demo.RULES)
    rules["rules"][0].update(threshold=5, expression="CALC_POSITION_WEIGHT_PCT_NAV <= 5")
    files["rules.json"].write_text(json.dumps(rules), encoding="utf-8")
    sc = tmp_path / "sc.json"
    sc.write_text(json.dumps({"scenarios": [{"scenario_id": "S", "portfolio": portfolio, "positions": positions}]}),
                  encoding="utf-8")
    assert main(["--home", home, "ingest", str(files["manifest.json"]), "--manifest"]) == 0
    assert main(["--home", home, "investigate", demo.RULE_ID, "--model", "offline", "--scenarios", str(sc)]) == 0
    return _current_result(home, capsys)


def _p(pid, value, issuer="ISS_FERN", **extra):
    p = {"position_id": pid, "FIELD_ASSET_CLASS": "EQUITY", "FIELD_POSITION_VALUE": value}
    if issuer is not _ABSENT:
        p["FIELD_ISSUER_ID"] = issuer
    p.update(extra)
    return p


NAV_1M = {"FIELD_PORTFOLIO_NAV": 1_000_000}


@pytest.mark.parametrize("portfolio, positions, outcome, missing, conflicting", [
    # same issuer, 3% + 3% = 6% on the portfolio NAV: breaches the 5% cap
    (NAV_1M, [_p("P1", 30_000), _p("P2", 30_000)], "BREACH", [], []),
    # $2m NAV on one position only would make it 3% + 1.5% = 4.5% (a pass); it conflicts, so HOLD
    (NAV_1M, [_p("P1", 30_000), _p("P2", 30_000, FIELD_PORTFOLIO_NAV=2_000_000)], "HOLD", [], ["FIELD_PORTFOLIO_NAV"]),
    # a position copy equal to the portfolio NAV is consistent: the normal 6% breach
    (NAV_1M, [_p("P1", 30_000), _p("P2", 30_000, FIELD_PORTFOLIO_NAV=1_000_000)], "BREACH", [], []),
    # no portfolio NAV: position-level NAV must not stand in for it
    ({}, [_p("P1", 30_000, FIELD_PORTFOLIO_NAV=1_000_000), _p("P2", 30_000, FIELD_PORTFOLIO_NAV=1_000_000)],
     "HOLD", ["FIELD_PORTFOLIO_NAV"], []),
    ({}, [_p("P1", 30_000), _p("P2", 30_000, FIELD_PORTFOLIO_NAV=2_000_000)], "HOLD", ["FIELD_PORTFOLIO_NAV"], []),
    # exactly 5% still passes
    (NAV_1M, [_p("P1", 20_000), _p("P2", 30_000)], "PASS", [], []),
    # blank issuer id still holds
    (NAV_1M, [_p("P1", 30_000), _p("P2", 30_000, issuer="  ")], "HOLD", ["FIELD_ISSUER_ID"], []),
], ids=["breach-6pct", "conflicting-position-nav", "consistent-position-nav", "nav-only-on-positions",
        "nav-on-one-position", "exact-5pct", "blank-issuer"])
def test_cli_portfolio_nav_comes_only_from_the_portfolio(tmp_path, capsys, monkeypatch, portfolio, positions, outcome,
                                                          missing, conflicting):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    cur = _cli_scenario(tmp_path, capsys, portfolio, positions)
    assert cur["outcome"] == outcome, cur
    assert cur["missing_inputs"] == missing
    assert cur.get("conflicting_inputs", []) == conflicting
    calc = "\n".join(cur["calculation"])
    if outcome != "HOLD":
        assert "/ 1,000,000 * 100" in calc and "2,000,000" not in calc  # the portfolio NAV is the denominator
    for field in missing + conflicting:
        assert field in cur["detail"] and field in calc
    if conflicting:
        assert "P2" in calc and "2,000,000" in calc and "1,000,000" in calc
    if portfolio == {} and any("FIELD_PORTFOLIO_NAV" in p for p in positions):
        assert "position-level" in calc


def test_ordinary_fields_still_resolve_from_the_position_first():
    # an ordinary field on both levels: the position's value wins, as before (here it decides the filter)
    cfg = RuleConfig("CALC_POSITION_WEIGHT_PCT_NAV", "FIELD_ASSET_CLASS == 'EQUITY'", "<=", 5, aggregation="SUM", grouping="ISSUER")
    sc = {"portfolio": {"FIELD_PORTFOLIO_NAV": 1_000_000, "FIELD_ASSET_CLASS": "BOND"},
          "positions": [dict(pos("P1", "ISS_X", 30_000), FIELD_ASSET_CLASS="EQUITY"),
                        dict(pos("P2", "ISS_X", 30_000), FIELD_ASSET_CLASS="EQUITY")]}
    assert evaluate_rule(cfg, sc, DEFS).outcome == "BREACH"


def test_position_copy_of_a_portfolio_field_the_formula_does_not_read_is_ignored():
    # FIELD_PORTFOLIO_TOTAL_MV is not in the NAV formula, so a differing copy on a position changes nothing
    sc = scenario(dict(pos("P1", "ISS_X", 30_000), FIELD_PORTFOLIO_TOTAL_MV=9), pos("P2", "ISS_X", 30_000))
    sc["portfolio"]["FIELD_PORTFOLIO_TOTAL_MV"] = 1_200_000
    ev = evaluate_rule(limit(5), sc, DEFS)
    assert ev.outcome == "BREACH" and ev.conflicting_inputs == []
