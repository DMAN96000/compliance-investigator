import json
import re

import pytest
from pydantic import ValidationError

from compliance_investigator.models.investigation import InvestigationResult
from compliance_investigator.reporting.markdown import render_json, render_markdown, schema_json


@pytest.fixture(scope="module")
def three(loaded_ws):
    return {rid: loaded_ws.engine.investigate(rid) for rid in ("RULE_01025", "RULE_01070", "RULE_01100", "RULE_01110")}


def test_json_roundtrip_validates(three):
    for r in three.values():
        text = render_json(r)
        again = InvestigationResult.model_validate_json(text)
        assert again == r


def test_schema_is_valid_json_schema(three):
    schema = json.loads(schema_json())
    assert schema["title"] == "InvestigationResult"
    assert set(schema["$defs"]["InvestigationStatus"]["enum"]) == {
        "INVESTIGATING", "POSSIBLE_RESOLUTION", "NEEDS_INFORMATION", "READY_FOR_VALIDATION", "NO_SUPPORTED_RESOLUTION"}
    assert "RESOLVED" not in schema["$defs"]["InvestigationStatus"]["enum"]


def test_every_reference_resolves_to_a_located_source(three):
    for r in three.values():
        ev = {e.evidence_id: e for e in r.evidence}
        refs = [x for f in r.findings for x in f.evidence_refs]
        refs += [x for c in r.proposed_corrections for x in c.supporting_evidence + c.contradicting_evidence]
        assert refs and all(x in ev for x in refs)
        for e in r.evidence:
            if e.evidence_type.value in ("SOURCE_RECORD", "NOTE", "TEST_RESULT"):
                assert e.source_file and e.location, e


def test_integrity_validator_rejects_unknown_evidence(three):
    data = three["RULE_01025"].model_dump()
    data["findings"][0]["evidence_refs"] = ["E999"]
    with pytest.raises(ValidationError, match="unknown evidence"):
        InvestigationResult.model_validate(data)


def test_recommendation_only_when_supported(three):
    data = three["RULE_01110"].model_dump()
    data["proposed_corrections"][0]["recommended"] = True  # PLAUSIBLE cannot be recommended
    with pytest.raises(ValidationError):
        InvestigationResult.model_validate(data)
    data = three["RULE_01070"].model_dump()
    data["status"] = "POSSIBLE_RESOLUTION"  # status needs a recommended SUPPORTED correction
    with pytest.raises(ValidationError):
        InvestigationResult.model_validate(data)


def test_failed_model_cannot_claim_completion(three):
    data = three["RULE_01025"].model_dump()
    data["model"] = {"adapter": "x", "mode": "llm", "model_used": True, "succeeded": False, "error": "timeout"}
    with pytest.raises(ValidationError, match="INVESTIGATING"):
        InvestigationResult.model_validate(data)


def test_markdown_report_cites_and_labels_uncertainty(three):
    md = render_markdown(three["RULE_01025"])
    for heading in ("## Summary", "## Findings", "## Hypotheses", "## Proposed corrections", "## Evidence",
                    "## Recommended validation tests", "## Suggested analyst note"):
        assert heading in md
    cited = set(re.findall(r"\[(E\d+)\]", md))
    listed = set(re.findall(r"^\| (E\d+) \|", md, flags=re.M))
    assert cited and cited <= listed
    assert "NOT been validated" in md and "SYNTHETIC DATA" in md
    assert "*(untrusted)*" in md
    md_o = render_markdown(three["RULE_01110"])
    assert "PLAUSIBLE, not recommended" in md_o or "PLAUSIBLE" in md_o
    md_m = render_markdown(three["RULE_01100"])
    assert "CONTESTED" in md_m and "Open questions" in md_m


def test_markdown_cannot_be_broken_by_table_content(three):
    data = three["RULE_01025"].model_dump()
    data["target_configuration"]["description"] = "a | b\n# heading"
    md = render_markdown(InvestigationResult.model_validate(data))
    assert "a \\| b # heading" in md
