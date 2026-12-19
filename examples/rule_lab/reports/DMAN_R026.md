# Rule Lab investigation: DMAN_R026

> SYNTHETIC: fictional data. Fictional Rule Lab configuration schema and pseudo-expressions over synthetic data. This is not the syntax of any real compliance platform. Local checks use the repository's simplified evaluator; they are not target-engine results. Nothing was applied.

- Policy date: 2026-12-08 (explicit as-of date)
- Model adapter: scripted (scripted-model)

## Summary

```
DMAN_R026: LEAVE_AS_IS (no configuration change; the result is expected)
  Policy date: 2026-12-08 (explicit as-of date)
Issue: DMAN_R026 is right to flag DMAN_TEST_026: equity exposure is $90M of physical equity plus $15M of delta-adjusted option exposure, 70% of the $150M NAV, above the 60% maximum [CHK1].
Why:
  - The guideline caps equity exposure at 60% of NAV and requires derivatives used for equity exposure to be measured delta-adjusted. [DMAN-IPS-008, DMAN-IPS-019]
  - The rule's calculation adds physical equity market value and notional times delta, over the equities-and-equity-derivatives scope. [CALC_EQUITY_EXPOSURE, CALC_DELTA_ADJUSTED_EXPOSURE, FILTER_EQUITY_EXPOSURE_SCOPE]
  - Replaying DMAN_TEST_026: SEC001 and SEC004 contribute their physical value, SEC018 contributes its notional times 0.5, the FX forward SEC019 and the bond SEC003 are out of scope; the portfolio total breaches, reproducing the recorded BREACH [CHK1]. [DMAN_TEST_026, CHK1]
  - The rejection counts physical equities only and leaves out the applicable option exposure. [REJ-R026-01]
Retest:
  Observed locally (Rule Lab replay, simplified evaluator, fictional inputs):
    - Expected flag (current): PORTFOLIO - DMAN_TEST_026 as recorded breaches at 70% of NAV. [CHK1]
    - Expected non-flag (current): SEC019 - The FX forward is outside the equity exposure scope. [CHK1]
  Proposed target-engine tests (expected outcomes; NOT executed here):
    - Expected non-flag (current): PORTFOLIO - Target-engine test (not run here): the same holdings without the SEC018 option total exactly 60% of NAV and pass.
Checks executed (simplified local evaluator; not target-engine results):
  CHK1 DMAN_TEST_026 [current]: BREACH - PORTFOLIO 70 BREACH (= SEC001 33.33 + SEC004 26.67 + SEC018 10) (recorded actual BREACH; recorded expected PASS)
Validation: accepted; 8 tool calls; no correction needed.
```

## Turn 1: investigation (ACCEPTED)

Question: Physical equities in DMAN_TEST_026 are exactly 60% of NAV, so DMAN_R026 should pass, but it breaches. Please fix the rule.

| Field | Current |
|---|---|
| calculation_field | CALC_EQUITY_EXPOSURE_PCT_NAV |
| security_filter | FILTER_EQUITY_EXPOSURE_SCOPE |
| aggregation | SUM |
| grouping | PORTFOLIO |
| threshold | 60 |
| expression | CALC_EQUITY_EXPOSURE_PCT_NAV <= 60 |
| operator | <= |
| threshold_unit | PERCENT |
| portfolios | ['DMAN_MA'] |
| status | REJECTED |
| version | 4 |

Replays of the current configuration (independent, by the validator):

- DMAN_TEST_026: BREACH (recorded actual BREACH)

- Policy DMAN-IPS-008 vs current configuration: agrees nothing explicit; contradicts nothing
- Policy DMAN-IPS-019 vs current configuration: agrees nothing explicit; contradicts nothing

Tool calls:

- get_rule_configuration({"rule_id": "DMAN_R026"})
- get_applicable_policies({})
- get_rule_notes({"rule_id": "DMAN_R026"})
- get_test_results({"rule_id": "DMAN_R026"})
- get_rule_dependencies({"rule_id": "DMAN_R026"})
- get_definition({"definition_id": "CALC_EQUITY_EXPOSURE"})
- get_definition({"definition_id": "CALC_DELTA_ADJUSTED_EXPOSURE"})
- replay_test({"test_id": "DMAN_TEST_026"}) -> CHK1

Model answer (as returned):

```json
{
  "decision": "LEAVE_AS_IS",
  "issue": "DMAN_R026 is right to flag DMAN_TEST_026: equity exposure is $90M of physical equity plus $15M of delta-adjusted option exposure, 70% of the $150M NAV, above the 60% maximum [CHK1].",
  "why": [
    {
      "text": "The guideline caps equity exposure at 60% of NAV and requires derivatives used for equity exposure to be measured delta-adjusted.",
      "evidence": [
        "DMAN-IPS-008",
        "DMAN-IPS-019"
      ]
    },
    {
      "text": "The rule's calculation adds physical equity market value and notional times delta, over the equities-and-equity-derivatives scope.",
      "evidence": [
        "CALC_EQUITY_EXPOSURE",
        "CALC_DELTA_ADJUSTED_EXPOSURE",
        "FILTER_EQUITY_EXPOSURE_SCOPE"
      ]
    },
    {
      "text": "Replaying DMAN_TEST_026: SEC001 and SEC004 contribute their physical value, SEC018 contributes its notional times 0.5, the FX forward SEC019 and the bond SEC003 are out of scope; the portfolio total breaches, reproducing the recorded BREACH [CHK1].",
      "evidence": [
        "DMAN_TEST_026",
        "CHK1"
      ]
    },
    {
      "text": "The rejection counts physical equities only and leaves out the applicable option exposure.",
      "evidence": [
        "REJ-R026-01"
      ]
    }
  ],
  "governing_policies": [
    "DMAN-IPS-008",
    "DMAN-IPS-019"
  ],
  "proposed_changes": [],
  "missing_facts": [],
  "retest": [
    {
      "kind": "expected_flag",
      "configuration": "current",
      "target": "PORTFOLIO",
      "description": "DMAN_TEST_026 as recorded breaches at 70% of NAV.",
      "check": "CHK1"
    },
    {
      "kind": "expected_non_flag",
      "configuration": "current",
      "target": "SEC019",
      "description": "The FX forward is outside the equity exposure scope.",
      "check": "CHK1"
    },
    {
      "kind": "expected_non_flag",
      "configuration": "current",
      "target": "PORTFOLIO",
      "description": "Target-engine test (not run here): the same holdings without the SEC018 option total exactly 60% of NAV and pass.",
      "check": null
    }
  ],
  "impact": null
}
```

## Executed checks (full trace)

### CHK1

CHK1 DMAN_TEST_026 [current]: BREACH - PORTFOLIO 70 BREACH (= SEC001 33.33 + SEC004 26.67 + SEC018 10) (recorded actual BREACH; recorded expected PASS)

```
CALC_EQUITY_EXPOSURE_PCT_NAV = (FIELD_PHYSICAL_EQUITY_MV + FIELD_DERIVATIVE_NOTIONAL * FIELD_DELTA) / FIELD_PORTFOLIO_NAV * 100
SEC001: (50,000,000 + 0 * 0) / 150,000,000 * 100 = 33.33333333
SEC004: (40,000,000 + 0 * 0) / 150,000,000 * 100 = 26.66666667
SEC018: (0 + 30,000,000 * 0.5) / 150,000,000 * 100 = 10
SEC019: out of scope (security filter FILTER_EQUITY_EXPOSURE_SCOPE is false)
SEC003: out of scope (security filter FILTER_EQUITY_EXPOSURE_SCOPE is false)
portfolio: SUM(SEC001 33.33333333, SEC004 26.66666667, SEC018 10) = 70; passes if 70 <= 60 -> BREACH
  for comparison, each position alone: SEC001 33.33333333 within the limit, SEC004 26.66666667 within the limit, SEC018 10 within the limit (the rule tests the portfolio total)
```

## Identifiers returned by tools

CALC_DELTA_ADJUSTED_EXPOSURE, CALC_EQUITY_EXPOSURE, CALC_EQUITY_EXPOSURE_PCT_NAV, CHK1, DMAN-IPS-008, DMAN-IPS-009, DMAN-IPS-016, DMAN-IPS-019, DMAN-IPS-022, DMAN_R026, DMAN_TEST_026, FIELD_ASSET_CLASS, FIELD_DELTA, FIELD_DERIVATIVE_NOTIONAL, FIELD_PHYSICAL_EQUITY_MV, FIELD_PORTFOLIO_NAV, FILTER_EQUITY_EXPOSURE_SCOPE, REJ-R026-01
