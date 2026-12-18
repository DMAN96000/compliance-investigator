"""SQLite persistence for datasets, normalized records, relationships and investigations.

Design notes
------------
* One generic ``records`` table stores every normalized record as validated
  JSON plus indexed key columns (``record_type``, ``record_id``). This keeps the
  schema flexible across sources while identifier lookups stay exact and indexed.
* ``source_rows`` keeps the original row/passage values keyed by source reference
  so any evidence can be traced back to what the file actually contained. Source
  references carry the dataset's content version, and rows of earlier versions are
  kept when a dataset is refreshed, so a saved citation keeps resolving to the row
  it cited. ``dataset_versions`` lists every imported version and its read-only
  original file.
* ``relationships`` is a plain relational edge table (no graph database).
* ``text_index`` is an FTS5 table for keyword search over descriptions, notes and
  documents.
* Each dataset is written in a single transaction: a failure while importing one
  dataset rolls back only that dataset.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

from ..models.records import RECORD_CLASSES, VERSION_CHARS, SourceRef

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    dataset_id     TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    source_file    TEXT NOT NULL,
    original_path  TEXT,
    content_hash   TEXT NOT NULL,
    mapping_json   TEXT,
    ingested_at    TEXT NOT NULL,
    status         TEXT NOT NULL,
    report_json    TEXT
);
CREATE TABLE IF NOT EXISTS dataset_versions (
    dataset_id     TEXT NOT NULL,
    version        TEXT NOT NULL,
    content_hash   TEXT NOT NULL,
    source_file    TEXT NOT NULL,
    original_path  TEXT,
    ingested_at    TEXT NOT NULL,
    PRIMARY KEY (dataset_id, version)
);
CREATE TABLE IF NOT EXISTS records (
    pk          INTEGER PRIMARY KEY AUTOINCREMENT,
    record_type TEXT NOT NULL,
    record_id   TEXT NOT NULL,
    dataset_id  TEXT NOT NULL REFERENCES datasets(dataset_id),
    source_ref  TEXT NOT NULL,
    data        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_records_type_id ON records(record_type, record_id);
CREATE INDEX IF NOT EXISTS ix_records_dataset ON records(dataset_id);
CREATE TABLE IF NOT EXISTS source_rows (
    source_ref  TEXT PRIMARY KEY,
    dataset_id  TEXT NOT NULL,
    location    TEXT NOT NULL,
    original    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_source_rows_dataset ON source_rows(dataset_id);
CREATE TABLE IF NOT EXISTS relationships (
    pk          INTEGER PRIMARY KEY AUTOINCREMENT,
    from_type   TEXT NOT NULL,
    from_id     TEXT NOT NULL,
    to_kind     TEXT NOT NULL,
    to_id       TEXT NOT NULL,
    kind        TEXT NOT NULL,
    field       TEXT,
    source_ref  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rel_from ON relationships(from_type, from_id);
CREATE INDEX IF NOT EXISTS ix_rel_to ON relationships(to_id);
CREATE VIRTUAL TABLE IF NOT EXISTS text_index USING fts5(
    record_type UNINDEXED, record_id UNINDEXED, field UNINDEXED, source_ref UNINDEXED, text,
    tokenize = 'unicode61'
);
CREATE TABLE IF NOT EXISTS investigations (
    investigation_id TEXT PRIMARY KEY,
    rule_id          TEXT NOT NULL,
    status           TEXT NOT NULL,
    mode             TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    result_json      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_inv_rule ON investigations(rule_id);
"""

# Text fields indexed for keyword search, per record type.
TEXT_FIELDS = {
    "rule": ("name", "description"),
    "note": ("text",),
    "calculation": ("name", "description"),
    "filter": ("name", "description"),
    "test_result": ("scenario", "expected_result", "actual_result"),
    "document_chunk": ("heading", "text"),
}


class Store:
    """Thin repository over a SQLite database file."""

    def __init__(self, db_path: Path | str):
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            self.conn.execute("BEGIN")
            yield self.conn
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------ datasets
    def get_dataset(self, dataset_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM datasets WHERE dataset_id = ?", (dataset_id,)).fetchone()
        return dict(row) if row else None

    def get_dataset_version(self, dataset_id: str, version: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM dataset_versions WHERE dataset_id = ? AND version = ?",
                                (dataset_id, version)).fetchone()
        return dict(row) if row else None

    def find_dataset_by_hash(self, content_hash: str) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM datasets WHERE content_hash = ?", (content_hash,)).fetchall()
        return [dict(r) for r in rows]

    def list_datasets(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """SELECT d.*, (SELECT COUNT(*) FROM records r WHERE r.dataset_id = d.dataset_id) AS record_count
               FROM datasets d ORDER BY d.ingested_at, d.dataset_id"""
        ).fetchall()
        return [dict(r) for r in rows]

    def replace_dataset(
        self,
        conn: sqlite3.Connection,
        *,
        dataset_id: str,
        name: str,
        source_file: str,
        original_path: str,
        content_hash: str,
        mapping: Any,
        ingested_at: str,
        status: str,
        report: Any,
    ) -> None:
        """Replace the current content of ``dataset_id`` (within ``conn``'s transaction).

        Records and search entries of the previous version are removed; its source rows are kept,
        under their own versioned references, so earlier citations still resolve to what they cited.
        """
        self._delete_dataset_rows(conn, dataset_id)
        conn.execute(
            """INSERT OR IGNORE INTO dataset_versions (dataset_id, version, content_hash, source_file, original_path,
                   ingested_at) VALUES (?, ?, ?, ?, ?, ?)""",
            (dataset_id, content_hash[:VERSION_CHARS], content_hash, source_file, original_path, ingested_at),
        )
        conn.execute(
            """INSERT INTO datasets (dataset_id, name, source_file, original_path, content_hash,
                   mapping_json, ingested_at, status, report_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                dataset_id,
                name,
                source_file,
                original_path,
                content_hash,
                json.dumps(mapping, sort_keys=True, default=str),
                ingested_at,
                status,
                json.dumps(report, default=str),
            ),
        )

    def _delete_dataset_rows(self, conn: sqlite3.Connection, dataset_id: str) -> None:
        refs = [r[0] for r in conn.execute("SELECT source_ref FROM records WHERE dataset_id = ?", (dataset_id,))]
        conn.execute("DELETE FROM records WHERE dataset_id = ?", (dataset_id,))
        # Source rows are versioned by content and kept: see replace_dataset.
        for ref in refs:
            conn.execute("DELETE FROM text_index WHERE source_ref = ?", (ref,))
        conn.execute("DELETE FROM datasets WHERE dataset_id = ?", (dataset_id,))

    def update_dataset_report(self, dataset_id: str, report: Any) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE datasets SET report_json = ? WHERE dataset_id = ?",
                (json.dumps(report, default=str), dataset_id),
            )

    # ------------------------------------------------------------------- records
    def insert_record(self, conn: sqlite3.Connection, record: Any) -> None:
        ref: SourceRef = record.source
        conn.execute(
            "INSERT INTO records (record_type, record_id, dataset_id, source_ref, data) VALUES (?, ?, ?, ?, ?)",
            (record.record_type, record.record_id, ref.dataset_id, ref.ref_id, record.model_dump_json()),
        )
        for field in TEXT_FIELDS.get(record.record_type, ()):
            value = getattr(record, field, None)
            if value:
                conn.execute(
                    "INSERT INTO text_index (record_type, record_id, field, source_ref, text) VALUES (?, ?, ?, ?, ?)",
                    (record.record_type, record.record_id, field, ref.ref_id, str(value)),
                )

    def insert_source_row(self, conn: sqlite3.Connection, ref: SourceRef, original: dict[str, Any]) -> None:
        conn.execute(
            "INSERT OR REPLACE INTO source_rows (source_ref, dataset_id, location, original) VALUES (?, ?, ?, ?)",
            (ref.ref_id, ref.dataset_id, ref.model_dump_json(), json.dumps(original, default=str)),
        )

    def _load(self, row: sqlite3.Row) -> Any:
        cls = RECORD_CLASSES[row["record_type"]]
        return cls.model_validate_json(row["data"])

    def get_records(self, record_type: str, record_id: str) -> list[Any]:
        """Exact identifier lookup. Returns every occurrence (duplicates included), in ingestion order."""
        rows = self.conn.execute(
            "SELECT * FROM records WHERE record_type = ? AND record_id = ? ORDER BY pk",
            (record_type, record_id),
        ).fetchall()
        return [self._load(r) for r in rows]

    def iter_records(self, record_type: str) -> Iterator[Any]:
        for row in self.conn.execute("SELECT * FROM records WHERE record_type = ? ORDER BY pk", (record_type,)):
            yield self._load(row)

    def count_records(self, record_type: Optional[str] = None) -> int:
        if record_type is None:
            return self.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        return self.conn.execute("SELECT COUNT(*) FROM records WHERE record_type = ?", (record_type,)).fetchone()[0]

    def records_where_json(self, record_type: str, json_field: str, value: str, limit: int) -> list[Any]:
        if not json_field.isidentifier():
            raise ValueError(f"invalid field name: {json_field!r}")
        rows = self.conn.execute(
            f"SELECT * FROM records WHERE record_type = ? AND json_extract(data, '$.{json_field}') = ? ORDER BY pk LIMIT ?",
            (record_type, value, limit),
        ).fetchall()
        return [self._load(r) for r in rows]

    def get_source_row(self, source_ref: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM source_rows WHERE source_ref = ?", (source_ref,)).fetchone()
        if not row:
            return None
        return {
            "source_ref": row["source_ref"],
            "location": json.loads(row["location"]),
            "original": json.loads(row["original"]),
        }

    # ------------------------------------------------------------- relationships
    def replace_relationships(self, edges: Iterable[tuple[str, str, str, str, str, Optional[str], str]]) -> int:
        with self.transaction() as conn:
            conn.execute("DELETE FROM relationships")
            n = 0
            for edge in edges:
                conn.execute(
                    """INSERT INTO relationships (from_type, from_id, to_kind, to_id, kind, field, source_ref)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    edge,
                )
                n += 1
        return n

    def relationships_from(self, from_type: str, from_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM relationships WHERE from_type = ? AND from_id = ? ORDER BY pk", (from_type, from_id)
        ).fetchall()
        return [dict(r) for r in rows]

    def relationships_to(self, to_id: str, kinds: Optional[Iterable[str]] = None) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM relationships WHERE to_id = ? ORDER BY pk", (to_id,)).fetchall()
        out = [dict(r) for r in rows]
        if kinds is not None:
            allowed = set(kinds)
            out = [r for r in out if r["kind"] in allowed]
        return out

    # -------------------------------------------------------------------- search
    def search_text(self, fts_query: str, record_types: Optional[Iterable[str]], limit: int) -> list[dict[str, Any]]:
        sql = (
            "SELECT record_type, record_id, field, source_ref, "
            "snippet(text_index, 4, '[', ']', ' ... ', 12) AS snippet, bm25(text_index) AS score "
            "FROM text_index WHERE text_index MATCH ?"
        )
        params: list[Any] = [fts_query]
        if record_types:
            types = list(record_types)
            sql += f" AND record_type IN ({','.join('?' * len(types))})"
            params.extend(types)
        sql += " ORDER BY score LIMIT ?"
        params.append(limit)
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    # ------------------------------------------------------------ investigations
    def save_investigation(self, investigation_id: str, rule_id: str, status: str, mode: str, created_at: str, result_json: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO investigations
                   (investigation_id, rule_id, status, mode, created_at, result_json) VALUES (?, ?, ?, ?, ?, ?)""",
                (investigation_id, rule_id, status, mode, created_at, result_json),
            )

    def get_investigation(self, investigation_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM investigations WHERE investigation_id = ?", (investigation_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_investigations(self, rule_id: Optional[str] = None, limit: int = 50) -> list[dict[str, Any]]:
        if rule_id:
            rows = self.conn.execute(
                "SELECT investigation_id, rule_id, status, mode, created_at FROM investigations WHERE rule_id = ? ORDER BY created_at DESC LIMIT ?",
                (rule_id, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT investigation_id, rule_id, status, mode, created_at FROM investigations ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
