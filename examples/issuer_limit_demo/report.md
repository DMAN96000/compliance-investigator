# Investigation INV-RULE_03070-example05: RULE_03070

> SYNTHETIC DATA. This report analyses fictional records. It is evidence-linked analysis, not verification, and no rule configuration was modified.

**Status:** `POSSIBLE_RESOLUTION` - A minimal correction is supported by evidence but has NOT been validated.  
**Created:** 2026-01-15T09:00:00+00:00  
**Mode:** offline (deterministic-engine)  
**Blocker types:** INCORRECT_THRESHOLD

## Summary

RULE_03070 ('Single issuer concentration - Larch long-only equity'). Main finding: The configured threshold (above 7%) is less sensitive than the in-force authoritative target above 5% (IPS-LARCH-4.2). Smallest supported correction (C1): threshold 7 -> 5. Requires validation.

*Why this status:* A deterministic defect was found and exactly one minimal correction per defect is supported by explicit evidence. It still requires validation in the target engine; it is not verified.

## Rule configuration (as ingested)

| Field | Value |
|---|---|
| status | ACTIVE |
| category | CONCENTRATION |
| rule_type | LIMIT |
| expression | CALC_POSITION_WEIGHT_PCT_NAV <= 7 |
| security_filter | - |
| calculation_field | CALC_POSITION_WEIGHT_PCT_NAV |
| threshold | 7 |
| threshold_unit | PERCENT |
| aggregation | SUM |
| grouping | ISSUER |
| portfolios | PF_LARCH_EQUITY |
| description | Limits each issuer's combined exposure, as a percentage of NAV, in the long-only portfolio. |
| source_ref | ds:issuer_limit_rules@23cbdea689ca/$.rules[0] |

## Requirement signals

Explicit = stated in the rule description. Note claims are statements by the note's author.

| Attribute | Value | Origin | Passage | Evidence |
|---|---|---|---|---|
| grouping | ISSUER | DESCRIPTION (explicit) | "each issuer" | [E2] |
| aggregation | SUM | DESCRIPTION (explicit) | "combined" | [E2] |
| threshold | value=5, unit=PERCENT | NOTE (claim) | "may exceed 5%" | [E3] |
| measure | RELATIVE | NOTE (claim) | "% of NAV" | [E3] |
| denominator | NAV | NOTE (claim) | "% of NAV" | [E3] |
| grouping | ISSUER | NOTE (claim) | "single issuer" | [E3] |

## Threshold review

**Decision: CHANGE_SUPPORTED** (review date 2026-12-01). The configured threshold (above 7%) is less sensitive than the in-force authoritative target above 5% (IPS-LARCH-4.2).

- Configured: > 7%
- Authoritative target: > 5% (the configuration is less strict)
- Stricter than target allowed: yes
- Recommended change (C1, pending review): threshold: 7 -> 5
- Recommended change (C1, pending review): expression: CALC_POSITION_WEIGHT_PCT_NAV <= 7 -> CALC_POSITION_WEIGHT_PCT_NAV <= 5
- Justifying sources: IPS-LARCH-4.2
- Next step: **SUBMIT_CHANGE_FOR_REVIEW** - Submit the change threshold: 7 -> 5 for review. (sources: IPS-LARCH-4.2)

| Source | Authority | Status | Effective | Role | Why | Evidence |
|---|---|---|---|---|---|---|
| IPS-LARCH-4.2 | AUTHORITATIVE | IN_EFFECT | 2026-01-01 | CURRENT_TARGET | authoritative, status IN_EFFECT, effective 2026-01-01 (on or before 2026-12-01) | [E3] |

| Source | Role | Statement read | Value | Complete |
|---|---|---|---|---|
| IPS-LARCH-4.2 | CURRENT_TARGET | "No single issuer may exceed 5% of NAV, counting all securities of that issuer together." | > 5% | yes |
| IPS-LARCH-4.2 | CURRENT_TARGET | "An issuer at exactly 5% of NAV is within the limit and passes" | > 5% | yes |
| IPS-LARCH-4.2 | CURRENT_TARGET | "a breach occurs only above 5%." | > 5% | yes |

## Findings

### Observed facts

- F1 (CONTEXT): RULE_03070 ('Single issuer concentration - Larch long-only equity') loaded from rules.json, $.rules[0]; workflow status ACTIVE (source label 'Active'). [E1]
- F2 (CONTEXT): Calculation CALC_POSITION_WEIGHT_PCT_NAV is defined as 'CALC_POSITION_MV / FIELD_PORTFOLIO_NAV * 100' with unit PERCENT. [E4] [E5]
- F3 (CONTEXT): Rule is ACTIVE but has no test records; testing status is UNKNOWN (not inferred from workflow status). [E6] [E7]

### Deterministic findings

- F4 **BLOCKER** (INCORRECT_THRESHOLD): The configured threshold (above 7%) is less sensitive than the in-force authoritative target above 5% (IPS-LARCH-4.2). [E8] [E9] [E10] [E3] [E11]

## Hypotheses

- **H1** [SUPPORTED] The threshold does not meet the in-force authoritative target (IPS-LARCH-4.2).
  - Supporting: [E3] [E11]
  - Contradicting: none
  - Validation: VT1, VT2, VT3

## Proposed corrections

### C1: rule RULE_03070 - SUPPORTED, RECOMMENDED (pending validation)

| Field | Current | Proposed |
|---|---|---|
| threshold | `7` | `5` |
| expression | `CALC_POSITION_WEIGHT_PCT_NAV <= 7` | `CALC_POSITION_WEIGHT_PCT_NAV <= 5` |

- Reason: The configured threshold (above 7%) is less sensitive than the in-force authoritative target above 5% (IPS-LARCH-4.2).
- Supporting evidence: [E3] [E11]
- Contradicting evidence: none
- Behavioral impact: Only the threshold of RULE_03070 changes (kept as configured: calculation_field CALC_POSITION_WEIGHT_PCT_NAV = CALC_POSITION_MV / FIELD_PORTFOLIO_NAV * 100, aggregation SUM, grouping ISSUER); other parameters are not reviewed by this path.
- Affected rules: RULE_03070
- Required validation: Run one exactly at the target and one just above it in the target engine; only the latter should fire. See VT1, VT2, VT3.
- Remaining uncertainty: Decided as of 2026-12-01 from typed source metadata; the source text was parsed conservatively and should be confirmed by the reviewer.

## Open questions (missing information)

None recorded.

## Recommended validation tests

### VT1: Supplied scenario S1_ISSUER_AT_6_PCT: Two securities of ISS_FERN total 60,000 on a NAV of 1,000,000 (3% each, 6% combined)

Basis: supplied synthetic scenario S1_ISSUER_AT_6_PCT (analyst input, not source evidence). Discriminating: yes.

Portfolio: FIELD_PORTFOLIO_NAV=1,000,000

| position | ASSET_CLASS | ISSUER_ID | POSITION_VALUE | security_id |
|---|---|---|---|---|
| P1 | EQUITY | ISS_FERN | 30,000 | SEC_FERN_ORD |
| P2 | EQUITY | ISS_FERN | 30,000 | SEC_FERN_PREF |
| P3 | EQUITY | ISS_ALDER | 40,000 | SEC_ALDER_ORD |

| Configuration | Outcome | Detail |
|---|---|---|
| current: current configuration of RULE_03070 | PASS | PASS [ISS_FERN=6 ok; ISS_ALDER=4 ok] (3 position(s) in scope) |
| C1: threshold: 7 -> 5 | BREACH | BREACH [ISS_FERN=6 BREACH; ISS_ALDER=4 ok] (3 position(s) in scope) |

Calculation, current (current configuration of RULE_03070):

```
CALC_POSITION_WEIGHT_PCT_NAV = FIELD_POSITION_VALUE / FIELD_PORTFOLIO_NAV * 100
P1 [FIELD_ISSUER_ID=ISS_FERN]: 30,000 / 1,000,000 * 100 = 3
P2 [FIELD_ISSUER_ID=ISS_FERN]: 30,000 / 1,000,000 * 100 = 3
P3 [FIELD_ISSUER_ID=ISS_ALDER]: 40,000 / 1,000,000 * 100 = 4
issuer ISS_FERN: SUM(P1 3, P2 3) = 6; passes if 6 <= 7 -> PASS
  for comparison, each position alone: P1 3 within the limit, P2 3 within the limit (the rule tests the issuer total)
issuer ISS_ALDER: SUM(P3 4) = 4; passes if 4 <= 7 -> PASS
```

Calculation, C1 (threshold: 7 -> 5):

```
CALC_POSITION_WEIGHT_PCT_NAV = FIELD_POSITION_VALUE / FIELD_PORTFOLIO_NAV * 100
P1 [FIELD_ISSUER_ID=ISS_FERN]: 30,000 / 1,000,000 * 100 = 3
P2 [FIELD_ISSUER_ID=ISS_FERN]: 30,000 / 1,000,000 * 100 = 3
P3 [FIELD_ISSUER_ID=ISS_ALDER]: 40,000 / 1,000,000 * 100 = 4
issuer ISS_FERN: SUM(P1 3, P2 3) = 6; passes if 6 <= 5 -> BREACH
  for comparison, each position alone: P1 3 within the limit, P2 3 within the limit (the rule tests the issuer total)
issuer ISS_ALDER: SUM(P3 4) = 4; passes if 4 <= 5 -> PASS
```

- current yields PASS: PASS [ISS_FERN=6 ok; ISS_ALDER=4 ok] (3 position(s) in scope).
- C1 yields BREACH: BREACH [ISS_FERN=6 BREACH; ISS_ALDER=4 ok] (3 position(s) in scope).
- The configurations disagree on this scenario.
- _Computed by the supported-subset evaluator on synthetic inputs. It is not equivalent to a real compliance calculation engine; run the scenario in the target engine to validate._

### VT2: Supplied scenario S2_ISSUER_AT_5_PCT_BOUNDARY: Boundary control: ISS_FERN totals exactly 50,000 on a NAV of 1,000,000 (5% combined)

Basis: supplied synthetic scenario S2_ISSUER_AT_5_PCT_BOUNDARY (analyst input, not source evidence). Discriminating: no.

Portfolio: FIELD_PORTFOLIO_NAV=1,000,000

| position | ASSET_CLASS | ISSUER_ID | POSITION_VALUE | security_id |
|---|---|---|---|---|
| P1 | EQUITY | ISS_FERN | 20,000 | SEC_FERN_ORD |
| P2 | EQUITY | ISS_FERN | 30,000 | SEC_FERN_PREF |
| P3 | EQUITY | ISS_ALDER | 40,000 | SEC_ALDER_ORD |

| Configuration | Outcome | Detail |
|---|---|---|
| current: current configuration of RULE_03070 | PASS | PASS [ISS_FERN=5 ok; ISS_ALDER=4 ok] (3 position(s) in scope) |
| C1: threshold: 7 -> 5 | PASS | PASS [ISS_FERN=5 ok; ISS_ALDER=4 ok] (3 position(s) in scope) |

Calculation, current (current configuration of RULE_03070):

```
CALC_POSITION_WEIGHT_PCT_NAV = FIELD_POSITION_VALUE / FIELD_PORTFOLIO_NAV * 100
P1 [FIELD_ISSUER_ID=ISS_FERN]: 20,000 / 1,000,000 * 100 = 2
P2 [FIELD_ISSUER_ID=ISS_FERN]: 30,000 / 1,000,000 * 100 = 3
P3 [FIELD_ISSUER_ID=ISS_ALDER]: 40,000 / 1,000,000 * 100 = 4
issuer ISS_FERN: SUM(P1 2, P2 3) = 5; passes if 5 <= 7 -> PASS
  for comparison, each position alone: P1 2 within the limit, P2 3 within the limit (the rule tests the issuer total)
issuer ISS_ALDER: SUM(P3 4) = 4; passes if 4 <= 7 -> PASS
```

Calculation, C1 (threshold: 7 -> 5):

```
CALC_POSITION_WEIGHT_PCT_NAV = FIELD_POSITION_VALUE / FIELD_PORTFOLIO_NAV * 100
P1 [FIELD_ISSUER_ID=ISS_FERN]: 20,000 / 1,000,000 * 100 = 2
P2 [FIELD_ISSUER_ID=ISS_FERN]: 30,000 / 1,000,000 * 100 = 3
P3 [FIELD_ISSUER_ID=ISS_ALDER]: 40,000 / 1,000,000 * 100 = 4
issuer ISS_FERN: SUM(P1 2, P2 3) = 5; passes if 5 <= 5 -> PASS
  for comparison, each position alone: P1 2 within the limit, P2 3 within the limit (the rule tests the issuer total)
issuer ISS_ALDER: SUM(P3 4) = 4; passes if 4 <= 5 -> PASS
```

- current yields PASS: PASS [ISS_FERN=5 ok; ISS_ALDER=4 ok] (3 position(s) in scope).
- C1 yields PASS: PASS [ISS_FERN=5 ok; ISS_ALDER=4 ok] (3 position(s) in scope).
- Every configuration gives the same outcome on this scenario (a control).
- _Computed by the supported-subset evaluator on synthetic inputs. It is not equivalent to a real compliance calculation engine; run the scenario in the target engine to validate._

### VT3: Supplied scenario S3_NAV_MISSING: Same positions as S1, but the portfolio NAV is not supplied

Basis: supplied synthetic scenario S3_NAV_MISSING (analyst input, not source evidence). Discriminating: no.

Portfolio: no portfolio-level inputs supplied.

| position | ASSET_CLASS | ISSUER_ID | POSITION_VALUE | security_id |
|---|---|---|---|---|
| P1 | EQUITY | ISS_FERN | 30,000 | SEC_FERN_ORD |
| P2 | EQUITY | ISS_FERN | 30,000 | SEC_FERN_PREF |
| P3 | EQUITY | ISS_ALDER | 40,000 | SEC_ALDER_ORD |

| Configuration | Outcome | Detail |
|---|---|---|
| current: current configuration of RULE_03070 | HOLD | HOLD (missing input: FIELD_PORTFOLIO_NAV; no result is computed) |
| C1: threshold: 7 -> 5 | HOLD | HOLD (missing input: FIELD_PORTFOLIO_NAV; no result is computed) |

Calculation, current (current configuration of RULE_03070):

```
CALC_POSITION_WEIGHT_PCT_NAV = FIELD_POSITION_VALUE / FIELD_PORTFOLIO_NAV * 100
HOLD: FIELD_PORTFOLIO_NAV is missing (needed by P1, P2, P3); no value is assumed and no result is computed
```

Calculation, C1 (threshold: 7 -> 5):

```
CALC_POSITION_WEIGHT_PCT_NAV = FIELD_POSITION_VALUE / FIELD_PORTFOLIO_NAV * 100
HOLD: FIELD_PORTFOLIO_NAV is missing (needed by P1, P2, P3); no value is assumed and no result is computed
```

- current yields HOLD: missing FIELD_PORTFOLIO_NAV; no PASS or BREACH is computed.
- C1 yields HOLD: missing FIELD_PORTFOLIO_NAV; no PASS or BREACH is computed.
- _Computed by the supported-subset evaluator on synthetic inputs. It is not equivalent to a real compliance calculation engine; run the scenario in the target engine to validate._

## Suggested analyst note

```
Investigation of RULE_03070: status POSSIBLE_RESOLUTION.
- The configured threshold (above 7%) is less sensitive than the in-force authoritative target above 5% (IPS-LARCH-4.2).
- Proposed (C1, pending validation): threshold: 7 -> 5.
No configuration was changed by this investigation.
```

## Investigation steps

- **1. Load rule**: exact lookup found 1 occurrence(s); 1 note(s) and 0 test record(s) linked by rule_id
- **2. Understand requirement**: explicit signals from description: grouping=ISSUER, aggregation=SUM; claims extracted from 1 note(s)
- **3. Inspect configuration**: status=ACTIVE; category=CONCENTRATION; rule_type=LIMIT; expression=CALC_POSITION_WEIGHT_PCT_NAV <= 7; security_filter=None; calculation_field=CALC_POSITION_WEIGHT_PCT_NAV; threshold=7; threshold_unit=PERCENT; aggregation=SUM; grouping=ISSUER; portfolios=['PF_LARCH_EQUITY']
- **4. Investigate dependencies**: direct ['CALC_POSITION_WEIGHT_PCT_NAV'], indirect ['CALC_POSITION_MV', 'FIELD_PORTFOLIO_NAV', 'FIELD_POSITION_VALUE'], missing [], cycles [], unsupported []
- **5. Search comparable rules**: 0 comparable rule(s): 
- **6. Identify possible blockers**: ran deterministic checks: unit, threshold_value, operator, filter_logic, scope, grouping, aggregation, basis, note_conflicts, test_applicability, testing_evidence, threshold_review; 1 blocker-level finding(s); threshold review as of 2026-12-01: CHANGE_SUPPORTED, 1 source(s) assessed
- **7. Develop hypotheses**: 1 hypothesis(es); re-evaluated failed tests none (no structured inputs)
- **8. Evaluate potential corrections**: threshold_review: SUPPORTED (2 field change(s))
- **9. Identify validation requirements**: 3 validation test(s); discriminating: ['VT1']; no generated scenario (supplied VT1 already separate(s) every configuration)
- **10. Generate report**: status POSSIBLE_RESOLUTION

## Evidence

Excerpts marked *untrusted* are imported text; they were treated as data, never as instructions.

| Id | Type | Source | Record | Field | Excerpt / summary |
|---|---|---|---|---|---|
| E1 | SOURCE_RECORD | rules.json (rules.json, $.rules[0]) | rule RULE_03070 | rule_id | Rule record RULE_03070: "RULE_03070" |
| E2 | SOURCE_RECORD | rules.json (rules.json, $.rules[0]) | rule RULE_03070 | description | Rule description (explicit requirement wording): "Limits each issuer's combined exposure, as a percentage of NAV, in the long-only portfolio." *(untrusted)* |
| E3 | NOTE | sources.json (sources.json, $.notes[0]) | note IPS-LARCH-4.2 | text | Historical note by unknown author (2025-11-14): "Larch Long-Only Equity investment policy (fictional), section 4.2. No single issuer may exceed 5% of NAV, counting all securities of that issuer together. An issuer at exactly 5% of NAV is within the limit and passes; a breach occurs only above 5%." *(untrusted)* |
| E4 | DEFINITION | calculations.json (calculations.json, $.calculations[1]) | calculation CALC_POSITION_WEIGHT_PCT_NAV | expression | Definition of CALC_POSITION_WEIGHT_PCT_NAV: "CALC_POSITION_MV / FIELD_PORTFOLIO_NAV * 100" |
| E5 | DEFINITION | calculations.json (calculations.json, $.calculations[1]) | calculation CALC_POSITION_WEIGHT_PCT_NAV | unit | Unit of CALC_POSITION_WEIGHT_PCT_NAV: "PERCENT" |
| E6 | SOURCE_RECORD | rules.json (rules.json, $.rules[0]) | rule RULE_03070 | status | Workflow status: "ACTIVE" |
| E7 | DETERMINISTIC_CHECK | - | - | testing_status | Testing status derived from test records: UNKNOWN: "0 test record(s); latest outcome decides; workflow status not used" |
| E8 | SOURCE_RECORD | rules.json (rules.json, $.rules[0]) | rule RULE_03070 | threshold | Configured threshold: "7.0" |
| E9 | SOURCE_RECORD | rules.json (rules.json, $.rules[0]) | rule RULE_03070 | expression | Rule expression (pass condition; the rule fires on its complement): "CALC_POSITION_WEIGHT_PCT_NAV <= 7" |
| E10 | SOURCE_RECORD | rules.json (rules.json, $.rules[0]) | rule RULE_03070 | threshold_unit | Configured threshold unit: "PERCENT" |
| E11 | DETERMINISTIC_CHECK | - | - | threshold_review | Threshold review as of 2026-12-01: CHANGE_SUPPORTED: "The configured threshold (above 7%) is less sensitive than the in-force authoritative target above 5% (IPS-LARCH-4.2)." |

_Synthetic proof of concept. Findings are evidence-linked analysis, not verification; no rule configuration was modified._
