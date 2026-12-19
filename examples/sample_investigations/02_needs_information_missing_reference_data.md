# Investigation INV-RULE_01090-example02: RULE_01090

> SYNTHETIC DATA. This report analyses fictional records. It is evidence-linked analysis, not verification, and no rule configuration was modified.

**Status:** `NEEDS_INFORMATION` - No change can be recommended until the open questions are answered.  
**Created:** 2026-01-15T09:00:00+00:00  
**Mode:** offline (deterministic-engine)  
**Blocker types:** MISSING_REFERENCE_DATA

## Summary

RULE_01090 ('Restricted issuer prohibition'). Main finding: Reference list REF_RESTRICTED_ISSUERS (used by FILTER_RESTRICTED_ISSUERS) has no entries in the ingested reference data. Unable to recommend a specific change until 1 open question(s) are answered.

*Why this status:* Blocking information is missing or conflicting: MISSING_REFERENCE_DATA. No change is recommended until it is resolved.

## Rule configuration (as ingested)

| Field | Value |
|---|---|
| status | PENDING |
| category | ELIGIBILITY |
| rule_type | PROHIBITION |
| expression | CALC_POSITION_COUNT <= 0 |
| security_filter | FILTER_RESTRICTED_ISSUERS |
| calculation_field | CALC_POSITION_COUNT |
| threshold | 0 |
| threshold_unit | COUNT |
| aggregation | SUM |
| grouping | PORTFOLIO |
| portfolios | PF_ATLAS_GROWTH, PF_BOREAL_INCOME, PF_CEDAR_BALANCED, PF_DUNE_MACRO, PF_ELM_CREDIT, PF_FJORD_EM |
| description | Holdings in restricted issuers are prohibited. |
| source_ref | ds:fictional_workbook@45fb97f0d51f/Rules!R92 |

## Requirement signals

Explicit = stated in the rule description. Note claims are statements by the note's author.

| Attribute | Value | Origin | Passage | Evidence |
|---|---|---|---|---|
| threshold | value=0, unit=- | DESCRIPTION (explicit) | "are prohibited" | [E2] |
| bound_direction | UPPER | DESCRIPTION (explicit) | "are prohibited" | [E2] |

## Findings

### Observed facts

- F1 (CONTEXT): RULE_01090 ('Restricted issuer prohibition') loaded from fictional_compliance_workbook.xlsx, sheet 'Rules', row 92; workflow status PENDING (source label 'Pending'). [E1]
- F3 (CONTEXT): Calculation CALC_POSITION_COUNT is defined as '1' with unit COUNT. [E5] [E6]
- F4 (CONTEXT): Testing status from test records: UNKNOWN. [E13]

### Deterministic findings

- F2 **BLOCKER** (MISSING_REFERENCE_DATA): Reference list REF_RESTRICTED_ISSUERS (used by FILTER_RESTRICTED_ISSUERS) has no entries in the ingested reference data. [E4] [E3]

## Proposed corrections

None. The engine does not propose changes the evidence does not support.
## Comparable rules

Similar configurations are precedent, not proof that either rule is correct or tested.

- **RULE_01009** (workflow DRAFT, testing UNKNOWN) [E7]; similar because: same calculation field CALC_POSITION_COUNT; same rule type PROHIBITION; same category ELIGIBILITY; same aggregation SUM; same grouping PORTFOLIO; similar description (67% word overlap); similar dependency structure (shares ['FIELD_ISSUER_ID'])
  - Differences: security_filter: FILTER_RESTRICTED_ISSUERS vs FILTER_SANCTIONED_ISSUERS; portfolios: PF_ATLAS_GROWTH, PF_BOREAL_INCOME, PF_CEDAR_BALANCED, PF_DUNE_MACRO, PF_ELM_CREDIT, PF_FJORD_EM vs PF_DUNE_MACRO, PF_ELM_CREDIT, PF_FJORD_EM
- **RULE_01028** (workflow ACTIVE, testing TESTED_SUCCESSFULLY) [E8]; similar because: same calculation field CALC_POSITION_COUNT; same rule type PROHIBITION; same category ELIGIBILITY; same aggregation SUM; same grouping PORTFOLIO; similar description (67% word overlap); similar dependency structure (shares ['FIELD_ISSUER_ID'])
  - Differences: security_filter: FILTER_RESTRICTED_ISSUERS vs FILTER_SANCTIONED_ISSUERS; portfolios: PF_ATLAS_GROWTH, PF_BOREAL_INCOME, PF_CEDAR_BALANCED, PF_DUNE_MACRO, PF_ELM_CREDIT, PF_FJORD_EM vs PF_ATLAS_GROWTH
- **RULE_01053** (workflow DRAFT, testing UNKNOWN) [E9]; similar because: same calculation field CALC_POSITION_COUNT; same rule type PROHIBITION; same category ELIGIBILITY; same aggregation SUM; same grouping PORTFOLIO; similar description (67% word overlap); similar dependency structure (shares ['FIELD_ISSUER_ID'])
  - Differences: security_filter: FILTER_RESTRICTED_ISSUERS vs FILTER_SANCTIONED_ISSUERS; portfolios: PF_ATLAS_GROWTH, PF_BOREAL_INCOME, PF_CEDAR_BALANCED, PF_DUNE_MACRO, PF_ELM_CREDIT, PF_FJORD_EM vs PF_BOREAL_INCOME, PF_CEDAR_BALANCED, PF_DUNE_MACRO
- **RULE_01074** (workflow PENDING, testing UNKNOWN) [E10]; similar because: same calculation field CALC_POSITION_COUNT; same rule type PROHIBITION; same category ELIGIBILITY; same aggregation SUM; same grouping PORTFOLIO; similar description (67% word overlap); similar dependency structure (shares ['FIELD_ISSUER_ID'])
  - Differences: security_filter: FILTER_RESTRICTED_ISSUERS vs FILTER_SANCTIONED_ISSUERS; portfolios: PF_ATLAS_GROWTH, PF_BOREAL_INCOME, PF_CEDAR_BALANCED, PF_DUNE_MACRO, PF_ELM_CREDIT, PF_FJORD_EM vs PF_CEDAR_BALANCED, PF_DUNE_MACRO, PF_ELM_CREDIT
- **RULE_01096** (workflow CONFIGURED, testing UNKNOWN) [E11]; similar because: same calculation field CALC_POSITION_COUNT; same rule type PROHIBITION; same category ELIGIBILITY; same aggregation SUM; same grouping PORTFOLIO; similar description (67% word overlap); similar dependency structure (shares ['FIELD_ISSUER_ID'])
  - Differences: security_filter: FILTER_RESTRICTED_ISSUERS vs FILTER_SANCTIONED_ISSUERS; portfolios: PF_ATLAS_GROWTH, PF_BOREAL_INCOME, PF_CEDAR_BALANCED, PF_DUNE_MACRO, PF_ELM_CREDIT, PF_FJORD_EM vs PF_CEDAR_BALANCED, PF_ELM_CREDIT

## Open questions (missing information)

- **Q1** (reference data owner): Supply the reference data for REF_RESTRICTED_ISSUERS (or confirm its source). _Why: Membership tests against an absent list cannot be evaluated; no configuration change would fix missing data._ [E4] [E3]

## Recommended validation tests

No evaluable scenario could be built; validation depends on the open questions.
## Suggested analyst note

```
Investigation of RULE_01090: status NEEDS_INFORMATION.
- Reference list REF_RESTRICTED_ISSUERS (used by FILTER_RESTRICTED_ISSUERS) has no entries in the ingested reference data.
- Open question: Supply the reference data for REF_RESTRICTED_ISSUERS (or confirm its source).
No configuration was changed by this investigation.
```

## Investigation steps

- **1. Load rule**: exact lookup found 1 occurrence(s); 1 note(s) and 0 test record(s) linked by rule_id
- **2. Understand requirement**: explicit signals from description: threshold={'value': 0.0, 'unit': None}, bound_direction=UPPER; claims extracted from 0 note(s)
- **3. Inspect configuration**: status=PENDING; category=ELIGIBILITY; rule_type=PROHIBITION; expression=CALC_POSITION_COUNT <= 0; security_filter=FILTER_RESTRICTED_ISSUERS; calculation_field=CALC_POSITION_COUNT; threshold=0; threshold_unit=COUNT; aggregation=SUM; grouping=PORTFOLIO; portfolios=['PF_ATLAS_GROWTH', 'PF_BOREAL_INCOME', 'PF_CEDAR_BALANCED', 'PF_DUNE_MACRO', 'PF_ELM_CREDIT', 'PF_FJORD_EM']
- **4. Investigate dependencies**: direct ['CALC_POSITION_COUNT', 'FILTER_RESTRICTED_ISSUERS'], indirect ['FIELD_ISSUER_ID', 'REF_RESTRICTED_ISSUERS'], missing ['REF_RESTRICTED_ISSUERS'], cycles [], unsupported []
- **5. Search comparable rules**: 5 comparable rule(s): RULE_01009 (2 difference(s)), RULE_01028 (2 difference(s)), RULE_01053 (2 difference(s)), RULE_01074 (2 difference(s)), RULE_01096 (2 difference(s))
- **6. Identify possible blockers**: ran deterministic checks: unit, threshold_value, operator, filter_logic, scope, grouping, aggregation, basis, note_conflicts, test_applicability, testing_evidence, threshold_review; 1 blocker-level finding(s)
- **7. Develop hypotheses**: 0 hypothesis(es); re-evaluated failed tests none (no structured inputs)
- **8. Evaluate potential corrections**: no candidates
- **9. Identify validation requirements**: no evaluable candidate configuration; validation depends on missing information
- **10. Generate report**: status NEEDS_INFORMATION

## Evidence

Excerpts marked *untrusted* are imported text; they were treated as data, never as instructions.

| Id | Type | Source | Record | Field | Excerpt / summary |
|---|---|---|---|---|---|
| E1 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 92) | rule RULE_01090 | rule_id | Rule record RULE_01090: "RULE_01090" |
| E2 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 92) | rule RULE_01090 | description | Rule description (explicit requirement wording): "Holdings in restricted issuers are prohibited." *(untrusted)* |
| E3 | ABSENCE | - | reference_list REF_RESTRICTED_ISSUERS | - | No reference data rows exist for list REF_RESTRICTED_ISSUERS |
| E4 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Filters', row 17) | filter FILTER_RESTRICTED_ISSUERS | expression | Filter FILTER_RESTRICTED_ISSUERS referencing REF_RESTRICTED_ISSUERS: "FIELD_ISSUER_ID IN REF_RESTRICTED_ISSUERS" |
| E5 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 13) | calculation CALC_POSITION_COUNT | expression | Definition of CALC_POSITION_COUNT: "1" |
| E6 | DEFINITION | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Calculations', row 13) | calculation CALC_POSITION_COUNT | unit | Unit of CALC_POSITION_COUNT: "COUNT" |
| E7 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 10) | rule RULE_01009 | - | Comparable rule RULE_01009 (same calculation field CALC_POSITION_COUNT; same rule type PROHIBITION; same category ELIGIBILITY; same aggregation SUM; same grouping PORTFOLIO; similar description (67% word overlap); similar dependency structure (shares ['FIELD_ISSUER_ID'])): "RULE_01009: Holdings in sanctioned issuers are prohibited." |
| E8 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 29) | rule RULE_01028 | - | Comparable rule RULE_01028 (same calculation field CALC_POSITION_COUNT; same rule type PROHIBITION; same category ELIGIBILITY; same aggregation SUM; same grouping PORTFOLIO; similar description (67% word overlap); similar dependency structure (shares ['FIELD_ISSUER_ID'])): "RULE_01028: Holdings in sanctioned issuers are prohibited." |
| E9 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 55) | rule RULE_01053 | - | Comparable rule RULE_01053 (same calculation field CALC_POSITION_COUNT; same rule type PROHIBITION; same category ELIGIBILITY; same aggregation SUM; same grouping PORTFOLIO; similar description (67% word overlap); similar dependency structure (shares ['FIELD_ISSUER_ID'])): "RULE_01053: Holdings in sanctioned issuers are prohibited." |
| E10 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 76) | rule RULE_01074 | - | Comparable rule RULE_01074 (same calculation field CALC_POSITION_COUNT; same rule type PROHIBITION; same category ELIGIBILITY; same aggregation SUM; same grouping PORTFOLIO; similar description (67% word overlap); similar dependency structure (shares ['FIELD_ISSUER_ID'])): "RULE_01074: Holdings in sanctioned issuers are prohibited." |
| E11 | PRECEDENT | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 98) | rule RULE_01096 | - | Comparable rule RULE_01096 (same calculation field CALC_POSITION_COUNT; same rule type PROHIBITION; same category ELIGIBILITY; same aggregation SUM; same grouping PORTFOLIO; similar description (67% word overlap); similar dependency structure (shares ['FIELD_ISSUER_ID'])): "RULE_01096: Holdings in sanctioned issuers are prohibited." |
| E12 | SOURCE_RECORD | fictional_compliance_workbook.xlsx (fictional_compliance_workbook.xlsx, sheet 'Rules', row 92) | rule RULE_01090 | status | Workflow status: "PENDING" |
| E13 | DETERMINISTIC_CHECK | - | - | testing_status | Testing status derived from test records: UNKNOWN: "0 test record(s); latest outcome decides; workflow status not used" |

_Synthetic proof of concept. Findings are evidence-linked analysis, not verification; no rule configuration was modified._
