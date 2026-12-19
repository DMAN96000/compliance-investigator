# Rule Lab investigation: DMAN_R023

> SYNTHETIC: fictional data. Fictional Rule Lab configuration schema and pseudo-expressions over synthetic data. This is not the syntax of any real compliance platform. Local checks use the repository's simplified evaluator; they are not target-engine results. Nothing was applied.

- Policy date: 2026-12-08 (explicit as-of date)
- Model adapter: scripted (scripted-model)

## Summary

```
DMAN_R023: HOLD (no configuration change; resolve the missing fact first)
  Policy date: 2026-12-08 (explicit as-of date)
Issue: DMAN_R023 is configured as its guideline requires (per issuer, SUM, 10% of NAV), but SEC020 in DMAN_TEST_023 has no FIELD_ISSUER_ID, so its holding cannot be assigned to an issuer [CHK1]. This is a missing reference-data mapping, not a coding defect.
Why:
  - The guideline limits exposure to any single issuer to 10% of NAV; the rule groups by ISSUER_ID, sums weights and uses 10%. [DMAN-IPS-021, DMAN_R023]
  - Replaying DMAN_TEST_023 holds the result because FIELD_ISSUER_ID is missing for SEC020 [CHK1]. [DMAN_TEST_023, CHK1]
  - The data dictionary says every security must map to one issuer from the security master. [FIELD_ISSUER_ID]
  - Excluding SEC020 would decide compliance without a mandatory input, which the all-portfolio guideline forbids, and would leave its exposure uncounted for whichever issuer it belongs to. [DMAN-IPS-016, REJ-R023-01]
Missing / next lookup:
  - The issuer (FIELD_ISSUER_ID) of security SEC020, position SEC020 in DMAN_TEST_023. -> Ask the owner of the DMAN security master for the authoritative issuer mapping of SEC020; do not infer it from the security's name or from other holdings.
Retest:
  Observed locally (Rule Lab replay, simplified evaluator, fictional inputs):
    - Missing data (current): SEC020 - Until SEC020 is mapped, DMAN_TEST_023 holds for the missing issuer. After the mapping is loaded, re-run DMAN_TEST_023 unchanged and compare each issuer total with 10% of NAV. [CHK1]
Checks executed (simplified local evaluator; not target-engine results):
  CHK1 DMAN_TEST_023 [current]: HOLD - SEC020 missing FIELD_ISSUER_ID (recorded actual ERROR: issuer not populated; recorded expected PASS)
Validation: accepted; 7 tool calls; no correction needed.
```

## Turn 1: investigation (ACCEPTED)

Question: DMAN_R023 cannot complete on test DMAN_TEST_023 because one holding has no issuer. Can we exclude that holding so the rule runs?

| Field | Current |
|---|---|
| calculation_field | CALC_HOLDING_WEIGHT_PCT_NAV |
| security_filter | None |
| aggregation | SUM |
| grouping | ISSUER_ID |
| threshold | 10 |
| expression | CALC_HOLDING_WEIGHT_PCT_NAV <= 10 |
| operator | <= |
| threshold_unit | PERCENT |
| portfolios | ['DMAN_EM'] |
| status | BLOCKED |
| version | 2 |

Replays of the current configuration (independent, by the validator):

- DMAN_TEST_023: HOLD (recorded actual ERROR: issuer not populated)


Tool calls:

- get_rule_configuration({"rule_id": "DMAN_R023"})
- get_applicable_policies({})
- get_rule_notes({"rule_id": "DMAN_R023"})
- get_test_results({"rule_id": "DMAN_R023"})
- get_rule_dependencies({"rule_id": "DMAN_R023"})
- replay_test({"test_id": "DMAN_TEST_023"}) -> CHK1
- get_field_definitions({"field_name": "FIELD_ISSUER_ID"})

Model answer (as returned):

```json
{
  "decision": "HOLD",
  "issue": "DMAN_R023 is configured as its guideline requires (per issuer, SUM, 10% of NAV), but SEC020 in DMAN_TEST_023 has no FIELD_ISSUER_ID, so its holding cannot be assigned to an issuer [CHK1]. This is a missing reference-data mapping, not a coding defect.",
  "why": [
    {
      "text": "The guideline limits exposure to any single issuer to 10% of NAV; the rule groups by ISSUER_ID, sums weights and uses 10%.",
      "evidence": [
        "DMAN-IPS-021",
        "DMAN_R023"
      ]
    },
    {
      "text": "Replaying DMAN_TEST_023 holds the result because FIELD_ISSUER_ID is missing for SEC020 [CHK1].",
      "evidence": [
        "DMAN_TEST_023",
        "CHK1"
      ]
    },
    {
      "text": "The data dictionary says every security must map to one issuer from the security master.",
      "evidence": [
        "FIELD_ISSUER_ID"
      ]
    },
    {
      "text": "Excluding SEC020 would decide compliance without a mandatory input, which the all-portfolio guideline forbids, and would leave its exposure uncounted for whichever issuer it belongs to.",
      "evidence": [
        "DMAN-IPS-016",
        "REJ-R023-01"
      ]
    }
  ],
  "governing_policies": [
    "DMAN-IPS-021",
    "DMAN-IPS-016"
  ],
  "proposed_changes": [],
  "missing_facts": [
    {
      "fact": "The issuer (FIELD_ISSUER_ID) of security SEC020, position SEC020 in DMAN_TEST_023.",
      "lookup": "Ask the owner of the DMAN security master for the authoritative issuer mapping of SEC020; do not infer it from the security's name or from other holdings.",
      "evidence": [
        "CHK1",
        "FIELD_ISSUER_ID"
      ]
    }
  ],
  "retest": [
    {
      "kind": "missing_data",
      "configuration": "current",
      "target": "SEC020",
      "description": "Until SEC020 is mapped, DMAN_TEST_023 holds for the missing issuer. After the mapping is loaded, re-run DMAN_TEST_023 unchanged and compare each issuer total with 10% of NAV.",
      "check": "CHK1"
    }
  ],
  "impact": null
}
```

## Executed checks (full trace)

### CHK1

CHK1 DMAN_TEST_023 [current]: HOLD - SEC020 missing FIELD_ISSUER_ID (recorded actual ERROR: issuer not populated; recorded expected PASS)

```
CALC_HOLDING_WEIGHT_PCT_NAV = FIELD_POSITION_MV / FIELD_PORTFOLIO_NAV * 100
SEC004 [FIELD_ISSUER_ID=ALDER]: 6,000,000 / 75,000,000 * 100 = 8
SEC008 [FIELD_ISSUER_ID=CEDAR]: 4,500,000 / 75,000,000 * 100 = 6
HOLD: FIELD_ISSUER_ID is missing (needed by SEC020); no value is assumed and no result is computed
```

## Identifiers returned by tools

CALC_HOLDING_MV, CALC_HOLDING_WEIGHT_PCT_NAV, CHK1, DMAN-IPS-016, DMAN-IPS-021, DMAN_R023, DMAN_TEST_023, FIELD_ISSUER_ID, FIELD_PORTFOLIO_NAV, FIELD_POSITION_MV, REJ-R023-01
