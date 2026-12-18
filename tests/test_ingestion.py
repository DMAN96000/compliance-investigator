import json

import openpyxl
import pytest

from compliance_investigator.ingestion.mapping import MappingConfig, build_mapping
from compliance_investigator.ingestion.normalize import parse_number


def write_csv(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def test_xlsx_multiple_worksheets_with_provenance(fresh_ws, synthetic_dir):
    r = fresh_ws.ingest(synthetic_dir / "fictional_compliance_workbook.xlsx", dataset="wb")
    assert r.status == "IMPORTED"
    by_table = {t.table: t for t in r.tables}
    assert by_table["Rules"].record_type == "rule" and by_table["Rules"].imported == 110
    assert by_table["Rules"].blank_rows == 1
    assert by_table["Calculations"].imported == 30 and by_table["Filters"].imported == 22
    assert by_table["About"].record_type is None and by_table["Portfolios"].record_type is None
    rule = fresh_ws.store.get_records("rule", "RULE_01025")[0]
    assert rule.source.sheet == "Rules" and rule.source.row == 26
    assert rule.source.source_file == "fictional_compliance_workbook.xlsx"
    # unmapped sheets keep their original rows addressable by source reference
    ver = fresh_ws.store.get_dataset("wb")["content_hash"][:12]
    assert rule.source.ref_id == f"ds:wb@{ver}/Rules!R26"
    assert fresh_ws.store.get_source_row(f"ds:wb@{ver}/Portfolios!R2") is not None


def test_csv_ingestion_keeps_values_as_text(fresh_ws, synthetic_dir):
    r = fresh_ws.ingest(synthetic_dir / "test_results.csv", dataset="tests")
    assert r.status == "IMPORTED" and r.records_imported == 41
    t = fresh_ws.store.get_records("test_result", "TEST_0101")[0]
    assert t.rule_id == "RULE_01025" and t.scenario_inputs


def test_json_ingestion_with_json_paths(fresh_ws, synthetic_dir):
    r = fresh_ws.ingest(synthetic_dir / "rule_notes.json", dataset="notes")
    assert r.records_imported == 163
    note = fresh_ws.store.get_records("note", "NOTE_00001")[0]
    assert note.source.json_path.startswith("$.notes[")


def test_explicit_mapping_for_differently_named_columns(fresh_ws, synthetic_dir):
    no_map = fresh_ws.ingest(synthetic_dir / "legacy_rules_export.tsv", dataset="legacy_nomap", record_type="rule")
    assert no_map.records_imported == 0  # identifier column is not a known synonym: nothing guessed
    mapped = fresh_ws.ingest(synthetic_dir / "legacy_rules_export.tsv", dataset="legacy",
                             mapping=synthetic_dir / "legacy_rules_export.mapping.json", force=True)
    assert mapped.status == "IMPORTED" and mapped.records_imported == 6
    assert mapped.tables[0].mapping.mapping_origin["rule_id"] == "explicit"


def test_mapping_suggestions_are_not_applied():
    expl = build_mapping(["Rule ID", "Rule Nmae", "Treshold"], "rule")
    assert expl.mapped == {"rule_id": "Rule ID"}
    assert expl.suggestions  # fuzzy matches are reported for review ...
    assert "threshold" not in expl.mapped  # ... but never applied


def test_ambiguous_columns_require_review():
    expl = build_mapping(["rule_id", "limit", "threshold"], "rule")
    assert "threshold" not in expl.mapped
    assert any("threshold" in m for m in expl.review_required)


def test_missing_required_column_rejects_table(fresh_ws, tmp_path):
    p = write_csv(tmp_path / "rules.csv", "name,description\nA,B\n")
    r = fresh_ws.ingest(p, record_type="rule")
    assert r.records_imported == 0
    assert any("required" in w for w in r.tables[0].warnings)


def test_invalid_values_flagged_and_unidentifiable_rows_rejected(fresh_ws, tmp_path):
    p = write_csv(tmp_path / "rules.csv",
                  "rule_id,name,threshold,threshold_unit\nRULE_9,ok,5,PERCENT\nRULE_10,bad,5%,PERCENT\n,missing id,1,PERCENT\n")
    r = fresh_ws.ingest(p, record_type="rule")
    table = r.tables[0]
    # a row without an identifier cannot be a record: rejected with its location and reason
    assert [(x.location, "rule_id" in x.reason) for x in table.rejected] == [("rules!R4", True)]
    # an invalid value is not guessed: left empty, flagged, and the original text preserved
    assert any(w.startswith("rules!R3: threshold") for w in table.warnings)
    bad = fresh_ws.store.get_records("rule", "RULE_10")[0]
    assert bad.threshold is None and bad.original_values["threshold"] == "5%"
    assert fresh_ws.store.get_records("rule", "RULE_9")[0].threshold == 5.0


def test_parse_number_rejects_percent_strings():
    assert parse_number("5%")[0] is None
    assert parse_number("1,000.5")[0] == 1000.5


def test_duplicate_identifiers_reported_within_and_across_datasets(fresh_ws, tmp_path, synthetic_dir):
    p = write_csv(tmp_path / "dups.csv", "rule_id,name\nRULE_01001,first\nRULE_01001,second\n")
    r = fresh_ws.ingest(p, record_type="rule", dataset="dups")
    assert r.tables[0].duplicate_identifiers == {"RULE_01001": ["dups!R2", "dups!R3"]}
    r2 = fresh_ws.ingest(synthetic_dir / "fictional_compliance_workbook.xlsx", dataset="wb")
    assert r2.cross_dataset_duplicates["rule:RULE_01001"] == ["dups"]
    got = fresh_ws.retrieval.get_rule("RULE_01001")
    assert len(got["occurrences"]) == 3 and "name" in got["conflicting_fields"]


def test_leading_zero_identifiers_preserved(fresh_ws, tmp_path):
    p = write_csv(tmp_path / "rules.csv", "rule_id,name,portfolios\n000123,Zero lead,00042;00043\n")
    fresh_ws.ingest(p, record_type="rule")
    rule = fresh_ws.store.get_records("rule", "000123")[0]
    assert rule.portfolios == ["00042", "00043"]


def test_xlsx_numeric_identifier_warning(fresh_ws, tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rules"
    ws.append(["rule_id", "name"])
    ws.append([123, "numeric id"])
    p = tmp_path / "num.xlsx"
    wb.save(p)
    r = fresh_ws.ingest(p)
    assert any("numeric" in w for w in r.tables[0].warnings)
    assert fresh_ws.store.get_records("rule", "123")


@pytest.mark.parametrize("name,content", [
    ("broken.xlsx", b"PK\x03\x04 not really a zip"),
    ("broken.json", b"{not json"),
    ("binary.csv", b"rule_id\x00\x01\x02"),
    ("bad.csv", b'rule_id,name\n"unterminated,quote\n'),
])
def test_malformed_files_fail_safely(fresh_ws, tmp_path, name, content):
    p = tmp_path / name
    p.write_bytes(content)
    r = fresh_ws.ingest(p, record_type="rule")
    assert r.status == "FAILED" and r.errors
    assert fresh_ws.store.list_datasets() == []


def test_failed_file_does_not_affect_other_datasets(fresh_ws, synthetic_dir, tmp_path):
    fresh_ws.ingest(synthetic_dir / "test_results.csv", dataset="tests")
    bad = tmp_path / "x.json"
    bad.write_text("[1, 2", encoding="utf-8")
    assert fresh_ws.ingest(bad).status == "FAILED"
    assert fresh_ws.store.count_records("test_result") == 41


def test_text_documents_chunked_with_line_ranges(fresh_ws, synthetic_dir):
    r = fresh_ws.ingest(synthetic_dir / "methodology.md", dataset="methodology")
    assert r.status == "IMPORTED"
    chunk = next(fresh_ws.store.iter_records("document_chunk"))
    assert chunk.source.line_start and chunk.source.line_end >= chunk.source.line_start


def test_ingestion_report_renders(fresh_ws, synthetic_dir):
    r = fresh_ws.ingest(synthetic_dir / "fictional_compliance_workbook.xlsx", dataset="wb")
    text = r.render()
    assert "IMPORTED" in text and "Rules" in text and "UNMAPPED" in text


def test_mapping_config_roundtrip(synthetic_dir):
    cfg = MappingConfig.load(synthetic_dir / "legacy_rules_export.mapping.json")
    assert cfg.for_table("legacy_rules_export").record_type == "rule"
    json.dumps(cfg.model_dump())
