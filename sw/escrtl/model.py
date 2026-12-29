"""The chip as the compiler understands it, as a Python function: one call is one step.

It is not a judge of the compiler, which shares its reading of the netlist. It runs long lists
quickly, so that a wrong reading shows against the original Verilog before any program is built,
it says how many planted faults a list of input words can see at all, and `explore` uses it to
find inputs that reach every decision of the design.
"""

from __future__ import annotations

from . import ir
from .ir import E
from .netlist import Chip


def _source(chip: Chip, near: bool) -> tuple[str, list[E], int]:
    """The step as Python text, the one-bit expressions it watches, and how many comparisons it
    measures. With `near` it keeps in D how close each register came to the number it is compared with."""
    L = ["def step(R, P, M, D=None):"]
    close = [0]
    name: dict[E, str] = {}
    watch: list[E] = []
    regs = list(chip.regs)
    at = {n: i for i, n in enumerate(regs)}
    mems = {m.name: i for i, m in enumerate(chip.mems.values())}
    count = [0]

    def emit(root: E, table: dict, R: str, M: str, seen: bool) -> str:
        todo = [root]
        while todo:
            e = todo[-1]
            if e in table:
                todo.pop()
                continue
            miss = [x for x in ir.kids(e) if x not in table]
            if miss:
                todo += miss
                continue
            todo.pop()
            a = [table[x] if isinstance(x, E) else x for x in e.a]
            m = ir.ones(e.w)
            if e.op == "const":
                table[e] = str(a[0])
                continue
            t = {"var": lambda: f"{R}[{at[a[0]]}]", "pin": lambda: f"P >> {a[0]} & 1", "slice": lambda: f"{a[0]} >> {a[1]} & {m}",
                 "not": lambda: f"{a[0]} ^ {m}", "and": lambda: f"{a[0]} & {a[1]}", "or": lambda: f"{a[0]} | {a[1]}",
                 "xor": lambda: f"{a[0]} ^ {a[1]}", "add": lambda: f"{a[0]} + {a[1]} & {m}", "sub": lambda: f"{a[0]} - {a[1]} & {m}",
                 "mul": lambda: f"{a[0]} * {a[1]} & {m}", "div": lambda: f"{a[0]} // {a[1]} if {a[1]} else {m}",
                 "mod": lambda: f"{a[0]} % {a[1]} if {a[1]} else {a[0]}",
                 "shl": lambda: f"({a[0]} << {a[1]} & {m} if {a[1]} < {e.w} else 0)", "shr": lambda: f"({a[0]} >> {a[1]})",
                 "eq": lambda: f"1 if {a[0]} == {a[1]} else 0", "lt": lambda: f"1 if {a[0]} < {a[1]} else 0",
                 "mux": lambda: f"{a[2]} if {a[0]} else {a[1]}",
                 "mem": lambda: f"{M}[{mems[a[0]]}][{a[1]}] if {a[1]} < {chip.mems[a[0]].size if a[0] in chip.mems else 0} else 0",
                 "cat": lambda: " | ".join(f"{x} << {sum(y.w for y in e.a[:i])}" if i else x for i, x in enumerate(a))}[e.op]()
            count[0] += 1
            v = f"x{count[0]}"
            L.append(f"    {v} = {t}")
            table[e] = v
            if e.w == 1 and seen and e.op != "pin":
                watch.append(e)
                name[e] = v
                if near and e.op == "eq" and e.a[0].w > 2:
                    L.append(f"    d = ({a[0]} ^ {a[1]}).bit_count()")
                    L.append(f"    if d < D[{close[0]}]: D[{close[0]}] = d")
                    close[0] += 1
        return table[root]
    where = {k: i for i, k in chip.inputs.items()}
    old: dict[E, str] = {}
    both = [(1 << where[b, p], v, oe) for b, p, v, oe in chip.outputs if (b, p) in where and b == "A"]
    for bit, v, oe in both:                      # a two-way pin shows the chip's own level
        t: dict = {}
        o, x = emit(oe, t, "R", "M", False), emit(v, t, "R", "M", False)
        L.append(f"    if {o}: P = P | {bit} if {x} else P & ~{bit}")
    if chip.clock == "pin":
        L.append(f"    P |= {1 << chip.clk_pin}")
    new = [emit(chip.regs[n].next, old, "R", "M", True) for n in regs]
    puts = [(mems[m.name], m.size, *(emit(e, old, "R", "M", True) for e in (m.wen, m.waddr, m.wdata))) for m in chip.mems.values()]
    for i, size, en, a, d in puts:
        L.append(f"    if {en} and {a} < {size}: M[{i}][{a}] = {d}")
    L.append(f"    N = [{', '.join(new)}]")
    now: dict[E, str] = {}
    outs = [(emit(v, now, "N", "M", False), emit(oe, now, "N", "M", False)) for _, _, v, oe in _outputs(chip)]
    L.append("    return N, f'" + "".join("{%s}{%s}" % o for o in outs) + "', " +
             (" | ".join(f"{name[e]} << {i}" for i, e in enumerate(watch)) or "0"))
    return "\n".join(L), watch, close[0]


def _outputs(chip: Chip):
    """Outputs as the lists have them: the highest pin first, bank B before bank A."""
    return sorted(chip.outputs, key=lambda o: (o[0], o[1]), reverse=True)


class Model:
    def __init__(self, chip: Chip, near: bool = False):
        self.chip, env = chip, {}
        text, self.watch, n = _source(chip, near)
        self.near = [99] * n
        exec(compile(text, f"<{chip.name}>", "exec"), env)
        self.f = env["step"]
        self.names = list(chip.regs)
        self.state = [r.init for r in chip.regs.values()]
        self.memory = [list(m.init) or [0] * m.size for m in chip.mems.values()]
        self.ones = self.zeros = 0               # which watched bits have been 1, and 0

    @property
    def regs(self) -> dict[str, int]:
        return dict(zip(self.names, self.state))

    def step(self, word: int) -> str:
        self.state, out, seen = self.f(self.state, word, self.memory, self.near)
        self.ones |= seen
        self.zeros |= ~seen
        return out

    def snapshot(self):
        return self.state, [list(m) for m in self.memory]

    def restore(self, s) -> None:
        self.state, self.memory = s[0], [list(m) for m in s[1]]

    def covered(self) -> int:
        """How many of the design's decisions have gone both ways."""
        return (self.ones & self.zeros & ir.ones(len(self.watch))).bit_count()
