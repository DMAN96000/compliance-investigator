# Enterprise integration guide

The target is a Python agent platform with LLM agents, function tools, structured outputs, sessions,
document search and an agent server. No platform SDK is used here, and no platform class names are
assumed. The seam is `src/compliance_investigator/integrations/enterprise.py`, which exposes generic
shapes.

| Platform concept | What to connect | Provided by this package |
|---|---|---|
| Function tools / toolsets | 13 read-only retrieval tools | `tool_functions(workspace)` returns plain callables with docstrings. Each validates arguments and returns bounded, untrusted-wrapped text. `tool_json_schemas()` gives the same tools as JSON Schema |
| Structured output | Investigation result | `output_schema()`: the `InvestigationResult` JSON Schema. Validate any platform output with `InvestigationResult.model_validate` |
| LLM agent / model invocation | One request per turn | Implement `ModelAdapter.complete` (`EnterpriseModelAdapter` is the stub; `AnthropicAdapter` is a working example of the mapping) |
| Agent server handler | Run one investigation | `run_investigation(workspace, rule_id, context, adapter)` returns validated JSON-compatible data and persists `result.json` and `report.md` |
| Session management | Investigation history | Each run gets an `investigation_id`; history is in the `investigations` table. Map a session id to a list of investigation ids in the platform |
| Document search | Methodology and handbook text | Ingested TXT and MD are `document_chunk` records in FTS5. A platform search index can replace `RetrievalService.search` behind the same return shape |
| Containerised execution | Workspace on a volume | Set `COMPLIANCE_INVESTIGATOR_HOME` to a mounted volume; see [deployment_notes.md](deployment_notes.md) |

## Two integration options

1. **Platform drives, engine decides (recommended).** Register `tool_functions` as the agent's tools
   plus one extra tool that calls `run_investigation` for a rule id. The platform's LLM explains and
   asks follow-ups, while status and corrections still come from the engine. Validate the platform's
   final structured output against `output_schema()` before showing it.
2. **Engine drives, platform supplies the model.** Implement `ModelAdapter.complete` for the platform's
   model endpoint and pass the adapter to `Workspace.investigate`. The bounded loop, tool allowlist,
   claim rejection and failure semantics are then unchanged.

## Checklist for a real integration

- Keep the deterministic engine as the only source of status and corrections.
- Keep tools read-only. Do not add SQL, filesystem or execution tools.
- Keep the untrusted-data envelope on every tool result and on document search results.
- Map provider failures to `ModelError` so that incomplete runs stay `INVESTIGATING`.
- Log `model.tool_calls`, `model.error` and `model.rejected_model_claims` for review.
- Run the existing test suite, then add tests with the platform's scripted or mock responses.
- Confirm which data may leave the environment before enabling any hosted model. In this repository
  only synthetic data exists.
