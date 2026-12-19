"""Threshold review against typed authoritative sources.

Fresh synthetic fixtures (invented identifiers, amounts and wording). Each decision is shown from both
sides: the same setup with one input changed must flip the outcome. There is no case-specific logic."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from compliance_investigator.agents import ScriptedAdapter
from compliance_investigator.agents.base import ModelError
from compliance_investigator.cli import main
from compliance_investigator.investigation.threshold_review import compare, extract_statements
from compliance_investigator.models.investigation import BlockerType
from compliance_investigator.reporting.markdown import render_markdown
from compliance_investigator.service import Workspace

RULE = "TRV-RULE-9"
REVIEW = "2026-06-30"
TARGET_TEXT = "Under this standard, alerts must fire for outbound transfers of CHF 4,200 or more."


def rule_row(**over):
    row = {"rule_id": RULE, "rule_name": "Large outbound transfer alert", "description": "Alert on large outbound transfers.",
           "status": "Active", "threshold": 5000, "threshold_operator": ">=", "currency": "CHF", "lookback_days": 3}
    row.update(over)
    return {k: v for k, v in row.items() if v is not None}


def source(sid, text=TARGET_TEXT, authority="AUTHORITATIVE", status="IN_EFFECT", effective="2026-01-01", **over):
    row = {"note_id": sid, "rule_id": RULE, "date": "2025-12-01", "text": text, "authority": authority,
           "status": status, "effective_date": effective}
    row.update(over)
    return {k: v for k, v in row.items() if v is not None}


def build(tmp_path: Path, rule: dict, sources: list[dict]) -> Workspace:
    ws = Workspace(tmp_path / "ws")
    (tmp_path / "rules.json").write_text(json.dumps({"rules": [rule]}), encoding="utf-8")
    assert ws.ingest(tmp_path / "rules.json", dataset="trv_rules", record_type="rule").status == "IMPORTED"
    if sources:
        (tmp_path / "sources.json").write_text(json.dumps({"notes": sources}), encoding="utf-8")
        assert ws.ingest(tmp_path / "sources.json", dataset="trv_sources", record_type="note").status == "IMPORTED"
    ws.engine.clock = lambda: "2026-07-01T00:00:00+00:00"
    return ws


def run(tmp_path, rule, sources, review_date=REVIEW):
    ws = build(tmp_path, rule, sources)
    try:
        return ws.investigate(RULE, "Requester asks whether the alert threshold is right.", review_date=review_date)
    finally:
        ws.close()


def recommended(r):
    return [c for c in r.proposed_corrections if c.recommended]


def assert_hold(r, gap, next_type, ids):
    tr = r.threshold_review
    assert tr.decision.value == "HOLD"
    assert r.status.value == "NEEDS_INFORMATION" and not recommended(r)
    assert tr.missing, "a hold must say what is missing"
    assert tr.next_step.type == next_type
    assert set(ids) <= set(tr.next_step.source_ids), tr.next_step
    f = [f for f in r.findings if f.check == "threshold_review" and f.severity == "BLOCKER"]
    assert len(f) == 1 and f[0].blocker_type == BlockerType(gap)
    return tr


# ---------------------------------------------------------------- supported change vs correct configuration
def test_less_sensitive_rule_gets_supported_change(tmp_path):
    r = run(tmp_path, rule_row(threshold=5000), [source("POL-77.a")])
    tr = r.threshold_review
    assert tr.decision.value == "CHANGE_SUPPORTED" and tr.comparison == "LESS_STRICT"
    assert r.status.value == "POSSIBLE_RESOLUTION"
    (c,) = recommended(r)
    assert tr.correction_id == c.correction_id
    assert [(x.field, x.current, x.proposed) for x in c.changes] == [("threshold", 5000.0, 4200.0)]
    assert [(x.parameter, x.current, x.proposed) for x in tr.recommended_change] == [("threshold", 5000.0, 4200.0)]
    # original source ids, unchanged, in the decision and the next step
    assert tr.justifying_source_ids == ["POL-77.a"]
    assert tr.next_step.type == "SUBMIT_CHANGE_FOR_REVIEW" and tr.next_step.source_ids == ["POL-77.a"]
    ev = {e.evidence_id: e for e in r.evidence}
    assert any(ev[x].record_id == "POL-77.a" for x in c.supporting_evidence)
    assert "lookback_days" in tr.not_reviewed  # parameters outside the review are named, not silently passed


def test_equal_rule_is_correct_configuration(tmp_path):
    r = run(tmp_path, rule_row(threshold=4200), [source("POL-77.a")])
    tr = r.threshold_review
    assert tr.decision.value == "CONFIGURATION_CORRECT" and tr.comparison == "EQUAL"
    assert r.status.value == "NO_SUPPORTED_RESOLUTION" and not r.proposed_corrections
    assert tr.justifying_source_ids == ["POL-77.a"] and tr.next_step.type == "NO_CHANGE_NEEDED"
    assert tr.next_step.source_ids == ["POL-77.a"] and "POL-77.a" in r.status_rationale


# ---------------------------------------------------------------- stricter is allowed unless the text forbids it
def test_stricter_threshold_is_not_a_defect(tmp_path):
    r = run(tmp_path, rule_row(threshold=3000), [source("POL-77.a")])
    tr = r.threshold_review
    assert tr.decision.value == "CONFIGURATION_CORRECT" and tr.comparison == "STRICTER" and tr.stricter_allowed
    assert r.status.value == "NO_SUPPORTED_RESOLUTION" and not recommended(r)
    assert not [f for f in r.findings if f.severity == "BLOCKER"]


def test_stricter_threshold_is_changed_when_text_requires_exact_value(tmp_path):
    text = "Alerts must fire for outbound transfers of CHF 4,200 or more; the rule must not be more sensitive than this."
    r = run(tmp_path, rule_row(threshold=3000), [source("POL-77.a", text)])
    tr = r.threshold_review
    assert tr.decision.value == "CHANGE_SUPPORTED" and tr.comparison == "STRICTER" and tr.stricter_allowed is False
    assert [(x.parameter, x.proposed) for x in tr.recommended_change] == [("threshold", 4200.0)]


def test_operator_alone_decides_strictness_at_equal_amount(tmp_path):
    # ">" at the target amount misses the case "exactly CHF 4,200", so it is less sensitive than ">="
    r = run(tmp_path / "a", rule_row(threshold=4200, threshold_operator=">"), [source("POL-77.a")])
    assert r.threshold_review.decision.value == "CHANGE_SUPPORTED"
    assert [(x.parameter, x.current, x.proposed) for x in r.threshold_review.recommended_change] == [
        ("threshold_operator", ">", ">=")]
    text = "Alerts fire when an outbound transfer exceeds CHF 4,200."
    r = run(tmp_path / "b", rule_row(threshold=4200, threshold_operator=">="), [source("POL-77.a", text)])
    assert r.threshold_review.decision.value == "CONFIGURATION_CORRECT" and r.threshold_review.comparison == "STRICTER"


def test_compare_both_directions():
    assert compare((90.0, ">="), (100.0, ">=")) == "STRICTER"
    assert compare((110.0, ">="), (100.0, ">=")) == "LESS_STRICT"
    assert compare((12.0, "<="), (10.0, "<=")) == "STRICTER"  # fires below 12 covers everything below 10
    assert compare((8.0, "<="), (10.0, "<=")) == "LESS_STRICT"
    assert compare((10.0, "<"), (10.0, "<=")) == "LESS_STRICT"
    assert compare((10.0, ">="), (10.0, "<=")) is None


# ---------------------------------------------------------------- authority, status and effective date
def test_non_authoritative_source_cannot_set_target(tmp_path):
    r = run(tmp_path, rule_row(), [source("TKT-311", authority="INFORMAL", status="OPEN")])
    tr = assert_hold(r, "MISSING_AUTHORITATIVE_TARGET", "PROVIDE_AUTHORITATIVE_EVIDENCE", ["TKT-311"])
    (sa,) = tr.sources
    assert sa.source_id == "TKT-311" and sa.role == "NOT_USED" and "INFORMAL" in sa.reason
    assert tr.target is None


def test_informal_request_is_listed_but_does_not_override_authority(tmp_path):
    r = run(tmp_path, rule_row(threshold=4200), [
        source("POL-77.a"), source("MAIL-5", "Please flag transfers at or above CHF 2,500.", authority="INFORMAL", status="FINAL")])
    tr = r.threshold_review
    assert tr.decision.value == "CONFIGURATION_CORRECT" and tr.justifying_source_ids == ["POL-77.a"]
    assert {s.source_id: s.role for s in tr.sources} == {"MAIL-5": "NOT_USED", "POL-77.a": "CURRENT_TARGET"}


@pytest.mark.parametrize("status,phrase", [("SUPERSEDED", "no longer governs"), ("PENDING_SIGNATURE", "not in force"),
                                           ("FINAL", "not recognized as in force")])
def test_source_status_must_say_in_force(tmp_path, status, phrase):
    r = run(tmp_path, rule_row(), [source("POL-77.a", status=status)])
    tr = assert_hold(r, "MISSING_AUTHORITATIVE_TARGET", "PROVIDE_AUTHORITATIVE_EVIDENCE", ["POL-77.a"])
    assert phrase in tr.sources[0].reason


def test_superseded_source_does_not_conflict_with_current_one(tmp_path):
    old = source("POL-77.old", "Alerts fire for outbound transfers of CHF 6,000 or more.", status="SUPERSEDED",
                 effective="2024-01-01")
    r = run(tmp_path, rule_row(threshold=5000), [old, source("POL-77.a")])
    assert r.threshold_review.decision.value == "CHANGE_SUPPORTED"
    assert r.threshold_review.justifying_source_ids == ["POL-77.a"]


def test_two_in_force_targets_are_contradictory(tmp_path):
    other = source("POL-91", "Alerts fire for outbound transfers of CHF 6,000 or more.", effective="2025-06-01")
    r = run(tmp_path, rule_row(threshold=5000), [other, source("POL-77.a")])
    tr = assert_hold(r, "CONFLICTING_EVIDENCE", "RESOLVE_CONFLICT", ["POL-77.a", "POL-91"])
    assert "not assumed to supersede" in tr.reason


def test_future_dated_target_holds_until_effective(tmp_path):
    r = run(tmp_path, rule_row(threshold=5000), [source("POL-77.a", effective="2026-09-01")])
    tr = assert_hold(r, "NOT_YET_EFFECTIVE", "WAIT_FOR_EFFECTIVE_DATE", ["POL-77.a"])
    assert "2026-09-01" in tr.next_step.action and tr.sources[0].role == "FUTURE_TARGET"


def test_same_target_applies_once_review_date_reaches_it(tmp_path):
    r = run(tmp_path, rule_row(threshold=5000), [source("POL-77.a", effective="2026-09-01")], review_date="2026-09-01")
    assert r.threshold_review.decision.value == "CHANGE_SUPPORTED"


def test_current_target_decides_and_future_target_is_scheduled(tmp_path):
    later = source("POL-77.b", "Alerts fire for outbound transfers of CHF 3,600 or more.", effective="2026-10-01")
    r = run(tmp_path, rule_row(threshold=4200), [source("POL-77.a"), later])
    tr = r.threshold_review
    assert tr.decision.value == "CONFIGURATION_CORRECT" and tr.justifying_source_ids == ["POL-77.a"]
    assert tr.next_step.type == "WAIT_FOR_EFFECTIVE_DATE" and "2026-10-01" in tr.next_step.action
    assert set(tr.next_step.source_ids) == {"POL-77.a", "POL-77.b"}
    assert any("future authoritative target" in f.statement for f in r.findings)


def test_missing_or_unreadable_effective_date_is_not_assumed(tmp_path):
    r = run(tmp_path / "a", rule_row(), [source("POL-77.a", effective=None)])
    assert "no effective date" in assert_hold(r, "MISSING_AUTHORITATIVE_TARGET", "PROVIDE_AUTHORITATIVE_EVIDENCE", []).sources[0].reason
    r = run(tmp_path / "b", rule_row(), [source("POL-77.a", effective="early next year")])
    assert "not a readable date" in r.threshold_review.sources[0].reason


def test_no_review_date_means_no_decision(tmp_path):
    r = run(tmp_path, rule_row(), [source("POL-77.a")], review_date=None)
    assert_hold(r, "MISSING_AUTHORITATIVE_TARGET", "PROVIDE_REVIEW_DATE", [])


# ---------------------------------------------------------------- unambiguous target required
@pytest.mark.parametrize("text,problem", [
    ("The alert threshold for outbound transfers is CHF 4,200.", "no operator"),
    ("Alerts fire for outbound transfers of 4,200 or more.", "no explicit unit"),
    ("Alerts must not exceed CHF 4,200 per day.", "negated"),
])
def test_incomplete_statement_withholds_recommendation(tmp_path, text, problem):
    r = run(tmp_path, rule_row(threshold=5000), [source("POL-77.a", text)])
    tr = assert_hold(r, "MISSING_AUTHORITATIVE_TARGET", "CLARIFY_TARGET", ["POL-77.a"])
    assert any(problem in m for m in tr.missing), tr.missing


def test_several_thresholds_in_one_source_are_ambiguous(tmp_path):
    text = "Alerts fire at CHF 4,200 or more for personal accounts and at CHF 9,500 or more for business accounts."
    r = run(tmp_path, rule_row(threshold=5000), [source("POL-77.a", text)])
    tr = assert_hold(r, "CONFLICTING_EVIDENCE", "RESOLVE_CONFLICT", ["POL-77.a"])
    assert "within one source" in tr.reason


def test_authoritative_source_without_threshold_statement(tmp_path):
    r = run(tmp_path, rule_row(), [source("POL-77.a", "Outbound transfers are reviewed by the operations team.")])
    assert_hold(r, "MISSING_AUTHORITATIVE_TARGET", "PROVIDE_AUTHORITATIVE_EVIDENCE", ["POL-77.a"])


def test_different_currency_is_not_converted(tmp_path):
    text = "Alerts must fire for outbound transfers of EUR 4,200 or more."
    r = run(tmp_path, rule_row(threshold=5000), [source("POL-77.a", text)])
    tr = assert_hold(r, "MISSING_AUTHORITATIVE_TARGET", "CLARIFY_TARGET", ["POL-77.a"])
    assert "No conversion is assumed" in tr.reason


def test_rule_without_operator_cannot_be_compared(tmp_path):
    r = run(tmp_path, rule_row(threshold_operator=None), [source("POL-77.a")])
    tr = assert_hold(r, "MISSING_AUTHORITATIVE_TARGET", "PROVIDE_RULE_CONFIGURATION", ["POL-77.a"])
    assert tr.target is not None and tr.target.amount == 4200.0  # the target is reported even though no decision is made


def test_conflict_with_threshold_derived_from_rule_records(tmp_path):
    rule = rule_row(threshold=5000, threshold_unit="currency",
                    description="Alert on large outbound transfers; the threshold is 6,000.")
    r = run(tmp_path, rule, [source("POL-77.a")])
    assert_hold(r, "CONFLICTING_EVIDENCE", "RESOLVE_CONFLICT", ["POL-77.a"])


# ---------------------------------------------------------------- scope and presentation
def test_path_is_inactive_without_typed_review_data(tmp_path):
    plain = {"note_id": "N-1", "rule_id": RULE, "text": TARGET_TEXT}
    r = run(tmp_path, rule_row(threshold_operator=None), [plain])
    assert r.threshold_review is None
    assert not [f for f in r.findings if f.check == "threshold_review"]


def test_report_and_json_carry_the_review(tmp_path):
    r = run(tmp_path, rule_row(threshold=5000), [source("POL-77.a")])
    md = render_markdown(r)
    assert "## Threshold review" in md and "POL-77.a" in md and "SUBMIT_CHANGE_FOR_REVIEW" in md
    data = json.loads(r.model_dump_json())
    assert data["threshold_review"]["justifying_source_ids"] == ["POL-77.a"]


def test_failed_model_run_withholds_the_threshold_decision(tmp_path):
    ws = build(tmp_path, rule_row(threshold=5000), [source("POL-77.a")])
    try:
        offline = ws.investigate(RULE, review_date=REVIEW)
        failed = ws.investigate(RULE, adapter=ScriptedAdapter([ModelError("connection", "refused")]), review_date=REVIEW)
    finally:
        ws.close()
    assert offline.threshold_review.decision.value == "CHANGE_SUPPORTED"
    tr = failed.threshold_review
    assert failed.status.value == "INVESTIGATING" and not recommended(failed)
    assert tr.decision.value == "HOLD" and not tr.recommended_change and tr.next_step.source_ids == ["POL-77.a"]


def test_cli_review_date(tmp_path, capsys):
    ws = build(tmp_path, rule_row(threshold=5000), [source("POL-77.a")])
    ws.close()
    home = str(tmp_path / "ws")
    with pytest.raises(SystemExit) as exc:
        main(["--home", home, "investigate", RULE, "--review-date", "30/06/2026"])
    assert exc.value.code == 2
    capsys.readouterr()
    assert main(["--home", home, "investigate", RULE, "--model", "offline", "--review-date", REVIEW]) == 0
    out = capsys.readouterr().out
    assert "CHANGE_SUPPORTED" in out and "POL-77.a" in out
    inv_id = out.split(":")[0].strip()
    assert main(["--home", home, "show", inv_id, "--format", "json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["threshold_review"]["review_date"] == REVIEW


# ---------------------------------------------------------------- statement reading
def test_statement_reading_is_conservative():
    def read(text):
        return [(s.amount, s.unit, s.operator, s.complete) for s in extract_statements("S", text)]

    assert read("Alerts fire for payments of GBP 1.5 million or more.") == [(1_500_000.0, "GBP", ">=", True)]
    assert read("Flag holdings at or above 12.5% of the portfolio.") == [(12.5, "%", ">=", True)]
    # prior value in "from A to B" is not a target
    assert read("The alert threshold was lowered from CHF 6,000 to CHF 4,200 and alerts fire at or above it.") == [
        (4200.0, "CHF", ">=", True)]
    # an operator in a different sentence is not borrowed
    assert read("The alert threshold was lowered from CHF 6,000 to CHF 4,200; alerts fire at or above it.") == [
        (4200.0, "CHF", None, False)]
    # "over" in another sense does not bind when it is not next to the amount
    assert read("Alerts fire when transfers total CHF 4,200 over a 7-day window.")[0][2:] == (None, False)
    # count thresholds and dates are not money; sentences not about alerting are ignored
    assert read("Alert after 3 or more failed attempts.") == []
    assert read("Effective 2026-01-01 the desk was renamed.") == []
    assert read("Transfers above CHF 50,000 need a second signature.") == []
