# Architecture

## Two layers

**Layer A: the deterministic engine** (`ingestion`, `storage`, `expressions`, `retrieval`, `investigation`,
`reporting`). This is plain Python and makes every decision: what was ingested, what depends on what, which
checks fail, which corrections are supported, and the status. It runs and is tested without any model.

**Layer B: the agent** (`agents`). It is optional. It runs after the engine and can only add a narrative,
comments on existing hypotheses, and extra open questions. It cannot change the status, findings or
corrections. Nothing in Layer A imports Layer B.

## Data flow

```
files ──► readers ──► mapping ──► normalize ──► Store (SQLite)
 (xlsx/csv/tsv/json/txt/md)          │            ├─ records (JSON per record, typed by pydantic)
                                     │            ├─ source_rows (original values by versioned source reference; kept across refreshes)
                                     │            ├─ relationships (rule→calc/filter, calc→calc, note→rule …)
                                     │            └─ text_index (FTS5 over names, descriptions, notes, documents)
                                     ▼
                     RetrievalService (bounded, exact-id first, explains each result)
                                     ▼
                InvestigationEngine: 10 steps ──► InvestigationResult (validated)
                                     │                         │
                     optional InvestigationAgent (model)       ├─► result.json
                                                               └─► report.md
```

## Components

| Module | Responsibility |
|---|---|
| `storage/files.py` | Workspace directories, `safe_component`/`safe_join` (rejects traversal), input validation (extension allowlist, size cap, magic bytes), read-only originals, never-overwrite writes |
| `storage/database.py` | SQLite store. One transaction per dataset, so a failed import rolls back alone. FTS5 index. Investigation history |
| `ingestion/readers.py` | One reader per format. Reports blank rows, merged cells, chart sheets and formulas without cached values |
| `ingestion/mapping.py` | Explicit mappings, plus exact-synonym auto-mapping only. Ambiguous columns need review. Fuzzy suggestions are reported, never applied |
| `ingestion/normalize.py` | Identifiers stay text (leading zeros kept). Invalid numbers are left empty and flagged. Enum labels are normalized and the original kept |
| `expressions/parser.py` | Recursive-descent parser for the fictional rule dialect into a frozen AST. Unknown syntax is reported, not guessed |
| `expressions/evaluator.py` | AST walker for the supported subset, with depth and cycle guards. No `eval` |
| `expressions/dependencies.py` | Direct and indirect dependencies, missing references, cycles, rules using a definition, unused definitions |
| `retrieval/service.py` | The retrieval API shared by the engine, CLI and agent tools. Results are bounded and carry source references and reasons |
| `investigation/requirements.py` | Extracts requirement signals (threshold, unit, direction, basis, denominator, scope, grouping) from descriptions and notes |
| `investigation/evidence.py` | Evidence ledger (E1, E2, …). Flags instruction-like imported text |
| `investigation/validation.py` | Builds synthetic positions and searches for scenarios that separate configurations |
| `investigation/engine.py` | The 10-step investigation (see [investigation_workflow.md](investigation_workflow.md)) |
| `reporting/markdown.py` | Markdown report, JSON export and JSON Schema |
| `agents/` | Model adapter protocol, allowlisted tool registry, bounded loop, scripted adapter, Claude adapter |
| `integrations/enterprise.py` | Generic seam for a future platform (stub) |
| `service.py`, `cli.py` | `Workspace` facade and the command line |

## Storage choices

SQLite (standard library) with FTS5. It needs no server, gives transactions per dataset, and is enough
for thousands of records. Each record is stored as validated JSON with `(record_type, record_id)`
indexed, so new record types need no schema migration. Original files are copied to
`originals/<hash>/` and made read-only. Converted files and reports are never written over existing
files.

## Retrieval strategy

Exact identifier lookup comes first. Relationships are precomputed at ingestion from parsed
expressions, declared dependencies and `rule_id` links. Keyword search uses FTS5, with every user term
quoted so no FTS syntax can be injected. Similar rules are scored on shared calculation, filter, type,
category, aggregation, grouping, threshold range, description overlap and dependency structure. Every
match lists its reasons and carries a precedent-is-not-proof caveat. All result lists are capped at 50.
There is no vector database: the data is structured, and exact identifiers matter more than semantic
closeness.

## AI integration

`agents.base.ModelAdapter` is the whole provider surface: one `complete(system, transcript, tools)`
call that returns a neutral `ModelTurn`. The agent loop runs tools through `ToolRegistry`. It allows 13
read-only retrieval functions with schema-validated arguments, and returns results wrapped as untrusted
data. The loop is bounded by step count, tool-call count and wall-clock time. The final answer must
match a strict JSON shape. Anything else, or any failure, yields `INVESTIGATING` and withdraws
recommendations. Adapters:

- `None` (offline): the engine only.
- `ScriptedAdapter`: replays prepared turns, used by the tests.
- `AnthropicAdapter`: the official `anthropic` SDK (optional extra). Tested with a fake client only.
- `integrations.enterprise.EnterpriseModelAdapter`: a documented stub.

## Evidence model

Every finding, hypothesis, correction, question and requirement signal cites ledger ids. Each `Evidence`
item records its type, source file, location (sheet and row, JSON path or line range), record id, field
and excerpt. It also records whether the excerpt is untrusted imported text. `InvestigationResult`
refuses to validate if any reference does not resolve, or if the status and recommendations are
inconsistent.

## Extension points

- **New file format:** add a reader to `ingestion/readers.READERS`, and add the extension to
  `storage/files.ALLOWED_EXTENSIONS`.
- **New column names:** use a mapping JSON (no code), or add synonyms in `ingestion/mapping.FIELD_SYNONYMS`.
- **New record type:** add a model to `models/records.RECORD_CLASSES`, plus its synonyms and required fields.
- **Another expression dialect:** implement the `ExpressionDialect` protocol in `expressions/parser.py`.
- **New deterministic check:** add a `_check_*` method to the engine and list it in `_step6_checks`.
- **New model provider:** implement `ModelAdapter.complete` (around 100 lines; see `anthropic_adapter.py`).
- **PDF, DOCX, SQL or REST sources:** write a reader that yields `RawTable` or `RawDocument` objects.
  The rest of the pipeline is unchanged.
