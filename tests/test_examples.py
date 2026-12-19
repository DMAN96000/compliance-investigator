"""The committed examples must match what the code generates today."""

from pathlib import Path

import openpyxl

from compliance_investigator.models.investigation import InvestigationResult
from compliance_investigator.synthetic import write_dataset

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _cells(path):
    wb = openpyxl.load_workbook(path)
    return {ws.title: [[c.value for c in row] for row in ws.iter_rows()] for ws in wb.worksheets}


def test_committed_synthetic_data_matches_generator(tmp_path):
    manifest = write_dataset(tmp_path)
    for f in manifest["files"] + [{"file": "manifest.json"}]:
        name = f["file"]
        new, old = tmp_path / name, EXAMPLES / "synthetic_data" / name
        if name.endswith(".xlsx"):
            assert _cells(new) == _cells(old), name
        else:
            assert new.read_bytes() == old.read_bytes(), name


def test_sample_investigations_validate():
    samples = sorted((EXAMPLES / "sample_investigations").glob("*.json"))
    assert len(samples) >= 3
    statuses = set()
    for p in samples:
        r = InvestigationResult.model_validate_json(p.read_text(encoding="utf-8"))
        statuses.add(r.status.value)
        assert p.with_suffix(".md").exists()
    assert {"POSSIBLE_RESOLUTION", "NEEDS_INFORMATION"} <= statuses


def test_committed_issuer_limit_demo_matches_generator(tmp_path):
    from compliance_investigator.synthetic.issuer_limit import write_issuer_limit_demo

    committed = EXAMPLES / "issuer_limit_demo"
    for name, path in write_issuer_limit_demo(tmp_path).items():
        assert path.read_bytes() == (committed / "inputs" / name).read_bytes(), name
    r = InvestigationResult.model_validate_json((committed / "result.json").read_text(encoding="utf-8"))
    assert r.status.value == "POSSIBLE_RESOLUTION" and r.threshold_review.decision.value == "CHANGE_SUPPORTED"
    assert (committed / "report.md").exists()
