"""Remaining P1: a test's explicit validity marker decides whether it may establish support.

Scenario H (RULE_01085, aggregation MAX vs SUM) is made SUPPORTED only by recorded test TEST_0107.
Four cases for TEST_0107's ``validity`` column:
1. explicit STALE           -> inapplicable, support withheld
2. unrecognized nonblank    -> cannot establish support, withheld
3. known current marker     -> still supports the recommendation
4. missing (blank) marker   -> documented behavior kept: the test is applicable
"""

import pytest

from helpers import edit_test_results, load
from test_test_applicability import TEST, assert_supported, assert_withheld, investigate


# 1 ------------------------------------------------------------------ explicit STALE
@pytest.mark.parametrize("marker", ["STALE", "Stale", " stale "])
def test_explicit_stale_marker_is_inapplicable(fresh_ws, data_copy, marker):
    edit_test_results(data_copy, {TEST: {"validity": marker}})
    assert_withheld(investigate(fresh_ws, data_copy), "stale")


# 2 ------------------------------------------------------------------ unrecognized nonblank marker
@pytest.mark.parametrize("marker", ["PENDING_REVIEW", "Q3-recheck", "?"])
def test_unrecognized_marker_cannot_establish_support(fresh_ws, data_copy, marker):
    edit_test_results(data_copy, {TEST: {"validity": marker}})
    assert_withheld(investigate(fresh_ws, data_copy), "not a recognized")


def test_unrecognized_marker_does_not_count_as_successful_testing(fresh_ws, data_copy):
    """RULE_01030's only test passed; an unrecognized marker on it must not leave TESTED_SUCCESSFULLY."""
    edit_test_results(data_copy, {"TEST_0111": {"validity": "PENDING_REVIEW"}})
    status = load(fresh_ws, data_copy).retrieval.get_test_results("RULE_01030")
    assert status["testing_status"] == "UNKNOWN"
    assert [t["test_id"] for t in status["excluded_tests"]] == ["TEST_0111"]


# 3 ------------------------------------------------------------------ known current marker
@pytest.mark.parametrize("marker", ["CURRENT", "Valid", "active", "Applicable"])
def test_known_current_marker_keeps_support(fresh_ws, data_copy, marker):
    edit_test_results(data_copy, {TEST: {"validity": marker}})
    r = investigate(fresh_ws, data_copy)
    assert_supported(r)
    assert not any(f.check == "test_applicability" and TEST in f.statement and "not used" in f.statement
                   for f in r.findings)


# 4 ------------------------------------------------------------------ missing marker
@pytest.mark.parametrize("marker", ["", "   "])
def test_blank_marker_is_treated_as_missing(fresh_ws, data_copy, marker):
    edit_test_results(data_copy, {TEST: {"validity": marker}})
    assert_supported(investigate(fresh_ws, data_copy))


def test_missing_marker_column_keeps_documented_behavior(fresh_ws, data_copy):
    assert_supported(investigate(fresh_ws, data_copy))
