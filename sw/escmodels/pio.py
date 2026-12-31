"""A state machine of the RP2040's PIO, as far as the bench scripts use one: the programs written
with MicroPython's `rp2.asm_pio`, their cycles counted, for a rehearsal without a board.

`asm_pio` stands in for MicroPython's decorator and keeps the instructions. `run` executes them
and returns what the pins see: (cycle, "out" or "dir", mask, levels) and (cycle, "in", 0, 0).
Cycle 0 is the one in which the pin that `wait` watches rises, or without a `wait` the start.
Shifts go right, FIFOs never stall it, and every program pulls and pushes 32 bits by itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Instr:
    op: str
    args: tuple
    side_: int | None = None
    delay: int = 0

    def side(self, v):
        self.side_ = v
        return self

    def __getitem__(self, n):
        self.delay = n
        return self


@dataclass
class Program:
    options: dict
    code: list[Instr] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)
    top: int = 0
    bottom: int | None = None


class PIO:
    IN_LOW, IN_HIGH, OUT_LOW, OUT_HIGH = range(4)
    SHIFT_LEFT, SHIFT_RIGHT = 0, 1


def asm_pio(**options):
    def build(f):
        p = Program(options)

        def op(name):
            def add(*args):
                p.code.append(Instr(name, args))
                return p.code[-1]
            return add
        words = {"out": op("out"), "in_": op("in"), "mov": op("mov"), "set": op("set"), "jmp": op("jmp"), "wait": op("wait"), "nop": op("nop"),
                 "irq": op("irq"), "push": op("push"), "pull": op("pull"), "invert": lambda x: ("invert", x),
                 "label": lambda n: p.labels.__setitem__(n, len(p.code)), "wrap_target": lambda: setattr(p, "top", len(p.code)),
                 "wrap": lambda: setattr(p, "bottom", len(p.code)),
                 **{n: n for n in ("pins", "pindirs", "null", "x", "y", "isr", "osr", "gpio", "pin", "x_dec", "y_dec", "not_x", "noblock", "block")}}
        kept = dict(f.__globals__)               # as MicroPython does it: these names alone, so the body can use nothing of its module's
        f.__globals__.clear()
        f.__globals__.update(words)
        try:
            f()
        finally:
            f.__globals__.clear()
            f.__globals__.update(kept)
        assert len(p.code) <= 32, f"{len(p.code)} instructions"
        limit = 16 if "sideset_init" in options else 32          # the side-set pin takes a bit of the delay
        assert all(i.delay < limit and (i.side_ is not None) == (limit == 16) for i in p.code)
        return p
    return build


def run(p: Program, fifo: list[int], out_base: int = 0, side_base: int = 0, limit: int = 1 << 40) -> list[tuple[int, str, int, int]]:
    """Until an OUT finds nothing more to send."""
    seen: list = []
    cyc = pc = 0
    reg = {"x": 0, "y": 0}
    osr, left, data, side = 0, 0, iter(fifo), None
    end = len(p.code) if p.bottom is None else p.bottom
    while cyc < limit:
        i = p.code[pc]
        if i.side_ is not None and i.side_ != side:
            side = i.side_
            seen.append((cyc, "out", 1 << side_base, side << side_base))
        nxt = pc + 1
        if i.op == "wait":
            cyc = 2                              # the synchroniser: seen two cycles after it rose
        elif i.op == "out":
            to, n = i.args
            if not left:
                osr = next(data, None)
                if osr is None:
                    return seen
                left = 32
            v, osr, left = osr & (1 << n) - 1, osr >> n, left - n
            assert left >= 0
            if to in reg:
                reg[to] = v
            elif to != "null":
                m = (1 << n) - 1 << out_base
                seen.append((cyc, "dir" if to == "pindirs" else "out", m, v << out_base))
        elif i.op == "in":
            if i.args[0] == "pins":
                seen.append((cyc, "in", 0, 0))
        elif i.op == "mov":
            reg[i.args[0]] = reg[i.args[1]]
        elif i.op == "set":
            reg[i.args[0]] = i.args[1]
        elif i.op == "jmp":
            how, to = i.args
            assert how == "x_dec"
            to = p.labels[to]
            if to == pc:                         # a delay loop, at once
                cyc += reg["x"] * (1 + i.delay)
                reg["x"] = 0
            elif reg["x"]:
                nxt = to
            reg["x"] = reg["x"] - 1 & 0xFFFFFFFF
        cyc += 1 + i.delay
        pc = p.top if nxt == end else nxt
    raise RuntimeError("the program does not end")


class Sm:
    """One of several state machines on shared pins, a cycle at a time: `step` with the pin levels its synchronisers show. The pin
    of `wait` and `jmp(pin)`, and the only one it reads and drives, is one wire. `irqs` is the block's set of flags."""

    def __init__(self, p: Program, irqs: set):
        self.p, self.irqs, self.rx, self.tx = p, irqs, [], []
        self.pc = self.busy = self.x = self.y = self.isr = self.osr = self.n_in = 0
        self.n_out, self.level, self.drives = 32, 0, 0
        self.auto_in, self.auto_out = p.options.get("autopush", False), p.options.get("autopull", False)
        self.end = len(p.code) if p.bottom is None else p.bottom

    def _value(self, a, pin):
        if isinstance(a, tuple):
            return ~self._value(a[1], pin) & 0xFFFFFFFF
        return {"null": 0, "x": self.x, "y": self.y, "isr": self.isr, "osr": self.osr, "pins": pin}[a]

    def step(self, pin: int) -> None:
        if self.busy:
            self.busy -= 1
            return
        i, a = self.p.code[self.pc], self.p.code[self.pc].args
        nxt = self.p.top if self.pc + 1 == self.end else self.pc + 1        # a jump may go past the wrap
        if i.op == "wait":
            if a[1] not in ("pin", "gpio"):                        # irq, the name of an instruction too
                if (a[2] in self.irqs) != bool(a[0]):
                    return
                self.irqs.discard(a[2])
            elif pin != a[0]:
                return
        elif i.op == "jmp":
            how, to = a if len(a) == 2 else (None, a[0])
            go = {None: True, "pin": bool(pin), "not_x": self.x == 0, "x_dec": self.x != 0, "y_dec": self.y != 0}[how]
            if how == "x_dec":
                self.x = self.x - 1 & 0xFFFFFFFF
            if how == "y_dec":
                self.y = self.y - 1 & 0xFFFFFFFF
            if go:
                nxt = self.p.labels[to]
        elif i.op == "set":
            if a[0] == "pins":
                self.level = a[1]
            elif a[0] == "pindirs":
                self.drives = a[1]
            else:
                setattr(self, a[0], a[1])
        elif i.op == "out":
            if self.n_out >= 32:                                   # autopull: waits for a word
                if not self.tx:
                    return
                self.osr, self.n_out = self.tx.pop(0), 0
            v, self.osr, self.n_out = self.osr & (1 << a[1]) - 1, self.osr >> a[1], self.n_out + a[1]
            if a[0] in ("x", "y"):
                setattr(self, a[0], v)
        elif i.op == "in":
            self.isr, self.n_in = (self.isr >> a[1] | (self._value(a[0], pin) & (1 << a[1]) - 1) << 32 - a[1]), self.n_in + a[1]
            if self.auto_in and self.n_in >= 32:
                self._push()
        elif i.op == "mov":
            setattr(self, a[0], self._value(a[1], pin))
        elif i.op == "push":
            self._push()
        elif i.op == "irq":
            self.irqs.add(a[0])
        self.busy = i.delay
        self.pc = nxt

    def _push(self) -> None:
        if len(self.rx) < 8:
            self.rx.append(self.isr)
        self.isr = self.n_in = 0
