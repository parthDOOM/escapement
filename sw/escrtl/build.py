"""The whole program: the loop that finds the clock edge, the step, the outputs, the listing, and
the search among many ways to write it (`Plan`) for the one that fits and has the shortest step.
"""

from __future__ import annotations

import random
import time
from collections import Counter
from dataclasses import dataclass
from dataclasses import replace as replace_plan

from . import ir
from .ir import E, replace
from .gen import KEEP, Facts, Gen, NoRoom, State, TooBig, atoms, atoms_deep, knots, parts
from .netlist import Chip, Unsupported, merged, packed, with_nets

BRANCHES = ("JZ", "JNZ", "JC", "JNC")
COMMIT = 2                      # ticks an instruction takes in a paired context
LOAD = 4                        # the instruction after an LDT commits four ticks later
LEAD = 12                       # ticks by which the helper reads its bank before the chip's own sample


@dataclass
class Program:
    chip: Chip
    text: str
    words: int
    tape: int
    step: int                   # ticks of the longest way from the edge's poll to the next poll
    hot: tuple[str, ...]
    more: tuple = ()            # the second source, of a chip in two programs

    def image(self):
        """What a host loads."""
        return image_of(self.text, *self.more)


def image_of(text: str, *more: str):
    """One program, or a pair that runs in step, as a host loads it."""
    from escasm import assemble, paged
    im = assemble(text)
    if not more:
        return im
    out = paged({0: im, 2: assemble(more[0])})
    out.symbols = dict(im.symbols)
    return out


# ---- clean-up --------------------------------------------------------------------------------

def tidy(code: list[tuple]) -> list[tuple]:
    """Jumps to jumps, jumps to the next line, code nobody reaches, equal endings."""
    while True:
        before = [c for c in code if c[0] != "note"]
        code = _dead(_turn(_thread(code)))
        if [c for c in code if c[0] != "note"] == before:
            return code


def _next_real(code, i):
    while i < len(code) and code[i][0] in ("label", "note"):
        i += 1
    return i


TURN = {"JZ": "JNZ", "JNZ": "JZ", "JC": "JNC", "JNC": "JC"}


def _turn(code):
    """JZ over; JMP far; over:  ->  JNZ far; over:"""
    out, i = [], 0
    while i < len(code):
        c = code[i]
        if c[0] in BRANCHES and i + 1 < len(code) and code[i + 1][0] == "JMP":
            j = i + 2
            while j < len(code) and code[j][0] in ("label", "note"):
                if code[j][0] == "label" and code[j][1][0] == c[1][0]:
                    out.append((TURN[c[0]], code[i + 1][1], ""))
                    i += 2
                    break
                j += 1
            else:
                out.append(c)
                i += 1
            continue
        out.append(c)
        i += 1
    return out


def _thread(code):
    at = {c[1][0]: i for i, c in enumerate(code) if c[0] == "label"}

    def final(lab, seen=()):
        i = _next_real(code, at[lab])
        if i < len(code) and code[i][0] == "JMP" and code[i][1][0] not in seen:
            return final(code[i][1][0], (*seen, lab))
        return lab
    out = []
    for i, c in enumerate(code):
        if c[0] == "JMP" or c[0] in BRANCHES:
            t = final(c[1][0])
            j = i + 1
            here = False
            while j < len(code) and code[j][0] in ("label", "note"):
                here |= code[j][0] == "label" and code[j][1][0] == t
                j += 1
            if here:                                    # to the next line
                continue
            c = (c[0], (t,), c[2])
        out.append(c)
    return out


def _dead(code):
    at = {c[1][0]: i for i, c in enumerate(code) if c[0] == "label"}
    seen, todo = set(), [0]
    while todo:
        i = todo.pop()
        while i < len(code) and i not in seen:
            seen.add(i)
            op, a, _ = code[i]
            if op == "JMP":
                i = at[a[0]]
                continue
            if op in BRANCHES:
                todo.append(at[a[0]])
            i += 1
    code = [c for i, c in enumerate(code) if i in seen]
    used = {"loop", "step", "again"} | {c[1][0] for c in code if c[0] == "JMP" or c[0] in BRANCHES}
    return [c for c in code if c[0] != "label" or c[1][0] in used]


def share(code: list[tuple], start: str, stop: str) -> list[tuple]:
    """The part from `start` on, with every ending that occurs twice kept once. The steps form a
    graph without loops, so two places are equal when their instruction and all that can follow
    are equal; the graph is numbered that way and written out again."""
    at = {c[1][0]: i for i, c in enumerate(code) if c[0] == "label"}
    cut = at[start]
    head, body = code[:cut + 1], code
    ids: dict[tuple, int] = {}
    node: list[tuple] = []                       # id -> (op, args, note, next id, target id)
    memo: dict[int, int] = {}
    notes: dict[int, list[str]] = {}

    def intern(op, a, note, nxt, tgt):
        k = (op, a, nxt, tgt)
        if k not in ids:
            ids[k] = len(node)
            node.append((op, a, note, nxt, tgt))
        return ids[k]
    STOP = intern("JMP", (stop,), "", None, None)

    def number(i0: int) -> int:
        todo = [i0]
        while todo:
            i = todo[-1]
            if i in memo:
                todo.pop()
                continue
            op, a, note = body[i]
            if op == "JMP":
                j = at[a[0]]
                need = [] if a[0] == stop else [j]
            elif op in BRANCHES:
                need = [i + 1] + ([] if a[0] == stop else [at[a[0]]])
            else:
                need = [i + 1]
            miss = [j for j in need if j not in memo]
            if miss:
                todo += miss
                continue
            todo.pop()
            if op == "JMP":
                memo[i] = STOP if a[0] == stop else memo[at[a[0]]]
            elif op in ("label", "note"):
                memo[i] = memo[i + 1]
                if op == "note":
                    notes.setdefault(memo[i], [])
                    if note not in notes[memo[i]]:
                        notes[memo[i]].insert(0, note)
            elif op in BRANCHES:
                t = STOP if a[0] == stop else memo[at[a[0]]]
                memo[i] = memo[i + 1] if t == memo[i + 1] else intern(op, (), note, memo[i + 1], t)
            else:
                memo[i] = intern(op, a, note, memo[i + 1], None)
        return memo[i0]

    first = number(cut + 1)
    out, done, todo = list(head), set(), [first]
    while todo:
        n = todo.pop()
        if n in done:
            continue
        while n is not None:
            if n in done:
                out.append(("JMP", (f"N{n}",), ""))
                break
            done.add(n)
            op, a, note, nxt, tgt = node[n]
            out.append(("label", (f"N{n}",), ""))
            for x in notes.get(n, ())[:2]:
                out.append(("note", (), x))
            if tgt is not None:
                # go on with the side that nobody has written yet
                if nxt in done and tgt not in done:
                    op, nxt, tgt = TURN[op], tgt, nxt
                out.append((op, (f"N{tgt}",), note))
                todo.append(tgt)
            else:
                out.append((op, a, note))
            n = nxt
    return out


def longest(code: list[tuple], start: str | int, stop: set[str]) -> int:
    """Ticks of the longest path from label `start`, or from a place in the code, to any label of
    `stop` or any wait named there (no loops between)."""
    at = {c[1][0]: i for i, c in enumerate(code) if c[0] == "label"}
    memo: dict[int, int] = {}

    def go(i: int) -> int:
        path = []
        total = None
        while True:
            if i in memo:
                total = memo[i]
                break
            op, a, _ = code[i]
            if op in ("label", "WAITT", "MARK") and a and a[0] in stop:
                total = 0
                break
            if op == "JMP":
                path.append((i, COMMIT))
                i = at[a[0]]
                continue
            if op in BRANCHES:
                total = COMMIT + max(go(at[a[0]]), go(i + 1))
                memo[i] = total
                break
            path.append((i, 0 if op in ("label", "note", "MARK") else LOAD if op == "LDT" else COMMIT))
            i += 1
        for j, c in reversed(path):
            total += c
            memo[j] = total
        return total
    import sys
    lim = sys.getrecursionlimit()
    sys.setrecursionlimit(10000)
    try:
        return go(at[start] if isinstance(start, str) else start)
    finally:
        sys.setrecursionlimit(lim)


# ---- one program for one choice of registers ---------------------------------------------------

@dataclass
class Frame:
    """Which bank the program's own context works on, and what the helper has to carry."""
    main: str
    other_in: bool
    here: dict[int, tuple[E, E]]                # pin -> value, enable of the outputs on the main bank
    there: dict[int, tuple[E, E]]               # and on the other one

    @property
    def helper(self) -> bool:
        return self.other_in or bool(self.there)


def frame(chip: Chip) -> Frame:
    inb = {b for b, _ in chip.inputs.values()}
    outb = {b for b, _, _, _ in chip.outputs}
    if chip.clk_pin is not None:
        main = chip.inputs[chip.clk_pin][0]
    elif len(inb) == 1:
        main = next(iter(inb))
    elif not inb:
        main = "A" if "A" in outb else "B"
    else:                                        # the bank with more to read, or with something to drive
        n = Counter(b for b, _ in chip.inputs.values())
        main = "A" if n["A"] >= n["B"] or outb == {"A"} else "B"
    od = {int(x[1]) for x in chip.spec.get("open_drain", ())}
    word: dict[str, dict] = {"A": {}, "B": {}}
    for b, p, v, oe in chip.outputs:
        if b == "A" and p in od:                 # low is driven, high is released
            v, oe = ir.bitop("or", v, ir.not_(oe)), ir.ONE
        if ir.is_const(oe, 0):
            raise Unsupported(f"an output that never drives: {b}{p}")
        if b == "B" and oe.op != "const":
            v = ir.bitop("or", v, ir.not_(oe))   # bank B has no enable: a released pin is high
            oe = ir.ONE
        word[b][p] = (v, oe)
    return Frame(main, len(inb) > 1, word[main], word["B" if main == "A" else "A"])


def gather(outs: dict[int, tuple[E, E]]) -> tuple[E, list[tuple[E | None, int]]]:
    """The levels as one word, and the pins by enable: (None, pins) always drive."""
    value = ir.cat(*[outs[p][0] if p in outs else ir.ZERO for p in range(max(outs) + 1)])
    by: dict = {}
    for p, (_, oe) in outs.items():
        k = None if oe.op == "const" else oe
        by[k] = by.get(k, 0) | 1 << p
    return value, sorted(by.items(), key=lambda kv: kv[0] is not None)


@dataclass(frozen=True)
class Plan:
    """What is decided before any code: the registers kept in the machine's, the one-bit ones that
    share F, and which parts of the logic are worked out first (wires) or looked up (tables)."""
    hot: tuple = ()
    flags: tuple = ()
    apart: bool = False
    wires: tuple = ()                            # expressions computed once, before what uses them
    tables: tuple = ()                           # expressions of a few bits, read from the tape
    chip: int = 0                                # which form of the chip: as it is, or with bits packed
    nets: tuple = ()                             # cells of the netlist whose output is worked out once
    flat: frozenset = frozenset()                # updates worked out field by field, not decided as a whole


class _Wires:
    """Puts names in place of the plan's expressions."""

    def __init__(self, g: Gen, plan: Plan):
        self.g, self.plan = g, plan
        self.map: dict[E, E] = {}
        for e in plan.tables:
            bits = sorted(ir.support(e))
            vals = []
            for v in range(1 << len(bits)):
                regs, pins = Counter(), 0
                for i, (n, b) in enumerate(bits):
                    if v >> i & 1:
                        if n[0] == "#":
                            pins |= 1 << int(n[1:])
                        else:
                            regs[n] |= 1 << b
                vals.append(ir.evaluate(e, regs, pins))
            width = lambda n: g.width[n] if n in g.width else g.chip.defs[n].w      # noqa: E731
            index = ir.cat(*[ir.pin(int(n[1:])) if n[0] == "#" else ir.slice_(ir.var(n, width(n)), b, 1) for n, b in bits])
            self.map[e] = ir.mem(g.lookup(tuple(vals)), index, e.w)

        self.defs = {n: replace(e, self.map) for n, e in g.chip.defs.items()}
        done: dict[E, E] = {}
        for i, w in enumerate(sorted(plan.wires, key=lambda e: len(parts([e])))):      # the smaller ones first: others can contain them
            self.defs[f"~w{i}"] = _inner(replace(w, self.map), done)
            done[replace(w, self.map)] = ir.var(f"~w{i}", w.w)
        self.done = done
        self.defs = {n: e if n[1] == "w" else replace(e, done) for n, e in self.defs.items()}

    def stage(self, pend: dict[str, E], st: State, after: list[E]) -> tuple[dict[str, E], list[E], State]:
        """Works out the wires that these updates use, and gives the updates in terms of them."""
        g = self.g
        put = lambda e: replace(replace(e, self.map), self.done)      # noqa: E731
        pend, after = {t: put(e) for t, e in pend.items()}, [put(e) for e in after]
        order: list[str] = []

        def visit(e: E):
            for n in sorted(x for x in ir.reads(e) if x[0] == "~" and x not in order):
                visit(self.defs[n])
                if n not in order:
                    order.append(n)
        for e in [*pend.values(), *after]:
            visit(e)
        now: dict[E, E] = {}
        for old in order:
            w = self.defs[old].w
            n = f"~n{len(g.wires)}"
            g.wires.append(n)
            g.width[n] = w
            free = next((1 << b for b in range(8, 16) if 1 << b not in {at for k, at in g.home.values() if k == "flag"}), None)
            if w == 1 and free:
                g.home[n] = ("flag", free)
            else:
                g.home[n] = ("tape", g.at)
                g.at += 1
            st = g.stage({n: replace(self.defs[old], now)}, st)
            st.written -= {n}
            for t in [t for t, x in st.new.items() if x == n]:
                del st.new[t]
                st.cache[t] = ir.var(n, w)
            now[ir.var(old, w)] = ir.var(n, w)
        return {t: replace(e, now) for t, e in pend.items()}, [replace(e, now) for e in after], st


def _inner(e: E, done: dict[E, E]) -> E:
    """e with the earlier wires put in, but not e itself."""
    if e in done:
        return done[e]
    return ir.rebuild(e, lambda x: replace(x, done))


def _generate(chip: Chip, plan: Plan, cap: int = 20000, end: float = float("inf"), careful: bool = False):
    fr = frame(chip)
    g = Gen(chip, plan.hot, plan.flags, plan.apart)
    g.bank, g.frame, g.cap, g.end, g.careful = fr.main, fr, cap, end, careful
    wires = _Wires(g, plan)
    g.flat = plan.flat
    P = g.P
    if fr.other_in:
        g.in_at = g.at
        g.at += 1
    value, groups = gather(fr.here) if fr.here else (None, [])
    if fr.there:
        far, far_groups = gather(fr.there)
        g.out_at = g.at
        g.at += 1
        oes = [oe for oe, _ in far_groups if oe is not None]
        g.far_groups = [(None if oe is None else 8 + oes.index(oe), pins) for oe, pins in far_groups]
        if oes:
            far = ir.cat(ir.zext(far, 8), *oes)

    def both(t):                                # the other bank's pins, which the helper keeps on the tape
        if fr.other_in:
            g.op("LDT", t, g.F, g.in_at)
            g.op("ADD", P, t)
    t0 = g.temps[0]
    # ---- the wait for an edge
    if chip.clock == "pin":
        b = g.pinbit(chip.clk_pin)
        g.place("loop")
        g.op("GETP", P)
        g.op("TSTI", P, b)
        g.op("JNZ" if chip.clk_rise else "JZ", "loop")
        g.place("edge")
        g.op("GETP", P)
        g.op("TSTI", P, b)
        g.op("JZ" if chip.clk_rise else "JNZ", "edge")
        g.place("step")
        both(t0)
    elif chip.clock == "pins":
        own = sum(g.pinbit(i) for i in chip.inputs)
        g.place("again")
        if fr.here and fr.main == "A":           # its own outputs are on this bank, and no reason for a step
            g.op("MOVI", g.temps[1], own)
        g.place("loop")
        g.op("GETP", P)
        both(t0)
        if fr.here and fr.main == "A":
            g.op("AND", P, g.temps[1])
        g.op("CMP", P, g.Q)
        g.op("JZ", "loop")
        g.place("step")
    else:
        g.place("loop")
        g.op("WAITT")
        if chip.inputs:
            g.op("GETP", P)
        g.place("step")
        both(t0)
    st = State(Facts(), {}, {})
    if chip.clock == "pin":
        st.facts = st.facts.learn(ir.pin(chip.clk_pin), chip.clk_rise)
    was = set(chip.prev.values())
    pend = {n: r.next for n, r in chip.regs.items() if n not in was}
    for m in chip.mems.values():
        if not ir.is_const(m.wen, 0):
            w = m.waddr.w + m.w
            pend["@" + m.name] = ir.mux(m.wen, ir.var(KEEP, w), ir.cat(m.waddr, m.wdata))
    outs = [x for x in (value, far if fr.there else None) if x is not None]
    pend, _, st = wires.stage(pend, st, [])
    st = g.stage(pend, st, parts(outs))

    # ---- the outputs, from the new values
    gone = st.written
    cache = {r: e for r, e in st.cache.items() if not ir.reads(e) & gone}
    cache.update({r: ir.var(n, chip.regs[n].w) for r, n in st.new.items()})
    st = State(st.facts.without(gone), cache, {})
    pend, enables, st = wires.stage({k: e for k, e in (("=reg", value), ("=tape", far if fr.there else None)) if e is not None}, st,
                                    [oe for oe, _ in groups if oe is not None])
    value, far = pend.get("=reg"), pend.get("=tape")
    st.written = frozenset()
    groups = [(None if oe is None else enables.pop(0), pins) for oe, pins in groups]
    if fr.there:
        st = g.stage({"=tape": far}, st, parts([value]) if value is not None else ())
    if value is not None:
        g.stage({"=reg": value}, st)
        o = g.temps[-1]
        if chip.clock == "timer":
            g.op("ADDT", "OUT")
        else:
            t = g.temps[0]
            g.op("RDTIME", t)
            g.op("SETT", t)
            g.op("ADDT", "LAT")
        if len(groups) == 2 and groups[0][0] is None:       # some always drive, the others together
            groups = [(groups[1][0], groups[1][1], groups[0][1])]
        else:
            groups = [(oe, pins, 0) for oe, pins in groups]
        for i, (oe, pins, always) in enumerate(groups):
            if i:
                g.op("ADDT", 1)
            if oe is None:
                g.op("EMITR", pins, o, pins)
                continue
            off, done = g.label(), g.label()
            s = State(Facts(), {o: ir.var("=held", 8)}, {}, held=frozenset({o}))
            g.test(oe, s, None, off)
            g.op("EMITR", pins | always, o, pins | always)
            g.op("JMP", done)
            g.place(off)
            g.op("EMITR", pins | always, o, always)
            g.place(done)
        if chip.clock == "timer":
            g.op("ADDT", f"PERIOD - OUT - {len(groups) - 1}" if len(groups) > 1 else "PERIOD - OUT")
    elif chip.clock == "timer":
        g.op("ADDT", "PERIOD")
    if chip.prev or chip.clock == "pins":
        g.op("MOV", g.Q, P)
    g.op("JMP", "again" if chip.clock == "pins" else "loop")
    if g.at > 256:
        raise NoRoom("more than 256 words of tape")
    g.groups_here = len(groups)
    stop = "again" if chip.clock == "pins" else "loop"
    code = tidy(g.code)
    return g, tidy(share(code, "step", stop))


SEARCH = 8                      # registers tried in machine registers


def compile_chip(chip: Chip, ctx: int = 0, helper: int = 1, seconds: float = 120, two: bool | None = None, trials: int = 500, start: int = 1) -> Program:
    """The best program the search finds: of those that fit, the one with the shortest longest step.
    With `two` it is a pair of programs that share the work; without a choice, only when one is too long.
    `trials` is how many programs to try, from the starting point `start`; `seconds` ends the search of a design that is far
    too big."""
    import sys
    import threading
    out: list = []

    def work():
        try:
            out.append(_search(chip, ctx, helper, seconds, trials, two, start))
        except BaseException as e:      # noqa: BLE001  (handed on below)
            out.append(e)
    was = sys.getrecursionlimit(), threading.stack_size(192 << 20)      # deep designs, deep recursion
    sys.setrecursionlimit(100000)
    try:
        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join()
    finally:
        sys.setrecursionlimit(was[0])
        threading.stack_size(was[1])
    if isinstance(out[0], BaseException):
        raise out[0]
    return out[0]


def _from(data: dict, spec: dict, name: str, seconds: float, two: bool | None, trials: int, start: int):
    from .netlist import read_chip
    try:
        p = compile_chip(read_chip(data, spec, name), seconds=seconds, two=two, trials=trials, start=start)
    except Unsupported as e:
        return None, str(e)
    return p.image().symbols["PERIOD"], (p.text, p.words, p.tape, p.step, p.hot, p.more)


def fastest(chip: Chip, starts: int, jobs: int, seconds: float = 120, two: bool | None = None, trials: int = 500) -> Program:
    """The fastest program from several starting points of the search, each on a core of its own. How good a program one
    start finds is partly luck, for two programs above all."""
    from concurrent.futures import ProcessPoolExecutor
    data, spec, _ = chip.source
    with ProcessPoolExecutor(min(jobs, starts)) as pool:
        got = [f.result() for f in [pool.submit(_from, data, spec, chip.name, seconds, two, trials, k) for k in range(1, starts + 1)]]
    fit = [g for g in got if g[0] is not None]
    if not fit:
        raise Unsupported(got[0][1])
    return Program(chip, *min(fit, key=lambda g: (g[0], g[1][1]))[1])


class _Trial:
    """Plans tried so far, and the best of them."""

    def __init__(self, chip: Chip, seconds: float):
        self.chip, self.fr = chip, frame(chip)
        self.made: dict = {}
        self.end = time.monotonic() + seconds
        self.seen: dict[Plan, tuple | None] = {}
        self.best = None
        self.refused: Counter = Counter()

    def form(self, plan: Plan) -> tuple[Chip, dict]:
        """The chip as this plan has it: with nets kept, equal registers merged, bits packed."""
        k = (plan.nets, plan.chip)
        if k not in self.made:
            if plan.chip:
                c = self.form(replace_plan(plan, chip=0))[0]
                use, _, _ = _use(c)
                top = sorted((n for n, r in c.regs.items() if r.w == 1 and n not in c.prev.values()), key=lambda n: -use[n])[:8]
                self.made[k] = packed(c, () if plan.chip == 1 else top)
            else:
                self.made[k] = (merged(with_nets(self.chip, plan.nets) if plan.nets else self.chip), {})
        return self.made[k]

    def late(self) -> bool:
        return time.monotonic() > self.end

    def __call__(self, plan: Plan):
        """(over 512 words, longest step, words) or None. Code far longer than the best is given up."""
        if plan in self.seen:
            return self.seen[plan]
        key = None
        if self.late():
            return None
        try:
            chip = self.form(plan)[0]
        except (Unsupported, ValueError):
            return None
        known = {*chip.regs, *chip.defs}
        if any(n[0] not in "#@" and n not in known for e in (*plan.wires, *plan.tables) for n in ir.reads(e)) or any(
                n not in chip.regs for n in (*plan.hot, *plan.flags)):
            self.seen[plan] = None               # made for another form of the chip
            return None
        cap = 12000 if self.best is None else max(1200, 3 * self.best[0][2])
        try:
            try:
                g, code = _generate(chip, plan, cap, self.end)
            except TooBig:
                raise
            except NoRoom:
                g, code = _generate(chip, plan, cap, self.end, careful=True)
            step = longest(code, "step", {"loop", "again"})
            help_ = _helper(chip, g) if self.fr.helper else []
            words = sum(c[0] not in ("label", "note") for c in code) + len(_start(chip, g)) + sum(x[0] != "label" for x in help_)
            ranked = words + sum(x[0] == "label" for x in help_)     # a label or a few too many, as when the stored programs were found
            key = (max(0, ranked - 512), step, ranked)
            if self.best is None or key < self.best[0]:
                self.best = (key, plan, g, code, step, words)
        except (NoRoom, ValueError) as e:
            self.refused[str(e)] += 1
        self.seen[plan] = key
        return key


def _tables(chip: Chip, es: list[E]) -> tuple:
    """The largest functions of at most six bits that take more than a few tests."""
    out: dict[E, None] = {}
    room = 160 - len(chip.regs) - sum(m.size for m in chip.mems.values())
    todo, seen = list(es), set()
    while todo:
        e = todo.pop()
        if e in seen or e.op in ("const", "var", "pin"):
            continue
        seen.add(e)
        if e.w <= 32:
            s = ir.support(e, 6)
            if s is not None and len(set(atoms_deep(e))) > (4 if e.w > 1 else 7) and room >= 1 << len(s):
                if e not in out:
                    room -= 1 << len(s)
                out[e] = None
                continue
        todo += ir.kids(e)
    return tuple(out)


def _nodes(es) -> list[E]:
    """Parts worth working out once: what is used twice or feeds arithmetic, and hangs on two tests or more."""
    uses: Counter = Counter()
    under: set = set()
    for e in parts(es):
        for x in ir.kids(e):
            uses[x] += 1
            if e.op in ("add", "sub", "mul", "div", "mod", "eq", "lt", "xor", "mem", "cat", "and", "or"):
                under.add(x)
    size = {e: len(atoms(e)) for e in uses if e.op not in ("const", "var", "pin", "slice") and e.w <= 32}
    return sorted((e for e, n in size.items() if n >= 2 and (uses[e] > 1 or e in under)), key=lambda e: (-size[e] * min(uses[e], 4), e.h))


def _need(e: E, memo: dict) -> int:
    """Machine registers it takes to work out e, at least."""
    if e not in memo:
        if e.op in ("const", "var", "pin"):
            memo[e] = 1
        else:
            k = sorted((_need(x, memo) for x in ir.kids(e)), reverse=True)
            if e.op in ("mux", "cat", "and", "or", "not") and (e.op in ("mux", "cat") or e.w == 1):
                memo[e] = max([k[0], *[1 + x for x in k[1:2] if e.op == "cat"]])
            elif e.op in ("mul", "div", "mod"):
                memo[e] = max(3, k[0], k[1] + 1 if len(k) > 1 else 0) + 0
            elif e.op == "xor" and e.w == 1:
                memo[e] = 1 + k[0]
            else:
                memo[e] = max([k[0], *[x + 1 for x in k[1:]]]) if len(k) > 1 else k[0]
    return memo[e]


def _deep(es: list[E], room: int) -> tuple:
    """Operands to work out first, so that what is left can be done in `room` registers."""
    out: list[E] = []
    while len(out) < 12:
        done = {e: ir.var(f"~{i}", e.w) for i, e in enumerate(out)}
        memo: dict = {}
        worst = None
        for e in parts([replace(x, done) for x in es]):
            if _need(e, memo) > room and all(_need(x, memo) <= room for x in ir.kids(e)):
                worst = e
                break
        if worst is None:
            break
        k = max((x for x in ir.kids(worst) if x.op not in ("const", "var", "pin")), key=lambda x: (_need(x, memo), x.h), default=None)
        if k is None:
            break
        back = {v: e for e, v in done.items()}
        for _ in range(len(out) + 1):
            k = replace(k, back)
        if k in out:
            break
        out.append(k)
    return tuple(e for e in out if e.w <= 32)


def _use(chip: Chip) -> tuple[Counter, list[E], list[E]]:
    """How often each register is read, and the expressions of the two stages."""
    was = set(chip.prev.values())
    use: Counter = Counter()
    for r in chip.regs.values():
        use.update(ir.reads(r.next))
        for a in atoms(r.next):
            use.update(ir.reads(a))
    fr = frame(chip)
    outs = [e for o in (fr.here, fr.there) if o for e in (gather(o)[0], *[oe for oe, _ in gather(o)[1] if oe is not None])]
    for e in outs:
        use.update(ir.reads(e))
    nexts = [r.next for n, r in chip.regs.items() if n not in was] + [e for m in chip.mems.values() for e in (m.wen, m.waddr, m.wdata)]
    return use, nexts, outs


def _search(chip: Chip, ctx: int, helper: int, seconds: float, trials: int = 1500, two: bool | None = None, start: int = 1) -> Program:
    """Tries plans. It starts from a number of plain ones and goes on from the best few, taking any
    single change that makes the program shorter as long as it does not fit, and faster once it
    does. The number of trials is fixed, so that the result does not depend on the computer; the
    time is a limit for designs that are far too big."""
    was = set(chip.prev.values())
    trial = _Trial(chip, seconds / 2 if two is not False and chip.clock == "timer" else seconds)
    room = 1 if chip.clock == "pins" or chip.prev else 2
    dice = random.Random(start)

    def flats(c: Chip) -> frozenset:
        """Updates whose fields decide different things."""
        fr = frame(c)
        words = {"=reg": gather(fr.here)[0] if fr.here else None, "=tape": gather(fr.there)[0] if fr.there else None}
        words.update({n: r.next for n, r in c.regs.items()})
        return frozenset(t for t, e in words.items() if e is not None and e.w > 1 and knots(e) > 2)

    def plans(nets: tuple, forms=(0, 1, 2), aparts=(False, True), all_flat=False):
        """The plain plans for a choice of nets."""
        for form in forms:
            p = Plan(chip=form, nets=nets)
            try:
                c, names = trial.form(p)
            except (Unsupported, ValueError):
                return
            if trial.late():
                return
            if form and not names or form == 2 and names == trial.form(replace_plan(p, chip=1))[1]:
                continue
            use, nexts, outs = _use(c)
            one = tuple(sorted((n for n, r in c.regs.items() if r.w == 1 and n not in was), key=lambda n: -use[n])[:8])
            tables = _tables(c, outs + nexts + list(c.defs.values()))
            for apart in aparts:
                for t in {(), tables}:
                    for f in dict.fromkeys((frozenset(), flats(c), *([frozenset([*c.regs, "=reg", "=tape"])] if all_flat else []))):
                        yield replace_plan(p, flags=one, apart=apart, tables=t, flat=f)

    def moves(p: Plan):
        """Every plan one change away."""
        c = trial.form(p)[0]
        use, nexts, outs = _use(c)
        for n in p.nets:
            yield replace_plan(p, nets=tuple(x for x in p.nets if x != n))
        for n in chip.nets[:32]:
            if n not in p.nets:
                yield replace_plan(p, nets=(*p.nets, n))
        many = sorted((n for n, r in c.regs.items() if r.w > 1 and len(atoms(r.next)) > 1), key=lambda n: -len(atoms(c.regs[n].next)))[:16]
        for t in [*many, "=reg", "=tape"]:
            yield replace_plan(p, flat=p.flat ^ {t})
        for w in p.wires:
            yield replace_plan(p, wires=tuple(x for x in p.wires if x is not w))
        for w in _nodes(outs + nexts + list(c.defs.values()))[:20]:
            if w not in p.wires:
                yield replace_plan(p, wires=(*p.wires, w))
        for t in p.tables:
            yield replace_plan(p, tables=tuple(x for x in p.tables if x is not t))
        if not p.tables:
            yield replace_plan(p, tables=_tables(c, outs + nexts + list(c.defs.values())))
        yield replace_plan(p, apart=not p.apart)
        wide = sorted((n for n in c.regs if n not in was and n not in p.flags), key=lambda n: -use[n])[:SEARCH]
        for h in p.hot:
            yield replace_plan(p, hot=tuple(x for x in p.hot if x != h))
        for n in wide:
            if n not in p.hot:
                if len(p.hot) < room:
                    yield replace_plan(p, hot=(*p.hot, n))
                for h in p.hot:
                    yield replace_plan(p, hot=tuple(n if x == h else x for x in p.hot))
        others = sorted((n for n, r in c.regs.items() if r.w == 1 and n not in was and n not in p.flags and n not in p.hot), key=lambda n: -use[n])[:6]
        for n in others:
            for f in sorted(p.flags, key=lambda x: use[x])[:3]:
                yield replace_plan(p, flags=tuple(n if x == f else x for x in p.flags))

    # every shared net kept and every register worked out alone: not good code, but its size goes with
    # that of the design, and it tells the other plans when to stop
    first = list(plans(tuple(chip.nets), (0,), (True,), True))[-2:] if chip.source else []
    for p in [*first, *plans(())]:
        trial(p)
    for k in sorted({min(k, len(chip.nets)) for k in (1, 2, 4, 8, 16, 32, 999)} - {0}) if chip.source else ():
        for p in plans(tuple(chip.nets[:k]), aparts=(True,), all_flat=True):
            trial(p)
    if trial.best is None:
        for p in list(plans(())):
            c = trial.form(p)[0]
            _, nexts, outs = _use(c)
            for k in (4, 3, 2):
                trial(replace_plan(p, wires=_deep(outs + nexts, k)))
    starts = sorted((k, i, p) for i, (p, k) in enumerate(trial.seen.items()) if k is not None)
    picked: list[Plan] = []
    for _, _, p in starts:                       # the best few that differ in more than a detail
        if all((p.nets, p.chip) != (q.nets, q.chip) for q in picked):
            picked.append(p)
        if len(picked) == 4:
            break
    def descend(p: Plan, stop: int) -> Plan:
        now, better = trial(p), True
        while better and len(trial.seen) < stop and not trial.late():
            better = False
            steps = list(moves(p))
            dice.shuffle(steps)
            for q in steps:
                k = trial(q)
                if k is not None and (now is None or k < now):
                    p, now, better = q, k, True
                    break
                if len(trial.seen) >= stop:
                    break
        return p
    for i, p in enumerate(picked):
        descend(p, len(trial.seen) + (trials * 2 // 3 - len(trial.seen)) // (len(picked) - i))
    # from the best a few changes away, and down again
    idle = 0
    while picked and len(trial.seen) < trials and not trial.late() and idle < 12:
        p, was_seen, was_best = trial.best[1], len(trial.seen), trial.best[0]
        for _ in range(dice.choice((2, 2, 3, 4))):
            steps = list(moves(p))
            q = dice.choice(steps)
            if trial(q) is not None:
                p = q
        descend(p, min(trials, len(trial.seen) + trials // 8))
        idle = idle + 1 if len(trial.seen) == was_seen or trial.best[0] == was_best else 0
    if trial.best is None:
        raise Unsupported(f"no program found{' in the time given' if trial.late() else ''}: {', '.join(trial.refused)}")
    _, plan, g, code, step, words = trial.best
    if two or two is None and words > 512 and chip.clock == "timer" and words < 1800:
        from .double import compile_double
        c, names = trial.form(plan)
        return compile_double(chip, c, names, plan, seconds / 2, trials * 3 // 5, start)
    if words > 512:
        raise Unsupported(f"{words} words at best{' in the time given' if trial.late() else ''}, and a program has 512")
    c, names = trial.form(plan)
    p = _listing(c, g, code, step, words, plan.hot, ctx, helper, names)
    p.chip = chip
    return p


FIRST = 64                      # the tick of the first sample, when two contexts have to agree on it


def together(reg: str, ctx: str, ahead: int = 0) -> list[tuple]:
    """Sets the deadline of a context to that tick (or some before it). The first instruction of
    context k commits 3 + k ticks after a start, so the two get the same tick from their own clocks."""
    return [("RDTIME", reg), ("SETT", reg), ("ADDT", f"FIRST - 3 - {ctx}" + (f" - {ahead}" if ahead else ""))]


def _start(chip: Chip, g: Gen) -> list[tuple]:
    """What the program does before its loop: registers as they are at power-on."""
    fr = g.frame
    init = {n: r.init for n, r in chip.regs.items()}
    out = together(f"r{g.P}", "CTX") if chip.clock == "timer" and fr.helper else []
    out.append(("MOVI", f"r{g.F}", sum(at for n, (kind, at) in g.home.items() if kind == "flag" and init.get(n))))
    for n, (kind, at) in g.home.items():
        if kind == "reg":
            out.append(("MOVI", f"r{at}", init[n] & 0xFFFF))
            if init[n] >> 16:
                out.append(("MOVHI", f"r{at}", init[n] >> 16))
    if chip.clock == "pins":
        out.append(("GETP", f"r{g.P}"))
        if fr.other_in:
            out += [("LDT", "r5", f"r{g.F}", g.in_at), ("ADD", f"r{g.P}", "r5")]
        if fr.here and fr.main == "A":
            out += [("MOVI", "r5", sum(g.pinbit(i) for i in chip.inputs)), ("AND", f"r{g.P}", "r5")]
        out += [("MOV", f"r{g.Q}", f"r{g.P}"), ("JMP", "step")]
    elif chip.prev:
        out.append(("MOVI", f"r{g.Q}", 0))
    if chip.clock == "timer":
        if not fr.helper:
            out += [("RDTIME", f"r{g.P}"), ("SETT", f"r{g.P}"), ("ADDT", 16)]
        if not chip.inputs:
            out.append(("MOVI", f"r{g.P}", 0))
    return out


def _ahead(g: Gen) -> int:
    """Ticks from the helper's look at the outputs' word to the tick at which they are on the pins:
    the wait ends up to 4 late, the load takes 4, then two for each instruction to the last event."""
    return 10 + 2 * sum(1 if bit is None else 4 for bit, _ in g.far_groups) + 2 * (len(g.far_groups) - 1)


def _helper(chip: Chip, g: Gen) -> list[tuple]:
    """The second context: it reads the other bank for the first one, and drives it. On the chip's
    own time it does both at a fixed tick of every step; else it goes round as fast as it can."""
    fr = g.frame
    timed = chip.clock == "timer"
    out = together("r2", "HLP", LEAD if fr.other_in else 0) if timed else []
    out.append(("MOVI", "r1", 0))
    fetch = [("GETP", "r0"), ("SHL", "r0", 8), ("STT", "r0", "r1", "IB")] if fr.other_in else []
    if not timed and fr.other_in:
        out += fetch                             # before the first look of the other context
    if not timed:
        out += [("RDTIME", "r2"), ("SETT", "r2")]
    n = 0
    drive: list[tuple] = []
    for i, (bit, pins) in enumerate(g.far_groups if fr.there else ()):
        if i:
            drive.append(("ADDT", 1))
            n += 1
        if bit is None:
            drive.append(("EMITR", f"0x{pins:02X}", "r0", f"0x{pins:02X}"))
        else:
            drive += [("TSTI", "r0", hex(1 << bit)), ("JZ", f"h_off{i}"), ("EMITR", f"0x{pins:02X}", "r0", f"0x{pins:02X}"),
                      ("JMP", f"h_on{i}"), ("label", f"h_off{i}"), ("EMITR", f"0x{pins:02X}", "r0", 0), *([("NOP",)] if not timed else []), ("label", f"h_on{i}")]
    if timed:
        out.append(("label", "h_loop"))
        gone = 0
        if fr.other_in:
            out += [("WAITT",), *fetch]
            gone = -LEAD
        if fr.there:
            wait = _ahead(g)
            out += [("ADDT", f"OUT - {wait + gone}" if wait + gone >= 0 else f"OUT + {-wait - gone}"), ("WAITT",),
                    ("LDT", "r0", "r1", "OB"), ("ADDT", wait), *drive,
                    ("ADDT", f"PERIOD - OUT - {n - gone}" if n - gone >= 0 else f"PERIOD - OUT + {gone - n}")]
        else:
            out.append(("ADDT", "PERIOD"))
    else:
        # a round takes the same time whichever way its branches go, and the deadline moves by just that:
        # with more the queue would fill up with levels for later
        n_drive = sum(1 if bit is None else 4 for bit, _ in (g.far_groups if fr.there else ())) + n
        round_ = 2 * (n_drive + 1 + (3 if fr.other_in else 0)) + (6 if fr.there else 0)
        g.round, g.drive = round_, n_drive
        if fr.there:
            out.append(("ADDT", 4))              # a level is on the pin 2 * n_drive + 7 ticks after it was loaded
        out.append(("label", "h_loop"))
        out += fetch
        if fr.there:
            out += [("LDT", "r0", "r1", "OB"), ("ADDT", round_ - n), *drive]
    out.append(("JMP", "h_loop"))
    return out


def _listing(chip, g, code, step, words, hot, ctx, helper, names) -> Program:
    spec, fr = chip.spec, g.frame
    F = g.F
    out: list[str] = []
    say = out.append
    say(f"; {chip.name}: {spec.get('title', spec['top'])}")
    say("; Written by `python -m escrtl` from the chip's Verilog; do not edit.")
    if "origin" in spec:
        say(f"; Source: {spec['origin']} at {spec['commit'][:7]}, {spec['author']}, {spec['licence']}.")
    say(";")
    for _, (b, p) in sorted(chip.inputs.items()):
        names = [k for k, v in spec["pins"].items() if v == f"{b}{p}"]
        say(f"; {b}{p}: {', '.join(names)}")
    say("; " + ", ".join(f"{b}{p}" for b, p, _, _ in chip.outputs) + ": outputs")
    say(";")
    for n, (kind, at) in g.home.items():
        if n not in chip.regs:
            say(f"; {n}: tape {at}")
            continue
        w = chip.regs[n].w
        where = {"reg": f"r{at}", "flag": f"r{F} bit {at.bit_length() - 1 if kind == 'flag' else 0}",
                 "tape": f"tape {at}", "was": f"r{getattr(g, 'Q', 0)}, the pins at the last step"}[kind]
        say(f"; {n}[{w}]: {where}" + (f" ({', '.join(names[n])})" if n in names else ""))
    say("")
    help_ = _helper(chip, g) if fr.helper else []
    say(f".equ CTX, {ctx}")
    if fr.helper:
        say(f".equ HLP, {helper}")
    say(f".equ STEP, {step}               ; ticks of the longest step, with the jump back to the poll")
    if chip.clock == "timer":
        period = -(-(step + 8) // 4) * 4
        if fr.there:                             # the helper takes the word some ticks before it is on the pins,
            period += _ahead(g) + (LEAD if fr.other_in else 0)      # and reads the pins 12 ticks before the next sample
        period = -(-period // 4) * 4
        if fr.helper:
            n = 2 * sum(x[0] != "label" for x in help_) + 24
            period = max(period, -(-n // 4) * 4)
            say(f".equ FIRST, {FIRST}              ; the tick of the first sample, for both contexts")
        say(f".default PERIOD, {period}           ; ticks per clock of the chip")
        n = max(g.groups_here, len(getattr(g, "far_groups", ())))
        say(f".default OUT, {period - 1 - n - (LEAD if fr.there and fr.other_in else 0)}              ; ticks from a sample to its outputs")
        say(".assert PERIOD % 4 == 0, a wait for a tick ends on a grid of four")
        say(f".assert PERIOD >= {period}, the longest step has to fit")
    else:
        # From a change of the pins to the outputs that follow, at worst: the poll, a round of L
        # ticks, just misses it (it is seen two ticks late), so the look that sees it is L + 1
        # ticks after it and the step begins L later. The word for the other bank is on the tape
        # `end` ticks before the step is over, the helper has just looked and comes by again a
        # round later, and the level is on the pin 2 n + 7 ticks after that look.
        poll = 6 + (chip.clock == "pins") * ((6 if fr.other_in else 0) + (2 if fr.here and fr.main == "A" else 0))
        end = 6 if chip.clock == "pins" else 4
        there = g.round + 2 * g.drive + 7 - end if fr.there else 0
        here = 4 if fr.here else 0               # RDTIME is at least 8 ticks before the end, the event 9 after it
        settle = 2 * poll + 1 + step + max(there, here) + 2
        if chip.clock == "pins" and fr.other_in:
            settle += step + g.round             # pins of both banks that change together can be seen as two changes
        say(f".equ PERIOD, {settle}             ; " + ("shortest time from one change of the pins to the next" if chip.clock == "pins"
                                                      else "shortest period of the chip's clock"))
        if chip.clock == "pin":
            low = 8 + (g.round + 8 if fr.other_in else 0)
            say(".equ HIGH, 8                  ; shortest " + ("high phase" if chip.clk_rise else "low phase"))
            say(f".equ LOW, {low}                   ; shortest " + ("low phase" if chip.clk_rise else "high phase"))
        if fr.here:
            say(".default LAT, 9")
    say("")
    other = "B" if fr.main == "A" else "A"
    if fr.main == "B":
        say(".bank  CTX")
    say(".entry CTX, start")
    say(".pair  CTX")
    if words > 256:
        say(".span  CTX")
    if fr.helper:
        if other == "B":
            say(".bank  HLP")
        say(".entry HLP, helper")
        say(".pair  HLP")
    for b, outs, who in ((fr.main, fr.here, "CTX"), (other, fr.there, "HLP")):
        for p in sorted(outs):
            say(f".own   {'B' if b == 'B' else ''}{p}, {who}")
    for x in spec.get("open_drain", ()):
        say(f".od    {x[1]}")
    tape = {at: chip.regs[n].init for n, (kind, at) in g.home.items() if kind == "tape" and n in chip.regs}
    for m in chip.mems.values():
        tape.update({g.memat[m.name] + i: v for i, v in enumerate(m.init)})
    for vals, at in g.tables.items():
        tape.update({at + i: v for i, v in enumerate(vals)})
    if fr.there:                                 # the outputs before the first step
        v0 = _first_word(chip, fr)
        tape[g.out_at] = v0
    say_tape(say, tape)
    say("")

    def ins(op, *a):
        say(f"{a[0]}:" if op == "label" else f"    {op:<6} {', '.join(map(str, a))}".rstrip())
    if fr.helper:
        say("; ---- the other bank: its inputs go to the tape for the chip, the chip's outputs come from there")
        if fr.other_in:
            say(f".equ IB, {g.in_at}")
        if fr.there:
            say(f".equ OB, {g.out_at}")
        say("helper:")
        for x in help_:
            ins(*x)
        say("")
        say("; ---- the chip")
    say("start:")
    for x in _start(chip, g):
        ins(*x)
    say_code(say, code)
    return Program(chip, "\n".join(out) + "\n", words, g.at, step, hot)


def say_tape(say, tape: dict[int, int]) -> None:
    """The tape's first contents, in runs of words, those that are 0 left out."""
    at = 0
    while at < 256:
        if not tape.get(at):
            at += 1
            continue
        end = at
        while end < 256 and end - at < 16 and any(tape.get(k) for k in range(end, min(end + 3, 256))):
            end += 1
        say(f".tape {at}, " + ", ".join(f"0x{tape.get(k, 0):02X}" for k in range(at, end)))
        at = end


def say_code(say, code: list[tuple]) -> None:
    regs = {"MOV": (0, 1), "ADD": (0, 1), "SUB": (0, 1), "AND": (0, 1), "OR": (0, 1), "XOR": (0, 1), "CMP": (0, 1),
            "LDT": (0, 1), "STT": (0, 1), "EMITR": (1,)}
    for op, a, note in code:
        if op == "note":
            say(f"    ; {note}")
        elif op == "label":
            say(f"{a[0]}:")
        else:
            args = [f"r{x}" if i in regs.get(op, (0,)) and isinstance(x, int) else (hex(x) if isinstance(x, int) and x > 255 else x)
                    for i, x in enumerate(a)]
            line = f"    {op:<6} {', '.join(map(str, args))}".rstrip()
            say(f"{line:<34}; {note}" if note else line)


def _first_word(chip: Chip, fr: Frame) -> int:
    """What the helper drives until the first step is done: the outputs at power-on, inputs 0."""
    regs, mems = {n: r.init for n, r in chip.regs.items()}, {m.name: list(m.init) or [0] * m.size for m in chip.mems.values()}

    def ev(e: E) -> int:
        for n in sorted(x for x in ir.reads(e) if x[0] == "~" and x not in regs):
            regs[n] = ev(chip.defs[n])
        return ir.evaluate(e, regs, 0, mems)
    v = sum(ev(x) << p for p, (x, _) in fr.there.items())
    oes = list(dict.fromkeys(oe for _, oe in fr.there.values() if oe.op != "const"))
    return v | sum(ev(oe) << 8 + i for i, oe in enumerate(oes))
