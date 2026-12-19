# Investigation INV-RULE_01110-example04: RULE_01110

> SYNTHETIC DATA. This report analyses fictional records. It is evidence-linked analysis, not verification, and no rule configuration was modified.

**Status:** `READY_FOR_VALIDATION` - A defect is confirmed; competing corrections must be separated by the validation test.  
**Created:** 2026-01-15T09:00:00+00:00  
**Mode:** offline (deterministic-engine)  
**Blocker types:** UNIT_MISMATCH

## Summary

RULE_01110 ('Single issuer exposure 5% of portfolio'). Main finding: Unit mismatch: CALC_POSITION_MV produces CURRENCY values but the threshold 5 is in PERCENT. The comparison mixes incompatible measures. Competing corrections C1, C2 remain; run the discriminating test before choosing.

*Why this status:* A configuration defect is certain, but several corrections remain plausible. A discriminating test has been defined; its expected outcome must be confirmed with the requirement owner.

## Rule configuration (as ingested)

| Field | Value |
|---|---|
| status | BLOCKED |
| category | CONCENTRATION |
| rule_type | LIMIT |
| expression | CALC_POSITION_MV <= 5 |
| security_filter | FILTER_ALL_POSITIONS |
| calculation_field | CALC_POSITION_MV |
| threshold | 5 |
| threshold_unit | PERCENT |
| aggregation | SUM |
| grouping | ISSUER |
| portfolios | PF_ELM_CREDIT |
| description | Single issuer exposure must not exceed 5% of the portfolio. |
| source_ref | ds:fictional_workbook@45fb97f0d51f/Rules!R111 |

## Requirement signals

Explicit = stated in the rule description. Note claims are statements by the note's author.

| Attribute | Value | Origin | Passage | Evidence |
|---|---|---|---|---|
| threshold | value=5, unit=PERCENT | DESCRIPTION (explicit) | "must not exceed 5%" | [E2] |
| bound_direction | UPPER | DESCRIPTION (explicit) | "must not exceed" | [E2] |
| measure | RELATIVE | DESCRIPTION (explicit) | "% of the portfolio" | [E2] |
| denominator | AMBIGUOUS | DESCRIPTION (explicit) | "% of the portfolio" | [E2] |
| grouping | ISSUER | DESCRIPTION (explicit) | "Single issuer" | [E2] |
| measure | RELATIVE | NOTE (claim) | "% of the portfolio" | [E3] |
| denominator | AMBIGUOUS | NOTE (claim) | "% of the portfolio" | [E3] |
| grouping | ISSUER | NOTE (claim) | "Every issuer" | [E3] |

## Findings

### Observed facts

- F1 (CONTEXT): RULE_01110 ('Single issuer exposure 5% of portfolio') loaded from fictional_compliance_workbook.xlsx, sheet 'Rules', row 111; workflow status BLOCKED (source label 'Blocked'). [E1]
- F2 (CONTEXT): Calculation CALC_POSITION_MV is defined as 'FIELD_POSITION_VALUE' with unit CURRENCY. [E4] [E5]
- F4 (CONTEXT): Testing status from test records: TESTING_FAILED. [E27] [E26]

### Deterministic findings

- F3 **BLOCKER** (UNIT_MISMATCH): Unit mismatch: CALC_POSITION_MV produces CURRENCY values but the threshold 5 is in PERCENT. The comparison mixes incompatible measures. [E13] [E14] [E5] [E15]
- F5 (CONTEXT): Re-evaluating the recorded configuration on TEST_0110's inputs reproduces the observed result (BREACH [ISS_1001=30,000,000 BREACH; ISS_1002=20,000,000 BREACH] (2 position(s) in scope)), so the configuration explains the failure. (Supported-subset evaluator; not the target engine.) [E28] [E29]

## Hypotheses

- **H1** [PLAUSIBLE] The calculation field measures CURRENCY but the requirement and threshold are PERCENT; the calculation field (not the threshold) is wrong.
  - Supporting: [E15] [E2] [E3] [E30] [E31]
  - Contradicting: none
  - Validation: VT1, VT2

## Proposed corrections

### C1: rule RULE_01110 - PLAUSIBLE, not recommended

| Field | Current | Proposed |
|---|---|---|
| calculation_field | `CALC_POSITION_MV` | `CALC_POSITION_WEIGHT_PCT_NAV` |
| expression | `CALC_POSITION_MV <= 5` | `CALC_POSITION_WEIGHT_PCT_NAV <= 5` |

- Reason: CALC_POSITION_WEIGHT_PCT_NAV is CALC_POSITION_MV divided by FIELD_PORTFOLIO_NAV (CALC_POSITION_MV / FIELD_PORTFOLIO_NAV * 100); denominator NAV; the description ('% of the portfolio') does not say which denominator.
- Supporting evidence: [E16] [E17] [E2] [E19] [E20] [E21] [E30]
- Contradicting evidence: none
- Behavioral impact: Only RULE_01110 changes: it would compare CALC_POSITION_WEIGHT_PCT_NAV (PERCENT) with the existing threshold 5 PERCENT. Security filter, aggregation, grouping and threshold are unchanged. CALC_POSITION_MV itself is not modified (also used by 0 other rule(s)).
- Affected rules: RULE_01110
- Required validation: Run the discriminating scenario below in the target engine; the corrected rule should breach exactly where the requirement says it should. See VT1, VT2.
- Remaining uncertainty: Precedent rules are not proof of correctness. Other candidates remain plausible.

### C2: rule RULE_01110 - PLAUSIBLE, not recommended

| Field | Current | Proposed |
|---|---|---|
| calculation_field | `CALC_POSITION_MV` | `CALC_POSITION_WEIGHT_PCT_TMV` |
| expression | `CALC_POSITION_MV <= 5` | `CALC_POSITION_WEIGHT_PCT_TMV <= 5` |

- Reason: CALC_POSITION_WEIGHT_PCT_TMV is CALC_POSITION_MV divided by FIELD_PORTFOLIO_TOTAL_MV (CALC_POSITION_MV / FIELD_PORTFOLIO_TOTAL_MV * 100); denominator TMV; the description ('% of the portfolio') does not say which denominator.
- Supporting evidence: [E22] [E23] [E2] [E31]
- Contradicting evidence: none
- Behavioral impact: Only RULE_01110 changes: it would compare CALC_POSITION_WEIGHT_PCT_TMV (PERCENT) with the existing threshold 5 PERCENT. Security filter, aggregation, grouping and threshold are unchanged. CALC_POSITION_MV itself is not modified (also used by 0 other rule(s)).
- Affected rules: RULE_01110
- Required validation: Run the discriminating scenario below in the target engine; the corrected rule should breach exactly where the requirement says it should. See VT1, VT2.
- Remaining uncertainty: Other candidates remain plausible.

## Comparable rules

Similar configurations are precedent, not proof that either rule is correct or tested.

- **RULE_01001** (workflow ACTIVE, testing TESTED_SUCCESSFULLY) [E6]; similar because: same security filter FILTER_ALL_POSITIONS; same rule type LIMIT; same category CONCENTRATION; same aggregation SUM; same grouping ISSUER; similar threshold (5 vs 5 PERCENT); similar description (50% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'])
  - Differences: expression: CALC_POSITION_MV <= 5 vs CALC_POSITION_WEIGHT_PCT_NAV <= 5; calculation_field: CALC_POSITION_MV vs CALC_POSITION_WEIGHT_PCT_NAV; portfolios: PF_ELM_CREDIT vs PF_ATLAS_GROWTH
- **RULE_01065** (workflow DRAFT, testing UNKNOWN) [E7]; similar because: same security filter FILTER_ALL_POSITIONS; same rule type LIMIT; same category CONCENTRATION; same aggregation SUM; same grouping ISSUER; similar threshold (5 vs 5 PERCENT); similar description (50% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'])
  - Differences: expression: CALC_POSITION_MV <= 5 vs CALC_POSITION_WEIGHT_PCT_NAV <= 5; calculation_field: CALC_POSITION_MV vs CALC_POSITION_WEIGHT_PCT_NAV; portfolios: PF_ELM_CREDIT vs PF_ATLAS_GROWTH, PF_ELM_CREDIT
- **RULE_01019** (workflow ACTIVE, testing TESTED_SUCCESSFULLY) [E8]; similar because: same security filter FILTER_ALL_POSITIONS; same rule type LIMIT; same category CONCENTRATION; same aggregation SUM; same grouping ISSUER; similar threshold (8 vs 5 PERCENT); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'])
  - Differences: expression: CALC_POSITION_MV <= 5 vs CALC_POSITION_WEIGHT_PCT_NAV <= 8; calculation_field: CALC_POSITION_MV vs CALC_POSITION_WEIGHT_PCT_NAV; threshold: 5 vs 8; portfolios: PF_ELM_CREDIT vs PF_CEDAR_BALANCED
  - Possibly explained by: [E9]
- **RULE_01044** (workflow CONFIGURED, testing UNKNOWN) [E10]; similar because: same security filter FILTER_ALL_POSITIONS; same rule type LIMIT; same category CONCENTRATION; same aggregation SUM; same grouping ISSUER; similar threshold (10 vs 5 PERCENT); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'])
  - Differences: expression: CALC_POSITION_MV <= 5 vs CALC_POSITION_WEIGHT_PCT_NAV <= 10; calculation_field: CALC_POSITION_MV vs CALC_POSITION_WEIGHT_PCT_NAV; threshold: 5 vs 10; portfolios: PF_ELM_CREDIT vs PF_BOREAL_INCOME, PF_CEDAR_BALANCED, PF_DUNE_MACRO
- **RULE_01050** (workflow BLOCKED, testing TESTING_FAILED) [E11]; similar because: same security filter FILTER_ALL_POSITIONS; same rule type LIMIT; same category CONCENTRATION; same aggregation SUM; same grouping ISSUER; similar description (50% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'])
  - Differences: expression: CALC_POSITION_MV <= 5 vs CALC_POSITION_WEIGHT_PCT_NAV <= 0.05; calculation_field: CALC_POSITION_MV vs CALC_POSITION_WEIGHT_PCT_NAV; threshold: 5 vs 0.05; portfolios: PF_ELM_CREDIT vs PF_BOREAL_INCOME, PF_CEDAR_BALANCED
  - Possibly explained by: [E12]

## Open questions (missing information)

- **Q1** (requirement owner): The description says '% of the portfolio'. Should the limit be measured against NAV or total market value? _Why: Both candidate calculations fix the unit mismatch; they differ only in the denominator and give different results for leveraged portfolios._ [E2]

## Recommended validation tests

### VT1: Re-run recorded test TEST_0110 against each configuration

Basis: recorded test inputs (TEST_0110). Discriminating: yes.

Portfolio: FIELD_PORTFOLIO_NAV=1,000,000,000, FIELD_PORTFOLIO_TOTAL_MV=1,250,000,000

| position | ASSET_CLASS | ISSUER_ID | NOTIONAL | POSITION_VALUE |
|---|---|---|---|---|
| E1 | EQUITY | ISS_1001 | 0 | 30,000,000 |
| E2 | BOND | ISS_1002 | 0 | 20,000,000 |

| Configuration | Outcome | Detail |
|---|---|---|
| current: current configuration of RULE_01110 | BREACH | BREACH [ISS_1001=30,000,000 BREACH; ISS_1002=20,000,000 BREACH] (2 position(s) in scope) |
| C1: calculation_field: CALC_POSITION_MV -> CALC_POSITION_WEIGHT_PCT_NAV | PASS | PASS [ISS_1001=3 ok; ISS_1002=2 ok] (2 position(s) in scope) |
| C2: calculation_field: CALC_POSITION_MV -> CALC_POSITION_WEIGHT_PCT_TMV | PASS | PASS [ISS_1001=2.4 ok; ISS_1002=1.6 ok] (2 position(s) in scope) |

- Recorded expectation for TEST_0110: 'PASS'; observed: 'BREACH (calculated value 30,000,000)'.
- current yields BREACH, matching the observed result.
- C1 yields PASS, matching the recorded expectation.
- C2 yields PASS, matching the recorded expectation.
- _Computed by the supported-subset evaluator on synthetic inputs. It is not equivalent to a real compliance calculation engine; run the scenario in the target engine to validate._

### VT2: Synthetic scenario chosen to separate the current configuration from each candidate

Basis: generated synthetic scenario (bounded search over position sizes). Discriminating: yes.

Portfolio: FIELD_PORTFOLIO_NAV=1,000,000,000, FIELD_PORTFOLIO_TOTAL_MV=1,250,000,000

| position | ASSET_CLASS | COUNTRY | DAYS_TO_LIQUIDATE | DELTA | ISSUER_ID | ISSUER_TYPE | NOTIONAL | POSITION_VALUE | RATING_BUCKET | REGION | SECTOR | SHARES_HELD | SHARES_OUTSTANDING |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| P1 | EQUITY | US | 2 | 1 | ISS_A | CORPORATE | 40,000,000 | 30,000,000 | IG | NA | INDUST | 6,000,000 | 100,000,000 |
| P2 | EQUITY | US | 2 | 1 | ISS_A | CORPORATE | -20,000,000 | 30,000,000 | IG | NA | INDUST | 6,000,000 | 100,000,000 |
| P3 | BOND | US | 2 | 1 | ISS_C | CORPORATE | 25,000,000 | 25,000,000 | IG | NA | INDUST | 6,000,000 | 100,000,000 |
| P4 | DERIVATIVE | US | 2 | 1 | ISS_D | CORPORATE | 25,000,000 | 25,000,000 | IG | NA | INDUST | 6,000,000 | 100,000,000 |
| P5 | CASH | US | 2 | 1 | ISS_E | CORPORATE | 25,000,000 | 25,000,000 | IG | NA | INDUST | 6,000,000 | 100,000,000 |

| Configuration | Outcome | Detail |
|---|---|---|
| current: current configuration of RULE_01110 | BREACH | BREACH [ISS_A=60,000,000 BREACH; ISS_C=25,000,000 BREACH; ISS_D=25,000,000 BREACH; ISS_E=25,000,000 BREACH] (5 position(s) in scope) |
| C1: calculation_field: CALC_POSITION_MV -> CALC_POSITION_WEIGHT_PCT_NAV | BREACH | BREACH [ISS_A=6 BREACH; ISS_C=2.5 ok; ISS_D=2.5 ok; ISS_E=2.5 ok] (5 position(s) in scope) |
| C2: calculation_field: CALC_POSITION_MV -> CALC_POSITION_WEIGHT_PCT_TMV | PASS | PASS [ISS_A=4.8 ok; ISS_C=2 ok; ISS_D=2 ok; ISS_E=2 ok] (5 position(s) in scope) |

- If the target engine reports BREACH [ISS_A=60,000,000 BREACH; ISS_C=25,000,000 BREACH; ISS_D=25,000,000 BREACH; ISS_E=25,000,000 BREACH] (5 position(s) in scope), that is consistent with 'current'.
- If the target engine reports BREACH [ISS_A=6 BREACH; ISS_C=2.5 ok; ISS_D=2.5 ok; ISS_E=2.5 ok] (5 position(s) in scope), that is consistent with 'C1'.
- If the target engine reports PASS [ISS_A=4.8 ok; ISS_C=2 ok; ISS_D=2 ok; ISS_E=2 ok] (5 position(s) in scope), that is consistent with 'C2'.
- _Computed by the supported-subset evaluator on synthetic inputs. It is not equivalent to a real compliance calculation engine; run the scenario in the target engine to validate._

## Suggested analyst note

```
Investigation of RULE_01110: status READY_FOR_VALIDATION.
- Unit mismatch: CALC_POSITION_MV produces CURRENCY values but the threshold 5 is in PERCENT. The comparison mixes incompatible measures.
- Open question: The description says '% of the portfolio'. Should the limit be measured against NAV or total market value?
No configuration was changed by this investigation.
```

## Investigation steps

- **1. Load rule**: exact lookup found 1 occurrence(s); 1 note(s) and 1 test record(s) linked by rule_id
- **2. Understand requirement**: explicit signals from description: threshold={'value': 5.0, 'unit': 'PERCENT'}, bound_direction=UPPER, measure=RELATIVE, denominator=AMBIGUOUS, grouping=ISSUER; claims extracted from 1 note(s)
- **3. Inspect configuration**: status=BLOCKED; category=CONCENTRATION; rule_type=LIMIT; expression=CALC_POSITION_MV <= 5; security_filter=FILTER_ALL_POSITIONS; calculation_field=CALC_POSITION_MV; threshold=5; threshold_unit=PERCENT; aggregation=SUM; grouping=ISSUER; portfolios=['PF_ELM_CREDIT']
- **4. Investigate dependencies**: direct ['CALC_POSITION_MV', 'FILTER_ALL_POSITIONS'], indirect ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'], missing [], cycles [], unsupported []
- **5. Search comparable rules**: 5 comparable rule(s): RULE_01001 (3 difference(s)), RULE_01065 (3 difference(s)), RULE_01019 (4 difference(s)), RULE_01044 (4 difference(s)), RULE_01050 (4 difference(s))
- **6. Identify possible blockers**: ran deterministic checks: unit, threshold_value, operator, filter_logic, scope, grouping, aggregation, basis, note_conflicts, test_applicability, testing_evidence, threshold_review; 1 blocker-level finding(s)
- **7. Develop hypotheses**: 1 hypothesis(es); re-evaluated failed tests ['TEST_0110']
- **8. Evaluate potential corrections**: calc:CALC_POSITION_WEIGHT_PCT_NAV: PLAUSIBLE (2 field change(s)); calc:CALC_POSITION_WEIGHT_PCT_TMV: PLAUSIBLE (2 field change(s))
- **9. Identify validation requirements**: 2 validation test(s); discriminating: ['VT1', 'VT2']
- **10. Generate report**: status READY_FOR_VALIDATION

## Evidence

Excerpts marked *untrusted* are imported text; they were treated as data, never as instructions.

| Id | Type | Source | Record | Field | Excerpt / summary |
|---|---|---|---|---|---|
| E1 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 111) | rule RULE_01110 | rule_id | Rule record RULE_01110: "RULE_01110" |
| E2 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 111) | rule RULE_01110 | description | Rule description (explicit requirement wording): "Single issuer exposure must not exceed 5% of the portfolio." *(untrusted)* |
| E3 | NOTE | rule_notes.json (rule_notes.json, $.notes[162]) | note NOTE_00163 | text | Historical note by analyst_02 (2026-05-22T14:30:00): "Every issuer breaches. Requirement says 5% of the portfolio; calculation returns market value." *(untrusted)* |
| E4 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 2) | calculation CALC_POSITION_MV | expression | Definition of CALC_POSITION_MV: "FIELD_POSITION_VALUE" |
| E5 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 2) | calculation CALC_POSITION_MV | unit | Unit of CALC_POSITION_MV: "CURRENCY" |
| E6 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 2) | rule RULE_01001 | - | Comparable rule RULE_01001 (same security filter FILTER_ALL_POSITIONS; same rule type LIMIT; same category CONCENTRATION; same aggregation SUM; same grouping ISSUER; similar threshold (5 vs 5 PERCENT); similar description (50% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'])): "RULE_01001: No single issuer may exceed 5% of NAV." |
| E7 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 67) | rule RULE_01065 | - | Comparable rule RULE_01065 (same security filter FILTER_ALL_POSITIONS; same rule type LIMIT; same category CONCENTRATION; same aggregation SUM; same grouping ISSUER; similar threshold (5 vs 5 PERCENT); similar description (50% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'])): "RULE_01065: No single issuer may exceed 5% of NAV." |
| E8 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 20) | rule RULE_01019 | - | Comparable rule RULE_01019 (same security filter FILTER_ALL_POSITIONS; same rule type LIMIT; same category CONCENTRATION; same aggregation SUM; same grouping ISSUER; similar threshold (8 vs 5 PERCENT); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'])): "RULE_01019: No single issuer may exceed 8% of NAV." |
| E9 | NOTE | rule_notes.json (rule_notes.json, $.notes[27]) | note NOTE_00028 | text | Note on RULE_01019 that may explain a difference: "Threshold confirmed at 8% with the (fictional) mandate owner." *(untrusted)* |
| E10 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 46) | rule RULE_01044 | - | Comparable rule RULE_01044 (same security filter FILTER_ALL_POSITIONS; same rule type LIMIT; same category CONCENTRATION; same aggregation SUM; same grouping ISSUER; similar threshold (10 vs 5 PERCENT); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'])): "RULE_01044: No single issuer may exceed 10% of NAV." |
| E11 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 52) | rule RULE_01050 | - | Comparable rule RULE_01050 (same security filter FILTER_ALL_POSITIONS; same rule type LIMIT; same category CONCENTRATION; same aggregation SUM; same grouping ISSUER; similar description (50% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_POSITION_VALUE'])): "RULE_01050: No single issuer may exceed 5% of NAV." |
| E12 | NOTE | rule_notes.json (rule_notes.json, $.notes[76]) | note NOTE_00077 | text | Note on RULE_01050 that may explain a difference: "Every issuer above a tiny weight breaches. Threshold entered from the requirement sheet." *(untrusted)* |
| E13 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 111) | rule RULE_01110 | threshold_unit | Configured threshold unit: "PERCENT" |
| E14 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 111) | rule RULE_01110 | threshold | Configured threshold: "5.0" |
| E15 | DETERMINISTIC_CHECK | - | - | unit_consistency | Calculation unit CURRENCY differs from threshold unit PERCENT: "CALC_POSITION_MV.unit=CURRENCY; RULE_01110.threshold_unit=PERCENT" |
| E16 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 3) | calculation CALC_POSITION_WEIGHT_PCT_NAV | expression | Definition of candidate CALC_POSITION_WEIGHT_PCT_NAV: "CALC_POSITION_MV / FIELD_PORTFOLIO_NAV * 100" |
| E17 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 3) | calculation CALC_POSITION_WEIGHT_PCT_NAV | unit | Unit of candidate CALC_POSITION_WEIGHT_PCT_NAV: "PERCENT" |
| E18 | DETERMINISTIC_CHECK | - | - | denominator_match | CALC_POSITION_WEIGHT_PCT_NAV denominator NAV vs requirement '% of the portfolio': "requirement denominator AMBIGUOUS; candidate denominator NAV" |
| E19 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 2) | rule RULE_01001 | - | Precedent: RULE_01001 uses calculation_field=CALC_POSITION_WEIGHT_PCT_NAV (workflow ACTIVE, testing TESTED_SUCCESSFULLY); precedent is not proof: "RULE_01001: No single issuer may exceed 5% of NAV. [calculation_field=CALC_POSITION_WEIGHT_PCT_NAV, threshold 5 PERCENT]" |
| E20 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 3) | rule RULE_01002 | - | Precedent: RULE_01002 uses calculation_field=CALC_POSITION_WEIGHT_PCT_NAV (workflow CONFIGURED, testing UNKNOWN); precedent is not proof: "RULE_01002: Technology equities must not exceed 25% of NAV. [calculation_field=CALC_POSITION_WEIGHT_PCT_NAV, threshold 25 PERCENT]" |
| E21 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 4) | rule RULE_01003 | - | Precedent: RULE_01003 uses calculation_field=CALC_POSITION_WEIGHT_PCT_NAV (workflow CONFIGURED, testing UNKNOWN); precedent is not proof: "RULE_01003: Financial equities must not exceed 20% of NAV. [calculation_field=CALC_POSITION_WEIGHT_PCT_NAV, threshold 20 PERCENT]" |
| E22 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 4) | calculation CALC_POSITION_WEIGHT_PCT_TMV | expression | Definition of candidate CALC_POSITION_WEIGHT_PCT_TMV: "CALC_POSITION_MV / FIELD_PORTFOLIO_TOTAL_MV * 100" |
| E23 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 4) | calculation CALC_POSITION_WEIGHT_PCT_TMV | unit | Unit of candidate CALC_POSITION_WEIGHT_PCT_TMV: "PERCENT" |
| E24 | DETERMINISTIC_CHECK | - | - | denominator_match | CALC_POSITION_WEIGHT_PCT_TMV denominator TMV vs requirement '% of the portfolio': "requirement denominator AMBIGUOUS; candidate denominator TMV" |
| E25 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 111) | rule RULE_01110 | status | Workflow status: "BLOCKED" |
| E26 | TEST_RESULT | test_results.csv (test_results.csv, sheet 'test_results', row 12) | test_result TEST_0110 | outcome | Test TEST_0110 (2026-05-22): FAIL: "FAIL" |
| E27 | DETERMINISTIC_CHECK | - | - | testing_status | Testing status derived from test records: TESTING_FAILED: "1 test record(s); latest outcome decides; workflow status not used" |
| E28 | TEST_RESULT | test_results.csv (test_results.csv, sheet 'test_results', row 12) | test_result TEST_0110 | scenario_inputs | Failed test TEST_0110: expected 'PASS', actual 'BREACH (calculated value 30,000,000)': "Largest issuer 3% of NAV" |
| E29 | DETERMINISTIC_CHECK | - | - | reproduce:TEST_0110 | Current configuration on TEST_0110 inputs: BREACH: "BREACH [ISS_1001=30,000,000 BREACH; ISS_1002=20,000,000 BREACH] (2 position(s) in scope)" |
| E30 | DETERMINISTIC_CHECK | - | - | reproduce:TEST_0110:calc:CALC_POSITION_WEIGHT_PCT_NAV | Candidate calc:CALC_POSITION_WEIGHT_PCT_NAV on TEST_0110 inputs: PASS (expected PASS): "PASS [ISS_1001=3 ok; ISS_1002=2 ok] (2 position(s) in scope)" |
| E31 | DETERMINISTIC_CHECK | - | - | reproduce:TEST_0110:calc:CALC_POSITION_WEIGHT_PCT_TMV | Candidate calc:CALC_POSITION_WEIGHT_PCT_TMV on TEST_0110 inputs: PASS (expected PASS): "PASS [ISS_1001=2.4 ok; ISS_1002=1.6 ok] (2 position(s) in scope)" |

_Synthetic proof of concept. Findings are evidence-linked analysis, not verification; no rule configuration was modified._
