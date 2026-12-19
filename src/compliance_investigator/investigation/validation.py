"""Validation scenarios that distinguish competing configurations.

Given the current rule configuration and one or more alternative
configurations (candidate corrections or hypotheses), this module:

1. re-runs recorded test inputs, when a test record carries them, and
2. builds a small synthetic portfolio from the filters' own constraints and
   searches a bounded grid of position sizes for a scenario in which the
   configurations produce different outcomes.

All numbers come from the supported-subset evaluator (``expressions.evaluator``).
It is not a real compliance engine; the generated scenario is a proposal for
the analyst to run in the target engine.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Optional

from ..expressions.dependencies import DefinitionIndex, is_filter_reference
from ..expressions.evaluator import NOT_EVALUATED, Definitions, RuleConfig, RuleEvaluation, evaluate_rule
from ..expressions.parser import BoolOp, Compare, InList, Node, Num, Ref, Str, parse, walk
from ..models.investigation import ScenarioOutcome
from .requirements import canonical_threshold

NAV = 1_000_000_000.0
TMV = 1_250_000_000.0
DEFAULT_CATEGORICAL = {
    "FIELD_ASSET_CLASS": ("EQUITY", ["EQUITY", "BOND", "DERIVATIVE", "CASH", "FUND"]),
    "FIELD_ISSUER_TYPE": ("CORPORATE", ["CORPORATE", "GOVERNMENT"]),
    "FIELD_RATING_BUCKET": ("IG", ["IG", "HY"]),
    "FIELD_REGION": ("NA", ["NA", "EU", "EM"]),
    "FIELD_SECTOR": ("INDUST", ["TECH", "ENERGY", "FIN", "INDUST"]),
    "FIELD_COUNTRY": ("US", ["US", "CA", "GB"]),
}
DEFAULT_NUMERIC = {"FIELD_DELTA": 1.0, "FIELD_DAYS_TO_LIQUIDATE": 2.0, "FIELD_SHARES_OUTSTANDING": 100_000_000.0}
GRID = (1.0, 0.9, 1.1, 0.5, 2.0, 0.25, 4.0)


@dataclass
class NamedConfig:
    label: str
    description: str
    config: RuleConfig
    unit: Optional[str] = None  # threshold unit of this configuration


def _filter_ast(security_filter: Optional[str], index: DefinitionIndex) -> Optional[Node]:
    if not security_filter:
        return None
    if is_filter_reference(security_filter):
        pr = index.parsed("filter", security_filter.strip())
        return pr.ast if pr is not None and pr.supported else None
    pr = parse(security_filter)
    return pr.ast if pr.supported else None


def _field_literals(asts: list[Node], index: DefinitionIndex) -> tuple[dict[str, list[Any]], dict[str, list[Any]]]:
    """Collect literal values per field (in-scope candidates and out-of-scope values)."""
    inside: dict[str, list[Any]] = {}
    outside: dict[str, list[Any]] = {}

    def add(d: dict[str, list[Any]], k: str, v: Any) -> None:
        if v not in d.setdefault(k, []):
            d[k].append(v)

    stack = list(asts)
    seen_filters: set[str] = set()
    while stack:
        ast = stack.pop()
        for node in walk(ast):
            if isinstance(node, Ref) and node.kind == "filter" and node.name not in seen_filters:
                seen_filters.add(node.name)
                pr = index.parsed("filter", node.name)
                if pr is not None and pr.supported:
                    stack.append(pr.ast)  # type: ignore[arg-type]
            if isinstance(node, Compare) and isinstance(node.left, Ref) and node.left.kind == "field":
                if isinstance(node.right, Str):
                    add(inside if node.op == "==" else outside, node.left.name, node.right.value)
                elif isinstance(node.right, Num):
                    v = node.right.value
                    good = {">": v + 1, ">=": v, "<": v - 1, "<=": v, "==": v, "!=": v + 1}[node.op]
                    bad = {">": v - 1, ">=": v - 1, "<": v + 1, "<=": v + 1, "==": v + 1, "!=": v}[node.op]
                    add(inside, node.left.name, good)
                    add(outside, node.left.name, bad)
            if isinstance(node, InList) and isinstance(node.operand, Ref) and isinstance(node.values, tuple):
                for lit in node.values:
                    if isinstance(lit, (Str, Num)):
                        add(outside if node.negated else inside, node.operand.name, lit.value)
    return inside, outside


def build_positions(configs: list[NamedConfig], index: DefinitionIndex) -> Optional[list[dict[str, Any]]]:
    """Prototype positions: a base in-scope position, a same-issuer twin, one-field variants, and a control."""
    asts = [a for a in (_filter_ast(c.config.security_filter, index) for c in configs) if a is not None]
    inside, outside = _field_literals(asts, index)
    if any(isinstance(n, Ref) and n.kind == "reference_list" for a in asts for n in walk(a)):
        return None  # cannot synthesize membership of unknown reference lists
    base: dict[str, Any] = {}
    for fld, (default, _) in DEFAULT_CATEGORICAL.items():
        base[fld] = inside.get(fld, [default])[0]
    for fld, vals in inside.items():
        base.setdefault(fld, vals[0])
    for fld, v in DEFAULT_NUMERIC.items():
        base.setdefault(fld, v)
    base["FIELD_ISSUER_ID"] = "ISS_A"
    positions = [dict(base, position_id="P1"), dict(base, position_id="P2")]  # same-issuer twin
    n = 3
    for fld in sorted(set(inside) | set(outside)):
        values = [v for v in inside.get(fld, [])[1:]]
        for v in outside.get(fld, []):
            if v not in values and v != base.get(fld):
                values.append(v)
        if fld in DEFAULT_CATEGORICAL:
            for v in DEFAULT_CATEGORICAL[fld][1]:
                if v != base.get(fld) and v not in values and v not in inside.get(fld, []):
                    values.append(v)
                    break
        for v in values[:3]:
            positions.append(dict(base, **{fld: v}, position_id=f"P{n}", FIELD_ISSUER_ID=f"ISS_{chr(64 + n)}"))
            n += 1
    return positions


def _anchor_amount(configs: list[NamedConfig]) -> Optional[float]:
    """Pick a position size so that metrics land near the thresholds being compared.

    Alternatives are consulted before the current configuration, because the
    current threshold may itself be the defect (e.g. mis-scaled).
    """
    for c in configs[1:] + configs[:1]:
        canon = canonical_threshold(c.config.threshold, c.unit) if c.unit else None
        if canon is None:
            continue
        kind, value = canon
        if kind == "RELATIVE":
            return value * NAV
        if kind == "CURRENCY":
            return value
    return None


def _size(positions: list[dict[str, Any]], amount: float, scale: float) -> list[dict[str, Any]]:
    out = copy.deepcopy(positions)
    for i, p in enumerate(out):
        if i < 2:  # base and twin
            mv, notional = 0.6 * amount, (0.8 * amount if i == 0 else -0.4 * amount)
        else:
            mv, notional = 0.5 * amount, 0.5 * amount
        p["FIELD_POSITION_VALUE"] = round(mv * scale, 2)
        p["FIELD_NOTIONAL"] = round(notional * scale, 2)
        p.setdefault("FIELD_SHARES_HELD", round(0.6 * scale * 10_000_000, 2))
    return out


def run_configs(configs: list[NamedConfig], scenario: dict[str, Any], defs: Definitions) -> list[tuple[NamedConfig, RuleEvaluation]]:
    return [(c, evaluate_rule(c.config, scenario, defs)) for c in configs]


def _signature(ev: RuleEvaluation) -> tuple:
    """Observable outcome: overall result and per-group compliance."""
    return (ev.outcome, tuple((g.key, g.compliant) for g in ev.groups))


def _value_signature(ev: RuleEvaluation) -> tuple:
    """Observable outcome including the reported values (used when outcomes coincide)."""
    return _signature(ev) + (tuple(None if g.value is None else round(g.value, 6) for g in ev.groups),)


def search_discriminating_scenario(
    configs: list[NamedConfig], index: DefinitionIndex
) -> Optional[tuple[dict[str, Any], list[tuple[NamedConfig, RuleEvaluation]]]]:
    """Bounded grid search for a scenario where configurations disagree."""
    positions = build_positions(configs, index)
    amount = _anchor_amount(configs)
    if positions is None or amount is None or amount <= 0:
        return None
    defs = index.definitions()
    best = None
    for scale in GRID:
        scenario = {"portfolio": {"FIELD_PORTFOLIO_NAV": NAV, "FIELD_PORTFOLIO_TOTAL_MV": TMV},
                    "positions": _size(positions, amount, scale)}
        results = run_configs(configs, scenario, defs)
        # the current configuration may be unevaluable (e.g. missing filter); alternatives must evaluate
        if any(ev.outcome in NOT_EVALUATED for _, ev in results[1:]):
            continue
        distinct = (len({_signature(ev) for _, ev in results}), len({_value_signature(ev) for _, ev in results}))
        if best is None or distinct > best[0]:
            best = (distinct, scenario, results)
        if distinct[0] == len(configs):
            break
    if best is None:
        return None
    return best[1], best[2]


def outcomes(results: list[tuple[NamedConfig, RuleEvaluation]]) -> list[ScenarioOutcome]:
    return [ScenarioOutcome(label=c.label, configuration=c.description, outcome=ev.outcome, detail=ev.summary(),
                            calculation=list(ev.trace), missing_inputs=list(ev.missing_inputs),
                            conflicting_inputs=list(ev.conflicting_inputs))
            for c, ev in results]


def is_discriminating(results: list[tuple[NamedConfig, RuleEvaluation]]) -> bool:
    """True when every evaluable configuration yields a distinguishable observable result
    (different outcome, or the same outcome with different reported values)."""
    sigs = [_value_signature(ev) for _, ev in results if ev.outcome not in NOT_EVALUATED]
    return len(sigs) >= 2 and len(set(sigs)) == len(sigs)


def outcome_distinct(results: list[tuple[NamedConfig, RuleEvaluation]]) -> bool:
    sigs = [_signature(ev) for _, ev in results if ev.outcome not in NOT_EVALUATED]
    return len(sigs) >= 2 and len(set(sigs)) == len(sigs)


def check_scenarios(data: Any) -> list[dict[str, Any]]:
    """Validate analyst-supplied synthetic scenarios: ``{"scenarios": [{scenario_id, description?, portfolio, positions}]}``.

    Values are kept exactly as supplied (they are shown verbatim in the report). Nothing is filled in: a
    missing field stays missing and the evaluator reports a HOLD for it."""
    items = data.get("scenarios") if isinstance(data, dict) else data
    if not isinstance(items, list) or not items:
        raise ValueError("scenarios must be a non-empty list (or an object with a 'scenarios' list)")
    seen: set[str] = set()
    out = []
    for i, sc in enumerate(items, start=1):
        where = f"scenario #{i}"
        if not isinstance(sc, dict):
            raise ValueError(f"{where} is not an object")
        sid = sc.get("scenario_id")
        if not isinstance(sid, str) or not sid.strip():
            raise ValueError(f"{where} needs a non-empty scenario_id")
        if sid in seen:
            raise ValueError(f"duplicate scenario_id {sid!r}")
        seen.add(sid)
        unknown = sorted(set(sc) - {"scenario_id", "description", "portfolio", "positions"})
        if unknown:
            raise ValueError(f"{sid}: unknown keys {unknown}")
        portfolio = sc.get("portfolio", {})
        positions = sc.get("positions")
        if not isinstance(portfolio, dict):
            raise ValueError(f"{sid}: portfolio must be an object")
        if not isinstance(positions, list) or not positions:
            raise ValueError(f"{sid}: positions must be a non-empty list")
        pids: set[str] = set()
        for j, pos in enumerate(positions, start=1):
            if not isinstance(pos, dict) or not isinstance(pos.get("position_id"), str) or not pos["position_id"]:
                raise ValueError(f"{sid}: position #{j} needs a position_id")
            if pos["position_id"] in pids:
                raise ValueError(f"{sid}: duplicate position_id {pos['position_id']!r}")
            pids.add(pos["position_id"])
        for k, val in list(portfolio.items()) + [(k, val) for p in positions for k, val in p.items()]:
            if isinstance(val, (dict, list)):
                raise ValueError(f"{sid}: {k} must be a single value")
        out.append({"scenario_id": sid, "description": str(sc.get("description") or ""),
                    "portfolio": dict(portfolio), "positions": [dict(p) for p in positions]})
    return out
