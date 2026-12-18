# Deployment notes

Current scope: a single-user local tool. It has been verified with a fresh `pip install .` on
Python 3.11 and run under Python 3.12. It has not been deployed anywhere.

## Configuration

| Setting | Default | Purpose |
|---|---|---|
| `--home` / `COMPLIANCE_INVESTIGATOR_HOME` | `./work-data` | Workspace root: `originals/`, `normalized/` (SQLite), `converted/`, `investigations/`, `reports/`, `tmp/` |
| `--model` | `offline` | `anthropic` enables the optional Claude adapter |
| `--model-name` / `COMPLIANCE_INVESTIGATOR_MODEL` | `claude-opus-5-5` | Model id for the Claude adapter |
| `ANTHROPIC_API_KEY` or `ant auth login` | unset | Credentials, read by the SDK itself; never stored by this package |

## Running in a container

- Mount the workspace as a volume and set `COMPLIANCE_INVESTIGATOR_HOME`. Everything persistent lives
  there.
- Offline mode needs no outbound network. Only `--model anthropic` contacts the provider's API.
- Run as a non-root user. Originals are written read-only (`0444`).
- Per-operation temporary directories are created under `tmp/` and removed afterwards.

## Limits and safeguards

- Input files: extension allowlist (`.xlsx .csv .tsv .json .txt .md`), 50 MB cap, XLSX magic-byte
  check, and rejection of binary content.
- Ingestion runs one transaction per dataset. A failure rolls back that dataset only.
- Retrieval results are capped at 50 items. Agent tool results are capped at 12,000 characters.
- The agent defaults to 8 model calls, 20 tool calls and 300 seconds. The Claude adapter uses a
  120-second request timeout, 2 SDK retries and 16,000 max output tokens.

## Before multi-user or production use

- SQLite allows one writer at a time. Move to a server database, or one workspace per user, for
  concurrent writers.
- Add authentication and authorization in front of the CLI or service. None exists today.
- Decide data-handling rules before sending any real data to a hosted model.
- Add structured logging and metrics. Today the CLI prints to stdout and results carry their own
  diagnostics.
- Review the requirement-signal phrase lists and expression dialect against the real rule language.
  Both are tuned to the fictional dataset.
