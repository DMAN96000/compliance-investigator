"""Conservative parser for the fictional rule/calculation/filter expression language.

Grammar (keywords are upper case; identifiers are upper case with a known prefix)::

    expr     := or
    or       := and ( "OR" and )*
    and      := not ( "AND" not )*
    not      := "NOT" not | compare
    compare  := sum [ cmpop sum | ["NOT"] "IN" ( list | REF_ident ) ]
    cmpop    := "<" | "<=" | ">" | ">=" | "==" | "!="
    sum      := term ( ("+" | "-") term )*
    term     := unary ( ("*" | "/") unary )*
    unary    := "-" unary | primary
    primary  := NUMBER | STRING | IDENT | FUNC "(" expr ("," expr)* ")" | "(" expr ")"
    list     := "(" literal ("," literal)* ")"

Identifier classes (exact prefixes): ``CALC_`` calculation definitions,
``FIELD_`` raw data fields, ``FILTER_`` reusable filters, ``REF_`` reference
lists. Functions: ``ABS``, ``MIN``, ``MAX``.

Anything else (unknown functions, lower-case words, unknown identifier classes,
stray characters) is reported as unsupported syntax. Nothing is guessed. Other
syntaxes can be supported by implementing :class:`ExpressionDialect` and
passing it to :func:`parse`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, Protocol, Union

REF_PREFIXES = {"CALC_": "calculation", "FIELD_": "field", "FILTER_": "filter", "REF_": "reference_list"}
FUNCTIONS = {"ABS": (1, 1), "MIN": (2, 8), "MAX": (2, 8)}
KEYWORDS = {"AND", "OR", "NOT", "IN", "TRUE", "FALSE"}
CMP_OPS = {"<", "<=", ">", ">=", "==", "!="}

_TOKEN = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<number>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)
  | (?P<string>'(?:[^'\\]|\\.)*')
  | (?P<op><=|>=|==|!=|<|>|\+|-|\*|/|\(|\)|,)
  | (?P<word>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<bad>.)
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    pos: int


# ----------------------------------------------------------------------- AST
@dataclass(frozen=True)
class Num:
    value: float


@dataclass(frozen=True)
class Str:
    value: str


@dataclass(frozen=True)
class Bool:
    value: bool


@dataclass(frozen=True)
class Ref:
    kind: str  # calculation | field | filter | reference_list
    name: str
    pos: int = 0


@dataclass(frozen=True)
class Call:
    func: str
    args: tuple["Node", ...]


@dataclass(frozen=True)
class Neg:
    operand: "Node"


@dataclass(frozen=True)
class BinOp:
    op: str  # + - * /
    left: "Node"
    right: "Node"


@dataclass(frozen=True)
class Compare:
    op: str
    left: "Node"
    right: "Node"


@dataclass(frozen=True)
class InList:
    operand: "Node"
    values: Union[tuple["Node", ...], Ref]
    negated: bool = False


@dataclass(frozen=True)
class BoolOp:
    op: str  # AND | OR
    operands: tuple["Node", ...]


@dataclass(frozen=True)
class Not:
    operand: "Node"


Node = Union[Num, Str, Bool, Ref, Call, Neg, BinOp, Compare, InList, BoolOp, Not]


@dataclass
class SyntaxIssue:
    message: str
    pos: int


@dataclass
class ParseResult:
    text: str
    ast: Optional[Node]
    issues: list[SyntaxIssue] = field(default_factory=list)
    references: list[Ref] = field(default_factory=list)  # from the AST when parsed
    token_references: list[Ref] = field(default_factory=list)  # lexical only, when unparsed

    @property
    def supported(self) -> bool:
        return self.ast is not None and not self.issues

    def ids(self, kind: Optional[str] = None) -> list[str]:
        refs = self.references if self.supported else self.token_references
        out: list[str] = []
        for r in refs:
            if (kind is None or r.kind == kind) and r.name not in out:
                out.append(r.name)
        return out


class ExpressionDialect(Protocol):
    """Extension point for enterprise syntaxes: translate to this AST or report issues."""

    name: str

    def parse(self, text: str) -> ParseResult: ...


class UnsupportedSyntax(Exception):
    def __init__(self, message: str, pos: int):
        super().__init__(message)
        self.pos = pos


def ref_kind(name: str) -> Optional[str]:
    for prefix, kind in REF_PREFIXES.items():
        if name.startswith(prefix) and len(name) > len(prefix):
            return kind
    return None


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    for m in _TOKEN.finditer(text):
        kind = m.lastgroup
        if kind == "ws":
            continue
        tokens.append(Token(kind or "bad", m.group(), m.start()))
    return tokens


class _Parser:
    def __init__(self, tokens: list[Token]):
        self.toks = tokens
        self.i = 0

    def peek(self) -> Optional[Token]:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def next(self) -> Token:
        tok = self.peek()
        if tok is None:
            raise UnsupportedSyntax("unexpected end of expression", self.toks[-1].pos if self.toks else 0)
        self.i += 1
        return tok

    def accept(self, text: str) -> bool:
        tok = self.peek()
        if tok is not None and tok.text == text and tok.kind in ("op", "word"):
            self.i += 1
            return True
        return False

    def expect(self, text: str) -> None:
        tok = self.peek()
        if not self.accept(text):
            raise UnsupportedSyntax(f"expected '{text}'", tok.pos if tok else -1)

    def parse(self) -> Node:
        node = self.or_()
        tok = self.peek()
        if tok is not None:
            raise UnsupportedSyntax(f"unexpected token '{tok.text}'", tok.pos)
        return node

    def or_(self) -> Node:
        items = [self.and_()]
        while self.accept("OR"):
            items.append(self.and_())
        return items[0] if len(items) == 1 else BoolOp("OR", tuple(items))

    def and_(self) -> Node:
        items = [self.not_()]
        while self.accept("AND"):
            items.append(self.not_())
        return items[0] if len(items) == 1 else BoolOp("AND", tuple(items))

    def not_(self) -> Node:
        tok = self.peek()
        if tok is not None and tok.kind == "word" and tok.text == "NOT":
            nxt = self.toks[self.i + 1] if self.i + 1 < len(self.toks) else None
            if not (nxt is not None and nxt.text == "IN"):
                self.i += 1
                return Not(self.not_())
        return self.compare()

    def compare(self) -> Node:
        left = self.sum_()
        tok = self.peek()
        if tok is None:
            return left
        if tok.kind == "op" and tok.text in CMP_OPS:
            self.i += 1
            return Compare(tok.text, left, self.sum_())
        negated = False
        if tok.kind == "word" and tok.text == "NOT":
            nxt = self.toks[self.i + 1] if self.i + 1 < len(self.toks) else None
            if nxt is not None and nxt.text == "IN":
                self.i += 1
                negated = True
        if self.accept("IN"):
            nxt = self.peek()
            if nxt is not None and nxt.kind == "word" and ref_kind(nxt.text) == "reference_list":
                self.i += 1
                return InList(left, Ref("reference_list", nxt.text, nxt.pos), negated)
            self.expect("(")
            values = [self.literal()]
            while self.accept(","):
                values.append(self.literal())
            self.expect(")")
            return InList(left, tuple(values), negated)
        return left

    def literal(self) -> Node:
        tok = self.next()
        if tok.kind == "string":
            return Str(_unquote(tok.text))
        if tok.kind == "number":
            return Num(float(tok.text))
        raise UnsupportedSyntax(f"IN list accepts only literals, found '{tok.text}'", tok.pos)

    def sum_(self) -> Node:
        node = self.term()
        while True:
            tok = self.peek()
            if tok is not None and tok.kind == "op" and tok.text in ("+", "-"):
                self.i += 1
                node = BinOp(tok.text, node, self.term())
            else:
                return node

    def term(self) -> Node:
        node = self.unary()
        while True:
            tok = self.peek()
            if tok is not None and tok.kind == "op" and tok.text in ("*", "/"):
                self.i += 1
                node = BinOp(tok.text, node, self.unary())
            else:
                return node

    def unary(self) -> Node:
        if self.accept("-"):
            return Neg(self.unary())
        return self.primary()

    def primary(self) -> Node:
        tok = self.next()
        if tok.kind == "number":
            return Num(float(tok.text))
        if tok.kind == "string":
            return Str(_unquote(tok.text))
        if tok.kind == "op" and tok.text == "(":
            node = self.or_()
            self.expect(")")
            return node
        if tok.kind == "word":
            if tok.text in ("TRUE", "FALSE"):
                return Bool(tok.text == "TRUE")
            nxt = self.peek()
            if nxt is not None and nxt.text == "(":
                if tok.text not in FUNCTIONS:
                    raise UnsupportedSyntax(f"unknown function '{tok.text}'", tok.pos)
                self.i += 1
                args = [self.or_()]
                while self.accept(","):
                    args.append(self.or_())
                self.expect(")")
                lo, hi = FUNCTIONS[tok.text]
                if not lo <= len(args) <= hi:
                    raise UnsupportedSyntax(f"{tok.text} takes {lo}-{hi} arguments, got {len(args)}", tok.pos)
                return Call(tok.text, tuple(args))
            if tok.text in KEYWORDS:
                raise UnsupportedSyntax(f"unexpected keyword '{tok.text}'", tok.pos)
            kind = ref_kind(tok.text)
            if kind is None:
                raise UnsupportedSyntax(f"unknown identifier '{tok.text}' (no recognized prefix)", tok.pos)
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*", tok.text):
                raise UnsupportedSyntax(f"identifier '{tok.text}' must be upper case", tok.pos)
            return Ref(kind, tok.text, tok.pos)
        if tok.kind == "bad":
            raise UnsupportedSyntax(f"unsupported character '{tok.text}'", tok.pos)
        raise UnsupportedSyntax(f"unexpected token '{tok.text}'", tok.pos)


def _unquote(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text[1:-1])


def walk(node: Node):
    yield node
    if isinstance(node, (Call,)):
        for a in node.args:
            yield from walk(a)
    elif isinstance(node, (Neg, Not)):
        yield from walk(node.operand)
    elif isinstance(node, (BinOp, Compare)):
        yield from walk(node.left)
        yield from walk(node.right)
    elif isinstance(node, InList):
        yield from walk(node.operand)
        if isinstance(node.values, Ref):
            yield node.values
        else:
            for v in node.values:
                yield from walk(v)
    elif isinstance(node, BoolOp):
        for o in node.operands:
            yield from walk(o)


def parse(text: Optional[str], dialect: Optional[ExpressionDialect] = None) -> ParseResult:
    if dialect is not None:
        return dialect.parse(text or "")
    text = text or ""
    if not text.strip():
        return ParseResult(text=text, ast=None, issues=[SyntaxIssue("empty expression", 0)])
    tokens = tokenize(text)
    token_refs = [
        Ref(ref_kind(t.text) or "unknown", t.text, t.pos)
        for t in tokens
        if t.kind == "word" and ref_kind(t.text) is not None
    ]
    try:
        ast = _Parser(tokens).parse()
    except UnsupportedSyntax as exc:
        return ParseResult(text=text, ast=None, issues=[SyntaxIssue(str(exc), exc.pos)], token_references=token_refs)
    refs = [n for n in walk(ast) if isinstance(n, Ref)]
    return ParseResult(text=text, ast=ast, references=refs, token_references=token_refs)


# ------------------------------------------------------------------- printing
_PREC = {"OR": 1, "AND": 2, "NOT": 3, "CMP": 4, "+": 5, "-": 5, "*": 6, "/": 6, "NEG": 7}


def _fmt_num(v: float) -> str:
    if float(v).is_integer():
        return str(int(v))
    return repr(v)


def to_text(node: Node, parent_prec: int = 0) -> str:
    """Render an AST back to canonical expression text."""
    if isinstance(node, Num):
        return _fmt_num(node.value)
    if isinstance(node, Str):
        return "'" + node.value.replace("\\", "\\\\").replace("'", "\\'") + "'"
    if isinstance(node, Bool):
        return "TRUE" if node.value else "FALSE"
    if isinstance(node, Ref):
        return node.name
    if isinstance(node, Call):
        return f"{node.func}({', '.join(to_text(a) for a in node.args)})"
    if isinstance(node, Neg):
        return "-" + to_text(node.operand, _PREC["NEG"])
    if isinstance(node, BinOp):
        p = _PREC[node.op]
        s = f"{to_text(node.left, p)} {node.op} {to_text(node.right, p + 1)}"
        return f"({s})" if p < parent_prec else s
    if isinstance(node, Compare):
        p = _PREC["CMP"]
        s = f"{to_text(node.left, p + 1)} {node.op} {to_text(node.right, p + 1)}"
        return f"({s})" if p < parent_prec else s
    if isinstance(node, InList):
        p = _PREC["CMP"]
        vals = node.values.name if isinstance(node.values, Ref) else "(" + ", ".join(to_text(v) for v in node.values) + ")"
        s = f"{to_text(node.operand, p + 1)} {'NOT IN' if node.negated else 'IN'} {vals}"
        return f"({s})" if p < parent_prec else s
    if isinstance(node, BoolOp):
        p = _PREC[node.op]
        s = f" {node.op} ".join(to_text(o, p + 1) for o in node.operands)
        return f"({s})" if p < parent_prec else s
    if isinstance(node, Not):
        return "NOT " + to_text(node.operand, _PREC["NOT"])
    raise TypeError(f"unknown node {node!r}")  # pragma: no cover
