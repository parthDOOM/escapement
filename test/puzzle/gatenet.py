"""The puzzle chip's recovered gate netlist as a compiled, bit-parallel simulator.

The chip of the 2026 ASIC reverse-engineering puzzle was recovered from its GDS into a
flat netlist of Sky130 cells (`netlist_geometry.json`, `pin_nets_geometry.json`, in the
directory test/puzzle/fetch.sh builds, given by path; nothing of the puzzle is copied into
this repository).
This module turns that netlist into straight-line Python over integers: bit k of every
value is lane k, so one call simulates as many independent runs as there are lanes. It also
writes the same gates as plain Verilog for the formal check (`equiv_puzzle.sh`).

Cell functions come from the Sky130 functional models (`sky130_fd_sc_hd/cells/*/*.functional.v`,
Apache-2.0) in the same directory. Any statement in a model that is not a Verilog gate
primitive or the library's 2:1 mux UDP is refused, so a cell is never silently half-modelled.

Timing model (the one the puzzle's example VCD uses): every flip-flop is clocked by the root
`clk` (checked below: no flip-flop's D or reset cone contains the clock, and every CLK pin is
driven from `clk` through buffers only); inputs change while clk is low; RESET_B and SET_B act
at once (asynchronously) and win over the clock edge.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

GATES = {"and", "nand", "or", "nor", "xor", "xnor", "not", "buf", "pullup", "pulldown"}
MUX_UDP = "sky130_fd_sc_hd__udp_mux_2to1"
FLOPS = {"dfrtp": "RESET_B", "dfstp": "SET_B", "dfxtp": None}
PASSIVE = {"tapvpwrvgnd", "decap", "diode", "fill"}
POWER = {"VPWR", "VGND", "VPB", "VNB"}
INPUTS = ("clk", "rst_n", "enable", "I")
OUTPUTS = tuple(f"O[{i}]" for i in range(8)) + ("success",)
# The extraction leaves one leaf net, net_589, undriven. The published files do not decide its
# value (the example VCD is the same with either), so 0 is the default and `ties` sets the
# other (the tests and proofs run both).
DEFAULT_TIES = {"net_589": 0}


def family(cell: str) -> str:
    return cell.rsplit("__", 1)[1].rsplit("_", 1)[0]


def parse_model(path: Path) -> tuple[list[str], list[tuple[str, str, tuple[str, ...]]]]:
    """(output ports, gates) of one functional model; gates are (op, out, ins) in order."""
    src = re.sub(r"/\*.*?\*/|//[^\n]*", "", path.read_text())
    body = src[src.index("module "):src.index("endmodule")]
    outputs: list[str] = []
    gates: list[tuple[str, str, tuple[str, ...]]] = []
    for stmt in body.split(";")[1:]:          # [0] is the module header
        stmt = " ".join(stmt.split())
        if not stmt or stmt.startswith("`"):
            continue
        word = stmt.split()[0]
        if word == "output":
            outputs += [p.strip() for p in stmt[len("output"):].split(",")]
            continue
        if word in ("input", "wire", "supply0", "supply1", "reg"):
            continue
        m = re.fullmatch(r"(\S+)\s+\S+\s*\((.*)\)", stmt)
        if not m:
            raise ValueError(f"{path.name}: cannot read statement {stmt!r}")
        args = tuple(a.strip() for a in m.group(2).split(","))
        if m.group(1) in GATES:
            gates.append((m.group(1), args[0], args[1:]))
        elif m.group(1) == MUX_UDP and len(args) == 4:
            gates.append(("mux", args[0], args[1:]))     # (X, A0, A1, S)
        else:
            raise ValueError(f"{path.name}: unsupported instance {m.group(1)}")
    if not gates:
        raise ValueError(f"{path.name}: no logic")
    return outputs, gates


class GateNet:
    def __init__(self, repo: Path, netlist: str = "netlist_geometry.json",
                 pins: str = "pin_nets_geometry.json", ties: dict[str, int] | None = None):
        repo = Path(repo)
        self.pins = json.loads((repo / pins).read_text())
        cells = json.loads((repo / netlist).read_text())
        self.ties = dict(DEFAULT_TIES if ties is None else ties)
        models: dict[str, tuple[list[str], list]] = {}
        gates: list[tuple[str, str, tuple[str, ...]]] = []
        self.flops: list[tuple[str, str, str, str | None, str]] = []  # kind, inst, Q, D, ctrl
        clk_pins: set[str] = set()
        for c in cells:
            fam = family(c["cell"])
            if fam in PASSIVE:
                continue
            p = {k: v for k, v in c["pins"].items() if k not in POWER}
            if fam in FLOPS:
                ctrl = FLOPS[fam]
                self.flops.append((fam, c["inst"], p["Q"], p["D"], p.get(ctrl) if ctrl else None))
                clk_pins.add(p["CLK"])
                continue
            if c["cell"] not in models:
                f = repo / "sky130_fd_sc_hd" / "cells" / fam / f"{c['cell']}.functional.v"
                models[c["cell"]] = parse_model(f)
            outs, body = models[c["cell"]]
            local = lambda n: p[n] if n in p else f"{c['inst']}.{n}"  # noqa: E731
            for op, o, ins in body:
                gates.append((op, local(o), tuple(local(i) for i in ins)))
        self.driver = {o: (op, ins) for op, o, ins in gates}
        if len(self.driver) != len(gates):
            raise ValueError("a net has two drivers")
        sources = {self.pins[n] for n in INPUTS} | {q for _, _, q, _, _ in self.flops} | set(self.ties)
        for net in sources:
            if net in self.driver:
                raise ValueError(f"{net} is both a source and driven")
        # Topological order of the gates reachable from the nets anything observes.
        roots = [d for _, _, _, d, _ in self.flops] + [c for *_, c in self.flops if c]
        roots += [self.pins[n] for n in OUTPUTS]
        order: list[str] = []
        state: dict[str, int] = {}

        def visit(net: str) -> None:
            stack = [(net, False)]
            while stack:
                n, done = stack.pop()
                if done:
                    state[n] = 2
                    order.append(n)
                    continue
                if state.get(n) == 2 or n in sources:
                    continue
                if state.get(n) == 1:
                    raise ValueError(f"combinational loop through {n}")
                if n not in self.driver:
                    raise ValueError(f"undriven net {n} (add it to ties)")
                state[n] = 1
                stack.append((n, True))
                for i in self.driver[n][1]:
                    if state.get(i) != 2 and i not in sources:
                        stack.append((i, False))

        for r in roots:
            visit(r)
        self.order = order
        self._check_clocking(clk_pins)
        self._compile()

    def cone(self, net: str) -> set[str]:
        seen, todo = set(), [net]
        while todo:
            n = todo.pop()
            if n in seen:
                continue
            seen.add(n)
            if n in self.driver:
                todo += self.driver[n][1]
        return seen

    def _check_clocking(self, clk_pins: set[str]) -> None:
        clk = self.pins["clk"]
        for kind, inst, q, d, ctrl in self.flops:
            if clk in self.cone(d) or (ctrl and clk in self.cone(ctrl)):
                raise ValueError(f"{inst}: clock reaches D or reset")
            if ctrl and self.cone(ctrl) & {f[2] for f in self.flops}:
                raise ValueError(f"{inst}: reset depends on state")
        for net in clk_pins:
            n = net
            while n != clk:
                op, ins = self.driver.get(n, (None, ()))
                if op != "buf" or len(ins) != 1:
                    raise ValueError(f"clock pin net {net} is not a buffer chain from clk")
                n = ins[0]

    def _compile(self) -> None:
        """Generate `comb(v, M)`: v maps every source net to its lanes; fills in the rest."""
        name = {}
        lines = ["def comb(v, M):"]
        for i, net in enumerate(sorted({self.pins[n] for n in INPUTS} | set(self.ties)
                                       | {q for _, _, q, _, _ in self.flops})):
            name[net] = f"s{i}"
            lines.append(f"    s{i} = v[{net!r}]")
        for i, net in enumerate(self.order):
            op, ins = self.driver[net]
            a = [name[x] for x in ins]
            if op == "and":
                e = " & ".join(a)
            elif op == "nand":
                e = f"M ^ ({' & '.join(a)})"
            elif op == "or":
                e = " | ".join(a)
            elif op == "nor":
                e = f"M ^ ({' | '.join(a)})"
            elif op == "xor":
                e = " ^ ".join(a)
            elif op == "xnor":
                e = f"M ^ {' ^ '.join(a)}"
            elif op == "not":
                e = f"M ^ {a[0]}"
            elif op == "buf":
                e = a[0]
            elif op == "mux":
                e = f"({a[2]} & {a[1]}) | ((M ^ {a[2]}) & {a[0]})"
            elif op == "pullup":
                e = "M"
            else:
                e = "0"
            name[net] = f"g{i}"
            lines.append(f"    g{i} = {e}")
        want = sorted({d for _, _, _, d, _ in self.flops} | {c for *_, c in self.flops if c}
                      | {self.pins[n] for n in OUTPUTS})
        lines.append("    return {" + ", ".join(f"{n!r}: {name[n]}" for n in want) + "}")
        scope: dict = {}
        exec(compile("\n".join(lines), "<gatenet>", "exec"), scope)
        self.comb = scope["comb"]
        self.source_names = name

    def sim(self, lanes: int = 1, init: int = 0) -> "Sim":
        return Sim(self, lanes, init)

    def flop_order(self) -> list[str]:
        """Instance names of the flip-flops, in the order of to_verilog(expose=True)'s q
        port (q[0] first)."""
        return sorted((i for _, i, _, _, _ in self.flops), key=lambda n: int(n.split("_")[1]))

    def to_verilog(self, module: str = "puzzle_net", expose: bool = False) -> str:
        """The same gates as a flat Verilog module (ports clk, rst_n, enable, I, O, success;
        with `expose`, also q: every flip-flop's output, in flop_order())."""
        def ident(n: str) -> str:
            return "\\" + n + " " if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n) else n
        nq = len(self.flops)
        out = [f"module {module}(input clk, input rst_n, input enable, input I,",
               "  output [7:0] O, output success" + (f", output [{nq - 1}:0] q);" if expose else ");")]
        nets = set(self.order) | set(self.ties) | {q for _, _, q, _, _ in self.flops}
        for n in sorted(nets):
            kind = "reg" if n in {q for _, _, q, _, _ in self.flops} else "wire"
            out.append(f"  {kind} {ident(n)};")
        for pin in INPUTS:
            out.append(f"  wire {ident(self.pins[pin])} = {pin};")
        for n, v in sorted(self.ties.items()):
            out.append(f"  assign {ident(n)} = 1'b{v};")
        sym = {"and": "&", "or": "|", "xor": "^", "nand": "&", "nor": "|", "xnor": "^"}
        for n in self.order:
            op, ins = self.driver[n]
            a = [ident(x) for x in ins]
            if op in ("and", "or", "xor"):
                e = f" {sym[op]} ".join(a)
            elif op in ("nand", "nor", "xnor"):
                e = f"~({f' {sym[op]} '.join(a)})"
            elif op == "not":
                e = f"~{a[0]}"
            elif op == "buf":
                e = a[0]
            elif op == "mux":
                e = f"{a[2]} ? {a[1]} : {a[0]}"
            else:
                e = "1'b1" if op == "pullup" else "1'b0"
            out.append(f"  assign {ident(n)} = {e};")
        for kind, inst, q, d, ctrl in self.flops:
            if kind == "dfxtp":
                out.append(f"  always @(posedge clk) {ident(q)} <= {ident(d)};")
            else:
                val = "1'b0" if kind == "dfrtp" else "1'b1"
                out.append(f"  always @(posedge clk or negedge {ident(ctrl)}) "
                           f"if (!{ident(ctrl)}) {ident(q)} <= {val}; else {ident(q)} <= {ident(d)};")
        for i in range(8):
            out.append(f"  assign O[{i}] = {ident(self.pins[f'O[{i}]'])};")
        out.append(f"  assign success = {ident(self.pins['success'])};")
        if expose:
            qof = {i: q for _, i, q, _, _ in self.flops}
            for n, inst in enumerate(self.flop_order()):
                out.append(f"  assign q[{n}] = {ident(qof[inst])};")
        out.append("endmodule")
        return "\n".join(out) + "\n"


class Sim:
    """Bit-parallel run of the netlist. Values are lane masks (bit k = lane k)."""

    def __init__(self, net: GateNet, lanes: int, init: int):
        self.net, self.M = net, (1 << lanes) - 1
        self.q = {q: (self.M if init else 0) for _, _, q, _, _ in net.flops}
        self.inp = {n: 0 for n in INPUTS}
        self.v = self._eval()

    def _eval(self) -> dict[str, int]:
        v = dict(self.q)
        for n in INPUTS:
            v[self.net.pins[n]] = self.inp[n]
        for n, t in self.net.ties.items():
            v[n] = self.M if t else 0
        return self.net.comb(v, self.M)

    def _async(self) -> None:
        for _ in range(4):                      # resets do not depend on state (checked)
            changed = False
            for kind, _, q, _, ctrl in self.net.flops:
                if kind == "dfrtp":
                    new = self.q[q] & self.v[ctrl]
                elif kind == "dfstp":
                    new = self.q[q] | (self.M ^ self.v[ctrl])
                else:
                    continue
                if new != self.q[q]:
                    self.q[q], changed = new, True
            if not changed:
                return
            self.v = self._eval()

    def set(self, **inputs: int) -> None:
        """Change inputs (lane masks); a rising clk edge captures every flip-flop."""
        rising = "clk" in inputs and (self.M ^ self.inp["clk"]) & inputs["clk"]
        if rising and rising != self.M:
            raise ValueError("the clock must rise in every lane at once")
        for k, val in inputs.items():
            self.inp[k] = val & self.M
        self.v = self._eval()
        self._async()
        if rising:
            new = {}
            for kind, _, q, d, ctrl in self.net.flops:
                if kind == "dfrtp":
                    new[q] = self.v[d] & self.v[ctrl]
                elif kind == "dfstp":
                    new[q] = self.v[d] | (self.M ^ self.v[ctrl])
                else:
                    new[q] = self.v[d]
            self.q = new
            self.v = self._eval()

    def out(self, name: str) -> int:
        return self.v[self.net.pins[name]]

    def O(self, lane: int = 0) -> int:
        return sum(((self.out(f"O[{i}]") >> lane) & 1) << i for i in range(8))

    def success(self, lane: int = 0) -> int:
        return (self.out("success") >> lane) & 1

    def cycle(self, rst_n: int, enable: int, I: int) -> None:  # noqa: E741
        """One clock period as the VCD drives it: inputs change with clk low, then clk rises."""
        self.set(clk=0, rst_n=rst_n, enable=enable, I=I)
        self.set(clk=self.M)
