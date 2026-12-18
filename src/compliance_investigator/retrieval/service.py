"""Bounded, explainable retrieval over the normalized store.

Every operation returns plain dictionaries (JSON-serializable) that include the
source references of the records returned and, for searches, why each record
was retrieved. Identifier lookups are exact. Result sizes are capped.

These functions are the tool surface offered to the AI layer; see
``agents/tools.py``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from ..expressions.dependencies import (
    DefinitionIndex,
    resolve_definition_dependencies,
    resolve_rule_dependencies,
    rules_using_definition,
    rule_shape,
)
from ..expressions.parser import parse
from ..models.records import VERSION_CHARS, ComplianceRule, TestingStatus, TestOutcome
from ..storage.database import Store
from ..storage.files import sha256_file
from .applicability import assess_tests

MAX_LIMIT = 50
DEFAULT_LIMIT = 10
RULE_CONFIG_FIELDS = (
    "status", "category", "rule_type", "expression", "security_filter", "calculation_field",
    "threshold", "threshold_unit", "aggregation", "grouping", "portfolios",
)
_WORD = re.compile(r"[A-Za-z0-9_]+")
_SOURCE_REF = re.compile(r"^ds:(?P<dataset>[A-Za-z0-9_\-]{1,80})(?:@(?P<version>[0-9a-f]{%d}))?/(?P<loc>\S{1,200})$" % VERSION_CHARS)
_STOP = {"the", "a", "an", "of", "to", "in", "and", "or", "for", "on", "by", "any", "must", "not", "be", "is",
         "than", "with", "no", "more", "less", "at", "per", "each", "single", "may", "should", "limit"}


def _bounded(limit: Optional[int]) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    return max(1, min(int(limit), MAX_LIMIT))


def fts_query(text: str) -> str:
    """Build a safe FTS5 query: quoted tokens joined by OR (no user-controlled FTS syntax)."""
    tokens = [t for t in _WORD.findall(text) if t.lower() not in _STOP]
    if not tokens:
        tokens = _WORD.findall(text)
    return " OR ".join('"' + t.replace('"', "") + '"' for t in tokens[:20])


def testing_status(tests: list[Any], rule: Any = None, notes: Any = ()) -> TestingStatus:
    """Derived from applicable test records only: latest outcome decides; none -> UNKNOWN.

    Tests explicitly marked obsolete, superseded, for another rule version or outside
    the rule's scope are ignored (see ``applicability``). Ignoring a test never makes
    the status more favourable: if an excluded failure is newer than the latest
    applicable pass, that pass does not establish successful testing (UNKNOWN).
    """
    applicable, excluded = assess_tests(tests, rule, notes)
    key = lambda t: (t.timestamp or "", t.test_id)  # noqa: E731
    dated = [t for t in applicable if t.outcome in (TestOutcome.PASS, TestOutcome.FAIL)]
    if not dated:
        return TestingStatus.UNKNOWN
    latest = sorted(dated, key=key)[-1]
    if latest.outcome != TestOutcome.PASS:
        return TestingStatus.TESTING_FAILED
    if any(e.test.outcome == TestOutcome.FAIL and key(e.test) > key(latest) for e in excluded):
        return TestingStatus.UNKNOWN
    return TestingStatus.TESTED_SUCCESSFULLY


# Fields on which two records of one rule must agree before either can be treated as authoritative.
AUTHORITY_FIELDS = RULE_CONFIG_FIELDS + ("name", "description", "version")


def _plain(value: Any) -> Any:
    value = getattr(value, "value", value)
    return value.strip() if isinstance(value, str) else value


def is_stated(value: Any) -> bool:
    """A source that omits a field (or leaves it UNKNOWN) does not disagree with one that states it."""
    return _plain(value) not in (None, "", [], "UNKNOWN")


def rule_conflicts(records: list[ComplianceRule]) -> dict[str, list[dict[str, Any]]]:
    """Fields whose stated values differ between records of one rule, with every version and its source."""
    out: dict[str, list[dict[str, Any]]] = {}
    for f in AUTHORITY_FIELDS:
        stated = [(r, _plain(getattr(r, f))) for r in records if is_stated(getattr(r, f))]
        distinct = []
        for _, v in stated:
            if v not in distinct:
                distinct.append(v)
        if len(distinct) > 1:
            out[f] = [{"value": v, "source_ref": r.source.ref_id, "dataset_id": r.source.dataset_id} for r, v in stated]
    return out


def rule_config(rule: ComplianceRule) -> dict[str, Any]:
    out = {}
    for f in RULE_CONFIG_FIELDS:
        v = getattr(rule, f)
        out[f] = v.value if hasattr(v, "value") else v
    return out


class RetrievalService:
    def __init__(self, store: Store):
        self.store = store
        self._index: Optional[DefinitionIndex] = None

    @property
    def index(self) -> DefinitionIndex:
        if self._index is None:
            self._index = DefinitionIndex(self.store)
        return self._index

    def refresh(self) -> None:
        self._index = None

    # ------------------------------------------------------------- exact lookups
    def rule_records(self, rule_id: str) -> list[ComplianceRule]:
        return self.store.get_records("rule", rule_id)

    def get_rule(self, rule_id: str) -> dict[str, Any]:
        found = self.rule_records(rule_id)
        if not found:
            return {"found": False, "rule_id": rule_id, "message": f"no rule with exact identifier {rule_id}"}
        primary = found[0]
        conflicts = rule_conflicts(found)
        out = {
            "found": True,
            "rule": primary.model_dump(mode="json"),
            "occurrences": [r.source.ref_id for r in found],
            "conflicting_fields": conflicts,
            "authority_resolved": not conflicts,
            "source_ref": primary.source.ref_id,
        }
        if conflicts:
            out["authority_note"] = ("The records of this rule disagree; 'rule' shows the first occurrence only and is not "
                                     "authoritative. Each version is listed under conflicting_fields with its source.")
        return out

    def get_rule_configuration(self, rule_id: str) -> dict[str, Any]:
        found = self.rule_records(rule_id)
        if not found:
            return {"found": False, "rule_id": rule_id}
        rule = found[0]
        shape = rule_shape(rule.expression)
        return {
            "found": True,
            "rule_id": rule_id,
            "configuration": rule_config(rule),
            "expression_shape": shape.__dict__,
            "source_ref": rule.source.ref_id,
        }

    def get_rule_notes(self, rule_id: str, limit: Optional[int] = None) -> dict[str, Any]:
        lim = _bounded(limit or MAX_LIMIT)
        notes = self.store.records_where_json("note", "rule_id", rule_id, lim + 1)
        notes = sorted(notes, key=lambda n: (n.timestamp or "", n.note_id))
        return {
            "rule_id": rule_id,
            "notes": [n.model_dump(mode="json", exclude={"extra", "original_values"}) | {"source_ref": n.source.ref_id} for n in notes[:lim]],
            "truncated": len(notes) > lim,
        }

    def get_test_results(self, rule_id: str, limit: Optional[int] = None) -> dict[str, Any]:
        lim = _bounded(limit or MAX_LIMIT)
        tests = self.store.records_where_json("test_result", "rule_id", rule_id, lim + 1)
        tests = sorted(tests, key=lambda t: (t.timestamp or "", t.test_id))
        rules = self.rule_records(rule_id)
        rule = rules[0] if rules else None
        notes = self.store.records_where_json("note", "rule_id", rule_id, MAX_LIMIT)
        _, excluded = assess_tests(tests, rule, notes)
        ex_ids = {e.test_id for e in excluded}
        return {
            "rule_id": rule_id,
            "testing_status": testing_status(tests, rule, notes).value,
            "testing_status_basis": "derived from applicable test-result records only; workflow status is not used; "
                                    "tests explicitly marked obsolete, superseded, for another rule version or out of "
                                    "scope are excluded (dates alone never exclude a test)",
            "tests": [t.model_dump(mode="json", exclude={"extra", "original_values"})
                      | {"source_ref": t.source.ref_id, "applicable": t.test_id not in ex_ids} for t in tests[:lim]],
            "excluded_tests": [{"test_id": e.test_id, "reason": e.reason, "basis": e.kind,
                                "marker_source_ref": e.source.source.ref_id} for e in excluded],
            "truncated": len(tests) > lim,
        }

    def get_definition(self, definition_id: str) -> dict[str, Any]:
        kind = "calculation" if definition_id.startswith("CALC_") else "filter" if definition_id.startswith("FILTER_") else None
        if kind is None:
            return {"found": False, "definition_id": definition_id, "message": "identifier is not a CALC_ or FILTER_ definition"}
        recs = self.store.get_records(kind, definition_id)
        if not recs:
            return {"found": False, "definition_id": definition_id, "kind": kind,
                    "message": f"no {kind} definition with exact identifier {definition_id}"}
        rec = recs[0]
        pr = parse(rec.expression)
        return {
            "found": True,
            "kind": kind,
            "definition": rec.model_dump(mode="json"),
            "expression_supported": pr.supported,
            "syntax_issues": [i.message for i in pr.issues],
            "occurrences": [r.source.ref_id for r in recs],
            "source_ref": rec.source.ref_id,
        }

    def get_definition_dependencies(self, definition_id: str) -> dict[str, Any]:
        return resolve_definition_dependencies(definition_id, self.index).to_dict()

    def get_rule_dependencies(self, rule_id: str) -> dict[str, Any]:
        found = self.rule_records(rule_id)
        if not found:
            return {"found": False, "rule_id": rule_id}
        return resolve_rule_dependencies(found[0], self.index).to_dict()

    def find_rules_using_definition(self, definition_id: str, limit: Optional[int] = None) -> dict[str, Any]:
        lim = _bounded(limit or MAX_LIMIT)
        users = rules_using_definition(self.store, self.index, definition_id)
        return {"definition_id": definition_id, "rules": users[:lim], "total": len(users), "truncated": len(users) > lim}

    def get_source_record(self, source_ref: str) -> dict[str, Any]:
        """Resolve a citation to the row it cited, as imported. Never substitutes a different row.

        A reference names a dataset content version (``ds:<dataset>@<version>/<location>``). It resolves to
        that version's original row even after the dataset was refreshed, and says whether that version is
        still current. A reference without a version predates version binding: the row now at that position
        may be a different record, so it is reported UNAVAILABLE instead of being resolved.
        """
        m = _SOURCE_REF.match(source_ref)
        if not m:
            return {"found": False, "status": "INVALID", "source_ref": source_ref,
                    "reason": "not a source reference of the form ds:<dataset>@<version>/<location>"}
        dataset_id, version = m.group("dataset"), m.group("version")
        if version is None:
            return {"found": False, "status": "UNAVAILABLE", "source_ref": source_ref,
                    "reason": "This citation predates version binding: it names a row position but not the imported "
                              "version of the file. The dataset may have been refreshed since, so the row now at that "
                              "position may be a different record. It is not resolved; re-run the investigation to get "
                              "versioned citations."}
        row = self.store.get_source_row(source_ref)
        ver = self.store.get_dataset_version(dataset_id, version)
        if row is None or ver is None:
            return {"found": False, "status": "UNAVAILABLE", "source_ref": source_ref,
                    "reason": f"version {version} of dataset {dataset_id} has no row at this location in this workspace"}
        current = self.store.get_dataset(dataset_id)
        is_current = current is not None and current["content_hash"] == ver["content_hash"]
        original = Path(ver["original_path"]) if ver["original_path"] else None
        out = {"found": True, "status": "RESOLVED", **row, "dataset_version": version, "content_hash": ver["content_hash"],
               "original_file": ver["original_path"],
               "original_file_verified": bool(original and original.is_file() and sha256_file(original) == ver["content_hash"]),
               "is_current_version": is_current}
        if current is None:
            out["note"] = f"dataset {dataset_id} is no longer loaded; this is the row as originally imported"
        elif not is_current:
            out["note"] = (f"dataset {dataset_id} has been refreshed since this citation was made (current version "
                           f"{current['content_hash'][:VERSION_CHARS]}); this is the row as originally imported")
        return out

    def list_rules(self, status: Optional[str] = None, category: Optional[str] = None, limit: Optional[int] = None) -> list[dict[str, Any]]:
        lim = _bounded(limit or MAX_LIMIT)
        out = []
        for r in self.store.iter_records("rule"):
            if status and r.status.value != status.upper():
                continue
            if category and (r.category or "").upper() != category.upper():
                continue
            out.append({"rule_id": r.rule_id, "name": r.name, "status": r.status.value, "category": r.category,
                        "source_ref": r.source.ref_id})
            if len(out) >= lim:
                break
        return out

    # ------------------------------------------------------------------ search
    def search(self, query: str, record_types: Optional[list[str]] = None, limit: Optional[int] = None) -> dict[str, Any]:
        lim = _bounded(limit)
        q = fts_query(query)
        if not q:
            return {"query": query, "results": [], "message": "query contains no searchable terms"}
        hits = self.store.search_text(q, record_types, lim)
        return {
            "query": query,
            "results": [
                {
                    "record_type": h["record_type"], "record_id": h["record_id"], "field": h["field"],
                    "snippet": h["snippet"], "source_ref": h["source_ref"],
                    "why": f"keyword match in {h['field']} (bm25 score {h['score']:.2f})",
                }
                for h in hits
            ],
            "limit": lim,
        }

    def search_rule_descriptions(self, query: str, limit: Optional[int] = None) -> dict[str, Any]:
        return self.search(query, ["rule"], limit)

    def search_notes(self, query: str, limit: Optional[int] = None) -> dict[str, Any]:
        return self.search(query, ["note"], limit)

    # ---------------------------------------------------------- similar / diff
    def find_similar_rules(self, rule_id: str, limit: Optional[int] = None) -> dict[str, Any]:
        lim = _bounded(limit)
        found = self.rule_records(rule_id)
        if not found:
            return {"found": False, "rule_id": rule_id}
        target = found[0]
        t_deps = resolve_rule_dependencies(target, self.index)
        t_fields = set(t_deps.ids("field"))
        t_words = {w.lower() for w in _WORD.findall(target.description or "") if w.lower() not in _STOP}
        scored = []
        for other in self.store.iter_records("rule"):
            if other.rule_id == target.rule_id:
                continue
            score = 0.0
            reasons: list[str] = []
            if target.calculation_field and other.calculation_field == target.calculation_field:
                score += 3
                reasons.append(f"same calculation field {other.calculation_field}")
            if target.security_filter and other.security_filter == target.security_filter:
                score += 3
                reasons.append(f"same security filter {other.security_filter}")
            if target.rule_type and other.rule_type == target.rule_type:
                score += 1
                reasons.append(f"same rule type {other.rule_type}")
            if target.category and other.category == target.category:
                score += 0.5
                reasons.append(f"same category {other.category}")
            if other.aggregation == target.aggregation and target.aggregation.value != "UNKNOWN":
                score += 0.5
                reasons.append(f"same aggregation {other.aggregation.value}")
            if other.grouping == target.grouping and target.grouping.value != "UNKNOWN":
                score += 0.5
                reasons.append(f"same grouping {other.grouping.value}")
            if (other.threshold_unit == target.threshold_unit and target.threshold is not None and other.threshold
                    and 0.5 <= other.threshold / target.threshold <= 2):
                score += 1
                reasons.append(f"similar threshold ({other.threshold:g} vs {target.threshold:g} {target.threshold_unit.value})")
            o_words = {w.lower() for w in _WORD.findall(other.description or "") if w.lower() not in _STOP}
            if t_words and o_words:
                jac = len(t_words & o_words) / len(t_words | o_words)
                if jac >= 0.3:
                    score += round(2 * jac, 2)
                    reasons.append(f"similar description ({jac:.0%} word overlap)")
            if t_fields:
                o_fields = set(resolve_rule_dependencies(other, self.index).ids("field"))
                shared = t_fields & o_fields
                if shared and len(shared) / len(t_fields | o_fields) >= 0.5:
                    score += 1
                    reasons.append(f"similar dependency structure (shares {sorted(shared)})")
            if score >= 3:
                tests = self.store.records_where_json("test_result", "rule_id", other.rule_id, MAX_LIMIT)
                scored.append({
                    "rule_id": other.rule_id,
                    "score": round(score, 2),
                    "why": reasons,
                    "workflow_status": other.status.value,
                    "testing_status": testing_status(tests).value,
                    "caveat": "a similar configuration is precedent, not proof that it is correct or tested",
                    "source_ref": other.source.ref_id,
                })
        scored.sort(key=lambda d: (-d["score"], d["rule_id"]))
        return {"rule_id": rule_id, "similar": scored[:lim], "total_candidates": len(scored), "limit": lim}

    def compare_rules(self, rule_id_a: str, rule_id_b: str) -> dict[str, Any]:
        a, b = self.rule_records(rule_id_a), self.rule_records(rule_id_b)
        if not a or not b:
            return {"found": False, "missing": [r for r, f in ((rule_id_a, a), (rule_id_b, b)) if not f]}
        ca, cb = rule_config(a[0]), rule_config(b[0])
        diffs = [{"field": f, rule_id_a: ca[f], rule_id_b: cb[f]} for f in RULE_CONFIG_FIELDS if ca[f] != cb[f] and f != "status"]
        same = [f for f in RULE_CONFIG_FIELDS if ca[f] == cb[f] and f != "status"]
        return {
            "found": True,
            "rules": [rule_id_a, rule_id_b],
            "differences": diffs,
            "identical_fields": same,
            "workflow_status": {rule_id_a: ca["status"], rule_id_b: cb["status"]},
            "source_refs": {rule_id_a: a[0].source.ref_id, rule_id_b: b[0].source.ref_id},
        }
