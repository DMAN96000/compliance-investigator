"""Helpers that derive small synthetic fixtures from a copy of the fictional dataset."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import openpyxl


def _read_csv(path: Path) -> tuple[list[str], list[str], list[dict[str, str]]]:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    banner = [ln for ln in lines if ln.startswith("#")]
    body = "".join(ln for ln in lines if not ln.startswith("#"))
    reader = csv.DictReader(io.StringIO(body))
    return banner, list(reader.fieldnames or []), list(reader)


def _write_csv(path: Path, banner: list[str], header: list[str], rows: list[dict[str, Any]]) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=header, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k, "") for k in header})
    path.write_text("".join(banner) + buf.getvalue(), encoding="utf-8")


def edit_test_results(data_dir: Path, changes: dict[str, dict[str, Any]], new_rows: list[dict[str, Any]] = ()) -> None:
    """``changes`` maps test_id -> {column: value}; unknown columns are appended to the header."""
    path = data_dir / "test_results.csv"
    banner, header, rows = _read_csv(path)
    for cols in list(changes.values()) + list(new_rows):
        for col in cols:
            if col not in header:
                header.append(col)
    for r in rows:
        r.update(changes.get(r["test_id"], {}))
    rows.extend(dict(r) for r in new_rows)
    _write_csv(path, banner, header, rows)


def set_rule_cell(data_dir: Path, rule_id: str, header: str, value: Any) -> None:
    path = data_dir / "fictional_compliance_workbook.xlsx"
    wb = openpyxl.load_workbook(path)
    ws = wb["Rules"]
    headers = [c.value for c in ws[1]]
    if header not in headers:
        ws.cell(row=1, column=len(headers) + 1, value=header)
        headers.append(header)
    col = headers.index(header) + 1
    for row in range(2, ws.max_row + 1):
        if ws.cell(row=row, column=1).value == rule_id:
            ws.cell(row=row, column=col, value=value)
            break
    else:
        raise KeyError(rule_id)
    wb.save(path)


def add_note(data_dir: Path, note_id: str, rule_id: str, text: str, created_at: str = "2026-06-01T10:00:00") -> None:
    path = data_dir / "rule_notes.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["notes"].append({"note_id": note_id, "rule_id": rule_id, "author": "fixture_author", "created_at": created_at,
                         "note_type": "TESTING", "note": text})
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def load(ws, data_dir: Path):
    reports = ws.ingest_manifest(data_dir / "manifest.json")
    assert all(r.status == "IMPORTED" for r in reports), [r.render() for r in reports if r.status != "IMPORTED"]
    return ws


def corrections(result, field: str):
    return [c for c in result.proposed_corrections if any(ch.field == field for ch in c.changes)]


RULE_COLUMNS = ["rule_id", "rule_name", "description", "status", "category", "rule_type", "expression", "security_filter",
                "calculation_field", "threshold", "threshold_unit", "aggregation", "grouping", "portfolios", "last_modified"]


def add_rule_dataset(data_dir: Path, file_name: str, dataset: str, rows: list[dict[str, Any]], first: bool = False) -> None:
    """Write a small rule CSV and register it in the manifest (after the workbook, or first)."""
    header = [c for c in RULE_COLUMNS if any(c in r for r in rows)]
    _write_csv(data_dir / file_name, ["# SYNTHETIC DATA - fictional test fixture\n"], header, rows)
    path = data_dir / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    entry = {"file": file_name, "format": "csv", "contents": "fixture", "ingest": {"dataset": dataset, "record_type": "rule"}}
    if first:
        manifest["files"].insert(0, entry)
    else:
        manifest["files"].append(entry)
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
