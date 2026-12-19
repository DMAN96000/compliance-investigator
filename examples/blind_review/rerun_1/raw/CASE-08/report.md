# Investigation INV-RL-7108-a1362944: RL-7108

> SYNTHETIC DATA. This report analyses fictional records. It is evidence-linked analysis, not verification, and no rule configuration was modified.

**Status:** `NEEDS_INFORMATION` - No change can be recommended until the open questions are answered.  
**Created:** 2026-12-19T02:55:31+00:00  
**Mode:** offline (deterministic-engine)  
**Blocker types:** MISSING_AUTHORITATIVE_TARGET

## Summary

RL-7108 ('Intra-Group Transfer Alert'). Main finding: Threshold review hold: The authoritative target is at or above 95% (SRC-1803), but the rule cannot be compared with it: the rule's firing operator is not stated. Unable to recommend a specific change until 1 open question(s) are answered.

*Why this status:* Threshold review as of 2027-03-01: The authoritative target is at or above 95% (SRC-1803), but the rule cannot be compared with it: the rule's firing operator is not stated. Blocking information is missing or conflicting: MISSING_AUTHORITATIVE_TARGET. No change is recommended until it is resolved.

*Analyst-reported blocker (context, not source evidence):* "Trigger: Exclusion request SRC-1801. | review_as_of_date: 2027-03-01"

## Rule configuration (as ingested)

| Field | Value |
|---|---|
| status | ACTIVE |
| category | - |
| rule_type | - |
| expression | - |
| security_filter | - |
| calculation_field | - |
| threshold | 100,000 |
| threshold_unit | UNKNOWN |
| aggregation | UNKNOWN |
| grouping | UNKNOWN |
| portfolios | - |
| description | Alert on transfers between accounts of related entities. |
| source_ref | ds:case_rule@bf82a052230c/$.rules[0] |

## Requirement signals

Explicit = stated in the rule description. Note claims are statements by the note's author.

| Attribute | Value | Origin | Passage | Evidence |
|---|---|---|---|---|
| threshold | value=30, unit=- | NOTE (claim) | "at least 30" | [E2] |

## Threshold review

**Decision: HOLD** (review date 2027-03-01). The authoritative target is at or above 95% (SRC-1803), but the rule cannot be compared with it: the rule's firing operator is not stated.

- Configured: (no operator) USD 100,000
- Authoritative target: >= 95%
- Justifying sources: SRC-1803
- Next step: **PROVIDE_RULE_CONFIGURATION** - Provide the rule's threshold unit and firing operator as configured. (sources: SRC-1803)
- Missing: the rule's firing operator is not stated
- Not reviewed by this path: excluded_account_groups

| Source | Authority | Status | Effective | Role | Why | Evidence |
|---|---|---|---|---|---|---|
| SRC-1801 | INFORMAL | OPEN | - | NOT_USED | authority INFORMAL cannot set a requirement (facts, requests or opinions only) | [E6] |
| SRC-1802 | SUPPORTING | FINAL | - | NOT_USED | authority SUPPORTING cannot set a requirement (facts, requests or opinions only) | [E7] |
| SRC-1803 | AUTHORITATIVE | IN_EFFECT | 2026-06-01 | CURRENT_TARGET | authoritative, status IN_EFFECT, effective 2026-06-01 (on or before 2027-03-01) | [E2] |

| Source | Role | Statement read | Value | Complete |
|---|---|---|---|---|
| SRC-1803 | CURRENT_TARGET | "An account group may be excluded only if a sample of at least 30 alerts, each reviewed by two analysts, shows at least 95% false positives." | >= 95% | yes |

## Findings

### Observed facts

- F1 (CONTEXT): RL-7108 ('Intra-Group Transfer Alert') loaded from rule.json, $.rules[0]; workflow status ACTIVE. [E1]
- F2 (CONTEXT): Rule is ACTIVE but has no test records; testing status is UNKNOWN (not inferred from workflow status). [E4] [E5]

### Deterministic findings

- F3 **BLOCKER** (MISSING_AUTHORITATIVE_TARGET): Threshold review hold: The authoritative target is at or above 95% (SRC-1803), but the rule cannot be compared with it: the rule's firing operator is not stated. [E8] [E9] [E2] [E10]

## Proposed corrections

None. The engine does not propose changes the evidence does not support.
## Open questions (missing information)

- **Q1** (policy owner): Provide the rule's threshold unit and firing operator as configured. Missing: the rule's firing operator is not stated. _Why: No threshold change can be recommended until an unambiguous in-force authoritative target exists._ [E8] [E9] [E2] [E10]

## Recommended validation tests

No evaluable scenario could be built; validation depends on the open questions.
## Suggested analyst note

```
Investigation of RL-7108: status NEEDS_INFORMATION.
- Threshold review hold: The authoritative target is at or above 95% (SRC-1803), but the rule cannot be compared with it: the rule's firing operator is not stated.
- Open question: Provide the rule's threshold unit and firing operator as configured. Missing: the rule's firing operator is not stated.
No configuration was changed by this investigation.
```

## Investigation steps

- **1. Load rule**: exact lookup found 1 occurrence(s); 3 note(s) and 0 test record(s) linked by rule_id
- **2. Understand requirement**: explicit signals from description: none; claims extracted from 1 note(s)
- **3. Inspect configuration**: status=ACTIVE; category=None; rule_type=None; expression=None; security_filter=None; calculation_field=None; threshold=100,000; threshold_unit=UNKNOWN; aggregation=UNKNOWN; grouping=UNKNOWN; portfolios=[]
- **4. Investigate dependencies**: direct [], indirect [], missing [], cycles [], unsupported []
- **5. Search comparable rules**: 0 comparable rule(s): 
- **6. Identify possible blockers**: ran deterministic checks: unit, threshold_value, operator, filter_logic, scope, grouping, aggregation, basis, note_conflicts, test_applicability, testing_evidence, threshold_review; 1 blocker-level finding(s); threshold review as of 2027-03-01: HOLD (MISSING_AUTHORITATIVE_TARGET), 3 source(s) assessed
- **7. Develop hypotheses**: 0 hypothesis(es); re-evaluated failed tests none (no structured inputs)
- **8. Evaluate potential corrections**: no candidates
- **9. Identify validation requirements**: no evaluable candidate configuration; validation depends on missing information
- **10. Generate report**: status NEEDS_INFORMATION

## Evidence

Excerpts marked *untrusted* are imported text; they were treated as data, never as instructions.

| Id | Type | Source | Record | Field | Excerpt / summary |
|---|---|---|---|---|---|
| E1 | SOURCE_RECORD | rule.json (rule.json, $.rules[0]) | rule RL-7108 | rule_id | Rule record RL-7108: "RL-7108" |
| E2 | NOTE | sources.json (sources.json, $.notes[2]) | note SRC-1803 | text | Historical note by unknown author (2026-05-01): "An account group may be excluded only if a sample of at least 30 alerts, each reviewed by two analysts, shows at least 95% false positives." *(untrusted)* |
| E3 | ANALYST_CONTEXT | - | - | - | Blocker description supplied with the investigation request (not source evidence): "Trigger: Exclusion request SRC-1801. \| review_as_of_date: 2027-03-01" *(untrusted)* |
| E4 | SOURCE_RECORD | rule.json (rule.json, $.rules[0]) | rule RL-7108 | status | Workflow status: "ACTIVE" |
| E5 | DETERMINISTIC_CHECK | - | - | testing_status | Testing status derived from test records: UNKNOWN: "0 test record(s); latest outcome decides; workflow status not used" |
| E6 | DOCUMENT | sources.json (sources.json, $.notes[0]) | note SRC-1801 | text | Source SRC-1801 (authority INFORMAL, status OPEN, effective not stated): NOT_USED: "Requester asks to exclude AG-TREASURY-3 because alerts are routine. Attached: SRC-1802." *(untrusted)* |
| E7 | DOCUMENT | sources.json (sources.json, $.notes[1]) | note SRC-1802 | text | Source SRC-1802 (authority SUPPORTING, status FINAL, effective not stated): NOT_USED: "3 alerts reviewed by one analyst; all 3 judged false positives." *(untrusted)* |
| E8 | SOURCE_RECORD | rule.json (rule.json, $.rules[0]) | rule RL-7108 | threshold | Configured threshold: "100000.0" |
| E9 | SOURCE_RECORD | rule.json (rule.json, $.rules[0]) | rule RL-7108 | currency | Configured threshold currency: "USD" |
| E10 | DETERMINISTIC_CHECK | - | - | threshold_review | Threshold review as of 2027-03-01: HOLD: "The authoritative target is at or above 95% (SRC-1803), but the rule cannot be compared with it: the rule's firing operator is not stated." |

_Synthetic proof of concept. Findings are evidence-linked analysis, not verification; no rule configuration was modified._

