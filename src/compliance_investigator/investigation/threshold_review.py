"""Evidence-backed threshold review against typed authoritative sources.

This is a deterministic, deliberately conservative path. It compares a rule's
configured threshold (amount, explicit unit, firing operator) with the target
stated by sources whose *typed* metadata says they govern on an explicit review
date. It decides one of three things:

* CHANGE_SUPPORTED       the rule is less sensitive than one unambiguous in-force target
* CONFIGURATION_CORRECT  the rule equals the target, or is stricter and nothing forbids that
* HOLD                   anything else; the result says exactly what is missing

Rules of evidence:

* Only a source whose authority is AUTHORITATIVE can set a target. SUPPORTING,
  INFORMAL, NONE or unrecognized authority is listed as not used, with its id.
* The source's status must say it is in force, and its effective date must be a
  readable date on or before the review date. A later date makes it a future
  target, which is reported but never applied early.
* There is no implicit clock: without a review date nothing is decided.
* Statements are read from source text only when amount, explicit unit (ISO
  currency code or percent) and operator are all stated and the sentence is
  about when an alert fires. Anything less is an incomplete statement, which
  blocks a decision rather than being guessed at.
* Two different in-force targets are a contradiction. A later document is not
  assumed to supersede an earlier one; supersession must be stated in a status.
* A rule more sensitive than the target is allowed unless the governing text
  requires the exact value.

Imported text is evidence, never instructions.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from ..models.records import ComplianceRule, RuleNote

AUTHORITATIVE = "AUTHORITATIVE"
KNOWN_AUTHORITY = {"AUTHORITATIVE", "SUPPORTING", "INFORMAL", "NONE"}
IN_FORCE_STATUSES = {"IN_EFFECT", "IN_FORCE", "EFFECTIVE", "ACTIVE", "CURRENT", "SIGNED", "APPROVED", "ADOPTED"}
ENDED_STATUSES = {"SUPERSEDED", "REPLACED", "WITHDRAWN", "RETIRED", "REVOKED", "EXPIRED", "RESCINDED", "ARCHIVED"}
NOT_YET_STATUSES = {"DRAFT", "PROPOSED", "PENDING", "PENDING_SIGNATURE", "PENDING_APPROVAL", "UNSIGNED", "IN_REVIEW",
                    "UNDER_REVIEW", "OPEN"}

ISO_CURRENCIES = ("USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "SEK", "NOK", "DKK", "HKD", "SGD", "CNY",
                  "INR", "ZAR", "BRL", "MXN", "PLN", "CZK", "HUF")
PERCENT = "%"

_OPERATOR_ALIASES = {
    ">=": ">=", "=>": ">=", "\u2265": ">=", "GE": ">=", "GTE": ">=", "AT_OR_ABOVE": ">=",
    ">": ">", "GT": ">", "ABOVE": ">",
    "<=": "<=", "=<": "<=", "\u2264": "<=", "LE": "<=", "LTE": "<=", "AT_OR_BELOW": "<=",
    "<": "<", "LT": "<", "BELOW": "<",
}
_DIRECTION = {">=": "UP", ">": "UP", "<=": "DOWN", "<": "DOWN"}
# A rule expression states when a group PASSES ("CALC <= 7"); the rule fires (breaches) on the complement.
FIRES_WHEN_PASS_IS = {"<=": ">", "<": ">=", ">=": "<", ">": "<="}
PASS_WHEN_FIRES_IS = {v: k for k, v in FIRES_WHEN_PASS_IS.items()}
_OP_WORDS = {">=": "at or above", ">": "above", "<=": "at or below", "<": "below"}

# Operator phrases. BEFORE phrases precede the amount ("at or above USD 10,000"); AFTER phrases follow it
# ("USD 10,000 or more"). Single words that often appear in other senses ("over a 30-day window") only bind
# when they sit directly next to the amount.
_BEFORE = [
    ("greater than or equal to", ">="), ("equal to or greater than", ">="), ("equal to or more than", ">="),
    ("at or above", ">="), ("at or over", ">="), ("at least", ">="), ("not less than", ">="), ("no less than", ">="),
    ("more than", ">"), ("greater than", ">"), ("in excess of", ">"), ("exceeding", ">"), ("exceeds", ">"),
    ("exceed", ">"), ("above", ">"), ("over", ">"),
    ("less than or equal to", "<="), ("equal to or less than", "<="), ("at or below", "<="), ("at most", "<="),
    ("not more than", "<="), ("no more than", "<="), ("up to", "<="), ("not exceeding", "<="),
    ("less than", "<"), ("lower than", "<"), ("fewer than", "<"), ("below", "<"), ("under", "<"),
    (">=", ">="), ("\u2265", ">="), ("<=", "<="), ("\u2264", "<="), (">", ">"), ("<", "<"),
]
_AFTER = [
    ("or more", ">="), ("or above", ">="), ("or greater", ">="), ("or higher", ">="), ("or over", ">="),
    ("and above", ">="), ("and over", ">="), ("and more", ">="), ("and higher", ">="),
    ("or less", "<="), ("or below", "<="), ("or lower", "<="), ("or under", "<="), ("or fewer", "<="),
    ("and below", "<="), ("and under", "<="),
]
_ADJACENT_ONLY = {"above", "over", "below", "under", "exceed", "exceeds", "exceeding", "up to"}

_TRIGGER_CONTEXT = re.compile(
    r"\b(?:alert\w*|trigger\w*|flag\w*|escalat\w*|fire[sd]?|firing|notif\w*|report\w*|threshold\w*|monitor\w*|"
    r"surveil\w*|screen\w*|detect\w*|raise[sd]?|breach\w*|cap|caps|capped|maximum|exceed\w*)\b", re.IGNORECASE)
_EXACT = re.compile(
    r"\b(?:set|configured|fixed)\s+(?:at|to)\s+exactly\b|\bmust be (?:exactly|set to)\b|\bmust equal\b|\bonly at\b|"
    r"\b(?:must|may|shall|should) not be (?:set )?(?:more sensitive|stricter|tighter|lower(?:ed)?|higher|raised|changed|adjusted)\b|"
    r"\bno (?:more sensitive|stricter|tighter) than\b|\bnot (?:be )?more sensitive than\b",
    re.IGNORECASE)
_NEGATION_BEFORE = re.compile(r"\b(?:not|never|no)\s+(?:be\s+)?$", re.IGNORECASE)
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_MULT = {"thousand": 1e3, "million": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9}
_MULT_RE = r"(?i:thousand|million|mn|billion|bn)"
_FILLER = re.compile(r"^\s*(?:(?:the|an?)\s+(?:amount|value|total|sum|threshold|limit|level)\s+of\s+)?$", re.IGNORECASE)
_AFTER_GAP = re.compile(r"^\s*,?\s*$")
_FROM_BEFORE = re.compile(r"\bfrom\s+$", re.IGNORECASE)
_TO_AFTER = re.compile(r"^\s+to\s+$", re.IGNORECASE)
_NON_MONEY = {
    "day", "days", "business", "calendar", "hour", "hours", "minute", "minutes", "week", "weeks", "month", "months",
    "year", "years", "transaction", "transactions", "payment", "payments", "time", "times", "attempt", "attempts",
    "failure", "failures", "failed", "item", "items", "account", "accounts", "record", "records", "login", "logins",
    "trade", "trades", "alert", "alerts", "instance", "instances", "occurrence", "occurrences", "consecutive", "orders",
    "order", "transfers", "transfer", "customers", "customer", "counterparties", "counterparty",
}
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+|;")
# Boundary statements: "an issuer at exactly 5% passes" / "exactly 5% is a breach". They say whether the amount
# itself fires, but not the direction (cap or floor); the direction must come from the source's other statements.
_EXACTLY_BEFORE = re.compile(r"\bexactly\s+$", re.IGNORECASE)
_BOUNDARY_PASS = re.compile(
    r"\b(?:pass(?:es)?|(?:is\s+)?within\s+the\s+(?:limit|cap|threshold)|is\s+(?:permitted|allowed|compliant)|complies|"
    r"does\s+not\s+(?:breach|fire|trigger|alert)|is\s+not\s+(?:a\s+)?breach(?:ed)?)\b", re.IGNORECASE)
_BOUNDARY_FIRE = re.compile(
    r"\b(?:is\s+(?:a\s+|in\s+)?breach(?:ed)?|breaches|fails|fires|triggers|alerts)\b", re.IGNORECASE)
_BOUNDARY_OP = {("UP", "pass"): ">", ("UP", "fire"): ">=", ("DOWN", "pass"): "<", ("DOWN", "fire"): "<="}


def _plain(v: Any) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def normalize_operator(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    key = re.sub(r"[\s\-]+", "_", str(raw).strip()).upper()
    return _OPERATOR_ALIASES.get(key)


def _norm_label(raw: Any) -> Optional[str]:
    if raw is None or not str(raw).strip():
        return None
    return re.sub(r"[\s\-]+", "_", str(raw).strip()).upper()


def parse_date(raw: Any) -> Optional[_dt.date]:
    if raw is None:
        return None
    text = str(raw).strip()[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", text):
        return None
    try:
        return _dt.date.fromisoformat(text)
    except ValueError:
        return None


def fmt_value(amount: Optional[float], unit: Optional[str], operator: Optional[str] = None) -> str:
    if amount is None:
        num = "?"
    elif float(amount).is_integer():
        num = f"{amount:,.0f}"
    else:
        num = f"{amount:,.6g}"
    text = f"{num}%" if unit == PERCENT else f"{unit or '(no unit)'} {num}"
    return f"{_OP_WORDS.get(operator, operator)} {text}" if operator else text


# --------------------------------------------------------------------------- statements
@dataclass
class Statement:
    source_id: str
    passage: str
    amount: Optional[float]
    unit: Optional[str]
    operator: Optional[str]
    problem: Optional[str] = None

    @property
    def complete(self) -> bool:
        return self.amount is not None and self.unit is not None and self.operator is not None and self.problem is None

    @property
    def key(self) -> tuple:
        return (self.unit, round(float(self.amount), 9) if self.amount is not None else None, self.operator)


def _phrase_regex(phrases: list[tuple[str, str]]) -> re.Pattern:
    alts = []
    for p, _ in sorted(phrases, key=lambda x: -len(x[0])):
        body = r"\s+".join(re.escape(w) for w in p.split())
        alts.append(rf"(?<![\w<>=]){body}(?![\w<>=])" if p[0].isalpha() else rf"(?<![<>=]){body}(?![<>=])")
    return re.compile("|".join(f"(?:{a})" for a in alts), re.IGNORECASE)


_PHRASE_RE = _phrase_regex(_BEFORE + _AFTER)  # one alternation, longest phrase first ("or over" before "over")
_BEFORE_OP = {p: o for p, o in _BEFORE}
_AFTER_OP = {p: o for p, o in _AFTER}


def _amount_regex(currencies: tuple[str, ...]) -> re.Pattern:
    ccy = "|".join(sorted(set(currencies), key=len, reverse=True))
    return re.compile(
        rf"(?<![\w.])(?:(?P<c1>{ccy})\s?(?P<n1>{_NUM})(?:\s?(?P<m1>{_MULT_RE})\b)?"
        # "N CCY" only when no number follows: in "Tier 1 USD 5,000,000" the code belongs to 5,000,000
        rf"|(?P<n2>{_NUM})(?:\s?(?P<m2>{_MULT_RE})\b)?\s?(?P<c2>{ccy})\b(?!\s?\d)"
        rf"|(?P<n3>{_NUM})\s?(?P<pct>%|(?i:per\s?cent)\b))")


_BARE_NUMBER = re.compile(rf"(?<![\w.,\-/:])(?P<n>{_NUM})(?![\w%]|[.,/:\-]\d)")


@dataclass
class _Amount:
    start: int
    end: int
    amount: Optional[float]
    unit: Optional[str]
    prior: bool = False


def _phrases(sentence: str) -> list[tuple[int, int, str, str, bool]]:
    """(start, end, phrase, operator, negated) for every operator phrase, longest match first."""
    found: list[tuple[int, int, str, str, bool]] = []
    for m in _PHRASE_RE.finditer(sentence):
        phrase = re.sub(r"\s+", " ", m.group(0).lower())
        op = _BEFORE_OP.get(phrase) or _AFTER_OP.get(phrase)
        if op is None:
            continue
        negated = bool(_NEGATION_BEFORE.search(sentence[max(0, m.start() - 16):m.start()]))
        found.append((m.start(), m.end(), phrase, op, negated))
    return found


def extract_statements(source_id: str, text: str, extra_currencies: tuple[str, ...] = ()) -> list[Statement]:
    """Threshold statements in sentences about when an alert fires. Never guesses a missing part."""
    amount_re = _amount_regex(ISO_CURRENCIES + tuple(extra_currencies))
    out: list[Statement] = []
    boundary: list[tuple[Statement, str]] = []  # (statement, "pass" | "fire")
    for raw in _SENTENCE_SPLIT.split(text or ""):
        sentence = raw.strip()
        if not sentence:
            continue
        if not _TRIGGER_CONTEXT.search(sentence) and not (
                re.search(r"\bexactly\b", sentence, re.IGNORECASE)
                and (_BOUNDARY_PASS.search(sentence) or _BOUNDARY_FIRE.search(sentence))):
            continue
        amounts: list[_Amount] = []
        for m in amount_re.finditer(sentence):
            num = m.group("n1") or m.group("n2") or m.group("n3")
            mult = (m.group("m1") or m.group("m2") or "").lower()
            value = float(num.replace(",", "")) * _MULT.get(mult, 1.0)
            unit = PERCENT if m.group("pct") else (m.group("c1") or m.group("c2"))
            amounts.append(_Amount(m.start(), m.end(), value, unit))
        phrases = _phrases(sentence)
        # unitless numbers count only when an operator phrase is attached to them (a stated but unit-less limit)
        for m in _BARE_NUMBER.finditer(sentence):
            if any(m.start() < a.end and a.start < m.end() for a in amounts):
                continue
            if re.match(r"^\d{4}-\d{2}-\d{2}", sentence[m.start():]):
                continue
            nxt = re.match(r"\s*(?:(?:or|and)\s+(?:more|above|greater|higher|over|less|below|lower|under|fewer)\s+)?([A-Za-z]+)",
                           sentence[m.end():])
            if nxt and nxt.group(1).lower() in _NON_MONEY:
                continue
            if _adjacent(sentence, m.start(), m.end(), phrases):
                amounts.append(_Amount(m.start(), m.end(), float(m.group("n").replace(",", "")), None))
        amounts.sort(key=lambda a: a.start)
        # "from A to B": A is the prior value, not a target
        for i in range(len(amounts) - 1):
            a, b = amounts[i], amounts[i + 1]
            if _FROM_BEFORE.search(sentence[:a.start]) and _TO_AFTER.match(sentence[a.end:b.start]):
                a.prior = True
        live = [a for a in amounts if not a.prior]
        for a in live:
            ops = _adjacent(sentence, a.start, a.end, phrases)
            problem = None
            op: Optional[str] = None
            if ops:
                plain = {o for o, neg in ops if not neg}
                if any(neg for _, neg in ops):
                    problem = "the operator next to the amount is negated, so the firing condition is not stated"
                elif len(plain) > 1:
                    problem = "conflicting operators are attached to the amount"
                else:
                    op = plain.pop()
            elif len(live) == 1:
                cands = {(o, neg) for s, e, p, o, neg in phrases if p not in _ADJACENT_ONLY}
                if any(neg for _, neg in cands):
                    problem = "the sentence's operator is negated, so the firing condition is not stated"
                elif len({o for o, _ in cands}) > 1:
                    problem = "the sentence states more than one operator"
                elif cands:
                    op = next(iter(cands))[0]
            kind = None
            if not ops and _EXACTLY_BEFORE.search(sentence[:a.start]):
                passes, fires = bool(_BOUNDARY_PASS.search(sentence)), bool(_BOUNDARY_FIRE.search(sentence))
                kind = "pass" if passes and not fires else "fire" if fires and not passes else None
                if kind:
                    op, problem = None, None
            if a.unit is None and problem is None:
                problem = "the amount has no explicit unit (ISO currency code or percent)"
            elif op is None and problem is None:
                problem = "no operator (for example 'at or above' or 'or more') is stated for the amount"
            st = Statement(source_id, sentence[:300], a.amount, a.unit, op, problem)
            out.append(st)
            if kind and a.unit is not None:
                boundary.append((st, kind))
    _resolve_boundaries(out, boundary)
    return out


def _resolve_boundaries(statements: list[Statement], boundary: list[tuple[Statement, str]]) -> None:
    """Give a boundary statement its firing operator from the direction the source's complete statements state.

    "exactly 5% passes" with "may not exceed 5%" (fires above) reads as fires above 5%; with "at or above 5%"
    the two disagree on whether 5% itself fires, and the conflict is left for the review to hold on."""
    marked = {id(st) for st, _ in boundary}
    directions = {_DIRECTION[s.operator] for s in statements if s.complete and id(s) not in marked}
    for st, kind in boundary:
        if len(directions) == 1:
            st.operator = _BOUNDARY_OP[(next(iter(directions)), kind)]
            st.problem = None
        else:
            st.problem = (f"a boundary case is stated (the amount itself {'passes' if kind == 'pass' else 'fires'}), "
                          "but the source does not state one direction (cap or floor) elsewhere")


def _adjacent(sentence: str, start: int, end: int, phrases: list) -> list[tuple[str, bool]]:
    ops = []
    for s, e, p, o, neg in phrases:
        if p in _BEFORE_OP and e <= start and _FILLER.match(sentence[e:start]):
            ops.append((o, neg))
        elif p in _AFTER_OP and s >= end and _AFTER_GAP.match(sentence[end:s]):
            ops.append((o, neg))
    return ops


# --------------------------------------------------------------------------- comparison
def compare(configured: tuple[float, str], target: tuple[float, str]) -> Optional[str]:
    """EQUAL, STRICTER (fires on a superset of the target's cases) or LESS_STRICT; None if directions differ."""
    r, rop = configured
    t, top = target
    if _DIRECTION[rop] != _DIRECTION[top]:
        return None
    if abs(r - t) <= 1e-9 * max(1.0, abs(t)):
        if rop == top:
            return "EQUAL"
        # same amount: the inclusive operator fires on more cases
        return "STRICTER" if rop in (">=", "<=") else "LESS_STRICT"
    if _DIRECTION[rop] == "UP":
        return "STRICTER" if r < t else "LESS_STRICT"
    return "STRICTER" if r > t else "LESS_STRICT"


# --------------------------------------------------------------------------- review
@dataclass
class SourceView:
    note: RuleNote
    authority: Optional[str]
    status: Optional[str]
    effective: Optional[str]
    role: str  # CURRENT_TARGET | FUTURE_TARGET | NOT_USED
    reason: str


@dataclass
class Outcome:
    decision: str  # CHANGE_SUPPORTED | CONFIGURATION_CORRECT | HOLD
    reason: str
    gap: Optional[str]  # blocker type for a HOLD: MISSING_AUTHORITATIVE_TARGET | NOT_YET_EFFECTIVE | CONFLICTING_EVIDENCE
    review_date: Optional[str]
    configured: dict[str, Any]
    target: Optional[dict[str, Any]] = None
    comparison: Optional[str] = None
    stricter_allowed: Optional[bool] = None
    changes: list[tuple[str, Any, Any]] = field(default_factory=list)
    justifying: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    sources: list[SourceView] = field(default_factory=list)
    statements: list[tuple[str, Statement]] = field(default_factory=list)  # (role, statement)
    operator_source: Optional[str] = None  # "threshold_operator" field or "expression" (complement of its pass operator)
    future_note: Optional[str] = None
    future_ids: list[str] = field(default_factory=list)
    not_reviewed: list[str] = field(default_factory=list)
    next_type: str = "CLARIFY_TARGET"
    next_action: str = ""
    next_ids: list[str] = field(default_factory=list)


def applies(rule: ComplianceRule, notes: list[RuleNote]) -> bool:
    """The review runs only when typed threshold-review data exists, so other workflows are unaffected."""
    return rule.threshold is not None and (
        rule.threshold_operator is not None or any(n.authority is not None for n in notes))


def configured_unit(rule: ComplianceRule) -> tuple[Optional[str], Optional[str]]:
    """(unit, problem). A currency code wins only for a monetary or unknown threshold unit."""
    unit = getattr(rule.threshold_unit, "value", rule.threshold_unit)
    ccy = (rule.currency or "").strip().upper()
    if ccy:
        if not re.match(r"^[A-Z]{3}$", ccy):
            return None, f"the rule's currency {rule.currency!r} is not a three-letter currency code"
        if unit not in ("CURRENCY", "UNKNOWN"):
            return None, f"the rule states currency {ccy} but threshold unit {unit}"
        return ccy, None
    if unit == "PERCENT":
        return PERCENT, None
    if unit == "CURRENCY":
        return None, "the rule's threshold is monetary but its currency is not stated"
    return None, "the rule's threshold unit is not stated"


def assess_source(note: RuleNote, review: Optional[_dt.date]) -> SourceView:
    authority = _norm_label(note.authority)
    status = _norm_label(note.source_status)
    eff_raw = note.effective_date
    eff = parse_date(eff_raw)
    view = SourceView(note, authority, status, str(eff_raw) if eff_raw is not None else None, "NOT_USED", "")
    if authority != AUTHORITATIVE:
        if authority is None:
            view.reason = "no authority is stated; only AUTHORITATIVE sources can set a target"
        elif authority in KNOWN_AUTHORITY:
            view.reason = f"authority {authority} cannot set a requirement (facts, requests or opinions only)"
        else:
            view.reason = f"authority {note.authority!r} is not recognized; only AUTHORITATIVE sources can set a target"
        return view
    if status is None:
        view.reason = "authoritative, but no status says it is in force"
        return view
    if status in ENDED_STATUSES:
        view.reason = f"authoritative, but status {status} means it no longer governs"
        return view
    if status in NOT_YET_STATUSES or status.startswith("PENDING"):
        view.reason = f"authoritative, but status {status} means it is not in force"
        return view
    if status not in IN_FORCE_STATUSES:
        view.reason = f"authoritative, but status {status} is not recognized as in force"
        return view
    if eff_raw is None or not str(eff_raw).strip():
        view.reason = "authoritative and in force by status, but no effective date is stated"
        return view
    if eff is None:
        view.reason = f"authoritative and in force by status, but effective date {eff_raw!r} is not a readable date"
        return view
    if review is None:
        view.reason = "cannot be dated against the review: no review date was given"
        return view
    if eff > review:
        view.role = "FUTURE_TARGET"
        view.reason = f"authoritative, but takes effect {eff.isoformat()}, after the review date {review.isoformat()}"
        return view
    view.role = "CURRENT_TARGET"
    view.reason = f"authoritative, status {status}, effective {eff.isoformat()} (on or before {review.isoformat()})"
    return view


def firing_operator(rule: ComplianceRule, expression_operator: Optional[str],
                    expression_threshold: Optional[float]) -> tuple[Optional[str], Optional[str], list[str]]:
    """(firing operator, where it came from, problems). The typed field wins only if the expression agrees."""
    typed = normalize_operator(rule.threshold_operator)
    derived = FIRES_WHEN_PASS_IS.get(expression_operator or "")
    problems = []
    if expression_threshold is not None and rule.threshold is not None and \
            abs(float(expression_threshold) - float(rule.threshold)) > 1e-9 * max(1.0, abs(float(rule.threshold))):
        problems.append(f"the rule's expression threshold ({expression_threshold:g}) differs from its threshold field "
                        f"({rule.threshold:g})")
    if typed and derived and typed != derived:
        problems.append(f"the rule's threshold_operator {rule.threshold_operator!r} disagrees with its expression, which "
                        f"passes when the value is {expression_operator} the threshold (fires {derived})")
        return None, None, problems
    if typed:
        return typed, "threshold_operator", problems
    if derived:
        return derived, "expression", problems
    return None, None, problems


def review_threshold(rule: ComplianceRule, notes: list[RuleNote], review_date: Optional[str],
                     other_threshold_proposals: Optional[list[tuple[str, Any]]] = None,
                     expression_operator: Optional[str] = None,
                     expression_threshold: Optional[float] = None) -> Outcome:
    review = parse_date(review_date)
    unit, unit_problem = configured_unit(rule)
    rop, op_source, rule_problems = firing_operator(rule, expression_operator, expression_threshold)
    configured = {"amount": rule.threshold, "unit": unit, "operator": rop}
    out = Outcome(decision="HOLD", reason="", gap="MISSING_AUTHORITATIVE_TARGET", review_date=review_date,
                  configured=configured, operator_source=op_source)
    out.not_reviewed = sorted(str(k) for k in rule.extra)
    out.sources = [assess_source(n, review) for n in sorted(notes, key=lambda n: n.note_id)]
    extra_ccy = (unit,) if unit and unit != PERCENT else ()
    for v in out.sources:
        if v.role != "NOT_USED":
            for s in extract_statements(v.note.note_id, v.note.text, extra_ccy):
                out.statements.append((v.role, s))
    current = [s for role, s in out.statements if role == "CURRENT_TARGET"]
    future = [s for role, s in out.statements if role == "FUTURE_TARGET"]
    current_ids = [v.note.note_id for v in out.sources if v.role == "CURRENT_TARGET"]
    assessed_ids = [v.note.note_id for v in out.sources]

    def hold(gap: str, reason: str, missing: list[str], next_type: str, action: str, ids: list[str]) -> Outcome:
        out.decision, out.gap, out.reason = "HOLD", gap, reason
        out.missing.extend(m for m in missing if m not in out.missing)
        out.next_type, out.next_action, out.next_ids = next_type, action, list(dict.fromkeys(ids))
        out.justifying = list(dict.fromkeys(ids))
        return out

    # ---- inputs the comparison cannot do without
    if review is None:
        what = "no review date was given" if not review_date else f"review date {review_date!r} is not a YYYY-MM-DD date"
        return hold("MISSING_AUTHORITATIVE_TARGET", f"Cannot decide which sources are in force: {what}.",
                    ["an explicit review date (YYYY-MM-DD)"], "PROVIDE_REVIEW_DATE",
                    "Re-run the review with an explicit review date.", [])
    rule_missing = list(rule_problems)
    if unit is None:
        rule_missing.append(unit_problem or "the rule's threshold unit")
    if rop is None and not rule_problems:
        rule_missing.append("the rule's firing operator" + (f" ({rule.threshold_operator!r} is not readable)"
                                                            if rule.threshold_operator is not None else " is not stated"))

    # ---- what the governing sources say
    complete = [s for s in current if s.complete]
    targets: dict[tuple, list[str]] = {}
    for s in complete:
        targets.setdefault(s.key, [])
        if s.source_id not in targets[s.key]:
            targets[s.key].append(s.source_id)
    future_complete = [s for s in future if s.complete]
    if future_complete:
        fut = {}
        for s in future_complete:
            fut.setdefault(s.key, []).append(s.source_id)
        dates = {v.note.note_id: v.effective for v in out.sources if v.role == "FUTURE_TARGET"}
        out.future_ids = list(dict.fromkeys(i for ids in fut.values() for i in ids))
        out.future_note = "; ".join(
            f"{fmt_value(k[1], k[0], k[2])} per {', '.join(ids)} (effective {', '.join(sorted({str(dates.get(i)) for i in ids}))})"
            for k, ids in fut.items())

    if not current_ids:
        not_used = "; ".join(f"{v.note.note_id}: {v.reason}" for v in out.sources) or "no sources are linked to the rule"
        if future_complete:
            first = min(str(v.effective) for v in out.sources if v.role == "FUTURE_TARGET")
            meets = ""
            if unit and rop and len({s.key for s in future_complete}) == 1:
                s0 = future_complete[0]
                cmp_ = compare((rule.threshold, rop), (s0.amount, s0.operator)) if s0.unit == unit else None
                meets = {None: "", "EQUAL": " The configured threshold already equals it.",
                         "STRICTER": " The configured threshold is already stricter than it.",
                         "LESS_STRICT": " The configured threshold would be less sensitive than it."}[cmp_]
            return hold("NOT_YET_EFFECTIVE",
                        f"No authoritative source is in force on {review.isoformat()}. A future target exists: "
                        f"{out.future_note}.{meets}",
                        [f"an authoritative target in force on {review.isoformat()} (the only target takes effect {first})"],
                        "WAIT_FOR_EFFECTIVE_DATE",
                        f"Do not change the rule before {first}; re-review on or after that date.", out.future_ids)
        return hold("MISSING_AUTHORITATIVE_TARGET",
                    f"No authoritative source is in force on {review.isoformat()}, so there is no target to compare. "
                    f"Sources considered: {not_used}.",
                    ["an AUTHORITATIVE source, in force by status, effective on or before the review date, that states "
                     "the threshold amount, unit and operator"] + rule_missing,
                    "PROVIDE_AUTHORITATIVE_EVIDENCE",
                    "Provide the governing authoritative document for this threshold.", assessed_ids)

    if len(targets) > 1:
        by_source = {i for ids in targets.values() for i in ids}
        desc = "; ".join(f"{fmt_value(k[1], k[0], k[2])} per {', '.join(ids)}" for k, ids in targets.items())
        where = "within one source" if len(by_source) == 1 else "between in-force authoritative sources"
        return hold("CONFLICTING_EVIDENCE",
                    f"In-force authoritative statements disagree {where}: {desc}. A later document is not assumed to "
                    "supersede an earlier one.",
                    ["which authoritative statement governs this rule (or a status marking the other superseded)"],
                    "RESOLVE_CONFLICT", "Ask the policy owner which statement governs this rule.", sorted(by_source))

    incomplete = [s for s in current if not s.complete]
    target_key = next(iter(targets)) if targets else None
    unresolved = [s for s in incomplete
                  if target_key is None or s.amount is None
                  or abs(s.amount - target_key[1]) > 1e-9 * max(1.0, abs(target_key[1]))
                  or (s.unit is not None and s.unit != target_key[0])]
    if unresolved:
        ids = sorted({s.source_id for s in unresolved} | set(targets.get(target_key, []) if target_key else []))
        detail = "; ".join(f"{s.source_id}: {fmt_value(s.amount, s.unit, s.operator)} - {s.problem}" for s in unresolved)
        return hold("MISSING_AUTHORITATIVE_TARGET",
                    f"The in-force authoritative text does not state the target unambiguously: {detail}.",
                    [f"{s.source_id}: {s.problem}" for s in unresolved], "CLARIFY_TARGET",
                    "Ask the policy owner to state the threshold amount, unit and operator explicitly.", ids)
    if target_key is None:
        return hold("MISSING_AUTHORITATIVE_TARGET",
                    "The in-force authoritative sources state no alert threshold (no amount with an explicit unit and "
                    "operator in a sentence about when an alert fires).",
                    [f"a threshold statement in {', '.join(current_ids)} (amount, explicit unit and operator)"],
                    "PROVIDE_AUTHORITATIVE_EVIDENCE",
                    "Provide the authoritative statement of this threshold, or confirm it is governed elsewhere.",
                    current_ids)

    t_unit, t_amount, t_op = target_key
    ids = targets[target_key]
    out.target = {"amount": t_amount, "unit": t_unit, "operator": t_op}
    if rule_missing:
        return hold("MISSING_AUTHORITATIVE_TARGET",
                    f"The authoritative target is {fmt_value(t_amount, t_unit, t_op)} ({', '.join(ids)}), but the rule "
                    "cannot be compared with it: " + "; ".join(rule_missing) + ".",
                    rule_missing, "PROVIDE_RULE_CONFIGURATION",
                    "Provide the rule's threshold unit and firing operator as configured.", ids)
    if t_unit != unit:
        return hold("MISSING_AUTHORITATIVE_TARGET",
                    f"The rule's threshold is in {unit} but the authoritative target is {fmt_value(t_amount, t_unit, t_op)} "
                    f"({', '.join(ids)}). No conversion is assumed.",
                    [f"the target expressed in {unit}, or an authoritative conversion basis"], "CLARIFY_TARGET",
                    f"Ask the policy owner for the target in {unit}.", ids)
    cmp_ = compare((rule.threshold, rop), (t_amount, t_op))  # type: ignore[arg-type]
    if cmp_ is None:
        return hold("MISSING_AUTHORITATIVE_TARGET",
                    f"The rule fires {_OP_WORDS[rop]} its threshold but the authoritative target fires "
                    f"{_OP_WORDS[t_op]} ({', '.join(ids)}); the directions are not comparable.",
                    ["confirmation of the firing direction the requirement intends"], "CLARIFY_TARGET",
                    "Ask the policy owner to confirm the intended firing direction.", ids)
    out.comparison = cmp_
    exact_ids = [v.note.note_id for v in out.sources if v.note.note_id in ids and _EXACT.search(v.note.text or "")]
    out.stricter_allowed = not exact_ids
    conflicts = [(k, v) for k, v in (other_threshold_proposals or [])
                 if v is not None and abs(float(v) - t_amount) > 1e-9 * max(1.0, abs(t_amount))]
    cfg_txt = fmt_value(rule.threshold, unit, rop)
    tgt_txt = fmt_value(t_amount, t_unit, t_op)
    if cmp_ == "LESS_STRICT" or (cmp_ == "STRICTER" and exact_ids):
        if conflicts:
            return hold("CONFLICTING_EVIDENCE",
                        f"The authoritative target {tgt_txt} ({', '.join(ids)}) differs from another threshold the "
                        f"investigation derived from the rule's own records ({', '.join(f'{k}: {v:g}' for k, v in conflicts)}).",
                        ["which threshold statement governs this rule"], "RESOLVE_CONFLICT",
                        "Ask the policy owner to confirm the governing threshold.", ids)
        if rule.threshold != t_amount:
            out.changes.append(("threshold", rule.threshold, t_amount))
        if rop != t_op:
            out.changes.append(("threshold_operator", rop, t_op))
        out.decision, out.gap = "CHANGE_SUPPORTED", None
        why = ("is less sensitive than" if cmp_ == "LESS_STRICT"
               else f"is stricter than, but {', '.join(exact_ids)} requires the exact value of")
        out.reason = f"The configured threshold ({cfg_txt}) {why} the in-force authoritative target {tgt_txt} ({', '.join(ids)})."
        out.justifying = list(ids)
        out.next_type = "SUBMIT_CHANGE_FOR_REVIEW"
        out.next_action = "Submit the change " + "; ".join(f"{p}: {_plain(a)} -> {_plain(b)}" for p, a, b in out.changes) + " for review."
        out.next_ids = list(ids)
        return out
    out.decision, out.gap = "CONFIGURATION_CORRECT", None
    out.justifying = list(ids)
    if cmp_ == "EQUAL":
        out.reason = f"The configured threshold ({cfg_txt}) equals the in-force authoritative target ({', '.join(ids)})."
    else:
        out.reason = (f"The configured threshold ({cfg_txt}) is stricter than the in-force authoritative target {tgt_txt} "
                      f"({', '.join(ids)}). A more sensitive rule is allowed; the governing text does not require the exact value.")
    out.next_type, out.next_ids = "NO_CHANGE_NEEDED", list(ids)
    out.next_action = "Leave the threshold unchanged; close the request with no action."
    if future_complete:
        later = [s for s in future_complete if s.key != target_key]
        if later:
            first = min(str(v.effective) for v in out.sources if v.role == "FUTURE_TARGET" and v.note.note_id in {s.source_id for s in later})
            out.next_type = "WAIT_FOR_EFFECTIVE_DATE"
            out.next_ids = list(dict.fromkeys(list(ids) + [s.source_id for s in later]))
            out.next_action = (f"Leave the threshold unchanged now; re-review on or after {first}, when "
                               f"{', '.join(dict.fromkeys(s.source_id for s in later))} takes effect.")
    return out
