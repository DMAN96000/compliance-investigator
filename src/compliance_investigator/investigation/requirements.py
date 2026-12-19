"""Deterministic extraction of requirement signals from descriptions and notes.

This is deliberately narrow pattern matching over explicit wording; it does not
interpret free text beyond the phrases listed here. Every signal keeps the
passage it came from. A signal from a rule description is an *explicit*
requirement statement; the same phrase in a historical note is a *claim* by that
note's author. Nothing here decides which source is right.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from ..models.records import DictionaryTerm

_NEGATED = re.compile(r"\b(?:not|rather than|instead of)\s+(?:a|an|the)\s+[^,.;()]*", re.IGNORECASE)

_UPPER = r"must not exceed|may not exceed|shall not exceed|not exceed|no more than|at most|maximum of|cap of|limited to"
_NO_EXCEED = r"may exceed|shall exceed|can exceed"  # an upper bound only when the subject is negated ("No issuer may exceed")
_LOWER = r"at least|no less than|minimum of|not fall below|not be less than"
_SET = r"limit of|lowered to|raised to|confirmed at|set to|threshold of|limit is|threshold is"
_THRESHOLD = re.compile(
    rf"(?P<phrase>{_UPPER}|{_NO_EXCEED}|{_LOWER}|{_SET})\s+(?:an?\s+)?(?P<abs>absolute\s+)?(?:limit\s+of\s+)?"
    r"(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>%|percent\b|bps\b|basis points\b|million\b|mn\b|m\b|billion\b|bn\b|days?\b|positions?\b)?",
    re.IGNORECASE,
)
_DIRECTION_UPPER = re.compile(rf"\b(?:{_UPPER})\b|\bprohibited\b", re.IGNORECASE)
_DIRECTION_LOWER = re.compile(rf"\b(?:{_LOWER})\b", re.IGNORECASE)
_PROHIBITED = re.compile(r"\b(?:are|is)\s+prohibited\b", re.IGNORECASE)
_ABSOLUTE = re.compile(r"\babsolute\b", re.IGNORECASE)
_GROSS = re.compile(r"\bgross\b", re.IGNORECASE)
_NET = re.compile(r"\bnet\b(?!\s+asset)", re.IGNORECASE)
_GROUPING = [
    (re.compile(r"\b(?:single|any one|any|each|per|every)\s+(?:corporate\s+)?issuer", re.IGNORECASE), "ISSUER"),
    (re.compile(r"\b(?:single|any one|each|per|every)\s+sector", re.IGNORECASE), "SECTOR"),
    (re.compile(r"\b(?:single|any one|each|per|every)\s+country", re.IGNORECASE), "COUNTRY"),
]
_DENOMINATOR = [
    (re.compile(r"%\s*of\s+(?:the\s+)?adjusted\s+(?:nav|net asset value)", re.IGNORECASE), "ADJUSTED_NAV"),
    (re.compile(r"%\s*of\s+(?:the\s+)?(?:portfolio\s+)?(?:nav|net asset value)\b", re.IGNORECASE), "NAV"),
    (re.compile(r"%\s*of\s+(?:the\s+)?(?:portfolio'?s?\s+)?total market value", re.IGNORECASE), "TMV"),
    (re.compile(r"%\s*of\s+the\s+(?:portfolio|fund|account)\b", re.IGNORECASE), "AMBIGUOUS"),
]
_AGGREGATION = [
    (re.compile(r"\b(?:largest single position|any single position|each position)\b", re.IGNORECASE), "MAX"),
    (re.compile(r"\b(?:in aggregate|combined|in total)\b", re.IGNORECASE), "SUM"),
    (re.compile(r"\baverage\b", re.IGNORECASE), "AVG"),
]


@dataclass
class Signal:
    attribute: str
    value: Any
    passage: str
    explicit: bool = True


@dataclass
class TextSignals:
    signals: list[Signal] = field(default_factory=list)

    def get(self, attribute: str) -> list[Signal]:
        return [s for s in self.signals if s.attribute == attribute]


def _unit_from(token: Optional[str], absolute: bool) -> tuple[Optional[str], float]:
    if token is None:
        return ("CURRENCY", 1.0) if absolute else (None, 1.0)
    t = token.lower().strip()
    if t in ("%", "percent"):
        return "PERCENT", 1.0
    if t in ("bps", "basis points"):
        return "BPS", 1.0
    if t in ("million", "mn", "m"):
        return "CURRENCY", 1_000_000.0
    if t in ("billion", "bn"):
        return "CURRENCY", 1_000_000_000.0
    if t.startswith("day"):
        return "DAYS", 1.0
    if t.startswith("position"):
        return "COUNT", 1.0
    return None, 1.0


def extract(text: Optional[str], dictionary: Iterable[DictionaryTerm] = ()) -> TextSignals:
    out = TextSignals()
    if not text:
        return out
    clean = _NEGATED.sub(" ", text)

    m = _THRESHOLD.search(clean)
    if m:
        unit, mult = _unit_from(m.group("unit"), bool(m.group("abs")) or bool(_ABSOLUTE.search(clean)))
        value = float(m.group("num").replace(",", "")) * mult
        out.signals.append(Signal("threshold", {"value": value, "unit": unit}, m.group(0).strip()))
        phrase = m.group("phrase").lower()
        if re.fullmatch(_NO_EXCEED, phrase, re.IGNORECASE):
            if re.search(r"\bno\b", clean[: m.start()], re.IGNORECASE):
                out.signals.append(Signal("bound_direction", "UPPER", clean[: m.end("phrase")].strip()))
        elif re.fullmatch(_UPPER, phrase, re.IGNORECASE):
            out.signals.append(Signal("bound_direction", "UPPER", m.group("phrase")))
        elif re.fullmatch(_LOWER, phrase, re.IGNORECASE):
            out.signals.append(Signal("bound_direction", "LOWER", m.group("phrase")))
    else:
        pm = _PROHIBITED.search(clean)
        if pm:
            out.signals.append(Signal("threshold", {"value": 0.0, "unit": None}, pm.group(0)))
            out.signals.append(Signal("bound_direction", "UPPER", pm.group(0)))
    if not out.get("bound_direction"):
        up, lo = _DIRECTION_UPPER.search(clean), _DIRECTION_LOWER.search(clean)
        if up and not lo:
            out.signals.append(Signal("bound_direction", "UPPER", up.group(0)))
        elif lo and not up:
            out.signals.append(Signal("bound_direction", "LOWER", lo.group(0)))

    am = _ABSOLUTE.search(clean)
    if am:
        out.signals.append(Signal("measure", "ABSOLUTE", am.group(0)))
    else:
        for rx, value in _DENOMINATOR:
            dm = rx.search(clean)
            if dm:
                out.signals.append(Signal("measure", "RELATIVE", dm.group(0)))
                out.signals.append(Signal("denominator", value, dm.group(0)))
                break
    g, n = _GROSS.search(clean), _NET.search(clean)
    if g and not n:
        out.signals.append(Signal("basis", "GROSS", g.group(0)))
    elif n and not g:
        out.signals.append(Signal("basis", "NET", n.group(0)))
    elif g and n:
        out.signals.append(Signal("basis", "MIXED", f"{g.group(0)} ... {n.group(0)}"))
    for rx, value in _GROUPING:
        gm = rx.search(clean)
        if gm:
            out.signals.append(Signal("grouping", value, gm.group(0)))
            break
    for rx, value in _AGGREGATION:
        agm = rx.search(clean)
        if agm:
            out.signals.append(Signal("aggregation", value, agm.group(0)))
            break

    # scope terms from the data dictionary (longest first; matched spans are masked)
    masked = clean
    terms = sorted(dictionary, key=lambda d: -len(d.term))
    seen: set[tuple[str, str]] = set()
    for term in terms:
        if term.term.isupper() or "-" in term.term and term.term.split("-")[-1].isupper():
            rx = re.compile(rf"(?<![A-Za-z-]){re.escape(term.term)}(?![A-Za-z-])")
        else:
            rx = re.compile(rf"(?<![A-Za-z-]){re.escape(term.term)}(?![A-Za-z-])", re.IGNORECASE)
        tm = rx.search(masked)
        if not tm:
            continue
        masked = masked[: tm.start()] + " " * (tm.end() - tm.start()) + masked[tm.end():]
        key = (term.field, term.value or "")
        if key in seen:
            continue
        seen.add(key)
        out.signals.append(Signal("scope", {"field": term.field, "value": term.value, "term": term.term}, tm.group(0)))
    return out


def canonical_threshold(value: Optional[float], unit: Optional[str]) -> Optional[tuple[str, float]]:
    """Express a threshold on a comparable scale: relative units -> ratio; others unchanged."""
    if value is None or unit is None:
        return None
    if unit == "PERCENT":
        return "RELATIVE", value / 100.0
    if unit == "RATIO":
        return "RELATIVE", value
    if unit == "BPS":
        return "RELATIVE", value / 10000.0
    return unit, value
