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
| `get_applicable_policies` | Policy records linked to the rule or whose `portfolios` cover it (`ALL` included), with authority, status, effective date, `effective_status` and its reason on the case's `policy_date` (and where that date came from) |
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
- Policy date: an explicit `--as-of` date; otherwise the date of the recorded test under review when there is
  exactly one dated, replayable, applicable test (labelled "date of recorded test ... (no as-of date was given)");
  otherwise UNRESOLVED. The card and report always show the date used and its source. The clock is never read.
- Policy status on that date: `EFFECTIVE` needs a recognised effective status (IN_EFFECT, EFFECTIVE, ACTIVE,
  CURRENT, APPROVED, FINAL, ADOPTED) and a valid effective date on or before the policy date. Everything else is
  `DRAFT`, `ENDED` (withdrawn, superseded, ...), `NOT_YET_EFFECTIVE` or `UNRESOLVED` (no or unknown status, no valid
  effective date, no policy date). Every governing policy cited for `PROPOSE_CHANGE` or `LEAVE_AS_IS` must be
  `EFFECTIVE`. With no policy date the validator asks for `HOLD` and the card says to rerun with `--as-of`. Local
  replays from a rejected turn are still listed, labelled as information that validates no decision.
- `PROPOSE_CHANGE`: affirmative support for each changed field from a governing policy that is authoritative,
  covers the rule and is `EFFECTIVE`. Not contradicting a policy is not support. Support means:
  - grouping or aggregation: the policy's wording yields that grouping or aggregation signal;
  - threshold: the new value is a percentage written in the policy;
  - calculation: the policy names the calculation by id or by its defined name;
  - security filter: the filter is `FIELD == 'v'` / `FIELD IN (...)` conditions joined by AND. For each field it
    restricts, the policy names exactly the same values through data-dictionary terms that carry a value.
  An unsupported filter change also names the positions it would drop, e.g. "SEC018 in DMAN_TEST_026 (BREACH ->
  PASS)". The changed configuration also must not contradict an explicit policy signal. Independent replay of each
  applicable recorded test must reproduce a comparable recorded result (PASS or BREACH, see below) on the current
  configuration and give the expected result on the proposed one. No position with missing inputs may be dropped
  from scope. The retest needs one expected flag and one expected non-flag on the proposed configuration.
- Reproduction: a local replay reproduces a recorded result only when that result is PASS or BREACH and equal to
  the replay. A missing recorded actual or a recorded error (`ERROR: ...`) is never reproduced by a local PASS or
  BREACH. Such a test cannot prove a fix or confirm `LEAVE_AS_IS`.
- `HOLD`: no change; at least one missing fact with a lookup; every missing input found by replay is named (field and
  position).
- `LEAVE_AS_IS`: no change; an `EFFECTIVE`, authoritative governing policy states the current limit and none is
  contradicted; replay reproduces a comparable recorded result with no missing inputs.
- Retest items that cite a check must match what it computed, on the configuration they claim. Items without a check
  are shown as proposed target-engine tests, not as executed results.
- Conflicting records: if the rule's records disagree, or a calculation or filter in its dependency closure has
  several records with different expressions (for example the same id imported from two datasets), replays are
  refused and only `HOLD` is accepted.
- Impact: claims are bound to the fields the proposal changes. Every cited `IMP` must assess a changed field. An
  assessment of a shared calculation or filter the proposal leaves untouched is rejected as evidence. `RULE_LOCAL`
  needs such an `IMP` for each changed field. `SHARED` needs one that shows shared impact, and it can only list the
  rules those assessments name. Plain-text claims are rejected without a matching assessment: "rule-local" or "no
  other rules", and also "also affects ..." or "shared impact".

An answer with violations gets one correction request listing them. If it is still invalid the turn is `REJECTED`,
the recommendation is withheld and the analyst sees `HOLD` with the reasons. A failed model call is `INCOMPLETE`.

## Fixture (`synthetic/dman.py`, committed copy in `examples/rule_lab/inputs`)

Five rules (DMAN_R015, R023, R026 under investigation; R031 and R032 correctly configured neighbours sharing
definitions), five calculations, two filters, DMAN guidelines as policy notes (including the future-dated 4%
amendment DMAN-IPS-020, effective 2027-03-01), audit and rejection notes, three recorded tests with structured
inputs, and a small data dictionary. It contains case records only: no expected corrections and nothing from the
benchmark documents. The runtime package (`rule_lab/`) does not import it; a test enforces that.

The scripted replies for the demo (`synthetic/dman_scripted_replies.py`) stand in for a live model. They are validated
exactly like live answers. Test expectations are in `tests/test_rule_lab.py`; end-to-end CLI regressions for the
validator (policy support, policy date and status, reproduction, impact binding) are in
`tests/test_rule_lab_cli_regressions.py`.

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

## Guide lookup (`--guides-dir`): setup note

When a case ends on HOLD because replay finds a missing input (DMAN_R023: SEC020 has no issuer), Rule Lab can look
through a local directory of guide PDFs and point the analyst to the pages that explain how that input is recorded,
what an unassigned value looks like and what to check. Code: `rule_lab/pdf_text.py` (standard-library PDF text
reader) and `rule_lab/guides.py` (the lookup).

The guide output is reported apart from the case result: the relevant guide pages (file, title, page and verbatim
sentences) and then the next analyst action. It is not case evidence. It runs after the model turns and the
validator. It does not supply, suggest or infer a value for the missing input, does not govern the rule and never
changes the decision or the replay. Guide text is never sent to the model adapter. It appears only in the local card,
report and session JSON. The lookup runs only for a HOLD with a missing input. For other decisions it prints "not
run".

Setup:

1. Keep the guides in a directory you are allowed to use, outside this repository (for example an extracted copy in
   your own workspace). Nothing is written next to them and no index is kept; each run reads the PDFs again.
2. Run the demo or a single case with `--guides-dir`:

   ```
   compliance-investigator --home <scratch-home> demo-rule-lab --guides-dir "<path to your extracted guides>"
   compliance-investigator --home <scratch-home> rule-lab DMAN_R023 "<question>" --script <turns.json> \
       --as-of 2026-12-08 --guides-dir "<path to your extracted guides>"
   ```

3. Read the "Guide lookup" block under the case result. If no page qualifies it says so and cites nothing. If the
   directory is missing or holds no PDFs it says so and the case result stands. Files that cannot be read
   (encrypted, damaged, scanned with no text layer) are listed by name.

Matching is deterministic: a sentence must mention the missing field's data-dictionary term and, within five words,
say that the value is missing or unassigned (or that it is required or should be mapped). The held position's own
descriptive values (for example its asset class) add weight. At most one page per file and four pages in all are
cited. The title comes from the PDF's title metadata, or from the file name when that is empty or generic.

Do not commit guide PDFs, extracted text or anything built from them. `.gitignore` excludes `*.pdf`, and the tests
write fictional PDFs at run time (`tests/guide_pdf_fixture.py`, `tests/test_rule_lab_guides.py`).

Limits: no OCR, so scanned pages are skipped. Matching is wording-based and can miss a relevant page that phrases
things differently, or cite a page that uses similar wording for another purpose. Page numbers are physical PDF
page positions (1 = first page), which can differ from the numbers printed on the page. A page object the PDF lists
more than once (for example a repeated cover) counts at each position. When the page tree cannot be trusted (it loops
back on itself, an entry does not resolve to a page, or its /Count disagrees with the pages found), pages from that
point on have no verified position: a match there is reported as withheld, with the file but no page number. Very large or unusual PDFs may
read imperfectly; the reader reports problems instead of failing the case.

## Limitations

- A scripted pass proves the workflow and the validator, not model quality. Live model reasoning is unverified.
- "Supports the claim" is checked structurally (right kind of evidence, replay results, policy wording signals), not
  semantically. Numbers written in prose (for example "$90M") are not checked; numbers in checks are computed.
- Policy-wording checks rely on the existing phrase-matching extractor. Wording it does not recognise yields no
  signal: contradiction checks stay silent, and affirmative-support checks fail closed, so the answer is rejected.
  A legitimate change can therefore be rejected when the policy phrases it in words the extractor does not know.
  "Between 30% and 60%" produces no bound signal. Filter support needs data-dictionary terms with values. The
  committed fixture has none, so every filter change on it is unsupported.
- The case-date fallback trusts the recorded test's date. It does not check whether the test was run with the
  policy set that was in force that day.
- Proof of fix needs a recorded test with structured inputs and an expected PASS/BREACH. Without one the validator
  requires HOLD.
- Replays use the simplified local evaluator, not a target engine. Boundary and missing-data tests that the case has
  no recorded inputs for are proposed, not executed.
- The plain-text impact-claim checks are keyword heuristics.
- Follow-ups cannot revise the recommendation; start a new investigation for that.
- Baseline comparison: the existing deterministic `investigate` returns NEEDS_INFORMATION for all three DMAN cases
  (it does not identify R015's grouping defect). No systematic comparison across the 30-case benchmark was run.
