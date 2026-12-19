# Rule Lab investigation: DMAN_R015

> SYNTHETIC: fictional data. Fictional Rule Lab configuration schema and pseudo-expressions over synthetic data. This is not the syntax of any real compliance platform. Local checks use the repository's simplified evaluator; they are not target-engine results. Nothing was applied.

- Policy date: 2026-12-08 (explicit as-of date)
- Model adapter: scripted (scripted-model)

## Summary

```
DMAN_R015: PROPOSE_CHANGE (proposed only, not applied; validate in the target engine before use)
  Policy date: 2026-12-08 (explicit as-of date)
Issue: DMAN_R015 adds up position weights per security (grouping SECURITY_ID), so FERN's two holdings are tested separately at 3% and 4% and both pass. Per issuer, FERN is 7% of NAV, above the 5% limit.
Why:
  - The governing guideline limits exposure to a single corporate issuer to 5% of NAV. [DMAN-IPS-001]
  - The rule sums weights with a 5% threshold, which matches the guideline; its grouping is SECURITY_ID, which does not. [DMAN_R015, CALC_HOLDING_WEIGHT_PCT_NAV]
  - Replaying DMAN_TEST_015 on the current configuration reproduces the recorded PASS: SEC001 (3%) and SEC002 (4%) are each within 5% [CHK1]. [DMAN_TEST_015, CHK1]
  - With grouping ISSUER_ID the same test breaches for FERN (7%), SPRUCE stays clear (2%) and the government bond SEC006 stays out of scope through the unchanged corporate-issuer filter [CHK2]. [CHK2, FILTER_CORPORATE_ISSUER]
  - The reviewer rejected the rule because FERN's holdings together exceed 5%. [REJ-R015-01]
Change (fictional Rule Lab configuration schema, not platform syntax):
  grouping: SECURITY_ID -> ISSUER_ID
  Unchanged: calculation_field CALC_HOLDING_WEIGHT_PCT_NAV, security_filter FILTER_CORPORATE_ISSUER, aggregation SUM, threshold 5, expression CALC_HOLDING_WEIGHT_PCT_NAV <= 5, operator <=, threshold_unit PERCENT, portfolios DMAN_GE
Retest:
  Observed locally (Rule Lab replay, simplified evaluator, fictional inputs):
    - Expected flag (proposed): FERN - DMAN_TEST_015: FERN's SEC001 and SEC002 together are 7% of NAV and should breach. [CHK2]
    - Expected non-flag (proposed): SPRUCE - DMAN_TEST_015: SPRUCE at 2% of NAV should stay clear. [CHK2]
    - Expected non-flag (proposed): SEC006 - DMAN_TEST_015: the US government bond stays out of scope (government issuers are exempt). [CHK2]
Checks executed (simplified local evaluator; not target-engine results):
  CHK1 DMAN_TEST_015 [current]: PASS - SEC001 3 PASS; SEC002 4 PASS; SEC022 2 PASS (recorded actual PASS; recorded expected BREACH)
  CHK2 DMAN_TEST_015 [what-if grouping=ISSUER_ID]: BREACH - FERN 7 BREACH (= SEC001 3 + SEC002 4); SPRUCE 2 PASS (recorded actual PASS; recorded expected BREACH)
Validation: accepted; 7 tool calls; no correction needed.

Q: Should I lower the threshold?
A: No. The authorized limit is 5% of NAV [DMAN-IPS-001] and the threshold already matches it. Lowering it to 3% only makes DMAN_TEST_015 breach because SEC002 alone is 4% [CHK3]: the rule would still test each security on its own, so it would still miss an issuer whose holdings are each under 3% but add up to more than 5%, and it would flag a single 4% holding whose issuer is within the 5% limit. The amendment that lowers the limit to 4% takes effect on 2027-03-01 [DMAN-IPS-020]; it is not in effect on this investigation's as-of date and needs its own dated change. Keep 5% and change the grouping [CHK2].
   CHK2 DMAN_TEST_015 [what-if grouping=ISSUER_ID]: BREACH - FERN 7 BREACH (= SEC001 3 + SEC002 4); SPRUCE 2 PASS (recorded actual PASS; recorded expected BREACH)
   CHK3 DMAN_TEST_015 [what-if threshold=3]: BREACH - SEC001 3 PASS; SEC002 4 BREACH; SEC022 2 PASS (recorded actual PASS; recorded expected BREACH)

Q: What other rules would this affect?
A: Only DMAN_R015. The change edits the grouping stored on DMAN_R015 itself [IMP1]; it does not edit the shared calculation CALC_HOLDING_WEIGHT_PCT_NAV or the filter FILTER_CORPORATE_ISSUER, so rules that use them (DMAN_R023 and DMAN_R031 use the same calculation) keep their configuration and results.
   Impact: RULE_LOCAL [IMP1]

Q: Give me a test.
A: Run DMAN_TEST_015 on the changed rule: FERN should breach at 7% and SPRUCE should stay clear at 2%; both were executed locally with the simplified evaluator [CHK2]. Add two target-engine tests that were not run here: FERN holdings totalling exactly 5% of NAV should pass, and a holding without an issuer should be held for the missing issuer rather than pass.
  Observed locally (Rule Lab replay, simplified evaluator, fictional inputs):
    - Expected flag (proposed): FERN - DMAN_TEST_015 as recorded: FERN 3% + 4% = 7% of NAV breaches. [CHK2]
    - Expected non-flag (proposed): SPRUCE - DMAN_TEST_015 as recorded: SPRUCE 2% of NAV is clear. [CHK2]
  Proposed target-engine tests (expected outcomes; NOT executed here):
    - Expected non-flag (proposed): FERN - Boundary test for the target engine: FERN holdings of $2M and $3M on $100M NAV (exactly 5%) pass.
    - Missing data (proposed): SEC002 - Target-engine test: SEC002 without an issuer is held for the missing issuer, not passed.
   CHK2 DMAN_TEST_015 [what-if grouping=ISSUER_ID]: BREACH - FERN 7 BREACH (= SEC001 3 + SEC002 4); SPRUCE 2 PASS (recorded actual PASS; recorded expected BREACH)
```

## Turn 1: investigation (ACCEPTED)

Question: DMAN_R015 was rejected: it passes test DMAN_TEST_015 even though FERN's holdings together are over 5% of NAV. What is wrong and what should change?

| Field | Current | Proposed |
|---|---|---|
| calculation_field | CALC_HOLDING_WEIGHT_PCT_NAV | CALC_HOLDING_WEIGHT_PCT_NAV |
| security_filter | FILTER_CORPORATE_ISSUER | FILTER_CORPORATE_ISSUER |
| aggregation | SUM | SUM |
| grouping | SECURITY_ID | ISSUER_ID |
| threshold | 5 | 5 |
| expression | CALC_HOLDING_WEIGHT_PCT_NAV <= 5 | CALC_HOLDING_WEIGHT_PCT_NAV <= 5 |
| operator | <= | <= |
| threshold_unit | PERCENT | PERCENT |
| portfolios | ['DMAN_GE'] | ['DMAN_GE'] |
| status | REJECTED | REJECTED |
| version | 3 | 3 |

- Policy support for grouping -> ISSUER_ID: DMAN-IPS-001

Proof of fix (independent replay by the validator):

- DMAN_TEST_015: current PASS (recorded PASS; reproduced: True), proposed BREACH (expected BREACH; achieved: True)

- Policy DMAN-IPS-001 vs proposed configuration: agrees ["threshold: policy 'must not exceed 5%', configuration 5.0", "bound: policy 'must not exceed' (upper bound), configuration passes when value <= limit", "grouping: policy 'single corporate issuer', configuration ISSUER_ID"]; contradicts nothing

Tool calls:

- get_rule_configuration({"rule_id": "DMAN_R015"})
- get_applicable_policies({})
- get_rule_notes({"rule_id": "DMAN_R015"})
- get_test_results({"rule_id": "DMAN_R015"})
- get_rule_dependencies({"rule_id": "DMAN_R015"})
- replay_test({"test_id": "DMAN_TEST_015"}) -> CHK1
- replay_test({"grouping": "ISSUER_ID", "test_id": "DMAN_TEST_015"}) -> CHK2

Model answer (as returned):

```json
{
  "decision": "PROPOSE_CHANGE",
  "issue": "DMAN_R015 adds up position weights per security (grouping SECURITY_ID), so FERN's two holdings are tested separately at 3% and 4% and both pass. Per issuer, FERN is 7% of NAV, above the 5% limit.",
  "why": [
    {
      "text": "The governing guideline limits exposure to a single corporate issuer to 5% of NAV.",
      "evidence": [
        "DMAN-IPS-001"
      ]
    },
    {
      "text": "The rule sums weights with a 5% threshold, which matches the guideline; its grouping is SECURITY_ID, which does not.",
      "evidence": [
        "DMAN_R015",
        "CALC_HOLDING_WEIGHT_PCT_NAV"
      ]
    },
    {
      "text": "Replaying DMAN_TEST_015 on the current configuration reproduces the recorded PASS: SEC001 (3%) and SEC002 (4%) are each within 5% [CHK1].",
      "evidence": [
        "DMAN_TEST_015",
        "CHK1"
      ]
    },
    {
      "text": "With grouping ISSUER_ID the same test breaches for FERN (7%), SPRUCE stays clear (2%) and the government bond SEC006 stays out of scope through the unchanged corporate-issuer filter [CHK2].",
      "evidence": [
        "CHK2",
        "FILTER_CORPORATE_ISSUER"
      ]
    },
    {
      "text": "The reviewer rejected the rule because FERN's holdings together exceed 5%.",
      "evidence": [
        "REJ-R015-01"
      ]
    }
  ],
  "governing_policies": [
    "DMAN-IPS-001"
  ],
  "proposed_changes": [
    {
      "field": "grouping",
      "from": "SECURITY_ID",
      "to": "ISSUER_ID"
    }
  ],
  "missing_facts": [],
  "retest": [
    {
      "kind": "expected_flag",
      "configuration": "proposed",
      "target": "FERN",
      "description": "DMAN_TEST_015: FERN's SEC001 and SEC002 together are 7% of NAV and should breach.",
      "check": "CHK2"
    },
    {
      "kind": "expected_non_flag",
      "configuration": "proposed",
      "target": "SPRUCE",
      "description": "DMAN_TEST_015: SPRUCE at 2% of NAV should stay clear.",
      "check": "CHK2"
    },
    {
      "kind": "expected_non_flag",
      "configuration": "proposed",
      "target": "SEC006",
      "description": "DMAN_TEST_015: the US government bond stays out of scope (government issuers are exempt).",
      "check": "CHK2"
    }
  ],
  "impact": null
}
```

## Turn 2: follow up (ACCEPTED)

Question: Should I lower the threshold?


Tool calls:

- replay_test({"test_id": "DMAN_TEST_015", "threshold": 3}) -> CHK3

Model answer (as returned):

```json
{
  "answer": "No. The authorized limit is 5% of NAV [DMAN-IPS-001] and the threshold already matches it. Lowering it to 3% only makes DMAN_TEST_015 breach because SEC002 alone is 4% [CHK3]: the rule would still test each security on its own, so it would still miss an issuer whose holdings are each under 3% but add up to more than 5%, and it would flag a single 4% holding whose issuer is within the 5% limit. The amendment that lowers the limit to 4% takes effect on 2027-03-01 [DMAN-IPS-020]; it is not in effect on this investigation's as-of date and needs its own dated change. Keep 5% and change the grouping [CHK2].",
  "evidence": [
    "DMAN-IPS-001",
    "DMAN-IPS-020",
    "CHK2",
    "CHK3"
  ],
  "retest": [],
  "impact": null
}
```

## Turn 3: follow up (ACCEPTED)

Question: What other rules would this affect?


Tool calls:

- assess_change_impact({"target": "grouping"}) -> IMP1
- find_rules_using_definition({"definition_id": "CALC_HOLDING_WEIGHT_PCT_NAV"})

Model answer (as returned):

```json
{
  "answer": "Only DMAN_R015. The change edits the grouping stored on DMAN_R015 itself [IMP1]; it does not edit the shared calculation CALC_HOLDING_WEIGHT_PCT_NAV or the filter FILTER_CORPORATE_ISSUER, so rules that use them (DMAN_R023 and DMAN_R031 use the same calculation) keep their configuration and results.",
  "evidence": [
    "IMP1",
    "CALC_HOLDING_WEIGHT_PCT_NAV",
    "FILTER_CORPORATE_ISSUER"
  ],
  "retest": [],
  "impact": {
    "scope": "RULE_LOCAL",
    "other_rules_affected": [],
    "evidence": [
      "IMP1"
    ]
  }
}
```

## Turn 4: follow up (ACCEPTED)

Question: Give me a test.


Tool calls:

- none

Model answer (as returned):

```json
{
  "answer": "Run DMAN_TEST_015 on the changed rule: FERN should breach at 7% and SPRUCE should stay clear at 2%; both were executed locally with the simplified evaluator [CHK2]. Add two target-engine tests that were not run here: FERN holdings totalling exactly 5% of NAV should pass, and a holding without an issuer should be held for the missing issuer rather than pass.",
  "evidence": [
    "DMAN_TEST_015",
    "CHK2",
    "DMAN-IPS-001"
  ],
  "retest": [
    {
      "kind": "expected_flag",
      "configuration": "proposed",
      "target": "FERN",
      "description": "DMAN_TEST_015 as recorded: FERN 3% + 4% = 7% of NAV breaches.",
      "check": "CHK2"
    },
    {
      "kind": "expected_non_flag",
      "configuration": "proposed",
      "target": "SPRUCE",
      "description": "DMAN_TEST_015 as recorded: SPRUCE 2% of NAV is clear.",
      "check": "CHK2"
    },
    {
      "kind": "expected_non_flag",
      "configuration": "proposed",
      "target": "FERN",
      "description": "Boundary test for the target engine: FERN holdings of $2M and $3M on $100M NAV (exactly 5%) pass.",
      "check": null
    },
    {
      "kind": "missing_data",
      "configuration": "proposed",
      "target": "SEC002",
      "description": "Target-engine test: SEC002 without an issuer is held for the missing issuer, not passed.",
      "check": null
    }
  ],
  "impact": null
}
```

## Executed checks (full trace)

### CHK1

CHK1 DMAN_TEST_015 [current]: PASS - SEC001 3 PASS; SEC002 4 PASS; SEC022 2 PASS (recorded actual PASS; recorded expected BREACH)

```
CALC_HOLDING_WEIGHT_PCT_NAV = FIELD_POSITION_MV / FIELD_PORTFOLIO_NAV * 100
SEC001: 3,000,000 / 100,000,000 * 100 = 3
SEC002: 4,000,000 / 100,000,000 * 100 = 4
SEC022: 2,000,000 / 100,000,000 * 100 = 2
SEC006: out of scope (security filter FILTER_CORPORATE_ISSUER is false)
position SEC001: SUM(SEC001 3) = 3; passes if 3 <= 5 -> PASS
position SEC002: SUM(SEC002 4) = 4; passes if 4 <= 5 -> PASS
position SEC022: SUM(SEC022 2) = 2; passes if 2 <= 5 -> PASS
```

### CHK2

CHK2 DMAN_TEST_015 [what-if grouping=ISSUER_ID]: BREACH - FERN 7 BREACH (= SEC001 3 + SEC002 4); SPRUCE 2 PASS (recorded actual PASS; recorded expected BREACH)

```
CALC_HOLDING_WEIGHT_PCT_NAV = FIELD_POSITION_MV / FIELD_PORTFOLIO_NAV * 100
SEC001 [FIELD_ISSUER_ID=FERN]: 3,000,000 / 100,000,000 * 100 = 3
SEC002 [FIELD_ISSUER_ID=FERN]: 4,000,000 / 100,000,000 * 100 = 4
SEC022 [FIELD_ISSUER_ID=SPRUCE]: 2,000,000 / 100,000,000 * 100 = 2
SEC006: out of scope (security filter FILTER_CORPORATE_ISSUER is false)
issuer FERN: SUM(SEC001 3, SEC002 4) = 7; passes if 7 <= 5 -> BREACH
  for comparison, each position alone: SEC001 3 within the limit, SEC002 4 within the limit (the rule tests the issuer total)
issuer SPRUCE: SUM(SEC022 2) = 2; passes if 2 <= 5 -> PASS
```

### CHK3

CHK3 DMAN_TEST_015 [what-if threshold=3]: BREACH - SEC001 3 PASS; SEC002 4 BREACH; SEC022 2 PASS (recorded actual PASS; recorded expected BREACH)

```
CALC_HOLDING_WEIGHT_PCT_NAV = FIELD_POSITION_MV / FIELD_PORTFOLIO_NAV * 100
SEC001: 3,000,000 / 100,000,000 * 100 = 3
SEC002: 4,000,000 / 100,000,000 * 100 = 4
SEC022: 2,000,000 / 100,000,000 * 100 = 2
SEC006: out of scope (security filter FILTER_CORPORATE_ISSUER is false)
position SEC001: SUM(SEC001 3) = 3; passes if 3 <= 3 -> PASS
position SEC002: SUM(SEC002 4) = 4; passes if 4 <= 3 -> BREACH
position SEC022: SUM(SEC022 2) = 2; passes if 2 <= 3 -> PASS
```

### IMP1: grouping

- rule-local: True; affects DMAN_R015
- 'grouping' is stored on DMAN_R015 itself; changing it does not edit any shared definition, so other rules keep their configuration and results.
- unchanged shared definition CALC_HOLDING_MV is also used by DMAN_R023, DMAN_R031
- unchanged shared definition CALC_HOLDING_WEIGHT_PCT_NAV is also used by DMAN_R023, DMAN_R031
- unchanged shared definition FILTER_CORPORATE_ISSUER is also used by DMAN_R031

## Identifiers returned by tools

AUD-R015-01, AUD-R015-02, CALC_HOLDING_MV, CALC_HOLDING_WEIGHT_PCT_NAV, CHK1, CHK2, CHK3, DMAN-IPS-001, DMAN-IPS-002, DMAN-IPS-016, DMAN-IPS-020, DMAN_R015, DMAN_R023, DMAN_R031, DMAN_TEST_015, FIELD_ISSUER_TYPE, FIELD_PORTFOLIO_NAV, FIELD_POSITION_MV, FILTER_CORPORATE_ISSUER, IMP1, REJ-R015-01
