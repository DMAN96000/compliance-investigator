# Investigation workflow

`InvestigationEngine.investigate(rule_id, analyst_context=None)` runs ten steps. Each one is recorded in
`result.steps`. The rule is found by **exact identifier**. An unknown id returns `NEEDS_INFORMATION`
without guessing.

1. **Load rule.** Load every occurrence of the id. If two records state different values for a
   configuration field, the name, the description or the version (a field one source omits is not a
   disagreement), the rule's authority is unresolved. Each version is cited with its source, the
   analyst is asked which record governs, and the status is `NEEDS_INFORMATION` with no recommended
   change. Records that agree are treated as one rule. Load the
   notes and test records linked by `rule_id`. Note text matching instruction-like patterns is flagged
   `UNTRUSTED_CONTENT` and has no other effect.
2. **Understand requirement.** Extract signals from the description (explicit) and from notes (claims by
   their author). Signals cover threshold value and unit, upper or lower bound, absolute or relative
   measure, denominator (NAV, total market value, or ambiguous wording such as "of the portfolio"),
   gross or net basis, grouping, aggregation hints and scope. Scope uses dictionary terms. Analyst
   context is recorded as context, never as an instruction.
3. **Inspect configuration.** Record the configured fields as evidence.
4. **Dependencies.** Resolve direct and indirect dependencies. Missing calculations, filters and
   reference lists, cycles and unsupported syntax become blocker findings and open questions. A filter
   with a similar name is offered as a `PLAUSIBLE` candidate at most.
5. **Comparable rules.** Find up to five similar rules and record their differences, workflow status
   and testing status. They are precedent only: a comparable rule can support a candidate but never
   makes one `SUPPORTED` on its own.
6. **Deterministic checks.** unit, threshold value and scale, operator direction, filter logic (for
   example, a contradictory `AND` of equalities on one field), scope, grouping, aggregation, gross or
   net basis, note conflicts, test applicability, and testing evidence. Unit comparisons use a canonical scale, so 0.05
   RATIO and 5 PERCENT are equal.
7. **Hypotheses and recorded tests.** Re-evaluate each applicable failed test that has structured inputs
   with the simplified evaluator. Tests explicitly marked obsolete, superseded, for another rule version
   or out of scope are cited and skipped (see `data_model.md`, "Test applicability"):
   - If the current configuration reproduces the observed result, the configuration explains the failure.
   - If it reproduces the *expected* result, the failure is not explained by configuration
     (`UNEXPLAINED_TEST_FAILURE`).
   - A candidate that reproduces the expected result gains supporting evidence.
8. **Assess corrections.** A candidate is `SUPPORTED` only when explicit evidence (description wording,
   unit, dictionary scope, a reproduced test) agrees and nothing contradicts it. It is `CONTESTED` when
   sources disagree and `CONTRADICTED` when explicit evidence goes against it. If two candidates for the
   same defect both look supported, both are downgraded to `PLAUSIBLE`.
9. **Validation tests.** Build scenarios from recorded test inputs and from synthetic positions, using
   filter literals and a bounded search over position sizes. A test is *discriminating* when every
   evaluable configuration gives a different outcome or reported value. Interpretation lines say which
   result corresponds to which configuration.
10. **Assemble.** Decide the status in this order:
    - a blocking gap (missing definition, filter or reference data, cycle, unsupported syntax,
      conflicting evidence, testing gap) → `NEEDS_INFORMATION`;
    - every defect has exactly one `SUPPORTED` correction → `POSSIBLE_RESOLUTION`, recommending the
      minimal one;
    - a defect with two or more `PLAUSIBLE` corrections and a discriminating test → `READY_FOR_VALIDATION`;
    - any remaining defect or plausible or contested hypothesis → `NEEDS_INFORMATION`;
    - otherwise → `NO_SUPPORTED_RESOLUTION`.

## Minimal correction principle

Candidates change as few fields as possible. When an explicit threshold disagrees with a percentage
calculation, the calculation changes and the threshold is kept. When a filter's logic is wrong, the
filter changes, and every rule using that filter is listed in `affected_rules`. Each correction states
its behavioral impact, the validation it needs and what remains uncertain.

## Synthetic scenarios (examples/synthetic_data)

| Scenario | Rule | Result |
|---|---|---|
| A percent vs absolute | RULE_01025 | POSSIBLE_RESOLUTION: calculation → `CALC_GROSS_DERIV_EXPOSURE`; net alternative CONTRADICTED |
| B AND instead of OR in a shared filter | RULE_01041 | POSSIBLE_RESOLUTION on `FILTER_NA_EQUITY`; affects RULE_01041 and RULE_01043 |
| B2 operator direction | RULE_01042 | POSSIBLE_RESOLUTION `<=` → `>=` |
| C threshold scale | RULE_01050 | POSSIBLE_RESOLUTION 0.05 → 5 |
| D missing calculation | RULE_01060 | NEEDS_INFORMATION |
| E missing filter, similar name exists | RULE_01061 | NEEDS_INFORMATION (similar filter PLAUSIBLE only) |
| F gross vs net not stated | RULE_01070 | NEEDS_INFORMATION |
| G wrong scope | RULE_01080 | POSSIBLE_RESOLUTION filter → `FILTER_IG_CORP_BONDS` |
| H wrong aggregation | RULE_01085 | POSSIBLE_RESOLUTION MAX → SUM |
| I missing reference list | RULE_01090 | NEEDS_INFORMATION |
| J similar rules differ | RULE_01032 | NEEDS_INFORMATION (aggregation PLAUSIBLE) |
| K "tested" label, no passing test | RULE_01095 | NEEDS_INFORMATION (testing-evidence gap) |
| L no defensible correction | RULE_01099 | NO_SUPPORTED_RESOLUTION |
| M conflicting notes | RULE_01100 | NEEDS_INFORMATION (CONTESTED) |
| N circular dependency | RULE_01105 | NEEDS_INFORMATION |
| O NAV vs TMV denominator | RULE_01110 | READY_FOR_VALIDATION with a separating scenario |

Each row is asserted in `tests/test_investigations.py`.

## Model-assisted mode

`InvestigationAgent` runs the engine first. With an adapter, it sends a bounded summary of the result,
wrapped as untrusted data, and lets the model call read-only tools. It accepts only this JSON shape:
`narrative`, `cited_evidence`, `hypothesis_comments`, `additional_questions`. Unknown fields, unknown
evidence ids and unknown hypothesis ids are dropped and listed in `model.rejected_model_claims`.
Model-suggested questions are labelled as such. If the answer is invalid, the model gets one correction
request. Any failure (adapter error, timeout, step or tool-call bound, truncation, refusal, a second
invalid answer) produces an `INVESTIGATING` result with recommendations withdrawn and the diagnostics
recorded.
