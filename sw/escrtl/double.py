"""A chip as two programs that run in step, for designs that are too long or too slow as one.

Both programs start each step on the same tick. One reads the pins and leaves them on the tape
for the other. Each works out its own registers; of the other's it sees the values from before
the step, because those are copies on the tape that change only at the tick SYNC, when both have
long finished reading. Then each sets its own output pins. Every tick at which the two depend on
each other follows from the longest paths through their code.

Contexts 0 and 1, both paired and both with 512 words, so the chip takes the whole machine.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from dataclasses import replace as replace_plan

from . import build as B
from . import ir
from .gen import KEEP, Facts, Gen, NoRoom, State, TooBig, atoms, parts, subject
from .ir import E, replace
from .netlist import Chip, Unsupported


@dataclass(frozen=True)
class Split:
    """What program 0 does; the rest is program 1's."""
    regs: frozenset
    pins: frozenset


@dataclass
class Side:
    """One of the two programs' part of the chip."""
    k: int                                       # 0 or 1, also its context
    bank: str
    regs: list[str]
    outs: dict[int, tuple[E, E]]
    mems: list[str]
    shared: list[str]                            # its registers that the other reads
    foreign: dict[str, tuple[E, str, int]]       # the other's registers it reads: what stands for each, its cell's name, width
    late: bool = False                           # its outputs hang on the other's registers
    cells: dict[str, int] = field(default_factory=dict)      # the tape cells of both: copies, pins


class Pair:
    """The chip in a form with fixed registers, and how it can be split."""

    def __init__(self, chip: Chip):
        self.chip = chip
        self.was = set(chip.prev.values())
        fr = B.frame(chip)
        self.pins = {(fr.main, p): x for p, x in fr.here.items()}
        self.pins.update({("B" if fr.main == "A" else "A", p): x for p, x in fr.there.items()})
        inb = {b for b, _ in chip.inputs.values()}
        outb = {b for b, _ in self.pins}
        self.banks = ("A", "B") if len(inb | outb) == 2 else (next(iter(inb | outb)),) * 2
        self.inb = inb
        self.reads_: dict = {}
        # a memory and all that reads it stay together
        self.tied: dict[str, frozenset] = {}
        for m in chip.mems:
            rd = [n for n, r in chip.regs.items() if "@" + m in self.reads(r.next)]
            self.tied[m] = frozenset(rd)

    def reads(self, e: E) -> frozenset:
        """Registers, pins and memories that e reads, through kept nets."""
        if e not in self.reads_:
            out = set()
            for n in ir.reads(e):
                out |= self.reads(self.chip.defs[n]) if n[0] == "~" else {n}
            self.reads_[e] = frozenset(out)
        return self.reads_[e]

    def free_pins(self) -> bool:
        return self.banks[0] == self.banks[1]

    def side(self, split: Split, k: int, flags: tuple = ((), ())) -> Side:
        c = self.chip
        mine = lambda n: (n in split.regs) == (k == 0)      # noqa: E731
        regs = [n for n in c.regs if n not in self.was and mine(n)]
        outs = {p: x for (b, p), x in self.pins.items() if ((b, p) in split.pins) == (k == 0)}
        mems = [m for m in c.mems if not ir.is_const(c.mems[m].wen, 0) and self.mem_side(split, m) == k]
        need: set = set()
        for n in regs:
            need |= self.reads(c.regs[n].next)
        for m in mems:
            for e in (c.mems[m].wen, c.mems[m].waddr, c.mems[m].wdata):
                need |= self.reads(e)
        now: set = set()
        for v, oe in outs.values():
            now |= self.reads(v) | self.reads(oe)
        theirs = [n for n in c.regs if n not in self.was and not mine(n) and n in need | now]
        foreign = {}
        for n in theirs:
            w = c.regs[n].w
            if n in flags[1 - k]:
                bit = 8 + flags[1 - k].index(n)
                foreign[n] = (ir.slice_(ir.var(f"F{1 - k}", 16), bit, 1), f"F{1 - k}", 16)
            else:
                foreign[n] = (ir.var(f"{n}'", w), n, w)
        return Side(k, self.banks[k], regs, outs, mems, [], foreign, any(n in now for n in theirs))

    def mem_side(self, split: Split, m: str) -> int:
        t = self.tied[m]
        return 0 if t & split.regs else 1

    def allowed(self, split: Split) -> bool:
        c = self.chip
        for m, t in self.tied.items():
            if t & split.regs and t - split.regs:
                return False
            k = self.mem_side(split, m)
            for at, (v, oe) in self.pins.items():
                if "@" + m in self.reads(v) | self.reads(oe) and (at in split.pins) != (k == 0):
                    return False
        return bool(c.regs)


def half(pair: Pair, sd: Side, plan: B.Plan, base: int, cap: int, end: float, careful: bool) -> tuple[Gen, list[tuple]]:
    """The code of one side, from the step's first tick to the jump back."""
    chip = pair.chip
    put = {ir.var(n, chip.regs[n].w): e for n, (e, _, _) in sd.foreign.items()}
    f = lambda e: replace(e, put)      # noqa: E731
    part = Chip(chip.name, chip.clock, regs={n: r for n, r in chip.regs.items() if n in sd.regs or n in pair.was}, mems=chip.mems,
                inputs=chip.inputs, prev=chip.prev, spec=chip.spec)
    part.defs = {n: f(e) for n, e in chip.defs.items()}
    g = Gen(part, plan.hot, plan.flags, plan.apart, base=base)
    for m in chip.mems:                          # one place for both: a memory belongs to one side
        g.memat[m] = sd.cells["@" + m]
    g.bank = sd.bank if len(pair.inb) == 2 else next(iter(pair.inb), sd.bank)
    g.cap, g.end, g.careful, g.flat = cap, end, careful, plan.flat
    for e, cell, w in sd.foreign.values():
        n = next(iter(ir.reads(e)))
        g.home[n], g.width[n] = ("tape", sd.cells[cell]), w
    wires = B._Wires(g, plan)
    P, t0 = g.P, g.temps[0]
    g.place("loop")
    g.op("WAITT")
    g.place("step")
    if len(pair.inb) == 2:                       # each reads its bank and gets the other from the tape
        g.op("GETP", P)
        g.op("STT", P, g.F, sd.cells["pins" + sd.bank])
        g.op("NOP")
        g.op("NOP")
        g.op("LDT", t0, g.F, sd.cells["pins" + pair.banks[1 - sd.k]])
        g.op("SHL", t0, 8)
        g.op("ADD", P, t0)
    elif pair.inb:
        if sd.k == pair.banks.index(next(iter(pair.inb))):
            g.op("GETP", P)
            g.op("STT", P, g.F, sd.cells["pins"])
        else:
            for _ in range(4):
                g.op("NOP")
            g.op("LDT", P, g.F, sd.cells["pins"])
    st = State(Facts(), {}, {})
    pend = {n: f(chip.regs[n].next) for n in sd.regs}
    for m in sd.mems:
        x = chip.mems[m]
        w = x.waddr.w + x.w
        pend["@" + m] = ir.mux(f(x.wen), ir.var(KEEP, w), ir.cat(f(x.waddr), f(x.wdata)))
    value, groups = B.gather({p: (f(v), f(oe)) for p, (v, oe) in sd.outs.items()}) if sd.outs else (None, [])
    pend, _, st = wires.stage(pend, st, [])
    st = g.stage(pend, st, parts([value] if value is not None else []))
    # ---- both have read all they need of each other: the copies change
    gone = st.written | {n for e, _, _ in sd.foreign.values() for n in ir.reads(e)}
    cache = {r: e for r, e in st.cache.items() if not ir.reads(e) & gone}
    cache.update({r: ir.var(n, chip.regs[n].w) for r, n in st.new.items() if n in chip.regs})
    st = State(st.facts.without(gone), cache, {})
    g.op("ADDT", "SYNC")
    g.op("WAITT", "SYNC")
    done = set()
    for n in sd.shared:
        kind, at = g.home[n]
        cell = f"F{sd.k}" if kind == "flag" else n
        if cell in done:
            continue
        done.add(cell)
        r = g.F if kind == "flag" else g.reg(ir.var(n, chip.regs[n].w), st)
        g.op("STT", r, g.F, sd.cells[cell], note=f"{cell} for the other program")
    g.op("MARK", "LEFT")                         # its copies are on the tape
    if sd.late:
        g.op("ADDT", "DONE - SYNC")
        g.op("WAITT", "DONE")
    since = "DONE" if sd.late else "SYNC"
    # ---- the outputs, from the new values
    if value is not None:
        pend, enables, st = wires.stage({"=reg": value}, st, [oe for oe, _ in groups if oe is not None])
        st.written = frozenset()
        groups = [(None if oe is None else enables.pop(0), pins) for oe, pins in groups]
        g.stage(pend, st)
        o = g.temps[-1]
        g.op("ADDT", f"OUT - {since}")
        if len(groups) == 2 and groups[0][0] is None:
            groups = [(groups[1][0], groups[1][1], groups[0][1])]
        else:
            groups = [(oe, pins, 0) for oe, pins in groups]
        for i, (oe, pins, always) in enumerate(groups):
            if i:
                g.op("ADDT", 1)
            if oe is None:
                g.op("EMITR", pins, o, pins)
                continue
            off, on = g.label(), g.label()
            s = State(Facts(), {o: ir.var("=held", 8)}, {}, held=frozenset({o}))
            g.test(oe, s, None, off)
            g.op("EMITR", pins | always, o, pins | always)
            g.op("JMP", on)
            g.place(off)
            g.op("EMITR", pins | always, o, always)
            g.place(on)
        g.op("ADDT", f"PERIOD - OUT - {len(groups) - 1}")
    else:
        g.op("ADDT", f"PERIOD - {since}")
    if chip.prev:
        g.op("MOV", g.Q, P)
    g.op("JMP", "loop")
    g.groups_here = len(groups)
    return g, B.tidy(B.share(B.tidy(g.code), "step", "loop"))


def spans(code: list[tuple], late: bool) -> tuple[int, int, int]:
    """Ticks of the longest way through each part: to SYNC, from there until its copies are on the
    tape, and from the last wait to the end."""
    at = {a[0]: i for i, (op, a, _) in enumerate(code) if op in ("WAITT", "MARK") and a}
    return (B.longest(code, "step", {"SYNC"}), B.longest(code, at["SYNC"] + 1, {"LEFT"}),
            B.longest(code, at["DONE" if late else "SYNC"] + 1, {"loop"}))


@dataclass
class Result:
    key: tuple                                   # words over the limit, ticks per step, words
    sides: tuple
    codes: tuple
    gens: tuple
    times: tuple                                 # SYNC, DONE, PERIOD


class Search:
    """Looks for a split and for the plans of its two sides."""

    def __init__(self, chip: Chip, single: B.Plan, seconds: float, trials: int, start: int):
        import time
        self.pair, self.single = Pair(chip), single
        self.end, self.left, self.clock = time.monotonic() + seconds, trials, time.monotonic
        self.memo: dict = {}
        self.dice = random.Random(start)
        self.use, _, _ = B._use(chip)
        self.why: Counter = Counter()

    def late(self) -> bool:
        return self.left <= 0 or self.clock() > self.end

    def flags(self, split: Split, k: int) -> tuple:
        c = self.pair.chip
        mine = [n for n, r in c.regs.items() if r.w == 1 and n not in self.pair.was and (n in split.regs) == (k == 0)]
        return tuple(sorted(mine, key=lambda n: -self.use[n])[:8])

    def plan(self, split: Split, k: int) -> B.Plan:
        """A plan for a side taken over from the one that was best for the whole."""
        c, one = self.pair.chip, self.single
        mine = {n for n in c.regs if (n in split.regs) == (k == 0)}
        return B.Plan((), self.flags(split, k), True, one.wires, one.tables, 0, (), frozenset(n for n in one.flat if n in mine or n[0] == "="))

    def cells(self, a: Side, b: Side) -> dict[str, int]:
        c, at = self.pair.chip, 0
        out = {}
        for n in ("pins",) if len(self.pair.inb) == 1 else ("pinsA", "pinsB") if self.pair.inb else ():
            out[n], at = at, at + 1
        for s in (a, b):
            for _, cell, _ in s.foreign.values():
                if cell not in out:
                    out[cell], at = at, at + 1
        for m in c.mems.values():
            out["@" + m.name], at = at, at + m.size
        out["free"] = at
        return out

    def make(self, split: Split, plans: tuple[B.Plan, B.Plan]) -> Result | None:
        k = (split, plans)
        if k in self.memo:
            return self.memo[k]
        self.left -= 1
        self.memo[k] = r = self._make(split, plans)
        return r

    def _make(self, split, plans) -> Result | None:
        flags = (plans[0].flags, plans[1].flags)
        a, b = (self.pair.side(split, k, flags) for k in (0, 1))
        a.shared, b.shared = list(b.foreign), list(a.foreign)
        a.cells = b.cells = cells = self.cells(a, b)
        got, base = [], cells["free"]
        for sd, plan in ((a, plans[0]), (b, plans[1])):
            known = {*sd.regs, *self.pair.was, *(n for e, _, _ in sd.foreign.values() for n in ir.reads(e)), *self.pair.chip.defs}
            put = {ir.var(n, self.pair.chip.regs[n].w): e for n, (e, _, _) in sd.foreign.items()}
            used = parts([e for n in sd.regs for e in [self.pair.chip.regs[n].next]] + [x for v in sd.outs.values() for x in v] + list(self.pair.chip.defs.values()))
            fit = lambda xs: tuple(replace(x, put) for x in xs if x in used and all(n[0] in "#@" or n in known for n in ir.reads(replace(x, put))))      # noqa: E731,B023
            plan = replace_plan(plan, wires=fit(plan.wires), tables=fit(plan.tables))
            try:
                key = (sd.k, tuple(sd.regs), tuple(sd.outs), tuple(sorted(cells.items())), tuple(sd.shared), tuple(sd.foreign), plan, base)
                if key not in self.memo:
                    try:
                        self.memo[key] = half(self.pair, sd, plan, base, 6000, self.end, False)
                    except TooBig:
                        raise
                    except NoRoom:
                        self.memo[key] = half(self.pair, sd, plan, base, 6000, self.end, True)
                g, code = self.memo[key]
            except (NoRoom, Unsupported, ValueError) as e:
                self.why[str(e)] += 1
                return None
            got.append((g, code))
            base = g.at
        if base > 256:
            self.why["more than 256 words of tape"] += 1
            return None
        up = lambda t: -(-t // 4) * 4      # noqa: E731
        x, y = spans(got[0][1], a.late), spans(got[1][1], b.late)
        sync = up(max(x[0], y[0]) + 8)
        done = sync + (up(max(x[1], y[1]) + 8) if a.late or b.late else 0)
        # a side that need not wait for DONE has everything after SYNC in one part
        period = max((done if s.late else sync) + up(z[2] + 8) for s, z in ((a, x), (b, y)))
        words = tuple(sum(c[0] not in ("label", "note", "MARK") for c in code) + len(start(self.pair, s, g)) for s, (g, code) in zip((a, b), got))
        key = (sum(max(0, w - 512) for w in words), period, sum(words))
        return Result(key, (a, b), (got[0][1], got[1][1]), (got[0][0], got[1][0]), (sync, done, period))

    # ---- where to start
    def seeds(self):
        """Splits that keep together what hangs on the same tests."""
        pr, c = self.pair, self.pair.chip
        regs = [n for n in c.regs if n not in pr.was]
        group = {n: n for n in regs}

        def top(n):
            while group[n] != n:
                n = group[n]
            return n
        for t in pr.tied.values():
            t = [n for n in t if n in group]
            for n in t[1:]:
                group[top(n)] = top(t[0])
        weight = {n: 3 + len(atoms(c.regs[n].next)) * 3 + c.regs[n].w // 8 for n in regs}
        about = {n: frozenset(s for a in atoms(c.regs[n].next) for s in subject(a)) | pr.reads(c.regs[n].next) for n in regs}
        items: dict[str, list[str]] = {}
        for n in regs:
            items.setdefault(top(n), []).append(n)
        load = {k: sum(weight[n] for n in v) for k, v in items.items()}
        topic = {k: frozenset().union(*(about[n] for n in v)) | set(v) for k, v in items.items()}
        by_bank = frozenset(at for at in pr.pins if at[0] == "A")
        for seed in sorted(items, key=lambda k: -load[k])[:6]:
            for how in (1, 2):
                a, w = [seed], load[seed]
                words = set(topic[seed])
                left = [k for k in items if k != seed]
                while left and w < sum(load.values()) / 2:
                    k = max(left, key=lambda k: (len(topic[k] & words) / (1 + len(topic[k])) ** (how / 2), -load[k], k))
                    a.append(k)
                    left.remove(k)
                    w += load[k]
                    words |= topic[k]
                mine = frozenset(n for k in a for n in items[k])
                if pr.free_pins():
                    pins = frozenset(at for at, (v, oe) in pr.pins.items()
                                     if sum(n in mine for n in pr.reads(v) | pr.reads(oe)) * 2 > sum(n in c.regs for n in pr.reads(v) | pr.reads(oe)))
                else:
                    pins = by_bank
                yield Split(mine, pins)
                if not pr.free_pins():
                    yield Split(frozenset(regs) - mine, pins)

    def moves(self, split: Split, plans):
        pr, c = self.pair, self.pair.chip
        regs = [n for n in c.regs if n not in pr.was]
        tied = {n: t for t in pr.tied.values() for n in t}
        for n in regs:
            s = Split(split.regs ^ tied.get(n, frozenset({n})), split.pins)
            yield s, tuple(replace_plan(self.plan(s, k), flat=plans[k].flat | frozenset(x for x in plans[1 - k].flat if x == n), apart=plans[k].apart,
                                        wires=plans[k].wires, tables=plans[k].tables) for k in (0, 1))
        if pr.free_pins():
            for at in pr.pins:
                yield Split(split.regs, split.pins ^ {at}), plans
        for k in (0, 1):
            p = plans[k]
            other = lambda q, k=k: (q, plans[1]) if k == 0 else (plans[0], q)      # noqa: E731
            mine = [n for n in regs if (n in split.regs) == (k == 0)]
            for t in [*[n for n in mine if c.regs[n].w > 1 and len(atoms(c.regs[n].next)) > 1], "=reg"]:
                yield split, other(replace_plan(p, flat=p.flat ^ {t}))
            for h in p.hot:
                yield split, other(replace_plan(p, hot=tuple(x for x in p.hot if x != h)))
            for n in sorted((n for n in mine if n not in p.flags and n not in p.hot), key=lambda n: -self.use[n])[:8]:
                if len(p.hot) < (1 if c.prev else 2):
                    yield split, other(replace_plan(p, hot=(*p.hot, n)))
                for h in p.hot:
                    yield split, other(replace_plan(p, hot=tuple(n if x == h else x for x in p.hot)))
            for w in B._nodes([c.regs[n].next for n in mine] + list(c.defs.values()))[:12]:
                yield split, other(replace_plan(p, wires=tuple(x for x in p.wires if x is not w) if w in p.wires else (*p.wires, w)))
            yield split, other(replace_plan(p, apart=not p.apart))
            yield split, other(replace_plan(p, tables=() if p.tables else B._tables(c, [c.regs[n].next for n in mine] + [v for v, _ in pr.pins.values()])))

    def run(self) -> tuple[Split, tuple, Result]:
        found = []
        for s in dict.fromkeys(self.seeds()):
            if self.pair.allowed(s):
                plans = (self.plan(s, 0), self.plan(s, 1))
                r = self.make(s, plans)
                if r is not None:
                    found.append((r.key, len(found), s, plans, r))
        if not found:
            raise Unsupported(f"no split into two programs: {', '.join(self.why) or 'nothing to divide'}")
        found.sort(key=lambda x: x[:2])
        starts = found[:3]
        total = self.left
        best = None
        for i, (_, _, *x) in enumerate(starts):
            x = self.descend(*x, total - total * 2 * (i + 1) // (3 * len(starts)))
            if best is None or x[2].key < best[2].key:
                best = x
        idle = 0
        while not self.late() and idle < 8:      # a few changes away from the best, and down again
            s, plans, r = best
            for _ in range(self.dice.choice((2, 2, 3, 4))):
                s2, p2 = self.dice.choice([x for x in self.moves(s, plans) if self.pair.allowed(x[0])])
                q = self.make(s2, p2)
                if q is not None:
                    s, plans, r = s2, p2, q
            x = self.descend(s, plans, r, max(0, self.left - total // 8))
            idle += 1
            if x[2].key < best[2].key:
                best, idle = x, 0
        return best

    def descend(self, s: Split, plans, r: Result, floor: int) -> tuple:
        """Any single change that helps, until none does or `floor` trials are left."""
        better = True
        while better and self.left > floor and not self.late():
            better = False
            steps = [x for x in self.moves(s, plans) if self.pair.allowed(x[0])]
            self.dice.shuffle(steps)
            for s2, p2 in steps:
                q = self.make(s2, p2)
                if q is not None and q.key < r.key:
                    s, plans, r, better = s2, p2, q, True
                    break
                if self.left <= floor or self.late():
                    break
        return s, plans, r


def start(pair: Pair, sd: Side, g: Gen) -> list[tuple]:
    init = {n: r.init for n, r in pair.chip.regs.items()}
    out = [*B.together(f"r{g.P}", "CTX"), ("MOVI", f"r{g.F}", sum(at for n, (kind, at) in g.home.items() if kind == "flag" and init.get(n)))]
    for n, (kind, at) in g.home.items():
        if kind == "reg":
            out.append(("MOVI", f"r{at}", init[n] & 0xFFFF))
            if init[n] >> 16:
                out.append(("MOVHI", f"r{at}", init[n] >> 16))
    if pair.chip.prev:
        out.append(("MOVI", f"r{g.Q}", 0))
    return [*out, *([] if pair.inb else [("MOVI", f"r{g.P}", 0)])]


def listing(chip: Chip, pair: Pair, r: Result, names: dict) -> tuple[str, str]:
    """The two sources."""
    spec, texts = chip.spec, []
    sync, done, period = r.times
    tape: dict[int, int] = {}
    init = {n: x.init for n, x in pair.chip.regs.items()}
    for sd, g in zip(r.sides, r.gens):
        tape.update({at: init[n] for n, (kind, at) in g.home.items() if kind == "tape" and n in init})
        tape.update({at + i: v for vals, at in g.tables.items() for i, v in enumerate(vals)})
        for n, (e, cell, _) in sd.foreign.items():
            at = sd.cells[cell]
            tape[at] = tape.get(at, 0) | (init[n] << e.a[1] if cell[0] == "F" and e.op == "slice" and cell not in init else init[n])
    for m in pair.chip.mems.values():
        tape.update({r.sides[0].cells["@" + m.name] + i: v for i, v in enumerate(m.init)})
    for sd, g, code in zip(r.sides, r.gens, r.codes):
        out: list[str] = []
        say = out.append
        say(f"; {chip.name}: {spec.get('title', spec['top'])}, program {sd.k + 1} of 2")
        say("; Written by `python -m escrtl` from the chip's Verilog; do not edit.")
        if "origin" in spec:
            say(f"; Source: {spec['origin']} at {spec['commit'][:7]}, {spec['author']}, {spec['licence']}.")
        say(";")
        if sd.k == 0:
            for _, (b, p) in sorted(chip.inputs.items()):
                say(f"; {b}{p}: {', '.join(k for k, v in spec['pins'].items() if v == f'{b}{p}')}")
        if sd.outs:
            say("; " + ", ".join(f"{sd.bank}{p}" for p in sorted(sd.outs)) + ": outputs")
        for n, (kind, at) in g.home.items():
            if n in init and n not in pair.was:
                where = {"reg": f"r{at}", "flag": f"r{g.F} bit {at.bit_length() - 1}", "tape": f"tape {at}"}[kind]
                say(f"; {n}[{init and pair.chip.regs[n].w}]: {where}" + (f" ({', '.join(names[n])})" if n in names else ""))
        say("")
        say(f".equ CTX, {sd.k}")
        say(f".equ FIRST, {B.FIRST}              ; the tick of the first sample, for both programs")
        say(f".equ SYNC, {sync}              ; both have read what the other had before the step")
        say(f".equ DONE, {done}              ; both have left their new values on the tape")
        say(f".default PERIOD, {period}           ; ticks per clock of the chip")
        say(f".default OUT, {period - 1 - max(x.groups_here for x in r.gens)}              ; ticks from a sample to its outputs")
        say(".assert PERIOD % 4 == 0, a wait for a tick ends on a grid of four")
        say(f".assert PERIOD >= {period}, the longest step has to fit")
        say("")
        if sd.bank == "B":
            say(".bank  CTX")
        say(".entry CTX, start")
        say(".pair  CTX")
        say(".span  CTX")
        for p in sorted(sd.outs):
            say(f".own   {'B' if sd.bank == 'B' else ''}{p}, CTX")
        for x in spec.get("open_drain", ()):
            if sd.bank == "A" and int(x[1]) in sd.outs:
                say(f".od    {x[1]}")
        if sd.k == 0:
            B.say_tape(say, tape)
        say("")

        def ins(op, *a):
            say(f"    {op:<6} {', '.join(map(str, a))}".rstrip())
        say("start:")
        for x in start(pair, sd, g):
            ins(*x)
        B.say_code(say, [(op, () if op == "WAITT" else a, note) for op, a, note in code if op != "MARK"])
        texts.append("\n".join(out) + "\n")
    return texts[0], texts[1]


def compile_double(chip: Chip, form: Chip, names: dict, single: B.Plan, seconds: float, trials: int = 900, start: int = 1) -> B.Program:
    if chip.clock != "timer":
        raise Unsupported("two programs only for a chip that keeps its own time")
    s = Search(form, single, seconds, trials, start)
    _, _, r = s.run()
    if r.key[0]:
        raise Unsupported(f"{r.key[0]} words too many for two programs")
    texts = listing(chip, s.pair, r, names)
    return B.Program(chip, texts[0], r.key[2], r.gens[1].at, r.times[2], (), more=(texts[1],))
