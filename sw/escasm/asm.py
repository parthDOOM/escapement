"""Assembler for Escapement.

Syntax (one statement per line; `;` or `#` starts a comment):

    label:                      define a label at the current word address
    MNEMONIC operands           instruction (case-insensitive), operands comma-separated
    .equ NAME, expr             constant
    .default NAME, expr         constant, unless NAME is defined above (a parameter that a
                                file including this one, or an earlier .equ, can preset)
    .assert expr[, message]     assembly fails unless expr is non-zero
    .include "file.asm"         a module, with its own names (see `assemble`)
    .org expr                   set the current word address; expr may not depend on a label
                                that moves with it
    .word expr                  emit a raw 32-bit word
    .tape addr, w0, w1, ...     initial tape words from addr (host-loaded with WRITE_TAPE)
    .tapeb addr, b0, b1, ...    initial tape bytes from addr, packed little-endian
    .entry ctx, label           context `ctx` starts at `label` and is enabled
    .own pin, ctx               context `ctx` owns its pin `pin`: 0..7 in bank A; in bank B
                                0..4, which are B0..B4 (also written B0..B4)
    .od pin                     bank A pin `pin` is open-drain
    .bank ctx                   context `ctx` uses bank B; put it before that
                                context's .own lines
    .pair ctx                   context `ctx` also takes the slot of context ctx ^ 2, which
                                must not be enabled
    .span ctx                   (3.1) context `ctx` has 512 words: addresses 0..255 in its
                                own page and 256..511 in the page of context ctx ^ 2, which
                                must not be enabled. One per source; the image is then
                                paged (1,024 words): page 0 holds words 0..255 for every
                                context of the source, page 1 words 256..511
    .if expr / .else / .endif   (3.4) assemble the lines up to .else or .endif only if expr
                                is non-zero, else those after .else; nestable. expr may use
                                only names defined above it, and the lines not taken define
                                nothing (no labels, no constants)

Operands: registers r0..r5; integers (123, 0x7B, 0b1111011); labels and .equ names;
`LSB`/`MSB` for dir; expressions of whole numbers with
`+ - * // % << >> | & ^ ~ ( )` and comparisons (1 or 0). A name may be used before its
definition. A tape or program word is a 32-bit value, unsigned or two's complement.
Unused memory in the image is 0x00000000, which is ILLEGAL, so stray fetches trap. A host loads
a page only up to its last word that is not 0 (eschost.protocol.page_loads): past it, the chip
keeps what an earlier program left.
"""

from __future__ import annotations

import ast
import copy
import json
import operator
import re
from dataclasses import dataclass, field
from pathlib import Path

from .isa import ISA, Opcode, load_isa


class AsmError(Exception):
    pass


class AssertFailed(AsmError):
    """A `.assert` of the source is false: a parameter the program refuses, not a broken source."""


KEYWORDS = {"LSB": 0, "MSB": 1}


def _not_keyword(name: str, where: str) -> None:
    """A keyword is read as its value in every expression (any case), so a symbol of that
    name would never be read: refuse it rather than let `.default LSB, 240` mean 0."""
    if name.split(".")[-1].upper() in KEYWORDS:
        raise AsmError(f"{where}: '{name}' is a keyword ({'/'.join(KEYWORDS)}), not a name")
REGS = {"r0": 0, "r1": 1, "r2": 2, "r3": 3, "r4": 4, "r5": 5}

# Operand order per format (assembly syntax), mapped to encoding fields.
SYNTAX = {
    "N": [],
    "I8": ["code"],
    "R": ["rd", "rs"],
    "RD": ["rd"],
    "RS": ["rs"],
    "I16": ["rd", "imm"],
    "SH": ["rd", "n"],
    "B": ["target"],
    "L16": ["imm"],
    "T24": ["imm"],
    "P": ["mask", "value", "oe"],
    "PR": ["mask", "rs", "oe"],
    "PX": ["mask", "dir", "oe"],
    "PS": ["pin", "dir"],
    "PW": ["mask", "value"],
    "TM": ["ra", "rb", "imm"],
}
REG_FIELDS = {"rd", "rs", "ra", "rb"}


@dataclass
class Image:
    words: list[int]
    entry_pcs: list[int]
    ctx_enable: list[bool]
    pin_owned: list[bool]       # physical pins 0..12 (8..12: bank B)
    pin_owner: list[int]
    pin_od: list[bool]          # bank A only
    symbols: dict[str, int] = field(default_factory=dict)
    listing: list[str] = field(default_factory=list)
    used_words: int = 0
    # tape initial contents (host-loaded with WRITE_TAPE; the SRAM powers up undefined)
    tape: list[int] = field(default_factory=lambda: [0] * 256)
    tape_used: list[int] = field(default_factory=list)   # addresses set by .tape
    # contexts whose logical pins are bank B
    ctx_bank: list[bool] = field(default_factory=lambda: [False] * 4)
    # pair mode: contexts that also take their partner's slot (context k ^ 2, which is off)
    ctx_pair: list[bool] = field(default_factory=lambda: [False] * 4)
    # Program pages: the 256-word page of the 1,024-word program store each
    # context fetches from. An image of 256 words is page 0 alone (every context on it).
    ctx_page: list[int] = field(default_factory=lambda: [0] * 4)
    # Span (3.1): contexts that also fetch from their partner's page (ctx_page[k ^ 2]),
    # with a 9-bit PC, so their program has 512 words
    ctx_span: list[bool] = field(default_factory=lambda: [False] * 4)
    # Understudy (4.0, docs/11 9.1): pair p's context 2p + 1 repeats context 2p one tick behind
    ctx_under: list[bool] = field(default_factory=lambda: [False] * 2)
    # Tape words that need not hold this image's value where its program starts, because a
    # program that ran before a live reload may have written them (eschost.live). Not part of
    # the image file; escert takes none of them as constant.
    tape_unsure: frozenset = frozenset()
    # Where each program word was written, "file:line" by its address (not in the image file)
    lines: dict[int, str] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
        # images from tools without bank B describe 8 pins; bank B pins are then unowned
        self.pin_owned = list(self.pin_owned) + [False] * (13 - len(self.pin_owned))
        self.pin_owner = list(self.pin_owner) + [0] * (13 - len(self.pin_owner))

    # Packed forms matching the esc_core configuration ports (docs/11-SEMANTICS.md §10).
    @property
    def entry_pcs_packed(self) -> int:
        return sum((pc & 0xFF) << (8 * k) for k, pc in enumerate(self.entry_pcs))

    @property
    def ctx_enable_mask(self) -> int:
        return sum(1 << k for k, e in enumerate(self.ctx_enable) if e)

    @property
    def pin_owned_mask(self) -> int:
        return sum(1 << i for i, o in enumerate(self.pin_owned) if o)

    @property
    def pin_owner_packed(self) -> int:
        return sum((o & 3) << (2 * i) for i, o in enumerate(self.pin_owner))

    @property
    def pin_od_mask(self) -> int:
        return sum(1 << i for i, o in enumerate(self.pin_od) if o)

    @property
    def ctx_bank_mask(self) -> int:
        return sum(1 << k for k, b in enumerate(self.ctx_bank) if b)

    @property
    def ctx_pair_mask(self) -> int:
        return sum(1 << k for k, p in enumerate(self.ctx_pair) if p)

    @property
    def ctx_span_mask(self) -> int:
        """WRITE_CFG byte 15 (3.1): bit k set if context k spans."""
        return sum(1 << k for k, p in enumerate(self.ctx_span) if p)

    @property
    def ctx_under_mask(self) -> int:
        """WRITE_CFG byte 15 bits 5:4 (4.0): bit p set if pair p has an understudy."""
        return sum(1 << p for p, u in enumerate(self.ctx_under) if u)

    @property
    def ctx_page_packed(self) -> int:
        """WRITE_CFG byte 14: bits 2k+1:2k are context k's page."""
        return sum((p & 3) << (2 * k) for k, p in enumerate(self.ctx_page))

    @property
    def uses_bank_b(self) -> bool:
        return any(self.ctx_bank) or any(self.pin_owned[8:])

    def to_json(self) -> str:
        return json.dumps({
            "words": [f"{w:08x}" for w in self.words],
            "entry_pcs": self.entry_pcs, "ctx_enable": self.ctx_enable,
            "pin_owned": self.pin_owned, "pin_owner": self.pin_owner, "pin_od": self.pin_od,
            "ctx_bank": self.ctx_bank, "ctx_pair": self.ctx_pair, "ctx_page": self.ctx_page,
            **({"ctx_span": self.ctx_span} if any(self.ctx_span) else {}),
            **({"ctx_under": self.ctx_under} if any(self.ctx_under) else {}),
            "symbols": self.symbols, "used_words": self.used_words,
            "tape": {f"{a}": f"{self.tape[a]:08x}" for a in self.tape_used},
        }, indent=1)

    def check(self) -> "Image":
        """Raise ValueError unless every field is one the chip's configuration can hold as it is
        written here. The packed bytes keep two bits of a page and eight of an entry point, so a
        page 4 would be checked as page 4 and run as page 0."""
        def every(name, values, count, ok):
            if len(values) != count or not all(type(v) is int or type(v) is bool for v in values) \
                    or not all(ok(v) for v in values):
                raise ValueError(f"image: bad {name}")
        if len(self.words) not in (PAGE_WORDS, 2 * PAGE_WORDS, PAGES * PAGE_WORDS):
            raise ValueError(f"image: {len(self.words)} words")
        every("words", self.words, len(self.words), lambda v: 0 <= v < 1 << 32)
        every("tape", self.tape, 256, lambda v: 0 <= v < 1 << 32)
        every("tape addresses", self.tape_used, len(self.tape_used), lambda v: 0 <= v < 256)
        every("entry_pcs", self.entry_pcs, 4, lambda v: 0 <= v < PAGE_WORDS)
        every("ctx_page", self.ctx_page, 4, lambda v: 0 <= v < PAGES)
        every("pin_owner", self.pin_owner, 13, lambda v: 0 <= v < 4)
        for name in ("ctx_enable", "ctx_bank", "ctx_pair", "ctx_span"):
            every(name, getattr(self, name), 4, lambda v: v in (0, 1))
        every("ctx_under", self.ctx_under, 2, lambda v: v in (0, 1))
        every("pin_owned", self.pin_owned, 13, lambda v: v in (0, 1))
        every("pin_od", self.pin_od, 8, lambda v: v in (0, 1))
        return self

    @classmethod
    def from_json(cls, text: str) -> "Image":
        d = json.loads(text)
        tape = [0] * 256
        for a, w in d.get("tape", {}).items():
            tape[int(a)] = int(w, 16)
        return cls([int(w, 16) for w in d["words"]], d["entry_pcs"], d["ctx_enable"],
                   d["pin_owned"], d["pin_owner"], d["pin_od"], d.get("symbols", {}),
                   [], d.get("used_words", 0), tape, sorted(int(a) for a in d.get("tape", {})),
                   d.get("ctx_bank", [False] * 4), d.get("ctx_pair", [False] * 4),
                   d.get("ctx_page", [0] * 4), d.get("ctx_span", [False] * 4),
                   d.get("ctx_under", [False] * 2)).check()


PAGE_WORDS, PAGES = 256, 4


def spans(image: Image, ctx: int) -> bool:
    """Context ctx spans (3.1, §3): ctx_span set and its partner ctx ^ 2 not enabled."""
    return bool(image.ctx_span[ctx]) and not image.ctx_enable[ctx ^ 2]


def has_understudy(image: Image, ctx: int) -> bool:
    """Context ctx is in a pair with an understudy (4.0, docs/11 9.1)."""
    k = ctx & 2
    lent = [image.ctx_pair[j] and not image.ctx_enable[j ^ 2] for j in (k, k + 1)]        # (both paired, or neither)
    return bool(image.ctx_under[ctx >> 1] and image.ctx_enable[k] and image.ctx_enable[k + 1] and lent[0] == lent[1])


def owns(image: Image, ctx: int, pin: int) -> bool:
    """Context ctx owns physical pin `pin` (docs/11 5; 9.1: a pair with an understudy shares its pins)."""
    o = image.pin_owner[pin]
    return bool(image.pin_owned[pin]) and (o >> 1 == ctx >> 1 if has_understudy(image, ctx) else o == ctx)


def understudy(image: Image, page: int | None = None, other: Image | None = None) -> Image:
    """The one-page, one-context image with an understudy (4.0): its program in contexts k and k + 1,
    k its context rounded down to 0 or 2. With `page`, the understudy has its own copy in that page, which
    a live update needs; else both fetch the same words. With `other`, the understudy runs that image's program
    from that page: built for the same context and pins, and for the same tape where both set a word."""
    on = [k for k in range(4) if image.ctx_enable[k]]
    if len(on) != 1 or len(image.words) != PAGE_WORDS:
        raise ValueError("an understudy needs a one-page image with one context")
    c, k = on[0], on[0] & 2
    v = copy.copy(image)
    if other is not None:
        if page is None:
            raise ValueError("a second program needs a page of its own")
        if len(other.words) != PAGE_WORDS or [k for k in range(4) if other.ctx_enable[k]] != on:
            raise ValueError(f"the second program is not a one-page image of context {c} alone")
        differ = [n for n in ("ctx_bank", "ctx_pair", "pin_owned", "pin_owner", "pin_od")
                  if list(getattr(image, n)) != list(getattr(other, n))]
        if differ:
            raise ValueError(f"the two programs differ in {', '.join(differ)}")
        clash = [a for a in sorted(set(image.tape_used) & set(other.tape_used)) if image.tape[a] != other.tape[a]]
        if clash:
            raise ValueError(f"the two programs set tape word {clash[0]} differently")
        v.tape_used = sorted(set(image.tape_used) | set(other.tape_used))
        v.tape = [other.tape[a] if a in other.tape_used else w for a, w in enumerate(image.tape)]
        v.used_words = image.used_words + other.used_words
    if page is not None:
        if not 1 <= page < PAGES:
            raise ValueError("the understudy's page is 1 to 3")
        v.words = list(image.words) + [0] * (PAGE_WORDS * (PAGES - 1))
        v.words[PAGE_WORDS * page:PAGE_WORDS * (page + 1)] = (other or image).words
    for name, none in (("entry_pcs", 0), ("ctx_enable", False), ("ctx_bank", False), ("ctx_pair", False)):
        x = getattr(image, name)[c]
        setattr(v, name, [x if j >> 1 == k >> 1 else none for j in range(4)])
    if other is not None:
        v.entry_pcs[k + 1] = other.entry_pcs[c]
    v.ctx_page = [page or 0 if j == k + 1 else 0 for j in range(4)]
    v.pin_owner = [k if o == c else o for o in image.pin_owner]
    v.ctx_under = [p == k >> 1 for p in range(2)]
    return v


def page_view(image: Image, ctx: int) -> Image:
    """The program context ctx fetches, by address, with the image's configuration: what a
    context sees, so escert and the reload checks analyse it unchanged. That is its page
    (256 words; a 256-word image is its own view), or for a spanning context (3.1) 512
    words: its own page, then its partner's. A view (256 or 512 words) is its own view."""
    if len(image.words) in (PAGE_WORDS, 2 * PAGE_WORDS):
        return image
    v = copy.copy(image)
    p = image.ctx_page[ctx]
    v.words = list(image.words[PAGE_WORDS * p:PAGE_WORDS * (p + 1)])
    if spans(image, ctx):
        q = image.ctx_page[ctx ^ 2]
        v.words += image.words[PAGE_WORDS * q:PAGE_WORDS * (q + 1)]
    v.ctx_page = [0] * PAGES
    return v


def _span_ctx(img: Image) -> int | None:
    """The spanning context of an assembled spanning image (3.1), else None."""
    ks = [k for k in range(4) if img.ctx_span[k]]
    return ks[0] if ks else None


def paged(pages: dict[int, Image]) -> Image:
    """One 1,024-word image from up to four images, image `pages[p]` in page p.
    Every context an image enables fetches from that image's page (a combined image's
    contexts share it). An image is 256 words, or a spanning image (3.1, `.span k`), which
    takes two pages: its words 0..255 go to page p and its words 256..511 to page p + 1,
    which becomes the page of its spanning context's partner k ^ 2. Refused: a context
    enabled by two images, a page taken by two, the partner of a spanning context enabled,
    a pin owned by two, a tape word set differently by two, a page out of range."""
    words = [0] * (PAGE_WORDS * PAGES)
    entry, enable, page = [0] * 4, [False] * 4, [0] * 4
    owned, owner, od = [False] * 13, [0] * 13, [False] * 8
    bank, pair, tape, tape_used = [False] * 4, [False] * 4, [0] * 256, set()
    span, taken, span_partner, under = [False] * 4, {}, {}, [False] * 2
    used = 0
    for p, img in sorted(pages.items()):
        sk = _span_ctx(img)
        own = [p] if sk is None else [p, p + 1]
        for q in own:
            if not 0 <= q < PAGES:
                raise ValueError(f"page {q} out of range 0..{PAGES - 1}"
                                 + (" (a spanning image takes pages p and p + 1)" if q != p else ""))
            if q in taken:
                raise ValueError(f"page {q} is taken by two images (pages {taken[q]} and {p})")
            taken[q] = p
        if sk is None and len(img.words) != PAGE_WORDS:
            raise ValueError(f"page {p}: an image of {len(img.words)} words (256 expected)")
        words[PAGE_WORDS * p:PAGE_WORDS * (p + 1)] = [w & 0xFFFFFFFF for w in img.words[:PAGE_WORDS]]
        if sk is not None:
            if len(img.words) != PAGE_WORDS * PAGES:
                raise ValueError(f"page {p}: a spanning image of {len(img.words)} words")
            words[PAGE_WORDS * (p + 1):PAGE_WORDS * (p + 2)] = [
                w & 0xFFFFFFFF for w in img.words[PAGE_WORDS:2 * PAGE_WORDS]]
            span[sk], span_partner[sk ^ 2] = True, (sk, p + 1)
        used += img.used_words
        for k in range(4):
            if not img.ctx_enable[k]:
                continue
            if enable[k]:
                raise ValueError(f"context {k} is enabled by two images (pages {page[k]} and {p})")
            enable[k], entry[k], page[k] = True, img.entry_pcs[k], p
            bank[k], pair[k] = bool(img.ctx_bank[k]), bool(img.ctx_pair[k])
            under[k >> 1] |= bool(img.ctx_under[k >> 1])
        for i in range(13):
            if img.pin_owned[i]:
                if owned[i]:
                    raise ValueError(f"pin {i} is owned by two images")
                owned[i], owner[i] = True, img.pin_owner[i]
                if i < 8:
                    od[i] = bool(img.pin_od[i])
        for a in img.tape_used:
            if a in tape_used and tape[a] != img.tape[a]:
                raise ValueError(f"tape word {a} is set differently by two images")
            tape[a] = img.tape[a]
            tape_used.add(a)
    for k in range(4):
        if pair[k] and enable[k ^ 2]:
            raise ValueError(f"context {k} is paired, but another image enables its partner {k ^ 2} "
                             "(the pair would be lost: its slot is not free)")
    for j, (sk, q) in span_partner.items():
        if enable[j]:
            raise ValueError(f"context {j} is enabled, but it is the partner of spanning "
                             f"context {sk}, which uses its page")
        page[j] = q
    return Image(words, entry, enable, owned, owner, od, {}, [], used, tape,
                 sorted(tape_used), bank, pair, page, span, ctx_under=under)


_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.BitOr: operator.or_, ast.BitAnd: operator.and_, ast.BitXor: operator.xor,
           ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
           ast.LShift: operator.lshift, ast.RShift: operator.rshift}
_UNARY = {ast.Invert: operator.invert, ast.USub: operator.neg, ast.UAdd: operator.pos}
# comparisons (1 or 0), for .assert and .if
_COMPARE = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
            ast.Gt: operator.gt, ast.GtE: operator.ge}
_MAX_SHIFT = 4096               # a larger count is a mistake, and 1 << 10**9 takes a gigabyte


def _eval(expr: str, symbols: dict[str, int], line: int, allow_undefined: bool) -> int:
    """The value of an integer expression. With allow_undefined (a pass before the last) a name
    that is not defined yet reads 0, and so does an expression that such a 0 makes impossible."""
    def value(node) -> int:
        if isinstance(node, ast.Expression):
            return value(node.body)
        if isinstance(node, ast.Constant):
            if type(node.value) is not int:
                raise AsmError(f"{line}: '{ast.unparse(node)}' in '{expr.strip()}' is not a whole number")
            return node.value
        if isinstance(node, ast.Name):
            if node.id.upper() in KEYWORDS:
                return KEYWORDS[node.id.upper()]
            if node.id in symbols:
                return symbols[node.id]
            if allow_undefined:
                return 0
            raise AsmError(f"{line}: undefined symbol '{node.id}'")
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return int(_UNARY[type(node.op)](value(node.operand)))
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            left, right = value(node.left), value(node.right)
            if isinstance(node.op, (ast.LShift, ast.RShift)) and right > _MAX_SHIFT:
                raise ValueError(f"shift count {right}")
            return int(_BINARY[type(node.op)](left, right))
        if isinstance(node, ast.Compare) and all(type(op) in _COMPARE for op in node.ops):
            sides = [value(n) for n in (node.left, *node.comparators)]
            return int(all(_COMPARE[type(op)](x, y) for op, x, y in zip(node.ops, sides, sides[1:])))
        raise AsmError(f"{line}: unsupported syntax in '{expr}'")
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except (SyntaxError, ValueError) as e:
        raise AsmError(f"{line}: bad expression '{expr}'") from e
    try:
        return value(tree)
    except (ZeroDivisionError, ValueError) as e:      # / 0, % 0, a negative or a huge shift count
        if allow_undefined:                           # the last pass decides
            return 0
        raise AsmError(f"{line}: {e} in '{expr.strip()}'") from None


def _word32(value: int, where: str) -> int:
    """A tape or program word: a 32-bit value, unsigned or two's complement."""
    if not -(1 << 31) <= value < 1 << 32:
        raise AsmError(f"{where}: {value} does not fit in 32 bits")
    return value & 0xFFFFFFFF


def _split_operands(text: str) -> list[str]:
    return [p.strip() for p in text.split(",")] if text.strip() else []


def _put(word: int, fld: tuple[int, ...], value: int, name: str, line: int) -> int:
    msb, lsb, *high = fld
    low = msb - lsb + 1
    width = low + len(high)
    if not 0 <= value < (1 << width):
        raise AsmError(f"{line}: {name}={value} does not fit {width} bits")
    return word | (value & (1 << low) - 1) << lsb | sum((value >> low + i & 1) << b for i, b in enumerate(high))


def _encode(opc: Opcode, operands: list[str], symbols: dict[str, int], line: int,
            final: bool) -> int:
    names = SYNTAX[opc.format]
    if len(operands) != len(names):
        raise AsmError(f"{line}: {opc.name} takes {len(names)} operand(s), got {len(operands)}")
    word = opc.op << 24
    for name, text in zip(names, operands):
        if name in REG_FIELDS:
            reg = REGS.get(text.lower())
            if reg is None:
                raise AsmError(f"{line}: expected register r0..r5, got '{text}'")
            value = reg
        else:
            value = _eval(text, symbols, line, allow_undefined=not final)
            if not final:
                value = 0
        word = _put(word, opc.fields[name], value, name, line)
    return word


_LABEL = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):")
_INCLUDE = re.compile(r'^\.include\s+"([^"]+)"\s*$', re.IGNORECASE)


def _lines(source: str, name: str, base: Path | None, ns: str):
    """(ns, where, raw, text, base) for every line of one file, comments cut."""
    for n, raw in enumerate(source.splitlines(), 1):
        yield ns, f"{name}:{n}", raw, re.split(r"[;#]", raw, maxsplit=1)[0].strip(), base


def _included(target: str, where: str, base: Path | None, modules: dict) -> tuple:
    """The lines of an included file. Each gets its own label/constant namespace, its file stem;
    `modules` (stem -> path) refuses a second file of the same stem, whose names would mix with
    the first's."""
    if base is None:
        raise AsmError(f"{where}: .include needs a file context (use assemble_file)")
    path = (base / target).resolve()
    if modules.setdefault(path.stem, path) != path:
        raise AsmError(f"{where}: '{target}' has the module name of {modules[path.stem]}; rename one")
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise AsmError(f"{where}: cannot include '{target}' ({e.__class__.__name__})") from None
    return _lines(source, path.name, path.parent, path.stem)


# directives with a fixed number of operands
_OPERANDS = {".org": 1, ".word": 1, ".entry": 2, ".own": 2, ".od": 1, ".bank": 1, ".pair": 1, ".span": 1}
_USAGE = {".org": "ADDR", ".word": "VALUE", ".entry": "ctx, label", ".own": "pin, ctx", ".od": "pin",
          ".bank": "ctx (0..3)", ".pair": "ctx (0..3)", ".span": "ctx (0..3)"}
# directives that define no name and place no word: only the last pass needs them
_CONFIG = {".tape", ".tapeb", ".assert", ".entry", ".own", ".od", ".bank", ".pair"}
MAX_PASSES = 12             # a chain of forward .equ takes a pass a link


def assemble(source: str, isa: ISA | None = None, base_dir: str | Path | None = None,
             name: str = "<source>") -> Image:
    """Assemble `source`. `.include "f.asm"` (relative to base_dir) pulls in a module whose
    labels and .equ/.default constants are private to it (namespace = file stem); names
    resolve in the module first, then globally. `.equ mod.NAME, v` in the top file
    pre-sets a module's `.default NAME, ...` (e.g. which context and pins it uses); one that
    meets no such .default after it is refused."""
    isa = isa or load_isa()
    base = Path(base_dir) if base_dir else None
    modules: dict[str, Path] = {}
    files: list = []                    # the files being read, the innermost include last

    def statements():
        """Every statement in order. An .include adds its file to `files` (the loop below does
        it, so that one in an .if not taken is never opened)."""
        files[:] = [_lines(source, name, base, "")]
        while files:
            line = next(files[-1], None)
            if line is None:
                files.pop()
                continue
            ns, where, raw, text, here = line
            while True:
                m = _LABEL.match(text)
                if not m:
                    break
                yield ns, where, raw, "label", m.group(1), "", here
                text = text[m.end():].strip()
            if text:
                head, *rest = text.split(None, 1)
                yield ns, where, raw, "stmt", head, rest[0].strip() if rest else "", here

    def qual(ns: str, nm: str) -> str:
        return nm if (not ns or "." in nm) else f"{ns}.{nm}"

    def scope(ns: str) -> dict[str, int]:
        view = {k: v for k, v in symbols.items() if "." not in k}
        if ns:
            pre = ns + "."
            view.update({k[len(pre):]: v for k, v in symbols.items() if k.startswith(pre)})
        return view

    symbols: dict[str, int] = {}
    span_ctx: int | None = None         # .span (3.1), from the pass before
    decided: list[bool] = []            # each .if's value in the first pass (3.4)
    # Passes until no name changes (one, but for a constant defined through later ones), then
    # the last, which encodes; it must find every name as the pass before left it.
    before: dict[str, int] | None = None
    passes = 0
    while True:
        final = before is not None and before == symbols
        passes += 1
        if passes > MAX_PASSES and not final:
            loose = sorted(k for k in symbols if before is None or before.get(k) != symbols[k])
            raise AsmError(f"{name}: {', '.join(loose[:4])} did not settle in {MAX_PASSES} passes "
                           "(.org or .equ through names that move with it)")
        before = dict(symbols)
        conds: list[list] = []          # open .if blocks: [taken now, where, .else seen, enclosing block taken]
        n_if = 0
        pc = 0
        over: str | None = None         # where the program first went past word 255
        span_seen: int | None = None
        words: dict[int, int] = {}
        entry = [0] * isa.contexts
        enable = [False] * isa.contexts
        owned = [False] * 13
        owner = [0] * 13
        od = [False] * 8
        bank = [False] * isa.contexts
        pair = [False] * isa.contexts
        owns_seen: set[int] = set()
        tape: dict[int, int] = {}
        listing: list[str] = []
        lines: dict[int, str] = {}
        labels_seen: set[str] = set()
        defined: set[str] = set()       # labels and constants defined so far in this pass
        presets: dict[str, str] = {}    # mod.NAME set and not yet met by a .default -> where
        for ns, where, raw, kind, head, rest, here in statements():
            cd = head.lower() if kind == "stmt" else ""
            if cd in (".elif", ".elseif", ".elsif"):
                raise AsmError(f"{where}: no {head}: nest an .if in the .else")
            if cd in (".else", ".endif") and rest:
                raise AsmError(f"{where}: {head} takes nothing after it")
            if cd in (".if", ".else", ".endif"):
                live = all(c[0] for c in conds)
                if cd == ".if":
                    if not rest:
                        raise AsmError(f"{where}: .if EXPR")
                    # evaluated only where it is reached, from names already defined, so
                    # both passes see the same value; checked below all the same
                    v = live and bool(_eval(rest, scope(ns), where, allow_undefined=False))
                    if passes > 1:
                        if n_if >= len(decided) or decided[n_if] != v:
                            raise AsmError(f"{where}: .if decided differently in the two passes "
                                           f"(it may use only names defined above it)")
                    else:
                        decided.append(v)
                    n_if += 1
                    conds.append([v, where, False, live])
                elif not conds:
                    raise AsmError(f"{where}: {head} without .if")
                elif cd == ".else":
                    if conds[-1][2]:
                        raise AsmError(f"{where}: a second .else for the .if at {conds[-1][1]}")
                    conds[-1][2] = True
                    conds[-1][0] = conds[-1][3] and not conds[-1][0]
                else:
                    conds.pop()
                continue
            if conds and not all(c[0] for c in conds):
                continue                # inside a block not taken: defines nothing
            if cd == ".include":
                m = _INCLUDE.match(f".include {rest}")
                if not m:
                    raise AsmError(f'{where}: .include "file"')
                if len(files) > 8:
                    raise AsmError(f"{where}: .include nested too deeply")
                files.append(_included(m.group(1), where, here, modules))
                continue
            if kind == "label":
                _not_keyword(head, where)
                q = qual(ns, head)
                if q in labels_seen:
                    raise AsmError(f"{where}: duplicate label '{head}'")
                labels_seen.add(q)
                defined.add(q)
                symbols[q] = pc
                continue
            ops = _split_operands(rest)
            directive = head.lower()
            if directive in _OPERANDS and (len(ops) != _OPERANDS[directive] or not all(ops)):
                raise AsmError(f"{where}: {directive} {_USAGE[directive]}")
            if directive in _CONFIG and not final:
                continue
            sc = scope(ns)
            ev = lambda t: _eval(t, sc, where, allow_undefined=not final)  # noqa: E731
            if directive in (".equ", ".default"):
                if len(ops) != 2:
                    raise AsmError(f"{where}: {directive} NAME, value")
                _not_keyword(ops[0], where)
                q = qual(ns, ops[0])
                # .default never overrides a name defined above it. Decided by this pass's
                # definitions, not by `symbols`, so the final pass re-evaluates it as .equ is
                # (a forward reference is 0 in the first pass)
                if directive == ".equ" and "." in ops[0]:
                    presets[q] = where
                if directive == ".equ" or q not in defined:
                    symbols[q] = ev(ops[1])
                else:
                    presets.pop(q, None)
                defined.add(q)
            elif directive == ".tape":
                # .tape ADDR, v0, v1, ... : initial tape words at ADDR, ADDR+1, ...
                if len(ops) < 2:
                    raise AsmError(f"{where}: .tape ADDR, value[, value...]")
                base_addr = ev(ops[0])
                for i, op in enumerate(ops[1:]):
                    ta = base_addr + i
                    if not 0 <= ta < 256:
                        raise AsmError(f"{where}: tape address {ta} out of range")
                    if final:
                        if ta in tape:
                            raise AsmError(f"{where}: tape word {ta} written twice")
                        tape[ta] = _word32(ev(op), where)
            elif directive == ".tapeb":
                # .tapeb ADDR, b0, b1, ... : bytes packed little-endian into tape words from
                # ADDR (byte 4k+i in bits 8i+7..8i of word ADDR+k; a last partial word is
                # padded with zeros), the order the line unit sends with `lsb`
                if len(ops) < 2:
                    raise AsmError(f"{where}: .tapeb ADDR, byte[, byte...]")
                base_addr = ev(ops[0])
                vals = [ev(op) for op in ops[1:]]
                if final and any(not 0 <= v <= 0xFF for v in vals):
                    raise AsmError(f"{where}: .tapeb values are bytes (0..255)")
                for i in range(0, len(vals), 4):
                    ta = base_addr + i // 4
                    if not 0 <= ta < 256:
                        raise AsmError(f"{where}: tape address {ta} out of range")
                    if final:
                        if ta in tape:
                            raise AsmError(f"{where}: tape word {ta} written twice")
                        tape[ta] = sum((v & 0xFF) << (8 * j) for j, v in enumerate(vals[i:i + 4]))
            elif directive == ".assert":
                # .assert EXPR[, message] : assembly fails unless EXPR is non-zero (for
                # a program's assumptions about its parameters, such as the clock). Split at
                # the first comma only: the message is text and may hold commas of its own
                ops = [p.strip() for p in rest.split(",", 1)] if rest.strip() else []
                if not 1 <= len(ops) <= 2 or not ops[0]:
                    raise AsmError(f"{where}: .assert EXPR[, message]")
                if final and not ev(ops[0]):
                    msg = ops[1].strip().strip('"') if len(ops) == 2 else ops[0]
                    raise AssertFailed(f"{where}: assertion failed: {msg}")
            elif directive == ".org":
                pc = ev(ops[0])
                if final and pc < 0:
                    raise AsmError(f"{where}: .org {pc}: word addresses start at 0")
            elif directive == ".word":
                if final:
                    if pc in words:
                        raise AsmError(f"{where}: address {pc} written twice")
                    words[pc] = _word32(ev(ops[0]), where)
                pc += 1
            elif directive == ".entry":
                ctx, target = ev(ops[0]), ev(ops[1])
                if not 0 <= ctx < isa.contexts:
                    raise AsmError(f"{where}: context {ctx} out of range")
                if final and enable[ctx]:
                    raise AsmError(f"{where}: context {ctx} already has an entry point")
                if final and not 0 <= target < isa.imem_words:
                    raise AsmError(f"{where}: entry {target} is past word 255 (entry PCs "
                                   f"are 8 bits: a spanning context starts in its own page)")
                entry[ctx], enable[ctx] = target, True
            elif directive == ".own":
                mb = re.fullmatch(r"[Bb]([0-4])", ops[0])
                if mb and ops[0] in sc:
                    raise AsmError(f"{where}: {ops[0]} is bank B pin {mb.group(1)} here, and also a "
                                   "name defined in the source; rename it")
                pin = 8 + int(mb.group(1)) if mb else ev(ops[0])
                ctx = ev(ops[1])
                if not (0 <= pin < 8 or mb) or not 0 <= ctx < isa.contexts:
                    raise AsmError(f"{where}: .own pin 0..7 or B0..B4, ctx 0..3")
                if bank[ctx] and not mb:          # a bank B context names its logical pin
                    if pin >= 5:
                        raise AsmError(f"{where}: context {ctx} uses bank B: pins 0..4")
                    pin += 8
                owns_seen.add(ctx)
                if final and owned[pin] and owner[pin] != ctx:
                    raise AsmError(f"{where}: pin {pin} already owned by context {owner[pin]}")
                owned[pin], owner[pin] = True, ctx
            elif directive == ".od":
                pin = ev(ops[0])
                if not 0 <= pin < 8:
                    raise AsmError(f"{where}: .od pin 0..7 (bank B pins cannot be open-drain)")
                od[pin] = True
            elif directive == ".bank":
                ctx = ev(ops[0])
                if not 0 <= ctx < isa.contexts:
                    raise AsmError(f"{where}: .bank ctx (0..3)")
                if ctx in owns_seen and not bank[ctx]:
                    raise AsmError(f"{where}: .bank {ctx} after a .own for context {ctx}")
                bank[ctx] = True
            elif directive == ".pair":
                ctx = ev(ops[0])
                if not 0 <= ctx < isa.contexts:
                    raise AsmError(f"{where}: .pair ctx (0..3)")
                pair[ctx] = True
            elif directive == ".span":
                ctx = ev(ops[0])
                if not 0 <= ctx < isa.contexts:
                    raise AsmError(f"{where}: .span ctx (0..3)")
                if span_seen is not None:
                    raise AsmError(f"{where}: a second .span (one spanning context per "
                                   f"source; combine images with escasm.paged)")
                span_seen = ctx
            elif directive.startswith("."):
                raise AsmError(f"{where}: unknown directive '{head}'")
            else:
                opc = isa.by_name.get(head.upper())
                if opc is None:
                    raise AsmError(f"{where}: unknown mnemonic '{head}'")
                word = _encode(opc, ops, sc, where, final)
                if final and opc.format == "B" and (word & 0x1FF) >= PAGE_WORDS and span_ctx is None:
                    raise AsmError(f"{where}: target {word & 0x1FF} is past word 255 "
                                   f"(only a spanning context, .span, has 512 words)")
                if final:
                    if pc in words:
                        raise AsmError(f"{where}: address {pc} written twice")
                    words[pc], lines[pc] = word, where
                    listing.append(f"{pc:3d}  {word:08x}  {raw.strip()}")
                pc += 1
            if pc > 2 * isa.imem_words:
                raise AsmError(f"{where}: program exceeds {2 * isa.imem_words} words")
            if pc > isa.imem_words and over is None:
                over = where
        if conds:
            raise AsmError(f"{conds[-1][1]}: .if without .endif")
        for q, where in presets.items():        # misspelt, or after the .include it was meant for
            raise AsmError(f"{where}: {q} presets nothing: no .default {q.split('.', 1)[1]} of a module "
                           f"{q.split('.', 1)[0]} follows")
        if (span_seen if not final else span_ctx) is None and over is not None:
            raise AsmError(f"{over}: program exceeds {isa.imem_words} words "
                           f"(.span gives a context 512)")
        if final:
            break
        span_ctx = span_seen
    for p in range(13):                 # a context only ever uses pins of its own bank
        if owned[p] and bank[owner[p]] != (p >= 8):
            name = f"B{p - 8}" if p >= 8 else str(p)
            raise AsmError(f"pin {name} is owned by context {owner[p]}, which uses bank "
                           f"{'B' if bank[owner[p]] else 'A'}")
    for k in range(isa.contexts):       # a pair takes a slot that no enabled context uses
        if pair[k] and enable[k ^ 2]:
            raise AsmError(f".pair {k}: context {k ^ 2} is enabled (its slot is not free)")
    if span_ctx is not None and enable[span_ctx ^ 2]:
        raise AsmError(f".span {span_ctx}: context {span_ctx ^ 2} is enabled (its page is not free)")
    span = [k == span_ctx for k in range(isa.contexts)]
    page = [0] * isa.contexts
    n_words = isa.imem_words
    if span_ctx is not None:            # paged: page 0 words 0..255, page 1 words 256..511
        n_words, page[span_ctx ^ 2] = PAGE_WORDS * PAGES, 1
    image_words = [words.get(a, 0) for a in range(n_words)]
    return Image(image_words, entry, enable, owned, owner, od,
                 {k: v for k, v in symbols.items()}, listing, len(words),
                 [tape.get(a, 0) for a in range(256)], sorted(tape), bank, pair, page, span, lines=lines)


def assemble_file(path: str | Path, isa: ISA | None = None) -> Image:
    path = Path(path)
    return assemble(path.read_text(encoding="utf-8"), isa, base_dir=path.parent, name=path.name)
