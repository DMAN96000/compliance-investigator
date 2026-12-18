"""P1 #1: stale, superseded or otherwise inapplicable test evidence must not establish support.

Scenario H (RULE_01085, aggregation MAX vs SUM) is only made SUPPORTED by recorded test TEST_0107.
These fixtures mark that test inapplicable in different explicit ways (negative cases) or keep it
applicable (positive cases)."""

import pytest

from compliance_investigator.models.investigation import BlockerType, Support
from helpers import add_note, corrections, edit_test_results, load, set_rule_cell

RULE = "RULE_01085"
TEST = "TEST_0107"


def investigate(fresh_ws, data_copy):
    return load(fresh_ws, data_copy).investigate(RULE)


def assert_withheld(r, reason_word):
    agg = corrections(r, "aggregation")
    assert agg and agg[0].support == Support.PLAUSIBLE and not agg[0].recommended
    assert r.status.value == "NEEDS_INFORMATION"
    excluded = [f for f in r.findings if f.check == "test_applicability" and TEST in f.statement]
    assert excluded and reason_word in excluded[0].statement.lower()
    # the excluded test is still cited, so a reviewer can see what was set aside and why
    ev = {e.evidence_id: e for e in r.evidence}
    assert any(ev[x].record_id == TEST for x in excluded[0].evidence_refs)
    assert not any(t.basis.startswith(f"recorded test inputs ({TEST})") for t in r.validation_tests)


def assert_supported(r):
    agg = corrections(r, "aggregation")
    assert agg and agg[0].support == Support.SUPPORTED and agg[0].recommended
    assert r.status.value == "POSSIBLE_RESOLUTION"


# ------------------------------------------------------------------ negative: support withheld
def test_explicitly_obsolete_2015_test_does_not_promote_2026_rule(fresh_ws, data_copy):
    """Reproduces the reviewed defect: a 2015 test that says it is obsolete."""
    edit_test_results(data_copy, {TEST: {
        "tested_at": "2015-03-02",
        "test_scenario": "OBSOLETE - written for the 2015 configuration, retained for history only. "
                         "Issuer ISS_0701 holds two 6% positions"}})
    assert_withheld(investigate(fresh_ws, data_copy), "obsolete")


def test_structured_status_marks_test_obsolete(fresh_ws, data_copy):
    edit_test_results(data_copy, {TEST: {"test_status": "Obsolete"}})
    assert_withheld(investigate(fresh_ws, data_copy), "obsolete")


def test_superseded_by_field(fresh_ws, data_copy):
    edit_test_results(data_copy, {TEST: {"superseded_by": "TEST_0999"}})
    assert_withheld(investigate(fresh_ws, data_copy), "superseded")


def test_later_test_declares_supersedes(fresh_ws, data_copy):
    edit_test_results(data_copy, {}, new_rows=[{
        "test_id": "TEST_0998", "rule_id": RULE, "test_scenario": "Re-baselined issuer test", "expected_result": "PASS",
        "actual_result": "PASS", "outcome": "PASS", "tested_at": "2026-06-02", "supersedes": TEST}])
    assert_withheld(investigate(fresh_ws, data_copy), "superseded")


def test_version_mismatch(fresh_ws, data_copy):
    set_rule_cell(data_copy, RULE, "Rule Version", "2026.2")
    edit_test_results(data_copy, {TEST: {"rule_version": "2015.1"}})
    assert_withheld(investigate(fresh_ws, data_copy), "version")


def test_note_declares_test_obsolete(fresh_ws, data_copy):
    add_note(data_copy, "NOTE_09001", RULE, f"{TEST} is obsolete: it was written for the retired issuer feed.")
    assert_withheld(investigate(fresh_ws, data_copy), "obsolete")


def test_out_of_scope_portfolio(fresh_ws, data_copy):
    edit_test_results(data_copy, {TEST: {"portfolio": "PF_SOME_OTHER_BOOK"}})
    assert_withheld(investigate(fresh_ws, data_copy), "scope")


def test_obsolete_test_no_longer_counts_as_successful_testing(fresh_ws, data_copy):
    """RULE_01030's only test (TEST_0111) passed. Once it is explicitly superseded it no longer counts."""
    edit_test_results(data_copy, {"TEST_0111": {"test_status": "Superseded"}})
    status = load(fresh_ws, data_copy).retrieval.get_test_results("RULE_01030")
    assert status["testing_status"] == "UNKNOWN"
    assert [t["test_id"] for t in status["excluded_tests"]] == ["TEST_0111"]
    assert [t["applicable"] for t in status["tests"]] == [False]


def test_excluded_newer_failure_does_not_leave_older_pass_as_current(fresh_ws, data_copy):
    """Excluding a test may only lower confidence: an older pass is not promoted by hiding a newer failure."""
    edit_test_results(data_copy, {}, new_rows=[{
        "test_id": "TEST_0997", "rule_id": "RULE_01030", "test_scenario": "OBSOLETE - EM securities 21% of NAV",
        "expected_result": "BREACH", "actual_result": "PASS", "outcome": "FAIL", "tested_at": "2026-03-01"}])
    status = load(fresh_ws, data_copy).retrieval.get_test_results("RULE_01030")
    assert status["testing_status"] == "UNKNOWN"


def test_unmarked_tests_keep_status(loaded_ws):
    assert loaded_ws.retrieval.get_test_results("RULE_01030")["testing_status"] == "TESTED_SUCCESSFULLY"
    assert loaded_ws.retrieval.get_test_results("RULE_01030")["excluded_tests"] == []


# ------------------------------------------------------------------ positive: support kept
def test_unmarked_current_test_still_establishes_support(fresh_ws, data_copy):
    assert_supported(investigate(fresh_ws, data_copy))


def test_date_alone_does_not_exclude(fresh_ws, data_copy):
    edit_test_results(data_copy, {TEST: {"tested_at": "2015-03-02"}})
    r = investigate(fresh_ws, data_copy)
    assert_supported(r)
    # but the age is visible as context, without being treated as proof of staleness
    assert any(f.check == "test_applicability" and "not used to exclude" in f.statement for f in r.findings)


def test_matching_version_and_valid_status(fresh_ws, data_copy):
    set_rule_cell(data_copy, RULE, "Rule Version", "2026.2")
    edit_test_results(data_copy, {TEST: {"rule_version": "2026.2", "test_status": "Current", "portfolio": "PF_ATLAS_GROWTH"}})
    assert_supported(investigate(fresh_ws, data_copy))


@pytest.mark.parametrize("text", [
    f"{TEST} is not obsolete; it still reflects the current configuration.",
    "TEST_0001 is obsolete.",  # a different test
    f"Re-ran {TEST} after the review; same result.",
])
def test_unrelated_or_negated_notes_do_not_exclude(fresh_ws, data_copy, text):
    add_note(data_copy, "NOTE_09002", RULE, text)
    assert_supported(investigate(fresh_ws, data_copy))
