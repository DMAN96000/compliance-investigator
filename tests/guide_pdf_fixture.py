"""Fictional guide PDFs for the Rule Lab guide-lookup tests, written at test time (no PDF is committed).

Two writers exercise the reader's two common paths:

- ``plain_pdf``: uncompressed content, a standard Type1 font with WinAnsi encoding, ``Td``/``T*`` line layout;
- ``compressed_pdf``: Flate streams, page and font objects inside an object stream, a composite (Type0) font with
  two-byte codes and a ``/ToUnicode`` CMap, and every word placed with its own ``Tm`` (some words split into two
  runs with no gap), as office exporters do.

All guide text is invented for the fictional "Northwind" back office.
"""

from __future__ import annotations

import zlib
from pathlib import Path

GUIDE_TITLE = "Northwind Reference Data Handbook (fictional)"

GUIDE_PAGES = [
    ["Northwind Reference Data Handbook", "Contents: pricing exceptions; issuer mappings; issuer hierarchy."],
    ["Pricing exceptions",
     "When a price is missing for a security, the valuation team reviews the vendor feed.",
     "A stale price is flagged after two business days."],
    ["Issuer mappings",
     "Every common equity should always have an issuer.",
     "If a security has no issuer assigned, the issuer column shows UNASSIGNED.",
     "Open the Issuer Link screen for the security and check the issuer history.",
     "Example of a completed mapping: issuer QUILLON for a QUILLON common share."],
    ["Issuer hierarchy",
     "Each issuer rolls up to a parent issuer for reporting.",
     "Parent changes are approved by the reference data committee."],
]


def _esc(s: str) -> bytes:
    return s.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _assemble(objects: list[bytes], root: int, info: int, xref: bool = True) -> bytes:
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    if xref:
        start = len(out)
        out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
        out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
        out += f"trailer\n<< /Size {len(objects) + 1} /Root {root} 0 R /Info {info} 0 R >>\n".encode()
        out += f"startxref\n{start}\n%%EOF\n".encode()
    else:
        out += f"trailer\n<< /Size {len(objects) + 1} /Root {root} 0 R /Info {info} 0 R >>\n%%EOF\n".encode()
    return bytes(out)


def _stream(data: bytes, extra: str = "", compress: bool = False) -> bytes:
    if compress:
        data = zlib.compress(data)
        extra += " /Filter /FlateDecode"
    return f"<< /Length {len(data)}{extra} >>\nstream\n".encode() + data + b"\nendstream"


def plain_pdf(title: str, pages: list[list[str]]) -> bytes:
    n = len(pages)
    # 1 catalog, 2 pages, 3 font, 4 info, then (page, content) pairs
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(n))
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{kids}] /Count {n} /Resources << /Font << /F1 3 0 R >> >> >>".encode(),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            b"<< /Title (" + _esc(title) + b") /Producer (fictional test writer) >>"]
    for i, lines in enumerate(pages):
        content = b"BT /F1 11 Tf 14 TL 72 720 Td " + b" T* ".join(b"(" + _esc(l) + b") Tj" for l in lines) + b" ET"
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {6 + 2 * i} 0 R >>".encode())
        objs.append(_stream(content))
    return _assemble(objs, 1, 4)


def compressed_pdf(title: str, pages: list[list[str]]) -> bytes:
    chars = sorted({c for p in pages for line in p for c in line})
    code = {c: i + 1 for i, c in enumerate(chars)}
    fs, width = 10.0, 500  # every glyph 500/1000 em wide; a word gap is 3 points

    def hexs(s: str) -> bytes:
        return b"<" + "".join(f"{code[c]:04X}" for c in s).encode() + b">"

    n = len(pages)
    # top level: 1 catalog, 2 info, 3 ToUnicode, 4 object stream, then content streams 5.. ; in the object stream:
    # pages tree, page dicts, font dicts (numbers after the content streams)
    first_inner = 5 + n
    pages_num, font_num, cid_num = first_inner, first_inner + 1, first_inner + 2
    page_nums = [first_inner + 3 + i for i in range(n)]
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /Adobe-Identity-UCS def "
            "1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
            f"{len(chars)} beginbfchar\n" + "\n".join(f"<{code[c]:04X}> <{ord(c):04X}>" for c in chars)
            + "\nendbfchar endcmap CMapName currentdict /CMap defineresource pop end end").encode()
    contents = []
    for lines in pages:
        ops, y = [b"BT /F1 10 Tf"], 720.0
        for line in lines:
            x = 72.0
            for k, word in enumerate(line.split(" ")):
                runs = [word[: len(word) // 2], word[len(word) // 2:]] if len(word) > 5 and k % 2 else [word]
                for run in runs:  # a split word: the second run starts exactly where the first ends
                    if run:
                        ops.append(f"1 0 0 1 {x:.2f} {y:.2f} Tm ".encode() + hexs(run) + b" Tj")
                        x += len(run) * width / 1000 * fs
                x += 3.0
            y -= 14.0
        ops.append(b"ET")
        contents.append(_stream(b"\n".join(ops), compress=True))
    inner = {
        pages_num: f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_nums)}] /Count {n} >>",
        font_num: f"<< /Type /Font /Subtype /Type0 /BaseFont /FictSans /Encoding /Identity-H "
                  f"/DescendantFonts [{cid_num} 0 R] /ToUnicode 3 0 R >>",
        cid_num: f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /FictSans /DW 1000 "
                 f"/W [1 [{' '.join(str(width) for _ in chars)}]] >>",
    }
    for i, p in enumerate(page_nums):
        inner[p] = (f"<< /Type /Page /Parent {pages_num} 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 {font_num} 0 R >> >> /Contents {5 + i} 0 R >>")
    header, body = [], b""
    for num, text in inner.items():
        header.append(f"{num} {len(body)}")
        body += text.encode() + b"\n"
    head = (" ".join(header) + "\n").encode()
    objstm = _stream(head + body, f" /Type /ObjStm /N {len(inner)} /First {len(head)}", compress=True)
    utf16 = b"\xfe\xff" + title.encode("utf-16-be")
    objs = [f"<< /Type /Catalog /Pages {pages_num} 0 R >>".encode(),
            b"<< /Title <" + utf16.hex().upper().encode() + b"> >>",
            _stream(cmap, compress=True), objstm] + contents
    return _assemble(objs, 1, 2, xref=False)


def write_guides(directory: Path, *, pages=None, style: str = "plain", name: str = "northwind-reference-data.pdf",
                 title: str = GUIDE_TITLE) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    writer = plain_pdf if style == "plain" else compressed_pdf
    path = directory / name
    path.write_bytes(writer(title, GUIDE_PAGES if pages is None else pages))
    return path


def tree_pdf(title: str, pages: list[list[str]], kids: list, count=None) -> bytes:
    """An uncompressed PDF whose page tree is given explicitly, to test physical page positions.

    ``kids`` is the root node's Kids array. Each item is a 0-based index into ``pages`` (repeating an index repeats
    the same page object), a nested list (an intermediate Pages node), ``"self"`` (a reference back to the node that
    contains it: a cycle) or ``"missing"`` (a reference to an object that does not exist). ``count`` overrides the
    root node's /Count; by default it is the number of page positions.
    """
    n = len(pages)
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            b"<< /Title (" + _esc(title) + b") /Producer (fictional test writer) >>"]
    for i, lines in enumerate(pages):
        content = b"BT /F1 11 Tf 14 TL 72 720 Td " + b" T* ".join(b"(" + _esc(l) + b") Tj" for l in lines) + b" ET"
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {6 + 2 * i} 0 R >>".encode())
        objs.append(_stream(content))

    def leaves(items) -> int:
        return sum(leaves(k) if isinstance(k, list) else 1 if isinstance(k, int) else 0 for k in items)

    def node(items, num: int, parent, cnt) -> bytes:
        refs = []
        for k in items:
            if isinstance(k, int):
                refs.append(f"{5 + 2 * k} 0 R")
            elif k == "self":
                refs.append(f"{num} 0 R")
            elif k == "missing":
                refs.append("9999 0 R")
            else:
                objs.append(b"")
                child = len(objs)
                objs[child - 1] = node(k, child, num, leaves(k))
                refs.append(f"{child} 0 R")
        up = f" /Parent {parent} 0 R" if parent else ""
        return (f"<< /Type /Pages{up} /Kids [{' '.join(refs)}] /Count {cnt} "
                "/Resources << /Font << /F1 3 0 R >> >> >>").encode()

    objs[1] = node(kids, 2, None, leaves(kids) if count is None else count)
    return _assemble(objs, 1, 4)
