"""Convert mapped raw rows into validated domain records.

Principles:
* Identifiers are kept exactly as text. An identifier that arrives as a number
  (e.g. an Excel numeric cell) is converted without a decimal point and flagged,
  because leading zeros may already have been lost in the source.
* Numbers are parsed conservatively ("250,000,000", "5%", "0.05"); the original
  text is kept in ``original_values`` whenever it differs from the parsed form.
* Enumerations map through explicit alias tables. Unknown values become
  ``UNKNOWN`` with a warning; they are never guessed.
* Missing values stay missing.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from pydantic import ValidationError

from ..models.records import (
    RECORD_CLASSES,
    Aggregation,
    Grouping,
    SourceRef,
    TestOutcome,
    Unit,
    WorkflowStatus,
)
from .mapping import normalize_header

IDENTIFIER_FIELDS = {
    "rule_id", "note_id", "definition_id", "filter_id", "test_id", "list_id",
    "calculation_field", "security_filter", "superseded_by", "portfolio",
}
LIST_FIELDS = {"portfolios", "declared_dependencies", "declared_references", "supersedes"}
FLOAT_FIELDS = {"threshold"}
JSON_FIELDS = {"scenario_inputs"}

STATUS_ALIASES = {
    "draft": WorkflowStatus.DRAFT,
    "in_draft": WorkflowStatus.DRAFT,
    "pending": WorkflowStatus.PENDING,
    "pending_review": WorkflowStatus.PENDING,
    "awaiting_approval": WorkflowStatus.PENDING,
    "configured": WorkflowStatus.CONFIGURED,
    "active": WorkflowStatus.ACTIVE,
    "live": WorkflowStatus.ACTIVE,
    "approved": WorkflowStatus.ACTIVE,
    "active_tested": WorkflowStatus.ACTIVE,
    "approved_tested": WorkflowStatus.ACTIVE,
    "rejected": WorkflowStatus.REJECTED,
    "blocked": WorkflowStatus.BLOCKED,
    "on_hold": WorkflowStatus.BLOCKED,
}
UNIT_ALIASES = {
    "currency": Unit.CURRENCY, "ccy": Unit.CURRENCY, "amount": Unit.CURRENCY, "base_currency": Unit.CURRENCY,
    "absolute": Unit.CURRENCY,
    "percent": Unit.PERCENT, "pct": Unit.PERCENT, "percentage": Unit.PERCENT,
    "ratio": Unit.RATIO, "fraction": Unit.RATIO, "decimal": Unit.RATIO,
    "bps": Unit.BPS, "basis_points": Unit.BPS,
    "count": Unit.COUNT, "number": Unit.COUNT,
    "days": Unit.DAYS,
    "boolean": Unit.BOOLEAN, "flag": Unit.BOOLEAN,
}
AGG_ALIASES = {
    "sum": Aggregation.SUM, "total": Aggregation.SUM,
    "max": Aggregation.MAX, "maximum": Aggregation.MAX,
    "min": Aggregation.MIN, "minimum": Aggregation.MIN,
    "avg": Aggregation.AVG, "average": Aggregation.AVG, "mean": Aggregation.AVG,
    "count": Aggregation.COUNT,
}
GROUP_ALIASES = {
    "portfolio": Grouping.PORTFOLIO, "fund": Grouping.PORTFOLIO, "account": Grouping.PORTFOLIO,
    "issuer": Grouping.ISSUER, "per_issuer": Grouping.ISSUER, "issuer_id": Grouping.ISSUER,
    "sector": Grouping.SECTOR, "industry": Grouping.SECTOR,
    "country": Grouping.COUNTRY,
    "position": Grouping.POSITION, "security": Grouping.POSITION, "security_id": Grouping.POSITION,
}
OUTCOME_ALIASES = {
    "pass": TestOutcome.PASS, "passed": TestOutcome.PASS, "ok": TestOutcome.PASS, "success": TestOutcome.PASS,
    "fail": TestOutcome.FAIL, "failed": TestOutcome.FAIL, "failure": TestOutcome.FAIL,
    "error": TestOutcome.ERROR, "errored": TestOutcome.ERROR,
}
ENUM_FIELDS = {
    "status": (STATUS_ALIASES, WorkflowStatus.UNKNOWN),
    "threshold_unit": (UNIT_ALIASES, Unit.UNKNOWN),
    "unit": (UNIT_ALIASES, Unit.UNKNOWN),
    "aggregation": (AGG_ALIASES, Aggregation.UNKNOWN),
    "grouping": (GROUP_ALIASES, Grouping.UNKNOWN),
    "outcome": (OUTCOME_ALIASES, TestOutcome.UNKNOWN),
}

_NUMBER = re.compile(r"^[+-]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?([eE][+-]?\d+)?$")


def parse_number(value: Any) -> tuple[Optional[float], Optional[str]]:
    """Return (number, problem). Accepts thousands separators; rejects anything ambiguous."""
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, f"boolean {value!r} is not a number"
    if isinstance(value, (int, float)):
        return float(value), None
    text = str(value).strip().replace("\u00a0", "")
    if text.endswith("%"):
        return None, f"value {text!r} carries a percent sign; record the unit in the unit field instead"
    if _NUMBER.match(text):
        return float(text.replace(",", "")), None
    return None, f"cannot parse {text!r} as a number"


def _identifier(value: Any, field: str, warnings: list[str]) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        warnings.append(f"{field}: boolean value {value!r} used as identifier")
        return str(value)
    if isinstance(value, (int, float)):
        text = str(int(value)) if float(value).is_integer() else str(value)
        warnings.append(
            f"{field}: identifier {text!r} was stored as a number in the source; leading zeros may have been lost there"
        )
        return text
    text = str(value)
    if text != text.strip():
        warnings.append(f"{field}: surrounding whitespace removed from identifier {text!r}")
        text = text.strip()
    return text


def _split_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in re.split(r"[;,|]", str(value)) if p.strip()]


def normalize_row(
    record_type: str,
    mapped: dict[str, str],
    values: dict[str, Any],
    source: SourceRef,
) -> tuple[Optional[Any], list[str], Optional[str]]:
    """Build one record. Returns (record or None, warnings, rejection reason)."""
    warnings: list[str] = []
    data: dict[str, Any] = {}
    original: dict[str, Any] = {}
    for norm_field, src in mapped.items():
        raw = values.get(src)
        if raw is None:
            continue
        if norm_field in IDENTIFIER_FIELDS:
            ident = _identifier(raw, norm_field, warnings)
            if ident is not None:
                data[norm_field] = ident
                if ident != raw:
                    original[norm_field] = raw
        elif norm_field in FLOAT_FIELDS:
            num, problem = parse_number(raw)
            if problem:
                warnings.append(f"{norm_field}: {problem}; left empty")
                original[norm_field] = raw
            else:
                data[norm_field] = num
                if not isinstance(raw, (int, float)):
                    original[norm_field] = raw
        elif norm_field in ENUM_FIELDS:
            aliases, unknown = ENUM_FIELDS[norm_field]
            key = normalize_header(str(raw))
            enum_value = aliases.get(key)
            if enum_value is None:
                try:
                    enum_value = type(unknown)(str(raw).strip().upper())
                except ValueError:
                    enum_value = unknown
                    warnings.append(f"{norm_field}: unrecognized value {raw!r}; recorded as {unknown.value}")
            data[norm_field] = enum_value
            if str(raw) != enum_value.value:
                original[norm_field] = raw
        elif norm_field in LIST_FIELDS:
            data[norm_field] = _split_list(raw)
        elif norm_field in JSON_FIELDS:
            if isinstance(raw, dict):
                data[norm_field] = raw
            else:
                try:
                    parsed = json.loads(str(raw))
                except json.JSONDecodeError as exc:
                    warnings.append(f"{norm_field}: not valid JSON ({exc.msg}); left empty")
                    original[norm_field] = raw
                    continue
                if isinstance(parsed, dict):
                    data[norm_field] = parsed
                else:
                    warnings.append(f"{norm_field}: JSON is not an object; left empty")
                    original[norm_field] = raw
        else:
            data[norm_field] = str(raw) if not isinstance(raw, str) else raw
            if not isinstance(raw, str):
                original[norm_field] = raw

    mapped_sources = set(mapped.values())
    extra = {k: v for k, v in values.items() if k not in mapped_sources and v is not None}

    cls = RECORD_CLASSES[record_type]
    try:
        record = cls(source=source, extra=extra, original_values=original, **data)
    except ValidationError as exc:
        missing = [".".join(str(p) for p in e["loc"]) for e in exc.errors() if e["type"] == "missing"]
        if missing:
            return None, warnings, f"missing required field(s): {', '.join(missing)}"
        first = exc.errors()[0]
        return None, warnings, f"invalid value for {'.'.join(str(p) for p in first['loc'])}: {first['msg']}"
    return record, warnings, None
