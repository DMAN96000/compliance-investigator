"""Small deterministic evaluator for the supported expression subset.

This walks the parsed AST; it never calls ``eval`` or executes source text.
It exists to compute *synthetic* validation scenarios and to reproduce
synthetic test records. It is NOT equivalent to any real compliance
calculation engine and its results must never be presented as such.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .parser import (
    BinOp,
    Bool,
    BoolOp,
    Call,
    Compare,
    InList,
    Neg,
    Node,
    Not,
    Num,
    Ref,
    Str,
    parse,
)

MAX_DEPTH = 32

GROUP_FIELDS = {
    "ISSUER": "FIELD_ISSUER_ID",
    "SECTOR": "FIELD_SECTOR",
    "COUNTRY": "FIELD_COUNTRY",
}


class EvaluationError(Exception):
    pass


@dataclass
class Definitions:
    """Resolvers for definitions referenced from expressions (supplied by the caller)."""

    calculation: Callable[[str], Optional[str]]  # id -> expression text (None if missing)
    filter: Callable[[str], Optional[str]]
    reference_list: Callable[[str], Optional[set[str]]]

    _cache: dict[str, Node] = field(default_factory=dict)

    def ast_for(self, kind: str, ident: str) -> Node:
        key = f"{kind}:{ident}"
        if key in self._cache:
            return self._cache[key]
        text = self.calculation(ident) if kind == "calculation" else self.filter(ident)
        if text is None:
            raise EvaluationError(f"{kind} definition {ident} is not available")
        result = parse(text)
        if not result.supported:
            raise EvaluationError(f"{kind} {ident} uses unsupported syntax: {result.issues[0].message}")
        self._cache[key] = result.ast  # type: ignore[assignment]
        return result.ast  # type: ignore[return-value]


def evaluate(node: Node, values: dict[str, Any], defs: Definitions, _stack: tuple[str, ...] = ()) -> Any:
    if len(_stack) > MAX_DEPTH:
        raise EvaluationError("maximum definition depth exceeded")
    if isinstance(node, Num):
        return node.value
    if isinstance(node, Str):
        return node.value
    if isinstance(node, Bool):
        return node.value
    if isinstance(node, Ref):
        if node.kind == "field":
            if node.name not in values or values[node.name] is None:
                raise EvaluationError(f"scenario does not provide {node.name}")
            return values[node.name]
        if node.kind in ("calculation", "filter"):
            if node.name in _stack:
                raise EvaluationError("circular definition: " + " -> ".join(_stack + (node.name,)))
            return evaluate(defs.ast_for(node.kind, node.name), values, defs, _stack + (node.name,))
        raise EvaluationError(f"{node.name} cannot be used as a value")
    if isinstance(node, Neg):
        return -_num(evaluate(node.operand, values, defs, _stack))
    if isinstance(node, BinOp):
        a = _num(evaluate(node.left, values, defs, _stack))
        b = _num(evaluate(node.right, values, defs, _stack))
        if node.op == "+":
            return a + b
        if node.op == "-":
            return a - b
        if node.op == "*":
            return a * b
        if b == 0:
            raise EvaluationError("division by zero")
        return a / b
    if isinstance(node, Call):
        args = [_num(evaluate(a, values, defs, _stack)) for a in node.args]
        return {"ABS": lambda: abs(args[0]), "MIN": lambda: min(args), "MAX": lambda: max(args)}[node.func]()
    if isinstance(node, Compare):
        a = evaluate(node.left, values, defs, _stack)
        b = evaluate(node.right, values, defs, _stack)
        return _compare(node.op, a, b)
    if isinstance(node, InList):
        a = evaluate(node.operand, values, defs, _stack)
        if isinstance(node.values, Ref):
            members = defs.reference_list(node.values.name)
            if members is None:
                raise EvaluationError(f"reference list {node.values.name} is not available")
            result = str(a) in members
        else:
            result = a in [evaluate(v, values, defs, _stack) for v in node.values]
        return (not result) if node.negated else result
    if isinstance(node, BoolOp):
        if node.op == "AND":
            return all(_bool(evaluate(o, values, defs, _stack)) for o in node.operands)
        return any(_bool(evaluate(o, values, defs, _stack)) for o in node.operands)
    if isinstance(node, Not):
        return not _bool(evaluate(node.operand, values, defs, _stack))
    raise EvaluationError(f"unsupported node {type(node).__name__}")  # pragma: no cover


def _num(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise EvaluationError(f"expected a number, got {v!r}")
    return float(v)


def _bool(v: Any) -> bool:
    if not isinstance(v, bool):
        raise EvaluationError(f"expected a boolean, got {v!r}")
    return v


def _compare(op: str, a: Any, b: Any) -> bool:
    if op in ("==", "!="):
        eq = a == b
        return eq if op == "==" else not eq
    a, b = _num(a), _num(b)
    return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]


# ------------------------------------------------------------- rule evaluation
@dataclass
class RuleConfig:
    """The evaluable part of a rule configuration."""

    calculation_field: Optional[str]
    security_filter: Optional[str]  # FILTER_ id, inline expression, or None (all positions)
    operator: Optional[str]
    threshold: Optional[float]
    aggregation: str = "SUM"
    grouping: str = "PORTFOLIO"


@dataclass
class GroupResult:
    key: str
    value: Optional[float]
    positions: list[str]
    compliant: Optional[bool]


@dataclass
class RuleEvaluation:
    outcome: str  # PASS | BREACH | NO_POSITIONS_IN_SCOPE | ERROR
    groups: list[GroupResult] = field(default_factory=list)
    selected_positions: list[str] = field(default_factory=list)
    error: Optional[str] = None

    def summary(self) -> str:
        if self.outcome == "ERROR":
            return f"ERROR ({self.error})"
        parts = []
        for g in self.groups:
            val = "n/a" if g.value is None else f"{g.value:,.4g}" if abs(g.value) < 1000 else f"{g.value:,.0f}"
            parts.append(f"{g.key}={val}{'' if g.compliant is None else (' ok' if g.compliant else ' BREACH')}")
        sel = len(self.selected_positions)
        return f"{self.outcome} [{'; '.join(parts) or 'no groups'}] ({sel} position(s) in scope)"


def _filter_ast(security_filter: Optional[str]) -> Optional[Node]:
    if not security_filter:
        return None
    text = security_filter.strip()
    if text.startswith("FILTER_") and " " not in text:
        return Ref("filter", text)
    result = parse(text)
    if not result.supported:
        raise EvaluationError(f"security filter uses unsupported syntax: {result.issues[0].message}")
    return result.ast


def evaluate_rule(config: RuleConfig, scenario: dict[str, Any], defs: Definitions) -> RuleEvaluation:
    try:
        if not config.calculation_field:
            raise EvaluationError("rule has no calculation field")
        if config.operator is None or config.threshold is None:
            raise EvaluationError("rule has no evaluable operator/threshold")
        portfolio = dict(scenario.get("portfolio", {}))
        positions = scenario.get("positions", [])
        filt = _filter_ast(config.security_filter)
        calc = Ref("calculation", config.calculation_field)
        selected: list[tuple[str, dict[str, Any]]] = []
        for i, pos in enumerate(positions):
            pid = str(pos.get("position_id", f"P{i + 1}"))
            values = {**portfolio, **pos}
            if filt is None or _bool(evaluate(filt, values, defs)):
                selected.append((pid, values))
        groups: dict[str, list[tuple[str, float]]] = {}
        if config.grouping == "PORTFOLIO":
            groups["PORTFOLIO"] = []
        for pid, values in selected:
            if config.grouping == "PORTFOLIO":
                key = "PORTFOLIO"
            elif config.grouping == "POSITION":
                key = pid
            elif config.grouping in GROUP_FIELDS:
                key = str(values.get(GROUP_FIELDS[config.grouping]))
            else:
                raise EvaluationError(f"unsupported grouping {config.grouping}")
            groups.setdefault(key, []).append((pid, _num(evaluate(calc, values, defs))))
        results: list[GroupResult] = []
        for key, items in groups.items():
            nums = [v for _, v in items]
            agg = config.aggregation
            if agg == "SUM":
                value: Optional[float] = sum(nums)
            elif agg == "COUNT":
                value = float(len(nums))
            elif not nums:
                value = None
            elif agg == "MAX":
                value = max(nums)
            elif agg == "MIN":
                value = min(nums)
            elif agg == "AVG":
                value = sum(nums) / len(nums)
            else:
                raise EvaluationError(f"unsupported aggregation {agg}")
            compliant = None if value is None else _compare(config.operator, value, config.threshold)
            results.append(GroupResult(key, value, [p for p, _ in items], compliant))
        if not selected and config.grouping != "PORTFOLIO":
            outcome = "NO_POSITIONS_IN_SCOPE"
        elif any(g.compliant is False for g in results):
            outcome = "BREACH"
        else:
            outcome = "PASS"
        return RuleEvaluation(outcome=outcome, groups=results, selected_positions=[p for p, _ in selected])
    except EvaluationError as exc:
        return RuleEvaluation(outcome="ERROR", error=str(exc))
