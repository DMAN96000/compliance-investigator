"""Map the blind-review case pack onto the investigator's existing input schema.

Reproducible and lossless: every value in ``case_inputs.json`` is written out
verbatim (same key names, same values, same dates). Nothing is inferred from
the case text. Engine code is not changed.

For each case this writes ``mapped/<CASE>/``:

* ``rule.json``  - ``{"rules": [ ... ]}``: the ``rule_under_review`` object with
  its ``parameters`` lifted to top-level keys (names and values unchanged), so
  the ingestion reader can address them. ``parameters`` is a one-level object
  in every case.
* ``rule.mapping.json`` - explicit field mapping for the rule table.
* ``sources.json`` - ``{"notes": [ ... ]}``: each evidence item verbatim, plus
  ``rule_id`` set to the case's rule id. The engine links notes to a rule only
  by ``rule_id``; that link is the one added value.
* ``sources.mapping.json`` - explicit field mapping for the source table.
* ``context.txt`` - the ``--context`` text for ``investigate``: the case
  trigger and the pack's ``review_as_of_date``, verbatim and labelled.

``mapping_report.json`` lists, per case, where every input element lands:
``typed`` (normalized into a named engine field; this does not mean every
check uses it), ``extra`` (no engine field: kept verbatim with the record,
not used by the investigation), or ``context`` (free-text analyst context). Typed/extra placement is
computed with the package's own ``build_mapping``, so it shows what ingestion
will actually do.

Run:  python examples/blind_review/mapping/map_cases.py
"""

from __future__ import annotations

import json
from pathlib import Path

from compliance_investigator.ingestion.mapping import build_mapping, normalize_header
from compliance_investigator.ingestion.normalize import STATUS_ALIASES

HERE = Path(__file__).resolve().parent
CASES = HERE.parent / "case_inputs.json"
OUT = HERE / "mapped"

# Explicit mappings: engine field -> pack key. Only keys whose meaning is the
# same as the engine field are mapped. Everything else stays in ``extra``.
RULE_FIELDS = {"rule_id": "rule_id", "name": "rule_name", "description": "purpose", "status": "status"}
# The single parameter that is literally the rule's threshold amount.
THRESHOLD_KEYS = ("threshold_amount", "flat_threshold_amount")
SOURCE_FIELDS = {"note_id": "source_id", "rule_id": "rule_id", "timestamp": "date", "text": "content",
                 "category": "source_type"}

# Pack-level inputs that apply to every case and have no place in the engine's input schema.
PACK_LEVEL_GAPS = [
    "source_authority_rules (pack-level policy on which sources count) - no input field; the engine has no "
    "notion of source authority",
    "decision_options / next_step_types - the engine has its own statuses and does not emit these labels",
]


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def map_case(case: dict, as_of: str) -> dict:
    cid = case["case_id"]
    rule = case["rule_under_review"]
    params = rule["parameters"]
    row = {k: v for k, v in rule.items() if k != "parameters"}
    clash = sorted(set(row) & set(params))
    if clash:
        raise SystemExit(f"{cid}: parameter names {clash} clash with rule keys; cannot lift losslessly")
    if any(isinstance(v, dict) for v in params.values()):
        raise SystemExit(f"{cid}: nested parameter objects cannot be lifted losslessly")
    row.update(params)
    rule_fields = dict(RULE_FIELDS)
    thr = [k for k in THRESHOLD_KEYS if k in params]
    if len(thr) == 1:
        rule_fields["threshold"] = thr[0]
    elif len(thr) > 1:
        raise SystemExit(f"{cid}: more than one threshold parameter {thr}")

    sources = [dict(e, rule_id=rule["rule_id"]) for e in case["evidence"]]
    d = OUT / cid
    _write(d / "rule.json", {"rules": [row]})
    _write(d / "rule.mapping.json", {"description": f"{cid} rule_under_review",
                                     "tables": {"rules": {"record_type": "rule", "fields": rule_fields}}})
    _write(d / "sources.json", {"notes": sources})
    _write(d / "sources.mapping.json", {"description": f"{cid} evidence",
                                        "tables": {"notes": {"record_type": "note", "fields": SOURCE_FIELDS}}})
    context = f"Trigger: {case['trigger']} | review_as_of_date: {as_of}"
    (d / "context.txt").write_text(context + "\n", encoding="utf-8")

    # where each element lands, as ingestion will do it
    rmap = build_mapping(list(row), "rule", rule_fields)
    smap = build_mapping(sorted({k for s in sources for k in s}), "note", SOURCE_FIELDS)
    r_typed = {src: fld for fld, src in rmap.mapped.items()}
    s_typed = {src: fld for fld, src in smap.mapped.items()}
    placement = {
        "rule": {k: ({"typed": r_typed[k]} if k in r_typed else "extra") for k in row},
        "evidence": {k: ({"typed": s_typed[k]} if k in s_typed else "extra") for k in sorted({k for e in case["evidence"] for k in e})},
        "trigger": "context",
        "review_as_of_date": "context",
    }
    review = list(rmap.review_required) + list(smap.review_required)
    gaps = []
    for k, where in placement["rule"].items():
        if where == "extra":
            gaps.append(f"rule {k}={row[k]!r}: no engine field; kept verbatim in extra, not used by the investigation")
    if "threshold_operator" in row:
        gaps.append("threshold_operator: the engine reads the operator only from a rule expression in its "
                    "CALC_/FIELD_ dialect; this rule has no such expression")
    if normalize_header(str(rule["status"])) not in STATUS_ALIASES:
        gaps.append(f"rule status {rule['status']!r}: not a recognized workflow status; normalizes to UNKNOWN "
                    "(original kept in original_values)")
    for k, where in placement["evidence"].items():
        if where == "extra":
            gaps.append(f"evidence {k}: no engine field; kept verbatim in extra, not used by the investigation")
    gaps.append("review_as_of_date and trigger: passed only as free-text --context; the engine has no as-of date "
                "and does not compare effective dates")
    return {"case_id": cid, "rule_id": rule["rule_id"], "source_ids": [e["source_id"] for e in case["evidence"]],
            "placement": placement, "explicit_mapping_warnings": review, "gaps": gaps}


def verify(pack: dict) -> None:
    """Round-trip check: the mapped files reproduce every case value exactly."""
    for case in pack["cases"]:
        d = OUT / case["case_id"]
        rule = case["rule_under_review"]
        (row,) = json.loads((d / "rule.json").read_text(encoding="utf-8"))["rules"]
        params = {k: row.pop(k) for k in rule["parameters"]}
        assert params == rule["parameters"] and row == {k: v for k, v in rule.items() if k != "parameters"}, case["case_id"]
        notes = json.loads((d / "sources.json").read_text(encoding="utf-8"))["notes"]
        assert all(n.pop("rule_id") == rule["rule_id"] for n in notes), case["case_id"]
        assert notes == case["evidence"], case["case_id"]
        ctx = (d / "context.txt").read_text(encoding="utf-8")
        assert case["trigger"] in ctx and pack["review_as_of_date"] in ctx, case["case_id"]


def main() -> None:
    pack = json.loads(CASES.read_text(encoding="utf-8"))
    as_of = pack["review_as_of_date"]
    verify(pack)
    report = {"pack_name": pack["pack_name"], "pack_version": pack["version"], "review_as_of_date": as_of,
              "pack_level_gaps": PACK_LEVEL_GAPS,
              "cases": [map_case(c, as_of) for c in pack["cases"]]}
    _write(HERE / "mapping_report.json", report)
    print(f"mapped {len(report['cases'])} case(s) into {OUT}")


if __name__ == "__main__":
    main()
