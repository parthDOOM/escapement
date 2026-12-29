"""Bit-vector expressions over a chip's registers and pins, hash-consed and simplified as they
are built.

An expression is an `E`: an operator, a width and its arguments. Two equal expressions are the
same object, so `is` compares them. The operators:

  const v            a number
  var name           a register's value before the clock edge
  pin i              the level of input i when the edge was seen (one bit)
  slice e, lo        bits lo .. lo + width - 1 of e
  cat a, b, ...      a in the low bits
  not, and, or, xor  bitwise
  add, sub, mul      modulo 2^width
  div, mod           unsigned
  shl, shr           by a variable amount
  eq a, b / lt a, b  one bit (lt unsigned)
  mux s, a, b        b if s, else a
  mem name, addr     a word of a small memory
"""

from __future__ import annotations

import zlib


class E:
    __slots__ = ("op", "w", "a", "h", "_vars", "_atoms")       # h orders expressions, the largest first, by what they say alone:
    # a chip gives the same program whatever was translated before it

    def __repr__(self):
        if self.op == "const":
            return f"{self.w}'d{self.a[0]}"
        if self.op in ("var", "pin"):
            return str(self.a[0])
        if self.op == "slice":
            return f"{self.a[0]}[{self.a[1]}+:{self.w}]"
        return f"{self.op}({', '.join(map(str, self.a))})"


_pool: dict = {}


def _mk(op: str, w: int, *a) -> E:
    key = (op, w) + tuple(id(x) if isinstance(x, E) else x for x in a)
    e = _pool.get(key)
    if e is None:
        e = E()
        size = min(1 + sum(x.h[1] for x in a if isinstance(x, E)), 1 << 40)
        said = repr((op, w, [x.h[2] if isinstance(x, E) else x for x in a]))
        e.op, e.w, e.a, e.h = op, w, a, (-size, size, zlib.crc32(said.encode()))
        e._vars = e._atoms = None
        _pool[key] = e
    return e


def const(v: int, w: int) -> E:
    return _mk("const", w, v & ((1 << w) - 1))


def var(name: str, w: int) -> E:
    return _mk("var", w, name)


def pin(i: int) -> E:
    return _mk("pin", 1, i)


ZERO, ONE = const(0, 1), const(1, 1)
WORD = 32                       # bits of a machine register


def is_const(e: E, v: int | None = None) -> bool:
    return e.op == "const" and (v is None or e.a[0] == v)


def ones(w: int) -> int:
    return (1 << w) - 1


def slice_(e: E, lo: int, w: int) -> E:
    if lo == 0 and w == e.w:
        return e
    assert 0 <= lo and lo + w <= e.w, (e, lo, w)
    if e.op == "const":
        return const(e.a[0] >> lo, w)
    if e.op == "slice":
        return slice_(e.a[0], e.a[1] + lo, w)
    if e.op == "cat":
        out, at = [], 0
        for x in e.a:
            a, b = max(lo, at), min(lo + w, at + x.w)
            if a < b:
                out.append(slice_(x, a - at, b - a))
            at += x.w
        return cat(*out)
    if e.op == "mux":
        return mux(e.a[0], slice_(e.a[1], lo, w), slice_(e.a[2], lo, w))
    if e.op == "not":
        return not_(slice_(e.a[0], lo, w))
    if e.op in ("and", "or", "xor"):
        return bitop(e.op, slice_(e.a[0], lo, w), slice_(e.a[1], lo, w))
    return _mk("slice", w, e, lo)


def cat(*xs: E) -> E:
    flat: list[E] = []
    for x in xs:
        flat += x.a if x.op == "cat" else [x]
    out: list[E] = []
    for x in flat:
        if out:
            p = out[-1]
            if p.op == "const" and x.op == "const":
                out[-1] = const(p.a[0] | x.a[0] << p.w, p.w + x.w)
                continue
            pb, pl = (p.a[0], p.a[1]) if p.op == "slice" else (p, 0)
            xb, xl = (x.a[0], x.a[1]) if x.op == "slice" else (x, 0)
            if pb is xb and x.op == "slice" and pl + p.w == xl:
                out[-1] = slice_(pb, pl, p.w + x.w)
                continue
            # the parts of one choice belong together: a mux per bit is a mux of words
            if p.op == "mux" and x.op == "mux" and p.a[0] is x.a[0]:
                out[-1] = mux(p.a[0], cat(p.a[1], x.a[1]), cat(p.a[2], x.a[2]))
                continue
        out.append(x)
    return out[0] if len(out) == 1 else _mk("cat", sum(x.w for x in out), *out)


def zext(e: E, w: int) -> E:
    return slice_(e, 0, w) if w <= e.w else cat(e, const(0, w - e.w))


def not_(e: E) -> E:
    if e.op == "const":
        return const(~e.a[0], e.w)
    if e.op == "not":
        return e.a[0]
    if e.op == "mux":
        return mux(e.a[0], not_(e.a[1]), not_(e.a[2]))
    return _mk("not", e.w, e)


def bitop(op: str, a: E, b: E) -> E:
    assert a.w == b.w
    if a.op == "const":
        a, b = b, a
    full = ones(a.w)
    if b.op == "const":
        v = b.a[0]
        if a.op == "const":
            u = a.a[0]
            return const(u & v if op == "and" else u | v if op == "or" else u ^ v, a.w)
        if op == "and" and v in (0, full):
            return b if v == 0 else a
        if op == "or" and v in (0, full):
            return a if v == 0 else b
        if op == "xor" and v in (0, full):
            return a if v == 0 else not_(a)
        if op in ("and", "or"):                  # a constant mask is wiring, bit by bit
            return cat(*[(slice_(a, i, 1) if (v >> i & 1) == (op == "and") else const(v >> i, 1))
                         for i in range(a.w)])
    if a is b:
        return const(0, a.w) if op == "xor" else a
    if a.w == 1:
        if a.op == "not" and a.a[0] is b or b.op == "not" and b.a[0] is a:
            return const(op != "and", 1)
    if a.op == "cat" or b.op == "cat":           # split at the parts, so constants fold away
        cuts, at = {0, a.w}, 0
        for x in (a, b):
            at = 0
            for y in (x.a if x.op == "cat" else ()):
                at += y.w
                cuts.add(at)
        c = sorted(cuts)
        if len(c) > 2:
            return cat(*[bitop(op, slice_(a, i, j - i), slice_(b, i, j - i)) for i, j in zip(c, c[1:])])
    if a.h > b.h:
        a, b = b, a
    return _mk(op, a.w, a, b)


def arith(op: str, a: E, b: E) -> E:
    assert a.w == b.w
    if a.op == "const" and b.op == "const":
        return const(a.a[0] + b.a[0] if op == "add" else a.a[0] - b.a[0], a.w)
    if is_const(b, 0):
        return a
    if op == "add" and is_const(a, 0):
        return b
    if op == "sub" and b.op == "const":
        return arith("add", a, const(-b.a[0], b.w))
    if op == "add" and a.op == "const":
        a, b = b, a
    if a.w > WORD:                               # in limbs, the carry in the top bit of the word below
        n = WORD - 1
        z = lambda x: cat(slice_(x, 0, n), ZERO)      # noqa: E731
        low = arith(op, z(a), z(b))
        c = zext(slice_(low, n, 1), a.w - n)
        return cat(slice_(low, 0, n), arith(op, arith(op, slice_(a, n, a.w - n), slice_(b, n, a.w - n)), c))
    if a.w == 1:                                 # one bit: add and subtract are xor
        return bitop("xor", a, b)
    for x, y, flip in ((a, b, False), (b, a, True)):
        if x.op == "mux" and y.op == "const":
            f = (lambda u: arith(op, y, u)) if flip else (lambda u: arith(op, u, y))
            return mux(x.a[0], f(x.a[1]), f(x.a[2]))
    return _mk(op, a.w, a, b)


def mul(a: E, b: E) -> E:
    """a * b modulo 2^width. A constant with few ones is shifts and additions."""
    assert a.w == b.w
    w = a.w
    if a.op == "const":
        a, b = b, a
    if b.op == "const":
        if a.op == "const":
            return const(a.a[0] * b.a[0], w)
        r = const(0, w)
        for i in range(w):
            if b.a[0] >> i & 1:
                r = arith("add", cat(const(0, i), slice_(a, 0, w - i)) if i else a, r)
        return r
    if w > WORD:
        raise ValueError(f"a product of {w} bits")
    if w == 1:
        return bitop("and", a, b)
    top = lambda x: x.a[-1].w if x.op == "cat" and is_const(x.a[-1], 0) else 0      # noqa: E731
    if top(a) > top(b):                          # the second one is taken bit by bit
        a, b = b, a
    return _mk("mul", w, a, b)


def shift(op: str, a: E, b: E) -> E:
    """a shifted up (shl) or down (shr) by b bits, zeros coming in."""
    w = a.w
    if a.op == "const" and not a.a[0]:
        return a
    if b.op == "const":
        n = b.a[0]
        if n >= w:
            return const(0, w)
        return a if not n else cat(const(0, n), slice_(a, 0, w - n)) if op == "shl" else cat(slice_(a, n, w - n), const(0, n))
    if b.op == "cat" and is_const(b.a[-1], 0):
        return shift(op, a, cat(*b.a[:-1]))
    if b.w == 1:
        return mux(b, a, shift(op, a, ONE))
    if w == 1:
        return bitop("and", a, eq(b, const(0, b.w)))
    if b.w > 16:                                 # far more than there are bits: any one of the upper ones clears it
        return mux(eq(slice_(b, 16, b.w - 16), const(0, b.w - 16)), const(0, w), shift(op, a, slice_(b, 0, 16)))
    if w > WORD:
        for i in range(b.w):
            a = mux(slice_(b, i, 1), a, shift(op, a, const(1 << i, b.w + 1)))
        return a
    return _mk(op, w, a, b)


def divide(op: str, a: E, b: E) -> E:
    """a / b or a % b, unsigned."""
    assert a.w == b.w
    if b.op == "const" and b.a[0]:
        v = b.a[0]
        if a.op == "const":
            return const(a.a[0] // v if op == "div" else a.a[0] % v, a.w)
        k = v.bit_length() - 1
        if v == 1 << k:
            if op == "div":
                return zext(slice_(a, k, a.w - k), a.w)
            return zext(slice_(a, 0, k), a.w) if k else const(0, a.w)
    if a.w > WORD:
        raise ValueError(f"a division of {a.w} bits")
    if a.w == 1:                                 # by 1; by 0 it is not defined
        return a if op == "div" else const(0, 1)
    return _mk(op, a.w, a, b)


def eq(a: E, b: E) -> E:
    assert a.w == b.w, (a, b)
    if a.op == "const":
        a, b = b, a
    if a is b:
        return ONE
    if b.op == "const":
        v = b.a[0]
        if a.op == "const":
            return const(a.a[0] == v, 1)
        if a.w == 1:
            return a if v else not_(a)
        if a.op == "mux":
            return mux(a.a[0], eq(a.a[1], b), eq(a.a[2], b))
        if a.op == "cat":                        # constant parts decide or drop out
            keep, at, val, sh = [], 0, 0, 0
            for x in a.a:
                part = v >> at & ones(x.w)
                at += x.w
                if x.op == "const":
                    if x.a[0] != part:
                        return ZERO
                else:
                    keep.append(x)
                    val |= part << sh
                    sh += x.w
            if len(keep) < len(a.a):
                return eq(cat(*keep), const(val, sh))
            if all(x.op in ("mux",) or x.w == 1 for x in a.a):
                r = ONE
                at = 0
                for x in a.a:
                    r = bitop("and", r, eq(x, const(v >> at, x.w)))
                    at += x.w
                return r
        if a.op == "add" and a.a[1].op == "const":
            return eq(a.a[0], const(v - a.a[1].a[0], a.w))
        if a.op == "not":
            return eq(a.a[0], const(~v, a.w))
    if a.w == 1:
        return not_(bitop("xor", a, b))
    if a.w > WORD:
        return bitop("and", *[eq(slice_(a, i, w), slice_(b, i, w)) for i, w in ((WORD, a.w - WORD), (0, WORD))])
    return _mk("eq", 1, a, b)


def lt(a: E, b: E) -> E:
    """a < b, unsigned."""
    assert a.w == b.w
    if a.op == "const" and b.op == "const":
        return const(a.a[0] < b.a[0], 1)
    if a is b or is_const(b, 0) or is_const(a, ones(a.w)):
        return ZERO
    # zero-extended operands compare without their zero bits
    def top0(x):
        if x.op == "const":
            return x.w - x.a[0].bit_length()
        return x.a[-1].w if x.op == "cat" and is_const(x.a[-1], 0) else 0
    z = min(top0(a), top0(b), a.w - 1)
    if z:
        return lt(slice_(a, 0, a.w - z), slice_(b, 0, a.w - z))
    if b.op == "const" and b.a[0] == 1:
        return eq(a, const(0, a.w))
    if b.op == "const" and b.a[0] & (b.a[0] - 1) == 0:          # below a power of two
        k = b.a[0].bit_length() - 1
        return eq(slice_(a, k, a.w - k), const(0, a.w - k))
    if a.op == "const" and (a.a[0] + 1) & a.a[0] == 0:          # above 2^k - 1
        k = a.a[0].bit_length()
        return not_(eq(slice_(b, k, a.w - k), const(0, a.w - k)))
    if b.op == "const" and b.a[0] == ones(b.w):
        return not_(eq(a, b))
    if a.op == "const" and a.a[0] == ones(a.w) - 1:
        return eq(b, const(-1, b.w))
    if a.w > WORD:
        hi, lo = ((slice_(a, i, w), slice_(b, i, w)) for i, w in ((WORD, a.w - WORD), (0, WORD)))
        return bitop("or", lt(*hi), bitop("and", eq(*hi), lt(*lo)))
    return _mk("lt", 1, a, b)


def mux(s: E, a: E, b: E) -> E:
    """b if s, else a."""
    assert a.w == b.w and s.w == 1, (s, a, b)
    if s.op == "const":
        return b if s.a[0] else a
    if a is b:
        return a
    if s.op == "not":
        return mux(s.a[0], b, a)
    if a.w == 1:
        if is_const(a, 0) and is_const(b, 1):
            return s
        if is_const(a, 1) and is_const(b, 0):
            return not_(s)
        if is_const(a, 0):
            return bitop("and", s, b)
        if is_const(b, 1):
            return bitop("or", s, a)
        if is_const(b, 0):
            return bitop("and", not_(s), a)
        if is_const(a, 1):
            return bitop("or", not_(s), b)
    if a.op == "mux" and a.a[0] is s:
        a = a.a[1]
    if b.op == "mux" and b.a[0] is s:
        b = b.a[2]
    return a if a is b else _mk("mux", a.w, s, a, b)


def mem(name: str, addr: E, w: int) -> E:
    return _mk("mem", w, name, addr)


def kids(e: E):
    return [x for x in e.a if isinstance(x, E)]


def reads(e: E) -> frozenset:
    """The registers, pins ("#i") and memories ("@name") an expression reads."""
    if e._vars is None:
        s = set()
        if e.op == "var":
            s.add(e.a[0])
        elif e.op == "pin":
            s.add(f"#{e.a[0]}")
        elif e.op == "mem":
            s.add("@" + e.a[0])
        for x in kids(e):
            s |= reads(x)
        e._vars = frozenset(s)
    return e._vars


def rebuild(e: E, f) -> E:
    """e with f applied to its arguments."""
    a = [f(x) if isinstance(x, E) else x for x in e.a]
    if all(x is y for x, y in zip(a, e.a)):
        return e
    if e.op == "slice":
        return slice_(a[0], a[1], e.w)
    if e.op == "cat":
        return cat(*a)
    if e.op == "not":
        return not_(a[0])
    if e.op in ("and", "or", "xor"):
        return bitop(e.op, *a)
    if e.op in ("add", "sub"):
        return arith(e.op, *a)
    if e.op == "mul":
        return mul(*a)
    if e.op in ("div", "mod"):
        return divide(e.op, *a)
    if e.op in ("shl", "shr"):
        return shift(e.op, *a)
    if e.op == "eq":
        return eq(*a)
    if e.op == "lt":
        return lt(*a)
    if e.op == "mux":
        return mux(*a)
    if e.op == "mem":
        return mem(a[0], a[1], e.w)
    raise AssertionError(e.op)


def evaluate(e: E, regs: dict, pins: int, mems: dict | None = None, memo: dict | None = None) -> int:
    """The value of e: the compiler's own reading of the netlist, for tests and tables."""
    memo = {} if memo is None else memo
    if e in memo:
        return memo[e]
    ev = lambda x: evaluate(x, regs, pins, mems, memo)      # noqa: E731
    a, m = e.a, ones(e.w)
    if e.op == "const":
        r = a[0]
    elif e.op == "var":
        r = regs[a[0]]
    elif e.op == "pin":
        r = pins >> a[0] & 1
    elif e.op == "slice":
        r = ev(a[0]) >> a[1] & m
    elif e.op == "cat":
        r = at = 0
        for x in a:
            r |= ev(x) << at
            at += x.w
    elif e.op == "not":
        r = ~ev(a[0]) & m
    elif e.op == "and":
        r = ev(a[0]) & ev(a[1])
    elif e.op == "or":
        r = ev(a[0]) | ev(a[1])
    elif e.op == "xor":
        r = ev(a[0]) ^ ev(a[1])
    elif e.op == "add":
        r = ev(a[0]) + ev(a[1]) & m
    elif e.op == "sub":
        r = ev(a[0]) - ev(a[1]) & m
    elif e.op == "mul":
        r = ev(a[0]) * ev(a[1]) & m
    elif e.op in ("shl", "shr"):
        x, y = ev(a[0]), ev(a[1])
        r = 0 if y >= e.w else x << y & m if e.op == "shl" else x >> y
    elif e.op in ("div", "mod"):
        x, y = ev(a[0]), ev(a[1])
        r = (m if e.op == "div" else x) if not y else x // y if e.op == "div" else x % y
    elif e.op == "eq":
        r = int(ev(a[0]) == ev(a[1]))
    elif e.op == "lt":
        r = int(ev(a[0]) < ev(a[1]))
    elif e.op == "mux":
        r = ev(a[2]) if ev(a[0]) else ev(a[1])
    elif e.op == "mem":
        k = ev(a[1])
        r = mems[a[0]][k] if k < len(mems[a[0]]) else 0
    memo[e] = r
    return r


def support(e: E, most: int = 64) -> frozenset | None:
    """The single bits of registers and pins that e depends on: (name, bit). None if there are
    more than `most`, or a memory among them."""
    memo: dict = {}

    def f(x: E, lo: int, w: int):
        k = (x, lo, w)
        if k not in memo:
            memo[k] = g(x, lo, w)
        return memo[k]

    def join(xs):
        r = frozenset()
        for x in xs:
            if x is None or len(r | x) > most:
                return None
            r |= x
        return r

    def g(x: E, lo: int, w: int):
        if x.op == "const":
            return frozenset()
        if x.op in ("var", "pin"):
            return frozenset(((f"#{x.a[0]}" if x.op == "pin" else x.a[0]), i) for i in range(lo, lo + w)) if w <= most else None
        if x.op == "mem":
            return None
        if x.op == "slice":
            return f(x.a[0], x.a[1] + lo, w)
        if x.op == "cat":
            out, at = [], 0
            for y in x.a:
                a, b = max(lo, at), min(lo + w, at + y.w)
                if a < b:
                    out.append(f(y, a - at, b - a))
                at += y.w
            return join(out)
        if x.op in ("not", "and", "or", "xor"):
            return join(f(y, lo, w) for y in x.a)
        if x.op == "mux":
            return join((f(x.a[0], 0, 1), f(x.a[1], lo, w), f(x.a[2], lo, w)))
        if x.op in ("add", "sub", "mul"):
            return join(f(y, 0, lo + w) for y in x.a)
        return join(f(y, 0, y.w) for y in x.a)
    return f(e, 0, e.w)


def replace(e: E, old: dict[E, E]) -> E:
    memo: dict[E, E] = {}

    def f(x: E) -> E:
        if x in old:
            return old[x]
        if x.op in ("var", "pin", "const"):
            return x
        if x not in memo:
            memo[x] = rebuild(x, f)
        return memo[x]
    return f(e)
