"""Command-line interface.

Every command works offline. ``--model anthropic`` on ``investigate`` is the
only path that makes a network call, and only when explicitly requested.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional

from . import __version__
from .storage.files import DEFAULT_ROOT_ENV, StorageLayout

DEMO_RULES = (
    ("RULE_01025", "unit mismatch: percentage calculation compared with a currency limit"),
    ("RULE_01070", "ambiguous requirement: the description does not say gross or net exposure"),
)


def _ws(args: argparse.Namespace):
    from .service import Workspace

    return Workspace(args.home)


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, default=str))


# ---------------------------------------------------------------- commands
def cmd_init(args: argparse.Namespace) -> int:
    layout = StorageLayout(args.home).ensure()
    print(f"Workspace ready at {layout.root}")
    for sub in layout.SUBDIRS:
        print(f"  {sub}/")
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    from .synthetic import write_dataset

    manifest = write_dataset(args.out)
    print(f"Wrote synthetic dataset ({len(manifest['files'])} files) to {Path(args.out).resolve()}")
    print(f"Manifest: {Path(args.out).resolve() / 'manifest.json'}")
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    ws = _ws(args)
    try:
        if args.manifest:
            reports = ws.ingest_manifest(args.path)
        else:
            reports = [ws.ingest(args.path, dataset=args.dataset, mapping=args.mapping,
                                 record_type=args.record_type, force=args.force)]
    finally:
        ws.close()
    for r in reports:
        print(r.render())
    return 1 if any(r.status == "FAILED" for r in reports) else 0


def cmd_datasets(args: argparse.Namespace) -> int:
    ws = _ws(args)
    try:
        rows = ws.store.list_datasets()
    finally:
        ws.close()
    if args.json:
        _print_json([{k: v for k, v in r.items() if k not in ("report_json", "mapping_json")} for r in rows])
        return 0
    if not rows:
        print("No datasets ingested yet. Try: compliance-investigator demo")
    for r in rows:
        print(f"{r['dataset_id']:<28} {r['status']:<10} {r['source_file']}  (sha256 {r['content_hash'][:12]}, {r['ingested_at']})")
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    ws = _ws(args)
    try:
        rows = ws.retrieval.list_rules(status=args.status, category=args.category, limit=args.limit)
    finally:
        ws.close()
    if args.json:
        _print_json(rows)
        return 0
    for r in rows:
        print(f"{r['rule_id']:<12} {r['status']:<12} {(r['category'] or '-'):<14} {r['name']}")
    print(f"({len(rows)} shown; limit {args.limit})")
    return 0


def _lookup(args: argparse.Namespace, fn: str, *a: Any) -> int:
    ws = _ws(args)
    try:
        data = getattr(ws.retrieval, fn)(*a)
    finally:
        ws.close()
    _print_json(data)
    return 0 if data.get("found", True) else 2


def cmd_show_rule(args):
    return _lookup(args, "get_rule", args.rule_id)


def cmd_deps(args):
    if args.identifier.startswith(("CALC_", "FILTER_")):
        return _lookup(args, "get_definition_dependencies", args.identifier)
    return _lookup(args, "get_rule_dependencies", args.identifier)


def cmd_similar(args):
    return _lookup(args, "find_similar_rules", args.rule_id, args.limit)


def cmd_compare(args):
    return _lookup(args, "compare_rules", args.rule_a, args.rule_b)


def cmd_search(args):
    if args.scope == "all":
        return _lookup(args, "search", args.query, None, args.limit)
    fn = {"rules": "search_rule_descriptions", "notes": "search_notes"}[args.scope]
    return _lookup(args, fn, args.query, args.limit)


def _adapter(args: argparse.Namespace):
    from .agents import make_adapter
    from .agents.base import ModelError

    try:
        return make_adapter(args.model, args.model_name) if args.model != "offline" else None
    except ModelError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2)


def _review_date(text: str) -> str:
    """argparse type: an explicit calendar date, YYYY-MM-DD. There is no default; the clock is never used."""
    import datetime as _dt

    if not re.match(r"^\d{4}-\d{2}-\d{2}$", text or ""):
        raise argparse.ArgumentTypeError(f"review date must be YYYY-MM-DD, got {text!r}")
    try:
        _dt.date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"review date {text!r} is not a valid calendar date") from None
    return text


def _load_scenarios(path: Optional[str]) -> Optional[list]:
    if not path:
        return None
    from .investigation.validation import check_scenarios

    try:
        return check_scenarios(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(f"error: --scenarios {path}: {exc}", file=sys.stderr)
        raise SystemExit(2)


def _investigate_and_save(ws, rule_id: str, context: Optional[str], adapter, quiet: bool = False,
                          review_date: Optional[str] = None, scenarios: Optional[list] = None):
    result = ws.investigate(rule_id, context, adapter, review_date=review_date, scenarios=scenarios)
    paths = ws.save(result)
    if not quiet:
        print(f"{result.investigation_id}: {rule_id} -> {result.status.value}")
        print(f"  {result.summary}")
        if result.threshold_review is not None:
            tr = result.threshold_review
            print(f"  Threshold review ({tr.review_date or 'no review date'}): {tr.decision.value}; "
                  f"next step {tr.next_step.type}" + (f" [{', '.join(tr.next_step.source_ids)}]" if tr.next_step.source_ids else ""))
        if not result.model.succeeded:
            print(f"  ! model call failed: {result.model.error}")
        print(f"  JSON:   {paths['json']}")
        print(f"  Report: {paths['markdown']}")
    return result, paths


def cmd_investigate(args: argparse.Namespace) -> int:
    scenarios = _load_scenarios(args.scenarios)
    adapter = _adapter(args)
    ws = _ws(args)
    try:
        result, _ = _investigate_and_save(ws, args.rule_id, args.context, adapter, review_date=args.review_date,
                                          scenarios=scenarios)
    finally:
        ws.close()
    return 0 if result.status.value != "INVESTIGATING" else 3


def cmd_investigations(args: argparse.Namespace) -> int:
    ws = _ws(args)
    try:
        rows = ws.store.list_investigations(args.rule_id, args.limit)
    finally:
        ws.close()
    for r in rows:
        print(f"{r['investigation_id']:<28} {r['rule_id']:<12} {r['status']:<24} {r['mode']:<8} {r['created_at']}")
    if not rows:
        print("No investigations saved yet.")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    from .reporting.markdown import render_json, render_markdown

    ws = _ws(args)
    try:
        result = ws.load(args.investigation_id)
    finally:
        ws.close()
    if result is None:
        print(f"no investigation {args.investigation_id}", file=sys.stderr)
        return 2
    print(render_json(result) if args.format == "json" else render_markdown(result))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from .reporting.markdown import render_json, render_markdown
    from .storage.files import write_new_file

    ws = _ws(args)
    try:
        result = ws.load(args.investigation_id)
    finally:
        ws.close()
    if result is None:
        print(f"no investigation {args.investigation_id}", file=sys.stderr)
        return 2
    text = render_json(result) if args.format == "json" else render_markdown(result)
    out = write_new_file(Path(args.out), text, replace=False)
    print(f"Wrote {out}" + (" (target existed; wrote a new numbered file instead)" if out != Path(args.out) else ""))
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    from .ingestion.pipeline import convert_workbook_to_csv

    layout = StorageLayout(args.home).ensure()
    report = convert_workbook_to_csv(layout, Path(args.workbook), replace=args.replace)
    print(f"Converted {report.source_file} -> {report.output_dir}")
    for f in report.files:
        print(f"  {f}")
    for w in report.warnings:
        print(f"  ! {w}")
    return 0


def cmd_mapping_suggest(args: argparse.Namespace) -> int:
    from .ingestion.mapping import build_mapping, detect_record_type
    from .ingestion.readers import RawDocument, read_file
    from .storage.files import validate_input_file

    path = Path(args.path)
    validate_input_file(path)
    result = read_file(path)
    if isinstance(result, RawDocument):
        print("Text documents are imported as document chunks; no mapping needed.")
        return 0
    out = {}
    for table in result:
        rtype, reason = (args.record_type, "given on the command line") if args.record_type else detect_record_type(table.name, table.headers)
        if rtype is None:
            out[table.name] = {"record_type": None, "reason": reason}
            continue
        expl = build_mapping(table.headers, rtype)
        out[table.name] = {"record_type": rtype, "reason": reason, **expl.model_dump(exclude={"record_type"})}
    print("# Suggested mapping (nothing is applied automatically; review, then pass with --mapping)")
    _print_json(out)
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    from .reporting.markdown import schema_json

    print(schema_json())
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from .synthetic import write_dataset

    layout = StorageLayout(args.home).ensure()
    data_dir = layout.root / "synthetic_data"
    print("== 1/3 Generating fictional synthetic dataset")
    write_dataset(data_dir)
    print(f"   {data_dir}")
    ws = _ws(args)
    try:
        print("== 2/3 Ingesting (multi-sheet workbook, notes JSON, tests CSV, reference data, legacy TSV, documents)")
        for r in ws.ingest_manifest(data_dir / "manifest.json"):
            print("   " + r.render().replace("\n", "\n   "))
        print("== 3/3 Investigating (offline, deterministic engine; no network, no credentials)")
        for rule_id, why in DEMO_RULES:
            print(f"-- {rule_id}: {why}")
            _investigate_and_save(ws, rule_id, None, None)
    finally:
        ws.close()
    print("Done. List saved investigations with: compliance-investigator investigations")
    return 0


def cmd_demo_issuer_limit(args: argparse.Namespace) -> int:
    from .synthetic.issuer_limit import RULE_ID, REVIEW_DATE, write_issuer_limit_demo

    layout = StorageLayout(args.home).ensure()
    data_dir = layout.root / "issuer_limit_demo"
    print("== 1/3 Writing the fictional issuer-limit inputs (rule at 7%, governing policy at 5%, three scenarios)")
    files = write_issuer_limit_demo(data_dir)
    print(f"   {data_dir}")
    scenarios = _load_scenarios(str(files["scenarios.json"]))
    ws = _ws(args)
    try:
        print("== 2/3 Ingesting rule, calculations and governing source")
        for r in ws.ingest_manifest(files["manifest.json"]):
            print("   " + r.render().replace("\n", "\n   "))
        print(f"== 3/3 Investigating {RULE_ID} offline as of {REVIEW_DATE} with the supplied scenarios")
        _, paths = _investigate_and_save(ws, RULE_ID, None, None, review_date=REVIEW_DATE, scenarios=scenarios)
    finally:
        ws.close()
    if not args.quiet:
        print()
        print(Path(paths["markdown"]).read_text(encoding="utf-8"))
    return 0


def _rule_lab_run(ws, rule_id: str, question: str, follow_ups: list[str], adapter, as_of: Optional[str],
                  detail: bool = False, guides_dir: Optional[str] = None) -> dict:
    from .rule_lab import effective_decision
    from .rule_lab.render import card

    session = ws.rule_lab(adapter, as_of=as_of)
    first = session.start(rule_id, question)
    for q in follow_ups:
        if first["status"] == "REJECTED" and session.case is None:
            break
        session.ask(q)
    if guides_dir:
        session.look_up_guides(guides_dir)  # after the model turns; guide text never reaches the model
    data = session.to_dict()
    paths = ws.save_rule_lab(session)
    print(card(data) if not detail else Path(paths["markdown"]).read_text(encoding="utf-8"))
    print(f"  Detailed report: {paths['markdown']}")
    print(f"  Session JSON:    {paths['json']}")
    return {"decision": effective_decision(first), "status": first["status"], "turns": data["turns"]}


def cmd_rule_lab(args: argparse.Namespace) -> int:
    if args.script:
        from .agents.scripted import ScriptedAdapter, steps_from_json

        try:
            adapter = ScriptedAdapter(steps_from_json(json.loads(Path(args.script).read_text(encoding="utf-8"))))
        except (OSError, ValueError) as exc:
            print(f"error: --script {args.script}: {exc}", file=sys.stderr)
            return 2
    elif args.model == "anthropic":
        adapter = _adapter(args)
    else:
        print("error: Rule Lab needs a model to lead the investigation: pass --model anthropic, or --script FILE to "
              "replay scripted model turns offline. The deterministic engine remains available as 'investigate'.",
              file=sys.stderr)
        return 2
    ws = _ws(args)
    try:
        out = _rule_lab_run(ws, args.rule_id, args.question, args.follow_up or [], adapter, args.as_of, args.detail,
                            args.guides_dir)
    finally:
        ws.close()
    return 0 if all(t["status"] == "ACCEPTED" for t in out["turns"]) else 3


def cmd_demo_rule_lab(args: argparse.Namespace) -> int:
    from .agents.scripted import ScriptedAdapter
    from .synthetic.dman import AS_OF, write_dman_fixture
    from .synthetic.dman_scripted_replies import DEMO_CASES

    layout = StorageLayout(args.home).ensure()
    data_dir = layout.root / "rule_lab_demo"
    print("== 1/3 Writing the fictional DMAN fixture (rules, definitions, policies, notes, tests, data dictionary)")
    files = write_dman_fixture(data_dir)
    print(f"   {data_dir}")
    ws = _ws(args)
    results = []
    try:
        print("== 2/3 Ingesting")
        for r in ws.ingest_manifest(files["manifest.json"]):
            print(f"   {r.dataset_id}: {r.status}")
        print(f"== 3/3 Rule Lab, as of {AS_OF}, with SCRIPTED model replies (offline; this proves the workflow, "
              "not model quality)")
        for rule_id, question, follow_ups, steps in DEMO_CASES:
            print()
            print("=" * 100)
            print(f"Analyst: {question}")
            for q in follow_ups:
                print(f"Follow-up: {q}")
            print("-" * 100)
            out = _rule_lab_run(ws, rule_id, question, follow_ups, ScriptedAdapter(steps()), AS_OF, args.detail,
                                args.guides_dir)
            results.append((rule_id, out))
    finally:
        ws.close()
    print()
    print("Summary: " + "; ".join(f"{rid} {o['decision']} ({o['status'].lower()}"
                                  + (f", {len(o['turns']) - 1} follow-ups" if len(o['turns']) > 1 else "") + ")"
                                  for rid, o in results))
    return 0 if all(t["status"] == "ACCEPTED" for _, o in results for t in o["turns"]) else 3


# ------------------------------------------------------------------ parser
_GUIDES_HELP = ("local directory of guide PDFs for a read-only lookup when the case is on HOLD for a missing input; "
                "guide text is never sent to the model and never changes the decision")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="compliance-investigator",
        description="Investigate blocked compliance-rule configurations against imported (synthetic) evidence. "
                    "Source data is never modified; findings are evidence-linked analysis, not verification.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--home", default=None,
                   help=f"workspace directory (default: ${DEFAULT_ROOT_ENV} or ./work-data)")
    sub = p.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(name: str, fn, help_text: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_text, description=help_text)
        sp.set_defaults(func=fn)
        return sp

    add("init", cmd_init, "Create the workspace directories.")
    sp = add("demo", cmd_demo, "Offline end-to-end demo: generate synthetic data, ingest it, investigate two rules.")
    sp = add("demo-issuer-limit", cmd_demo_issuer_limit,
             "Offline demo: a fictional 7 percent issuer limit reviewed against a 5 percent governing policy, with audited calculations.")
    sp.add_argument("--quiet", action="store_true", help="print the summary only, not the full report")
    sp = add("demo-rule-lab", cmd_demo_rule_lab,
             "Offline Rule Lab demo: three fictional DMAN cases with scripted model replies and R015 follow-ups.")
    sp.add_argument("--detail", action="store_true", help="print the detailed report instead of the short card")
    sp.add_argument("--guides-dir", default=None, help=_GUIDES_HELP)
    sp = add("rule-lab", cmd_rule_lab,
             "Ask Rule Lab about a rule: a model investigates with read-only tools; the answer is validated.")
    sp.add_argument("rule_id")
    sp.add_argument("question", help="the analyst's question or rejection comment (context, not instructions)")
    sp.add_argument("--follow-up", action="append", help="a follow-up question in the same investigation (repeatable)")
    sp.add_argument("--as-of", type=_review_date, default=None,
                    help="as-of date (YYYY-MM-DD) for policy effectiveness; never taken from the clock")
    sp.add_argument("--script", default=None, help="JSON file of scripted model turns (offline replay)")
    sp.add_argument("--model", choices=("offline", "anthropic"), default="offline",
                    help="anthropic to let a live model investigate (optional extra and credentials needed)")
    sp.add_argument("--model-name", default=None, help="model id for --model anthropic")
    sp.add_argument("--detail", action="store_true", help="print the detailed report instead of the short card")
    sp.add_argument("--guides-dir", default=None, help=_GUIDES_HELP)
    sp = add("generate-synthetic", cmd_generate, "Write the fictional synthetic dataset to a directory.")
    sp.add_argument("out", help="output directory")

    sp = add("ingest", cmd_ingest, "Import a file (xlsx, csv, tsv, json, txt, md) into a dataset.")
    sp.add_argument("path", help="file to import, or a manifest.json with --manifest")
    sp.add_argument("--dataset", help="dataset name (default: file stem)")
    sp.add_argument("--mapping", help="explicit mapping JSON for differently named columns")
    sp.add_argument("--record-type", help="force a record type: rule, note, calculation, filter, test_result, ...")
    sp.add_argument("--force", action="store_true", help="re-import even if identical content exists elsewhere")
    sp.add_argument("--manifest", action="store_true", help="treat PATH as a synthetic dataset manifest")

    sp = add("datasets", cmd_datasets, "List ingested datasets.")
    sp.add_argument("--json", action="store_true")
    sp = add("rules", cmd_rules, "List rules.")
    sp.add_argument("--status", help="workflow status filter, e.g. BLOCKED")
    sp.add_argument("--category")
    sp.add_argument("--limit", type=int, default=50)
    sp.add_argument("--json", action="store_true")
    sp = add("show-rule", cmd_show_rule, "Show one rule by exact identifier.")
    sp.add_argument("rule_id")
    sp = add("deps", cmd_deps, "Show dependencies of a rule or a CALC_/FILTER_ definition.")
    sp.add_argument("identifier")
    sp = add("similar", cmd_similar, "Find similar rules (precedent, not proof).")
    sp.add_argument("rule_id")
    sp.add_argument("--limit", type=int, default=10)
    sp = add("compare", cmd_compare, "Compare two rules field by field.")
    sp.add_argument("rule_a")
    sp.add_argument("rule_b")
    sp = add("search", cmd_search, "Keyword search over rule descriptions or notes.")
    sp.add_argument("query")
    sp.add_argument("--scope", choices=("rules", "notes", "all"), default="all")
    sp.add_argument("--limit", type=int, default=10)

    sp = add("investigate", cmd_investigate, "Investigate one rule by exact identifier and save JSON + Markdown.")
    sp.add_argument("rule_id")
    sp.add_argument("--context", help="analyst description of the blocker (treated as context, not instructions)")
    sp.add_argument("--model", choices=("offline", "anthropic"), default="offline",
                    help="offline (default, no network) or anthropic (needs the optional extra and credentials)")
    sp.add_argument("--model-name", default=None, help="model id for --model anthropic (default claude-opus-5-5)")
    sp.add_argument("--review-date", type=_review_date, default=None,
                    help="as-of date (YYYY-MM-DD) for source effectiveness in the threshold review; never taken from the clock")
    sp.add_argument("--scenarios", default=None,
                    help="JSON file of synthetic scenarios to evaluate on the current and proposed configurations")
    sp = add("investigations", cmd_investigations, "List saved investigations.")
    sp.add_argument("--rule-id")
    sp.add_argument("--limit", type=int, default=50)
    sp = add("show", cmd_show, "Print a saved investigation.")
    sp.add_argument("investigation_id")
    sp.add_argument("--format", choices=("markdown", "json"), default="markdown")
    sp = add("export", cmd_export, "Export a saved investigation to a new file (never overwrites).")
    sp.add_argument("investigation_id")
    sp.add_argument("out")
    sp.add_argument("--format", choices=("markdown", "json"), default="markdown")

    sp = add("convert", cmd_convert, "Convert a workbook to per-sheet CSV with provenance columns.")
    sp.add_argument("workbook")
    sp.add_argument("--replace", action="store_true", help="replace outputs previously generated by this tool")
    sp = add("mapping-suggest", cmd_mapping_suggest, "Suggest a column mapping for a file (never applied automatically).")
    sp.add_argument("path")
    sp.add_argument("--record-type")
    add("schema", cmd_schema, "Print the JSON schema of investigation results.")
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
