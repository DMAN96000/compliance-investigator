from compliance_investigator.retrieval.service import MAX_LIMIT, fts_query


def _ver(ws, dataset):
    return ws.store.get_dataset(dataset)["content_hash"][:12]


def test_exact_rule_lookup(loaded_ws):
    got = loaded_ws.retrieval.get_rule("RULE_01025")
    assert got["found"] and got["rule"]["rule_id"] == "RULE_01025"
    assert got["source_ref"] == f"ds:fictional_workbook@{_ver(loaded_ws, 'fictional_workbook')}/Rules!R26"
    assert not loaded_ws.retrieval.get_rule("RULE_0102")["found"]  # no prefix matching
    assert not loaded_ws.retrieval.get_rule("rule_01025")["found"]  # identifiers are exact


def test_definition_lookup(loaded_ws):
    d = loaded_ws.retrieval.get_definition("CALC_GROSS_DERIV_EXPOSURE_PCT_NAV")
    assert d["found"] and d["kind"] == "calculation" and d["expression_supported"]
    assert loaded_ws.retrieval.get_definition("FILTER_DERIVATIVES")["kind"] == "filter"
    assert not loaded_ws.retrieval.get_definition("CALC_DOES_NOT_EXIST")["found"]
    assert not loaded_ws.retrieval.get_definition("RULE_01025")["found"]


def test_note_retrieval_by_exact_rule_id(loaded_ws):
    notes = loaded_ws.retrieval.get_rule_notes("RULE_01025")["notes"]
    assert {n["note_id"] for n in notes} == {"NOTE_00039", "NOTE_00040", "NOTE_00041"}
    assert all(n["rule_id"] == "RULE_01025" and n["source_ref"].startswith(f"ds:rule_notes@{_ver(loaded_ws, 'rule_notes')}/$.notes[")
               for n in notes)


def test_testing_status_separate_from_workflow_status(loaded_ws):
    r = loaded_ws.retrieval
    k = r.get_rule("RULE_01095")["rule"]
    tests = r.get_test_results("RULE_01095")
    assert k["status"] in ("ACTIVE", "TESTED", "APPROVED", "CONFIGURED")  # workflow label suggests done ...
    assert tests["testing_status"] != "TESTED_SUCCESSFULLY"  # ... but no successful test evidence exists
    assert "workflow status is not used" in tests["testing_status_basis"]


def test_cross_dataset_relationships(loaded_ws):
    edges = loaded_ws.store.relationships_to("RULE_01025")
    kinds = {(e["from_type"], e["kind"]) for e in edges}
    assert ("note", "NOTE_FOR") in kinds and ("test_result", "TESTS") in kinds
    assert any(e["source_ref"].startswith("ds:rule_notes@") for e in edges)
    assert any(e["source_ref"].startswith("ds:test_results@") for e in edges)


def test_similar_rules_explain_why_and_carry_caveat(loaded_ws):
    sim = loaded_ws.retrieval.find_similar_rules("RULE_01025", 3)
    assert len(sim["similar"]) == 3
    for s in sim["similar"]:
        assert s["why"] and "precedent" in s["caveat"] and s["testing_status"] and s["workflow_status"]
        assert s["rule_id"] != "RULE_01025"
    assert "same calculation field CALC_GROSS_DERIV_EXPOSURE_PCT_NAV" in sim["similar"][0]["why"]


def test_compare_rules(loaded_ws):
    c = loaded_ws.retrieval.compare_rules("RULE_01025", "RULE_01004")
    fields = {d["field"] for d in c["differences"]}
    assert {"threshold", "threshold_unit"} <= fields
    assert "calculation_field" in c["identical_fields"]


def test_source_record_returns_original_values(loaded_ws):
    ver = _ver(loaded_ws, "fictional_workbook")
    row = loaded_ws.retrieval.get_source_record(f"ds:fictional_workbook@{ver}/Rules!R26")
    assert row["found"]
    assert "RULE_01025" in str(row)
    assert not loaded_ws.retrieval.get_source_record(f"ds:fictional_workbook@{ver}/Rules!R9999")["found"]


def test_search_results_are_bounded_and_explained(loaded_ws):
    big = loaded_ws.retrieval.search("exposure limit portfolio", limit=10_000)
    assert len(big["results"]) <= MAX_LIMIT
    small = loaded_ws.retrieval.search_rule_descriptions("derivative absolute", limit=2)
    assert len(small["results"]) == 2
    assert all(r["why"] and r["source_ref"] for r in small["results"])
    assert small["results"][0]["record_id"] == "RULE_01025"


def test_search_query_cannot_inject_fts_syntax(loaded_ws):
    assert fts_query('NEAR(alpha beta) OR "x" * ^') == '"NEAR" OR "alpha" OR "beta" OR "x"'
    res = loaded_ws.retrieval.search('") OR 1=1 --', limit=5)
    assert "results" in res  # no sqlite error raised
    assert loaded_ws.retrieval.search("!!!")["results"] == []


def test_list_rules_bounded(loaded_ws):
    assert len(loaded_ws.retrieval.list_rules(limit=5)) == 5
    blocked = loaded_ws.retrieval.list_rules(status="BLOCKED", limit=50)
    assert blocked and all(r["status"] == "BLOCKED" for r in blocked)
