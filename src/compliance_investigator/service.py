"""Application service: wires storage, ingestion, the engine and the agent, and persists results."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from .agents import InvestigationAgent
from .agents.base import ModelAdapter
from .ingestion.mapping import MappingConfig
from .ingestion.pipeline import IngestionReport, Ingestor
from .investigation.engine import InvestigationEngine
from .models.investigation import InvestigationResult
from .reporting.markdown import render_json, render_markdown
from .retrieval.service import RetrievalService
from .storage import StorageLayout, Store
from .storage.files import write_new_file


class Workspace:
    def __init__(self, root: Path | str | None = None):
        self.layout = StorageLayout(root).ensure()
        self.store = Store(self.layout.db_path)
        self.retrieval = RetrievalService(self.store)
        self.engine = InvestigationEngine(self.store)

    def close(self) -> None:
        self.store.close()

    def ingest(self, path: Path | str, *, dataset: Optional[str] = None, mapping: Optional[Path | str] = None,
               record_type: Optional[str] = None, force: bool = False) -> IngestionReport:
        mp = MappingConfig.load(Path(mapping)) if mapping else None
        report = Ingestor(self.layout, self.store).ingest_file(path, dataset_name=dataset, mapping=mp,
                                                               record_type=record_type, force=force)
        self.retrieval.refresh()
        return report

    def ingest_manifest(self, manifest_path: Path | str) -> list[IngestionReport]:
        """Ingest every file listed in a synthetic dataset manifest (paths relative to the manifest)."""
        import json

        manifest_path = Path(manifest_path)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        reports = []
        for entry in manifest["files"]:
            spec = entry.get("ingest")
            if not spec:
                continue
            mapping = manifest_path.parent / spec["mapping"] if "mapping" in spec else None
            reports.append(self.ingest(manifest_path.parent / entry["file"], dataset=spec["dataset"],
                                       mapping=mapping, record_type=spec.get("record_type")))
        return reports

    def investigate(self, rule_id: str, analyst_context: Optional[str] = None,
                    adapter: Optional[ModelAdapter] = None, review_date: Optional[str] = None,
                    scenarios: Optional[list] = None, **agent_kwargs: Any) -> InvestigationResult:
        """``review_date`` (YYYY-MM-DD) is the explicit as-of date for the threshold review. ``scenarios`` are
        synthetic inputs evaluated against the current and candidate configurations."""
        agent = InvestigationAgent(self.engine, adapter, **agent_kwargs)
        return agent.investigate(rule_id, analyst_context, review_date=review_date, scenarios=scenarios)

    def rule_lab(self, adapter: ModelAdapter, as_of: Optional[str] = None, **kwargs: Any):
        """A Rule Lab session over this workspace's records (read-only tools; see ``rule_lab``)."""
        from .rule_lab import RuleLabSession

        return RuleLabSession(self.store, self.retrieval, adapter, as_of=as_of, **kwargs)

    def save_rule_lab(self, session) -> dict[str, Path]:
        """Persist a Rule Lab session to ``rule_lab/<id>/session.json`` + ``report.md`` (never overwrites)."""
        import datetime as _dt
        import json
        import uuid

        from .rule_lab.render import report
        from .storage.files import safe_component, safe_join

        data = session.to_dict()
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")  # naming only; never used in decisions
        sid = f"RL-{data.get('rule_id') or 'unknown'}-{stamp}-{uuid.uuid4().hex[:6]}"
        out_dir = safe_join(self.layout.dir("rule_lab"), safe_component(sid))
        json_path = write_new_file(out_dir / "session.json", json.dumps(data, indent=2, default=str) + "\n")
        md_path = write_new_file(out_dir / "report.md", report(data))
        return {"id": sid, "json": json_path, "markdown": md_path}

    def save(self, result: InvestigationResult) -> dict[str, Path]:
        """Persist a validated result: ``investigations/<id>/result.json`` + ``report.md`` and the SQLite index."""
        json_text = render_json(result)  # re-validates before anything is written
        out_dir = self.layout.investigation_dir(result.investigation_id)
        json_path = write_new_file(out_dir / "result.json", json_text)
        md_path = write_new_file(out_dir / "report.md", render_markdown(result))
        self.store.save_investigation(result.investigation_id, result.rule_id, result.status.value, result.model.mode,
                                      result.created_at, json_text)
        return {"json": json_path, "markdown": md_path}

    def load(self, investigation_id: str) -> Optional[InvestigationResult]:
        row = self.store.get_investigation(investigation_id)
        if row is None:
            return None
        return InvestigationResult.model_validate_json(row["result_json"])
