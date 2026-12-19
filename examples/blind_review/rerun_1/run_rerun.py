"""Rerun 1: the same 14 mapped cases through the offline CLI after the threshold review path was added.

Inputs are exactly the baseline's: ``mapping/mapped/<CASE>/`` files are reused unchanged (no remapping,
no edits to evidence, authority or dates). The only new CLI argument is ``--review-date``, set to the
pack-level ``review_as_of_date`` recorded in ``mapping/mapping_report.json`` (one date for every case).
The ingest, investigate and column derivation code is imported from ``baseline/run_baseline.py`` so
the two runs are produced the same way. The baseline directory is only read.

Nothing here interprets the cases. Every column is copied or mechanically derived from the CLI's
saved result. Input placement is recomputed with the current ``build_mapping``, because the new
mapping synonyms let ingestion type some keys that the baseline kept verbatim.

Outputs (in this directory):
* ``rerun.csv`` / ``rerun.md`` - one row per case;
* ``comparison.csv`` - baseline vs rerun, per case;
* ``raw/<CASE>/`` - the CLI's result JSON, Markdown report and console log;
* ``run_metadata.json`` - CLI version, git commit, review date, counts.

Run:
    python examples/blind_review/rerun_1/run_rerun.py --cli <path to compliance-investigator> --scratch <empty dir>
Re-derive the tables from the saved ``raw/`` results without calling the CLI again:
    python examples/blind_review/rerun_1/run_rerun.py --from-raw
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from compliance_investigator.ingestion.mapping import build_mapping

HERE = Path(__file__).resolve().parent
BLIND = HERE.parent
MAPPED = BLIND / "mapping" / "mapped"
REPORT = BLIND / "mapping" / "mapping_report.json"
BASELINE_CSV = BLIND / "baseline" / "baseline.csv"
RAW = HERE / "raw"

_spec = importlib.util.spec_from_file_location("run_baseline", BLIND / "baseline" / "run_baseline.py")
baseline = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(baseline)  # type: ignore[union-attr]

COLUMNS = ["case_id", "rule_id", "run_status", "actual_decision", "threshold_review", "proposed_change",
           "justifying_source_ids", "cited_source_ids", "traceability", "next_step", "missing", "not_reviewed",
           "input_limitation"]


def placement(case_dir: Path) -> dict[str, dict[str, str]]:
    """Which input keys the current ingestion types into an engine field, and which it keeps verbatim."""
    out = {}
    for name, rtype, table, part in (("rule", "rule", "rules", "rule"), ("sources", "note", "notes", "evidence")):
        rows = json.loads((case_dir / f"{name}.json").read_text(encoding="utf-8"))[table]
        mapping = json.loads((case_dir / f"{name}.mapping.json").read_text(encoding="utf-8"))
        explicit = next(iter(mapping["tables"].values()))["fields"]
        headers = sorted({k for r in rows for k in r})
        mapped = build_mapping(headers, rtype, explicit).mapped
        by_src = {src: fld for fld, src in mapped.items()}
        out[part] = {h: (by_src[h] if h in by_src else "extra") for h in headers if h != "rule_id" or part == "rule"}
    return out


def row_for(case: dict, result: dict, place: dict) -> dict:
    row = baseline.row_for(case, result)  # decision, change, cited ids and traceability exactly as in the baseline
    tr = result.get("threshold_review")
    if tr:
        row["threshold_review"] = tr["decision"]
        row["justifying_source_ids"] = ", ".join(tr["justifying_source_ids"]) or "none"
        ns = tr["next_step"]
        row["next_step"] = f"{ns['type']}: {ns['action']}" + (f" [{', '.join(ns['source_ids'])}]" if ns["source_ids"] else "")
        row["missing"] = " | ".join(tr["missing"]) or "none"
        row["not_reviewed"] = ", ".join(tr["not_reviewed"]) or "none"
    else:
        row["threshold_review"] = ("not run: no rule key maps to the threshold field" if "threshold" not in place["rule"].values()
                                   else "not run: no threshold_operator and no source with typed authority")
        row["justifying_source_ids"] = "n/a"
        row["missing"] = "n/a"
        row["not_reviewed"] = "n/a"
    extra_rule = [k for k, v in place["rule"].items() if v == "extra"]
    extra_ev = [k for k, v in place["evidence"].items() if v == "extra"]
    lim = []
    if extra_rule:
        lim.append(f"rule keys with no engine field (kept verbatim): {', '.join(extra_rule)}")
    if extra_ev:
        lim.append(f"evidence keys with no engine field (kept verbatim): {', '.join(extra_ev)}")
    if "threshold" not in place["rule"].values():
        lim.append("no rule key maps to the engine's threshold field")
    lim.append("trigger passed only as free-text context")
    row["input_limitation"] = "; ".join(lim)
    return row


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def write_markdown(rows: list[dict], comp: list[dict], meta: dict, report: dict) -> None:
    w = ["# Rerun 1: offline CLI with the threshold review path", ""]
    w.append(f"Pack: {report['pack_name']} v{report['pack_version']}. Engine: `{meta['cli']}` at commit "
             f"`{meta['git_commit']}`, `--model offline`, `--review-date {meta['review_date']}` (the pack-level "
             "review_as_of_date), no API key in the environment, one empty workspace per case. Inputs: the baseline's "
             "mapped files, unchanged. The original baseline is in `../baseline/` and was not modified.")
    w.append("")
    w.append("Every column is copied or mechanically derived from the CLI's saved result. The engine's vocabulary "
             "(statuses, CHANGE_SUPPORTED / CONFIGURATION_CORRECT / HOLD, its own next-step types) is reported as is; "
             "it is not translated to the pack's decision or next-step labels and was not scored against any answer key.")
    w.append("")
    w.append("## Counts")
    w.append("")
    w.append(f"- Cases: {meta['cases']}. Completed: {meta['completed']}. Unmappable: {meta['unmappable']}.")
    w.append("- Engine status: " + ", ".join(f"{k} {v}" for k, v in meta["decisions"].items()) + ".")
    w.append("- Threshold review: " + ", ".join(f"{k} {v}" for k, v in meta["threshold_review"].items()) + ".")
    w.append(f"- Decision basis cites original source IDs: {meta['cases_whose_decision_basis_cites_source_ids']} of "
             f"{meta['cases']} (baseline: {meta['baseline']['cases_whose_decision_basis_cites_source_ids']}).")
    w.append(f"- Next step stated by the engine: {meta['cases_with_next_step']} of {meta['cases']} "
             f"(baseline: {meta['baseline']['cases_with_next_step']}).")
    w.append(f"- Every input in an engine field: {meta['cases_with_every_input_in_an_engine_field']} of {meta['cases']} "
             f"(baseline: {meta['baseline']['cases_with_every_input_in_an_engine_field']}).")
    w.append(f"- Cases whose rule has parameters outside the threshold review: {meta['cases_with_parameters_not_reviewed']}.")
    w.append("")
    w.append("## Baseline vs rerun")
    w.append("")
    cols = list(comp[0].keys())
    w.append("| " + " | ".join(cols) + " |")
    w.append("|" + "---|" * len(cols))
    for r in comp:
        w.append("| " + " | ".join(_cell(r[c]) for c in cols) + " |")
    w.append("")
    w.append("## One row per case")
    w.append("")
    w.append("| " + " | ".join(COLUMNS) + " |")
    w.append("|" + "---|" * len(COLUMNS))
    for r in rows:
        w.append("| " + " | ".join(_cell(r[c]) for c in COLUMNS) + " |")
    w.append("")
    w.append("## Reproduce")
    w.append("")
    w.append("```")
    w.append("python examples/blind_review/rerun_1/run_rerun.py --cli <compliance-investigator> --scratch <empty dir>")
    w.append("```")
    (HERE / "rerun.md").write_text("\n".join(w) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cli", help="path to the compliance-investigator executable")
    ap.add_argument("--scratch", help="empty directory for per-case workspaces")
    ap.add_argument("--from-raw", action="store_true", help="re-derive outputs from raw/ results; no CLI calls")
    args = ap.parse_args()
    if args.from_raw:
        return derive_from_raw()
    if not (args.cli and args.scratch):
        ap.error("--cli and --scratch are required unless --from-raw is given")
    scratch = Path(args.scratch).resolve()
    if scratch.exists() and any(scratch.iterdir()):
        sys.exit(f"--scratch {scratch} is not empty")
    scratch.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    review_date = report["review_as_of_date"]
    if RAW.exists():
        shutil.rmtree(RAW)

    rows, places = [], {}
    for case in report["cases"]:
        cid, rid = case["case_id"], case["rule_id"]
        m, home, log = MAPPED / cid, scratch / cid / "ws", []
        out = RAW / cid
        out.mkdir(parents=True)
        places[cid] = placement(m)
        base = [args.cli, "--home", str(home)]
        problems = []
        for name, ds in (("rule", "case_rule"), ("sources", "case_sources")):
            p = baseline.run(base + ["ingest", str(m / f"{name}.json"), "--dataset", ds, "--mapping",
                                     str(m / f"{name}.mapping.json")], env, log, scratch)
            if p.returncode != 0 or "IMPORTED" not in p.stdout or "rejected: 0" not in p.stdout:
                problems.append(f"ingest {name} did not import cleanly (exit {p.returncode})")
        context = (m / "context.txt").read_text(encoding="utf-8").strip()
        p = baseline.run(base + ["investigate", rid, "--model", "offline", "--context", context,
                                 "--review-date", review_date], env, log, scratch)
        inv = next((ln.split(":")[0] for ln in p.stdout.splitlines() if ln.startswith("INV-")), None)
        result = None
        if inv:
            s = baseline.run(base + ["show", inv, "--format", "json"], env, log, scratch)
            if s.returncode == 0:
                result = json.loads(s.stdout)
                (out / "result.json").write_text(s.stdout, encoding="utf-8")
                md = baseline.run(base + ["show", inv, "--format", "markdown"], env, log[:0], scratch)
                (out / "report.md").write_text(md.stdout, encoding="utf-8")
        (out / "cli.log").write_text("\n".join(log), encoding="utf-8")
        if result is None or problems:
            rows.append({c: "n/a" for c in COLUMNS} | {
                "case_id": cid, "rule_id": rid, "run_status": "UNMAPPABLE", "actual_decision": "not run",
                "input_limitation": "; ".join(problems or [f"investigate produced no result (exit {p.returncode})"])})
            continue
        if result["model"]["mode"] != "offline" or result["model"]["model_used"]:
            sys.exit(f"{cid}: result was not produced offline: {result['model']}")
        rows.append(row_for(case, result, places[cid]))

    version = subprocess.run([args.cli, "--version"], capture_output=True, text=True, env=env).stdout.strip()
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=HERE).stdout.strip()
    write_outputs(rows, places, report, version, commit, review_date)
    return 0


def derive_from_raw() -> int:
    """Rebuild every table from raw/<CASE>/result.json; CLI version and commit come from run_metadata.json."""
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    prior = json.loads((HERE / "run_metadata.json").read_text(encoding="utf-8"))
    rows, places = [], {}
    for case in report["cases"]:
        cid = case["case_id"]
        places[cid] = placement(MAPPED / cid)
        path = RAW / cid / "result.json"
        if not path.exists():
            rows.append({c: "n/a" for c in COLUMNS} | {"case_id": cid, "rule_id": case["rule_id"], "run_status": "UNMAPPABLE",
                                                       "actual_decision": "not run", "input_limitation": "no saved result"})
            continue
        rows.append(row_for(case, json.loads(path.read_text(encoding="utf-8")), places[cid]))
    write_outputs(rows, places, report, prior["cli"], prior["git_commit"], prior["review_date"])
    return 0


def write_outputs(rows: list[dict], places: dict, report: dict, version: str, commit: str, review_date: str) -> None:
    with (HERE / "rerun.csv").open("w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=COLUMNS)
        wr.writeheader()
        wr.writerows(rows)

    with BASELINE_CSV.open(newline="", encoding="utf-8") as fh:
        before = {r["case_id"]: r for r in csv.DictReader(fh)}
    comp = []
    for r in rows:
        b = before[r["case_id"]]
        comp.append({
            "case_id": r["case_id"],
            "baseline_decision": b["actual_decision"], "rerun_decision": r["actual_decision"],
            "threshold_review": r["threshold_review"],
            "baseline_change": b["proposed_change"], "rerun_change": r["proposed_change"],
            "baseline_traceable": "yes" if b["traceability"].startswith("decision basis cites") else "no",
            "rerun_traceable": "yes" if r["traceability"].startswith("decision basis cites") else "no",
            "rerun_justifying_source_ids": r["justifying_source_ids"],
            "baseline_next_step": "none" if b["next_step"].startswith("none stated") else "stated",
            "rerun_next_step": r["next_step"],
        })
    with (HERE / "comparison.csv").open("w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(comp[0].keys()))
        wr.writeheader()
        wr.writerows(comp)

    bmeta = json.loads((BLIND / "baseline" / "run_metadata.json").read_text(encoding="utf-8"))
    completed = sum(r["run_status"] == "COMPLETED" for r in rows)
    meta = {
        "cli": version, "mode": "offline", "anthropic_api_key_in_env": False, "review_date": review_date,
        "git_commit": commit,
        "inputs": "mapping/mapped (unchanged from the baseline)",
        "cases": len(rows), "completed": completed, "unmappable": len(rows) - completed,
        "decisions": {d: sum(r["actual_decision"] == d for r in rows) for d in sorted({r["actual_decision"] for r in rows})},
        "threshold_review": {d: sum(r["threshold_review"] == d for r in rows)
                             for d in sorted({r["threshold_review"] for r in rows})},
        "cases_whose_decision_basis_cites_source_ids": sum(r["traceability"].startswith("decision basis cites") for r in rows),
        "cases_with_next_step": sum(not r["next_step"].startswith("none stated") for r in rows),
        "cases_with_every_input_in_an_engine_field": sum(
            all(v != "extra" for part in places[c].values() for v in part.values()) for c in places),
        "cases_with_parameters_not_reviewed": sum(r["not_reviewed"] not in ("none", "n/a") for r in rows),
        "baseline": {
            "git_commit": bmeta["git_commit"],
            "cases_whose_decision_basis_cites_source_ids": bmeta["cases_whose_decision_basis_cites_source_ids"],
            "cases_with_next_step": sum(not b["next_step"].startswith("none stated") for b in before.values()),
            "cases_with_every_input_in_an_engine_field": bmeta["cases_with_every_input_in_an_engine_field"],
        },
    }
    (HERE / "run_metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    write_markdown(rows, comp, meta, report)
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    sys.exit(main())
