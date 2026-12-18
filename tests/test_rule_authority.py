"""P1 #2: when records of one rule disagree, the engine must not let the first copy drive a recommendation.

RULE_01025 (scenario B) normally yields one recommended correction (calculation field -> gross absolute
exposure). These fixtures add a second record of RULE_01025 in another dataset."""

import pytest

from compliance_investigator.models.investigation import BlockerType
from compliance_investigator.reporting.markdown import render_markdown
from helpers import add_rule_dataset, load

RULE = "RULE_01025"
WORKBOOK_COPY = {
    "rule_id": RULE, "rule_name": "Gross derivative exposure - absolute limit",
    "description": "Gross derivative exposure must not exceed an absolute limit of 250 million (base currency).",
    "status": "Blocked", "category": "EXPOSURE", "rule_type": "LIMIT",
    "expression": "CALC_GROSS_DERIV_EXPOSURE_PCT_NAV <= 250000000", "security_filter": "FILTER_DERIVATIVES",
    "calculation_field": "CALC_GROSS_DERIV_EXPOSURE_PCT_NAV", "threshold": "250000000", "threshold_unit": "currency",
    "aggregation": "SUM", "grouping": "PORTFOLIO", "portfolios": "PF_DUNE_MACRO", "last_modified": "2026-05-20",
}


def conflicting_copy(**changes):
    row = dict(WORKBOOK_COPY)
    row.update(changes)
    return row


def assert_withheld(r, field, refs_expected=2):
    assert r.status.value == "NEEDS_INFORMATION"
    assert not any(c.recommended for c in r.proposed_corrections)
    f = [f for f in r.findings if f.check == "rule_authority"]
    assert len(f) == 1 and f[0].severity == "BLOCKER" and f[0].blocker_type == BlockerType.DUPLICATE_RECORD
    assert field in f[0].statement
    ev = {e.evidence_id: e for e in r.evidence}
    cited = {(ev[x].dataset_id, ev[x].field) for x in f[0].evidence_refs if ev[x].record_id == RULE}
    datasets = {d for d, fld in cited if fld == field}
    assert len(datasets) == refs_expected, cited  # each version's value is cited from its own source
    q = [q for q in r.missing_information if "governs" in q.question]
    assert q and all(d in q[0].question for d in datasets)
    assert "authority" in r.status_rationale.lower()
    for c in r.proposed_corrections:
        assert "disagree" in c.remaining_uncertainty


# ------------------------------------------------------------------ negative: recommendation withheld
def test_second_dataset_already_holds_different_calculation(fresh_ws, data_copy):
    """Reproduces the reviewed defect: two datasets disagree and the first copy drove a recommendation."""
    add_rule_dataset(data_copy, "rules_supplement.csv", "rules_supplement", [conflicting_copy(
        calculation_field="CALC_GROSS_DERIV_EXPOSURE", expression="CALC_GROSS_DERIV_EXPOSURE <= 250000000")])
    assert_withheld(load(fresh_ws, data_copy).investigate(RULE), "calculation_field")


def test_conflicting_threshold(fresh_ws, data_copy):
    add_rule_dataset(data_copy, "rules_supplement.csv", "rules_supplement", [conflicting_copy(threshold="200000000")])
    r = load(fresh_ws, data_copy).investigate(RULE)
    assert_withheld(r, "threshold")
    assert "Not authoritative" in render_markdown(r)
    stmt = next(f.statement for f in r.findings if f.check == "rule_authority")
    assert "250,000,000" in stmt and "200,000,000" in stmt  # both versions are stated, not just "they differ"


def test_withheld_regardless_of_ingestion_order(fresh_ws, data_copy):
    add_rule_dataset(data_copy, "rules_supplement.csv", "rules_supplement", [conflicting_copy(threshold="200000000")],
                     first=True)
    assert_withheld(load(fresh_ws, data_copy).investigate(RULE), "threshold")


def test_conflict_within_one_dataset(fresh_ws, data_copy):
    add_rule_dataset(data_copy, "rules_supplement.csv", "rules_supplement",
                     [WORKBOOK_COPY, conflicting_copy(threshold="200000000")])
    assert_withheld(load(fresh_ws, data_copy).investigate(RULE), "threshold", refs_expected=2)


def test_conflicting_description(fresh_ws, data_copy):
    add_rule_dataset(data_copy, "rules_supplement.csv", "rules_supplement", [conflicting_copy(
        description="Net derivative exposure must not exceed an absolute limit of 250 million (base currency).")])
    assert_withheld(load(fresh_ws, data_copy).investigate(RULE), "description")


# ------------------------------------------------------------------ positive: single authority still works
def test_single_record_still_recommends(loaded_ws):
    r = loaded_ws.engine.investigate(RULE)
    assert r.status.value == "POSSIBLE_RESOLUTION"
    assert [c.changes[0].proposed for c in r.proposed_corrections if c.recommended] == ["CALC_GROSS_DERIV_EXPOSURE"]
    assert not any(f.check == "rule_authority" for f in r.findings)


def test_identical_duplicate_does_not_block(fresh_ws, data_copy):
    add_rule_dataset(data_copy, "rules_supplement.csv", "rules_supplement", [WORKBOOK_COPY])
    r = load(fresh_ws, data_copy).investigate(RULE)
    assert r.status.value == "POSSIBLE_RESOLUTION"
    assert any(c.recommended for c in r.proposed_corrections)
    dup = [f for f in r.findings if f.check == "duplicate_records"]
    assert dup and dup[0].severity == "INFO"


def test_partial_duplicate_with_missing_fields_does_not_block(fresh_ws, data_copy):
    """A source that omits a field does not disagree with one that states it."""
    add_rule_dataset(data_copy, "rules_supplement.csv", "rules_supplement",
                     [{"rule_id": RULE, "description": WORKBOOK_COPY["description"], "threshold": "250000000"}])
    r = load(fresh_ws, data_copy).investigate(RULE)
    assert r.status.value == "POSSIBLE_RESOLUTION"
    assert fresh_ws.retrieval.get_rule(RULE)["conflicting_fields"] == {}


def test_get_rule_reports_each_version_with_its_source(fresh_ws, data_copy):
    add_rule_dataset(data_copy, "rules_supplement.csv", "rules_supplement", [conflicting_copy(threshold="200000000")])
    got = load(fresh_ws, data_copy).retrieval.get_rule(RULE)
    assert got["authority_resolved"] is False
    versions = got["conflicting_fields"]["threshold"]
    assert sorted(v["value"] for v in versions) == [200000000.0, 250000000.0]
    assert {v["source_ref"].split("/")[0] for v in versions} == {"ds:fictional_workbook", "ds:rules_supplement"}
