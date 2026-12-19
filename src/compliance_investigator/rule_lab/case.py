"""Deterministic, read-only view of one rule's case records.

Both the model-facing tools and the answer validator use this module, so a model claim is always checked against
the same computation the tools reported. Nothing here knows about particular rule IDs: the case is whatever the
ingested records link to the rule (by ``rule_id``, by portfolio coverage of a policy, or by the rule's dependency
closure).

All replays use the repository's simplified evaluator (``expressions.evaluator``). They are local checks over
fictional inputs, not results of any target compliance engine.
"""

from __future__ import annotations

import datetime as _dt
import re
from typing import Any, Optional

from ..expressions.dependencies import is_filter_reference, resolve_rule_dependencies, rule_shape, rules_using_definition
from ..expressions.evaluator import GROUP_FIELDS, RuleConfig, evaluate_rule
from ..expressions.parser import Ref, parse, walk
from ..ingestion.normalize import AGG_ALIASES, GROUP_ALIASES, normalize_header
from ..models.records import ComplianceRule, DictionaryTerm
from ..retrieval.applicability import assess_tests
from ..retrieval.service import RetrievalService
from ..storage.database import Store

# Configuration fields Rule Lab may propose to change. Everything else on the rule is preserved by construction.
EDITABLE_FIELDS = ("calculation_field", "security_filter", "aggregation", "grouping", "threshold")
# Field shown for a POSITION grouping: each position of the fictional feed is one security.
POSITION_FIELD = "FIELD_SECURITY_ID"
# Outcomes a recorded result can be compared with.
COMPARABLE = ("PASS", "BREACH")
CONFIG_NOTICE = ("Fictional Rule Lab configuration schema and pseudo-expressions over synthetic data. "
                 "This is not the syntax of any real compliance platform.")


def recorded_outcome(text: Optional[str]) -> Optional[str]:
    """PASS/BREACH/HOLD/ERROR from a recorded result's leading word; None when it states none of them."""
    if not text:
        return None
    word = re.split(r"[\s:;,.(]+", text.strip(), maxsplit=1)[0].upper()
    return {"PASS": "PASS", "PASSED": "PASS", "BREACH": "BREACH", "FAIL": "BREACH", "HOLD": "HOLD",
            "ERROR": "ERROR"}.get(word)


def canonical_grouping(value: Any) -> Optional[str]:
    """Evaluator grouping for a source grouping value (``SECURITY_ID`` -> POSITION); None when unknown."""
    if value is None:
        return None
    g = GROUP_ALIASES.get(normalize_header(str(value)))
    if g is not None:
        return g.value
    upper = str(value).strip().upper()
    return upper if upper in ("PORTFOLIO", "POSITION", *GROUP_FIELDS) else None


def canonical_aggregation(value: Any) -> Optional[str]:
    if value is None:
        return None
    a = AGG_ALIASES.get(normalize_header(str(value)))
    if a is not None:
        return a.value
    upper = str(value).strip().upper()
    return upper if upper in ("SUM", "MAX", "MIN", "AVG", "COUNT") else None


def grouping_field(grouping: str) -> Optional[str]:
    if grouping == "POSITION":
        return POSITION_FIELD
    return GROUP_FIELDS.get(grouping)


def _date(text: Optional[str]) -> Optional[_dt.date]:
    try:
        return _dt.date.fromisoformat(str(text)[:10]) if text else None
    except ValueError:
        return None


EFFECTIVE_STATUSES = {"IN_EFFECT", "EFFECTIVE", "ACTIVE", "CURRENT", "APPROVED", "FINAL", "ADOPTED"}
DRAFT_STATUSES = {"DRAFT", "PROPOSED", "PENDING", "UNDER_REVIEW", "IN_REVIEW"}
ENDED_STATUSES = {"WITHDRAWN", "SUPERSEDED", "RETIRED", "REVOKED", "EXPIRED", "REPEALED", "OBSOLETE"}


def effectiveness(status: Optional[str], effective_date: Optional[str],
                  on: Optional[_dt.date]) -> tuple[str, str]:
    """(state, reason). State is EFFECTIVE, NOT_YET_EFFECTIVE, DRAFT, ENDED or UNRESOLVED; anything that is not stated
    clearly is UNRESOLVED, never assumed effective."""
    st = normalize_header(status or "").upper()
    if not st:
        return "UNRESOLVED", "the policy states no status"
    if st in DRAFT_STATUSES:
        return "DRAFT", f"status {status}"
    if st in ENDED_STATUSES:
        return "ENDED", f"status {status}"
    if st not in EFFECTIVE_STATUSES:
        return "UNRESOLVED", f"status {status!r} is not a recognised effective status"
    eff = _date(effective_date)
    if eff is None:
        return "UNRESOLVED", f"status {status} but no valid effective date ({effective_date!r})"
    if on is None:
        return "UNRESOLVED", f"effective {eff.isoformat()}, but there is no policy date to judge it on"
    if eff > on:
        return "NOT_YET_EFFECTIVE", f"effective {eff.isoformat()}, after the policy date {on.isoformat()}"
    return "EFFECTIVE", f"status {status}, effective {eff.isoformat()}, on or before {on.isoformat()}"


class CaseError(LookupError):
    pass


class Case:
    def __init__(self, store: Store, retrieval: RetrievalService, rule_id: str, as_of: Optional[str] = None):
        self.store = store
        self.retrieval = retrieval
        self.rule_id = rule_id
        self.as_of = as_of
        records = retrieval.rule_records(rule_id)
        if not records:
            raise CaseError(f"no rule with exact identifier {rule_id}")
        self.rule: ComplianceRule = records[0]
        self.conflicting_records = len(records) > 1 and bool(retrieval.get_rule(rule_id).get("conflicting_fields"))
        self.shape = rule_shape(self.rule.expression)

    # ---------------------------------------------------------------- configuration
    def source_value(self, name: str) -> Any:
        """A configuration value as the source states it (``SECURITY_ID``, not the normalized ``POSITION``)."""
        if name in self.rule.original_values and name in ("grouping", "aggregation"):
            return self.rule.original_values[name]
        v = getattr(self.rule, name)
        return v.value if hasattr(v, "value") else v

    def configuration(self) -> dict[str, Any]:
        out = {f: self.source_value(f) for f in EDITABLE_FIELDS}
        out.update(expression=self.rule.expression, operator=self.shape.operator,
                   threshold_unit=self.source_value("threshold_unit"), portfolios=list(self.rule.portfolios),
                   status=self.source_value("status"), version=self.rule.version)
        return out

    def run_config(self, changes: Optional[dict[str, Any]] = None) -> RuleConfig:
        r = self.rule
        cfg = RuleConfig(
            calculation_field=r.calculation_field, security_filter=r.security_filter, operator=self.shape.operator,
            threshold=r.threshold if r.threshold is not None else self.shape.threshold,
            aggregation=r.aggregation.value if r.aggregation.value != "UNKNOWN" else "SUM",
            grouping=r.grouping.value if r.grouping.value != "UNKNOWN" else "PORTFOLIO")
        for k, v in (changes or {}).items():
            if k == "grouping":
                cfg.grouping = canonical_grouping(v) or str(v)
            elif k == "aggregation":
                cfg.aggregation = canonical_aggregation(v) or str(v)
            elif k == "threshold":
                cfg.threshold = float(v)
            else:
                setattr(cfg, k, v)
        return cfg

    def configuration_after(self, changes: dict[str, Any]) -> dict[str, Any]:
        after = self.configuration()
        after.update(changes)
        calc = after["calculation_field"]
        if self.shape.supported and ("threshold" in changes or "calculation_field" in changes):
            t = after["threshold"]
            after["expression"] = f"{calc} {self.shape.operator} {int(t) if float(t).is_integer() else t}"
        return after

    # ---------------------------------------------------------------------- records
    def dependency_ids(self) -> set[str]:
        dep = resolve_rule_dependencies(self.rule, self.retrieval.index).to_dict()
        return {e["to"] for part in ("direct", "indirect") for e in dep[part]}

    def definition_conflicts(self) -> list[dict[str, Any]]:
        """Definitions in the rule's dependency closure that have several records with different expressions (for
        example the same id imported from two datasets). A replay would silently depend on which one is used."""
        index = self.retrieval.index
        out = []
        for ident in sorted(i for i in self.dependency_ids() if i.startswith(("CALC_", "FILTER_"))):
            recs = index.calcs.get(ident, []) if ident.startswith("CALC_") else index.filters.get(ident, [])
            if len({(r.expression or "").strip() for r in recs}) > 1:
                out.append({"definition_id": ident, "occurrences": [
                    {"source_ref": r.source.ref_id, "expression": r.expression} for r in recs]})
        return out

    def tests(self) -> list[dict[str, Any]]:
        tests = self.store.records_where_json("test_result", "rule_id", self.rule_id, 200)
        notes = self.store.records_where_json("note", "rule_id", self.rule_id, 200)
        _, excluded = assess_tests(tests, self.rule, notes)
        reasons = {e.test_id: e.reason for e in excluded}
        return [{"record": t, "applicable": t.test_id not in reasons, "excluded_reason": reasons.get(t.test_id)}
                for t in sorted(tests, key=lambda t: (t.timestamp or "", t.test_id))]

    def test(self, test_id: str) -> Optional[dict[str, Any]]:
        return next((t for t in self.tests() if t["record"].test_id == test_id), None)

    def rule_notes(self) -> list[Any]:
        return self.store.records_where_json("note", "rule_id", self.rule_id, 200)

    def policy_date(self) -> dict[str, Any]:
        """The date on which policy effectiveness is judged, and where it came from.

        An explicit as-of date wins. Without one, the case's own date is used only when it is unambiguous: the date of
        the single dated recorded test under review (the day the result being questioned was observed). Otherwise the
        date is unresolved and no policy can validate a decision. The clock is never read."""
        if self.as_of:
            d = _date(self.as_of)
            if d is None or len(str(self.as_of)) != 10:
                return {"date": None, "source": f"the given as-of date {self.as_of!r} is not a valid YYYY-MM-DD date"}
            return {"date": d.isoformat(), "source": "explicit as-of date"}
        dated: dict[str, list[str]] = {}
        undated = []
        for t in self.tests():
            if not t["applicable"] or not t["record"].scenario_inputs:
                continue
            d = _date(t["record"].timestamp)
            if d is None:
                undated.append(t["record"].test_id)
            else:
                dated.setdefault(d.isoformat(), []).append(t["record"].test_id)
        if len(dated) == 1 and not undated:
            (d, ids), = dated.items()
            return {"date": d, "source": f"date of recorded test {', '.join(ids)} (no as-of date was given)"}
        if not dated and not undated:
            why = "there is no recorded test to date the case"
        elif undated:
            why = f"recorded test {', '.join(undated)} has no valid date"
        else:
            why = "recorded tests have different dates (" + "; ".join(f"{d}: {', '.join(i)}" for d, i in sorted(dated.items())) + ")"
        return {"date": None, "source": f"no as-of date was given and {why}"}

    def policies(self) -> list[dict[str, Any]]:
        """Policy records linked to the rule, or whose stated portfolio coverage includes the rule's portfolios, each
        with an explicit effectiveness status on :meth:`policy_date`. Only ``EFFECTIVE`` validates a decision."""
        mine = set(self.rule.portfolios)
        basis = self.policy_date()
        on = _date(basis["date"])
        out = []
        for n in self.store.iter_records("note"):
            if (n.category or "").upper() != "POLICY_DOC":
                continue
            covered = {p.strip() for p in re.split(r"[;,|]", str(n.extra.get("portfolios") or "")) if p.strip()}
            linked = n.rule_id == self.rule_id
            if not (linked or "ALL" in covered or (mine & covered)):
                continue
            state, reason = effectiveness(n.source_status, n.effective_date, on)
            out.append({"note": n, "linked_by": "rule_id" if linked else "portfolio coverage",
                        "authoritative": (n.authority or "").upper() == "AUTHORITATIVE",
                        "in_effect": state == "EFFECTIVE", "effective_status": state, "effective_reason": reason,
                        "policy_date": basis["date"]})
        return sorted(out, key=lambda p: p["note"].note_id)

    def dictionary(self) -> list[DictionaryTerm]:
        return list(self.store.iter_records("dictionary_term"))

    def known_fields(self) -> set[str]:
        """FIELD_ identifiers that exist for this case: used by its definitions or recorded test inputs, or defined in
        the data dictionary."""
        return self.used_fields() | {d.field for d in self.dictionary()}

    def used_fields(self) -> set[str]:
        """FIELD_ identifiers the rule's definitions or its recorded test inputs actually use."""
        fields = {i for i in self.dependency_ids() if i.startswith("FIELD_")}
        for t in self.tests():
            inputs = t["record"].scenario_inputs or {}
            fields |= {k for k in (inputs.get("portfolio") or {}) if k.startswith("FIELD_")}
            for p in inputs.get("positions") or []:
                fields |= {k for k in p if k.startswith("FIELD_")}
        return fields

    def scope_ids(self) -> set[str]:
        """Record identifiers that belong to this case. A citation outside this set is not evidence for it."""
        ids = {self.rule_id} | self.dependency_ids()
        ids |= {n.note_id for n in self.rule_notes()}
        ids |= {p["note"].note_id for p in self.policies()}
        ids |= {t["record"].test_id for t in self.tests()}
        ids |= self.used_fields()
        return ids

    # ----------------------------------------------------------------------- checks
    def validate_changes(self, changes: dict[str, Any]) -> list[str]:
        """Reasons a configuration change is not usable in this case (empty when it is)."""
        problems: list[str] = []
        index = self.retrieval.index
        known_fields = self.known_fields()
        for name, value in changes.items():
            if name not in EDITABLE_FIELDS:
                problems.append(f"'{name}' is not an editable configuration field of {self.rule_id} "
                                f"(editable: {', '.join(EDITABLE_FIELDS)}); data values cannot be set or inferred")
                continue
            if name == "grouping":
                g = canonical_grouping(value)
                if g is None:
                    problems.append(f"grouping {value!r} is not a grouping the configuration schema defines")
                elif g != "PORTFOLIO" and grouping_field(g) not in known_fields:
                    problems.append(f"grouping {value!r} needs {grouping_field(g)}, which this case does not have")
            elif name == "aggregation":
                if canonical_aggregation(value) is None:
                    problems.append(f"aggregation {value!r} is not an aggregation the configuration schema defines")
            elif name == "threshold":
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
                    problems.append(f"threshold {value!r} is not a number")
            elif name == "calculation_field":
                if not isinstance(value, str) or index.calc(value) is None:
                    problems.append(f"calculation {value!r} is not a defined calculation")
            elif name == "security_filter":
                if not isinstance(value, str) or not value.strip():
                    problems.append("security_filter must be a FILTER_ identifier or an expression")
                elif is_filter_reference(value):
                    if index.filt(value.strip()) is None:
                        problems.append(f"filter {value!r} is not a defined filter")
                else:
                    pr = parse(value)
                    if not pr.supported:
                        problems.append(f"security_filter uses unsupported syntax: {pr.issues[0].message}")
                    else:
                        for node in walk(pr.ast):
                            if isinstance(node, Ref) and node.kind == "field" and node.name not in known_fields:
                                problems.append(f"security_filter references {node.name}, which this case does not have")
                            elif isinstance(node, Ref) and node.kind == "filter" and index.filt(node.name) is None:
                                problems.append(f"security_filter references undefined filter {node.name}")
                            elif isinstance(node, Ref) and node.kind == "calculation" and index.calc(node.name) is None:
                                problems.append(f"security_filter references undefined calculation {node.name}")
        return problems

    def replay(self, test_id: str, changes: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Replay a recorded test's inputs on the current configuration, or with ``changes`` applied."""
        changes = dict(changes or {})
        t = self.test(test_id)
        if t is None:
            return {"ok": False, "error": f"test {test_id} is not linked to {self.rule_id}"}
        rec = t["record"]
        if not rec.scenario_inputs:
            return {"ok": False, "error": f"test {test_id} has no structured inputs to replay"}
        problems = self.validate_changes(changes)
        if problems:
            return {"ok": False, "error": "; ".join(problems)}
        conflicts = self.definition_conflicts()
        if conflicts:
            return {"ok": False, "definition_conflicts": conflicts,
                    "error": "conflicting definitions in the rule's dependencies: "
                             + "; ".join(f"{c['definition_id']} has {len(c['occurrences'])} records with different "
                                         "expressions" for c in conflicts)
                             + ". No replay is run, because the result would depend on which record is used."}
        ev = evaluate_rule(self.run_config(changes), rec.scenario_inputs, self.retrieval.index.definitions())
        positions = {str(p.get("position_id", f"P{i + 1}")): p for i, p in enumerate(rec.scenario_inputs.get("positions") or [])}
        missing = []
        for line in ev.trace:
            m = re.match(r"HOLD: (\S+) is missing \(needed by ([^)]+)\)", line)
            if m:
                for pid in [p.strip() for p in m.group(2).split(",")]:
                    missing.append({"field": m.group(1), "position_id": pid,
                                    "security_id": positions.get(pid, {}).get(POSITION_FIELD)})
        actual, expected = recorded_outcome(rec.actual_result), recorded_outcome(rec.expected_result)
        out_of_scope = [line.split(":")[0] for line in ev.trace if "out of scope" in line]
        return {
            "ok": True, "rule_id": self.rule_id, "test_id": test_id, "test_applicable": t["applicable"],
            "test_excluded_reason": t["excluded_reason"],
            "configuration": "current" if not changes else "with changes", "changes": changes,
            "outcome": ev.outcome,
            "groups": [{"group": g.key, "value": None if g.value is None else round(g.value, 10),
                        "result": None if g.compliant is None else ("PASS" if g.compliant else "BREACH"),
                        "positions": g.positions,
                        "contributions": [[pid, round(v, 10)] for pid, v in g.contributions]} for g in ev.groups],
            "in_scope_positions": ev.selected_positions, "out_of_scope_positions": out_of_scope,
            "missing_inputs": missing, "error": ev.error if ev.outcome == "ERROR" else None,
            "recorded_expected": rec.expected_result, "recorded_actual": rec.actual_result,
            # a recorded result counts only when it states PASS or BREACH; a missing result or a recorded error is
            # not something a local replay can reproduce
            "recorded_actual_comparable": actual in COMPARABLE,
            "matches_recorded_actual": (ev.outcome == actual) if actual in COMPARABLE else None,
            "matches_recorded_expected": (ev.outcome == expected) if expected in COMPARABLE else None,
            "trace": ev.trace, "evaluator": "simplified local evaluator over fictional inputs; not the target engine",
        }

    def impact(self, target: str) -> dict[str, Any]:
        """Whether changing ``target`` (a configuration field or a definition id) is confined to this rule."""
        deps = sorted(i for i in self.dependency_ids() if i.startswith(("CALC_", "FILTER_")))
        if target in EDITABLE_FIELDS:
            shared = []
            for d in deps:
                users = [u["rule_id"] for u in rules_using_definition(self.store, self.retrieval.index, d)
                         if u["rule_id"] != self.rule_id]
                if users:
                    shared.append({"definition_id": d, "other_rules": sorted(set(users))})
            return {"ok": True, "target": target, "kind": "rule configuration field", "rule_local": True,
                    "stored_on": self.rule_id, "rules_affected": [self.rule_id],
                    "shared_definitions_left_unchanged": shared,
                    "basis": f"'{target}' is stored on {self.rule_id} itself; changing it does not edit any shared "
                             "definition, so other rules keep their configuration and results."}
        if target.startswith(("CALC_", "FILTER_")):
            users = sorted({u["rule_id"] for u in rules_using_definition(self.store, self.retrieval.index, target)})
            if not users and target not in deps:
                return {"ok": False, "error": f"{target} is not used by {self.rule_id} or any other rule"}
            return {"ok": True, "target": target, "kind": "shared definition", "rule_local": users == [self.rule_id],
                    "stored_on": target, "rules_affected": users,
                    "basis": f"{target} is a definition; editing it changes every rule that uses it directly or "
                             "indirectly."}
        return {"ok": False, "error": f"{target!r} is neither an editable configuration field "
                                      f"({', '.join(EDITABLE_FIELDS)}) nor a CALC_/FILTER_ definition"}
