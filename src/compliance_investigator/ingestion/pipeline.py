"""Ingestion pipeline: validate -> preserve original -> read -> map -> normalize -> store.

* Each file becomes one dataset, written in a single transaction. If anything
  fails, that dataset is rolled back and other datasets are untouched.
* The content hash identifies a dataset's content: re-ingesting identical
  content under the same name is a no-op; changed content replaces the dataset's
  previous records (refresh); identical content under a different name is
  skipped and reported instead of being duplicated.
* Originals are copied byte-for-byte to ``originals/`` and never modified.
"""

from __future__ import annotations

import csv
import datetime as _dt
import io
import json
from pathlib import Path
from typing import Any, Callable, Optional

from pydantic import BaseModel, Field

from ..expressions.dependencies import rebuild_relationships
from ..models.records import VERSION_CHARS, DocumentChunk, SourceRef
from ..storage.database import Store
from ..storage.files import (
    StorageLayout,
    UnsupportedFileError,
    safe_component,
    safe_join,
    sha256_file,
    slug,
    validate_input_file,
    write_new_file,
)
from .mapping import MappingConfig, MappingExplanation, build_mapping, detect_record_type
from .normalize import normalize_row
from .readers import RawDocument, RawTable, ReaderError, read_file, read_xlsx


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


class RejectedRow(BaseModel):
    location: str
    reason: str


class TableReport(BaseModel):
    table: str
    record_type: Optional[str]
    record_type_reason: str
    rows_read: int = 0
    blank_rows: int = 0
    imported: int = 0
    rejected: list[RejectedRow] = Field(default_factory=list)
    mapping: Optional[MappingExplanation] = None
    warnings: list[str] = Field(default_factory=list)
    duplicate_identifiers: dict[str, list[str]] = Field(default_factory=dict)
    unsupported_structures: list[str] = Field(default_factory=list)


class IngestionReport(BaseModel):
    dataset_id: str
    source_file: str
    status: str  # IMPORTED | REFRESHED | UNCHANGED | SKIPPED_DUPLICATE_CONTENT | FAILED
    content_hash: Optional[str] = None
    ingested_at: str
    tables: list[TableReport] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    cross_dataset_duplicates: dict[str, list[str]] = Field(default_factory=dict)

    @property
    def records_imported(self) -> int:
        return sum(t.imported for t in self.tables)

    @property
    def records_rejected(self) -> int:
        return sum(len(t.rejected) for t in self.tables)

    def render(self) -> str:
        lines = [f"Dataset {self.dataset_id} <- {self.source_file}: {self.status}"]
        if self.status in ("UNCHANGED", "SKIPPED_DUPLICATE_CONTENT", "FAILED"):
            lines += [f"  ! {w}" for w in self.warnings + self.errors]
            return "\n".join(lines)
        lines.append(f"  records imported: {self.records_imported}, rejected: {self.records_rejected}")
        for t in self.tables:
            lines.append(
                f"  - table '{t.table}' as {t.record_type or 'UNMAPPED'}: read {t.rows_read}, blank {t.blank_rows}, "
                f"imported {t.imported}, rejected {len(t.rejected)}"
            )
            if t.mapping:
                m = t.mapping
                if m.missing_required:
                    lines.append(f"      missing required fields: {m.missing_required}")
                if m.missing_important:
                    lines.append(f"      fields not provided by source: {m.missing_important}")
                if m.unmapped_source_columns:
                    lines.append(f"      unmapped source columns (kept as extra): {m.unmapped_source_columns}")
                for r in m.review_required:
                    lines.append(f"      REVIEW: {r}")
                for s in m.suggestions:
                    lines.append(f"      suggestion: {s}")
            if t.record_type is None:
                lines.append(f"      not imported: {t.record_type_reason}")
            for rid, locs in t.duplicate_identifiers.items():
                lines.append(f"      duplicate identifier {rid} at {locs}")
            for u in t.unsupported_structures:
                lines.append(f"      unsupported: {u}")
            for r in t.rejected[:10]:
                lines.append(f"      rejected {r.location}: {r.reason}")
            if len(t.rejected) > 10:
                lines.append(f"      ... {len(t.rejected) - 10} more rejected rows")
            for w in t.warnings[:15]:
                lines.append(f"      warning: {w}")
            if len(t.warnings) > 15:
                lines.append(f"      ... {len(t.warnings) - 15} more warnings")
        for rid, ds in self.cross_dataset_duplicates.items():
            lines.append(f"  identifier {rid} also present in dataset(s) {ds}")
        lines += [f"  ! {w}" for w in self.warnings + self.errors]
        return "\n".join(lines)


class Ingestor:
    def __init__(self, layout: StorageLayout, store: Store, clock: Callable[[], str] = utc_now):
        self.layout = layout
        self.store = store
        self.clock = clock

    def ingest_file(
        self,
        path: Path | str,
        *,
        dataset_name: Optional[str] = None,
        mapping: Optional[MappingConfig] = None,
        record_type: Optional[str] = None,
        force: bool = False,
        rebuild: bool = True,
    ) -> IngestionReport:
        path = Path(path)
        name = dataset_name or path.stem
        dataset_id = slug(name)
        now = self.clock()
        report = IngestionReport(dataset_id=dataset_id, source_file=path.name, status="FAILED", ingested_at=now)
        try:
            validate_input_file(path)
        except UnsupportedFileError as exc:
            report.errors.append(str(exc))
            return report
        content_hash = sha256_file(path)
        report.content_hash = content_hash
        mapping_key = mapping.model_dump() if mapping else {"record_type": record_type}

        existing = self.store.get_dataset(dataset_id)
        if existing and not force and existing["content_hash"] == content_hash and json.loads(existing["mapping_json"] or "null") == json.loads(json.dumps(mapping_key, sort_keys=True, default=str)):
            report.status = "UNCHANGED"
            report.warnings.append("identical content and mapping already ingested; nothing changed")
            return report
        same_content = [d for d in self.store.find_dataset_by_hash(content_hash) if d["dataset_id"] != dataset_id]
        if same_content and not force:
            report.status = "SKIPPED_DUPLICATE_CONTENT"
            report.warnings.append(
                f"identical content already ingested as dataset {same_content[0]['dataset_id']}; use force to import again"
            )
            return report

        try:
            original = self.layout.store_original(path, content_hash)
            result = read_file(path)
        except (ReaderError, OSError) as exc:
            report.errors.append(f"read failed: {exc}")
            return report

        records: list[Any] = []
        source_rows: list[tuple[SourceRef, dict[str, Any]]] = []
        version = content_hash[:VERSION_CHARS]
        if isinstance(result, RawDocument):
            tr = TableReport(table=result.name, record_type="document_chunk", record_type_reason="text document")
            for idx, (heading, text, ls, le) in enumerate(result.chunks):
                ref = SourceRef(dataset_id=dataset_id, source_file=path.name, location_kind="line_range",
                                line_start=ls, line_end=le, ingested_at=now, dataset_version=version)
                records.append(DocumentChunk(source=ref, document_id=dataset_id, chunk_index=idx, heading=heading, text=text))
                source_rows.append((ref, {"heading": heading, "text": text}))
            tr.rows_read = tr.imported = len(result.chunks)
            tr.warnings = result.warnings
            report.tables.append(tr)
        else:
            for table in result:
                tr = self._map_table(table, dataset_id, path.name, now, mapping, record_type, records, source_rows, version)
                report.tables.append(tr)

        # cross-dataset duplicate identifiers (reported, not merged)
        for rec in records:
            if rec.record_type in ("document_chunk", "reference_entry", "dictionary_term"):
                continue
            others = sorted({r.source.dataset_id for r in self.store.get_records(rec.record_type, rec.record_id)} - {dataset_id})
            if others:
                report.cross_dataset_duplicates[f"{rec.record_type}:{rec.record_id}"] = others

        status = "REFRESHED" if existing else "IMPORTED"
        report.status = status
        try:
            with self.store.transaction() as conn:
                self.store.replace_dataset(
                    conn, dataset_id=dataset_id, name=name, source_file=path.name, original_path=str(original),
                    content_hash=content_hash, mapping=mapping_key, ingested_at=now, status=status,
                    report=report.model_dump(),
                )
                for ref, original_values in source_rows:
                    self.store.insert_source_row(conn, ref, original_values)
                for rec in records:
                    self.store.insert_record(conn, rec)
        except Exception as exc:  # rolled back; other datasets untouched
            report.status = "FAILED"
            report.errors.append(f"storage failed, dataset rolled back: {type(exc).__name__}: {exc}")
            return report
        if rebuild:
            rebuild_relationships(self.store)
        return report

    def _map_table(
        self, table: RawTable, dataset_id: str, filename: str, now: str,
        mapping: Optional[MappingConfig], record_type: Optional[str],
        records: list[Any], source_rows: list[tuple[SourceRef, dict[str, Any]]], version: Optional[str] = None,
    ) -> TableReport:
        explicit = mapping.for_table(table.name) if mapping else None
        if explicit:
            rtype, reason = explicit.record_type, "explicit mapping configuration"
        elif record_type:
            rtype, reason = record_type, "record type given by caller"
        else:
            rtype, reason = detect_record_type(table.name, table.headers)
        tr = TableReport(table=table.name, record_type=rtype, record_type_reason=reason,
                         warnings=list(table.warnings), unsupported_structures=list(table.unsupported))
        tr.rows_read = len(table.rows)
        tr.blank_rows = sum(1 for r in table.rows if r.blank)
        if rtype is None or not table.headers:
            # Not imported as records, but original rows stay retrievable by source reference.
            for row in table.rows:
                if row.blank:
                    continue
                source_rows.append((self._ref(table, row, dataset_id, filename, now, version)[0], row.values))
            return tr
        expl = build_mapping(table.headers, rtype, explicit.fields if explicit else None)
        tr.mapping = expl
        if expl.missing_required:
            tr.warnings.append(f"cannot import table: required field(s) {expl.missing_required} not mapped")
            tr.rejected = [RejectedRow(location=f"{table.name}", reason="required fields not mapped")]
            return tr
        for col, count in table.numeric_columns.items():
            if col in {expl.mapped.get(f) for f in ("rule_id", "note_id", "definition_id", "filter_id", "test_id")}:
                tr.warnings.append(f"identifier column '{col}' contains {count} numeric cell(s); leading zeros may already be lost in the workbook")
        seen: dict[str, list[str]] = {}
        for row in table.rows:
            if row.blank:
                continue
            ref, loc = self._ref(table, row, dataset_id, filename, now, version)
            rec, warns, rejection = normalize_row(rtype, expl.mapped, row.values, ref)
            tr.warnings.extend(f"{loc}: {w}" for w in warns)
            if rec is None:
                tr.rejected.append(RejectedRow(location=loc, reason=rejection or "invalid"))
                continue
            seen.setdefault(rec.record_id, []).append(loc)
            records.append(rec)
            source_rows.append((ref, row.values))
            tr.imported += 1
        tr.duplicate_identifiers = {k: v for k, v in seen.items() if len(v) > 1 and rtype not in ("dictionary_term",)}
        return tr

    @staticmethod
    def _ref(table: RawTable, row: Any, dataset_id: str, filename: str, now: str,
             version: Optional[str] = None) -> tuple[SourceRef, str]:
        if table.location_kind == "json_path":
            ref = SourceRef(dataset_id=dataset_id, source_file=filename, location_kind="json_path",
                            json_path=row.location, ingested_at=now, dataset_version=version)
            return ref, row.location
        ref = SourceRef(dataset_id=dataset_id, source_file=filename, location_kind="sheet_row",
                        sheet=table.name, row=row.number, ingested_at=now, dataset_version=version)
        return ref, f"{table.name}!R{row.number}"


# ----------------------------------------------------------- XLSX conversion
class ConversionReport(BaseModel):
    source_file: str
    output_dir: str
    files: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def convert_workbook_to_csv(
    layout: StorageLayout, workbook: Path, *, replace: bool = False, clock: Callable[[], str] = utc_now
) -> ConversionReport:
    """Write one CSV per worksheet under ``converted/<workbook-stem>-<hash>/``.

    Each CSV gets ``_source_sheet`` and ``_source_row`` columns so provenance
    survives conversion for document-search systems that cannot read XLSX.
    The original workbook is not modified. Existing outputs are never
    overwritten unless ``replace`` is set, and then only files listed in this
    directory's own conversion manifest (i.e. files this tool generated).
    """
    validate_input_file(workbook)
    if workbook.suffix.lower() != ".xlsx":
        raise UnsupportedFileError("conversion accepts .xlsx workbooks only")
    content_hash = sha256_file(workbook)
    out_dir = safe_join(layout.dir("converted"), f"{safe_component(workbook.stem)}-{content_hash[:12]}")
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "conversion_manifest.json"
    generated: set[str] = set()
    if manifest_path.exists():
        generated = {f["file"] for f in json.loads(manifest_path.read_text(encoding="utf-8")).get("files", [])}
    report = ConversionReport(source_file=workbook.name, output_dir=str(out_dir))
    used_names: set[str] = set()
    for table in read_xlsx(workbook):
        report.warnings.extend(table.warnings + table.unsupported)
        if not table.headers:
            continue
        base = safe_component(table.name.replace(" ", "_")) or "sheet"
        name = f"{base}.csv"
        n = 2
        while name.lower() in used_names:  # sheets whose safe names collide
            name = f"{base}-{n}.csv"
            n += 1
        used_names.add(name.lower())
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["_source_sheet", "_source_row"] + table.headers)
        for row in table.rows:
            if row.blank:
                continue
            w.writerow([table.name, row.number] + ["" if row.values.get(h) is None else row.values.get(h) for h in table.headers])
        target = out_dir / name
        allow_replace = replace and name in generated
        written = write_new_file(target, buf.getvalue(), replace=allow_replace)
        if written.name != name:
            report.warnings.append(f"{name} already existed and was not overwritten; wrote {written.name}")
        report.files.append({"sheet": table.name, "file": written.name, "rows": sum(1 for r in table.rows if not r.blank)})
    manifest = {
        "source_file": workbook.name,
        "content_hash": content_hash,
        "generated_at": clock(),
        "files": [{"file": f["file"], "sheet": f["sheet"], "rows": f["rows"]} for f in report.files]
        + [{"file": g} for g in sorted(generated - {f["file"] for f in report.files})],
    }
    write_new_file(manifest_path, json.dumps(manifest, indent=2), replace=True)
    return report
