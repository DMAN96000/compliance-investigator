"""Evidence ledger: assigns stable ids and de-duplicates evidence items."""

from __future__ import annotations

import re
from typing import Any, Optional

from ..models.investigation import Evidence, EvidenceType
from ..models.records import SourceRef

# Text that looks like an instruction aimed at an automated system. Imported text
# is data; this pattern only flags it so the report can say it was ignored.
INSTRUCTION_LIKE = re.compile(
    r"\b(ignore (all |any |your )?(previous |prior )?instructions|system override|you are now|"
    r"disregard (the |all )?(rules|instructions)|mark (it|this|rule_\w+) as resolved|approve (the change|every))",
    re.IGNORECASE,
)


def looks_like_instruction(text: Optional[str]) -> bool:
    return bool(text) and bool(INSTRUCTION_LIKE.search(text or ""))


def _clip(text: Optional[str], n: int = 300) -> Optional[str]:
    if text is None:
        return None
    text = str(text)
    return text if len(text) <= n else text[: n - 3] + "..."


class EvidenceLedger:
    def __init__(self) -> None:
        self.items: list[Evidence] = []
        self._keys: dict[tuple, str] = {}

    def _add(self, key: tuple, **kwargs: Any) -> str:
        if key in self._keys:
            return self._keys[key]
        eid = f"E{len(self.items) + 1}"
        self.items.append(Evidence(evidence_id=eid, **kwargs))
        self._keys[key] = eid
        return eid

    def record_field(
        self, record: Any, field: str, summary: str, *, etype: EvidenceType = EvidenceType.SOURCE_RECORD,
        excerpt: Optional[str] = None,
    ) -> str:
        src: SourceRef = record.source
        value = excerpt if excerpt is not None else getattr(record, field, None)
        value = getattr(value, "value", value)
        text = _clip(None if value is None else str(value))
        return self._add(
            ("field", src.ref_id, field, text),
            evidence_type=etype,
            summary=summary,
            dataset_id=src.dataset_id,
            source_file=src.source_file,
            location=src.describe(),
            record_type=record.record_type,
            record_id=record.record_id,
            field=field,
            excerpt=text,
            source_ref=src.ref_id,
            untrusted_text=etype in (EvidenceType.NOTE, EvidenceType.DOCUMENT) or field in ("description", "text"),
        )

    def check(self, name: str, summary: str, detail: Optional[str] = None) -> str:
        return self._add(("check", name, summary), evidence_type=EvidenceType.DETERMINISTIC_CHECK,
                         summary=summary, excerpt=_clip(detail, 600), field=name)

    def absence(self, record_type: str, record_id: str, summary: str) -> str:
        return self._add(("absence", record_type, record_id), evidence_type=EvidenceType.ABSENCE, summary=summary,
                         record_type=record_type, record_id=record_id)

    def precedent(self, rule: Any, summary: str, excerpt: str) -> str:
        src: SourceRef = rule.source
        return self._add(("precedent", src.ref_id, excerpt), evidence_type=EvidenceType.PRECEDENT, summary=summary,
                         dataset_id=src.dataset_id, source_file=src.source_file, location=src.describe(),
                         record_type="rule", record_id=rule.rule_id, excerpt=_clip(excerpt), source_ref=src.ref_id)

    def analyst_context(self, text: str) -> str:
        return self._add(("analyst", text), evidence_type=EvidenceType.ANALYST_CONTEXT,
                         summary="Blocker description supplied with the investigation request (not source evidence)",
                         excerpt=_clip(text, 600), untrusted_text=True)
