"""P1 #3: a saved citation must keep resolving to the row it cited, even after the dataset is refreshed.

The fixture refreshes the workbook with its Rules rows in reverse order, so every row position now
holds a different rule. Saved citations must still resolve to the originally imported row, or be
reported unavailable. They must never resolve to a different record."""

import openpyxl

from compliance_investigator.reporting.markdown import render_markdown
from helpers import load

RULE = "RULE_01085"
WB = "fictional_compliance_workbook.xlsx"


def reverse_rule_rows(data_dir):
    path = data_dir / WB
    wb = openpyxl.load_workbook(path)
    ws = wb["Rules"]
    rows = [[c.value for c in r] for r in ws.iter_rows(min_row=2, max_row=ws.max_row)]
    for i, values in enumerate(reversed(rows), start=2):
        for j, v in enumerate(values, start=1):
            ws.cell(row=i, column=j, value=v)
    wb.save(path)


def rule_ref(ws, rule_id=RULE):
    return ws.store.get_records("rule", rule_id)[0].source.ref_id


def refresh_reordered(ws, data_dir):
    reverse_rule_rows(data_dir)
    rep = ws.ingest(data_dir / WB, dataset="fictional_workbook")
    assert rep.status == "REFRESHED", rep.render()


def test_saved_report_citation_still_resolves_to_original_row_after_reordered_refresh(fresh_ws, data_copy):
    ws = load(fresh_ws, data_copy)
    result = ws.investigate(RULE)
    ws.save(result)
    cited = [e for e in result.evidence if e.record_id == RULE and e.source_ref]
    assert cited
    before = {e.source_ref: ws.retrieval.get_source_record(e.source_ref) for e in cited}
    assert all(b["found"] and b["original"]["Rule ID"] == RULE for b in before.values())

    refresh_reordered(ws, data_copy)
    saved = ws.load(result.investigation_id)
    for e in (e for e in saved.evidence if e.record_id == RULE and e.source_ref):
        got = ws.retrieval.get_source_record(e.source_ref)
        assert got["found"], got
        assert got["original"] == before[e.source_ref]["original"]  # the bytes that were cited, not today's row
        assert got["original"]["Rule ID"] == RULE
        assert got["is_current_version"] is False and "refreshed" in got["note"]
    # the rule's current record has a new, distinct citation that resolves to its new position
    new_ref = rule_ref(ws)
    assert new_ref not in before
    now = ws.retrieval.get_source_record(new_ref)
    assert now["original"]["Rule ID"] == RULE and now["is_current_version"] is True


def test_no_saved_citation_resolves_to_a_different_record_after_refresh(fresh_ws, data_copy):
    ws = load(fresh_ws, data_copy)
    saved_ids = []
    for rid in ("RULE_01025", RULE, "RULE_01001"):
        r = ws.investigate(rid)
        ws.save(r)
        saved_ids.append(r.investigation_id)
    refresh_reordered(ws, data_copy)
    checked = 0
    for inv in saved_ids:
        for e in ws.load(inv).evidence:
            if not e.source_ref or e.dataset_id != "fictional_workbook" or e.record_type != "rule":
                continue
            got = ws.retrieval.get_source_record(e.source_ref)
            assert got["found"] and got["original"]["Rule ID"] == e.record_id, (e.source_ref, got)
            checked += 1
    assert checked >= 5


def test_unversioned_legacy_citation_is_reported_unavailable(loaded_ws):
    got = loaded_ws.retrieval.get_source_record("ds:fictional_workbook/Rules!R86")
    assert got["found"] is False and got["status"] == "UNAVAILABLE"
    assert "original" not in got and "version" in got["reason"]


def test_unknown_version_is_unavailable(loaded_ws):
    got = loaded_ws.retrieval.get_source_record("ds:fictional_workbook@000000000000/Rules!R86")
    assert got["found"] is False and got["status"] == "UNAVAILABLE"


def test_citation_names_the_imported_content_version(loaded_ws):
    ds = loaded_ws.store.get_dataset("fictional_workbook")
    assert rule_ref(loaded_ws).startswith(f"ds:fictional_workbook@{ds['content_hash'][:12]}/Rules!R")
    got = loaded_ws.retrieval.get_source_record(rule_ref(loaded_ws))
    assert got["found"] and got["is_current_version"] is True and got["content_hash"] == ds["content_hash"]
    assert got["original_file_verified"] is True  # the read-only original still has the cited content hash


def test_unchanged_reingest_keeps_citations(fresh_ws, data_copy):
    ws = load(fresh_ws, data_copy)
    ref = rule_ref(ws)
    assert ws.ingest(data_copy / WB, dataset="fictional_workbook").status == "UNCHANGED"
    assert rule_ref(ws) == ref and ws.retrieval.get_source_record(ref)["is_current_version"] is True


def test_report_and_agent_tool_use_versioned_citations(fresh_ws, data_copy):
    from compliance_investigator.agents.base import ToolCall
    from compliance_investigator.agents.tools import ToolRegistry

    ws = load(fresh_ws, data_copy)
    ref = rule_ref(ws)
    assert "@" in ref and ref in render_markdown(ws.investigate(RULE))
    out = ToolRegistry(ws.retrieval).execute(ToolCall("c1", "get_source_record", {"source_ref": ref}))
    assert not out.is_error and "RULE_01085" in out.content
