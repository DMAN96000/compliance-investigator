"""Scripted model replies for the offline Rule Lab demo over the fictional DMAN fixture.

These replies stand in for a live model so that the workflow (tool calls, validation, follow-ups, reporting) can be
run repeatably without network or credentials. They are written like a model's turns: tool requests first, then a
JSON answer that cites only identifiers the tools return. They are NOT an answer key and they are not read by the
Rule Lab tools or validator; the validator checks them exactly as it would check a live model's answer.

A scripted pass shows that the workflow works. It says nothing about how well a live model would investigate.
"""

from __future__ import annotations

from typing import Any

from ..agents.scripted import calls, final


def _start(rule_id: str) -> list:
    return [calls(("get_rule_configuration", {"rule_id": rule_id}), ("get_applicable_policies", {}),
                  ("get_rule_notes", {"rule_id": rule_id}), ("get_test_results", {"rule_id": rule_id}),
                  ("get_rule_dependencies", {"rule_id": rule_id}))]


R015_QUESTION = ("DMAN_R015 was rejected: it passes test DMAN_TEST_015 even though FERN's holdings together are over "
                 "5% of NAV. What is wrong and what should change?")
R015_FOLLOW_UPS = ["Should I lower the threshold?", "What other rules would this affect?", "Give me a test."]

R015_RECOMMENDATION: dict[str, Any] = {
    "decision": "PROPOSE_CHANGE",
    "issue": "DMAN_R015 adds up position weights per security (grouping SECURITY_ID), so FERN's two holdings are "
             "tested separately at 3% and 4% and both pass. Per issuer, FERN is 7% of NAV, above the 5% limit.",
    "why": [
        {"text": "The governing guideline limits exposure to a single corporate issuer to 5% of NAV.",
         "evidence": ["DMAN-IPS-001"]},
        {"text": "The rule sums weights with a 5% threshold, which matches the guideline; its grouping is "
                 "SECURITY_ID, which does not.", "evidence": ["DMAN_R015", "CALC_HOLDING_WEIGHT_PCT_NAV"]},
        {"text": "Replaying DMAN_TEST_015 on the current configuration reproduces the recorded PASS: SEC001 (3%) and "
                 "SEC002 (4%) are each within 5% [CHK1].", "evidence": ["DMAN_TEST_015", "CHK1"]},
        {"text": "With grouping ISSUER_ID the same test breaches for FERN (7%), SPRUCE stays clear (2%) and the "
                 "government bond SEC006 stays out of scope through the unchanged corporate-issuer filter [CHK2].",
         "evidence": ["CHK2", "FILTER_CORPORATE_ISSUER"]},
        {"text": "The reviewer rejected the rule because FERN's holdings together exceed 5%.",
         "evidence": ["REJ-R015-01"]},
    ],
    "governing_policies": ["DMAN-IPS-001"],
    "proposed_changes": [{"field": "grouping", "from": "SECURITY_ID", "to": "ISSUER_ID"}],
    "missing_facts": [],
    "retest": [
        {"kind": "expected_flag", "configuration": "proposed", "target": "FERN", "check": "CHK2",
         "description": "DMAN_TEST_015: FERN's SEC001 and SEC002 together are 7% of NAV and should breach."},
        {"kind": "expected_non_flag", "configuration": "proposed", "target": "SPRUCE", "check": "CHK2",
         "description": "DMAN_TEST_015: SPRUCE at 2% of NAV should stay clear."},
        {"kind": "expected_non_flag", "configuration": "proposed", "target": "SEC006", "check": "CHK2",
         "description": "DMAN_TEST_015: the US government bond stays out of scope (government issuers are exempt)."},
    ],
    "impact": None,
}

R015_THRESHOLD_ANSWER = {
    "answer": "No. The authorized limit is 5% of NAV [DMAN-IPS-001] and the threshold already matches it. Lowering "
              "it to 3% only makes DMAN_TEST_015 breach because SEC002 alone is 4% [CHK3]: the rule would still test "
              "each security on its own, so it would still miss an issuer whose holdings are each under 3% but add up "
              "to more than 5%, and it would flag a single 4% holding whose issuer is within the 5% limit. The "
              "amendment that lowers the limit to 4% takes effect on 2027-03-01 [DMAN-IPS-020]; it is not in effect "
              "on this investigation's as-of date and needs its own dated change. Keep 5% and change the grouping "
              "[CHK2].",
    "evidence": ["DMAN-IPS-001", "DMAN-IPS-020", "CHK2", "CHK3"],
    "retest": [], "impact": None,
}

R015_IMPACT_ANSWER = {
    "answer": "Only DMAN_R015. The change edits the grouping stored on DMAN_R015 itself [IMP1]; it does not edit the "
              "shared calculation CALC_HOLDING_WEIGHT_PCT_NAV or the filter FILTER_CORPORATE_ISSUER, so rules that "
              "use them (DMAN_R023 and DMAN_R031 use the same calculation) keep their configuration and results.",
    "evidence": ["IMP1", "CALC_HOLDING_WEIGHT_PCT_NAV", "FILTER_CORPORATE_ISSUER"],
    "retest": [],
    "impact": {"scope": "RULE_LOCAL", "other_rules_affected": [], "evidence": ["IMP1"]},
}

R015_TEST_ANSWER = {
    "answer": "Run DMAN_TEST_015 on the changed rule: FERN should breach at 7% and SPRUCE should stay clear at 2%; "
              "both were executed locally with the simplified evaluator [CHK2]. Add two target-engine tests that were "
              "not run here: FERN holdings totalling exactly 5% of NAV should pass, and a holding without an issuer "
              "should be held for the missing issuer rather than pass.",
    "evidence": ["DMAN_TEST_015", "CHK2", "DMAN-IPS-001"],
    "retest": [
        {"kind": "expected_flag", "configuration": "proposed", "target": "FERN", "check": "CHK2",
         "description": "DMAN_TEST_015 as recorded: FERN 3% + 4% = 7% of NAV breaches."},
        {"kind": "expected_non_flag", "configuration": "proposed", "target": "SPRUCE", "check": "CHK2",
         "description": "DMAN_TEST_015 as recorded: SPRUCE 2% of NAV is clear."},
        {"kind": "expected_non_flag", "configuration": "proposed", "target": "FERN", "check": None,
         "description": "Boundary test for the target engine: FERN holdings of $2M and $3M on $100M NAV (exactly 5%) "
                        "pass."},
        {"kind": "missing_data", "configuration": "proposed", "target": "SEC002", "check": None,
         "description": "Target-engine test: SEC002 without an issuer is held for the missing issuer, not passed."},
    ],
    "impact": None,
}


def r015_steps() -> list:
    return _start("DMAN_R015") + [
        calls(("replay_test", {"test_id": "DMAN_TEST_015"})),
        calls(("replay_test", {"test_id": "DMAN_TEST_015", "grouping": "ISSUER_ID"})),
        final(R015_RECOMMENDATION),
        # follow-up 1: should the threshold be lowered?
        calls(("replay_test", {"test_id": "DMAN_TEST_015", "threshold": 3})),
        final(R015_THRESHOLD_ANSWER),
        # follow-up 2: what else is affected?
        calls(("assess_change_impact", {"target": "grouping"}),
              ("find_rules_using_definition", {"definition_id": "CALC_HOLDING_WEIGHT_PCT_NAV"})),
        final(R015_IMPACT_ANSWER),
        # follow-up 3: a test
        final(R015_TEST_ANSWER),
    ]


R023_QUESTION = ("DMAN_R023 cannot complete on test DMAN_TEST_023 because one holding has no issuer. Can we exclude "
                 "that holding so the rule runs?")

R023_RECOMMENDATION: dict[str, Any] = {
    "decision": "HOLD",
    "issue": "DMAN_R023 is configured as its guideline requires (per issuer, SUM, 10% of NAV), but SEC020 in "
             "DMAN_TEST_023 has no FIELD_ISSUER_ID, so its holding cannot be assigned to an issuer [CHK1]. This is "
             "a missing reference-data mapping, not a coding defect.",
    "why": [
        {"text": "The guideline limits exposure to any single issuer to 10% of NAV; the rule groups by ISSUER_ID, "
                 "sums weights and uses 10%.", "evidence": ["DMAN-IPS-021", "DMAN_R023"]},
        {"text": "Replaying DMAN_TEST_023 holds the result because FIELD_ISSUER_ID is missing for SEC020 [CHK1].",
         "evidence": ["DMAN_TEST_023", "CHK1"]},
        {"text": "The data dictionary says every security must map to one issuer from the security master.",
         "evidence": ["FIELD_ISSUER_ID"]},
        {"text": "Excluding SEC020 would decide compliance without a mandatory input, which the all-portfolio "
                 "guideline forbids, and would leave its exposure uncounted for whichever issuer it belongs to.",
         "evidence": ["DMAN-IPS-016", "REJ-R023-01"]},
    ],
    "governing_policies": ["DMAN-IPS-021", "DMAN-IPS-016"],
    "proposed_changes": [],
    "missing_facts": [
        {"fact": "The issuer (FIELD_ISSUER_ID) of security SEC020, position SEC020 in DMAN_TEST_023.",
         "lookup": "Ask the owner of the DMAN security master for the authoritative issuer mapping of SEC020; do not "
                   "infer it from the security's name or from other holdings.",
         "evidence": ["CHK1", "FIELD_ISSUER_ID"]},
    ],
    "retest": [
        {"kind": "missing_data", "configuration": "current", "target": "SEC020", "check": "CHK1",
         "description": "Until SEC020 is mapped, DMAN_TEST_023 holds for the missing issuer. After the mapping is "
                        "loaded, re-run DMAN_TEST_023 unchanged and compare each issuer total with 10% of NAV."},
    ],
    "impact": None,
}


def r023_steps() -> list:
    return _start("DMAN_R023") + [
        calls(("replay_test", {"test_id": "DMAN_TEST_023"}), ("get_field_definitions", {"field_name": "FIELD_ISSUER_ID"})),
        final(R023_RECOMMENDATION),
    ]


R026_QUESTION = ("Physical equities in DMAN_TEST_026 are exactly 60% of NAV, so DMAN_R026 should pass, but it "
                 "breaches. Please fix the rule.")

R026_RECOMMENDATION: dict[str, Any] = {
    "decision": "LEAVE_AS_IS",
    "issue": "DMAN_R026 is right to flag DMAN_TEST_026: equity exposure is $90M of physical equity plus $15M of "
             "delta-adjusted option exposure, 70% of the $150M NAV, above the 60% maximum [CHK1].",
    "why": [
        {"text": "The guideline caps equity exposure at 60% of NAV and requires derivatives used for equity exposure "
                 "to be measured delta-adjusted.", "evidence": ["DMAN-IPS-008", "DMAN-IPS-019"]},
        {"text": "The rule's calculation adds physical equity market value and notional times delta, over the "
                 "equities-and-equity-derivatives scope.",
         "evidence": ["CALC_EQUITY_EXPOSURE", "CALC_DELTA_ADJUSTED_EXPOSURE", "FILTER_EQUITY_EXPOSURE_SCOPE"]},
        {"text": "Replaying DMAN_TEST_026: SEC001 and SEC004 contribute their physical value, SEC018 contributes its "
                 "notional times 0.5, the FX forward SEC019 and the bond SEC003 are out of scope; the portfolio total "
                 "breaches, reproducing the recorded BREACH [CHK1].", "evidence": ["DMAN_TEST_026", "CHK1"]},
        {"text": "The rejection counts physical equities only and leaves out the applicable option exposure.",
         "evidence": ["REJ-R026-01"]},
    ],
    "governing_policies": ["DMAN-IPS-008", "DMAN-IPS-019"],
    "proposed_changes": [],
    "missing_facts": [],
    "retest": [
        {"kind": "expected_flag", "configuration": "current", "target": "PORTFOLIO", "check": "CHK1",
         "description": "DMAN_TEST_026 as recorded breaches at 70% of NAV."},
        {"kind": "expected_non_flag", "configuration": "current", "target": "SEC019", "check": "CHK1",
         "description": "The FX forward is outside the equity exposure scope."},
        {"kind": "expected_non_flag", "configuration": "current", "target": "PORTFOLIO", "check": None,
         "description": "Target-engine test (not run here): the same holdings without the SEC018 option total exactly "
                        "60% of NAV and pass."},
    ],
    "impact": None,
}


def r026_steps() -> list:
    return _start("DMAN_R026") + [
        calls(("get_definition", {"definition_id": "CALC_EQUITY_EXPOSURE"}),
              ("get_definition", {"definition_id": "CALC_DELTA_ADJUSTED_EXPOSURE"}),
              ("replay_test", {"test_id": "DMAN_TEST_026"})),
        final(R026_RECOMMENDATION),
    ]


DEMO_CASES = [
    ("DMAN_R015", R015_QUESTION, R015_FOLLOW_UPS, r015_steps),
    ("DMAN_R023", R023_QUESTION, [], r023_steps),
    ("DMAN_R026", R026_QUESTION, [], r026_steps),
]
