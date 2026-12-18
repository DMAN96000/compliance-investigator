# Implementation summary

Branch `claude/initial-build`. All data is fictional and synthetic. Nothing was deployed.

## What was implemented

- **Ingestion.** XLSX (every sheet; blank rows, merged cells, chart sheets and formulas without cached
  values are reported), CSV, TSV (with `#` banner lines), JSON (lists or objects of lists), TXT and MD.
  - Content-hash outcomes: `IMPORTED`, `UNCHANGED`, `REFRESHED`, `SKIPPED_DUPLICATE_CONTENT`, `FAILED`.
  - One transaction per dataset. Read-only copies of originals. Duplicate identifiers are reported
    within and across datasets.
  - XLSX→CSV conversion keeps provenance columns and never overwrites.
- **Mappings.** Explicit JSON mappings. Automatic mapping is limited to exact synonyms. Ambiguous
  columns need review. Fuzzy suggestions are reported, never applied.
- **Expressions and dependencies.** A parser for a fictional dialect. A safe evaluator with no `eval`.
  Direct and indirect dependencies, missing references, cycles, unknown syntax, rules using a
  definition, and unused definitions.
- **Retrieval.** All 12 functions from the brief, plus `get_rule_dependencies` and `list_rules`.
  Results are bounded and explained, and carry source references. Search uses FTS5 with
  injection-safe queries.
- **Investigation engine.** Ten deterministic steps: requirement signals, ten configuration checks,
  re-evaluation of recorded tests, support levels, minimal corrections with impact on shared
  definitions, discriminating validation scenarios, and status rules with no `RESOLVED` state.
- **Output.** A pydantic `InvestigationResult` with integrity validation, a JSON Schema, a Markdown
  report with an evidence appendix and untrusted-text markers, and persistent history.
- **AI layer.** A provider-neutral `ModelAdapter`, 13 allowlisted read-only tools, and a bounded loop
  (steps, tool calls, wall clock). The model can add a narrative and questions only; claims beyond that
  are rejected and recorded. Any failure produces `INVESTIGATING`. Adapters: scripted (tests), Claude
  through the official `anthropic` SDK (optional extra).
- **Enterprise seam.** Generic tool callables and schemas, an output schema, a handler entry point and a
  stub model adapter (`integrations/enterprise.py`, `docs/integration_guide.md`).
- **CLI.** `init`, `demo`, `generate-synthetic`, `ingest`, `datasets`, `rules`, `show-rule`, `deps`,
  `similar`, `compare`, `search`, `investigate`, `investigations`, `show`, `export`, `convert`,
  `mapping-suggest`, `schema`.
- **Synthetic data.**
  - Counts: 116 rules, 30 calculations, 22 filters, 163 notes, 41 test results, 5 reference entries,
    22 dictionary terms, 2 documents.
  - Scenarios A–O plus B2.
  - Files: a multi-sheet workbook, a differently shaped legacy TSV with its mapping, and a manifest.
  - Deterministic: regenerating gives the committed files.
- **Samples.** Four reports in `examples/sample_investigations/`: a correction (RULE_01025), needs
  information (RULE_01090), conflicting evidence (RULE_01100), and multiple plausible corrections
  (RULE_01110).

## What was tested (actual results)

- `python -m pytest` on Python 3.12 in the project venv: **182 passed, 0 failed, 0 skipped**.
- Fresh non-editable `pip install .` into a new Python 3.11.18 venv, without the `anthropic` package:
  `compliance-investigator demo` ran end to end, and the same 182 tests passed against the installed
  copy. After the demo, a script refreshed the demo workspace's workbook with its rule rows reversed.
  The saved RULE_01025 report's citation still resolved to RULE_01025's original row.
- The suite covers:
  - ingestion: 20 tests;
  - retrieval: 11 tests;
  - dependencies: 7 tests;
  - investigation scenarios: 33 tests, every scenario's expected status asserted;
  - output and schema: 8 tests;
  - security: 22 tests (path traversal, file-type rejection, read-only originals, no overwrite,
    injected instructions, no code execution);
  - reliability: 8 tests (repeated ingestion and investigations, missing data, determinism);
  - agent and adapters: 21 tests (tool failures, model failures, timeouts, bounds, rejected claims,
    request mapping, enterprise stub);
  - CLI: 4 tests; committed examples: 2 tests;
  - review fixes: test applicability 16, validity markers 14, rule authority 9, citation integrity 7 (see below).

## Review fixes (three P1 issues)

Each fix has synthetic fail-before / pass-after tests:

- **Stale test evidence** (`retrieval/applicability.py`). Tests explicitly marked obsolete or
  superseded, run against another rule version, or run outside the rule's portfolios are cited and
  set aside. They no longer support corrections or count toward testing status. An explicit `STALE`
  marker excludes a test. Any other unrecognized nonblank `validity` marker cannot establish support.
  Dates alone never exclude a test, and a missing marker leaves the test applicable.
- **Conflicting rule records**. When records of one rule state different values, rule authority is
  unresolved. Each version is cited, the analyst is asked which governs, and nothing is recommended.
- **Citation integrity**. Citations carry the dataset content version
  (`ds:<dataset>@<version>/<location>`). They keep resolving to the originally imported row after a
  refresh. Unversioned legacy citations are reported unavailable.

## What is not verified

- **The Claude adapter has never called the live API.** Request and response mapping is tested with a
  fake client. The parameters it sends (`model`, `max_tokens`, `system`, `messages`, `tools`,
  `output_config`, and `betas` plus `fallbacks` on the beta endpoint) were checked against the
  signatures of `anthropic` 2.23.0. Server-side refusal fallback (`fallbacks="default"`) is on by
  default and can be turned off with `server_fallback=False`.
- Python 3.13 was not run.
- Only synthetic data has been used. Behaviour on real rule wording and real workbooks is unknown.

## Architectural decisions

- The engine decides; the model explains. This keeps outcomes reproducible and testable, and makes a
  model failure safe.
- SQLite with FTS5 instead of a vector database. Exact identifiers dominate this domain, and the
  standard library is enough.
- Records are stored as validated JSON per type, so new record types need no migration.
- Similarity and comparable rules are evidence of precedent only. They never make a correction
  `SUPPORTED` by themselves.
- Value-aware discrimination: a validation scenario counts as discriminating if configurations differ
  in outcome *or* reported value. At least one scenario must separate competing candidates by outcome.

## Known limitations

- Requirement extraction is English phrase matching tuned to the fictional dataset.
- The evaluator covers only the fictional dialect's supported subset. Its results are not
  compliance-engine results.
- Single-user SQLite. No authentication. CLI only (no web UI).
- PDF, DOCX, SQL and REST sources are extension points, not implemented.
- Workspaces created before citation versioning hold unversioned references. Their citations are
  reported unavailable until the data is re-ingested and investigations are re-run.
- Source rows of every imported version are kept, so the database grows with each refresh. No
  pruning exists yet.
- Applicability markers in free text are matched by a small set of English phrases.

## Requires enterprise integration

- A platform model adapter (`ModelAdapter.complete`) and tool registration.
- Session mapping, document search backed by the platform, deployment behind an agent server.
- A decision on data handling before any non-synthetic data is used with a hosted model.

## Recommended next priorities

1. Run the Claude adapter against the live API using the synthetic data only. Record diagnostics for
   `--model anthropic` on RULE_01025 and RULE_01070.
2. Collect real (sanitised) rule wording and extend requirement-signal phrases and dialect support
   through mapping or config, not code forks.
3. Add a tool that replays the validation-scenario JSON in the target compliance engine, and record the
   results as test evidence.
4. Add a reviewer workflow: accept or reject a recommendation, with the decision stored as evidence for
   later investigations.
5. Replace SQLite with a server database once more than one user writes.
