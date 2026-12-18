"""Format readers: turn a file into raw tables or text documents with exact locations.

Readers never coerce identifiers: CSV/TSV values stay strings (leading zeros
survive), and XLSX text cells are read as text. Numbers, dates and blanks are
represented faithfully so later normalization can decide what to do and record
the original value.

Extension points: add a reader for PDF/DOCX/SQL results/REST payloads by
returning the same :class:`RawTable` / :class:`RawDocument` structures and
registering it in :data:`READERS`.
"""

from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Union


class ReaderError(Exception):
    """The file could not be read as its declared format."""


@dataclass
class RawRow:
    number: int  # 1-based row (sheet row or file line) or list index for JSON
    values: dict[str, Any]
    location: str  # "row" (sheet/CSV row) or JSON path
    blank: bool = False


@dataclass
class RawTable:
    name: str  # worksheet name, file stem, or JSON key
    headers: list[str]
    rows: list[RawRow]
    location_kind: str  # "sheet_row" | "json_path"
    warnings: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    numeric_columns: dict[str, int] = field(default_factory=dict)  # header -> count of numeric cells


@dataclass
class RawDocument:
    name: str
    chunks: list[tuple[Optional[str], str, int, int]]  # (heading, text, line_start, line_end)
    warnings: list[str] = field(default_factory=list)


ReadResult = Union[list[RawTable], RawDocument]


def _cell_value(value: Any) -> Any:
    if isinstance(value, _dt.datetime):
        if value.time() == _dt.time(0, 0):
            return value.date().isoformat()
        return value.isoformat()
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return int(value)
    if isinstance(value, str):
        return value
    return value


def _dedupe_headers(raw: list[Any], warnings: list[str], where: str) -> list[str]:
    headers: list[str] = []
    seen: dict[str, int] = {}
    for idx, h in enumerate(raw, start=1):
        name = str(h).strip() if h is not None and str(h).strip() else ""
        if not name:
            name = f"column_{idx}"
            warnings.append(f"{where}: blank header in column {idx}; named '{name}'")
        if name in seen:
            seen[name] += 1
            new = f"{name}__{seen[name]}"
            warnings.append(f"{where}: duplicate header '{name}' in column {idx}; renamed '{new}'")
            name = new
        else:
            seen[name] = 1
        headers.append(name)
    return headers


def read_xlsx(path: Path) -> list[RawTable]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise ReaderError("openpyxl is required to read .xlsx files") from exc
    try:
        wb = load_workbook(path, data_only=True, read_only=False)
        wb_formulas = load_workbook(path, data_only=False, read_only=False)
    except Exception as exc:  # malformed zip / not a workbook
        raise ReaderError(f"cannot open workbook: {type(exc).__name__}: {exc}") from exc

    tables: list[RawTable] = []
    for chart in getattr(wb, "chartsheets", []):
        tables.append(
            RawTable(
                name=chart.title,
                headers=[],
                rows=[],
                location_kind="sheet_row",
                unsupported=[f"sheet '{chart.title}' is a chart sheet (no tabular data)"],
            )
        )
    for ws in wb.worksheets:
        warnings: list[str] = []
        unsupported: list[str] = []
        where = f"sheet '{ws.title}'"
        if ws.merged_cells.ranges:
            unsupported.append(
                f"{where} has merged cells ({', '.join(str(r) for r in list(ws.merged_cells.ranges)[:5])}); "
                "only the top-left value of each merged range is read"
            )
        fws = wb_formulas[ws.title]
        uncached = 0
        for row in fws.iter_rows():
            for cell in row:
                if cell.data_type == "f" and ws[cell.coordinate].value is None:
                    uncached += 1
        if uncached:
            unsupported.append(
                f"{where} has {uncached} formula cell(s) without cached values; those values are blank"
            )

        rows_iter = list(ws.iter_rows(values_only=True))
        header_idx = None
        for i, row in enumerate(rows_iter[:10]):
            if any(v is not None and str(v).strip() for v in row):
                header_idx = i
                break
        if header_idx is None:
            tables.append(
                RawTable(name=ws.title, headers=[], rows=[], location_kind="sheet_row",
                         warnings=[f"{where} is empty"], unsupported=unsupported)
            )
            continue
        if header_idx > 0:
            warnings.append(f"{where}: header found on row {header_idx + 1} (rows above are blank)")
        headers = _dedupe_headers(list(rows_iter[header_idx]), warnings, where)
        numeric_columns: dict[str, int] = {}
        out_rows: list[RawRow] = []
        for i, row in enumerate(rows_iter[header_idx + 1:], start=header_idx + 2):
            values: dict[str, Any] = {}
            for h, v in zip(headers, row):
                cv = _cell_value(v)
                if isinstance(cv, str) and not cv.strip():
                    cv = None
                if isinstance(cv, (int, float)) and not isinstance(cv, bool):
                    numeric_columns[h] = numeric_columns.get(h, 0) + 1
                values[h] = cv
            extra = row[len(headers):]
            if any(v is not None for v in extra):
                warnings.append(f"{where} row {i}: values beyond the last header column were ignored")
            blank = all(v is None for v in values.values())
            out_rows.append(RawRow(number=i, values=values, location="row", blank=blank))
        tables.append(
            RawTable(
                name=ws.title,
                headers=headers,
                rows=out_rows,
                location_kind="sheet_row",
                warnings=warnings,
                unsupported=unsupported,
                numeric_columns=numeric_columns,
            )
        )
    return tables


def _decode_text(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ReaderError(f"file is not valid UTF-8 text: {exc}") from exc


def read_delimited(path: Path, delimiter: str) -> list[RawTable]:
    text = _decode_text(path)
    warnings: list[str] = []
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    rows: list[RawRow] = []
    headers: list[str] = []
    try:
        line_of_header = None
        for record in reader:
            line = reader.line_num
            if line_of_header is None:
                if not any(c.strip() for c in record):
                    continue
                if record and record[0].startswith("#"):
                    # leading comment lines (e.g. synthetic-data banner) are skipped
                    continue
                headers = _dedupe_headers(record, warnings, path.name)
                line_of_header = line
                continue
            if len(record) > len(headers) and any(c.strip() for c in record[len(headers):]):
                warnings.append(f"{path.name} line {line}: {len(record)} fields but {len(headers)} headers; extra values ignored")
            values = {}
            for i, h in enumerate(headers):
                v = record[i] if i < len(record) else None
                values[h] = v if v is not None and v.strip() != "" else None
            blank = all(v is None for v in values.values())
            rows.append(RawRow(number=line, values=values, location="row", blank=blank))
    except csv.Error as exc:
        raise ReaderError(f"malformed delimited file near line {reader.line_num}: {exc}") from exc
    if not headers:
        raise ReaderError("no header row found")
    return [RawTable(name=path.stem, headers=headers, rows=rows, location_kind="sheet_row", warnings=warnings)]


def read_json(path: Path) -> list[RawTable]:
    try:
        data = json.loads(_decode_text(path))
    except json.JSONDecodeError as exc:
        raise ReaderError(f"invalid JSON: {exc}") from exc

    def table_from_list(name: str, items: list[Any], base: str) -> RawTable:
        warnings: list[str] = []
        headers: list[str] = []
        rows: list[RawRow] = []
        for i, item in enumerate(items):
            loc = f"{base}[{i}]"
            if not isinstance(item, dict):
                warnings.append(f"{loc} is not an object; skipped")
                continue
            for k in item:
                if k not in headers:
                    headers.append(k)
            values = {k: (None if v == "" else v) for k, v in item.items()}
            rows.append(RawRow(number=i, values=values, location=loc, blank=not any(v is not None for v in values.values())))
        return RawTable(name=name, headers=headers, rows=rows, location_kind="json_path", warnings=warnings)

    if isinstance(data, list):
        return [table_from_list(path.stem, data, "$")]
    if isinstance(data, dict):
        tables = []
        skipped = []
        for key, value in data.items():
            if isinstance(value, list):
                tables.append(table_from_list(key, value, f"$.{key}"))
            else:
                skipped.append(key)
        if not tables:
            raise ReaderError("JSON object contains no list of records")
        if skipped:
            tables[0].warnings.append(f"top-level keys without record lists were not imported: {skipped}")
        return tables
    raise ReaderError("JSON root must be a list of objects or an object of lists")


_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def read_text(path: Path, markdown: bool) -> RawDocument:
    text = _decode_text(path)
    lines = text.splitlines()
    chunks: list[tuple[Optional[str], str, int, int]] = []
    heading: Optional[str] = None
    buf: list[str] = []
    start = 1

    def flush(end: int) -> None:
        body = "\n".join(buf).strip()
        if body:
            chunks.append((heading, body, start, end))

    for i, line in enumerate(lines, start=1):
        m = _MD_HEADING.match(line) if markdown else None
        if m:
            flush(i - 1)
            heading = m.group(2).strip()
            buf = []
            start = i + 1
            continue
        if not line.strip():
            if buf and not markdown:
                flush(i - 1)
                buf = []
            if not buf:
                start = i + 1
            continue
        buf.append(line)
    flush(len(lines))
    return RawDocument(name=path.stem, chunks=chunks)


READERS: dict[str, Callable[[Path], ReadResult]] = {
    ".xlsx": read_xlsx,
    ".csv": lambda p: read_delimited(p, ","),
    ".tsv": lambda p: read_delimited(p, "\t"),
    ".json": read_json,
    ".txt": lambda p: read_text(p, markdown=False),
    ".md": lambda p: read_text(p, markdown=True),
}


def read_file(path: Path) -> ReadResult:
    reader = READERS.get(path.suffix.lower())
    if reader is None:
        raise ReaderError(f"no reader for {path.suffix}")
    return reader(path)
