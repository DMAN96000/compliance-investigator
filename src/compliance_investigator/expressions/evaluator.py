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
    to_text,
)

MAX_DEPTH = 32

GROUP_FIELDS = {
    "ISSUER": "FIELD_ISSUER_ID",
    "SECTOR": "FIELD_SECTOR",
    "COUNTRY": "FIELD_COUNTRY",
}


class EvaluationError(Exception):
    pass


class MissingInput(EvaluationError):
    """A field the calculation needs is absent from the scenario. Nothing is assumed in its place."""

    def __init__(self, field_name: str):
        super().__init__(f"scenario does not provide {field_name}")
        self.field = field_name


# Portfolio-level fields (the NAV and total market value denominators) are read only from the scenario's
# portfolio inputs. A copy on a position never stands in for a missing portfolio value, and a copy that
# differs from the portfolio value is a conflict (HOLD), so one position cannot change the denominator.
PORTFOLIO_FIELD_PREFIX = "FIELD_PORTFOLIO_"


def _portfolio_scoped(name: str) -> bool:
    return isinstance(name, str) and name.startswith(PORTFOLIO_FIELD_PREFIX)


class _ReadTracking(dict):
    """The values one position is evaluated with; records which fields the formula and filter actually read."""

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.read: set[str] = set()

    def __contains__(self, key: object) -> bool:
        if isinstance(key, str):
            self.read.add(key)
        return super().__contains__(key)

    def __getitem__(self, key: str) -> Any:
        self.read.add(key)
        return super().__getitem__(key)


# Outcomes that carry no PASS/BREACH result: an error, or a hold for missing inputs.
NOT_EVALUATED = ("ERROR", "HOLD")
# A group value this close to the threshold (relative) is treated as equal to it, so binary floating point
# cannot turn an exact boundary into a breach (70,000 / 1,000,000 * 100 is 7.000000000000001).
THRESHOLD_TOLERANCE = 1e-9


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
                raise MissingInput(node.name)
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


def _at_threshold(value: float, threshold: float) -> bool:
    return abs(value - threshold) <= THRESHOLD_TOLERANCE * max(1.0, abs(threshold))


def _compare_threshold(op: str, value: float, threshold: float) -> bool:
    """Threshold comparison in which a value at the threshold (within floating-point tolerance) is equal to it."""
    if _at_threshold(value, threshold):
        return op in ("<=", ">=", "==")
    return _compare(op, value, threshold)


def _n(v: Any) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return repr(v)
    if float(v).is_integer():
        return f"{v:,.0f}"
    return f"{round(v, 10):,.10g}"


def _expand(node: Node, defs: "Definitions", depth: int = 0) -> Node:
    """Inline referenced calculations so the trace shows the formula down to input fields."""
    if depth > MAX_DEPTH:
        raise EvaluationError("maximum definition depth exceeded")
    if isinstance(node, Ref) and node.kind == "calculation":
        return _expand(defs.ast_for("calculation", node.name), defs, depth + 1)
    if isinstance(node, BinOp):
        return BinOp(node.op, _expand(node.left, defs, depth), _expand(node.right, defs, depth))
    if isinstance(node, Neg):
        return Neg(_expand(node.operand, defs, depth))
    if isinstance(node, Call):
        return Call(node.func, tuple(_expand(a, defs, depth) for a in node.args))
    return node


def _substitute(node: Node, values: dict[str, Any]) -> str:
    """The expanded formula with each input field replaced by its scenario value."""
    if isinstance(node, Ref) and node.kind == "field":
        v = values.get(node.name)
        return _n(v)
    if isinstance(node, BinOp):
        from .parser import _PREC  # precedence table of the canonical renderer
        def side(n: Node, prec: int) -> str:
            text = _substitute(n, values)
            return f"({text})" if isinstance(n, BinOp) and _PREC[n.op] < prec else text
        p = _PREC[node.op]
        return f"{side(node.left, p)} {node.op} {side(node.right, p + 1)}"
    if isinstance(node, Neg):
        return "-" + _substitute(node.operand, values)
    if isinstance(node, Call):
        return f"{node.func}({', '.join(_substitute(a, values) for a in node.args)})"
    return to_text(node)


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
    contributions: list[tuple[str, float]] = field(default_factory=list)  # (position id, calculated value)


@dataclass
class RuleEvaluation:
    outcome: str  # PASS | BREACH | NO_POSITIONS_IN_SCOPE | HOLD (missing inputs) | ERROR
    groups: list[GroupResult] = field(default_factory=list)
    selected_positions: list[str] = field(default_factory=list)
    error: Optional[str] = None
    missing_inputs: list[str] = field(default_factory=list)
    conflicting_inputs: list[str] = field(default_factory=list)  # portfolio-level fields a position contradicts
    # Audit trail: each input substituted into the formula, each group's aggregation and the comparison.
    trace: list[str] = field(default_factory=list)

    def summary(self) -> str:
        if self.outcome == "ERROR":
            return f"ERROR ({self.error})"
        if self.outcome == "HOLD":
            why = ([f"missing input: {', '.join(self.missing_inputs)}"] if self.missing_inputs else []) + (
                [f"conflicting input: {', '.join(self.conflicting_inputs)}"] if self.conflicting_inputs else [])
            return f"HOLD ({'; '.join(why)}; no result is computed)"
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


def _same(a: Any, b: Any) -> bool:
    """Equal values; numbers compare numerically (1000000 and 1000000.0 are the same NAV)."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return float(a) == float(b)
    return a == b


def _blank(value: Any) -> bool:
    """A grouping key that names nothing: absent, null, empty or whitespace-only. Such a position is a missing
    input (HOLD), never its own unnamed group. Named keys are used exactly as supplied."""
    return value is None or (isinstance(value, str) and not value.strip())


def evaluate_rule(config: RuleConfig, scenario: dict[str, Any], defs: Definitions) -> RuleEvaluation:
    trace: list[str] = []
    try:
        if not config.calculation_field:
            raise EvaluationError("rule has no calculation field")
        if config.operator is None or config.threshold is None:
            raise EvaluationError("rule has no evaluable operator/threshold")
        portfolio = dict(scenario.get("portfolio", {}))
        positions = scenario.get("positions", [])
        filt = _filter_ast(config.security_filter)
        calc = Ref("calculation", config.calculation_field)
        formula = _expand(calc, defs)
        group_field = GROUP_FIELDS.get(config.grouping)
        if config.grouping not in ("PORTFOLIO", "POSITION") and group_field is None:
            raise EvaluationError(f"unsupported grouping {config.grouping}")
        trace.append(f"{config.calculation_field} = {to_text(formula)}")
        selected: list[tuple[str, str, float]] = []  # (position id, group key, value)
        missing: dict[str, list[str]] = {}
        conflicts: dict[str, list[str]] = {}  # field -> trace notes
        ignored: dict[str, list[str]] = {}    # portfolio-level field -> positions whose copy was not used
        for i, pos in enumerate(positions):
            pid = str(pos.get("position_id", f"P{i + 1}"))
            # ordinary fields: the position's value wins, as before; portfolio-level fields: the portfolio's only
            values = _ReadTracking({**portfolio, **{k: v for k, v in pos.items() if not _portfolio_scoped(k)}})
            try:
                if filt is not None and not _bool(evaluate(filt, values, defs)):
                    trace.append(f"{pid}: out of scope (security filter {config.security_filter} is false)")
                    continue
                if group_field is not None and _blank(values.get(group_field)):
                    raise MissingInput(group_field)
                value = _num(evaluate(calc, values, defs))
            except MissingInput as exc:
                missing.setdefault(exc.field, []).append(pid)
                continue
            finally:
                for k in sorted(values.read):
                    if not _portfolio_scoped(k) or k not in pos:
                        continue
                    if k in portfolio and portfolio[k] is not None and not _same(pos[k], portfolio[k]):
                        conflicts.setdefault(k, []).append(
                            f"{pid} gives {_n(pos[k]) if isinstance(pos[k], (int, float)) else repr(pos[k])}, "
                            f"the portfolio gives {_n(portfolio[k]) if isinstance(portfolio[k], (int, float)) else repr(portfolio[k])}")
                    elif k not in portfolio or portfolio[k] is None:
                        ignored.setdefault(k, []).append(pid)
            key = "PORTFOLIO" if config.grouping == "PORTFOLIO" else pid if config.grouping == "POSITION" else str(values[group_field])
            selected.append((pid, key, value))
            where = f" [{group_field}={key}]" if group_field else ""
            trace.append(f"{pid}{where}: {_substitute(formula, values)} = {_n(value)}")
        if missing or conflicts:
            for fld, pids in sorted(missing.items()):
                note = (f"; the position-level value on {', '.join(ignored[fld])} is not used, because portfolio-level "
                        f"fields come only from the portfolio inputs" if fld in ignored else "")
                trace.append(f"HOLD: {fld} is missing (needed by {', '.join(pids)}){note}; no value is assumed and "
                             "no result is computed")
            for fld, notes in sorted(conflicts.items()):
                trace.append(f"HOLD: {fld} conflicts ({'; '.join(notes)}); a portfolio-level field must have one value, "
                             "so no result is computed")
            why = ", ".join(sorted(missing) + sorted(conflicts))
            return RuleEvaluation(outcome="HOLD", missing_inputs=sorted(missing), conflicting_inputs=sorted(conflicts),
                                  trace=trace, error=f"missing or conflicting input: {why}")
        groups: dict[str, list[tuple[str, float]]] = {}
        if config.grouping == "PORTFOLIO":
            groups["PORTFOLIO"] = []
        for pid, key, value in selected:
            groups.setdefault(key, []).append((pid, value))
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
            compliant = None if value is None else _compare_threshold(config.operator, value, config.threshold)
            results.append(GroupResult(key, value, [p for p, _ in items], compliant, list(items)))
            label = "portfolio" if key == "PORTFOLIO" else f"{config.grouping.lower()} {key}"
            if value is None:
                trace.append(f"{label}: no positions; no value")
                continue
            parts = ", ".join(f"{p} {_n(v)}" for p, v in items)
            note = " (equal within floating-point tolerance)" if _at_threshold(value, config.threshold) and value != config.threshold else ""
            trace.append(f"{label}: {agg}({parts}) = {_n(value)}; passes if {_n(value)} {config.operator} {_n(config.threshold)}"
                         f"{note} -> {'PASS' if compliant else 'BREACH'}")
            if config.grouping not in ("POSITION",) and len(items) > 1 and agg in ("SUM", "MAX"):
                alone = [(p, v, _compare_threshold(config.operator, v, config.threshold)) for p, v in items]
                trace.append(f"  for comparison, each position alone: " + ", ".join(
                    f"{p} {_n(v)} {'within' if ok else 'outside'} the limit" for p, v, ok in alone)
                    + f" (the rule tests the {config.grouping.lower()} total)")
        if not selected and config.grouping != "PORTFOLIO":
            outcome = "NO_POSITIONS_IN_SCOPE"
        elif any(g.compliant is False for g in results):
            outcome = "BREACH"
        else:
            outcome = "PASS"
        return RuleEvaluation(outcome=outcome, groups=results, selected_positions=[p for p, _, _ in selected], trace=trace)
    except EvaluationError as exc:
        return RuleEvaluation(outcome="ERROR", error=str(exc), trace=trace)
