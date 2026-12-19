"""Read-only lookup in a local directory of guide PDFs, for a case that is on HOLD for a missing input.

What it is for: once replay shows that a required input is missing (for example a holding with no issuer), point
the analyst to the guide pages that explain how that input is recorded, what an unassigned value looks like and
what to verify, with the file, title and page cited.

What it is not:

- not case evidence: it never changes a decision, a replay or a validation result, and it runs after them;
- not a data source: it never supplies, suggests or infers a value for the missing input;
- not governing policy: a guide explains a system; it does not set the rule's requirement;
- not model input: guide text is never sent to the model adapter. It stays in this process, the analyst's card
  and the local session files.

Matching is deterministic and generic: the missing field's data-dictionary terms, words that describe a missing,
unassigned or required value, and the held position's own descriptive values (for example its asset class) as
context. Nothing is written next to the guides and no index is kept.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from .pdf_text import read_pdf

MAX_FILES = 500
MAX_HITS = 4
MAX_PER_FILE = 1
MIN_SCORE = 3
NEAR_WORDS = 5  # the missing/required wording must be this close to the term to count

NOTICE = ("Read-only lookup in local guide PDFs. It explains how to investigate; it is not evidence about this case, "
          "supplies no value for the missing input, does not govern the rule and does not change the decision or "
          "the replay. Guide text was not sent to the model.")

_MISSING = re.compile(
    r"\b(?:missing|unassigned|unmapped|unpopulated|blank|empty|null|unknown|none"
    r"|not (?:yet )?(?:assigned|populated|mapped|available|set|provided)"
    r"|(?:has|have|with) no \w+(?: \w+)? (?:is |are )?(?:assigned|populated|mapped)"
    r"|no \w+ (?:is |are )?(?:assigned|populated|mapped))\b", re.IGNORECASE)
_REQUIRED = re.compile(
    r"\b(?:should (?:always )?(?:have|be mapped|be populated|be set|be assigned)"
    r"|must (?:always )?(?:have|be mapped|be populated|be set|be assigned)"
    r"|requires?|required|mapped as)\b", re.IGNORECASE)
_GENERIC_TITLES = {"", "powerpoint presentation", "presentation", "user guide", "document", "untitled"}
_FIELD_NOISE = {"field", "id", "ids", "code", "codes", "key", "value", "flag", "number", "num"}


def _plural_forms(word: str) -> set[str]:
    w = word.lower()
    forms = {w, w + "s"}
    if w.endswith("y") and len(w) > 2:
        forms.add(w[:-1] + "ies")
    if w.endswith("ies"):
        forms.add(w[:-3] + "y")
    if w.endswith("s"):
        forms.add(w[:-1])
    return forms


def _word_rx(words: set[str]) -> Optional[re.Pattern]:
    words = {w for w in words if len(w) >= 3}
    if not words:
        return None
    alts = sorted({re.escape(f) for w in words for f in _plural_forms(w)}, key=len, reverse=True)
    return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(alts) + r")(?![A-Za-z0-9])", re.IGNORECASE)


def guide_title(metadata_title: str, path: Path) -> tuple[str, str]:
    """(title, where it came from). The file's own title metadata when it names the guide, else the file name."""
    t = re.sub(r"^Microsoft (?:Word|PowerPoint|Excel) - ", "", (metadata_title or "").strip())
    t = re.sub(r"\.(?:docx?|pptx?|xlsx?)$", "", t, flags=re.IGNORECASE).strip()
    if t.lower() not in _GENERIC_TITLES and len(t) >= 4:
        return t, "PDF title metadata"
    name = re.sub(r"[-_]+", " ", path.stem).strip()
    return name[:1].upper() + name[1:], "file name (the PDF's title metadata is empty or generic)"


@dataclass
class GuidePage:
    file: str
    title: str
    title_source: str
    page: int
    text: str
    position_verified: bool = True


class GuideLibrary:
    """The PDFs directly in, or below, one directory, read in memory."""

    def __init__(self, directory: str | Path):
        self.directory = Path(directory).expanduser()
        self.pages: list[GuidePage] = []
        self.files: list[str] = []
        self.unreadable: list[dict[str, str]] = []
        self.order_unverified: list[dict[str, Any]] = []
        self.error: Optional[str] = None
        if not self.directory.is_dir():
            self.error = f"{self.directory} is not a directory"
            return
        paths = sorted(p for p in self.directory.rglob("*") if p.suffix.lower() == ".pdf" and p.is_file())
        if not paths:
            self.error = f"no PDF files in {self.directory}"
            return
        if len(paths) > MAX_FILES:
            self.error = f"{len(paths)} PDF files in {self.directory}; the lookup reads at most {MAX_FILES}"
            return
        for p in paths:
            rel = str(p.relative_to(self.directory))
            doc = read_pdf(p)
            self.files.append(rel)
            if doc.problem:
                self.unreadable.append({"file": rel, "problem": doc.problem})
            if doc.order_problem and (doc.order_verified or 0) < len(doc.pages):
                self.order_unverified.append({"file": rel, "from_page": (doc.order_verified or 0) + 1,
                                              "problem": doc.order_problem})
            title, source = guide_title(doc.metadata_title, p)
            for i, text in enumerate(doc.pages, 1):
                if text.strip():
                    verified = doc.order_verified is None or i <= doc.order_verified
                    self.pages.append(GuidePage(rel, title, source, i, text, verified))

    def summary(self) -> dict[str, Any]:
        return {"directory": str(self.directory), "files": len(self.files), "pages_with_text": len(self.pages),
                "unreadable": self.unreadable, "order_unverified": self.order_unverified, "error": self.error}


def _near(rx_a: re.Pattern, rx_b: re.Pattern, s: str) -> bool:
    for a in rx_a.finditer(s):
        for b in rx_b.finditer(s):
            lo, hi = (a.end(), b.start()) if a.end() <= b.start() else (b.end(), a.start())
            if hi < lo or len(re.findall(r"\S+", s[lo:hi])) <= NEAR_WORDS:
                return True
    return False


def _sentences(text: str) -> list[str]:
    flat = re.sub(r"\s*\n\s*", " ", text)
    flat = re.sub(r"\s{2,}", " ", flat)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9'\"(•])|\s•\s", flat) if s.strip()]


def search(library: GuideLibrary, terms: set[str], context: set[str]) -> tuple[list[dict[str, Any]],
                                                                             list[dict[str, Any]]]:
    """Pages whose sentences tie a term to a missing/unassigned or required value, best first, and the files whose
    matching pages are withheld because their physical position could not be verified (no page number is cited)."""
    term_rx, ctx_rx = _word_rx(terms), _word_rx(context)
    if term_rx is None:
        return [], []
    scored = []
    for page in library.pages:
        hits = []
        for s in _sentences(page.text):
            if len(s) > 400 or not term_rx.search(s):
                continue
            score = 3 if _near(term_rx, _MISSING, s) else 2 if _near(term_rx, _REQUIRED, s) else 0
            if score:
                hits.append((score + (1 if ctx_rx and ctx_rx.search(s) else 0), s))
        if hits:
            total = sum(h[0] for h in hits)
            if total >= MIN_SCORE:
                hits.sort(key=lambda h: -h[0])
                scored.append((total, page, [h[1] for h in hits[:2]]))
    scored.sort(key=lambda x: (-x[0], x[1].file, x[1].page))
    problems = {u["file"]: u["problem"] for u in library.order_unverified}
    out, withheld, per_file = [], {}, {}
    for total, page, sents in scored:
        if not page.position_verified:
            withheld.setdefault(page.file, {"file": page.file, "title": page.title, "title_source": page.title_source,
                                            "reason": f"page order not verified: {problems.get(page.file)}"})
            continue
        if per_file.get(page.file, 0) >= MAX_PER_FILE or len(out) >= MAX_HITS:
            continue
        per_file[page.file] = per_file.get(page.file, 0) + 1
        out.append({"file": page.file, "title": page.title, "title_source": page.title_source, "page": page.page,
                    "score": total, "passages": [s if len(s) <= 400 else s[:397] + "..." for s in sents]})
    return out, [w for f, w in sorted(withheld.items()) if f not in per_file]


def _missing_inputs(case) -> list[dict[str, Any]]:
    """Missing inputs found by replaying each applicable recorded test on the current configuration."""
    out = []
    for t in case.tests():
        rec = t["record"]
        if not t["applicable"] or not rec.scenario_inputs:
            continue
        rep = case.replay(rec.test_id)
        if not rep.get("ok"):
            continue
        positions = {p.get("position_id"): p for p in (rec.scenario_inputs or {}).get("positions", [])}
        for m in rep["missing_inputs"]:
            out.append({"test_id": rec.test_id, "position_id": m["position_id"], "security_id": m.get("security_id"),
                        "field": m["field"], "position": positions.get(m["position_id"], {})})
    return out


def _terms(case, field: str) -> set[str]:
    terms = {d.term.lower() for d in case.dictionary() if d.field == field and d.term}
    words = [w.lower() for w in re.split(r"[^A-Za-z]+", field) if w]
    if words and words[0] == "field":
        words = words[1:]
    core = [w for w in words if w not in _FIELD_NOISE]
    if core:
        terms.add(" ".join(core))
    return terms


def _context(m: dict[str, Any]) -> set[str]:
    ids = {str(m.get("position_id") or ""), str(m.get("security_id") or "")}
    out = set()
    for k, v in (m.get("position") or {}).items():
        if k == m["field"] or not isinstance(v, str) or v in ids or len(v) < 3:
            continue
        for w in re.split(r"[^A-Za-z]+", v):
            if len(w) >= 4:
                out.add(w.lower())
    return out


def lookup(case, decision: str, guides_dir: str | Path) -> dict[str, Any]:
    """The guide lookup for a finished investigation. Runs only for HOLD with missing inputs found by replay."""
    result: dict[str, Any] = {"notice": NOTICE, "guides_dir": str(guides_dir), "decision": decision,
                              "decision_changed": False, "missing_inputs": []}
    missing = _missing_inputs(case) if case is not None else []
    if decision != "HOLD" or not missing:
        result["status"] = "NOT_RUN"
        result["reason"] = ("the decision is not HOLD" if decision != "HOLD"
                            else "replay found no missing input to look up")
        return result
    library = GuideLibrary(guides_dir)
    result["library"] = library.summary()
    if library.error:
        result["status"] = "UNAVAILABLE"
        result["reason"] = library.error
        return result
    found_any = withheld_any = False
    for m in missing:
        terms, context = _terms(case, m["field"]), _context(m)
        hits, withheld = search(library, terms, context)
        found_any = found_any or bool(hits)
        withheld_any = withheld_any or bool(withheld)
        who = m["security_id"] or m["position_id"]
        term = sorted(terms, key=len)[0] if terms else m["field"]
        a_term = ("an " if term[:1].lower() in "aeiou" else "a ") + term
        actions = []
        if hits:
            first = hits[0]
            actions.append(f"Look up the {term} of {who} at the authoritative source the cited pages describe "
                           f"(start with {first['title']}, page {first['page']}). Confirm whether {who} is "
                           f"expected to carry {a_term}, and what an unassigned {term} looks like there.")
        elif withheld:
            w = withheld[0]
            actions.append(f"Open {w['title']} ({w['file']}) and find the passage on a missing {term} yourself; its "
                           "page number could not be verified, so no page is cited.")
        actions.append(f"Do not assign or infer {a_term} for {who} from a guide, a name or other holdings; obtain "
                       "it from the authoritative data owner.")
        actions.append(f"When authoritative {term} data for {who} is supplied, replay {m['test_id']} unchanged. "
                       "Until then the decision stays HOLD.")
        result["missing_inputs"].append({
            "test_id": m["test_id"], "position_id": m["position_id"], "security_id": m["security_id"],
            "field": m["field"], "search_terms": sorted(terms), "context_terms": sorted(context),
            "pages": hits, "withheld": withheld, "next_actions": actions})
    result["status"] = "FOUND" if found_any else "WITHHELD" if withheld_any else "NO_RELEVANT_PAGE"
    return result
