# Data model

All models are pydantic v2 classes in `src/compliance_investigator/models/`.

## Source references

Every record has a `SourceRef`: `dataset_id`, `source_file`, `location_kind`
(`sheet_row` | `json_path` | `line_range`), the location itself, `ingested_at` and `dataset_version`
(the first 12 hex digits of the imported file's SHA-256). `ref_id` renders it as
`ds:<dataset>@<version>/<Sheet>!R<row>`, `ds:<dataset>@<version>/$.notes[3]`, or
`ds:<dataset>@<version>/L10-24`. This string is how the CLI, agent tools and reports point back to the
original row (`get_source_record`).

A citation is bound to the bytes that were imported, not to a row position. When a dataset is
refreshed, its records are replaced, but the source rows of earlier versions are kept under their own
references, and `dataset_versions` records each version's full hash and read-only original file. A
saved report's citation therefore keeps resolving to the row it cited, with `is_current_version: false`
and a note once the dataset has changed. `original_file_verified` says whether the stored original
still has that hash. A reference without `@<version>` predates version binding. It is reported
`UNAVAILABLE` and is never resolved, because the row now at that position may be a different record.

Every record also keeps:
- `extra`: source columns that were not mapped (nothing is discarded);
- `original_values`: the raw value for any field that was normalized, such as "Active - Tested" →
  `ACTIVE`, or "5%" that failed number parsing.

## Records

| Model | Key fields |
|---|---|
| `ComplianceRule` | `rule_id`, name, description, `status` (workflow), category, rule_type, expression, security_filter, calculation_field, threshold, threshold_unit, `threshold_operator` (firing condition, e.g. `>=`), `currency` (ISO code), aggregation, grouping, portfolios |
| `RuleNote` | `note_id`, rule_id, author, timestamp, text, category, `authority`, `source_status`, `effective_date` (typed source metadata, kept verbatim) |
| `CalculationDefinition` | `definition_id`, expression, unit, scale, declared_dependencies |
| `ReusableFilter` | `filter_id`, expression, declared_references |
| `TestResult` | `test_id`, rule_id, scenario, expected_result, actual_result, outcome, timestamp, `scenario_inputs` (structured positions, when available) |
| `ReferenceListEntry` | `list_id` (REF_...), value |
| `DictionaryTerm` | `term` → `field`, value (maps words such as "derivative" to `FIELD_ASSET_CLASS = DERIVATIVE`) |
| `DocumentChunk` | text chunks of TXT/MD documents with line ranges |

**Threshold review.** When a rule has a threshold and either a `threshold_operator` or a linked source
with a typed `authority`, the result carries `threshold_review` (see
[investigation workflow](investigation_workflow.md#threshold-review)). Otherwise it is `null` and nothing
else changes. Mapping synonyms: `operator`/`comparison_operator`/`trigger_operator`, `currency`/`ccy`,
`authority`/`source_authority`, `status`/`document_status` (on notes), `effective_date`/`effective_from`.

Units: `CURRENCY`, `PERCENT` (0–100), `RATIO`, `BPS`, `COUNT`, `DAYS`, `UNKNOWN`.

**Validation outcomes.** Each `ValidationTest` result has `outcome` (`PASS`, `BREACH`,
`NO_POSITIONS_IN_SCOPE`, `HOLD` for a missing or conflicting input, or `ERROR`), `detail`, `calculation`
(audit trail lines), `missing_inputs` and `conflicting_inputs` (portfolio-level fields a position contradicts). `HOLD` and `ERROR` are never counted as a difference between configurations.

**Workflow status vs testing status.** `ComplianceRule.status` is the workflow label as imported.
Testing status (`TESTED_SUCCESSFULLY`, `TESTING_FAILED`, `UNKNOWN`) is derived only from `TestResult`
records, where the latest PASS or FAIL decides. A rule labelled "Active - Tested" with no passing test
record is reported as a testing-evidence gap.

**Test applicability.** Only applicable tests count as evidence. A test is set aside only by an explicit
marker: a `validity` value such as `OBSOLETE`, `SUPERSEDED`, `RETIRED` or `STALE`, or any other
nonblank `validity` value that is not a recognized current status (`CURRENT`, `VALID`, `ACTIVE`,
`APPLICABLE`, `IN_USE`, `IN_FORCE`, `LIVE`), because an unrecognized marker cannot establish support
(a missing or blank marker leaves the test applicable); `superseded_by` on the test or
`supersedes` on another test; a `rule_version` that differs from the rule's `version`; a `portfolio`
outside the rule's portfolios; its own text starting with or stating such a marker ("OBSOLETE - ...",
"this test is superseded"); or a note on the rule that names the exact test id with such a marker. Dates
alone never exclude a test. A test older than the rule's last modification is still used and flagged
for confirmation. Every set-aside test is cited with its marker and turned into an open question. It
never reproduces a failure, supports a correction or counts toward testing status. Setting a test aside
can only lower confidence: if a set-aside failure is newer than the latest applicable pass, the status
is `UNKNOWN`, not `TESTED_SUCCESSFULLY`.

## Expression dialect (fictional)

Identifier prefixes: `CALC_` (calculation), `FILTER_` (filter), `FIELD_` (position or portfolio field),
`REF_` (reference list). Operators: `+ - * /`, comparisons `== != < <= > >=`, `AND`, `OR`, `NOT`,
`IN ('a','b')`, `IN REF_LIST`, and the functions `ABS`, `MIN`, `MAX`. Rule expressions have the form
`CALC_X <op> <number>`. Any other token is reported as unsupported syntax.

## Investigation result

`InvestigationResult` (JSON Schema: `compliance-investigator schema`):

| Field | Content |
|---|---|
| `status`, `status_rationale`, `summary` | Outcome (see below) and why |
| `requirement_signals` | Attribute, value, origin (description / note / analyst context), explicit flag, passage, evidence id |
| `findings` | `kind` (`OBSERVED_FACT`, `DETERMINISTIC_FINDING`, `INFERENCE`); `blocker_type`; severity; evidence ids |
| `hypotheses` | Statement, assessment (`SUPPORTED` / `PLAUSIBLE` / `CONTESTED` / `CONTRADICTED`), supporting and contradicting evidence, origin |
| `proposed_corrections` | Target record, field-level `changes` (current → proposed), support, `recommended`, behavioral impact, affected rules, required validation, remaining uncertainty |
| `configuration_differences` | Comparable rules, similarity reasons, differences, their workflow and testing status, precedent caveat |
| `missing_information` | Open questions, why each matters, suggested owner |
| `validation_tests` | Scenario, outcome per configuration, whether it discriminates, how to interpret results |
| `evidence` | The ledger |
| `model` | Adapter, mode, whether a model was used and succeeded, error diagnostics, tool calls, rejected model claims |
| `narrative` | Optional model-written explanation, labelled as such in the report |

Integrity rules enforced on validation:
- all evidence, hypothesis and test references resolve;
- only `SUPPORTED` corrections may be recommended, at most one per hypothesis;
- `POSSIBLE_RESOLUTION` requires a recommendation, and no other status may carry one;
- `READY_FOR_VALIDATION` requires a discriminating test;
- `NO_SUPPORTED_RESOLUTION` cannot contain a `SUPPORTED` correction;
- a failed model run must be `INVESTIGATING`.

## Storage tables (SQLite, `normalized/investigator.sqlite`)

`datasets` (hash, mapping, ingestion report), `records` (JSON per record), `source_rows` (original
values), `relationships`, `text_index` (FTS5), `investigations` (full result JSON per run; history is
kept).
