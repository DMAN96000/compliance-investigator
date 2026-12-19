# Investigation INV-RULE_01100-example03: RULE_01100

> SYNTHETIC DATA. This report analyses fictional records. It is evidence-linked analysis, not verification, and no rule configuration was modified.

**Status:** `NEEDS_INFORMATION` - No change can be recommended until the open questions are answered.  
**Created:** 2026-01-15T09:00:00+00:00  
**Mode:** offline (deterministic-engine)  
**Blocker types:** CONFLICTING_EVIDENCE

## Summary

RULE_01100 ('Derivative leverage limit'). Main finding: Sources disagree on the basis: GROSS per E3; NET per E4. A later note is not assumed to supersede an earlier one. Unable to recommend a specific change until 1 open question(s) are answered.

*Why this status:* Blocking information is missing or conflicting: CONFLICTING_EVIDENCE. No change is recommended until it is resolved.

## Rule configuration (as ingested)

| Field | Value |
|---|---|
| status | BLOCKED |
| category | EXPOSURE |
| rule_type | LIMIT |
| expression | CALC_GROSS_DERIV_EXPOSURE_PCT_NAV <= 100 |
| security_filter | FILTER_DERIVATIVES |
| calculation_field | CALC_GROSS_DERIV_EXPOSURE_PCT_NAV |
| threshold | 100 |
| threshold_unit | PERCENT |
| aggregation | SUM |
| grouping | PORTFOLIO |
| portfolios | PF_DUNE_MACRO |
| description | Total derivative leverage must not exceed 100% of NAV. |
| source_ref | ds:fictional_workbook@45fb97f0d51f/Rules!R102 |

## Requirement signals

Explicit = stated in the rule description. Note claims are statements by the note's author.

| Attribute | Value | Origin | Passage | Evidence |
|---|---|---|---|---|
| threshold | value=100, unit=PERCENT | DESCRIPTION (explicit) | "must not exceed 100%" | [E2] |
| bound_direction | UPPER | DESCRIPTION (explicit) | "must not exceed" | [E2] |
| measure | RELATIVE | DESCRIPTION (explicit) | "% of NAV" | [E2] |
| denominator | NAV | DESCRIPTION (explicit) | "% of NAV" | [E2] |
| scope | field=FIELD_ASSET_CLASS, value=DERIVATIVE, term=derivative | DESCRIPTION (explicit) | "derivative" | [E2] |
| basis | GROSS | NOTE (claim) | "gross" | [E3] |
| basis | NET | NOTE (claim) | "net" | [E4] |

## Findings

### Observed facts

- F1 (CONTEXT): RULE_01100 ('Derivative leverage limit') loaded from fictional_compliance_workbook.xlsx, sheet 'Rules', row 102; workflow status BLOCKED (source label 'Blocked'). [E1]
- F2 (CONTEXT): Calculation CALC_GROSS_DERIV_EXPOSURE_PCT_NAV is defined as 'CALC_GROSS_DERIV_EXPOSURE / FIELD_PORTFOLIO_NAV * 100' with unit PERCENT. [E5] [E6]
- F3 **BLOCKER** (CONFLICTING_EVIDENCE): Sources disagree on the basis: GROSS per E3; NET per E4. A later note is not assumed to supersede an earlier one. [E3] [E4]
- F4 (CONTEXT): Testing status from test records: TESTING_FAILED. [E17] [E16]

### Deterministic findings

- F5 (CONTEXT): Re-evaluating the recorded configuration on TEST_0109's inputs reproduces the observed result (BREACH [PORTFOLIO=110 BREACH] (2 position(s) in scope)), so the configuration explains the failure. (Supported-subset evaluator; not the target engine.) [E18] [E19]

## Hypotheses

- **H1** [CONTESTED] The requirement intends net exposure (per E4).
  - Supporting: [E4] [E20]
  - Contradicting: [E3]
  - Validation: VT1, VT2

## Proposed corrections

### C1: rule RULE_01100 - CONTESTED, not recommended

| Field | Current | Proposed |
|---|---|---|
| calculation_field | `CALC_GROSS_DERIV_EXPOSURE_PCT_NAV` | `CALC_NET_DERIV_EXPOSURE_PCT_NAV` |
| expression | `CALC_GROSS_DERIV_EXPOSURE_PCT_NAV <= 100` | `CALC_NET_DERIV_EXPOSURE_PCT_NAV <= 100` |

- Reason: CALC_NET_DERIV_EXPOSURE_PCT_NAV has the same unit (PERCENT) and denominator and measures net exposure.
- Supporting evidence: [E4] [E14] [E20]
- Contradicting evidence: [E3]
- Behavioral impact: Only the calculation field of RULE_01100 changes; filter, threshold, aggregation and grouping are unchanged.
- Affected rules: RULE_01100
- Required validation: Use a book with offsetting long and short positions; gross and net results differ. See VT1, VT2.
- Remaining uncertainty: Depends on confirming the intended basis.

## Comparable rules

Similar configurations are precedent, not proof that either rule is correct or tested.

- **RULE_01022** (workflow ACTIVE, testing TESTED_SUCCESSFULLY) [E7]; similar because: same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; same security filter FILTER_DERIVATIVES; same rule type LIMIT; same category EXPOSURE; same aggregation SUM; same grouping PORTFOLIO; similar threshold (100 vs 100 PERCENT); similar description (50% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'])
  - Differences: portfolios: PF_DUNE_MACRO vs PF_BOREAL_INCOME, PF_CEDAR_BALANCED
- **RULE_01089** (workflow ACTIVE, testing UNKNOWN) [E8]; similar because: same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; same security filter FILTER_DERIVATIVES; same rule type LIMIT; same category EXPOSURE; same aggregation SUM; same grouping PORTFOLIO; similar threshold (100 vs 100 PERCENT); similar description (50% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'])
  - Differences: portfolios: PF_DUNE_MACRO vs PF_CEDAR_BALANCED
- **RULE_01004** (workflow ACTIVE, testing TESTED_SUCCESSFULLY) [E9]; similar because: same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; same security filter FILTER_DERIVATIVES; same rule type LIMIT; same category EXPOSURE; same aggregation SUM; same grouping PORTFOLIO; similar threshold (50 vs 100 PERCENT); similar description (33% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'])
  - Differences: expression: CALC_GROSS_DERIV_EXPOSURE_PCT_NAV <= 100 vs CALC_GROSS_DERIV_EXPOSURE_PCT_NAV <= 50; threshold: 100 vs 50; portfolios: PF_DUNE_MACRO vs PF_CEDAR_BALANCED
- **RULE_01047** (workflow ACTIVE, testing TESTED_SUCCESSFULLY) [E10]; similar because: same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; same security filter FILTER_DERIVATIVES; same rule type LIMIT; same category EXPOSURE; same aggregation SUM; same grouping PORTFOLIO; similar threshold (150 vs 100 PERCENT); similar description (33% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'])
  - Differences: expression: CALC_GROSS_DERIV_EXPOSURE_PCT_NAV <= 100 vs CALC_GROSS_DERIV_EXPOSURE_PCT_NAV <= 150; threshold: 100 vs 150; portfolios: PF_DUNE_MACRO vs PF_ATLAS_GROWTH, PF_BOREAL_INCOME, PF_ELM_CREDIT
- **RULE_01068** (workflow CONFIGURED, testing UNKNOWN) [E11]; similar because: same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; same security filter FILTER_DERIVATIVES; same rule type LIMIT; same category EXPOSURE; same aggregation SUM; same grouping PORTFOLIO; similar threshold (50 vs 100 PERCENT); similar description (33% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'])
  - Differences: expression: CALC_GROSS_DERIV_EXPOSURE_PCT_NAV <= 100 vs CALC_GROSS_DERIV_EXPOSURE_PCT_NAV <= 50; threshold: 100 vs 50; portfolios: PF_DUNE_MACRO vs PF_ATLAS_GROWTH

## Open questions (missing information)

- **Q1** (requirement owner / client): Which statement about the basis is authoritative (GROSS vs NET)? _Why: The historical record contains conflicting requirement statements; no correction can be supported until resolved._ [E3] [E4]

## Recommended validation tests

### VT1: Re-run recorded test TEST_0109 against each configuration

Basis: recorded test inputs (TEST_0109). Discriminating: yes.

Portfolio: FIELD_PORTFOLIO_NAV=1,000,000,000, FIELD_PORTFOLIO_TOTAL_MV=1,250,000,000

| position | ASSET_CLASS | ISSUER_ID | NOTIONAL | POSITION_VALUE |
|---|---|---|---|---|
| D1 | DERIVATIVE | ISS_0901 | 700,000,000 | 9,000,000 |
| D2 | DERIVATIVE | ISS_0902 | -400,000,000 | -5,000,000 |

| Configuration | Outcome | Detail |
|---|---|---|
| current: current configuration of RULE_01100 | BREACH | BREACH [PORTFOLIO=110 BREACH] (2 position(s) in scope) |
| C1: calculation_field: CALC_GROSS_DERIV_EXPOSURE_PCT_NAV -> CALC_NET_DERIV_EXPOSURE_PCT_NAV | PASS | PASS [PORTFOLIO=30 ok] (2 position(s) in scope) |

- Recorded expectation for TEST_0109: 'PASS'; observed: 'BREACH (calculated value 110)'.
- current yields BREACH, matching the observed result.
- C1 yields PASS, matching the recorded expectation.
- _Computed by the supported-subset evaluator on synthetic inputs. It is not equivalent to a real compliance calculation engine; run the scenario in the target engine to validate._

### VT2: Synthetic scenario chosen to separate the current configuration from each candidate

Basis: generated synthetic scenario (bounded search over position sizes). Discriminating: yes.

Portfolio: FIELD_PORTFOLIO_NAV=1,000,000,000, FIELD_PORTFOLIO_TOTAL_MV=1,250,000,000

| position | ASSET_CLASS | COUNTRY | DAYS_TO_LIQUIDATE | DELTA | ISSUER_ID | ISSUER_TYPE | NOTIONAL | POSITION_VALUE | RATING_BUCKET | REGION | SECTOR | SHARES_HELD | SHARES_OUTSTANDING |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| P1 | DERIVATIVE | US | 2 | 1 | ISS_A | CORPORATE | 800,000,000 | 600,000,000 | IG | NA | INDUST | 6,000,000 | 100,000,000 |
| P2 | DERIVATIVE | US | 2 | 1 | ISS_A | CORPORATE | -400,000,000 | 600,000,000 | IG | NA | INDUST | 6,000,000 | 100,000,000 |
| P3 | EQUITY | US | 2 | 1 | ISS_C | CORPORATE | 500,000,000 | 500,000,000 | IG | NA | INDUST | 6,000,000 | 100,000,000 |

| Configuration | Outcome | Detail |
|---|---|---|
| current: current configuration of RULE_01100 | BREACH | BREACH [PORTFOLIO=120 BREACH] (2 position(s) in scope) |
| C1: calculation_field: CALC_GROSS_DERIV_EXPOSURE_PCT_NAV -> CALC_NET_DERIV_EXPOSURE_PCT_NAV | PASS | PASS [PORTFOLIO=40 ok] (2 position(s) in scope) |

- If the target engine reports BREACH [PORTFOLIO=120 BREACH] (2 position(s) in scope), that is consistent with 'current'.
- If the target engine reports PASS [PORTFOLIO=40 ok] (2 position(s) in scope), that is consistent with 'C1'.
- _Computed by the supported-subset evaluator on synthetic inputs. It is not equivalent to a real compliance calculation engine; run the scenario in the target engine to validate._

## Suggested analyst note

```
Investigation of RULE_01100: status NEEDS_INFORMATION.
- Sources disagree on the basis: GROSS per E3; NET per E4. A later note is not assumed to supersede an earlier one.
- Open question: Which statement about the basis is authoritative (GROSS vs NET)?
No configuration was changed by this investigation.
```

## Investigation steps

- **1. Load rule**: exact lookup found 1 occurrence(s); 3 note(s) and 1 test record(s) linked by rule_id
- **2. Understand requirement**: explicit signals from description: threshold={'value': 100.0, 'unit': 'PERCENT'}, bound_direction=UPPER, measure=RELATIVE, denominator=NAV, scope={'field': 'FIELD_ASSET_CLASS', 'value': 'DERIVATIVE', 'term': 'derivative'}; claims extracted from 2 note(s)
- **3. Inspect configuration**: status=BLOCKED; category=EXPOSURE; rule_type=LIMIT; expression=CALC_GROSS_DERIV_EXPOSURE_PCT_NAV <= 100; security_filter=FILTER_DERIVATIVES; calculation_field=CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; threshold=100; threshold_unit=PERCENT; aggregation=SUM; grouping=PORTFOLIO; portfolios=['PF_DUNE_MACRO']
- **4. Investigate dependencies**: direct ['CALC_GROSS_DERIV_EXPOSURE_PCT_NAV', 'FILTER_DERIVATIVES'], indirect ['CALC_GROSS_DERIV_EXPOSURE', 'FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'], missing [], cycles [], unsupported []
- **5. Search comparable rules**: 5 comparable rule(s): RULE_01022 (1 difference(s)), RULE_01089 (1 difference(s)), RULE_01004 (3 difference(s)), RULE_01047 (3 difference(s)), RULE_01068 (3 difference(s))
- **6. Identify possible blockers**: ran deterministic checks: unit, threshold_value, operator, filter_logic, scope, grouping, aggregation, basis, note_conflicts, test_applicability, testing_evidence, threshold_review; 1 blocker-level finding(s)
- **7. Develop hypotheses**: 1 hypothesis(es); re-evaluated failed tests ['TEST_0109']
- **8. Evaluate potential corrections**: calc:CALC_NET_DERIV_EXPOSURE_PCT_NAV: CONTESTED (2 field change(s))
- **9. Identify validation requirements**: 2 validation test(s); discriminating: ['VT1', 'VT2']
- **10. Generate report**: status NEEDS_INFORMATION

## Evidence

Excerpts marked *untrusted* are imported text; they were treated as data, never as instructions.

| Id | Type | Source | Record | Field | Excerpt / summary |
|---|---|---|---|---|---|
| E1 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 102) | rule RULE_01100 | rule_id | Rule record RULE_01100: "RULE_01100" |
| E2 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 102) | rule RULE_01100 | description | Rule description (explicit requirement wording): "Total derivative leverage must not exceed 100% of NAV." *(untrusted)* |
| E3 | NOTE | rule_notes.json (rule_notes.json, $.notes[147]) | note NOTE_00148 | text | Historical note by client_liaison_01 (2026-03-02T10:30:00): "Client confirmed the leverage limit applies to gross derivative exposure." *(untrusted)* |
| E4 | NOTE | rule_notes.json (rule_notes.json, $.notes[148]) | note NOTE_00149 | text | Historical note by analyst_02 (2026-04-10T16:05:00): "Per call with the client, leverage should be measured on a net basis, with longs offsetting shorts." *(untrusted)* |
| E5 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 9) | calculation CALC_GROSS_DERIV_EXPOSURE_PCT_NAV | expression | Definition of CALC_GROSS_DERIV_EXPOSURE_PCT_NAV: "CALC_GROSS_DERIV_EXPOSURE / FIELD_PORTFOLIO_NAV * 100" |
| E6 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 9) | calculation CALC_GROSS_DERIV_EXPOSURE_PCT_NAV | unit | Unit of CALC_GROSS_DERIV_EXPOSURE_PCT_NAV: "PERCENT" |
| E7 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 23) | rule RULE_01022 | - | Comparable rule RULE_01022 (same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; same security filter FILTER_DERIVATIVES; same rule type LIMIT; same category EXPOSURE; same aggregation SUM; same grouping PORTFOLIO; similar threshold (100 vs 100 PERCENT); similar description (50% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'])): "RULE_01022: Gross derivative exposure must not exceed 100% of NAV." |
| E8 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 91) | rule RULE_01089 | - | Comparable rule RULE_01089 (same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; same security filter FILTER_DERIVATIVES; same rule type LIMIT; same category EXPOSURE; same aggregation SUM; same grouping PORTFOLIO; similar threshold (100 vs 100 PERCENT); similar description (50% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'])): "RULE_01089: Gross derivative exposure must not exceed 100% of NAV." |
| E9 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 5) | rule RULE_01004 | - | Comparable rule RULE_01004 (same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; same security filter FILTER_DERIVATIVES; same rule type LIMIT; same category EXPOSURE; same aggregation SUM; same grouping PORTFOLIO; similar threshold (50 vs 100 PERCENT); similar description (33% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'])): "RULE_01004: Gross derivative exposure must not exceed 50% of NAV." |
| E10 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 49) | rule RULE_01047 | - | Comparable rule RULE_01047 (same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; same security filter FILTER_DERIVATIVES; same rule type LIMIT; same category EXPOSURE; same aggregation SUM; same grouping PORTFOLIO; similar threshold (150 vs 100 PERCENT); similar description (33% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'])): "RULE_01047: Gross derivative exposure must not exceed 150% of NAV." |
| E11 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 70) | rule RULE_01068 | - | Comparable rule RULE_01068 (same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV; same security filter FILTER_DERIVATIVES; same rule type LIMIT; same category EXPOSURE; same aggregation SUM; same grouping PORTFOLIO; similar threshold (50 vs 100 PERCENT); similar description (33% word overlap); similar dependency structure (shares ['FIELD_ASSET_CLASS', 'FIELD_NOTIONAL', 'FIELD_PORTFOLIO_NAV'])): "RULE_01068: Gross derivative exposure must not exceed 50% of NAV." |
| E12 | DETERMINISTIC_CHECK | - | - | scope_match | Scope terms in the description vs constraints of FILTER_DERIVATIVES: "all scope terms are reflected in the filter" |
| E13 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 9) | calculation CALC_GROSS_DERIV_EXPOSURE_PCT_NAV | description | Description of CALC_GROSS_DERIV_EXPOSURE_PCT_NAV: "Gross derivative exposure as a percentage of NAV." *(untrusted)* |
| E14 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 10) | calculation CALC_NET_DERIV_EXPOSURE_PCT_NAV | description | Description of candidate CALC_NET_DERIV_EXPOSURE_PCT_NAV: "Net derivative exposure as a percentage of NAV." *(untrusted)* |
| E15 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 102) | rule RULE_01100 | status | Workflow status: "BLOCKED" |
| E16 | TEST_RESULT | test_results.csv (test_results.csv, sheet 'test_results', row 11) | test_result TEST_0109 | outcome | Test TEST_0109 (2026-04-12): FAIL: "FAIL" |
| E17 | DETERMINISTIC_CHECK | - | - | testing_status | Testing status derived from test records: TESTING_FAILED: "1 test record(s); latest outcome decides; workflow status not used" |
| E18 | TEST_RESULT | test_results.csv (test_results.csv, sheet 'test_results', row 11) | test_result TEST_0109 | scenario_inputs | Failed test TEST_0109: expected 'PASS', actual 'BREACH (calculated value 110)': "Long 700m / short 400m derivative book, NAV 1bn" |
| E19 | DETERMINISTIC_CHECK | - | - | reproduce:TEST_0109 | Current configuration on TEST_0109 inputs: BREACH: "BREACH [PORTFOLIO=110 BREACH] (2 position(s) in scope)" |
| E20 | DETERMINISTIC_CHECK | - | - | reproduce:TEST_0109:calc:CALC_NET_DERIV_EXPOSURE_PCT_NAV | Candidate calc:CALC_NET_DERIV_EXPOSURE_PCT_NAV on TEST_0109 inputs: PASS (expected PASS): "PASS [PORTFOLIO=30 ok] (2 position(s) in scope)" |

_Synthetic proof of concept. Findings are evidence-linked analysis, not verification; no rule configuration was modified._
