"""Rule Lab guide lookup (``--guides-dir``) on fictional guide PDFs written at test time.

What is proved: for the DMAN_R023 missing-issuer HOLD the relevant guide page is cited with title and page, an
unrelated page is not used, an absent or empty guide directory leaves the original HOLD, guide text never reaches the
model, a value printed in a guide never becomes case evidence, and the other two demo decisions are unchanged.
Cited page numbers are physical positions: a page object that appears twice in the page tree (a repeated cover)
occupies two positions, and a page whose position cannot be verified (a loop, a broken entry or a wrong /Count in
the page tree) is not cited.
Scripted model turns, no network; no PDF is committed.
"""

from __future__ import annotations

import json
import re
import zlib
from pathlib import Path

import pytest

from compliance_investigator.agents.scripted import ScriptedAdapter
from compliance_investigator.cli import main
from compliance_investigator.rule_lab import effective_decision
from compliance_investigator.rule_lab import guides as G
from compliance_investigator.rule_lab.pdf_text import read_pdf
from compliance_investigator.rule_lab.render import card
from compliance_investigator.service import Workspace
from compliance_investigator.synthetic import dman_scripted_replies as S
from compliance_investigator.synthetic.dman import AS_OF, fixture_data, write_dman_fixture

from guide_pdf_fixture import GUIDE_PAGES, GUIDE_TITLE, plain_pdf, tree_pdf, write_guides

UNRELATED = [["Travel and expenses", "Submit receipts within thirty days.",
              "Missing receipts require a manager signature."],
             ["Office hours", "The office is closed on public holidays."]]


@pytest.fixture
def ws(tmp_path):
    files = write_dman_fixture(tmp_path / "fixture", fixture_data())
    w = Workspace(tmp_path / "ws")
    assert all(r.status == "IMPORTED" for r in w.ingest_manifest(files["manifest.json"]))
    yield w
    w.close()


def r023(ws, guides_dir=None):
    adapter = ScriptedAdapter(S.r023_steps())
    s = ws.rule_lab(adapter, as_of=AS_OF)
    first = s.start("DMAN_R023", S.R023_QUESTION)
    if guides_dir is not None:
        s.look_up_guides(guides_dir)
    return s, first, adapter


def _sent(adapter) -> str:
    return json.dumps([{"system": r["system"], "transcript": [repr(i) for i in r["transcript"]]}
                       for r in adapter.requests])


# --------------------------------------------------------------------- the relevant page is cited, HOLD unchanged
@pytest.mark.parametrize("style", ["plain", "compressed"])
def test_r023_cites_the_relevant_guide_page_and_keeps_hold(ws, tmp_path, style):
    write_guides(tmp_path / "guides", style=style)
    s, first, _ = r023(ws, tmp_path / "guides")
    g = s.guide_lookup
    assert first["status"] == "ACCEPTED" and effective_decision(first) == "HOLD"
    assert g["status"] == "FOUND" and g["decision"] == "HOLD" and g["decision_changed"] is False
    assert g["library"]["files"] == 1 and g["library"]["unreadable"] == []
    [m] = g["missing_inputs"]
    assert (m["test_id"], m["security_id"], m["field"]) == ("DMAN_TEST_023", "SEC020", "FIELD_ISSUER_ID")
    assert "issuer" in m["search_terms"] and "equity" in m["context_terms"]
    [page] = m["pages"]
    assert (page["title"], page["title_source"], page["page"]) == (GUIDE_TITLE, "PDF title metadata", 3)
    assert page["file"] == "northwind-reference-data.pdf"
    assert any("no issuer assigned" in p for p in page["passages"])
    assert any("should always have an issuer" in p for p in page["passages"])
    assert "start with " + GUIDE_TITLE + ", page 3" in m["next_actions"][0]
    assert "Do not assign or infer an issuer for SEC020" in m["next_actions"][1]
    assert m["next_actions"][2].startswith("When authoritative issuer data for SEC020 is supplied, replay "
                                           "DMAN_TEST_023 unchanged") and "stays HOLD" in m["next_actions"][2]
    text = card(s.to_dict())
    assert "Guide lookup (separate from the case evidence and replay above; the decision is unchanged: HOLD)" in text
    assert f"- {GUIDE_TITLE}, page 3 [northwind-reference-data.pdf; title from PDF title metadata]" in text
    # the guide section comes after the case result and is labelled as not evidence
    assert text.index("DMAN_R023: HOLD") < text.index("Guide lookup") < text.index("Next analyst action:")


# --------------------------------------------------------------------- an unrelated page is not used
def test_unrelated_pages_in_the_same_guide_are_not_cited(ws, tmp_path):
    write_guides(tmp_path / "guides")
    s, _, _ = r023(ws, tmp_path / "guides")
    pages = [h["page"] for m in s.guide_lookup["missing_inputs"] for h in m["pages"]]
    # page 1 (contents mentions "issuer"), 2 (a missing price) and 4 (issuer hierarchy) are not about a missing issuer
    assert pages == [3]


def test_a_guide_with_only_unrelated_pages_cites_nothing_and_keeps_hold(ws, tmp_path):
    write_guides(tmp_path / "guides", pages=UNRELATED, name="office-handbook.pdf", title="Office Handbook")
    s, first, _ = r023(ws, tmp_path / "guides")
    g = s.guide_lookup
    assert g["status"] == "NO_RELEVANT_PAGE" and effective_decision(first) == "HOLD"
    [m] = g["missing_inputs"]
    assert m["pages"] == [] and not m["next_actions"][0].startswith("Look up")
    text = card(s.to_dict())
    assert "No guide page in this directory addresses this missing input; nothing is cited." in text
    assert "Office Handbook" not in text


def test_the_issuer_word_alone_is_not_enough(ws, tmp_path):
    # mentions the term, but nothing about a missing, unassigned or required issuer
    write_guides(tmp_path / "guides", pages=[["Issuer reports", "The issuer report lists every issuer by country."]])
    s, _, _ = r023(ws, tmp_path / "guides")
    assert s.guide_lookup["status"] == "NO_RELEVANT_PAGE"


# --------------------------------------------------------------------- absent guides leave the original HOLD
def test_without_guides_dir_the_session_and_card_are_unchanged(ws, tmp_path):
    s, first, _ = r023(ws)
    data = s.to_dict()
    assert "guide_lookup" not in data and "Guide lookup" not in card(data)
    assert effective_decision(first) == "HOLD"


@pytest.mark.parametrize("make,reason", [
    (lambda d: None, "is not a directory"),
    (lambda d: d.mkdir(), "no PDF files"),
])
def test_missing_or_empty_guides_dir_is_reported_and_hold_stands(ws, tmp_path, make, reason):
    d = tmp_path / "guides"
    make(d)
    s, first, _ = r023(ws, d)
    g = s.guide_lookup
    assert g["status"] == "UNAVAILABLE" and reason in g["reason"]
    assert first["status"] == "ACCEPTED" and effective_decision(first) == "HOLD"
    assert "The case result above stands." in card(s.to_dict())


def test_the_case_result_is_identical_with_and_without_guides(tmp_path):
    out = []
    for name, guides in (("a", None), ("b", True)):
        files = write_dman_fixture(tmp_path / name / "fixture", fixture_data())
        w = Workspace(tmp_path / name / "ws")
        w.ingest_manifest(files["manifest.json"])
        try:
            gdir = write_guides(tmp_path / name / "guides").parent if guides else None
            s, _, _ = r023(w, gdir)
            data = s.to_dict()
        finally:
            w.close()
        data.pop("guide_lookup", None)
        out.append(json.dumps(data["turns"], sort_keys=True))
    assert out[0] == out[1]


# --------------------------------------------------------------------- guide text never reaches the model
def test_guide_text_is_never_sent_to_the_model(ws, tmp_path):
    write_guides(tmp_path / "guides")
    s, _, adapter = r023(ws, tmp_path / "guides")
    sent = _sent(adapter)
    assert adapter.requests and "Northwind" not in sent and "UNASSIGNED" not in sent and "Issuer Link" not in sent
    assert s.guide_lookup["status"] == "FOUND"  # the lookup ran, after the last model call
    assert len(adapter.requests) == len(S.r023_steps())


# --------------------------------------------------------------------- a guide never supplies the missing value
def test_a_value_printed_in_the_guide_is_not_case_evidence(ws, tmp_path):
    # page 3 shows "issuer QUILLON" as a worked example; nothing may carry it into the case
    write_guides(tmp_path / "guides")
    s, first, _ = r023(ws, tmp_path / "guides")
    g = s.guide_lookup
    case_part = dict(s.to_dict())
    case_part.pop("guide_lookup")
    assert "QUILLON" not in json.dumps(case_part)
    assert not any("QUILLON" in a for m in g["missing_inputs"] for a in m["next_actions"])
    replay = s.case.replay("DMAN_TEST_023")
    assert [(x["security_id"], x["field"]) for x in replay["missing_inputs"]] == [("SEC020", "FIELD_ISSUER_ID")]


# --------------------------------------------------------------------- other decisions are untouched
@pytest.mark.parametrize("rule_id,question,steps,decision", [
    ("DMAN_R015", S.R015_QUESTION, S.r015_steps, "PROPOSE_CHANGE"),
    ("DMAN_R026", S.R026_QUESTION, S.r026_steps, "LEAVE_AS_IS"),
])
def test_lookup_does_not_run_unless_the_case_is_on_hold(ws, tmp_path, rule_id, question, steps, decision):
    write_guides(tmp_path / "guides")
    s = ws.rule_lab(ScriptedAdapter(steps()), as_of=AS_OF)
    first = s.start(rule_id, question)
    g = s.look_up_guides(tmp_path / "guides")
    assert effective_decision(first) == decision
    assert g["status"] == "NOT_RUN" and "library" not in g and g["decision"] == decision
    assert f"Guide lookup: not run (the decision is not HOLD; decision {decision})." in card(s.to_dict())


# --------------------------------------------------------------------- CLI end to end
def _cli_r023(tmp_path, capsys, extra):
    files = write_dman_fixture(tmp_path / "fixture", fixture_data())
    home = str(tmp_path / "home")
    assert main(["--home", home, "ingest", str(files["manifest.json"]), "--manifest"]) == 0
    script = tmp_path / "script.json"
    script.write_text(json.dumps([{"final": json.loads(t.text)} if t.stop == "final" else
                                  {"tool_calls": [{"name": c.name, "arguments": c.arguments} for c in t.tool_calls]}
                                  for t in S.r023_steps()]), encoding="utf-8")
    capsys.readouterr()
    rc = main(["--home", home, "rule-lab", "DMAN_R023", S.R023_QUESTION, "--script", str(script),
               "--as-of", AS_OF] + extra)
    out = capsys.readouterr().out
    session = json.loads(Path(re.search(r"Session JSON:\s+(\S+)", out).group(1)).read_text(encoding="utf-8"))
    return rc, out, session


def test_cli_rule_lab_with_guides_dir(tmp_path, capsys):
    write_guides(tmp_path / "guides")
    rc, out, session = _cli_r023(tmp_path, capsys, ["--guides-dir", str(tmp_path / "guides")])
    assert rc == 0 and "DMAN_R023: HOLD (" in out
    assert f"- {GUIDE_TITLE}, page 3 [" in out and "Next analyst action:" in out
    assert session["guide_lookup"]["status"] == "FOUND"
    md = Path(re.search(r"Detailed report:\s+(\S+)", out).group(1)).read_text(encoding="utf-8")
    assert "## Guide lookup (not case evidence)" in md and f"{GUIDE_TITLE}, page 3" in md


def test_cli_rule_lab_without_guides_dir_is_unchanged(tmp_path, capsys):
    rc, out, session = _cli_r023(tmp_path, capsys, [])
    assert rc == 0 and "DMAN_R023: HOLD (" in out and "Guide lookup" not in out and "guide_lookup" not in session


def test_cli_demo_with_guides_dir_keeps_the_three_decisions(tmp_path, capsys):
    write_guides(tmp_path / "guides", style="compressed")
    rc = main(["--home", str(tmp_path / "home"), "demo-rule-lab", "--guides-dir", str(tmp_path / "guides")])
    out = capsys.readouterr().out
    assert rc == 0
    assert ("Summary: DMAN_R015 PROPOSE_CHANGE (accepted, 3 follow-ups); DMAN_R023 HOLD (accepted); "
            "DMAN_R026 LEAVE_AS_IS (accepted)") in out
    assert out.count("Guide lookup: not run (the decision is not HOLD") == 2
    assert f"- {GUIDE_TITLE}, page 3 [" in out


# --------------------------------------------------------------------- reader and library edge cases
def test_unreadable_files_are_reported_not_fatal(ws, tmp_path):
    d = tmp_path / "guides"
    write_guides(d)
    (d / "broken.pdf").write_bytes(b"not a pdf at all")
    enc = plain_pdf("Locked", [["secret"]]).replace(b"/Root 1 0 R", b"/Root 1 0 R /Encrypt 99 0 R")
    (d / "locked.pdf").write_bytes(enc)
    blank = plain_pdf("Scanned", [[""]])
    (d / "scanned.pdf").write_bytes(blank)
    s, first, _ = r023(ws, d)
    g = s.guide_lookup
    problems = {u["file"]: u["problem"] for u in g["library"]["unreadable"]}
    assert set(problems) == {"broken.pdf", "locked.pdf", "scanned.pdf"}
    assert "encrypted" in problems["locked.pdf"] and "no extractable text" in problems["scanned.pdf"]
    assert g["status"] == "FOUND" and effective_decision(first) == "HOLD"
    assert "Not readable: locked.pdf (encrypted PDF; not read)" in card(s.to_dict())


def test_title_falls_back_to_the_file_name_when_metadata_is_generic(tmp_path):
    p = write_guides(tmp_path, name="issuer-setup_guide.pdf", title="PowerPoint Presentation")
    assert G.guide_title(read_pdf(p).metadata_title, p) == (
        "Issuer setup guide", "file name (the PDF's title metadata is empty or generic)")
    assert G.guide_title("Microsoft Word - Issuer Handbook.docx", p) == ("Issuer Handbook", "PDF title metadata")


def test_reader_handles_mac_roman_and_flate_content(tmp_path):
    body = zlib.compress(b"BT /F1 10 Tf 72 700 Td (Caf\x8e d\xd5issuer) Tj ET")
    pdf = (b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
           b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
           b"3 0 obj << /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
           b"4 0 obj << /Length " + str(len(body)).encode() + b" /Filter /FlateDecode >>\nstream\n" + body
           + b"\nendstream endobj\n"
           b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Times-Roman /Encoding /MacRomanEncoding >> endobj\n"
           b"trailer << /Root 1 0 R >>\n%%EOF\n")
    (tmp_path / "m.pdf").write_bytes(pdf)
    t = read_pdf(tmp_path / "m.pdf")
    assert t.problem is None and t.pages == ["Caf\u00e9 d\u2019issuer"]


def test_lookup_code_is_generic_and_keeps_no_index(tmp_path):
    write_guides(tmp_path / "guides")
    G.GuideLibrary(tmp_path / "guides").summary()
    assert sorted(p.name for p in (tmp_path / "guides").iterdir()) == ["northwind-reference-data.pdf"]
    src = Path(G.__file__).read_text(encoding="utf-8") + Path(read_pdf.__code__.co_filename).read_text(encoding="utf-8")
    # generic code: no product token syntax and no case or fixture identifiers
    assert not re.search(r"\$[a-z]+_[a-z_]+|DMAN|SEC0\d\d|Northwind", src)
    assert GUIDE_PAGES  # fixture text is fictional and lives only in tests


# --------------------------------------------------------------------- physical page positions
COVER, PRICING, ISSUER = 0, 1, 2  # indexes into GUIDE_PAGES; the issuer page is the relevant one


def _tree_guides(d: Path, kids, count=None, name="northwind-reference-data.pdf") -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(tree_pdf(GUIDE_TITLE, GUIDE_PAGES[:3], kids, count))
    return d


def _recording_model(monkeypatch) -> list:
    sent: list = []
    original = ScriptedAdapter.complete

    def complete(self, system, transcript, tools):
        sent.append(json.dumps({"system": system, "transcript": [repr(i) for i in transcript]}))
        return original(self, system, transcript, tools)

    monkeypatch.setattr(ScriptedAdapter, "complete", complete)
    return sent


@pytest.mark.parametrize("kids", [
    [COVER, COVER, PRICING, ISSUER],              # the same cover page object listed twice
    [[COVER], [COVER, PRICING], ISSUER],          # the repeat sits in a different intermediate node
], ids=["flat", "nested"])
def test_cli_repeated_cover_cites_the_physical_page(tmp_path, capsys, monkeypatch, kids):
    guides = _tree_guides(tmp_path / "guides", kids)
    assert len(read_pdf(guides / "northwind-reference-data.pdf").pages) == 4
    sent = _recording_model(monkeypatch)
    rc, out, session = _cli_r023(tmp_path, capsys, ["--guides-dir", str(guides)])
    assert rc == 0 and "DMAN_R023: HOLD (" in out
    assert all(t["status"] == "ACCEPTED" for t in session["turns"])
    g = session["guide_lookup"]
    assert g["status"] == "FOUND" and g["decision"] == "HOLD" and g["decision_changed"] is False
    [m] = g["missing_inputs"]
    assert [h["page"] for h in m["pages"]] == [4]
    assert f"- {GUIDE_TITLE}, page 4 [northwind-reference-data.pdf;" in out
    assert f"start with {GUIDE_TITLE}, page 4)" in out
    assert f"{GUIDE_TITLE}, page 3" not in out
    assert g["library"]["order_unverified"] == []
    # guide text never reached the model
    assert sent and not any(w in r for r in sent for w in ("Northwind", "UNASSIGNED", "Issuer Link"))


@pytest.mark.parametrize("kids,count,from_page,problem", [
    ([COVER, PRICING, "self", ISSUER], None, 3, "refers back to itself"),
    ([COVER, PRICING, ["self", ISSUER]], None, 3, "refers back to itself"),
    ([COVER, "missing", PRICING, ISSUER], None, 2, "does not resolve to a page"),
    ([COVER, PRICING, ISSUER], 5, 1, "does not match"),
], ids=["loop", "nested-loop", "broken-entry", "wrong-count"])
def test_cli_unverifiable_page_order_withholds_the_citation(tmp_path, capsys, monkeypatch, kids, count,
                                                             from_page, problem):
    guides = _tree_guides(tmp_path / "guides", kids, count)
    sent = _recording_model(monkeypatch)
    rc, out, session = _cli_r023(tmp_path, capsys, ["--guides-dir", str(guides)])
    assert rc == 0 and "DMAN_R023: HOLD (" in out
    g = session["guide_lookup"]
    assert g["status"] == "WITHHELD" and g["decision"] == "HOLD" and g["decision_changed"] is False
    [u] = g["library"]["order_unverified"]
    assert u["file"] == "northwind-reference-data.pdf" and u["from_page"] == from_page and problem in u["problem"]
    [m] = g["missing_inputs"]
    assert m["pages"] == [] and [w["file"] for w in m["withheld"]] == ["northwind-reference-data.pdf"]
    assert not re.search(rf"{re.escape(GUIDE_TITLE)}, page \d", out)  # no page number is cited
    assert "Withheld (" in out and "Page order not verified: northwind-reference-data.pdf" in out
    assert "replay DMAN_TEST_023 unchanged" in out and "stays HOLD" in out
    assert sent and not any("Northwind" in r or "UNASSIGNED" in r for r in sent)


def test_verified_pages_are_still_cited_beside_a_withheld_file(ws, tmp_path):
    d = tmp_path / "guides"
    write_guides(d)                                                     # ordinary guide, relevant page 3
    _tree_guides(d, [COVER, "self", ISSUER], name="looped-copy.pdf")    # position unknown after the loop
    s, first, _ = r023(ws, d)
    g = s.guide_lookup
    [m] = g["missing_inputs"]
    assert [(h["file"], h["page"]) for h in m["pages"]] == [("northwind-reference-data.pdf", 3)]
    assert [w["file"] for w in m["withheld"]] == ["looped-copy.pdf"]
    assert g["status"] == "FOUND" and effective_decision(first) == "HOLD"


def test_pages_before_a_broken_entry_keep_their_verified_positions(tmp_path):
    p = tmp_path / "g.pdf"
    p.write_bytes(tree_pdf(GUIDE_TITLE, GUIDE_PAGES[:3], [ISSUER, COVER, "missing", PRICING]))
    lib = G.GuideLibrary(tmp_path)
    assert [(x.page, x.position_verified) for x in lib.pages] == [(1, True), (2, True), (3, False)]
