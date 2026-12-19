# Rule Lab: analyst investigation checkpoint (first three DMAN cases)

All data is fictional. The configuration fields (`grouping: SECURITY_ID`, `ISSUER_ID`, ...) and the pseudo-expressions
belong to this repository's own fictional schema. They are not the syntax of any real compliance platform.

## What it does

An analyst gives Rule Lab a rule ID and a question or rejection comment. A model leads the investigation: it decides
which read-only tools to call and forms a recommendation. A deterministic validator then decides whether the
recommendation is supported before the analyst sees it.

```
analyst question --> model <--> read-only tools (existing retrieval + 4 case-bound deterministic tools)
                       |
                       v
                 JSON answer --> validator (re-runs replays, checks citations/fields/policy/retest/impact)
                       |                 | violations: one correction request, then HOLD with the reasons
                       v
          short card (default) + detailed report + session JSON, saved under <home>/rule_lab/
```

Entry points:

- `compliance-investigator demo-rule-lab [--detail]`: writes the DMAN fixture, ingests it, runs DMAN_R015 (with the
  three follow-ups), DMAN_R023 and DMAN_R026 using scripted model replies.
- `compliance-investigator rule-lab RULE_ID "QUESTION" [--follow-up Q]... [--as-of YYYY-MM-DD]` with
  `--model anthropic` (live model, needs the optional extra and credentials) or `--script turns.json` (replay model
  turns offline: a JSON list of `{"tool_calls": [{"name", "arguments"}]}` or `{"final": {...}}` steps). Without a
  model it refuses rather than guessing; the deterministic engine remains available as `investigate`.

Exit status: 0 when every turn was accepted, 3 when any answer was rejected or the model call failed, 2 on usage errors.

## Tools the model can call

Existing allowlisted retrieval tools: `get_rule`, `get_rule_configuration`, `get_rule_notes`, `get_test_results`,
`get_definition`, `get_definition_dependencies`, `get_rule_dependencies`, `find_rules_using_definition`,
`find_similar_rules`, `compare_rules`, `search_rule_descriptions`, `search_notes`, `get_source_record`.

New deterministic tools, bound to the rule under investigation (`rule_lab/tools.py`, logic in `rule_lab/case.py`):

| Tool | Returns |
|---|---|
| `get_applicable_policies` | Policy records linked to the rule or whose `portfolios` cover it (`ALL` included), with authority, status, effective date and `in_effect_as_of` for the explicit as-of date |
| `get_field_definitions` | Data-dictionary entries for one `FIELD_` id and whether the case has it |
| `replay_test` | Replays a recorded test's inputs with the existing simplified evaluator, on the current configuration or with what-if changes to `grouping`, `aggregation`, `threshold`, `security_filter`, `calculation_field`. Returns `CHK<n>` with groups, per-position contributions, missing inputs, out-of-scope positions and the formula trace. Data values cannot be supplied. |
| `assess_change_impact` | Whether changing a configuration field or a `CALC_`/`FILTER_` definition is confined to this rule; lists shared definitions and the other rules using them. Returns `IMP<n>`. |

There is no write, SQL, code, filesystem or network tool. Tool results are wrapped as untrusted data.

## Answer shape

`decision` (`PROPOSE_CHANGE` | `HOLD` | `LEAVE_AS_IS`), `issue`, `why` (claims with evidence IDs),
`governing_policies`, `proposed_changes` (`field`, `from`, `to`), `missing_facts` (fact + lookup), `retest` (kind,
configuration current/proposed, target, description, `check` = CHK id when executed locally, else `null`), `impact`.
Follow-ups answer with `answer`, `evidence`, `retest`, `impact` and do not change the recommendation. Unknown keys are
refused (`rule_lab/answer.py`).

## What the validator enforces (`rule_lab/validate.py`)

- Citations: every cited ID was returned by a tool in this investigation, belongs to this rule's case (the rule, its
  notes and tests, policies covering it, its dependency closure, fields its definitions or tests use) and, for tests,
  is not excluded by the existing applicability rules. `CHK`/`IMP` ids must have been produced in this investigation.
- Changes: only the five editable configuration fields; `from` equals the current value; `to` is a defined
  calculation or filter, a parsable filter over fields the case has, a known grouping whose data field exists, or a
  known aggregation. Anything else (including setting a data value such as an issuer) is refused.
- `PROPOSE_CHANGE`: a governing policy that is authoritative, covers the rule and is in effect on the as-of date; the
  changed configuration agrees with that policy's explicit wording (threshold, bound direction, grouping,
  aggregation, via the existing requirement-signal extractor); a new threshold must be a percentage written in a
  governing policy; independent replay of each applicable recorded test reproduces the observed result on the current
  configuration and the expected result on the proposed one; no position with missing inputs is dropped from scope;
  the retest has one expected flag and one expected non-flag on the proposed configuration.
- `HOLD`: no change; at least one missing fact with a lookup; every missing input found by replay is named (field and
  position).
- `LEAVE_AS_IS`: no change; a governing policy the current configuration does not contradict; replay reproduces the
  recorded result with no missing inputs.
- Retest items that cite a check must match what it computed, on the configuration they claim. Items without a check
  are shown as proposed target-engine tests, not as executed results.
- Conflicting records: if the rule's records disagree, or a calculation or filter in its dependency closure has
  several records with different expressions (for example the same id imported from two datasets), replays are
  refused and only `HOLD` is accepted.
- Impact: a `RULE_LOCAL` claim needs an `IMP` for each changed field that says so; plain-text claims such as
  "rule-local" or "no other rules" without one are rejected.

An answer with violations gets one correction request listing them. If it is still invalid the turn is `REJECTED`,
the recommendation is withheld and the analyst sees `HOLD` with the reasons. A failed model call is `INCOMPLETE`.

## Fixture (`synthetic/dman.py`, committed copy in `examples/rule_lab/inputs`)

Five rules (DMAN_R015, R023, R026 under investigation; R031 and R032 correctly configured neighbours sharing
definitions), five calculations, two filters, DMAN guidelines as policy notes (including the future-dated 4%
amendment DMAN-IPS-020, effective 2027-03-01), audit and rejection notes, three recorded tests with structured
inputs, and a small data dictionary. It contains case records only: no expected corrections and nothing from the
benchmark documents. The runtime package (`rule_lab/`) does not import it; a test enforces that.

The scripted replies for the demo (`synthetic/dman_scripted_replies.py`) stand in for a live model. They are validated
exactly like live answers. Test expectations are in `tests/test_rule_lab.py`.

## Assumptions made for this checkpoint

- DMAN_R015 uses the current-5% snapshot (configured threshold 5%). The failed historical 3% attempt is later work.
- R015 keeps a corporate-issuer filter (IPS-002 exempts government securities); the test includes a government bond
  to show the unchanged filter still excludes it.
- DMAN_R023 is an Emerging Markets single-issuer limit of 10% under a new fictional guideline DMAN-IPS-021; SEC020
  has no issuer. DMAN_R031 (Multi-Asset corporate issuer 10%, DMAN-IPS-022) and DMAN_R032 (Multi-Asset equity minimum
  30%) were added as correctly configured neighbours, with IDs outside the 30 benchmark cases.
- R026 positions carry zero derivative fields for physical holdings and zero physical value for derivatives; an
  option's premium is ignored. The 60% maximum comes from DMAN-IPS-008 (30%-60%); the minimum is DMAN_R032's job.
- DMAN calculation ids are `CALC_HOLDING_MV` and `CALC_HOLDING_WEIGHT_PCT_NAV`, so they do not collide with the
  older demos' `CALC_POSITION_*` ids when all demos share one workspace.
- Policy applicability uses a `portfolios` column on policy notes (kept in `extra`), or `rule_id`.
- Source grouping values `SECURITY_ID` and `ISSUER_ID` were added as aliases of the existing POSITION and ISSUER
  groupings; the original value is kept and shown. The requirement-signal pattern for grouping now also accepts
  "single corporate issuer".

## Limitations

- A scripted pass proves the workflow and the validator, not model quality. Live model reasoning is unverified.
- "Supports the claim" is checked structurally (right kind of evidence, replay results, policy wording signals), not
  semantically. Numbers written in prose (for example "$90M") are not checked; numbers in checks are computed.
- Policy-wording checks rely on the existing phrase-matching extractor; wording it does not recognise yields no
  signal, so the check is silent rather than wrong. "Between 30% and 60%" produces no bound signal.
- Proof of fix needs a recorded test with structured inputs and an expected PASS/BREACH. Without one the validator
  requires HOLD.
- Replays use the simplified local evaluator, not a target engine. Boundary and missing-data tests that the case has
  no recorded inputs for are proposed, not executed.
- The plain-text impact-claim check is a keyword heuristic.
- Follow-ups cannot revise the recommendation; start a new investigation for that.
- Baseline comparison: the existing deterministic `investigate` returns NEEDS_INFORMATION for all three DMAN cases
  (it does not identify R015's grouping defect). No systematic comparison across the 30-case benchmark was run.
