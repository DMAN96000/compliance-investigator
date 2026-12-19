"""Read-only, standard-library text extraction from PDF files, page by page.

Covers what ordinary office-exported guides use: indirect objects and object streams, FlateDecode / ASCIIHex /
ASCII85 streams, page-tree inheritance, Form XObjects, simple fonts (standard / WinAnsi encodings and
``/Differences``) and composite fonts with a ``/ToUnicode`` CMap. It does not do OCR, decryption or layout analysis:
a scanned page or an encrypted file yields no text, and that is reported, not guessed.

Nothing here writes anywhere; the caller gets the text in memory.
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union


MAX_PAGES = 20000  # page positions read from one file
MAX_TREE_DEPTH = 64
_TOO_BIG = "the page tree is too deep or too large to verify"


class PdfError(ValueError):
    pass


@dataclass(frozen=True)
class Ref:
    num: int
    gen: int = 0


class Name(str):
    pass


@dataclass
class Stream:
    dict: dict
    raw: bytes


_WS = b" \t\r\n\x0c\x00"
_DELIM = b"()<>[]{}/%"
_NUM = re.compile(rb"[+-]?(?:\d+\.?\d*|\.\d+)")


class _Lexer:
    def __init__(self, data: bytes, pos: int = 0):
        self.d = data
        self.p = pos

    def skip(self) -> None:
        d, n = self.d, len(self.d)
        while self.p < n:
            c = d[self.p]
            if c in _WS:
                self.p += 1
            elif c == 0x25:  # % comment
                e = d.find(b"\n", self.p)
                self.p = n if e < 0 else e + 1
            else:
                break

    def value(self) -> Any:
        self.skip()
        d = self.d
        if self.p >= len(d):
            raise PdfError("unexpected end of data")
        c = d[self.p:self.p + 1]
        if c == b"<":
            if d[self.p + 1:self.p + 2] == b"<":
                self.p += 2
                out = {}
                while True:
                    self.skip()
                    if d[self.p:self.p + 2] == b">>":
                        self.p += 2
                        return out
                    k = self.value()
                    if not isinstance(k, Name):
                        raise PdfError("dictionary key is not a name")
                    out[str(k)] = self.value()
            e = d.find(b">", self.p)
            hexs = re.sub(rb"[^0-9A-Fa-f]", b"", d[self.p + 1:e])
            self.p = e + 1
            if len(hexs) % 2:
                hexs += b"0"
            return bytes.fromhex(hexs.decode())
        if c == b"(":
            return self._literal()
        if c == b"/":
            m = re.compile(rb"/([^\s()<>\[\]{}/%]*)").match(d, self.p)
            self.p = m.end()
            raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda x: bytes([int(x.group(1), 16)]), m.group(1))
            return Name(raw.decode("latin-1"))
        if c == b"[":
            self.p += 1
            out = []
            while True:
                self.skip()
                if d[self.p:self.p + 1] == b"]":
                    self.p += 1
                    return out
                out.append(self.value())
        m = _NUM.match(d, self.p)
        if m:
            self.p = m.end()
            # an indirect reference: "num gen R"
            m2 = re.compile(rb"\s+(\d+)\s+R(?![A-Za-z])").match(d, self.p)
            if m2 and b"." not in m.group(0) and not m.group(0).startswith((b"+", b"-")):
                self.p = m2.end()
                return Ref(int(m.group(0)), int(m2.group(1)))
            t = m.group(0)
            return float(t) if b"." in t else int(t)
        m = re.compile(rb"[A-Za-z'\"*]+").match(d, self.p)
        if m:
            self.p = m.end()
            w = m.group(0)
            return {b"true": True, b"false": False, b"null": None}.get(w, _Op(w.decode("latin-1")))
        self.p += 1  # unknown byte: skip it
        return None

    def _literal(self) -> bytes:
        d, out, depth = self.d, bytearray(), 0
        self.p += 1
        esc = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
        while self.p < len(d):
            c = d[self.p]
            if c == 0x5C:  # backslash
                self.p += 1
                c = d[self.p]
                if c in esc:
                    out.append(esc[c])
                    self.p += 1
                elif 0x30 <= c <= 0x37:
                    m = re.compile(rb"[0-7]{1,3}").match(d, self.p)
                    out.append(int(m.group(0), 8) & 0xFF)
                    self.p = m.end()
                elif c in (0x0D, 0x0A):
                    self.p += 2 if d[self.p:self.p + 2] == b"\r\n" else 1
                else:
                    out.append(c)
                    self.p += 1
                continue
            if c == 0x28:
                depth += 1
            elif c == 0x29:
                if depth == 0:
                    self.p += 1
                    return bytes(out)
                depth -= 1
            out.append(c)
            self.p += 1
        return bytes(out)


class _Op(str):
    """A content-stream operator or bare keyword."""


def _a85(data: bytes) -> bytes:
    data = re.sub(rb"\s", b"", data)
    if data.startswith(b"<~"):
        data = data[2:]
    data = data.split(b"~>")[0]
    out, group = bytearray(), []
    for c in data:
        if c == ord("z") and not group:
            out += b"\0\0\0\0"
            continue
        group.append(c - 33)
        if len(group) == 5:
            n = 0
            for g in group:
                n = n * 85 + g
            out += n.to_bytes(4, "big")
            group = []
    if group:
        k = len(group)
        group += [84] * (5 - k)
        n = 0
        for g in group:
            n = n * 85 + g
        out += n.to_bytes(4, "big")[: k - 1]
    return bytes(out)


def _inflate(data: bytes) -> bytes:
    try:
        return zlib.decompress(data)
    except zlib.error:
        d = zlib.decompressobj()
        try:
            return d.decompress(data)
        except zlib.error:
            return b""


def _png_unpredict(data: bytes, columns: int) -> bytes:
    row = columns + 1
    out, prev = bytearray(), bytearray(columns)
    for i in range(0, len(data) - row + 1, row):
        ft, line = data[i], bytearray(data[i + 1:i + row])
        for j in range(columns):
            a = line[j - 1] if j else 0
            b = prev[j]
            c = prev[j - 1] if j else 0
            if ft == 1:
                line[j] = (line[j] + a) & 0xFF
            elif ft == 2:
                line[j] = (line[j] + b) & 0xFF
            elif ft == 3:
                line[j] = (line[j] + (a + b) // 2) & 0xFF
            elif ft == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[j] = (line[j] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        out += line
        prev = line
    return bytes(out)


class PdfDocument:
    def __init__(self, data: bytes):
        if not data.lstrip()[:5].startswith(b"%PDF"):
            raise PdfError("not a PDF file")
        self.data = data
        self.objects: dict[int, Any] = {}
        self._scan()
        self.encrypted = any(isinstance(o, dict) and "Encrypt" in o for o in self._trailers())

    # ------------------------------------------------------------ object table
    _OBJ = re.compile(rb"(?<![0-9])(\d+)\s+(\d+)\s+obj\b")

    def _scan(self) -> None:
        d = self.data
        for m in self._OBJ.finditer(d):
            num = int(m.group(1))
            try:
                lx = _Lexer(d, m.end())
                val = lx.value()
                lx.skip()
                if isinstance(val, dict) and d.startswith(b"stream", lx.p):
                    start = lx.p + 6
                    if d[start:start + 2] == b"\r\n":
                        start += 2
                    elif d[start:start + 1] in (b"\n", b"\r"):
                        start += 1
                    length = val.get("Length")
                    end = start + length if isinstance(length, int) else -1
                    if end < 0 or d[end:end + 30].lstrip()[:9] != b"endstream":
                        end = d.find(b"endstream", start)
                        while end > start and d[end - 1:end] in (b"\n", b"\r"):
                            end -= 1
                    val = Stream(val, d[start:end])
                self.objects[num] = val  # later definitions (incremental updates) win
            except (PdfError, IndexError, ValueError, AttributeError):
                continue
        for num, obj in list(self.objects.items()):
            if isinstance(obj, Stream) and obj.dict.get("Type") == "ObjStm":
                self._unpack_objstm(obj)

    def _unpack_objstm(self, s: Stream) -> None:
        data = self.decode(s)
        n, first = s.dict.get("N", 0), s.dict.get("First", 0)
        lx = _Lexer(data)
        pairs = []
        for _ in range(int(n)):
            try:
                pairs.append((lx.value(), lx.value()))
            except PdfError:
                break
        for num, off in pairs:
            if not isinstance(num, int) or not isinstance(off, int):
                continue
            try:
                self.objects.setdefault(num, _Lexer(data, int(first) + off).value())
            except (PdfError, IndexError, ValueError, AttributeError):
                continue

    def _trailers(self) -> list[dict]:
        out = []
        for m in re.finditer(rb"trailer\s*<<", self.data):
            try:
                out.append(_Lexer(self.data, m.start() + 7).value())
            except (PdfError, IndexError, ValueError):
                pass
        out += [o.dict for o in self.objects.values() if isinstance(o, Stream) and o.dict.get("Type") == "XRef"]
        return out

    def get(self, v: Any, depth: int = 0) -> Any:
        while isinstance(v, Ref) and depth < 32:
            v = self.objects.get(v.num)
            depth += 1
        return v

    def decode(self, s: Stream) -> bytes:
        filters = self.get(s.dict.get("Filter"))
        params = self.get(s.dict.get("DecodeParms"))
        filters = filters if isinstance(filters, list) else [filters] if filters else []
        params = params if isinstance(params, list) else [params] * len(filters)
        data = s.raw
        for f, p in zip(filters, params):
            f = self.get(f)
            p = self.get(p) or {}
            if f in ("FlateDecode", "Fl"):
                data = _inflate(data)
                if isinstance(p, dict) and int(self.get(p.get("Predictor", 1)) or 1) >= 10:
                    data = _png_unpredict(data, int(self.get(p.get("Columns", 1)) or 1))
            elif f in ("ASCIIHexDecode", "AHx"):
                h = re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0])
                data = bytes.fromhex((h + b"0" * (len(h) % 2)).decode())
            elif f in ("ASCII85Decode", "A85"):
                data = _a85(data)
            else:
                return b""  # images and other encodings carry no text
        return data

    # ------------------------------------------------------------ metadata and pages
    def info(self) -> dict[str, str]:
        for t in reversed(self._trailers()):
            info = self.get(t.get("Info"))
            if isinstance(info, dict):
                return {k: _text_string(self.get(v)) for k, v in info.items() if isinstance(self.get(v), bytes)}
        return {}

    def pages(self) -> list[dict]:
        """Page dictionaries in physical order: one entry per position in the page tree.

        A page object listed more than once (for example a repeated cover) fills each position it is listed at.
        Loops are cut by checking each node against its own ancestors only. Where the tree cannot be trusted (a loop,
        an entry that does not resolve to a page or page node, a /Count that disagrees with the pages found, or a
        tree that is too deep or too large), ``order_verified`` is the number of leading pages whose position is
        still certain and ``order_problem`` says why.
        """
        root = None
        for t in reversed(self._trailers()):
            root = self.get(t.get("Root"))
            if isinstance(root, dict):
                break
        if not isinstance(root, dict):
            root = next((o for o in self.objects.values() if isinstance(o, dict) and o.get("Type") == "Catalog"), None)
        if not isinstance(root, dict):
            raise PdfError("no document catalog")
        out: list[dict] = []
        problems: list[tuple[int, str]] = []
        self._walk(self.get(root.get("Pages")), {}, out, (), problems)
        first = min(problems) if problems else None
        self.order_verified = first[0] if first else len(out)
        self.order_problem = first[1] if first else None
        return out

    def _walk(self, node: Any, inherited: dict, out: list, ancestors: tuple, problems: list) -> None:
        here = len(out)
        if not isinstance(node, dict):
            problems.append((here, "a page-tree entry does not resolve to a page"))
            return
        if id(node) in ancestors:
            problems.append((here, "the page tree refers back to itself"))
            return
        if len(ancestors) >= MAX_TREE_DEPTH or here >= MAX_PAGES:
            if not problems or problems[-1][1] != _TOO_BIG:
                problems.append((here, _TOO_BIG))
            return
        inh = dict(inherited)
        for k in ("Resources", "MediaBox"):
            if k in node:
                inh[k] = node[k]
        kids = self.get(node.get("Kids"))
        if node.get("Type") == "Page" or (kids is None and "Contents" in node):
            page = dict(node)  # a fresh entry per position, even when the same page object is listed again
            page.setdefault("Resources", inh.get("Resources"))
            out.append(page)
            return
        if not isinstance(kids, list):
            problems.append((here, "a page-tree node has no list of kids"))
            return
        for k in kids:
            self._walk(self.get(k), inh, out, ancestors + (id(node),), problems)
        count = self.get(node.get("Count"))
        if isinstance(count, int) and not isinstance(count, bool) and count != len(out) - here:
            problems.append((here, f"the page tree's /Count ({count}) does not match the {len(out) - here} "
                                   "pages it lists"))


# ------------------------------------------------------------------ fonts
_STD = {i: chr(i) for i in range(32, 127)}
_WIN = {**{i: bytes([i]).decode("cp1252", "replace") for i in range(128, 256)}, **_STD}
_MAC = {**{i: bytes([i]).decode("mac_roman", "replace") for i in range(128, 256)}, **_STD}
_GLYPHS = {"space": " ", "quotesingle": "'", "quoteright": "\u2019", "quoteleft": "\u2018", "quotedbl": '"',
           "quotedblleft": "\u201c", "quotedblright": "\u201d", "bullet": "\u2022", "endash": "\u2013",
           "emdash": "\u2014", "hyphen": "-", "period": ".", "comma": ",", "colon": ":", "semicolon": ";",
           "parenleft": "(", "parenright": ")", "slash": "/", "ampersand": "&", "percent": "%", "dollar": "$",
           "question": "?", "exclam": "!", "at": "@", "numbersign": "#", "underscore": "_", "equal": "=",
           "plus": "+", "minus": "-", "less": "<", "greater": ">", "bracketleft": "[", "bracketright": "]",
           "asterisk": "*", "fi": "fi", "fl": "fl", "ellipsis": "...", "registered": "\u00ae",
           "copyright": "\u00a9", "trademark": "\u2122", "zero": "0", "one": "1", "two": "2", "three": "3",
           "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}


def _glyph(name: str) -> Optional[str]:
    if name in _GLYPHS:
        return _GLYPHS[name]
    if len(name) == 1:
        return name
    m = re.fullmatch(r"uni([0-9A-Fa-f]{4})+", name)
    if m:
        return "".join(chr(int(name[i:i + 4], 16)) for i in range(3, len(name), 4))
    return None


def _text_string(b: bytes) -> str:
    if b.startswith(b"\xfe\xff"):
        return b[2:].decode("utf-16-be", "replace")
    if b.startswith(b"\xff\xfe"):
        return b[2:].decode("utf-16-le", "replace")
    return b.decode("cp1252", "replace")


class _Font:
    def __init__(self, doc: PdfDocument, fd: Any):
        fd = doc.get(fd) if fd is not None else {}
        fd = fd if isinstance(fd, dict) else {}
        self.composite = fd.get("Subtype") == "Type0"
        self.width = 2 if self.composite else 1
        self.cmap: dict[bytes, str] = {}
        self.ranges: list[tuple[int, int]] = []
        self.simple = dict(_WIN)
        enc = doc.get(fd.get("Encoding"))
        base = doc.get(enc.get("BaseEncoding")) if isinstance(enc, dict) else enc
        if base == "MacRomanEncoding":
            self.simple = dict(_MAC)
        if isinstance(enc, dict):
            code = 0
            for item in doc.get(enc.get("Differences")) or []:
                if isinstance(item, int):
                    code = item
                elif isinstance(item, Name):
                    g = _glyph(str(item))
                    if g is not None:
                        self.simple[code] = g
                    code += 1
        tu = doc.get(fd.get("ToUnicode"))
        if isinstance(tu, Stream):
            self._parse_cmap(doc.decode(tu))
        # glyph advances (thousandths of the font size), used only to tell word gaps from glyph runs
        self.widths: dict[int, float] = {}
        self.default_width = 500.0
        if self.composite:
            desc = doc.get(fd.get("DescendantFonts"))
            d0 = doc.get(desc[0]) if isinstance(desc, list) and desc else None
            if isinstance(d0, dict):
                self.default_width = float(doc.get(d0.get("DW")) or 1000)
                w = doc.get(d0.get("W")) or []
                i = 0
                while i + 1 < len(w):
                    a, b = doc.get(w[i]), doc.get(w[i + 1])
                    if isinstance(b, list):
                        for k, x in enumerate(b):
                            x = doc.get(x)
                            if isinstance(x, (int, float)):
                                self.widths[int(a) + k] = float(x)
                        i += 2
                    elif i + 2 < len(w) and isinstance(doc.get(w[i + 2]), (int, float)):
                        for c in range(int(a), int(b) + 1) if int(b) - int(a) < 65536 else ():
                            self.widths[c] = float(doc.get(w[i + 2]))
                        i += 3
                    else:
                        break
        else:
            first = doc.get(fd.get("FirstChar"))
            ws = doc.get(fd.get("Widths"))
            if isinstance(first, int) and isinstance(ws, list):
                for k, x in enumerate(ws):
                    x = doc.get(x)
                    if isinstance(x, (int, float)):
                        self.widths[first + k] = float(x)

    def advance(self, s: bytes) -> float:
        w = self.width if (self.composite or self.cmap) else 1
        return sum(self.widths.get(int.from_bytes(s[i:i + w], "big"), self.default_width)
                   for i in range(0, len(s), w))

    def _parse_cmap(self, data: bytes) -> None:
        def hexb(t: bytes) -> bytes:
            h = re.sub(rb"[^0-9A-Fa-f]", b"", t)
            return bytes.fromhex((h + b"0" * (len(h) % 2)).decode())

        def uni(b: bytes) -> str:
            return b.decode("utf-16-be", "replace") if len(b) % 2 == 0 else b.decode("latin-1")

        for block in re.findall(rb"begincodespacerange(.*?)endcodespacerange", data, re.S):
            for lo, hi in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
                self.width = len(hexb(lo))
        for block in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
            for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", block):
                self.cmap[hexb(src)] = uni(hexb(dst))
        for block in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
            for lo, hi, rest in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(\[[^\]]*\]|<[0-9A-Fa-f]*>)", block):
                lo_b, hi_b = hexb(lo), hexb(hi)
                a, z, w = int.from_bytes(lo_b, "big"), int.from_bytes(hi_b, "big"), len(lo_b)
                if z - a > 65535:
                    continue
                if rest.startswith(b"["):
                    for i, d in enumerate(re.findall(rb"<([0-9A-Fa-f]*)>", rest)):
                        self.cmap[(a + i).to_bytes(w, "big")] = uni(hexb(d))
                else:
                    base = hexb(rest[1:-1])
                    bi = int.from_bytes(base, "big")
                    for i in range(z - a + 1):
                        self.cmap[(a + i).to_bytes(w, "big")] = uni((bi + i).to_bytes(len(base), "big"))

    def decode(self, s: bytes) -> str:
        if self.cmap:
            out, i, w = [], 0, self.width
            while i < len(s):
                chunk = s[i:i + w]
                if chunk in self.cmap:
                    out.append(self.cmap[chunk])
                    i += w
                elif w > 1 and s[i:i + 1] in self.cmap:
                    out.append(self.cmap[s[i:i + 1]])
                    i += 1
                else:
                    i += w
            return "".join(out)
        if self.composite:
            return ""  # composite font without a ToUnicode map: codes are glyph ids, not text
        return "".join(self.simple.get(c, "") for c in s)


# ------------------------------------------------------------------ content streams
def _page_text(doc: PdfDocument, content: bytes, resources: Any, depth: int = 0) -> str:
    resources = doc.get(resources) or {}
    fonts_dict = doc.get(resources.get("Font")) if isinstance(resources, dict) else None
    xobjects = doc.get(resources.get("XObject")) if isinstance(resources, dict) else None
    cache: dict[str, _Font] = {}
    font: Optional[_Font] = None
    out: list[str] = []
    stack: list[Any] = []
    fs, scale = 10.0, 1.0           # font size and text-matrix scale
    lx0 = ly0 = 0.0                 # start of the current text line
    x: Optional[float] = None       # current pen position on the line, user space
    yprev: Optional[float] = None   # baseline of the last text shown
    lx = _Lexer(content)

    def emit(t: str) -> None:
        if t:
            out.append(t)

    def newline() -> None:
        if out and not out[-1].endswith("\n"):
            out.append("\n")

    def space() -> None:
        if out and not out[-1].endswith((" ", "\n")):
            out.append(" ")

    def move_to(nx: float, ny: float) -> None:
        nonlocal x
        if yprev is not None and abs(ny - yprev) > 0.5 * max(scale, 1e-6):
            newline()
        elif x is not None and nx - x > 0.18 * fs * scale:
            space()
        elif x is not None and nx < x - 0.5 * fs * scale:
            space()  # moved back on the same baseline: a new column or cell
        x = nx

    def show(b: bytes) -> None:
        nonlocal x, yprev
        f = font or _Font(doc, None)
        emit(f.decode(b))
        if x is not None:
            x += f.advance(b) / 1000.0 * fs * scale
        yprev = ly0

    while True:
        lx.skip()
        if lx.p >= len(content):
            break
        if content.startswith(b"BI", lx.p) and content[lx.p + 2:lx.p + 3] in _WS:
            e = content.find(b"EI", lx.p)  # inline image: skip its data
            lx.p = len(content) if e < 0 else e + 2
            stack.clear()
            continue
        try:
            v = lx.value()
        except (PdfError, IndexError, ValueError, AttributeError):
            break
        if not isinstance(v, _Op):
            stack.append(v)
            continue
        op = str(v)
        nums = [a for a in stack if isinstance(a, (int, float))]
        if op == "Tf" and len(stack) >= 2 and isinstance(stack[-2], Name):
            name = str(stack[-2])
            if name not in cache:
                cache[name] = _Font(doc, (fonts_dict or {}).get(name) if isinstance(fonts_dict, dict) else None)
            font = cache[name]
            if isinstance(stack[-1], (int, float)) and stack[-1]:
                fs = abs(float(stack[-1]))
        elif op == "BT":
            lx0 = ly0 = 0.0
        elif op in ("Tj", "'", '"') and stack and isinstance(stack[-1], bytes):
            if op != "Tj":
                ly0 -= fs * scale
                x = lx0
                newline()
            show(stack[-1])
        elif op == "TJ" and stack and isinstance(stack[-1], list):
            for item in stack[-1]:
                if isinstance(item, bytes):
                    show(item)
                elif isinstance(item, (int, float)):
                    if item < -180:
                        space()
                    if x is not None:
                        x -= item / 1000.0 * fs * scale
        elif op in ("Td", "TD") and len(nums) >= 2:
            tx, ty = nums[-2], nums[-1]
            lx0, ly0 = lx0 + tx * scale, ly0 + ty * scale
            move_to(lx0, ly0)
        elif op == "Tm" and len(nums) >= 6:
            a, b_, c, d, e, f = nums[-6:]
            scale = (a * a + b_ * b_) ** 0.5 or 1.0
            lx0, ly0 = e, f
            move_to(e, f)
        elif op == "T*":
            ly0 -= fs * scale
            x = lx0
            newline()
        elif op == "Do" and stack and isinstance(stack[-1], Name) and isinstance(xobjects, dict) and depth < 4:
            xo = doc.get(xobjects.get(str(stack[-1])))
            if isinstance(xo, Stream) and xo.dict.get("Subtype") == "Form":
                newline()
                emit(_page_text(doc, doc.decode(xo), xo.dict.get("Resources") or resources, depth + 1))
                newline()
                x = yprev = None
        stack.clear()
    text = "".join(out)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    return re.sub(r" *\n *", "\n", text).strip()


@dataclass
class PdfText:
    path: Path
    metadata_title: str
    pages: list[str] = field(default_factory=list)
    problem: Optional[str] = None
    order_verified: Optional[int] = None  # leading pages whose physical position is verified; None: all of them
    order_problem: Optional[str] = None


def read_pdf(path: Union[str, Path]) -> PdfText:
    """Text of each physical page (page n is ``pages[n-1]``). Problems are returned, not raised.

    When the page tree cannot be trusted, pages from ``order_verified + 1`` on have no verified position.
    """
    p = Path(path)
    try:
        doc = PdfDocument(p.read_bytes())
    except (OSError, PdfError) as exc:
        return PdfText(p, "", [], f"could not read: {exc}")
    if doc.encrypted:
        return PdfText(p, "", [], "encrypted PDF; not read")
    try:
        title = doc.info().get("Title", "").strip()
        pages = []
        for page in doc.pages():
            contents = doc.get(page.get("Contents"))
            parts = contents if isinstance(contents, list) else [contents]
            data = b"\n".join(doc.decode(s) for s in (doc.get(c) for c in parts) if isinstance(s, Stream))
            pages.append(_page_text(doc, data, page.get("Resources")))
    except (PdfError, RecursionError) as exc:
        return PdfText(p, "", [], f"could not read: {exc}")
    problem = None if any(pages) else "no extractable text (scanned or image-only?)"
    verified = None if doc.order_problem is None else doc.order_verified
    return PdfText(p, title, pages, problem, verified, doc.order_problem)
