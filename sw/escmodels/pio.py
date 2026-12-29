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
                 "label": lambda n: p.labels.__setitem__(n, len(p.code)), "wrap_target": lambda: setattr(p, "top", len(p.code)),
                 "wrap": lambda: setattr(p, "bottom", len(p.code)),
                 **{n: n for n in ("pins", "pindirs", "null", "x", "y", "gpio", "x_dec")}}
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
