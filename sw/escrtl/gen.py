"""From a chip's next-state expressions to a program.

One step of the program is one clock edge of the chip. It has two stages: the registers take
their next values, then the outputs are worked out from them. Each stage is a set of updates
"target <= expression" and is emitted like this:

- **Choices become branches.** The condition that most of the updates depend on is tested, and
  each side goes on with the updates as they are once it is known (`Facts`). What is left
  without a choice is straight-line code.
- **Unrelated updates follow each other.** Updates that share no condition any more are emitted
  one group after the other, not in every combination. A group that reads a register goes before
  the group that writes it, so every expression sees the values from before the edge.

One-bit registers share a machine register, `F`, in bits 8 to 15, where `TSTI` reaches them. Its
low byte stays 0 and is the address base for the tape. The other registers of the chip live in
machine registers or on the tape, zero-extended; `compile_chip` tries the choices and keeps the
one with the shortest longest path.
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field

from . import ir
from .ir import E, replace
from .netlist import Chip, Unsupported

KEEP = "@keep"                   # names of the compiler's own have a character that no name of a design has (netlist.py leaves \w)
FLAGS = "=flags"


class NoRoom(Exception):
    """This choice of machine registers does not work out."""


class TooBig(NoRoom):
    """More code than is any use."""


# ---- what is known on a path -----------------------------------------------------------------

class Facts:
    """Known bits and excluded values of expressions, and known one-bit conditions."""

    __slots__ = ("bits", "neq", "memo")

    def __init__(self, bits=None, neq=None):
        self.bits: dict[E, tuple[int, int]] = bits or {}       # base -> (mask, value)
        self.neq: dict[E, frozenset] = neq or {}
        self.memo: dict[E, E] = {}

    @staticmethod
    def _base(x: E) -> tuple[E, int]:
        return (x.a[0], x.a[1]) if x.op == "slice" else (x, 0)

    def known(self, x: E) -> tuple[int, int]:
        b, lo = self._base(x)
        m, v = self.bits.get(b, (0, 0))
        m, v = m >> lo & ir.ones(x.w), v >> lo & ir.ones(x.w)
        if x.op == "cat":                        # what is known of its parts
            at = 0
            for y in x.a:
                if y.op == "const":
                    my, vy = ir.ones(y.w), y.a[0]
                else:
                    my, vy = self.known(y)
                m, v, at = m | my << at, v | vy << at, at + y.w
        return m, v

    def most(self, x: E) -> int:
        """An upper bound of x."""
        if x.op == "const":
            return x.a[0]
        if x.op == "cat":
            r = at = 0
            for y in x.a:
                r |= self.most(y) << at
                at += y.w
            return r
        m, v = self.known(x)
        r = ir.ones(x.w) & ~m | v
        if r == ir.ones(x.w) and r in self.neq.get(x, ()):
            r -= 1
        return r

    def least(self, x: E) -> int:
        """A lower bound of x."""
        if x.op == "const":
            return x.a[0]
        return self.known(x)[1] or int(0 in self.neq.get(x, ()))

    def learn(self, atom: E, true: bool) -> "Facts":
        f = Facts(dict(self.bits), dict(self.neq))
        if atom.op == "eq" and atom.a[1].op == "const":
            x, c = atom.a[0], atom.a[1].a[0]
            if true:
                f._set(x, ir.ones(x.w), c)
            else:
                ex = f.neq.get(x, frozenset()) | {c}
                m, v = f.known(x)
                left = [k for k in range(1 << x.w) if k & m == v and k not in ex] if x.w <= 6 else [0, 1]
                if len(left) == 1:
                    f._set(x, ir.ones(x.w), left[0])
                f.neq[x] = ex
        else:
            f._set(atom, 1, int(true))
        return f

    def _set(self, x: E, mask: int, v: int) -> None:
        if x.op == "cat":                        # known of a word is known of its parts
            at = 0
            for y in x.a:
                k = mask >> at & ir.ones(y.w)
                if k and y.op != "const":
                    self._set(y, k, v >> at & k)
                at += y.w
            return
        b, lo = self._base(x)
        m0, v0 = self.bits.get(b, (0, 0))
        self.bits[b] = (m0 | mask << lo, v0 & ~(mask << lo) | v << lo)

    def apply(self, e: E) -> E:
        if e.op == "const" or not (self.bits or self.neq):
            return e
        r = self.memo.get(e)
        if r is None:
            self.memo[e] = e                     # should two forms of one value turn into each other: enough
            r = self.memo[e] = self._apply(e)
        return r

    def _apply(self, e: E) -> E:
        m, v = self.known(e)
        if m == ir.ones(e.w):
            return ir.const(v, e.w)
        if e.op == "eq" and e.a[1].op == "const":
            x, c = e.a[0], e.a[1].a[0]
            m, v = self.known(x)
            if c & m != v or c in self.neq.get(x, ()):
                return ir.ZERO
        if e.op in ("var", "pin"):
            return e
        n = ir.rebuild(e, self.apply)
        return n if n is e else self.apply(n)

    def meet(self, o: "Facts") -> "Facts":
        bits = {}
        for b, (m, v) in self.bits.items():
            m2, v2 = o.bits.get(b, (0, 0))
            k = m & m2 & ~(v ^ v2)
            if k:
                bits[b] = (k, v & k)
        return Facts(bits, {x: s & o.neq[x] for x, s in self.neq.items() if x in o.neq and s & o.neq[x]})

    def without(self, names) -> "Facts":
        return Facts({b: x for b, x in self.bits.items() if not ir.reads(b) & names},
                     {b: x for b, x in self.neq.items() if not ir.reads(b) & names})

    def key(self, names) -> tuple:
        return (frozenset((b, x) for b, x in self.bits.items() if ir.reads(b) & names),
                frozenset((b, x) for b, x in self.neq.items() if ir.reads(b) & names))


class Copies(frozenset):
    """Registers whose old values the last group still needs."""


def parts(es) -> set:
    """All expressions inside es."""
    out: set = set()
    todo = list(es)
    while todo:
        e = todo.pop()
        if e not in out:
            out.add(e)
            todo += ir.kids(e)
    return out


def leaves(e: E) -> tuple[list[E], int]:
    """The bits whose parity e is, and whether it is turned."""
    out, turned, todo = [], 0, [e]
    while todo:
        x = todo.pop()
        if x.op == "not":
            turned ^= 1
            todo.append(x.a[0])
        elif x.op == "xor":
            todo += [x.a[1], x.a[0]]
        else:
            out.append(x)
    return out, turned


def parity(e: E) -> bool:
    """An exclusive or of three bits or more: counted, not decided bit by bit."""
    return e.op == "xor" and e.w == 1 and len(leaves(e)[0]) > 2


def simple(e: E) -> bool:
    """A one-bit expression that one test decides."""
    return parity(e) or e.op in ("var", "pin", "slice", "eq", "lt", "mem")


def atoms(e: E) -> tuple[E, ...]:
    """The tests that a choice in e depends on, in the order a reader meets them."""
    if e._atoms is None:
        out: dict[E, None] = {}

        def cond(x: E):
            if x.op == "const":
                return
            if parity(x):
                for y in leaves(x)[0]:
                    if has_choice(y):
                        cond(y)
                if not any(has_choice(y) for y in leaves(x)[0]):
                    out[x] = None
            elif simple(x):
                for y in ir.kids(x):          # a choice inside the operands comes first
                    value(y)
                if not any(has_choice(y) for y in ir.kids(x)):
                    out[x] = None
            else:
                for y in x.a:
                    cond(y)

        def value(x: E):
            if x.op == "mux":                 # a bit that is only copied is no choice
                cond(x.a[0])
                value(x.a[1])
                value(x.a[2])
            elif x.w == 1 and x.op in ("not", "and", "or", "xor") and top:
                cond(x)
            else:
                for y in ir.kids(x):
                    value(y)

        top = e.w == 1
        value(e)
        e._atoms = tuple(out)
    return e._atoms


def knots(e: E) -> int:
    """How many independent choices the fields of a word make: groups of tests with nothing in common."""
    if e.op != "cat":
        return 1
    root: dict = {}

    def top(x):
        while root.setdefault(x, x) != x:
            x = root[x]
        return x
    for x in e.a:
        s = [y for a in atoms(x) for y in ir.support(a) or subject(a)] if x.w > 1 or has_choice(x) or x.op in ("and", "or", "not", "xor", "eq", "lt") else []
        for y in s[1:]:
            root[top(y)] = top(s[0])
        if s:
            top(s[0])
    return len({top(x) for x in list(root)})


def tests(t: str, e: E) -> tuple[E, ...]:
    """The tests that the update t <= e hangs on. "Keep it if c, else clear it" hangs on c and
    not on the bit itself."""
    a = atoms(e)
    if e.w == 1 and len(a) > 1:
        a = tuple(x for x in a if not (x.op == "var" and x.a[0] == t))
    return a


_choice: dict[E, bool] = {}


def has_choice(e: E) -> bool:
    r = _choice.get(e)
    if r is None:
        r = _choice[e] = e.op == "mux" or any(has_choice(x) for x in ir.kids(e))
    return r


def subject(atom: E) -> frozenset:
    """What two related tests have in common: the register under test (pins are independent)."""
    if atom.op == "pin":
        return frozenset({atom})
    r = ir.reads(atom)
    return frozenset(x for x in r if not x.startswith("#")) or frozenset({atom})


# ---- code ------------------------------------------------------------------------------------

@dataclass
class State:
    """What the machine registers hold at a point of the program."""
    facts: Facts
    cache: dict[int, E]                 # temporary -> the expression it holds (old values)
    new: dict[int, str]                 # temporary -> the chip register whose new value it holds
    written: frozenset = frozenset()
    held: frozenset = frozenset()       # temporaries that must not be reused
    saved: dict[E, int] = field(default_factory=dict)      # expressions parked on the tape -> where
    kept: bool = False                  # the flags' word is on the tape as it was before the edge

    def copy(self) -> "State":
        return State(self.facts, dict(self.cache), dict(self.new), self.written, self.held, dict(self.saved), self.kept)

    def join(self, o: "State") -> "State":
        assert self.held == o.held
        return State(self.facts.meet(o.facts), {r: e for r, e in self.cache.items() if o.cache.get(r) is e},
                     {r: n for r, n in self.new.items() if o.new.get(r) == n}, self.written | o.written, self.held,
                     {e: a for e, a in self.saved.items() if o.saved.get(e) == a}, self.kept and o.kept)


class Gen:
    P, F = 0, 1                                 # the pins, the flags

    def __init__(self, chip: Chip, hot: tuple[str, ...], flags: tuple[str, ...], apart: bool, base: int = 0):
        self.apart = apart
        self.bank = "A"
        self.cap, self.end = 20000, float("inf")
        self.chip = chip
        self.code: list[tuple] = []
        self.n = 0
        self.home: dict[str, tuple] = {}
        r = 2
        if chip.clock == "pins" or chip.prev:   # the pins as they were at the last step
            self.Q = r
            r += 1
        for v in hot:
            self.home[v] = ("reg", r)
            r += 1
        self.temps = list(range(r, 6))
        if len(self.temps) < 2:
            raise NoRoom("two temporaries at least")
        prev = set(chip.prev.values())
        for i, n in chip.prev.items():
            self.home[n] = ("was", i)
        for i, v in enumerate(flags):
            self.home[v] = ("flag", 1 << (8 + i))
        at = base
        self.tape: dict[int, int] = {}
        for v in chip.regs:
            if v not in self.home and v not in prev:
                self.home[v] = ("tape", at)
                at += 1
        self.memat = {}
        for m in chip.mems.values():
            self.memat[m.name] = at
            at += m.size
        self.tables: dict[tuple, int] = {}
        self.at = at
        self.later: list = []
        self.shadows: dict[str, int] = {}
        self.wires: list[str] = []
        self.parked: dict[E, int] = {}
        self.flat: frozenset = frozenset()
        self.careful = False                     # park what would not fit; without it, running short is an error
        self.regs_for: dict[tuple, int] = {}
        self.width = {n: x.w for n, x in chip.regs.items()}

    # ---- small helpers
    def label(self) -> str:
        self.n += 1
        return f"L{self.n}"

    def op(self, name: str, *a, note: str = "") -> None:
        self.code.append((name, a, note))
        if len(self.code) > self.cap:
            raise TooBig("too much code")

    def place(self, label: str) -> None:
        self.code.append(("label", (label,), ""))

    def note(self, text: str) -> None:
        self.code.append(("note", (), text))

    def pinbit(self, i: int) -> int:
        """Where input i is in the word of pins: the other bank's five or eight are above the first."""
        bank, p = self.chip.inputs[i]
        return 1 << (p if bank == self.bank else p + 8)

    # ---- values
    def temp(self, st: State, avoid=()) -> int:
        free = [t for t in self.temps if t not in avoid and t not in st.held]
        if not free:
            raise NoRoom("no free temporary")
        free.sort(key=lambda t: (t in st.cache or t in st.new, t))
        t = free[0]
        self.forget(st, t)
        return t

    @staticmethod
    def forget(st: State, r: int) -> None:
        st.cache.pop(r, None)
        st.new.pop(r, None)

    def find(self, e: E, st: State) -> int | None:
        """A machine register that holds e, zero-extended."""
        for r, x in st.cache.items():
            if x is e:
                return r
        if e.op == "var":
            kind, r = self.home[e.a[0]]
            if kind == "reg" and e.a[0] not in st.written:
                return r
        if e.op == "cat" and ir.is_const(e.a[-1], 0):
            return self.find(ir.cat(*e.a[:-1]), st)
        return None

    def lives(self, e: E, d: int, st: State) -> bool:
        """Is d the home, or the only copy, of a register that e reads?"""
        return any(self.find(ir.var(n, self.width[n]), st) == d for n in ir.reads(e) if n in self.width)

    def source(self, x: E) -> tuple[int | E, int] | None:
        """Where a field can be cut out of: the pins, F, or a register's word, and at which bit."""
        if x.op == "pin":
            return self.P, self.pinbit(x.a[0]).bit_length() - 1
        if x.op == "var":
            kind, at = self.home[x.a[0]]
            return (self.F, at.bit_length() - 1) if kind == "flag" else (self.Q, self.pinbit(at).bit_length() - 1) if kind == "was" else (x, 0)
        if x.op == "slice" and x.a[0].op == "var":
            return x.a[0], x.a[1]
        return None

    def bunches(self, items) -> tuple[list[tuple], list[tuple]]:
        """Fields (x, where to) that come from one word and move by the same distance, to be taken
        together: [(source, distance, mask in the source)], and the others."""
        by: dict = {}
        rest = []
        for x, at in items:
            s = self.source(x)
            if s is not None and s[1] + x.w <= 16:
                by.setdefault((s[0], at - s[1]), []).append((x, at, s[1]))
            else:
                rest.append((x, at))
        out = []
        for (base, by_), xs in by.items():
            if len(xs) < 2:
                rest += [(x, at) for x, at, _ in xs]
            else:
                out.append((base, by_, sum(ir.ones(x.w) << lo for x, _, lo in xs)))
        return out, sorted(rest, key=lambda y: y[1])

    def bunch(self, base, by: int, mask: int, d: int, st: State, avoid) -> None:
        """Those fields of the source in d, at their new places."""
        r = base if isinstance(base, int) else self.reg(base, st, (*avoid, d))
        if r == d:
            t = self.temp(st, (*avoid, d))
            self.op("MOVI", t, mask)
            self.op("AND", d, t)
        else:
            self.op("MOVI", d, mask)
            self.op("AND", d, r)
        if by:
            self.op("SHL" if by > 0 else "SHR", d, abs(by))

    # ---- when registers run short
    def takes(self, e: E, test: bool = False) -> int:
        """How many machine registers it takes to work out e, the one for the result included; or,
        with `test`, to branch on it."""
        k = (e, test)
        if k in self.regs_for:
            return self.regs_for[k]
        value = self.takes
        if test:
            asked = lambda x: self.takes(x, True)      # noqa: E731
            if e.op in ("const", "pin") or e.op == "var" and self.home.get(e.a[0], ("",))[0] in ("flag", "was"):
                n = 0
            elif parity(e):
                n = 1 + max(asked(x) for x in leaves(e)[0])
            elif e.op in ("not", "and", "or", "xor", "mux") and e.w == 1:
                n = max(asked(x) for x in e.a)
            elif e.op in ("eq", "lt"):
                n = max(value(e.a[0]), value(e.a[1])) if e.a[1].op == "const" and e.a[1].a[0] < 1 << 16 else max(value(e.a[0]), 1 + value(e.a[1]))
            elif e.op == "slice":
                n = value(e.a[0])
            else:
                n = value(e)
        elif e.op in ("const", "var"):
            n = 1
        elif e.op == "mem":
            n = value(e.a[1])
        elif e.w == 1 and e.op != "slice":
            n = 1 + self.takes(e, True)
        elif e.op == "slice":
            n = value(e.a[0]) + (e.a[0].op in ("add", "sub"))
        elif e.op == "cat":
            xs = [x for x in e.a if x.op != "const"]
            n = max([1, *[(i > 0 or x.w == 1) + (self.takes(x, True) if x.w == 1 else value(x)) for i, x in enumerate(xs)]])
            n = max(n, 1 + (len(xs) > 1) + (len(xs) > 1 and sum(x.op == "slice" or x.op == "var" for x in xs) > 1))
            n += e.w > 16 and any(x.w == 1 for x in xs)
        elif e.op in ("mul", "div", "mod"):
            n = max(3, value(e.a[0]), 1 + value(e.a[1]))
        elif e.op == "not":
            n = max(2, value(e.a[0]))
        elif e.op == "mux":
            n = max(self.takes(e.a[0], True), value(e.a[1]), value(e.a[2]))
        else:
            n = max(value(e.a[0]), 1 + value(e.a[1]))
        self.regs_for[k] = n
        return n

    def free(self, st: State, avoid) -> int:
        return sum(t not in avoid and t not in st.held for t in self.temps)

    def park(self, e: E, room: int, st: State, avoid, d: int | None = None, test: bool = False) -> None:
        """Before the registers fill up: if e will not fit into `room` of them, work it out now and
        keep it on the tape."""
        if not self.careful or e.op in ("const", "pin") or e in st.saved or self.find(e, st) is not None or self.takes(e, test) <= room:
            return
        if e.op == "var" or e.op == "mem" and room > 0:
            return
        t = d if d in self.temps and d not in avoid else self.temp(st, avoid)
        self.forget(st, t)
        if e.w == 1 and e.op not in ("slice", "mem"):
            one, out = self.label(), self.label()
            self.test(e, st, one, None, avoid)
            self.forget(st, t)
            self.op("MOVI", t, 0)
            self.op("JMP", out)
            self.place(one)
            self.op("MOVI", t, 1)
            self.place(out)
        else:
            self.build(e, t, st, avoid)
        if e not in self.parked:
            self.parked[e] = self.at
            self.at += 1
        self.op("STT", t, self.F, self.parked[e], note="parked")
        st.saved[e] = self.parked[e]
        self.forget(st, t)

    def reg(self, e: E, st: State, avoid=()) -> int:
        """e in some register, not to be changed."""
        r = self.find(e, st)
        if r is None:
            r = self.temp(st, avoid)
            self.build(e, r, st, tuple(avoid))
            st.cache[r] = e
        return r

    def clean(self, d: int, w: int) -> None:
        """Clear every bit of d from bit w on. It takes no other register."""
        self.op("SHL", d, 32 - w)
        self.op("SHR", d, 32 - w)

    def number(self, d: int, v: int) -> None:
        self.op("MOVI", d, v & 0xFFFF)
        if v >> 16:
            self.op("MOVHI", d, v >> 16)

    def build(self, e: E, d: int, st: State, avoid=()) -> None:
        """Compute e into register d."""
        self.build_in(e, d, st, avoid)
        self.forget(st, d)                       # what d held on the way is gone; the caller notes what it holds now

    def build_in(self, e: E, d: int, st: State, avoid) -> None:
        av = (*avoid, d)
        f = st.facts
        r = self.find(e, st)
        if r is not None:
            if r != d:
                self.op("MOV", d, r)
            return
        if e in st.saved:
            self.op("LDT", d, self.F, st.saved[e], note="parked")
            return
        left = self.free(st, av)                 # registers beside d
        own = self.lives(e, d, st)               # d is read on the way
        if own and (e.op in ("mul", "div", "mod") or e.w == 1 and e.op not in ("slice", "mem", "var")
                    or e.op in ("add", "sub", "and", "or", "xor", "shl", "shr") and self.lives(e.a[1], d, st)):
            t = self.temp(st, av)                # d is written before all of e is read
            self.build(e, t, st, av)
            self.op("MOV", d, t)
            return
        into = None if own else d
        if e.op in ("add", "sub", "and", "or", "xor", "mul", "div", "mod", "shl", "shr") and e.w > 1 and e.a[1].op != "const":
            self.park(e.a[1], left, st, avoid if into else av, into)
        elif e.op == "cat":
            some = [x for x in e.a if x.op != "const"]
            for i, x in enumerate(some):
                if i or x.w == 1:
                    self.park(x, left - (e.w > 16 and any(y.w == 1 for y in some)), st, avoid if into else av, into, x.w == 1)
        elif self.careful and e.w == 1 and e.op not in ("slice", "mem", "var") and self.takes(e, True) > left:
            self.park(e, 0, st, avoid if into else av, into, True)
            self.op("LDT", d, self.F, st.saved[e], note="parked")
            return
        if e.op == "const":
            self.number(d, e.a[0])
        elif e.op == "var" and self.home[e.a[0]][0] == "tape":
            if e.a[0] in st.written:
                raise NoRoom(f"old value of {e.a[0]} is gone")
            self.op("LDT", d, self.F, self.home[e.a[0]][1], note=e.a[0])
        elif e.op == "mem":
            r = self.reg(e.a[1], st, avoid)
            self.op("LDT", d, r, self.memat[e.a[0]], note=f"{e.a[0]}[{e.a[1]}]")
        elif e.w == 1 and (src := self.source(e)) is not None:
            base, lo = src
            r = base if isinstance(base, int) else self.find(base, st)
            if r is None:
                self.build(base, d, st, avoid)
            elif r != d:
                self.op("MOV", d, r)
            if not isinstance(base, int) and f.most(base) >> lo <= 1:
                if lo:
                    self.op("SHR", d, lo)
            else:
                if lo < 31:
                    self.op("SHL", d, 31 - lo)
                self.op("SHR", d, 31)
        elif e.w == 1 and e.op != "slice":
            self.op("MOVI", d, 0)
            self.cond_add(e, d, 1, st, avoid)
        elif e.op == "slice":
            x, lo = e.a
            r = self.find(x, st)
            top = f.most(x) >> lo <= ir.ones(e.w)
            if lo == 0 and not top and e.w <= 16 and r is not None and r != d:
                self.op("MOVI", d, ir.ones(e.w))
                self.op("AND", d, r)
                return
            if lo == 0 and not top and 1 < e.w <= 16 and x.op in ("add", "sub") and not self.lives(x, d, st):
                r = self.reg(x, st, av)          # the whole sum stays at hand: its top bit may be wanted too
                self.op("MOVI", d, ir.ones(e.w))
                self.op("AND", d, r)
                return
            self.build(x, d, st, avoid)
            if not top:
                self.op("SHL", d, 32 - lo - e.w)
                self.op("SHR", d, 32 - e.w)
            elif lo:
                self.op("SHR", d, lo)
        elif e.op == "cat":
            self.build_cat(e, d, st, avoid)
        elif e.op in ("add", "sub"):
            a, b = e.a
            self.build(a, d, st, avoid)
            if b.op == "const":
                c = b.a[0]
                less = (1 << e.w) - c            # the same as taking this away
                if c <= 0xFFFF and not (less <= 0xFFFF and f.least(a) >= less):
                    self.op("ADDI", d, c)
                    over = f.most(a) + c > ir.ones(e.w)
                else:
                    down = less <= 0xFFFF or f.least(a) >= less
                    t = self.temp(st, av)
                    self.number(t, less if down else c)
                    self.op("SUB" if down else "ADD", d, t)
                    over = f.least(a) < less if down else f.most(a) + c > ir.ones(e.w)
            else:
                r = self.reg(b, st, av)
                self.op("ADD" if e.op == "add" else "SUB", d, r)
                over = e.op == "sub" or f.most(a) + f.most(b) > ir.ones(e.w)
            if over and e.w < 32:
                self.clean(d, e.w)
        elif e.op == "mul":
            a, b = e.a
            if b.w > 16 and f.most(b) > 0xFFFF:
                raise Unsupported("a factor of more than 16 bits")
            a, b = self.reg(a, st, av), b
            b = self.reg(b, st, (*av, a))
            top = f.most(e.a[1]).bit_length()
            self.op("MOVI", d, 0)
            for i in reversed(range(top)):
                if i < top - 1:
                    self.op("SHL", d, 1)
                skip = self.label()
                self.op("TSTI", b, 1 << i)
                self.op("JZ", skip)
                self.op("ADD", d, a)
                self.place(skip)
            if f.most(e.a[0]) * f.most(e.a[1]) > ir.ones(e.w) and e.w < 32:
                self.clean(d, e.w)
        elif e.op in ("div", "mod"):
            self.divide(e, d, st, avoid)
        elif e.op in ("shl", "shr"):
            a, b = e.a
            k = self.reg(b, st, av)
            self.build(a, d, st, (*avoid, k))
            top = (e.w - 1).bit_length()
            most = f.most(b)
            for i in range(min(b.w, top)):
                if most >> i:
                    skip = self.label()
                    self.op("TSTI", k, 1 << i)
                    self.op("JZ", skip)
                    self.op("SHL" if e.op == "shl" else "SHR", d, 1 << i)
                    self.place(skip)
            if most >> top:                      # past the end
                skip = self.label()
                self.op("CMPI", k, 1 << top)
                self.op("JC", skip)
                self.op("MOVI", d, 0)
                self.place(skip)
            if e.op == "shl" and e.w < 32:
                self.clean(d, e.w)
        elif e.op == "mux":
            self.choose(e, d, st, avoid)
        elif e.op in ("and", "or", "xor"):
            self.build(e.a[0], d, st, avoid)
            r = self.reg(e.a[1], st, av)
            self.op(e.op.upper(), d, r)
        elif e.op == "not":
            self.build(e.a[0], d, st, avoid)
            t = self.temp(st, av)
            self.number(t, ir.ones(e.w))
            self.op("XOR", d, t)
        else:
            raise Unsupported(f"no code for {e}")

    def divide(self, e: E, d: int, st: State, avoid) -> None:
        """Long division: the divisor shifted up, compared and taken away, a bit at a time."""
        a, b = e.a
        av = (*avoid, d)
        f = st.facts
        n = f.most(a).bit_length()
        low = max(1, f.least(b)).bit_length()
        if f.most(b).bit_length() + max(0, n - low) > 32:
            raise Unsupported("a division this wide")
        q = None
        if e.op == "div":                        # d becomes the quotient, the rest goes into a temporary
            q = d
            d = self.temp(st, av)
            self.build(a, d, st, av)
            self.op("MOVI", q, 0)
        else:
            self.build(a, d, st, avoid)
        t = self.temp(st, (*av, d))
        self.build(b, t, st, (*av, d))
        k = max(0, n - low)
        if k:
            self.op("SHL", t, k)
        for i in reversed(range(k + 1)):
            skip = self.label()
            if q is not None and i < k:
                self.op("SHL", q, 1)
            self.op("CMP", d, t)
            self.op("JC", skip)
            self.op("SUB", d, t)
            if q is not None:
                self.op("ADDI", q, 1)
            self.place(skip)
            if i:
                self.op("SHR", t, 1)

    def choose(self, e: E, d: int, st: State, avoid) -> None:
        """One value or the other, joined again right after: for a choice that nothing else shares."""
        s, a, b = e.a
        if d in self.temps:                      # a copy of something the tape or F still has
            self.forget(st, d)
        elif self.lives(e, d, st):
            t = self.temp(st, (*avoid, d))       # d is read on the way
            self.build(e, t, st, (*avoid, d))
            self.op("MOV", d, t)
            return
        no, out = self.label(), self.label()
        self.test(s, st, None, no, (*avoid, d))
        other = st.copy()
        know = lambda x, true: st.facts.learn(s, true).apply(x) if simple(s) and not parity(s) else x      # noqa: E731
        self.build(know(b, True), d, st, avoid)
        self.op("JMP", out)
        self.place(no)
        self.build(know(a, False), d, other, avoid)
        self.place(out)
        self.forget(other, d)
        j = st.join(other)
        st.cache, st.new, st.saved = j.cache, j.new, j.saved

    def build_cat(self, e: E, d: int, st: State, avoid) -> None:
        if e.w > 32:
            raise Unsupported(f"a value of {e.w} bits")
        at = 0
        for x in e.a:                            # immediate operands end at bit 15: above it, the upper half by itself
            if at + x.w > 16 and (x.op == "const" and x.a[0] or x.op != "const" and x.w == 1):
                hi, lo = ir.slice_(e, 16, e.w - 16), ir.slice_(e, 0, 16)
                t = None if lo.op == "const" else self.reg(lo, st, (*avoid, d))     # first: d can hold what it reads
                self.build(hi, d, st, avoid if t is None else (*avoid, t))
                self.op("SHL", d, 16)
                if t is not None:
                    self.op("ADD", d, t)
                elif lo.a[0]:
                    self.op("ADDI", d, lo.a[0])
                return
            at += x.w
        at = k = 0
        items = []
        for x in e.a:
            if x.op == "const":
                k |= x.a[0] << at
            else:
                items.append((x, at))
            at += x.w
        bunches, rest = self.bunches(items)
        # d can hold a word that is read here (a register that shifts): what comes from it is then
        # built first, in place; if that is more than one field, the old word goes aside
        mine = {st.cache[d]} if d in st.cache else {ir.var(n, self.width[n]) for n, (kind, at) in self.home.items()
                                                   if kind == "reg" and at == d and n not in st.written}
        reads = lambda x: any(m in parts([x]) for m in mine)      # noqa: E731
        from_d = [b for b in bunches if b[0] in mine] + [y for y in rest if reads(y[0])]
        if len(from_d) > 1 or from_d and len(from_d[0]) == 2 and from_d[0][0].w == 1:
            t = self.temp(st, (*avoid, d))
            self.op("MOV", t, d)
            st.cache[t] = next(iter(mine))
            avoid, from_d = (*avoid, t), []
        steps = [("bunch", b) for b in bunches] + [("field", y) for y in rest if y[0].w > 1]
        steps.sort(key=lambda y: y[1] not in from_d)
        bits = [y for y in rest if y[0].w == 1]
        first = True
        for kind, y in steps:
            make = (lambda t, av, y=y: self.bunch(*y, t, st, av)) if kind == "bunch" else (lambda t, av, y=y: self.field(*y, t, st, av))
            if first:
                make(d, avoid)
                self.forget(st, d)
                first = False
            else:
                self.also(lambda t: make(t, (*avoid, d)), d, st, avoid)
        if first and bits and self.source(bits[0][0]) is not None and bits[0][1] == 0:
            self.build(bits[0][0], d, st, avoid)
            bits, first = bits[1:], False
        if first:
            self.op("MOVI", d, k)
        elif k:
            self.op("ADDI", d, k)
        for x, at in bits:
            assert at < 16
            self.cond_add(x, d, 1 << at, st, avoid)

    def also(self, make, d: int, st: State, avoid) -> None:
        t = self.temp(st, (*avoid, d))
        make(t)
        self.forget(st, t)
        self.op("ADD", d, t)

    def field(self, x: E, at: int, d: int, st: State, avoid) -> None:
        """x in d, shifted up to bit `at`."""
        s = self.source(x) if x.op == "slice" else None
        if s is not None and at and s[1] == 0 and x not in st.saved and self.find(x, st) is None and at + x.w <= 32:
            base, lo = s
            clean = st.facts.most(base) >> lo <= ir.ones(x.w)
            if not clean:                        # cut and moved by the same two shifts
                r = self.find(base, st)
                if r is None:
                    self.build(base, d, st, avoid)
                elif r != d:
                    self.op("MOV", d, r)
                self.op("SHL", d, 32 - lo - x.w)
                if at + x.w < 32:
                    self.op("SHR", d, 32 - x.w - at)
                return
        self.build(x, d, st, avoid)
        if at:
            self.op("SHL", d, at)

    def cond_add(self, c: E, d: int, v: int, st: State, avoid) -> None:
        skip = self.label()
        self.test(c, st, None, skip, (*avoid, d))    # what it loads is there on both ways out
        self.op("ADDI", d, v)
        self.place(skip)

    # ---- tests
    def test(self, e: E, st: State, true: str | None, false: str | None, avoid=()) -> None:
        """Branch on a one-bit expression; the target that is None is the next instruction."""
        if e.op in ("eq", "lt") and (e.a[1].op != "const" or e.a[1].a[0] >> 16) and e not in st.saved:
            self.park(e.a[1], self.free(st, avoid) - 1, st, avoid)
        def go(if_true: str, if_false: str):
            if true is None:
                self.op(if_false, false)
            else:
                self.op(if_true, true)
                if false is not None:
                    self.op("JMP", false)
        if e in st.saved:
            self.op("TSTI", self.reg(e, st, avoid), 1)
            go("JNZ", "JZ")
        elif e.op == "const":
            t = true if e.a[0] else false
            if t is not None:
                self.op("JMP", t)
        elif e.op == "not":
            self.test_not(e.a[0], st, true, false, avoid)
        elif e.op in ("and", "or"):
            a, b = e.a
            here = self.label()
            if e.op == "and":
                self.test(a, st, None, false or here, avoid)
            else:
                self.test(a, st, true or here, None, avoid)
            before = st.copy()
            self.test(b, st, true, false, avoid)
            j = before.join(st)
            st.cache, st.new, st.saved = j.cache, j.new, j.saved
            self.place(here)
        elif e.op == "mux":
            s, a, b = e.a
            no, here = self.label(), self.label()
            self.test(s, st, None, no, avoid)
            other = st.copy()
            self.test(b, st, true or here, false or here, avoid)
            self.place(no)
            self.test(a, other, true or here, false or here, avoid)
            self.place(here)
            j = st.join(other)
            st.cache, st.new, st.saved = j.cache, j.new, j.saved
        elif e.op == "pin":
            self.op("TSTI", self.P, self.pinbit(e.a[0]))
            go("JNZ", "JZ")
        elif e.op == "var" and self.home[e.a[0]][0] in ("flag", "was"):
            kind, b = self.home[e.a[0]]
            if kind == "flag":
                self.op("TSTI", self.F, b, note=e.a[0])
            else:
                self.op("TSTI", self.Q, self.pinbit(b), note=e.a[0])
            go("JNZ", "JZ")
        elif e.op in ("var", "mem"):
            self.op("TSTI", self.reg(e, st, avoid), 1)
            go("JNZ", "JZ")
        elif e.op == "slice":
            x, lo = e.a
            if lo > 15:                          # an immediate reaches bit 15
                x, lo = ir._mk("slice", x.w - 16, x, 16), lo - 16
            self.op("TSTI", self.reg(x, st, avoid), 1 << lo)
            go("JNZ", "JZ")
        elif e.op == "eq":
            x, c = e.a
            if c.op != "const" or c.a[0] >> 16:
                a = self.reg(x, st, avoid)
                self.op("CMP", a, self.reg(c, st, (*avoid, a)))
            elif self.find(x, st) is None and x.op == "slice" and x.a[1] + x.w <= 16 and x.a[0].w <= 32:
                b, lo = x.a
                if c.a[0] == 0:
                    self.op("TSTI", self.reg(b, st, avoid), ir.ones(x.w) << lo)
                else:
                    field = ir.cat(ir.const(0, lo), x) if lo else x
                    self.op("CMPI", self.reg(field, st, avoid), c.a[0] << lo)
            else:
                self.op("CMPI", self.reg(x, st, avoid), c.a[0])
            go("JZ", "JNZ")
        elif e.op == "lt":
            a, b = e.a
            if b.op == "const" and b.a[0] <= 0xFFFF:
                self.op("CMPI", self.reg(a, st, avoid), b.a[0])
                go("JC", "JNC")
            elif a.op == "const" and a.a[0] < 0xFFFF:
                self.op("CMPI", self.reg(b, st, avoid), a.a[0] + 1)
                go("JNC", "JC")
            else:
                r = self.reg(a, st, avoid)
                self.op("CMP", r, self.reg(b, st, (*avoid, r)))
                go("JC", "JNC")
        elif parity(e):
            self.op("TSTI", self.count(e, st, avoid), 1)
            go("JNZ", "JZ")
        elif e.op == "xor":
            a, b = e.a
            self.test(ir.bitop("or", ir.bitop("and", a, ir.not_(b)), ir.bitop("and", ir.not_(a), b)), st, true, false, avoid)
        elif e.w == 1:
            self.op("TSTI", self.reg(e, st, avoid), 1)
            go("JNZ", "JZ")
        else:
            raise Unsupported(f"no test for {e}")

    def count(self, e: E, st: State, avoid) -> int:
        """A register whose bit 0 is the parity e: one is added for each bit that is set."""
        key = ir._mk("count", 32, e)
        t = self.find(key, st)
        if t is None:
            bits, turned = leaves(e)
            for b in bits:
                self.park(b, self.free(st, avoid) - 1, st, avoid, None, True)
            t = self.temp(st, avoid)
            self.op("MOVI", t, turned)
            for b in bits:
                self.cond_add(b, t, 1, st, avoid)
            st.cache[t] = key
        return t

    def test_not(self, e: E, st: State, true, false, avoid) -> None:
        if true is not None and false is not None or e.op != "const":
            if true is None:                    # not e falls through when e is false
                self.test(e, st, false, None, avoid)
            elif false is None:
                self.test(e, st, None, true, avoid)
            else:
                self.test(e, st, false, true, avoid)
        else:
            self.test(ir.not_(e), st, true, false, avoid)

    # ---- a stage
    def stage(self, pend: dict[str, E], st: State, after=()) -> State:
        """Emit all updates. `after` lists values worth keeping in a temporary for later."""
        pend = {t: st.facts.apply(e) for t, e in pend.items()}
        gs = self.groups({t: e for t, e in pend.items() if not self.idle(t, e)})
        for i, group in enumerate(gs):
            end = self.label()
            ends: list[State] = []
            self.later = [frozenset(after), parts(e for h in gs[i + 1:] for e in h.values())]
            self.tree(group, st, end, ends, {})
            self.place(end)
            st = ends[0]
            for s in ends[1:]:
                st = st.join(s)
        return st

    @staticmethod
    def idle(t: str, e: E) -> bool:
        return e.op == "var" and e.a[0] in (t, KEEP)

    def groups(self, pend: dict[str, E], test: E | None = None) -> list[dict[str, E]]:
        """Updates that share a test or read each other's registers in a circle go together;
        the groups come in an order in which nobody reads what an earlier one has written.
        With `test`, the updates that depend on it are one group and never carry the others
        along, even if these share another test with them."""
        names = list(pend)
        root = {t: t for t in names}

        def top(t):
            while root[t] != t:
                t = root[t]
            return t
        seen: dict = {}
        hang = {t: self.tests(t, pend[t]) for t in names}
        about = frozenset() if test is None else subject(test)
        mine = [t for t in names if any(subject(a) & about for a in hang[t])]
        for t in mine[1:]:
            root[top(t)] = top(mine[0])
        for t in names:
            for a in hang[t] if t not in mine else ():
                for s in subject(a):
                    if s in seen:
                        root[top(t)] = top(seen[s])
                    seen[s] = t
        while True:
            comp: dict[str, list[str]] = {}
            for t in names:
                comp.setdefault(top(t), []).append(t)
            rd = {c: frozenset().union(*(ir.reads(pend[t]) for t in ts)) for c, ts in comp.items()}
            after = {c: {d for d in comp if d != c and rd[d] & set(comp[c])} for c in comp}  # who must go first
            order, left = [], dict(after)
            while left:
                ready = [c for c in left if not left[c] & set(left)]
                if not ready:
                    break
                order.append(ready[0])
                del left[ready[0]]
            if not left:
                return self.plain_together([{t: pend[t] for t in comp[c]} for c in order])
            if test is not None:                 # put one group last and keep old copies for it
                live = {c: left[c] & set(left) for c in left}
                best = None
                for c in left:
                    if not live[c] and not any(c in live[d] for d in live):
                        continue
                    need = rd[c] & frozenset(t for d in left if d != c for t in comp[d])
                    # it has to be a job of its own: a test that all of it hangs on and nobody else knows
                    own = frozenset.intersection(*(frozenset(hang[t]) for t in comp[c]))
                    others = {a for d in left if d != c for t in comp[d] for a in hang[t]}
                    if any(n.startswith("@") for n in need) or not own - others:
                        continue
                    cost = len({self.F if self.home[n][0] == "flag" else n for n in need})
                    if best is None or cost < best[0]:
                        best = (cost, c, need)
                if best and best[0] <= 3 and len(left) > 1:
                    _, c, need = best
                    return [Copies(need), {t: pend[t] for d in comp if d != c for t in comp[d]},
                            {t: pend[t] for t in comp[c]}]
            c = next(iter(left))                 # walk the circle and make it one group
            walk = []
            while c not in walk:
                walk.append(c)
                c = next(iter(left[c] & set(left)))
            ring = walk[walk.index(c):]
            for d in ring[1:]:
                root[top(d)] = top(ring[0])

    def keep_old(self, names: "Copies", st: State) -> dict[E, E]:
        """Copy the old values of registers to the tape: what to read instead of each."""
        old: dict[E, E] = {}
        flags = [n for n in sorted(names) if self.home[n][0] == "flag"]
        if flags:
            at = self.shadow(FLAGS)
            if not st.kept:                      # a second time some of them could be new already
                self.op("STT", self.F, self.F, at, note="flags before the edge")
                st.kept = True
            self.home["was " + FLAGS] = ("tape", at)
            for n in flags:
                old[ir.var(n, 1)] = ir.slice_(ir.var("was " + FLAGS, 16), self.home[n][1].bit_length() - 1, 1)
        for n in sorted(set(names) - set(flags)):
            e = ir.var(n, self.width[n])
            at = self.shadow(n)
            r = self.reg(e, st)
            self.op("STT", r, self.F, at, note=f"{n} before the edge")
            self.home["was " + n] = ("tape", at)
            old[e] = ir.var("was " + n, e.w)
            if r in self.temps:
                st.cache[r] = old[e]
        return old

    def shadow(self, name: str) -> int:
        if name not in self.shadows:
            self.shadows[name] = self.at
            self.at += 1
        return self.shadows[name]

    def tests(self, t: str, e: E) -> tuple[E, ...]:
        """None for an update that is worked out field by field."""
        return () if t in self.flat else tests(t, e)

    def plain_together(self, gs: list[dict[str, E]]) -> list[dict[str, E]]:
        """Neighbours without a choice become one group: their flags are then set at once. A
        group may move back past others that do not read what it writes, or write what it reads."""
        plain = lambda g: not any(self.tests(t, e) for t, e in g.items())      # noqa: E731
        rd = lambda g: frozenset().union(*(ir.reads(e) for e in g.values()))      # noqa: E731
        out: list[dict[str, E]] = []
        for g in gs:
            if plain(g):
                for i in reversed(range(len(out))):
                    if plain(out[i]):
                        out[i] = {**out[i], **g}
                        break
                    if rd(out[i]) & set(g) or rd(g) & set(out[i]):
                        out.append(g)
                        break
                else:
                    out.append(g)
            else:
                out.append(g)
        return out

    def tree(self, pend: dict[str, E], st: State, end: str, ends: list, memo: dict) -> None:
        if time.monotonic() > self.end:
            raise TooBig("too much time")
        pend = {t: e for t, e in pend.items() if not self.idle(t, e)}
        if not pend:
            self.op("JMP", end)
            ends.append(st)
            return
        names = frozenset(pend) | frozenset().union(*(ir.reads(e) for e in pend.values()))
        # a value in a temporary that nothing below uses would only make equal code look different
        use = parts(pend.values())
        for later in self.later:
            use |= later
        st.cache = {r: e for r, e in st.cache.items() if e in use}
        st.saved = {e: a for e, a in st.saved.items() if e in use}
        key = (frozenset(pend.items()), frozenset(st.cache.items()), frozenset(st.new.items()), st.written, frozenset(st.saved.items()),
               st.kept, st.facts.key(names))
        if key in memo:
            self.op("JMP", memo[key][0])
            j = memo[key][1].copy()              # the same code, but what else was known on the way here can differ
            j.facts = j.facts.meet(st.facts)
            ends.append(j)
            return
        here = self.label()
        self.place(here)
        count: Counter = Counter()
        first: dict[E, int] = {}
        for t, e in pend.items():
            for i, a in enumerate(self.tests(t, e)):
                count[a] += 1
                first.setdefault(a, i)
        if not count:
            self.leaf(pend, st)
            self.op("JMP", end)
            ends.append(st)
            memo[key] = (here, st)
            return
        # updates that no longer share a test: one group after the other, inside this branch
        by: Counter = Counter()                 # how many updates hang on each register or pin
        for t, e in pend.items():
            by.update({s for a in self.tests(t, e) for s in subject(a)})
        a = max(count, key=lambda x: (min(by[s] for s in subject(x)), count[x], -first[x]))
        gs = self.groups(pend)
        if len(gs) == 1 and self.apart:
            gs = self.groups(pend, a)
        if len(gs) > 1:
            if isinstance(gs[0], Copies):
                old = self.keep_old(gs[0], st)
                gs = [*gs[1:-1], {t: replace(e, old) for t, e in gs[-1].items()}]
            for i, g in enumerate(gs[:-1]):
                sub, sends = self.label(), []
                self.later.append(parts(e for h in gs[i + 1:] for e in h.values()))
                self.tree(g, st, sub, sends, {})
                self.later.pop()
                self.place(sub)
                st = sends[0]
                for s in sends[1:]:
                    st = st.join(s)
            m = len(ends)
            self.tree(gs[-1], st, end, ends, {})
            j = ends[m]
            for s in ends[m + 1:]:
                j = j.join(s)
            memo[key] = (here, j)
            return
        # a register compared with many numbers is told apart bit by bit
        if a.op == "eq" and a.a[1].op == "const" and a.a[0].w <= 8:
            x = a.a[0]
            vals = [b.a[1].a[0] for b in count if b.op == "eq" and b.a[0] is x and b.a[1].op == "const"]
            if len(vals) > 3:
                m, _ = st.facts.known(x)
                split = [(abs(2 * sum(v >> i & 1 for v in vals) - len(vals)), -i) for i in range(x.w) if not m >> i & 1]
                a = ir.slice_(x, -min(split)[1], 1)
        s1 = st.copy()
        no = self.label()
        self.test(a, s1, None, no)
        s0 = s1.copy()
        s1.facts, s0.facts = s1.facts.learn(a, True), s0.facts.learn(a, False)
        m = len(ends)
        self.tree({t: s1.facts.apply(e) for t, e in pend.items()}, s1, end, ends, memo)
        self.place(no)
        self.tree({t: s0.facts.apply(e) for t, e in pend.items()}, s0, end, ends, memo)
        j = ends[m]
        for s in ends[m + 1:]:
            j = j.join(s)
        memo[key] = (here, j)

    # ---- straight-line code
    def leaf(self, pend: dict[str, E], st: State) -> None:
        flags = {t: e for t, e in pend.items() if self.home.get(t, ("",))[0] == "flag"}
        nodes: dict[str, frozenset] = {t: ir.reads(e) for t, e in pend.items() if t not in flags}
        if flags:
            nodes[FLAGS] = frozenset().union(*(ir.reads(e) for e in flags.values()))
        writes = {n: (frozenset(flags) if n == FLAGS else frozenset({n})) for n in nodes}
        held: dict[str, int] = {}
        while nodes:
            ok = [n for n in nodes if not any(nodes[m] & writes[n] for m in nodes if m != n)]
            if ok:
                n = ok[0]
                if n == FLAGS:
                    self.set_flags(flags, st)
                else:
                    self.store(n, pend[n], st, held.pop(n, None))
                del nodes[n]
            else:                               # a circle: take one new value aside
                n = next((m for m in nodes if m != FLAGS and m not in held and not m.startswith("@")), None)
                if n is None:
                    raise NoRoom("a circle of updates")
                t = self.temp(st)
                self.build(pend[n], t, st)
                if len(self.temps) - len(st.held) > 3:
                    st.held |= {t}
                    held[n] = t
                else:                            # on the tape: the rest needs the registers
                    at = self.shadow(f"new {n}")
                    self.op("STT", t, self.F, at, note=f"{n}, not yet")
                    held[n] = ~at
                nodes[n] = frozenset()

    def store(self, t: str, e: E, st: State, held: int | None) -> None:
        self.note(f"{t} <= {brief(e)}")
        if t.startswith("@"):                   # a memory: cat(address, data)
            m = self.chip.mems[t[1:]]
            aw = m.waddr.w
            self.park(ir.slice_(e, aw, m.w), self.free(st, ()) - 1, st, ())
            r = self.reg(ir.slice_(e, 0, aw), st)
            d = self.reg(ir.slice_(e, aw, m.w), st, (r,))
            self.op("STT", d, r, self.memat[m.name])
            st.written |= {t}
            return
        if t.startswith("="):                   # an output word
            self.put(t, e, st)
            return
        kind, at = self.home[t]
        if held is not None and held < 0:
            r = at if kind == "reg" else self.temp(st)
            self.op("LDT", r, self.F, ~held, note=t)
            if kind != "reg":
                self.op("STT", r, self.F, at)
                st.new[r] = t
        elif held is not None:
            st.held -= {held}
            if kind == "reg":
                self.op("MOV", at, held)
            else:
                self.op("STT", held, self.F, at)
                st.new[held] = t
        elif kind == "reg":
            if t in ir.reads(e) and not chain(e, t) and self.find(e, st) is None:
                r = self.reg(e, st)
                self.op("MOV", at, r)
            else:
                self.build(e, at, st)
        else:
            r = self.find(e, st)
            if r is None:
                r = self.temp(st)
                self.build(e, r, st)
                st.new[r] = t
            self.op("STT", r, self.F, at)
        st.written |= {t}

    def set_flags(self, flags: dict[str, E], st: State) -> None:
        self.note("; ".join(f"{t} <= {brief(e)}" for t, e in flags.items()))
        up = clear = 0
        conds = []
        for t, e in flags.items():
            b = self.home[t][1]
            m, v = st.facts.known(ir.var(t, 1))
            if e.op == "const":
                if m and v == e.a[0]:
                    continue
                if e.a[0]:
                    up |= b
                if not m or v:
                    clear |= b
            else:
                if not (m and v == 0):
                    clear |= b
                conds.append((e, b))
        d = self.F
        for e, _ in conds:
            self.park(e, self.free(st, ()) - 1, st, (), None, True)
        if any(ir.reads(e) & set(flags) for e, _ in conds):
            d = self.temp(st)
            self.op("MOV", d, self.F)
        if clear:
            t = self.temp(st, (d,))
            self.op("MOVI", t, 0xFF00 & ~clear)
            self.op("AND", d, t)
        if up:
            self.op("ADDI", d, up)
        bunches, rest = self.bunches([(e, b.bit_length() - 1) for e, b in conds])
        for b in bunches:
            self.also(lambda t, b=b: self.bunch(*b, t, st, (d,)), d, st, ())
        for e, at in rest:
            self.cond_add(e, d, 1 << at, st, (d,))
        if d != self.F:
            self.op("MOV", self.F, d)
        st.written |= frozenset(flags)

    # ---- outputs
    def put(self, t: str, e: E, st: State) -> None:
        if t[0] == "=" and t != "=reg":
            self.op("STT", self.reg(e, st), self.F, self.out_at, note="the outputs of the other bank")
        else:
            r, o = self.find(e, st), self.temps[-1]
            if r is None:
                self.forget(st, o)
                self.build(e, o, st)
            elif r != o:
                self.op("MOV", o, r)

    def lookup(self, vals: tuple) -> str:
        """The name of a table on the tape."""
        if vals not in self.tables:
            self.tables[vals] = self.at
            self.memat[f"=table{len(self.tables)}"] = self.at
            self.at += len(vals)
        return next(k for k, v in self.memat.items() if v == self.tables[vals] and k.startswith("=table"))


def atoms_deep(e: E):
    if e.w == 1 and simple(e):
        yield e
    else:
        for x in ir.kids(e):
            yield from atoms_deep(x)


def chain(e: E, t: str) -> bool:
    """e uses register t once, at the start of one chain of operations."""
    while not (e.op == "var" and e.a[0] == t):
        ks = [x for x in ir.kids(e) if t in ir.reads(x)]
        if len(ks) != 1:
            return False
        if e.op == "cat" and ks[0].w == 1:
            return False
        if e.op in ("sub", "and", "or", "xor") and ks[0] is not e.a[0]:
            return False
        if e.op == "add" and ks[0] is not e.a[0]:
            return False
        e = ks[0]
    return True


def brief(e: E) -> str:
    s = str(e)
    return s if len(s) < 70 else s[:67] + "..."
