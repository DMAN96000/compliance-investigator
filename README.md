# Compliance Rule Investigator

A standalone Python proof of concept for investigating blocked compliance-rule configurations. It imports
rules, notes, calculation and filter definitions, test results and reference data. It traces dependencies
and checks a rule's configuration against the rule's own stated requirement. It then reports evidence-linked
findings, the smallest supported correction (or the missing decision), and validation tests that separate
competing explanations.

**All data in this repository is fictional and synthetic.** The project is isolated from any company
system. See [CLAUDE.md](CLAUDE.md) and the [build brief](BUILD_BRIEF.txt).

## What it does

- Ingests XLSX (all worksheets), CSV, TSV, JSON, TXT and Markdown. Every record keeps its source
  reference: file, sheet and row, JSON path, or line range.
- Applies explicit column mappings. Suggested mappings are reported for review and never applied
  automatically.
- Resolves direct and indirect dependencies. Reports missing definitions, circular references and
  unknown syntax without guessing.
- Retrieves records by exact identifier, by bounded keyword search (SQLite FTS5) and by similarity. Each
  similar rule comes with the reasons it was matched.
- Runs a deterministic 10-step investigation and produces a validated JSON result and a cited Markdown
  report.
- Optionally lets a model (Claude, through the official SDK) explain the result and raise further
  questions. The model uses allowlisted read-only tools and cannot change the outcome.

## What it does not do

- It never modifies rules or source files. Originals are stored read-only, and outputs never overwrite
  existing files.
- It does not verify fixes. Every correction is marked as needing validation in the target compliance
  engine. There is no `RESOLVED` status.
- It does not treat a workflow status such as "Active - Tested" as proof of testing. Testing status comes
  only from test-result records. Tests explicitly marked obsolete, superseded, for another rule version
  or out of scope are not evidence, and a test is never excluded on its date alone.
- It does not treat a similar rule as proof, and it does not let the newest note win a conflict.
- It does not run model-generated SQL or code, and it never touches the network unless you choose
  `--model anthropic`.

## Requirements and installation

Python 3.11 or newer. Runtime dependencies are pydantic 2 and openpyxl.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"                 # add ,anthropic for the optional Claude adapter
```

## Run offline (no credentials, no network)

```bash
compliance-investigator demo            # generate synthetic data, ingest it, investigate two rules
compliance-investigator demo-issuer-limit   # 7% issuer limit vs a 5% governing policy, audited calculations
compliance-investigator investigations  # list saved investigations
compliance-investigator show <INVESTIGATION_ID>            # Markdown report
compliance-investigator show <INVESTIGATION_ID> --format json
```

### Rule Lab: ask about a rule, get a validated recommendation

```bash
compliance-investigator demo-rule-lab           # three fictional DMAN cases, scripted model replies, R015 follow-ups
compliance-investigator demo-rule-lab --detail  # the detailed report for each case instead of the short card
compliance-investigator rule-lab DMAN_R015 "Rejected: passes although FERN is over 5%" \
    --follow-up "Should I lower the threshold?" --as-of 2026-12-08 --model anthropic   # live model (unverified)
compliance-investigator rule-lab DMAN_R023 "..." --as-of 2026-12-08 --script turns.json  # replay your own model turns
```

An analyst gives a rule ID and a question or rejection comment. A model chooses which read-only tools to call
(configuration, policies, notes, tests, dependencies, test replay, change impact) and answers `PROPOSE_CHANGE`,
`HOLD` or `LEAVE_AS_IS` with evidence IDs, the exact change and what stays the same, and how to retest. A
deterministic validator re-runs the replays and rejects invented or unrelated citations, invented fields, unsupported
thresholds, excluded or inferred missing data, and retest or impact claims that the executed checks do not show.
A rejected answer is withheld and shown as `HOLD` with the reasons. Nothing is applied. Follow-up questions run in the
same investigation. Locally executed checks are labelled separately from proposed target-engine tests. Details,
limitations and the validation rules: [docs/rule_lab.md](docs/rule_lab.md). Committed demo output:
[examples/rule_lab/reports](examples/rule_lab/reports).

The workspace defaults to `./work-data`. Override it with `--home DIR` or `COMPLIANCE_INVESTIGATOR_HOME`.
Each investigation is saved to `work-data/investigations/<id>/result.json` and `report.md`, and is
indexed in SQLite.

## Ingest datasets

```bash
compliance-investigator ingest examples/synthetic_data/manifest.json --manifest   # the full synthetic set
compliance-investigator ingest rules.xlsx --dataset my_rules
compliance-investigator ingest export.tsv --mapping examples/mappings/legacy_rules_export.mapping.json
compliance-investigator mapping-suggest export.tsv --record-type rule             # review before mapping
compliance-investigator convert workbook.xlsx                                     # per-sheet CSV with provenance
compliance-investigator datasets
```

Re-importing identical content is a no-op (`UNCHANGED`). Changed content replaces that dataset in one
transaction (`REFRESHED`). Identical content under a different dataset name is skipped unless you pass
`--force`.

## Investigate a rule

```bash
compliance-investigator investigate RULE_01025
compliance-investigator investigate RULE_01070 --context "Blocked after the March review"
compliance-investigator investigate RULE_X --review-date 2027-03-01   # threshold review as of an explicit date
compliance-investigator investigate RULE_X --review-date 2027-03-01 --scenarios scenarios.json  # also evaluate your synthetic positions
compliance-investigator rules --status BLOCKED
compliance-investigator show-rule RULE_01025
compliance-investigator deps RULE_01025           # also accepts CALC_... / FILTER_... ids
compliance-investigator similar RULE_01025
compliance-investigator compare RULE_01025 RULE_01004
compliance-investigator search "derivative absolute" --scope rules
```

Every result has one of these statuses:

| Status | Meaning |
|---|---|
| `POSSIBLE_RESOLUTION` | One supported minimal correction per defect; still needs validation |
| `READY_FOR_VALIDATION` | A defect is confirmed, but competing corrections remain; a discriminating test is attached |
| `NEEDS_INFORMATION` | Missing or conflicting evidence; open questions are listed |
| `NO_SUPPORTED_RESOLUTION` | The evidence supports no configuration change |
| `INVESTIGATING` | The run did not finish (for example, a model call failed); no outcome is claimed |

Sample reports are in [examples/sample_investigations](examples/sample_investigations): a likely
correction, a case that needs information, conflicting evidence, and multiple plausible corrections.
[examples/issuer_limit_demo/report.md](examples/issuer_limit_demo/report.md) is the output of
`demo-issuer-limit`: a fictional long-only portfolio whose rule allows 7% of NAV per issuer while the
governing (fictional) policy caps it at 5%, with exactly 5% passing. Two securities of one issuer at
3% each pass the old rule and breach the proposed one; the exact 5% boundary passes under both; a
scenario without NAV is a `HOLD`. Every calculation is shown with its inputs.

### Optional: model-assisted narrative (Claude)

```bash
pip install -e ".[anthropic]"
ant auth login        # or set ANTHROPIC_API_KEY
compliance-investigator investigate RULE_01025 --model anthropic   # default model id: claude-opus-5-5
```

This sends the investigation summary and retrieved synthetic records to the Anthropic API. Set
`COMPLIANCE_INVESTIGATOR_MODEL` or pass `--model-name` to choose a model. The adapter is implemented
against the official SDK and tested with a fake client. **It has not been run against the live API from
this repository.** If the call fails, the result is saved as `INVESTIGATING` and records the cause.

## Tests

```bash
python -m pytest                       # no network, no credentials
python examples/generate_examples.py   # regenerate committed synthetic data and sample reports
```

## Repository layout

```
src/compliance_investigator/
  models/        records (rules, notes, definitions, tests, ...) and the investigation result schema
  storage/       workspace directories, safe paths, SQLite store with FTS5
  ingestion/     readers, mappings, normalization, ingestion pipeline, XLSX->CSV conversion
  expressions/   parser, safe evaluator for the supported subset, dependency resolution
  retrieval/     bounded retrieval functions used by the engine, CLI and agent tools
  investigation/ evidence ledger, requirement signals, validation scenarios, 10-step engine
  reporting/     Markdown report and JSON export
  agents/        model adapter interface, tool registry, bounded agent loop, Claude adapter
  rule_lab/      analyst question -> model-led investigation with read-only tools -> validated recommendation
  integrations/  enterprise platform seam (documented stub)
  synthetic/     deterministic fictional dataset generator
  service.py     Workspace: wires everything together;  cli.py: command line
examples/        synthetic_data/, mappings/, sample_investigations/, issuer_limit_demo/, blind_review/, rule_lab/
docs/            architecture, data model, investigation workflow, integration guide, deployment notes
```

## Known limitations

- The expression language is a small fictional dialect. Anything else is reported as unsupported syntax,
  not interpreted.
- Requirement signals come from rule-based phrase matching on English descriptions and notes. Unusual
  wording can be missed. When that happens the engine asks rather than guesses.
- Validation scenarios are computed by a simplified evaluator. They show which configurations differ;
  they are not a substitute for running the test in the real compliance engine.
- The threshold review covers one comparable threshold (amount, unit, firing operator). Windows, day
  types, exclusions, lists, counts, cutoffs, tiers and currency conversion are not reviewed; they are
  named in `not_reviewed` instead.
- Supplied scenarios (`--scenarios`) are evaluated by the same simplified evaluator. A missing input
  (for example the NAV) yields `HOLD` with the missing field named; no value is assumed. Values within
  1e-9 of the threshold count as equal to it, so an exact boundary is not decided by floating-point noise.
- Similarity is deterministic feature and keyword scoring. There are no embeddings or vector search.
- Single-user, local SQLite. See [docs/deployment_notes.md](docs/deployment_notes.md).

More: [architecture](docs/architecture.md), [data model](docs/data_model.md),
[investigation workflow](docs/investigation_workflow.md), [integration guide](docs/integration_guide.md),
[implementation summary](IMPLEMENTATION_SUMMARY.md).
