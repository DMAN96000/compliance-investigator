"""Blind baseline: run every mapped case through the offline CLI and record what it actually returns.

Each case gets its own empty workspace under ``--scratch``. The CLI is invoked as a
subprocess exactly as a user would (``ingest`` twice, ``investigate --model offline``,
``show --format json``) with ``ANTHROPIC_API_KEY`` removed from the environment.
Nothing here interprets the cases: every column is copied or mechanically derived
from the CLI's saved result, and the input limitations come from
``mapping/mapping_report.json``.

Outputs (in this directory):
* ``baseline.csv`` / ``baseline.md`` - one row per case;
* ``raw/<CASE>/`` - the CLI's result JSON, Markdown report and console log;
* ``run_metadata.json`` - CLI version, interpreter, git commit, counts.

Run (after ``mapping/map_cases.py``):
    python examples/blind_review/baseline/run_baseline.py --cli <path to compliance-investigator> --scratch <empty dir>
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAP_DIR = HERE.parent / "mapping"
MAPPED = MAP_DIR / "mapped"
REPORT = MAP_DIR / "mapping_report.json"
RAW = HERE / "raw"
REPO = HERE.parents[2]

COLUMNS = ["case_id", "rule_id", "run_status", "actual_decision", "proposed_change", "cited_source_ids",
           "traceability", "next_step", "input_limitation"]
REF_KEYS = {"evidence_refs", "supporting_evidence", "contradicting_evidence", "explaining_evidence", "evidence_ref"}


def run(cmd: list[str], env: dict, log: list[str], scratch: Path) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=300)
    def redact(text: str) -> str:
        return text.replace(str(scratch), "<scratch>").replace(str(REPO), "<repo>")

    shown = " ".join(redact(c) for c in cmd[1:])
    log.append(f"$ compliance-investigator {shown}\n[exit {p.returncode}]\n" + redact(p.stdout + p.stderr))
    return p


# Parts of a result that state the decision and its basis, and parts that only report context.
DECISION_PARTS = ("findings", "hypotheses", "proposed_corrections", "missing_information")
OTHER_PARTS = ("requirement_signals", "configuration_differences", "validation_tests")


def cited_ids(result: dict, parts: tuple[str, ...]) -> set[str]:
    """Evidence ids referenced from the given parts of the result."""
    out: set[str] = set()

    def walk(node, key=None):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, str) and key in REF_KEYS:
            out.add(node)

    walk({k: result.get(k) for k in parts})
    return out


def row_for(case: dict, result: dict) -> dict:
    ev = {e["evidence_id"]: e for e in result["evidence"]}
    cited = cited_ids(result, DECISION_PARTS)
    src_ids = set(case["source_ids"])
    cited_src = sorted({ev[i]["record_id"] for i in cited if i in ev and ev[i].get("record_id") in src_ids})
    side = cited_ids(result, OTHER_PARTS)
    side_src = sorted({ev[i]["record_id"] for i in side if i in ev and ev[i].get("record_id") in src_ids} - set(cited_src))
    ledger_src = sorted({e["record_id"] for e in result["evidence"] if e.get("record_id") in src_ids})
    other = sorted({f"{ev[i]['evidence_type']}" + (f":{ev[i]['record_id']}.{ev[i]['field']}" if ev[i].get("record_id") else
                                                   f":{ev[i].get('field') or ''}")
                    for i in cited if i in ev and ev[i].get("record_id") not in src_ids})
    foreign = sorted({ev[i]["record_id"] for i in cited if i in ev and ev[i].get("record_id")
                      and ev[i]["record_id"] not in src_ids and ev[i]["record_id"] != case["rule_id"]})

    rec = [c for c in result["proposed_corrections"] if c["recommended"]]
    change = "; ".join(f"{ch['field']}: {ch['current']} -> {ch['proposed']}" for c in rec for ch in c["changes"]) or "none"
    others = [c for c in result["proposed_corrections"] if not c["recommended"]]
    if others:
        change += " (not recommended: " + "; ".join(
            f"{c['correction_id']} [{c['support']}] " + ", ".join(f"{ch['field']} -> {ch['proposed']}" for ch in c["changes"])
            for c in others) + ")"

    if result["missing_information"]:
        nxt = " | ".join(q["question"] for q in result["missing_information"])
    elif rec:
        nxt = " | ".join(c["required_validation"] for c in rec)
    else:
        nxt = f"none stated by the engine (status rationale: {result['status_rationale']})"

    if cited_src:
        trace = "decision basis cites original source IDs"
    else:
        trace = ("NOT traceable to any original source ID: the findings behind the decision cite only "
                 + (", ".join(other) or "nothing"))
        if side_src:
            trace += (f"; {', '.join(side_src)} cited only as a requirement signal or comparison, "
                      "not by any finding")
        rest = sorted(set(ledger_src) - set(side_src))
        if rest:
            trace += f"; {', '.join(rest)} in the evidence ledger but not cited"
    if foreign:
        trace += f"; cites record id(s) not in this case: {', '.join(foreign)}"

    rule_place = case["placement"]["rule"]
    ev_place = case["placement"]["evidence"]
    not_read_rule = [k for k, v in rule_place.items() if v == "extra"]
    not_read_ev = [k for k, v in ev_place.items() if v == "extra"]
    lim = [f"rule keys with no engine field (kept verbatim): {', '.join(not_read_rule)}" if not_read_rule else "",
           f"evidence keys with no engine field (kept verbatim): {', '.join(not_read_ev)}" if not_read_ev else ""]
    lim += [g for g in case["gaps"] if g.startswith(("threshold_operator", "rule status"))]
    lim.append("review_as_of_date and trigger passed only as free-text context")
    return {
        "case_id": case["case_id"], "rule_id": case["rule_id"], "run_status": "COMPLETED",
        "actual_decision": result["status"], "proposed_change": change,
        "cited_source_ids": (", ".join(cited_src) or "none")
                            + (f" (signal/comparison only: {', '.join(side_src)})" if side_src else ""),
        "traceability": trace, "next_step": nxt,
        "input_limitation": "; ".join(x for x in lim if x),
    }


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def write_markdown(rows: list[dict], meta: dict, report: dict) -> None:
    w = []
    w.append("# Blind baseline: offline CLI on the fictional Rule Review Test Pack")
    w.append("")
    w.append(f"Pack: {report['pack_name']} v{report['pack_version']}, review_as_of_date {report['review_as_of_date']}. "
             f"Engine: `{meta['cli']}` at commit `{meta['git_commit']}`, `--model offline`, no API key in the "
             "environment, one empty workspace per case.")
    w.append("")
    w.append("Every column is copied or mechanically derived from the CLI's saved result (`raw/<CASE>/result.json`). "
             "No result was inferred from the case text. The engine's statuses are reported as they are. It does not "
             "emit the pack's RECOMMEND_CHANGE / HOLD / LEAVE_ALONE decisions or next-step types, and no translation "
             "is applied.")
    w.append("")
    w.append("## Counts")
    w.append("")
    w.append(f"- Cases: {meta['cases']}. Completed (ingested without rejection and investigated): {meta['completed']}. "
             f"Unmappable (could not be ingested or run): {meta['unmappable']}.")
    w.append("- Decisions: " + ", ".join(f"{k} {v}" for k, v in meta["decisions"].items()) + ".")
    w.append(f"- Cases whose decision basis (findings, hypotheses, corrections, questions) cites an original "
             f"source ID: {meta['cases_whose_decision_basis_cites_source_ids']} of {meta['cases']}.")
    w.append(f"- Cases whose every input landed in an engine field: "
             f"{meta['cases_with_every_input_in_an_engine_field']} of {meta['cases']}. All other inputs were kept "
             "verbatim but have no engine field (see the limitation column and `../mapping/mapping_report.json`).")
    w.append("")
    w.append("Pack-level inputs with no place in the engine's input schema:")
    w.extend(f"- {g}" for g in report["pack_level_gaps"])
    w.append("")
    w.append("## One row per case")
    w.append("")
    w.append("| " + " | ".join(COLUMNS) + " |")
    w.append("|" + "---|" * len(COLUMNS))
    for r in rows:
        w.append("| " + " | ".join(_cell(str(r[c])) for c in COLUMNS) + " |")
    w.append("")
    w.append("## Reproduce")
    w.append("")
    w.append("```")
    w.append("python examples/blind_review/mapping/map_cases.py")
    w.append("python examples/blind_review/baseline/run_baseline.py --cli <compliance-investigator> --scratch <empty dir>")
    w.append("```")
    (HERE / "baseline.md").write_text("\n".join(w) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cli", required=True, help="path to the compliance-investigator executable")
    ap.add_argument("--scratch", required=True, help="empty directory for per-case workspaces")
    args = ap.parse_args()
    scratch = Path(args.scratch).resolve()
    if scratch.exists() and any(scratch.iterdir()):
        sys.exit(f"--scratch {scratch} is not empty")
    scratch.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    if RAW.exists():
        shutil.rmtree(RAW)

    rows = []
    for case in report["cases"]:
        cid, rid = case["case_id"], case["rule_id"]
        m, home, log = MAPPED / cid, scratch / cid / "ws", []
        out = RAW / cid
        out.mkdir(parents=True)
        base = [args.cli, "--home", str(home)]
        problems = []
        for name, ds in (("rule", "case_rule"), ("sources", "case_sources")):
            p = run(base + ["ingest", str(m / f"{name}.json"), "--dataset", ds, "--mapping", str(m / f"{name}.mapping.json")],
                    env, log, scratch)
            if p.returncode != 0 or "IMPORTED" not in p.stdout or "rejected: 0" not in p.stdout:
                problems.append(f"ingest {name} did not import cleanly (exit {p.returncode})")
        context = (m / "context.txt").read_text(encoding="utf-8").strip()
        p = run(base + ["investigate", rid, "--model", "offline", "--context", context], env, log, scratch)
        inv = next((ln.split(":")[0] for ln in p.stdout.splitlines() if ln.startswith("INV-")), None)
        result = None
        if inv:
            s = run(base + ["show", inv, "--format", "json"], env, log, scratch)
            if s.returncode == 0:
                result = json.loads(s.stdout)
                (out / "result.json").write_text(s.stdout, encoding="utf-8")
                md = run(base + ["show", inv, "--format", "markdown"], env, log[:0], scratch)
                (out / "report.md").write_text(md.stdout, encoding="utf-8")
        (out / "cli.log").write_text("\n".join(log), encoding="utf-8")
        if result is None or problems:
            rows.append({"case_id": cid, "rule_id": rid, "run_status": "UNMAPPABLE",
                         "actual_decision": "not run", "proposed_change": "n/a", "cited_source_ids": "n/a",
                         "traceability": "n/a", "next_step": "n/a",
                         "input_limitation": "; ".join(problems or [f"investigate produced no result (exit {p.returncode})"])})
            continue
        if result["model"]["mode"] != "offline" or result["model"]["model_used"]:
            sys.exit(f"{cid}: result was not produced offline: {result['model']}")
        rows.append(row_for(case, result))

    with (HERE / "baseline.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    completed = sum(r["run_status"] == "COMPLETED" for r in rows)
    version = subprocess.run([args.cli, "--version"], capture_output=True, text=True, env=env).stdout.strip()
    meta = {"cli": version, "mode": "offline", "anthropic_api_key_in_env": False,
            "git_commit": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                                         cwd=HERE).stdout.strip(),
            "cases": len(rows), "completed": completed, "unmappable": len(rows) - completed,
            "decisions": {d: sum(r["actual_decision"] == d for r in rows) for d in sorted({r["actual_decision"] for r in rows})},
            "cases_whose_decision_basis_cites_source_ids": sum(r["traceability"].startswith("decision basis cites")
                                                               for r in rows)}
    meta["cases_with_every_input_in_an_engine_field"] = sum(
        all(v != "extra" for part in ("rule", "evidence") for v in c["placement"][part].values()) for c in report["cases"])
    (HERE / "run_metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    write_markdown(rows, meta, report)
    print(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
