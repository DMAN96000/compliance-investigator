# Investigation INV-RL-7101-be3226e0: RL-7101

> SYNTHETIC DATA. This report analyses fictional records. It is evidence-linked analysis, not verification, and no rule configuration was modified.

**Status:** `POSSIBLE_RESOLUTION` - A minimal correction is supported by evidence but has NOT been validated.  
**Created:** 2026-12-19T02:55:23+00:00  
**Mode:** offline (deterministic-engine)  
**Blocker types:** INCORRECT_THRESHOLD

## Summary

RL-7101 ('Single-Day Outbound Transfer Alert'). Main finding: The configured threshold (at or above USD 50,000) is less sensitive than the in-force authoritative target at or above USD 25,000 (SRC-1101). Smallest supported correction (C1): threshold 50,000 -> 25,000. Requires validation.

*Why this status:* A deterministic defect was found and exactly one minimal correction per defect is supported by explicit evidence. It still requires validation in the target engine; it is not verified.

*Analyst-reported blocker (context, not source evidence):* "Trigger: Scheduled quarterly review (no requester). | review_as_of_date: 2027-03-01"

## Rule configuration (as ingested)

| Field | Value |
|---|---|
| status | ACTIVE |
| category | - |
| rule_type | - |
| expression | - |
| security_filter | - |
| calculation_field | - |
| threshold | 50,000 |
| threshold_unit | UNKNOWN |
| aggregation | UNKNOWN |
| grouping | UNKNOWN |
| portfolios | - |
| description | Alert when an account's total outbound transfers in one calendar day reach the policy amount. |
| source_ref | ds:case_rule@b369521a2290/$.rules[0] |

## Threshold review

**Decision: CHANGE_SUPPORTED** (review date 2027-03-01). The configured threshold (at or above USD 50,000) is less sensitive than the in-force authoritative target at or above USD 25,000 (SRC-1101).

- Configured: >= USD 50,000
- Authoritative target: >= USD 25,000 (less strict)
- Stricter than target allowed: yes
- Recommended change (C1, pending review): threshold: 50,000 -> 25,000
- Justifying sources: SRC-1101
- Next step: **SUBMIT_CHANGE_FOR_REVIEW** - Submit the change threshold: 50000.0 -> 25000.0 for review. (sources: SRC-1101)
- Not reviewed by this path: window

| Source | Authority | Status | Effective | Role | Why | Evidence |
|---|---|---|---|---|---|---|
| SRC-1101 | AUTHORITATIVE | IN_EFFECT | 2027-01-01 | CURRENT_TARGET | authoritative, status IN_EFFECT, effective 2027-01-01 (on or before 2027-03-01) | [E5] |
| SRC-1102 | SUPPORTING | FINAL | - | NOT_USED | authority SUPPORTING cannot set a requirement (facts, requests or opinions only) | [E6] |
| SRC-1103 | INFORMAL | OPEN | - | NOT_USED | authority INFORMAL cannot set a requirement (facts, requests or opinions only) | [E7] |

| Source | Role | Statement read | Value | Complete |
|---|---|---|---|---|
| SRC-1101 | CURRENT_TARGET | "Section 3.1: Single-day outbound transfers per account at or above USD 25,000 must generate an alert." | >= USD 25,000 | yes |

## Findings

### Observed facts

- F1 (CONTEXT): RL-7101 ('Single-Day Outbound Transfer Alert') loaded from rule.json, $.rules[0]; workflow status ACTIVE. [E1]
- F2 (CONTEXT): Rule is ACTIVE but has no test records; testing status is UNKNOWN (not inferred from workflow status). [E3] [E4]

### Deterministic findings

- F3 **BLOCKER** (INCORRECT_THRESHOLD): The configured threshold (at or above USD 50,000) is less sensitive than the in-force authoritative target at or above USD 25,000 (SRC-1101). [E8] [E9] [E10] [E5] [E11]

## Hypotheses

- **H1** [SUPPORTED] The threshold does not meet the in-force authoritative target (SRC-1101).
  - Supporting: [E5] [E11]
  - Contradicting: none

## Proposed corrections

### C1: rule RL-7101 - SUPPORTED, RECOMMENDED (pending validation)

| Field | Current | Proposed |
|---|---|---|
| threshold | `50,000` | `25,000` |

- Reason: The configured threshold (at or above USD 50,000) is less sensitive than the in-force authoritative target at or above USD 25,000 (SRC-1101).
- Supporting evidence: [E5] [E11]
- Contradicting evidence: none
- Behavioral impact: Only the threshold of RL-7101 changes; other parameters are not reviewed by this path (window).
- Affected rules: RL-7101
- Required validation: Run one case just below and one at the target in the target engine; only the latter should fire.
- Remaining uncertainty: Decided as of 2027-03-01 from typed source metadata; the source text was parsed conservatively and should be confirmed by the reviewer.

## Open questions (missing information)

None recorded.

## Recommended validation tests

No evaluable scenario could be built; validation depends on the open questions.
## Suggested analyst note

```
Investigation of RL-7101: status POSSIBLE_RESOLUTION.
- The configured threshold (at or above USD 50,000) is less sensitive than the in-force authoritative target at or above USD 25,000 (SRC-1101).
- Proposed (C1, pending validation): threshold: 50,000 -> 25,000.
No configuration was changed by this investigation.
```

## Investigation steps

- **1. Load rule**: exact lookup found 1 occurrence(s); 3 note(s) and 0 test record(s) linked by rule_id
- **2. Understand requirement**: explicit signals from description: none; claims extracted from 0 note(s)
- **3. Inspect configuration**: status=ACTIVE; category=None; rule_type=None; expression=None; security_filter=None; calculation_field=None; threshold=50,000; threshold_unit=UNKNOWN; aggregation=UNKNOWN; grouping=UNKNOWN; portfolios=[]
- **4. Investigate dependencies**: direct [], indirect [], missing [], cycles [], unsupported []
- **5. Search comparable rules**: 0 comparable rule(s): 
- **6. Identify possible blockers**: ran deterministic checks: unit, threshold_value, operator, filter_logic, scope, grouping, aggregation, basis, note_conflicts, test_applicability, testing_evidence, threshold_review; 1 blocker-level finding(s); threshold review as of 2027-03-01: CHANGE_SUPPORTED, 3 source(s) assessed
- **7. Develop hypotheses**: 1 hypothesis(es); re-evaluated failed tests none (no structured inputs)
- **8. Evaluate potential corrections**: threshold_review: SUPPORTED (1 field change(s))
- **9. Identify validation requirements**: no evaluable candidate configuration; validation depends on missing information
- **10. Generate report**: status POSSIBLE_RESOLUTION

## Evidence

Excerpts marked *untrusted* are imported text; they were treated as data, never as instructions.

| Id | Type | Source | Record | Field | Excerpt / summary |
|---|---|---|---|---|---|
| E1 | SOURCE_RECORD | rule.json (rule.json, $.rules[0]) | rule RL-7101 | rule_id | Rule record RL-7101: "RL-7101" |
| E2 | ANALYST_CONTEXT | - | - | - | Blocker description supplied with the investigation request (not source evidence): "Trigger: Scheduled quarterly review (no requester). \| review_as_of_date: 2027-03-01" *(untrusted)* |
| E3 | SOURCE_RECORD | rule.json (rule.json, $.rules[0]) | rule RL-7101 | status | Workflow status: "ACTIVE" |
| E4 | DETERMINISTIC_CHECK | - | - | testing_status | Testing status derived from test records: UNKNOWN: "0 test record(s); latest outcome decides; workflow status not used" |
| E5 | DOCUMENT | sources.json (sources.json, $.notes[0]) | note SRC-1101 | text | Source SRC-1101 (authority AUTHORITATIVE, status IN_EFFECT, effective 2027-01-01): CURRENT_TARGET: "Section 3.1: Single-day outbound transfers per account at or above USD 25,000 must generate an alert." *(untrusted)* |
| E6 | DOCUMENT | sources.json (sources.json, $.notes[1]) | note SRC-1102 | text | Source SRC-1102 (authority SUPPORTING, status FINAL, effective not stated): NOT_USED: "Review of 40 accounts found 9 single-day outbound totals between USD 26,000 and USD 48,500 that produced no alert." *(untrusted)* |
| E7 | DOCUMENT | sources.json (sources.json, $.notes[2]) | note SRC-1103 | text | Source SRC-1103 (authority INFORMAL, status OPEN, effective not stated): NOT_USED: "Requester asks for wider columns on the monthly alert report. No rule logic discussed." *(untrusted)* |
| E8 | SOURCE_RECORD | rule.json (rule.json, $.rules[0]) | rule RL-7101 | threshold | Configured threshold: "50000.0" |
| E9 | SOURCE_RECORD | rule.json (rule.json, $.rules[0]) | rule RL-7101 | threshold_operator | Configured firing operator: ">=" |
| E10 | SOURCE_RECORD | rule.json (rule.json, $.rules[0]) | rule RL-7101 | currency | Configured threshold currency: "USD" |
| E11 | DETERMINISTIC_CHECK | - | - | threshold_review | Threshold review as of 2027-03-01: CHANGE_SUPPORTED: "The configured threshold (at or above USD 50,000) is less sensitive than the in-force authoritative target at or above USD 25,000 (SRC-1101)." |

_Synthetic proof of concept. Findings are evidence-linked analysis, not verification; no rule configuration was modified._

