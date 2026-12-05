"""Strengthening for the puzzle-chip proof: which netlist flip-flop holds which register of
the reference model, found by simulation and written as Verilog for the miter to assert.

    python3 correspondence.py PUZZLE_REPO FLOAT OUT.vh

Plain PDR does not find the relation between the two designs' states by itself, so the
miter asserts it alongside the outputs: every flip-flop of the netlist equals one register
bit of the model (or its complement) on every step after the first. The pairing comes from
simulation here and is a hypothesis only; the proof checks it, and a wrong pair fails the
proof rather than weakening it. Proving outputs-equal AND pairs-equal proves outputs-equal.

The eight flip-flops with no partner in the model (the CRC of the board, from which the chip
decodes its success text) are related in part C only, where the board is the solution: there
they follow a table indexed by the number of cells taken, then by the reply's byte, again
taken from simulation and checked by the proof.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "sw"))
from gatenet import GateNet  # noqa: E402
from stimuli import frame, near_misses, random_raw, solution, count_correct_boards  # noqa: E402
from escmodels.starchip import CELLS, N, REGIONS  # noqa: E402

# starchip_ref.v's dbg port, most significant first (name, width)
DBG = [("r", 4), ("c", 4), ("done", 1), ("last", 12), ("rowc", 2), ("colc", 22), ("regc", 22),
       ("rows_bad", 1), ("touch", 1), ("ones", 7), ("replying", 1), ("succ", 1),
       ("touch_rep", 1), ("b", 4)]
DBG_W = sum(w for _, w in DBG)


def dbg_bits() -> list[str]:
    """Name of each dbg bit, dbg[0] first."""
    names = []
    for name, w in reversed(DBG):
        names += [f"{name}[{i}]" if w > 1 else name for i in range(w)]
    return names


class RefMirror:
    """starchip_ref.v's registers, step by step (one step = one clock cycle, rst_n acting
    within its step as async2sync makes it)."""

    def __init__(self) -> None:
        self.reset()
        self.b = 0

    def reset(self) -> None:
        self.r = self.c = 0
        self.done = 0
        self.last = 0
        self.rowc = 0
        self.colc = [0] * N
        self.regc = [0] * N
        self.rows_bad = self.touch = 0
        self.ones = 0
        self.replying = self.succ = self.touch_rep = 0

    def step(self, rst: int, en: int, i: int) -> None:
        if not rst:
            self.reset()
            self.b = 0
            return
        b_next = 0 if not self.replying else min(self.b + 1, 15)
        inc = lambda x: min(x + 1, 3)  # noqa: E731
        all_two = (not self.rows_bad and all(x == 2 for x in self.colc)
                   and all(x == 2 for x in self.regc))
        if self.done and not self.replying:
            self.replying = 1
            self.succ = int(all_two and not self.touch)
            self.touch_rep = int(all_two and self.touch)
        elif not self.replying and en and not self.done:
            r, c = self.r, self.c
            last = self.last
            if i:
                self.colc[c] = inc(self.colc[c])
                self.regc[REGIONS[r][c]] = inc(self.regc[REGIONS[r][c]])
                if ((c != 0 and last & 1) or (r != 0 and last >> 10 & 1)
                        or (r != 0 and c != 10 and last >> 9 & 1)
                        or (r != 0 and c != 0 and last >> 11 & 1)):
                    self.touch = 1
                self.ones += 1
            self.last = ((last << 1) | i) & 0xFFF
            rowc_new = inc(self.rowc) if i else self.rowc
            if c == 10:
                if rowc_new != 2:
                    self.rows_bad = 1
                self.rowc = 0
                self.c = 0
                if r == 10:
                    self.r = 0
                    self.done = 1
                else:
                    self.r = r + 1
            else:
                self.rowc = rowc_new
                self.c = c + 1
        self.b = b_next

    def dbg(self) -> int:
        fields = {"r": self.r, "c": self.c, "done": self.done, "last": self.last,
                  "rowc": self.rowc,
                  "colc": sum(v << (2 * q) for q, v in enumerate(self.colc)),
                  "regc": sum(v << (2 * g) for g, v in enumerate(self.regc)),
                  "rows_bad": self.rows_bad, "touch": self.touch, "ones": self.ones,
                  "replying": self.replying, "succ": self.succ, "touch_rep": self.touch_rep,
                  "b": self.b}
        v = 0
        for name, w in DBG:
            v = (v << w) | (fields[name] & ((1 << w) - 1))
        return v


def runs(seed: int = 1):
    rng = random.Random(seed)
    sol = solution()
    boards = near_misses(rng, 60) + count_correct_boards(rng, 20, touching=True, tries=300000)
    boards += [sol, [0] * CELLS, [1] * CELLS]
    boards += [[int(rng.random() < p) for _ in range(CELLS)] for p in (0.02, 0.2, 0.5, 0.9, 0.99)
               for _ in range(12)]
    seqs = [frame(b, rng, idle=rng.randrange(3), gaps=rng.choice((0, 0.2)), post=20) for b in boards]
    seqs += [random_raw(rng, 400) for _ in range(60)]
    seqs += [frame(sol, post=5) + frame(sol, post=20), frame(sol[:60], post=0) + frame(sol)]
    return seqs


def pairing(net: GateNet, seqs) -> dict[str, tuple[int, int] | None]:
    """flop instance -> (dbg bit, complement) holding on every step after the first, or
    (-1, v) for a flip-flop that is the constant v."""
    order = net.flop_order()
    qof = {i: q for _, i, q, _, _ in net.flops}
    cand = {i: {(b, p) for b in range(-1, DBG_W) for p in (0, 1)} for i in order}
    for seq in seqs:
        sim, ref = net.sim(), RefMirror()
        for t, (r, e, i) in enumerate(seq):
            sim.cycle(r, e, i)
            ref.step(r, e, i)
            if t == 0:
                continue
            d = ref.dbg()
            for inst in order:
                v = sim.q[qof[inst]] & 1
                cand[inst] = {(b, p) for b, p in cand[inst]
                              if (p == v if b < 0 else ((d >> b) & 1) ^ p == v)}
    out = {}
    for inst in order:
        c = sorted(cand[inst], key=lambda bp: (bp[0] < 0, bp))   # a register before a constant
        out[inst] = c[0] if c else None
    return out


def crc_tables(net: GateNet, crc: list[str]):
    """The CRC flip-flops along the solution: after n cells (n = 0..121), and while the
    reply shows byte b (b = 0..15)."""
    qof = {i: q for _, i, q, _, _ in net.flops}
    sol = solution()
    sim = net.sim()
    for _ in range(2):
        sim.cycle(0, 0, 0)
    val = lambda: sum((sim.q[qof[i]] & 1) << k for k, i in enumerate(crc))  # noqa: E731
    after = [val()]
    for bit in sol:
        sim.cycle(1, 1, bit)
        after.append(val())
    sim.cycle(1, 0, 0)                  # the verdict edge: byte 0 shows
    reply = [val()]
    for _ in range(20):
        sim.cycle(1, 0, 0)
        reply.append(val())
    return after, reply[:16]


def ref_table() -> list[int]:
    """The model's dbg along the solution: after n cells, n = 0..121 (from a reset)."""
    ref = RefMirror()
    ref.step(0, 0, 0)
    want = [ref.dbg()]
    for bit in solution():
        ref.step(1, 1, bit)
        want.append(ref.dbg())
    return want


def main() -> None:
    repo, flt, out = sys.argv[1], int(sys.argv[2]), Path(sys.argv[3])
    net = GateNet(repo, ties={"net_589": flt})
    names = dbg_bits()
    # the part C lines below read dbg[6] as replying and dbg[3:0] as b
    assert names[6] == "replying" and names[0] == "b[0]", (names[6], names[0])
    pairs = pairing(net, runs())
    order = net.flop_order()
    unpaired = [i for i in order if pairs[i] is None]
    lines = ["// generated by test/puzzle/correspondence.py: netlist flip-flop = model register",
             f"// {len(order) - len(unpaired)} paired, unpaired: {' '.join(unpaired)}"]
    terms = []
    for n, inst in enumerate(order):
        if pairs[inst] is None:
            continue
        b, p = pairs[inst]
        if b < 0:
            terms.append(f"(q[{n}] == 1'b{p})")
            lines.append(f"//   q[{n}] {inst} = constant {p}")
            continue
        terms.append(f"(q[{n}] == {'~' if p else ''}dbg[{b}])")
        lines.append(f"//   q[{n}] {inst} = {'~' if p else ''}{names[b]}")
    lines.append("wire pairs_ok = " + "\n    & ".join(terms) + ";")
    crc = unpaired
    if len(crc) != 8:
        raise SystemExit(f"expected the 8 CRC flip-flops unpaired, got {crc}")
    after, reply = crc_tables(net, crc)
    idx = [order.index(i) for i in crc]
    crcv = "{" + ", ".join(f"q[{n}]" for n in reversed(idx)) + "}"
    lines.append("`ifdef PART_C")
    lines.append(f"// part C: the unpaired flip-flops along the solution, {crcv}")
    lines.append(f"wire [{len(crc) - 1}:0] crc_net = {crcv};")
    lines.append(f"reg [{len(crc) - 1}:0] crc_want;")
    lines.append("always @* begin")
    lines.append("  crc_want = 0;")
    lines.append("  if (!dbg[6]) case (n)    // dbg[6] = replying")
    for k, v in enumerate(after):
        lines.append(f"    7'd{k}: crc_want = {len(crc)}'d{v};")
    lines.append("  endcase else case (dbg[3:0])    // dbg[3:0] = b, the byte shown")
    for k in range(16):
        lines.append(f"    4'd{k}: crc_want = {len(crc)}'d{reply[k]};")
    lines.append("  endcase")
    lines.append("end")
    want = ref_table()
    lines.append("// part C: the model's registers along the solution after n cells (the reply's")
    lines.append("// flags and byte counter, dbg[6:0], aside); during the reply n stays 121")
    lines.append(f"reg [{DBG_W - 1}:7] ref_want;")
    lines.append("always @* begin")
    lines.append("  ref_want = 0;")
    lines.append("  case (n)")
    for k, v in enumerate(want):
        lines.append(f"    7'd{k}: ref_want = {DBG_W - 7}'h{v >> 7:x};")
    lines.append("  endcase")
    lines.append("end")
    lines.append("wire ref_ok = n <= 7'd121 && dbg[" + str(DBG_W - 1)
                 + ":7] == ref_want && (!dbg[6] || dbg[5:4] == 2'b10);")
    lines.append("`endif")
    out.write_text("\n".join(lines) + "\n", newline="\n")
    print(f"pairs: {len(order) - len(unpaired)} of {len(order)}; unpaired {unpaired}")


if __name__ == "__main__":
    main()
