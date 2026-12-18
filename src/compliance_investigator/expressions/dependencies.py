"""Dependency resolution and relationship discovery over exact identifiers.

Dependencies come only from parsed expressions and explicit configuration
fields (``calculation_field``, ``security_filter``). Free-text mentions of an
identifier (in notes or documents) are recorded as ``MENTIONS`` relationships
and are never treated as dependencies. A similar-looking identifier is never
treated as a match.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from ..models.records import CalculationDefinition, ComplianceRule, ReusableFilter
from ..storage.database import Store
from .evaluator import Definitions
from .parser import Compare, Num, ParseResult, Ref, parse

MENTION_RE = re.compile(r"\b(?:RULE|CALC|FILTER|FIELD|REF)_[A-Z0-9_]*[A-Z0-9]\b")
KIND_OF_PREFIX = {"RULE_": "rule", "CALC_": "calculation", "FILTER_": "filter", "FIELD_": "field", "REF_": "reference_list"}


def id_kind(ident: str) -> str:
    for p, k in KIND_OF_PREFIX.items():
        if ident.startswith(p):
            return k
    return "unknown"


def is_filter_reference(security_filter: Optional[str]) -> bool:
    return bool(security_filter) and bool(re.fullmatch(r"FILTER_[A-Z0-9_]+", security_filter.strip()))


@dataclass
class RuleShape:
    """The rule expression decomposed as ``<calculation> <operator> <threshold>``."""

    supported: bool
    calculation: Optional[str] = None
    operator: Optional[str] = None
    threshold: Optional[float] = None
    issue: Optional[str] = None


def rule_shape(expression: Optional[str]) -> RuleShape:
    result = parse(expression)
    if not result.supported:
        return RuleShape(False, issue=result.issues[0].message if result.issues else "unparsed")
    ast = result.ast
    if isinstance(ast, Compare) and isinstance(ast.left, Ref) and ast.left.kind == "calculation" and isinstance(ast.right, Num):
        return RuleShape(True, ast.left.name, ast.op, ast.right.value)
    return RuleShape(False, issue="rule expression is not of the form <CALC_id> <operator> <number>")


class DefinitionIndex:
    """In-memory index of definitions loaded from the store (exact-id dictionaries)."""

    def __init__(self, store: Store):
        self.calcs: dict[str, list[CalculationDefinition]] = {}
        self.filters: dict[str, list[ReusableFilter]] = {}
        self.ref_lists: dict[str, set[str]] = {}
        self.ref_list_sources: dict[str, list[str]] = {}
        for c in store.iter_records("calculation"):
            self.calcs.setdefault(c.definition_id, []).append(c)
        for f in store.iter_records("filter"):
            self.filters.setdefault(f.filter_id, []).append(f)
        for e in store.iter_records("reference_entry"):
            self.ref_lists.setdefault(e.list_id, set()).add(e.value)
            self.ref_list_sources.setdefault(e.list_id, []).append(e.source.ref_id)
        self._parsed: dict[str, ParseResult] = {}

    def calc(self, ident: str) -> Optional[CalculationDefinition]:
        found = self.calcs.get(ident)
        return found[0] if found else None

    def filt(self, ident: str) -> Optional[ReusableFilter]:
        found = self.filters.get(ident)
        return found[0] if found else None

    def parsed(self, kind: str, ident: str) -> Optional[ParseResult]:
        key = f"{kind}:{ident}"
        if key not in self._parsed:
            rec = self.calc(ident) if kind == "calculation" else self.filt(ident)
            if rec is None:
                return None
            self._parsed[key] = parse(rec.expression)
        return self._parsed[key]

    def definitions(self) -> Definitions:
        return Definitions(
            calculation=lambda i: (self.calc(i).expression if self.calc(i) else None),
            filter=lambda i: (self.filt(i).expression if self.filt(i) else None),
            reference_list=lambda i: self.ref_lists.get(i),
        )


@dataclass
class DependencyEdge:
    from_id: str
    to_id: str
    to_kind: str
    depth: int  # 1 = direct
    field: str
    source_ref: Optional[str]
    resolved: bool


@dataclass
class DependencyReport:
    root_id: str
    root_kind: str
    edges: list[DependencyEdge] = field(default_factory=list)
    missing: list[DependencyEdge] = field(default_factory=list)
    cycles: list[list[str]] = field(default_factory=list)
    unsupported: list[dict[str, Any]] = field(default_factory=list)

    @property
    def direct(self) -> list[DependencyEdge]:
        return [e for e in self.edges if e.depth == 1]

    @property
    def indirect(self) -> list[DependencyEdge]:
        return [e for e in self.edges if e.depth > 1]

    def ids(self, kind: Optional[str] = None) -> list[str]:
        out: list[str] = []
        for e in self.edges:
            if (kind is None or e.to_kind == kind) and e.to_id not in out:
                out.append(e.to_id)
        return out

    def to_dict(self) -> dict[str, Any]:
        def edge(e: DependencyEdge) -> dict[str, Any]:
            return {
                "from": e.from_id, "to": e.to_id, "kind": e.to_kind, "depth": e.depth,
                "direct": e.depth == 1, "field": e.field, "source_ref": e.source_ref, "resolved": e.resolved,
            }
        return {
            "root": self.root_id,
            "root_kind": self.root_kind,
            "direct": [edge(e) for e in self.direct],
            "indirect": [edge(e) for e in self.indirect],
            "missing": [edge(e) for e in self.missing],
            "cycles": self.cycles,
            "unsupported_syntax": self.unsupported,
        }


def _rule_refs(rule: ComplianceRule) -> list[tuple[str, str, str]]:
    """(id, kind, field) references declared by a rule's configuration and expression."""
    refs: list[tuple[str, str, str]] = []
    if rule.calculation_field:
        refs.append((rule.calculation_field, id_kind(rule.calculation_field), "calculation_field"))
    if rule.security_filter:
        if is_filter_reference(rule.security_filter):
            refs.append((rule.security_filter.strip(), "filter", "security_filter"))
        else:
            for r in parse(rule.security_filter).ids():
                refs.append((r, id_kind(r), "security_filter"))
    for r in parse(rule.expression).ids():
        if (r, id_kind(r), "calculation_field") not in refs:
            refs.append((r, id_kind(r), "expression"))
    return refs


def resolve_rule_dependencies(rule: ComplianceRule, index: DefinitionIndex) -> DependencyReport:
    report = DependencyReport(root_id=rule.rule_id, root_kind="rule")
    if rule.security_filter and not is_filter_reference(rule.security_filter):
        res = parse(rule.security_filter)
        if not res.supported:
            report.unsupported.append({"id": rule.rule_id, "field": "security_filter", "message": res.issues[0].message})
    res = parse(rule.expression)
    if rule.expression and not res.supported:
        report.unsupported.append({"id": rule.rule_id, "field": "expression", "message": res.issues[0].message})
    seen_edges: set[tuple[str, str]] = set()
    for ident, kind, fld in _rule_refs(rule):
        _walk(rule.rule_id, ident, kind, fld, 1, (rule.rule_id,), index, report, seen_edges, rule.source.ref_id)
    return report


def resolve_definition_dependencies(ident: str, index: DefinitionIndex) -> DependencyReport:
    kind = id_kind(ident)
    report = DependencyReport(root_id=ident, root_kind=kind)
    pr = index.parsed(kind, ident) if kind in ("calculation", "filter") else None
    if pr is None:
        report.missing.append(DependencyEdge(ident, ident, kind, 0, "root", None, False))
        return report
    rec = index.calc(ident) if kind == "calculation" else index.filt(ident)
    if not pr.supported:
        report.unsupported.append({"id": ident, "field": "expression", "message": pr.issues[0].message if pr.issues else "unparsed"})
    seen: set[tuple[str, str]] = set()
    for child in pr.ids():
        _walk(ident, child, id_kind(child), "expression", 1, (ident,), index, report, seen, rec.source.ref_id if rec else None)
    return report


def _walk(
    parent: str, ident: str, kind: str, fld: str, depth: int, path: tuple[str, ...],
    index: DefinitionIndex, report: DependencyReport, seen: set[tuple[str, str]], parent_ref: Optional[str],
) -> None:
    if ident in path:
        cycle = list(path[path.index(ident):]) + [ident]
        if cycle not in report.cycles:
            report.cycles.append(cycle)
        return
    if (parent, ident) in seen:
        return
    seen.add((parent, ident))
    if kind == "calculation":
        rec = index.calc(ident)
    elif kind == "filter":
        rec = index.filt(ident)
    elif kind == "reference_list":
        present = ident in index.ref_lists
        edge = DependencyEdge(parent, ident, kind, depth, fld, parent_ref, present)
        report.edges.append(edge)
        if not present:
            report.missing.append(edge)
        return
    else:  # raw data field or unknown
        report.edges.append(DependencyEdge(parent, ident, kind, depth, fld, parent_ref, kind == "field"))
        return
    edge = DependencyEdge(parent, ident, kind, depth, fld, parent_ref, rec is not None)
    report.edges.append(edge)
    if rec is None:
        report.missing.append(edge)
        return
    pr = index.parsed(kind, ident)
    assert pr is not None
    if not pr.supported:
        report.unsupported.append({"id": ident, "field": "expression", "message": pr.issues[0].message if pr.issues else "unparsed"})
    for child in pr.ids():
        _walk(ident, child, id_kind(child), "expression", depth + 1, path + (ident,), index, report, seen, rec.source.ref_id)


# --------------------------------------------------------- relationship rebuild
def discover_relationships(store: Store) -> Iterable[tuple[str, str, str, str, str, Optional[str], str]]:
    """Yield relationship edges ``(from_type, from_id, to_kind, to_id, kind, field, source_ref)``."""
    for rule in store.iter_records("rule"):
        ref = rule.source.ref_id
        for ident, kind, fld in _rule_refs(rule):
            rel = {"calculation_field": "USES_CALCULATION", "security_filter": "USES_FILTER"}.get(fld, "REFERENCES")
            if fld == "security_filter" and kind != "filter":
                rel = "REFERENCES"
            yield ("rule", rule.rule_id, kind, ident, rel, fld, ref)
    for rtype in ("calculation", "filter"):
        for rec in store.iter_records(rtype):
            pr = parse(rec.expression)
            rel = "DEPENDS_ON" if pr.supported else "REFERENCES_UNPARSED"
            for ident in pr.ids():
                yield (rtype, rec.record_id, id_kind(ident), ident, rel, "expression", rec.source.ref_id)
    for note in store.iter_records("note"):
        if note.rule_id:
            yield ("note", note.note_id, "rule", note.rule_id, "NOTE_FOR", "rule_id", note.source.ref_id)
        for m in sorted(set(MENTION_RE.findall(note.text or ""))):
            yield ("note", note.note_id, id_kind(m), m, "MENTIONS", "text", note.source.ref_id)
    for test in store.iter_records("test_result"):
        if test.rule_id:
            yield ("test_result", test.test_id, "rule", test.rule_id, "TESTS", "rule_id", test.source.ref_id)
    for chunk in store.iter_records("document_chunk"):
        for m in sorted(set(MENTION_RE.findall(chunk.text or ""))):
            yield ("document_chunk", chunk.record_id, id_kind(m), m, "MENTIONS", "text", chunk.source.ref_id)


def rebuild_relationships(store: Store) -> int:
    return store.replace_relationships(list(discover_relationships(store)))


DEPENDENCY_KINDS = ("USES_CALCULATION", "USES_FILTER", "REFERENCES", "DEPENDS_ON")


def rules_using_definition(store: Store, index: DefinitionIndex, ident: str, include_indirect: bool = True) -> list[dict[str, Any]]:
    """Rules that use ``ident`` directly (relationship table) or indirectly (via resolved dependencies)."""
    out: dict[str, dict[str, Any]] = {}
    for rel in store.relationships_to(ident, DEPENDENCY_KINDS):
        if rel["from_type"] == "rule":
            out.setdefault(rel["from_id"], {"rule_id": rel["from_id"], "direct": True, "via": None,
                                             "field": rel["field"], "source_ref": rel["source_ref"]})
    if include_indirect:
        for rule in store.iter_records("rule"):
            if rule.rule_id in out:
                continue
            rep = resolve_rule_dependencies(rule, index)
            for e in rep.indirect:
                if e.to_id == ident:
                    out[rule.rule_id] = {"rule_id": rule.rule_id, "direct": False, "via": e.from_id,
                                         "field": e.field, "source_ref": rule.source.ref_id}
                    break
    return sorted(out.values(), key=lambda d: (not d["direct"], d["rule_id"]))


def unused_definitions(store: Store, index: DefinitionIndex) -> dict[str, list[str]]:
    used: set[str] = set()
    for rule in store.iter_records("rule"):
        used.update(resolve_rule_dependencies(rule, index).ids())
    return {
        "calculations": sorted(i for i in index.calcs if i not in used),
        "filters": sorted(i for i in index.filters if i not in used),
    }
