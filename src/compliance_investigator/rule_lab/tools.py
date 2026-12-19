"""Read-only tools offered to the Rule Lab model, and the register of what they returned.

The model chooses which tools to call. It gets the existing allowlisted retrieval tools (exact lookups,
dependencies, notes, tests, keyword search, source rows) plus four deterministic tools bound to the rule under
investigation:

- ``get_applicable_policies``: policy records linked to the rule or covering its portfolios, with authority and
  whether each is in effect on the explicit as-of date;
- ``get_field_definitions``: data-dictionary entries for a field and whether the case has that field;
- ``replay_test``: replays a recorded test's inputs on the current configuration or on a what-if configuration
  change, returning an executed local check (``CHK<n>``);
- ``assess_change_impact``: whether changing a configuration field or definition is confined to this rule
  (``IMP<n>``).

There is no write, SQL, code, filesystem or network tool. A what-if change can only alter configuration fields;
it cannot supply or alter data values, so missing inputs cannot be filled in. Every identifier a tool returns is
recorded, so the validator can tell a retrieved citation from an invented one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Optional

from ..agents.base import ToolCall, ToolResult, ToolSpec
from ..agents.tools import TOOL_DEFINITIONS, IDENT, ToolArgumentError, _ident, _schema, validate_arguments, wrap_untrusted
from .case import EDITABLE_FIELDS, Case

RETRIEVAL_TOOLS = (
    "get_rule", "get_rule_configuration", "get_rule_notes", "get_test_results", "get_definition",
    "get_definition_dependencies", "get_rule_dependencies", "find_rules_using_definition", "find_similar_rules",
    "compare_rules", "search_rule_descriptions", "search_notes", "get_source_record",
)
_ID_KEYS = {"rule_id", "note_id", "test_id", "definition_id", "filter_id", "field", "to", "root", "check_id",
            "impact_id", "rule_id_a", "rule_id_b", "record_id"}
_ID_VALUE = re.compile(r"^[A-Za-z][A-Za-z0-9_\-]{0,79}$")


@dataclass
class _Tool:
    spec: ToolSpec
    run: Callable[[dict[str, Any]], Any]


class RuleLabTools:
    def __init__(self, case: Case):
        self.case = case
        self.retrieval = case.retrieval
        self.log: list[dict[str, Any]] = []
        self.retrieved: dict[str, str] = {}  # identifier -> first tool call that returned it
        self.checks: dict[str, dict[str, Any]] = {}  # CHK<n> -> replay result
        self.impacts: dict[str, dict[str, Any]] = {}  # IMP<n> -> impact result
        self.tools: dict[str, _Tool] = {}
        for name in RETRIEVAL_TOOLS:
            t = TOOL_DEFINITIONS[name]
            self.tools[name] = _Tool(t.spec, lambda a, _t=t: _t.run(self.retrieval, a))
        change_props = {
            "grouping": {"type": "string", "maxLength": 40, "pattern": IDENT.pattern,
                         "description": "what-if grouping value, e.g. ISSUER_ID"},
            "aggregation": {"type": "string", "maxLength": 20, "pattern": IDENT.pattern, "description": "what-if aggregation"},
            "threshold": {"type": "number", "minimum": 0, "maximum": 1e15, "description": "what-if threshold"},
            "security_filter": {"type": "string", "maxLength": 200, "description": "what-if FILTER_ id or filter expression"},
            "calculation_field": {"type": "string", "maxLength": 80, "pattern": IDENT.pattern,
                                  "description": "what-if CALC_ id"},
        }
        own = [
            ("get_applicable_policies",
             f"Policy records for {case.rule_id}: linked to it or covering its portfolios, with authority, status, "
             "effective date and whether each is in effect on the investigation's as-of date.",
             _schema({}, []), lambda a: self._policies()),
            ("get_field_definitions", "Data-dictionary entries for one FIELD_ identifier and whether this case has it.",
             _schema({"field_name": _ident("exact FIELD_ identifier")}, ["field_name"]),
             lambda a: self._field(a["field_name"])),
            ("replay_test",
             f"Replay a recorded test of {case.rule_id} with the simplified local evaluator: on the current "
             "configuration (no other arguments) or with what-if configuration changes. Returns an executed check "
             "CHK<n> with groups, missing inputs and the formula trace. Data values cannot be changed.",
             _schema({"test_id": _ident("exact test identifier"), **change_props}, ["test_id"]),
             lambda a: self._replay(a)),
            ("assess_change_impact",
             f"Whether changing a configuration field of {case.rule_id} ({', '.join(EDITABLE_FIELDS)}) or a "
             "CALC_/FILTER_ definition affects other rules. Returns IMP<n>.",
             _schema({"target": _ident("configuration field name or CALC_/FILTER_ identifier")}, ["target"]),
             lambda a: self._impact(a["target"])),
        ]
        for name, desc, schema, run in own:
            self.tools[name] = _Tool(ToolSpec(name, desc, schema), run)

    # ------------------------------------------------------------------ own tools
    def _policies(self) -> dict[str, Any]:
        out = []
        for p in self.case.policies():
            n = p["note"]
            out.append({"note_id": n.note_id, "text": n.text, "authority": n.authority, "status": n.source_status,
                        "effective_date": n.effective_date, "linked_by": p["linked_by"],
                        "portfolios": n.extra.get("portfolios"), "in_effect": p["in_effect"],
                        "effective_status": p["effective_status"], "effective_reason": p["effective_reason"],
                        "source_ref": n.source.ref_id})
        basis = self.case.policy_date()
        return {"rule_id": self.case.rule_id, "rule_portfolios": self.case.rule.portfolios,
                "policy_date": basis["date"], "policy_date_source": basis["source"], "policies": out,
                "basis": "only effective_status EFFECTIVE (a recognised effective status and an effective date on or before "
                         "policy_date) can support a decision; draft, ended, future or unresolved policies cannot"}

    def _field(self, name: str) -> dict[str, Any]:
        terms = [d for d in self.case.dictionary() if d.field == name]
        return {"field": name, "known_in_case": name in self.case.known_fields(),
                "definitions": [{"term": d.term, "description": d.description, "source_ref": d.source.ref_id}
                                for d in terms]}

    def _replay(self, args: dict[str, Any]) -> dict[str, Any]:
        changes = {k: v for k, v in args.items() if k != "test_id"}
        result = self.case.replay(args["test_id"], changes)
        if not result.get("ok"):
            return result
        cid = f"CHK{len(self.checks) + 1}"
        result = {"check_id": cid, **result}
        self.checks[cid] = result
        return result

    def _impact(self, target: str) -> dict[str, Any]:
        result = self.case.impact(target)
        if not result.get("ok"):
            return result
        iid = f"IMP{len(self.impacts) + 1}"
        result = {"impact_id": iid, **result}
        self.impacts[iid] = result
        return result

    # ------------------------------------------------------------------ registry
    def specs(self) -> list[ToolSpec]:
        return [t.spec for t in self.tools.values()]

    def _harvest(self, payload: Any, call_name: str) -> None:
        if isinstance(payload, dict):
            for k, v in payload.items():
                if k in _ID_KEYS and isinstance(v, str) and _ID_VALUE.match(v) and (k != "field" or v.startswith("FIELD_")):
                    self.retrieved.setdefault(v, call_name)
                else:
                    self._harvest(v, call_name)
        elif isinstance(payload, list):
            for v in payload:
                self._harvest(v, call_name)

    def execute(self, call: ToolCall) -> ToolResult:
        tool = self.tools.get(call.name)
        if tool is None:
            self.log.append({"tool": call.name, "ok": False, "error": "not allowlisted"})
            return ToolResult(call.call_id, f"Error: tool '{call.name}' is not available.", is_error=True)
        try:
            args = validate_arguments(tool.spec, call.arguments)
            payload = tool.run(args)
        except ToolArgumentError as exc:
            self.log.append({"tool": call.name, "ok": False, "error": str(exc)})
            return ToolResult(call.call_id, f"Error: invalid arguments: {exc}", is_error=True)
        except Exception as exc:  # reported to the model, never raised into the loop
            self.log.append({"tool": call.name, "ok": False, "error": type(exc).__name__})
            return ToolResult(call.call_id, f"Error: tool failed ({type(exc).__name__}).", is_error=True)
        label = f"{call.name}#{len(self.log) + 1}"
        self._harvest(payload, label)
        entry: dict[str, Any] = {"tool": call.name, "ok": True, "arguments": args}
        if isinstance(payload, dict) and payload.get("check_id"):
            entry["check_id"] = payload["check_id"]
        if isinstance(payload, dict) and payload.get("impact_id"):
            entry["impact_id"] = payload["impact_id"]
        if isinstance(payload, dict) and payload.get("ok") is False:
            entry["refused"] = payload.get("error")
        self.log.append(entry)
        return ToolResult(call.call_id, wrap_untrusted(payload))

    def check_ids(self) -> list[str]:
        return list(self.checks)

    def describe(self, ident: str) -> Optional[str]:
        return self.retrieved.get(ident)
