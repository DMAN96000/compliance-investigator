import json

from compliance_investigator.investigation.engine import InvestigationEngine
from compliance_investigator.synthetic import write_dataset


def test_repeated_ingestion_is_idempotent(fresh_ws, synthetic_dir):
    path = synthetic_dir / "test_results.csv"
    assert fresh_ws.ingest(path, dataset="tests").status == "IMPORTED"
    again = fresh_ws.ingest(path, dataset="tests")
    assert again.status == "UNCHANGED"
    assert fresh_ws.store.count_records("test_result") == 41
    dup = fresh_ws.ingest(path, dataset="tests_copy")
    assert dup.status == "SKIPPED_DUPLICATE_CONTENT"
    forced = fresh_ws.ingest(path, dataset="tests", force=True)
    assert forced.status == "REFRESHED" and fresh_ws.store.count_records("test_result") == 41


def test_refresh_replaces_changed_content(fresh_ws, tmp_path):
    p = tmp_path / "rules.csv"
    p.write_text("rule_id,name\nRULE_1,a\nRULE_2,b\n")
    fresh_ws.ingest(p, record_type="rule")
    p.write_text("rule_id,name\nRULE_1,a\n")
    r = fresh_ws.ingest(p, record_type="rule")
    assert r.status == "REFRESHED" and fresh_ws.store.count_records("rule") == 1


def test_repeated_investigations_are_deterministic(loaded_ws):
    ids = iter(["INV-1", "INV-2"])
    eng = InvestigationEngine(loaded_ws.store, clock=lambda: "2026-01-01T00:00:00+00:00", id_factory=lambda _: next(ids))
    a = eng.investigate("RULE_01110").model_dump(exclude={"investigation_id"})
    b = eng.investigate("RULE_01110").model_dump(exclude={"investigation_id"})
    assert a == b


def test_investigation_history_preserved(fresh_ws, synthetic_dir):
    fresh_ws.ingest_manifest(synthetic_dir / "manifest.json")
    r1 = fresh_ws.investigate("RULE_01025")
    r2 = fresh_ws.investigate("RULE_01025")
    p1, p2 = fresh_ws.save(r1), fresh_ws.save(r2)
    assert r1.investigation_id != r2.investigation_id and p1["json"] != p2["json"]
    listed = fresh_ws.store.list_investigations("RULE_01025")
    assert {x["investigation_id"] for x in listed} == {r1.investigation_id, r2.investigation_id}
    assert fresh_ws.load(r1.investigation_id) == r1
    assert json.loads(p1["json"].read_text())["rule_id"] == "RULE_01025"


def test_investigation_with_missing_data(fresh_ws, tmp_path):
    p = tmp_path / "rules.csv"
    p.write_text("rule_id,name\nRULE_ONLY_ID,No other fields\n")
    fresh_ws.ingest(p, record_type="rule")
    r = fresh_ws.investigate("RULE_ONLY_ID")
    assert r.status.value in ("NEEDS_INFORMATION", "NO_SUPPORTED_RESOLUTION")
    assert not [c for c in r.proposed_corrections if c.recommended]


def test_empty_workspace_investigation(fresh_ws):
    r = fresh_ws.investigate("RULE_01025")
    assert r.status.value == "NEEDS_INFORMATION"


def test_synthetic_generation_is_deterministic(tmp_path):
    a = write_dataset(tmp_path / "a")
    b = write_dataset(tmp_path / "b")
    assert a == b
    for f in a["files"]:
        assert (tmp_path / "a" / f["file"]).read_bytes() == (tmp_path / "b" / f["file"]).read_bytes(), f["file"]


def test_synthetic_dataset_meets_minimums(synthetic_dir):
    m = json.loads((synthetic_dir / "manifest.json").read_text())
    counts = m["counts"]
    assert counts["rules"] >= 100 and counts["calculations"] >= 30 and counts["filters"] >= 20
    assert counts["notes"] >= 150 and counts["tests"] >= 40
    assert set(m["scenarios"]) >= set("ABCDEFGHIJKLMNO")
    assert "fictional" in m["notice"].lower() or "synthetic" in m["notice"].lower()
