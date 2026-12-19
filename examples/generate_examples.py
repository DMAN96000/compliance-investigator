"""Regenerate the committed examples: synthetic data and the sample investigation reports.

Run from the repository root:  python examples/generate_examples.py
Outputs are deterministic (fixed clock and investigation ids). Existing files are replaced
only inside examples/synthetic_data, examples/sample_investigations, examples/issuer_limit_demo and
examples/rule_lab.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from compliance_investigator.investigation.engine import InvestigationEngine
from compliance_investigator.reporting.markdown import render_json, render_markdown
from compliance_investigator.service import Workspace
from compliance_investigator.synthetic import write_dataset
from compliance_investigator.synthetic import issuer_limit

HERE = Path(__file__).resolve().parent
SAMPLES = {
    "01_likely_configuration_correction": ("RULE_01025", None),
    "02_needs_information_missing_reference_data": ("RULE_01090", None),
    "03_conflicting_evidence": ("RULE_01100", None),
    "04_multiple_plausible_corrections": ("RULE_01110", None),
}
FIXED_TIME = "2026-01-15T09:00:00+00:00"


def main() -> int:
    data_dir = HERE / "synthetic_data"
    if data_dir.exists():
        shutil.rmtree(data_dir)
    write_dataset(data_dir)
    out_dir = HERE / "sample_investigations"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        ws = Workspace(tmp)
        try:
            ws.ingest_manifest(data_dir / "manifest.json")
            for name, (rule_id, context) in SAMPLES.items():
                engine = InvestigationEngine(ws.store, clock=lambda: FIXED_TIME,
                                             id_factory=lambda rid, n=name: f"INV-{rid}-example{n[:2]}")
                result = engine.investigate(rule_id, context)
                (out_dir / f"{name}.json").write_text(render_json(result) + "\n", encoding="utf-8")
                (out_dir / f"{name}.md").write_text(render_markdown(result), encoding="utf-8")
                print(f"{name}: {rule_id} -> {result.status.value}")
        finally:
            ws.close()
    write_issuer_limit_example(HERE / "issuer_limit_demo")
    write_rule_lab_example(HERE / "rule_lab")
    return 0


def write_rule_lab_example(out_dir: Path) -> None:
    """The DMAN fixture and the detailed Rule Lab reports, as ``compliance-investigator demo-rule-lab`` produces them
    (scripted model replies; see synthetic/dman_scripted_replies.py)."""
    from compliance_investigator.agents.scripted import ScriptedAdapter
    from compliance_investigator.rule_lab.render import report
    from compliance_investigator.synthetic.dman import AS_OF, write_dman_fixture
    from compliance_investigator.synthetic.dman_scripted_replies import DEMO_CASES

    if out_dir.exists():
        shutil.rmtree(out_dir)
    files = write_dman_fixture(out_dir / "inputs")
    (out_dir / "reports").mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        ws = Workspace(tmp)
        try:
            ws.ingest_manifest(files["manifest.json"])
            for rule_id, question, follow_ups, steps in DEMO_CASES:
                session = ws.rule_lab(ScriptedAdapter(steps()), as_of=AS_OF)
                first = session.start(rule_id, question)
                for q in follow_ups:
                    session.ask(q)
                (out_dir / "reports" / f"{rule_id}.md").write_text(report(session.to_dict()), encoding="utf-8")
                print(f"rule_lab: {rule_id} -> {first['answer']['decision'] if first['answer'] else first['status']}")
        finally:
            ws.close()


def write_issuer_limit_example(out_dir: Path) -> None:
    """The issuer-limit demo's inputs and its report, as ``compliance-investigator demo-issuer-limit`` produces them."""
    import json

    from compliance_investigator.investigation.validation import check_scenarios

    if out_dir.exists():
        shutil.rmtree(out_dir)
    files = issuer_limit.write_issuer_limit_demo(out_dir / "inputs")
    scenarios = check_scenarios(json.loads(files["scenarios.json"].read_text(encoding="utf-8")))
    with tempfile.TemporaryDirectory() as tmp:
        ws = Workspace(tmp)
        try:
            ws.ingest_manifest(files["manifest.json"])
            engine = InvestigationEngine(ws.store, clock=lambda: FIXED_TIME,
                                         id_factory=lambda rid: f"INV-{rid}-example05")
            result = engine.investigate(issuer_limit.RULE_ID, review_date=issuer_limit.REVIEW_DATE, scenarios=scenarios)
        finally:
            ws.close()
    (out_dir / "result.json").write_text(render_json(result) + "\n", encoding="utf-8")
    (out_dir / "report.md").write_text(render_markdown(result), encoding="utf-8")
    print(f"issuer_limit_demo: {issuer_limit.RULE_ID} -> {result.status.value}")


if __name__ == "__main__":
    sys.exit(main())
