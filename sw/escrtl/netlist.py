"""Reads a chip from Yosys: its registers with their next values, its memories, its outputs.

`chip.yaml` beside the Verilog says which files, which top, and which pin each port bit is
(see `Chip`). Yosys runs with NETLIST_SCRIPT and writes word-level cells as JSON; everything
this module does not know is refused with the cell's name.

A step is one clock of the chip. What happens inside it has an order: first the registers clocked
by a pin that changed, then those on the clock's rising edge, then those on its falling edge; a
register clocked by another register's output comes after that one and sees its new value. Each
register's next value is written in terms of the values from before the step, with the earlier
ones put in.
"""

from __future__ import annotations

import copy
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import ir
from .ir import E, replace


class Unsupported(Exception):
    """The design uses something the compiler has no translation for."""


# proc keeps the order of the source's ifs; no register is merged with its enable or reset
# (those are choices like any other here), and none is drawn into a memory's port.
NETLIST_SCRIPT = ("read_verilog -sv {include}{files}; hierarchy -check {top}; proc -norom; flatten; "
                  "{drop}opt -full -nodffe -nosdff; memory_collect; opt -nodffe -nosdff; "
                  "memory_map t:$mem_v2 r:WR_PORTS>1 %i; opt -full -nodffe -nosdff; wreduce; "
                  "opt -full -nodffe -nosdff; clean -purge; write_json {out}")
# the same netlist as Verilog, for a second judge; its registers start at 0 where the source names no value
NETLIST_VERILOG = "; setundef -init -zero; write_verilog -noattr {v}"


@dataclass
class Reg:
    name: str
    w: int
    next: E                         # its value after the step
    init: int = 0
    cell: tuple = ()                # the flip-flop cell it is, and its first bit there


@dataclass
class Mem:
    name: str
    size: int
    w: int
    wen: E
    waddr: E
    wdata: E
    init: tuple = ()
    order: tuple = (1, 0)


@dataclass
class Chip:
    name: str
    clock: str                      # "pin": polls one clock pin; "pins": any edge; "timer"
    clk_pin: int | None = None      # the input index of the clock (clock: pin)
    clk_rise: bool = True
    regs: dict[str, Reg] = field(default_factory=dict)
    mems: dict[str, Mem] = field(default_factory=dict)
    inputs: dict[int, tuple[str, int]] = field(default_factory=dict)       # index -> (bank, pin)
    outputs: list[tuple[str, int, E, E]] = field(default_factory=list)     # bank, pin, value, oe
    prev: dict[int, str] = field(default_factory=dict)       # clock input -> its register (pins)
    spec: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)           # what the person should know about the source
    async_pins: dict[int, int] = field(default_factory=dict)      # input -> the level that resets without a clock
    cells: set[str] = field(default_factory=set)             # the netlist's cells that matter to an output
    defs: dict[str, E] = field(default_factory=dict)         # nets kept as values of their own: "~name" -> what it is
    nets: list[str] = field(default_factory=list)            # cells whose output may be worth that, best first
    source: tuple = ()                                       # what it was read from, to read it again with other nets kept


def run_yosys(folder: Path, spec: dict, out: Path, yosys: str = "yosys") -> dict:
    drop = "".join(f"delete -port o:{p}; " for p in spec.get("drop", ()))
    script = NETLIST_SCRIPT.format(files=" ".join(spec["files"]), include="".join(f"-I{d} " for d in spec.get("include", ())),
                                   top=f"-top {spec['top']}" if spec.get("top") else "-auto-top", drop=drop, out=out)
    script += NETLIST_VERILOG.format(v=Path(out).with_suffix(".v"))
    r = subprocess.run([yosys, "-q", "-p", script], cwd=folder, capture_output=True, text=True, errors="replace")
    if r.returncode:
        why = [x for x in (r.stderr + r.stdout).splitlines() if "ERROR" in x]
        raise Unsupported(f"Yosys: {why[0].strip() if why else r.stderr[-200:]}")
    return json.loads(Path(out).read_text(encoding="utf-8"))


def _num(p) -> int:
    return int(p, 2) if isinstance(p, str) else int(p)


def _bank_pin(text: str) -> tuple[str, int]:
    m = re.fullmatch(r"([AB])([0-7])", text)
    if not m or (m[1] == "B" and int(m[2]) > 4):
        raise ValueError(f"no such pin: {text}")
    return m[1], int(m[2])


def shifted(a: E, b: E, left: bool, fill: E, loose: bool) -> E:
    """a shifted by b, a stage for each bit of the amount. `loose`: past the end anything will do."""
    w = a.w
    if fill is ir.ZERO and b.w > 2 and w <= ir.WORD:
        if loose:                                # the bits of the amount that can matter
            b = ir.slice_(b, 0, min(b.w, max(1, (w - 1).bit_length())))
        return ir.shift("shl" if left else "shr", a, b)
    for i in range(b.w):
        n = 1 << i
        if n >= w and loose:
            break
        z = ir.cat(*[fill] * min(n, w))
        sh = z if n >= w else ir.cat(z, ir.slice_(a, 0, w - n)) if left else ir.cat(ir.slice_(a, n, w - n), z)
        a = ir.mux(ir.slice_(b, i, 1), a, sh)
    return a


class _Reader:
    def __init__(self, data: dict, spec: dict, name: str, in_reset: bool = False, kept=()):
        mods = [m for m in data["modules"].values() if _num(m.get("attributes", {}).get("top", "0"))]
        if len(mods) != 1:
            raise Unsupported("one flat top module expected")
        self.m, self.spec = mods[0], spec
        self.chip = Chip(name, spec["clock"], spec=spec)
        self.driver: dict[int, tuple] = {}       # net -> (cell or port, output port, bit)
        self.memo: dict = {}
        self.names: dict[int, tuple[str, int]] = {}
        self.busy: set = set()
        self.kept = set(kept)
        self.place = {cn: i for i, cn in enumerate(sorted(self.m["cells"]) if kept else ())}
        self.level = {k: int(v) if in_reset else 1 - int(v) for k, v in spec.get("reset", {}).items()}
        self.init: dict[int, int] = {}           # net -> its value at power-on, if the source gives one
        for n, w in sorted(self.m["netnames"].items(), key=lambda kv: (kv[1]["hide_name"], kv[0].count("."), kv[0])):
            on = w.get("attributes", {}).get("init", "")[::-1]
            for i, b in enumerate(w["bits"]):
                if isinstance(b, int):
                    self.names.setdefault(b, (n, i))
                    if on[i:i + 1] in ("0", "1") and on:
                        self.init[b] = int(on[i])
        for cn, c in self.m["cells"].items():
            for p, bits in c["connections"].items():
                if c["port_directions"][p] == "output":
                    for i, b in enumerate(bits):
                        self.driver[b] = (cn, p, i)

    # ---- pins
    def pins(self):
        spec, chip = self.spec, self.chip
        tie = spec.get("tie", {})
        self.inbit: dict[int, E] = {}
        ins = {port if len(d["bits"]) == 1 else f"{port}[{i}]" for port, d in self.m["ports"].items()
               if d["direction"] == "input" for i in range(len(d["bits"]))}
        used = sorted({_bank_pin(v) for k, v in spec["pins"].items() if k in ins})
        where: dict[tuple[str, int], int] = {at: i for i, at in enumerate(used)}      # by pin
        for port, d in self.m["ports"].items():
            if d["direction"] != "input":
                continue
            for i, b in enumerate(d["bits"]):
                key = port if len(d["bits"]) == 1 else f"{port}[{i}]"
                if key in spec["pins"]:
                    at = _bank_pin(spec["pins"][key])
                    idx = where[at]
                    chip.inputs[idx] = at
                    self.inbit[b] = ir.pin(idx)
                elif key in self.level:
                    self.inbit[b] = ir.const(self.level[key], 1)
                elif key in tie or port in tie:
                    v = tie.get(key)
                    self.inbit[b] = ir.const(v if v is not None else tie[port] >> i, 1)
                else:
                    self.inbit[b] = None         # an input nobody named: an error if it is read
                    self.names.setdefault(b, (port, i))

    # ---- expressions
    def bits(self, bits) -> E:
        """The expression of a list of nets, words kept whole."""
        out: list[E] = []
        i = 0
        while i < len(bits):
            b = bits[i]
            if isinstance(b, str):
                out.append(ir.const(int(b == "1"), 1))     # x reads as 0
                i += 1
                continue
            if b in self.inbit:
                if self.inbit[b] is None:
                    raise Unsupported("input %s[%d] is read but has no pin and no tie" % self.names[b])
                out.append(self.inbit[b])
                i += 1
                continue
            if b not in self.driver:
                raise Unsupported("net %s[%d] has no driver" % self.names.get(b, (b, 0)))
            cn, p, k = self.driver[b]
            j = i
            while j < len(bits) and self.driver.get(bits[j]) == (cn, p, k + j - i):
                j += 1
            out.append(ir.slice_(self.cell(cn, p), k, j - i))
            i = j
        return ir.cat(*out)

    def cell(self, cn: str, port: str) -> E:
        if (cn, port) in self.memo:
            return self.memo[cn, port]
        if cn in self.busy:
            raise Unsupported(f"combinational loop through {cn}")
        self.busy.add(cn)
        e = self._cell(cn, port)
        self.busy.discard(cn)
        if cn in self.kept and e.w <= ir.WORD and e.op not in ("const", "var", "pin", "slice"):
            n = f"~{self.place[cn]}"             # the same name whatever else is kept
            self.chip.defs[n] = e
            e = ir.var(n, e.w)
        self.memo[cn, port] = e
        return e

    def _cell(self, cn: str, port: str) -> E:
        c = self.m["cells"][cn]
        t, P = c["type"], {k: v for k, v in c["parameters"].items()}
        con = c["connections"]
        yw = len(con[port])
        if t in self.FFS:
            return self.reg(cn, con)
        if t == "$mem_v2":
            w = _num(P["WIDTH"])
            return ir.cat(*[self.memory(cn, c, i * w) for i in range(_num(P["RD_PORTS"]))])
        if t in ("$dlatch", "$adlatch"):
            return self.latch(cn, c)
        x = lambda n: self.bits(con[n])      # noqa: E731
        sg = all(_num(P.get(k, 0)) for k in ("A_SIGNED", "B_SIGNED") if k in P)

        def to(e: E, w: int, sign: bool = sg) -> E:
            """e as w bits, the top bit repeated if it is a sign."""
            if w <= e.w or not sign:
                return ir.zext(e, w)
            return ir.cat(e, *[ir.slice_(e, e.w - 1, 1)] * (w - e.w))
        if t in ("$not", "$pos", "$neg"):
            a = to(x("A"), yw, bool(_num(P["A_SIGNED"])))
            return ir.not_(a) if t == "$not" else ir.arith("sub", ir.const(0, yw), a) if t == "$neg" else a
        if t in ("$and", "$or", "$xor", "$xnor"):
            e = ir.bitop("xor" if t == "$xnor" else t[1:], to(x("A"), yw), to(x("B"), yw))
            return ir.not_(e) if t == "$xnor" else e
        if t in ("$add", "$sub"):
            return ir.arith(t[1:], to(x("A"), yw), to(x("B"), yw))
        if t in ("$div", "$mod", "$divfloor", "$modfloor"):
            a, b = x("A"), x("B")
            w = max(a.w, b.w, yw)
            if sg and not (ir.is_const(ir.slice_(a, a.w - 1, 1), 0) and ir.is_const(ir.slice_(b, b.w - 1, 1), 0)):
                raise Unsupported(f"a signed division ({cn})")
            n = next(k for k in range(1, w + 1) if k == w or all(ir.is_const(ir.slice_(ir.zext(e, w), k, w - k), 0) for e in (a, b)))
            return ir.zext(ir.divide(t[1:4], ir.zext(a, n), ir.zext(b, n)), yw)
        if t == "$mul":
            return ir.mul(to(x("A"), yw), to(x("B"), yw))
        nz = lambda e: ir.not_(ir.eq(e, ir.const(0, e.w)))      # noqa: E731
        one = lambda e: ir.zext(e, yw)                           # noqa: E731
        if t in ("$logic_not",):
            return one(ir.not_(nz(x("A"))))
        if t in ("$reduce_or", "$reduce_bool"):
            return one(nz(x("A")))
        if t in ("$reduce_xor", "$reduce_xnor"):
            a = x("A")
            e = ir.slice_(a, 0, 1)
            for i in range(1, a.w):
                e = ir.bitop("xor", e, ir.slice_(a, i, 1))
            return one(e if t == "$reduce_xor" else ir.not_(e))
        if t == "$reduce_and":
            a = x("A")
            return one(ir.eq(a, ir.const(-1, a.w)))
        if t in ("$logic_and", "$logic_or"):
            return one(ir.bitop(t[7:], nz(x("A")), nz(x("B"))))
        if t in ("$eq", "$ne", "$eqx", "$nex", "$lt", "$le", "$gt", "$ge"):
            a, b = x("A"), x("B")
            w = max(a.w, b.w)
            a, b = to(a, w), to(b, w)
            if sg and t in ("$lt", "$le", "$gt", "$ge"):     # with the sign bits turned the order is that of numbers
                a, b = (ir.cat(ir.slice_(e, 0, w - 1), ir.not_(ir.slice_(e, w - 1, 1))) if w > 1 else ir.not_(e) for e in (a, b))
            r = {"$eq": lambda: ir.eq(a, b), "$eqx": lambda: ir.eq(a, b),
                 "$ne": lambda: ir.not_(ir.eq(a, b)), "$nex": lambda: ir.not_(ir.eq(a, b)),
                 "$lt": lambda: ir.lt(a, b), "$ge": lambda: ir.not_(ir.lt(a, b)),
                 "$gt": lambda: ir.lt(b, a), "$le": lambda: ir.not_(ir.lt(b, a))}[t]()
            return one(r)
        if t == "$mux":
            return ir.mux(x("S"), x("A"), x("B"))
        if t == "$pmux":                          # one-hot by construction: a chain does it
            e, s, b = x("A"), x("S"), x("B")
            for i in reversed(range(s.w)):
                e = ir.mux(ir.slice_(s, i, 1), e, ir.slice_(b, i * yw, yw))
            return e
        if t in ("$shl", "$shr", "$sshl", "$sshr", "$shiftx", "$shift"):
            a, b = x("A"), x("B")
            w = max(a.w, yw)
            fill = ir.slice_(a, a.w - 1, 1) if t == "$sshr" and _num(P["A_SIGNED"]) else ir.ZERO
            a = ir.cat(a, *[fill] * (w - a.w)) if w > a.w else a
            if t in ("$shift", "$shiftx") and _num(P["B_SIGNED"]) and b.w > 1:
                neg, b = ir.slice_(b, b.w - 1, 1), b
                right = shifted(a, ir.slice_(b, 0, b.w - 1), False, fill, t == "$shiftx")
                if t == "$shiftx" or ir.is_const(neg, 0):    # $shiftx: a negative amount reads nothing defined
                    return ir.zext(right, yw)
                left = shifted(a, ir.arith("sub", ir.const(0, b.w), b), True, fill, False)
                return ir.zext(ir.mux(neg, right, left), yw)
            return ir.zext(shifted(a, b, t in ("$shl", "$sshl"), fill, t == "$shiftx"), yw)
        raise Unsupported(f"no translation for a {t} cell ({cn})")

    # ---- state
    FFS = ("$dff", "$adff", "$dffe", "$sdff", "$sdffe", "$sdffce", "$adffe", "$dffsr", "$dffsre")

    def regname(self, bits) -> str:
        n, i = self.names[bits[0]]
        n = re.sub(r"\W+", "_", re.sub(r"unnamed_block\$\d+\.|^\$flatten\\?", "", n)).strip("_") or "reg"
        return n if i == 0 else f"{n}_{i}"

    def reg(self, cn: str, con) -> E:
        """The register of a flip-flop cell; one wider than a machine word is several."""
        n, out = len(con["Q"]), []
        for lo in range(0, n, ir.WORD):
            bits = con["Q"][lo:lo + ir.WORD]
            name = base = self.regname(bits)
            k = 2
            while name in self.pending:
                name = f"{base}_{k}"
                k += 1
            self.pending[name] = (cn, lo, len(bits))
            out.append(ir.var(name, len(bits)))
        return ir.cat(*out)

    def was(self, i: int) -> E:
        """Input i at the step before."""
        chip = self.chip
        if i not in chip.prev:
            chip.prev[i] = f"was {chip.inputs[i][0]}{chip.inputs[i][1]}"
        return ir.var(chip.prev[i], 1)

    def edge(self, bit, rise: bool) -> tuple[tuple[int, int], E]:
        """When in the step this clock can have its edge, and whether it has one."""
        chip = self.chip
        e = self.inbit.get(bit)
        if bit in self.inbit and e is None:
            if chip.clock == "timer" and self.spec["clk"] in (self.names[bit][0], "%s[%d]" % self.names[bit]):
                return (1, 0) if rise else (2, 0), ir.ONE
            raise Unsupported("input %s[%d] is a clock but has no pin" % self.names[bit])
        if e is not None and e.op == "pin" and chip.clock == "pin":
            i = e.a[0]
            if chip.clk_pin not in (None, i) or (chip.clk_pin == i and chip.clk_rise != rise):
                raise Unsupported("two clocks or two edges: use clock: pins")
            chip.clk_pin, chip.clk_rise = i, rise
            return (1, 0), ir.ONE
        e = self.whole_of(self.bits([bit]))
        rd = ir.reads(e)
        regs = {n for n in rd if n[0] not in "#@"}
        if not rd:
            return (0, 0), ir.ZERO
        if len(regs) < len(rd) and regs or any(n[0] == "@" for n in rd):
            raise Unsupported("a clock made from pins and registers: %s[%d]" % self.names[bit])
        if not regs:                             # pins, or a function of some
            if chip.clock == "pin":
                raise Unsupported("a second clock: use clock: pins")
            order = (0, 0)
            old = replace(e, {ir.pin(int(n[1:])): self.was(int(n[1:])) for n in rd})
            new = e
        else:
            orders = {self.order(n) for n in regs}
            if len(orders) > 1:
                raise Unsupported("a clock made from registers of two clocks: %s[%d]" % self.names[bit])
            order = next(iter(orders))
            order = (order[0], order[1] + 1)
            old, new = e, self.later(e, (9, 0))
        return order, ir.bitop("and", *((ir.not_(old), new) if rise else (old, ir.not_(new))))

    def order(self, name: str) -> tuple[int, int]:
        if name not in self.orders:
            if name in self.asking:
                raise Unsupported(f"register {name} clocks itself")
            self.asking.add(name)
            c = self.m["cells"][self.pending[name][0]]
            self.orders[name] = (3, 0) if "latch" in c["type"] else self.edge(c["connections"]["CLK"][0], bool(_num(c["parameters"]["CLK_POLARITY"])))[0]
            self.asking.discard(name)
        return self.orders[name]

    def whole_of(self, e: E) -> E:
        """e with the kept nets written out."""
        while any(n[0] == "~" for n in ir.reads(e)):
            e = replace(e, {ir.var(n, d.w): d for n, d in self.chip.defs.items()})
        return e

    def later(self, e: E, order: tuple[int, int]) -> E:
        """e as it is just before `order`: what changes earlier in the step has its new value."""
        if order <= (0, 0):
            return e
        full = self.whole_of(e)
        if full is not e:
            now = self.later(full, order)
            return e if now is full else now
        old = {}
        for n in sorted(ir.reads(e)):
            if n in self.pending and self.order(n) < order:
                if order[0] < 3 and order[1] and self.order(n)[0] == order[0]:
                    note = (f"{n} changes at the moment at which a clock derived from its own reads it: simulators and silicon can "
                            "take the old value or the new one; the program takes the new one")
                    if note not in self.chip.notes:
                        self.chip.notes.append(note)
                old[ir.var(n, self.pending[n][2])] = self.value_after(n)
            elif n[0] == "@" and self.memorder(n[1:]) < order:
                raise Unsupported(f"memory {n[1:]} is written and read by clocks of one step")
        return replace(e, old) if old else e

    def value_after(self, name: str) -> E:
        if name not in self.nexts:
            if name in self.making:
                raise Unsupported(f"register {name} depends on itself within a step")
            self.making.add(name)
            cn, lo, w = self.pending[name]
            if cn not in self.whole:
                self.whole[cn] = self.next(cn, self.memo[cn, "Q"] if (cn, "=") not in self.memo else self.memo[cn, "="])
            self.nexts[name] = ir.slice_(self.whole[cn], lo, w)
            self.making.discard(name)
        return self.nexts[name]

    def next(self, cn: str, q: E) -> E:
        c = self.m["cells"][cn]
        t, P, con = c["type"], c["parameters"], c["connections"]
        if "latch" in t:
            return self.later(self.latch(cn, c), (3, 0))
        pol = lambda e, k: e if _num(P[k]) else ir.not_(e)      # noqa: E731
        order, edge = self.edge(con["CLK"][0], bool(_num(P["CLK_POLARITY"])))
        see = lambda n: self.later(self.bits(con[n]), order)      # noqa: E731
        d = see("D")
        srst = "SRST" in con
        if t in ("$dffe", "$adffe", "$sdffce", "$dffsre"):
            if srst:
                d = ir.mux(pol(see("SRST"), "SRST_POLARITY"), d, ir.const(_num(P["SRST_VALUE"]), q.w))
            d = ir.mux(pol(see("EN"), "EN_POLARITY"), q, d)
        elif t in ("$sdff", "$sdffe"):
            if t == "$sdffe":
                d = ir.mux(pol(see("EN"), "EN_POLARITY"), q, d)
            d = ir.mux(pol(see("SRST"), "SRST_POLARITY"), d, ir.const(_num(P["SRST_VALUE"]), q.w))
        if order == (0, 0):                      # a clock pin that is data as well
            for n in sorted(ir.reads(edge) & ir.reads(d)):
                if n[0] == "#":
                    at = "%s%d" % self.chip.inputs[int(n[1:])]
                    note = f"pin {at} is a clock and, at its own edge, data: the program takes the level after the edge"
                    if note not in self.chip.notes:
                        self.chip.notes.append(note)
        d = ir.mux(edge, q, d)
        # an asynchronous input counts at the edge, and once more when the step's registers have settled
        def held(n, k):
            a, b = pol(see(n), k), pol(self.settled(n, con), k)
            return a if a is b else ir.bitop("or", a, b)
        for k in ("ARST", "CLR", "SET"):         # a pin, or a pin turned round
            for i in range(len(con.get(k, ()))):
                e, on = ir.slice_(self.bits(con[k]), i, 1), _num(P[k + "_POLARITY"])
                e, on = (e.a[0], 1 - on) if e.op == "not" else (e, on)
                if e.op == "pin":
                    self.chip.async_pins[e.a[0]] = on
        if "ARST" in con:
            d = ir.mux(held("ARST", "ARST_POLARITY"), d, ir.const(_num(P["ARST_VALUE"]), q.w))
        if "CLR" in con:
            clr, st = held("CLR", "CLR_POLARITY"), held("SET", "SET_POLARITY")
            d = ir.cat(*[ir.bitop("and", ir.not_(ir.slice_(clr, i, 1)), ir.bitop("or", ir.slice_(st, i, 1), ir.slice_(d, i, 1)))
                         for i in range(q.w)])
        return d

    def settled(self, n: str, con) -> E:
        return self.later(self.bits(con[n]), (3, 0))

    def latch(self, cn: str, c) -> E:
        """A latch lets its input through while it is open."""
        P, con = c["parameters"], c["connections"]
        q = self.reg(cn, con) if (cn, "=") not in self.memo else self.memo[cn, "="]
        self.memo[cn, "="] = q
        e = ir.mux(self.bits(con["EN"]) if _num(P["EN_POLARITY"]) else ir.not_(self.bits(con["EN"])), q, self.bits(con["D"]))
        if "ARST" in con:
            a = self.bits(con["ARST"])
            e = ir.mux(a if _num(P["ARST_POLARITY"]) else ir.not_(a), e, ir.const(_num(P["ARST_VALUE"]), q.w))
        return e

    def memname(self, P) -> str:
        """Its own name, or with a number if another one's looks the same without its dots."""
        if P["MEMID"] not in self.memnames:
            n = base = re.sub(r"\W+", "_", P["MEMID"]).strip("_") or "mem"
            k = 2
            while n in self.memnames.values():
                n, k = f"{base}_{k}", k + 1
            self.memnames[P["MEMID"]] = n
        return self.memnames[P["MEMID"]]

    def memorder(self, name: str) -> tuple[int, int]:
        c = self.pendmem[name]
        if not _num(c["parameters"]["WR_PORTS"]):
            return (9, 0)
        return self.edge(c["connections"]["WR_CLK"][0], bool(_num(c["parameters"]["WR_CLK_POLARITY"])))[0]

    def memory(self, cn: str, c, k: int) -> E:
        P, con = c["parameters"], c["connections"]
        name = self.memname(P)
        if _num(P["WR_PORTS"]) > 1 or _num(P["RD_CLK_ENABLE"]) or _num(P["WR_PORTS"]) and not _num(P["WR_CLK_ENABLE"]):
            raise Unsupported(f"memory {name}: one clocked write port and unclocked read ports only")
        self.pendmem[name] = c
        w, aw, size = _num(P["WIDTH"]), _num(P["ABITS"]), _num(P["SIZE"])
        first, n = _num(P["OFFSET"]), k // w
        a = self.bits(con["RD_ADDR"][n * aw:(n + 1) * aw])
        if first:
            a = ir.arith("sub", a, ir.const(first, aw))
        need = max(1, (size - 1).bit_length())
        return ir.mem(name, ir.zext(a, need) if a.w > need else a, w)

    def read(self) -> Chip:
        chip, spec = self.chip, self.spec
        self.pending: dict[str, str] = {}
        self.pendmem: dict = {}
        self.memnames: dict[str, str] = {}
        self.orders: dict = {}
        self.asking: set = set()
        self.nexts: dict[str, E] = {}
        self.making: set = set()
        self.whole: dict[str, E] = {}
        self.pins()
        groups: dict[tuple[str, int], dict] = {}
        for port, d in self.m["ports"].items():
            if d["direction"] != "output":
                continue
            for i, b in enumerate(d["bits"]):
                key = port if len(d["bits"]) == 1 else f"{port}[{i}]"
                at = spec["pins"].get(key)
                if at is None:
                    if key not in spec.get("unused", ()) and port not in spec.get("unused", ()):
                        raise Unsupported(f"output {key} has no pin and is not listed as unused")
                    continue
                oe = at.endswith(".oe")
                g = groups.setdefault(_bank_pin(at.removesuffix(".oe")), {})
                g["oe" if oe else "value"] = self.bits([b])
        done = 0
        while done < len(self.pending) + len(self.pendmem):    # next values can bring in more registers
            done = len(self.pending) + len(self.pendmem)
            for name, (cn, lo, w) in list(self.pending.items()):
                if name not in chip.regs:
                    q = self.m["cells"][cn]["connections"]["Q"][lo:lo + w]
                    chip.regs[name] = Reg(name, w, self.value_after(name), sum(self.init.get(b, 0) << i for i, b in enumerate(q)), (cn, lo))
            for name, c in list(self.pendmem.items()):
                if name not in chip.mems:
                    chip.mems[name] = self.mem(name, c)
        for i, n in chip.prev.items():
            chip.regs[n] = Reg(n, 1, ir.pin(i))
        for (bank, p), g in sorted(groups.items()):
            chip.outputs.append((bank, p, g.get("value", ir.ZERO), g.get("oe", ir.ONE)))
        chip.cells = {cn for cn, _ in self.memo}
        chip.nets = self.worth()
        return chip


    def worth(self) -> list[str]:
        """Cells whose output is used in several places and takes some deciding to work out."""
        from .gen import atoms
        uses: dict[str, int] = {}
        for cn in self.chip.cells:
            c = self.m["cells"][cn]
            for p, bits in c["connections"].items():
                if c["port_directions"][p] == "input":
                    for d in {self.driver[b][0] for b in bits if b in self.driver}:
                        uses[d] = uses.get(d, 0) + (2 if c["type"] in ("$eq", "$ne", "$add", "$sub", "$lt", "$mul", "$xor", "$reduce_xor") else 1)
        for d in self.m["ports"].values():
            if d["direction"] == "output":
                for b in d["bits"]:
                    if b in self.driver:
                        uses[self.driver[b][0]] = uses.get(self.driver[b][0], 0) + 1
        score = {}
        for (cn, port), e in self.memo.items():
            if port == "Y" and uses.get(cn, 0) > 1 and e.op not in ("const", "var", "pin", "slice") and e.w <= ir.WORD:
                n = len(atoms(e)) + (e.op in ("add", "sub", "mul", "div", "mod")) * 2
                if n > 1:
                    score[cn] = n * min(uses[cn], 8)
        return sorted(score, key=lambda c: (-score[c], c))

    def mem(self, name: str, c) -> Mem:
        P, con = c["parameters"], c["connections"]
        w, aw, size, first = _num(P["WIDTH"]), _num(P["ABITS"]), _num(P["SIZE"]), _num(P["OFFSET"])
        bits = P["INIT"][::-1].replace("x", "0") if isinstance(P["INIT"], str) else ""
        init = tuple(int((bits[i * w:(i + 1) * w] or "0")[::-1], 2) for i in range(size))
        if not _num(P["WR_PORTS"]):
            return Mem(name, size, w, ir.ZERO, ir.const(0, 1), ir.const(0, w), init)
        order, edge = self.edge(con["WR_CLK"][0], bool(_num(P["WR_CLK_POLARITY"])))
        en = self.later(self.bits(con["WR_EN"]), order)
        if any(ir.slice_(en, i, 1) is not ir.slice_(en, 0, 1) for i in range(w)):
            raise Unsupported(f"memory {name}: write enables for parts of a word")
        a = self.later(self.bits(con["WR_ADDR"]), order)
        if first:
            a = ir.arith("sub", a, ir.const(first, aw))
        en = ir.bitop("and", edge, ir.slice_(en, 0, 1))
        need = max(1, (size - 1).bit_length())
        if size < 1 << a.w:                      # an address past the end writes nothing
            en = ir.bitop("and", en, ir.lt(a, ir.const(size, a.w)))
        return Mem(name, size, w, en, ir.zext(a, need) if a.w > need else a,
                   self.later(self.bits(con["WR_DATA"]), order), init, order)


def merged(chip: Chip) -> Chip:
    """The chip with registers that are always equal made one."""
    group = {n: (r.w, r.init) for n, r in chip.regs.items() if n not in chip.prev.values()}
    while True:                                  # equal as long as their next values are, given what is equal so far
        first: dict = {}
        for n, g in group.items():
            first.setdefault(g, n)
        same = {ir.var(n, chip.regs[n].w): ir.var(first[g], chip.regs[n].w) for n, g in group.items() if first[g] != n}
        ids: dict = {}
        new = {}
        for n, g in group.items():
            new[n] = ids.setdefault((g, replace(chip.regs[n].next, same)), len(ids))
        if len(set(new.values())) == len(set(group.values())):
            break
        group = new
    if not same:
        return chip
    out = copy.copy(chip)
    gone = {v.a[0] for v in same}
    f = lambda e: replace(e, same)      # noqa: E731
    out.regs = {n: Reg(n, r.w, f(r.next), r.init, r.cell) for n, r in chip.regs.items() if n not in gone}
    out.mems = {n: Mem(n, m.size, m.w, f(m.wen), f(m.waddr), f(m.wdata), m.init, m.order) for n, m in chip.mems.items()}
    out.outputs = [(b, p, f(v), f(oe)) for b, p, v, oe in chip.outputs]
    out.defs = {n: f(e) for n, e in chip.defs.items()}
    return out


def packed(chip: Chip, keep=()) -> tuple[Chip, dict[str, list[str]]]:
    """The chip with one-bit registers that only copy (a pin, another such register) put into words:
    those that copy pins at the places of their pins, those that copy them at the same places of
    the next word. A stage of a synchroniser is then one word for all pins."""
    bank = "A" if sum(b == "A" for b, _ in chip.inputs.values()) >= sum(b == "B" for b, _ in chip.inputs.values()) else "B"
    where: dict[str, tuple[int, int]] = {}       # register -> (word, bit)
    taken: set = set()
    todo = {n: r for n, r in chip.regs.items() if r.w == 1 and n not in chip.prev.values() and n not in keep and r.next.op in ("pin", "var")}
    while todo:
        found = {}
        for n, r in todo.items():
            if r.next.op == "pin":
                b, p = chip.inputs[r.next.a[0]]
                found[n] = (1, p if b == bank else p + 8)
            elif r.next.a[0] in where:
                k, bit = where[r.next.a[0]]
                found[n] = (k + 1, bit)
        found = {n: at for n, at in found.items() if at not in taken}
        n = next(iter(found), None)
        if n is None:
            break
        where[n] = found[n]
        taken.add(found[n])
        del todo[n]
    words = {k: {bit: n for n, (j, bit) in where.items() if j == k} for k in sorted({k for k, _ in where.values()})}
    if sum(len(w) for w in words.values()) < 3:
        return chip, {}
    out = copy.copy(chip)
    size = {k: max(w) + 1 for k, w in words.items()}
    for k in sorted(size, reverse=True):         # a word that is copied is as wide as its copy
        if k + 1 in size:
            size[k] = max(size[k], size[k + 1])
    size = {k: max(size.values()) for k in size}
    name = {k: f"bits_{k}" for k in words}
    put = {ir.var(n, 1): ir.slice_(ir.var(name[k], size[k]), bit, 1) for n, (k, bit) in where.items()} if min(size.values()) > 1 else {}
    if not put:
        return chip, {}
    f = lambda e: replace(e, put)      # noqa: E731
    out.regs = {n: Reg(n, r.w, f(r.next), r.init, r.cell) for n, r in chip.regs.items() if n not in where}
    for k, w in words.items():
        init = sum(chip.regs[n].init << bit for bit, n in w.items())
        if k == 1:
            e = ir.cat(*[chip.regs[w[i]].next if i in w else ir.ZERO for i in range(size[k])])
        else:                                    # bits nobody reads come along
            e = ir.var(name[k - 1], size[k - 1])
        out.regs[name[k]] = Reg(name[k], size[k], e, init)
    out.mems = {n: Mem(n, m.size, m.w, f(m.wen), f(m.waddr), f(m.wdata), m.init, m.order) for n, m in chip.mems.items()}
    out.outputs = [(b, p, f(v), f(oe)) for b, p, v, oe in chip.outputs]
    out.defs = {n: f(e) for n, e in chip.defs.items()}
    return out, {name[k]: [w[i] for i in sorted(w)] for k, w in words.items()}


def read_chip(data: dict, spec: dict, name: str) -> Chip:
    chip = _Reader(data, spec, name).read()
    chip.source = (data, spec, name)
    if spec.get("reset"):                        # where a few clocks of reset, with every other input 0, leave the registers
        from .model import Model
        m = Model(_Reader(data, spec, name, in_reset=True).read())
        for _ in range(64):
            before = m.snapshot()
            m.step(0)
            if m.snapshot() == before:
                break
        for n, r in chip.regs.items():
            r.init = m.regs.get(n, r.init)
        for x, words in zip(m.chip.mems, m.memory):
            if x in chip.mems and any(words):
                chip.mems[x].init = tuple(words)
    return chip


def with_nets(chip: Chip, nets) -> Chip:
    """The same chip read again, these cells' outputs kept as values of their own."""
    data, spec, name = chip.source
    out = _Reader(data, spec, name, kept=nets).read()
    init = {r.cell: r.init for r in chip.regs.values() if r.cell}
    for r in out.regs.values():
        r.init = init.get(r.cell, r.init)
    for n, m in out.mems.items():
        m.init = chip.mems[n].init
    return out
