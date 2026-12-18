"""Decide whether a recorded test still applies to the rule it is linked to.

A test result is evidence about one configuration of a rule. If the test was
explicitly marked obsolete, superseded by another test, run against a different
rule version, or run outside the rule's portfolio scope, it says nothing about the
current configuration and must not establish support for a correction or a
testing status.

Only explicit markers exclude a test:

* structured fields on the test record (``validity``, ``superseded_by``,
  ``rule_version``, ``portfolio``) and ``supersedes`` on another test. A
  ``validity`` marker must be a recognized current value (CURRENT, VALID, ...) for
  the test to count; an explicit stale/obsolete value excludes it, and so does any
  other nonblank value, because an unrecognized marker cannot establish support.
  A missing or blank marker leaves the test applicable;
* a self-describing marker in the test's own text (``"OBSOLETE - ..."`` or
  ``"this test is superseded"``);
* a note on the rule that names the exact test id together with such a marker.

Dates alone never exclude a test: an old test may still be valid, and a new rule
modification may not touch what the test covers. Free text can only remove a test
from the evidence; it can never make a test count or add support.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional, Sequence

INAPPLICABLE_VALIDITY = {
    "obsolete", "superseded", "retired", "withdrawn", "deprecated", "void", "voided", "invalid", "invalidated",
    "inactive", "historical", "historical_only", "do_not_use", "not_applicable", "n_a", "replaced",
    "stale", "outdated", "out_of_date", "expired",
}
# Markers that positively state the test still applies. Any other nonblank marker is not trusted.
CURRENT_VALIDITY = {"current", "valid", "active", "applicable", "in_use", "in_force", "live"}

_MARKER = (r"(?:obsolete|superseded|retired|withdrawn|deprecated|voided|void|invalidated|"
           r"no\s+longer\s+(?:applicable|valid|relevant|in\s+use|used))")
# "OBSOLETE - ..." / "[SUPERSEDED] ..." at the start of a test's own text field
_LEADING = re.compile(r"^\W*" + _MARKER + r"\b", re.IGNORECASE)
# "this test is obsolete", "test was superseded", "(this|the) test case has been retired"
_SELF = re.compile(r"\b(?:this|the)\s+test(?:\s+case)?\s+(?:is|was|has\s+been)\s+(?:now\s+)?" + _MARKER + r"\b",
                   re.IGNORECASE)
_SUPERSEDED_BY = re.compile(r"\bsuperseded\s+by\s+([A-Z][A-Z0-9_\-]*\d)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"[^.;\n]+")


@dataclass(frozen=True)
class TestExclusion:
    """Why one test does not apply. ``source`` and ``field`` locate the marker for citation."""

    __test__ = False  # not a pytest test class

    test: Any
    kind: str  # validity | supersession | version | scope | test_text | note
    reason: str
    source: Any
    field: str
    explicit: bool  # structured field (True) or imported free text (False)

    @property
    def test_id(self) -> str:
        return self.test.test_id


def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _version(value: Any) -> str:
    s = str(value).strip().lower()
    s = s[1:] if s.startswith("v") and s[1:2].isdigit() else s
    return s


def _note_marks(note_text: str, test_id: str) -> bool:
    """A sentence of the note names the exact test and declares it obsolete/superseded/etc."""
    tid = re.escape(test_id)
    for m in _SENTENCE.finditer(note_text or ""):
        s = m.group(0)
        if not re.search(r"\b" + tid + r"\b", s):
            continue
        if re.search(r"\b" + tid + r"\b[^.;\n]{0,40}?\b(?:is|was|has\s+been|are|were|have\s+been)\s+(?:now\s+)?"
                     + _MARKER + r"\b", s, re.IGNORECASE):
            return True
        if re.match(r"^\W*" + _MARKER + r"\s*[:\-]", s, re.IGNORECASE):
            return True
    return False


def assess_tests(tests: Sequence[Any], rule: Any = None, notes: Iterable[Any] = ()) -> tuple[list[Any], list[TestExclusion]]:
    """Split ``tests`` into (applicable, excluded). Order of ``tests`` is preserved."""
    notes = list(notes)
    superseded_by_other: dict[str, Any] = {}
    for t in tests:
        for old in getattr(t, "supersedes", None) or []:
            superseded_by_other.setdefault(old, t)
    rule_version = getattr(rule, "version", None) if rule is not None else None
    rule_portfolios = set(getattr(rule, "portfolios", None) or []) if rule is not None else set()

    applicable, excluded = [], []
    for t in tests:
        ex = _exclusion(t, rule_version, rule_portfolios, superseded_by_other, notes)
        (excluded if ex else applicable).append(ex or t)
    return applicable, excluded


def _exclusion(t: Any, rule_version: Optional[str], rule_portfolios: set, superseded_by_other: dict,
               notes: list) -> Optional[TestExclusion]:
    validity = getattr(t, "validity", None)
    marker = str(validity).strip() if validity is not None else ""
    if marker:  # a missing or blank marker leaves the test applicable (documented behavior)
        v = _norm(marker)
        if v in INAPPLICABLE_VALIDITY:
            kind = "supersession" if v in ("superseded", "replaced") else "validity"
            return TestExclusion(t, kind, f"its test status is '{marker}' ({v.replace('_', ' ')})", t, "validity", True)
        if v not in CURRENT_VALIDITY:
            return TestExclusion(t, "validity", f"its test status '{marker}' is not a recognized current status, so it "
                                 "cannot establish that the test still applies", t, "validity", True)
    if getattr(t, "superseded_by", None):
        return TestExclusion(t, "supersession", f"it is superseded by {t.superseded_by}", t, "superseded_by", True)
    if t.test_id in superseded_by_other:
        newer = superseded_by_other[t.test_id]
        return TestExclusion(t, "supersession", f"it is superseded by {newer.test_id}, which declares that it supersedes it",
                             newer, "supersedes", True)
    tv = getattr(t, "rule_version", None)
    if tv and rule_version and _version(tv) != _version(rule_version):
        return TestExclusion(t, "version", f"it was run against rule version {tv}, but the rule is at version {rule_version}",
                             t, "rule_version", True)
    pf = getattr(t, "portfolio", None)
    if pf and rule_portfolios and pf not in rule_portfolios:
        return TestExclusion(t, "scope", f"it was run on portfolio {pf}, which is outside the rule's scope "
                             f"({', '.join(sorted(rule_portfolios))})", t, "portfolio", True)
    for fld in ("scenario", "expected_result", "actual_result"):
        text = getattr(t, fld, None) or ""
        m = _LEADING.search(text) or _SELF.search(text)
        if m:
            return TestExclusion(t, "test_text", f"its own {fld.replace('_', ' ')} marks it "
                                 f"'{m.group(0).strip(' -:[]').lower()}' ('{text[:80]}')", t, fld, False)
        sb = _SUPERSEDED_BY.search(text)
        if sb:
            return TestExclusion(t, "supersession", f"its own {fld.replace('_', ' ')} says it is superseded by "
                                 f"{sb.group(1)}", t, fld, False)
    for n in notes:
        if _note_marks(getattr(n, "text", "") or "", t.test_id):
            marker = re.search(_MARKER, n.text, re.IGNORECASE)
            word = re.sub(r"\s+", " ", marker.group(0).lower()) if marker else "inapplicable"
            return TestExclusion(t, "note", f"note {n.note_id} states that it is {word}", n, "text", False)
    return None
