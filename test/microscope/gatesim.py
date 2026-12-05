"""A bit-parallel, cycle-based simulator of the chip's gate netlist (test/microscope).

The netlist is the one formal/gds_netlist.py reads back from the GDS (`extract`): every
placed cell with its type, its lower-left corner in micrometres and its pins' nets. Each net
holds a Python integer whose bit i is the net's value in experiment (lane) i, so one pass
over the cells simulates up to `lanes` copies of the chip at once, as the puzzle solution's
silicon microscope did for its chip.

Cell functions come from the standard-cell Liberty file (`function` attributes), not from
cell names. The sequential cells are three, and the clock reaches them in three ways only,
which the constructor checks rather than assumes:
  - sg13cmos5l_dfrbpq: a flip-flop with active-low reset, on `clk`, on `clk` inverted (the
    pin samples taken at the falling edge), or on a gated clock;
  - sg13cmos5l_dllrq: the enable latch of a clock gate, transparent while `clk` is low; its Q
    and `clk` meet in an and2 whose output is the gated clock (src/esc_greg.v);
  - sg13cmos5l_dlhrq: a storage latch (D-40) on a gated clock, transparent while it is high.
The two SRAM macros run on `clk`, with the vendored behavioural model's semantics (masked
write, write-through read, the read register held otherwise); their BIST ports are tied off.

One call to cycle() is one clock period: the inputs for this period are applied during the
low phase, the clock gates' latches follow their enables, the rising edge updates the
flip-flops and SRAMs (from values settled before it), the latches on enabled gated clocks
copy their inputs during the high phase, the outputs are sampled, and the falling edge
updates the inverted-clock flip-flops. An asynchronous reset (RESET_B low) clears a cell's
lanes whenever it is low.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

FLOP, ICG_LATCH, LATCH = "sg13cmos5l_dfrbpq", "sg13cmos5l_dllrq", "sg13cmos5l_dlhrq"
POWER = {"VDD", "VSS", "VDD!", "VSS!", "VDDARRAY!"}
PASS = re.compile(r"sg13cmos5l_(buf|dlygate)")
INV = re.compile(r"sg13cmos5l_inv")
TIES = {"sg13cmos5l_tiehi": ("L_HI", 1), "sg13cmos5l_tielo": ("L_LO", 0)}
PROGRAM_STORE, TAPE = "RM_IHPSG13_1P_1024x32_c2_bm_bist", "RM_IHPSG13_1P_256x32_c2_bm_bist"


def liberty_functions(path) -> dict:
    """{cell: {output pin: function}} from a Liberty file."""
    src = Path(path).read_text()
    out = {}
    for m in re.finditer(r'\n\s*cell\s*\(\s*"?(\w+)"?\s*\)\s*\{', src):
        body = _block(src, m.end())
        fns = {}
        for pm in re.finditer(r'\bpin\s*\(\s*"?(\w+)"?\s*\)\s*\{', body):
            f = re.search(r'\bfunction\s*:\s*"([^"]*)"', _block(body, pm.end()))
            if f:
                fns[pm.group(1)] = f.group(1)
        out[m.group(1)] = fns
    return out


def _block(text, start):
    depth, i = 1, start
    while depth:
        depth += (text[i] == "{") - (text[i] == "}")
        i += 1
    return text[start:i]


def _py(function: str, pin_expr) -> str:
    """A Liberty Boolean function as a Python expression over lane integers."""
    out = []
    for tok in re.findall(r"[A-Za-z_]\w*|[!*+^&|()]|\s+|[01]", function):
        if tok.isspace():
            continue
        if tok in ("!",):
            out.append("~")
        elif tok in ("*", "&"):
            out.append("&")
        elif tok in ("+", "|"):
            out.append("|")
        elif tok in ("^", "(", ")"):
            out.append(tok)
        elif tok == "1":
            out.append("M")
        elif tok == "0":
            out.append("0")
        else:
            out.append(pin_expr(tok))
    return " ".join(out)


class GateSim:
    def __init__(self, extracted, liberty, lanes=64):
        ext = json.loads(Path(extracted).read_text()) if not isinstance(extracted, dict) else extracted
        self.cells = cells = ext["cells"]
        self.lanes, self.M = lanes, (1 << lanes) - 1
        fns = liberty_functions(liberty)
        self.net = {}
        net = self.netid
        drivers = {}
        for k, c in enumerate(cells):
            for p, n in c["pins"].items():
                if n is None or p in POWER:
                    continue
                if p in fns.get(c["ref"], {}) or p in ("Q",) or p.startswith("A_DOUT") or c["ref"] in TIES:
                    drivers[n] = (k, p)
        self.drivers = drivers

        def source(n):
            """(net, inverted) back through buffers and inverters."""
            inv = False
            while n in drivers:
                k, p = drivers[n]
                r = cells[k]["ref"]
                if PASS.match(r):
                    n = cells[k]["pins"]["A"]
                elif INV.match(r):
                    n, inv = cells[k]["pins"]["A"], not inv
                else:
                    break
            return n, inv

        # clock gates: and2(clk, Q of a dllrq on clk)
        self.icg = []          # (D net, Q net, RESET_B net)
        icg_of_q = {}
        for k, c in enumerate(cells):
            if c["ref"].startswith(ICG_LATCH):
                g, inv = source(c["pins"]["GATE_N"])
                if g != "clk" or inv:
                    raise ValueError(f"clock-gate latch not on clk at {c['ll']}")
                icg_of_q[c["pins"]["Q"]] = len(self.icg)
                self.icg.append((net(c["pins"]["D"]), net(c["pins"]["Q"]), net(c["pins"]["RESET_B"])))

        def clock_class(n):
            """('clk', inverted) or ('gate', index) for a clock pin's net."""
            s, inv = source(n)
            if s == "clk":
                return ("clk", inv)
            if s not in drivers:
                raise ValueError(f"unknown clock: net {s} is not clk and has no driver")
            k, p = drivers[s]
            c = cells[k]
            if not c["ref"].startswith("sg13cmos5l_and2") or inv:
                raise ValueError(f"unknown clock: {c['ref']} at {c['ll']}")
            a = [source(c["pins"][x]) for x in ("A", "B")]
            q = [x for x, i in a if x in icg_of_q and not i]
            if len(q) != 1 or ("clk", False) not in a:
                raise ValueError(f"clock and2 is not a gate at {c['ll']}")
            return ("gate", icg_of_q[q[0]])

        self.flops = {"rise": [], "fall": []}     # (D, Q, RESET_B, gate or None, cell index)
        self.latches = []                         # (D, Q, RESET_B, gate, cell index)
        self.srams = []
        self.const = []                           # (net, value) of the tie cells
        comb = []
        for k, c in enumerate(cells):
            r, pins = c["ref"], c["pins"]
            if not any(p not in POWER for p in pins):
                continue                          # fill, decap, tap, antenna
            if r.startswith(FLOP):
                cls = clock_class(pins["CLK"])
                e = (net(pins["D"]), net(pins["Q"]), net(pins["RESET_B"]),
                     cls[1] if cls[0] == "gate" else None, k)
                self.flops["fall" if cls == ("clk", True) else "rise"].append(e)
            elif r.startswith(LATCH):
                cls = clock_class(pins["GATE"])
                if cls[0] != "gate":
                    raise ValueError(f"storage latch not on a gated clock at {c['ll']}")
                self.latches.append((net(pins["D"]), net(pins["Q"]), net(pins["RESET_B"]), cls[1], k))
            elif r.startswith(ICG_LATCH):
                continue
            elif r in TIES:
                pin, val = TIES[r]
                if pins.get(pin) is not None:
                    self.const.append((net(pins[pin]), val))
            elif r in (PROGRAM_STORE, TAPE):
                self.srams.append(_Sram(self, r, pins, k))
            elif fns.get(r):
                comb.append(k)
            elif re.match(r"sg13cmos5l_(antenna|fill|decap|tap)", r):
                continue                          # a diode or filler on a net: no logic
            else:
                raise ValueError(f"no function for {r}")
        self.inputs = {p: net(p) for p in ext["ports"] if re.match(r"(clk|ena|rst_n|ui_in|uio_in)", p)}
        self.outputs = {p: net(p) for p in ext["ports"] if re.match(r"(uo_out|uio_out|uio_oe)", p)}
        self._compile(comb, fns)
        self.v = [0] * len(self.net)
        for n, val in self.const:
            self.v[n] = self.M if val else 0
        self.state_cells = {e[4]: e[1] for e in self.flops["rise"] + self.flops["fall"] + self.latches}

    def netid(self, name):
        if name not in self.net:
            self.net[name] = len(self.net)
        return self.net[name]

    def _compile(self, comb, fns):
        """Levelise the combinational cells and generate one straight-line function."""
        cells = self.cells
        out_of = {}
        for k in comb:
            for p in fns[cells[k]["ref"]]:
                n = cells[k]["pins"].get(p)
                if n is not None:
                    out_of[n] = k
        deps = {k: {out_of[n] for p, n in cells[k]["pins"].items()
                    if p not in POWER and p not in fns[cells[k]["ref"]] and n in out_of} for k in comb}
        order, users = [], defaultdict(list)
        for k, ds in deps.items():
            for d in ds:
                users[d].append(k)
        indeg = {k: len(ds) for k, ds in deps.items()}
        ready = [k for k in comb if not indeg[k]]
        while ready:
            k = ready.pop()
            order.append(k)
            for u in users[k]:
                indeg[u] -= 1
                if not indeg[u]:
                    ready.append(u)
        if len(order) != len(comb):
            raise ValueError(f"combinational loop: {len(comb) - len(order)} cells")
        lines = ["def comb(v, M):"]
        for k in order:
            c = cells[k]
            for p, f in fns[c["ref"]].items():
                o = c["pins"].get(p)
                if o is None:
                    continue
                expr = _py(f, lambda pin, c=c: f"v[{self.netid(c['pins'][pin])}]")
                lines.append(f" v[{self.netid(o)}] = ({expr}) & M")
        lines.append(" return v")
        ns = {}
        exec(compile("\n".join(lines), "<gatesim comb>", "exec"), ns)
        self.comb = ns["comb"]
        self.n_comb = len(order)

    # ---- running ---------------------------------------------------------------------------

    def _eval(self):
        self.comb(self.v, self.M)

    def _reset(self, elems):
        """Clear the lanes of every element whose RESET_B is low; True if any changed."""
        v, changed = self.v, False
        for e in elems:
            rb = v[e[2]]
            if rb != self.M:
                q = v[e[1]] & rb
                if q != v[e[1]]:
                    v[e[1]] = q
                    changed = True
        return changed

    def cycle(self, ins: dict) -> dict:
        """One clock period with `ins` ({port: lane int}) applied in its low phase. Returns
        {port: lane int} sampled before the falling edge."""
        v, M = self.v, self.M
        for p, x in ins.items():
            v[self.inputs[p]] = x
        v[self.inputs["clk"]] = 0
        self._eval()
        seq = self.flops["rise"] + self.flops["fall"] + self.latches
        if self._reset(seq):
            self._eval()
        for d, q, rb, *_ in self.icg:                 # transparent while clk is low
            v[q] = v[d] & v[rb]
        en = [v[q] for _, q, _ in self.icg]
        # rising edge: flip-flops and SRAMs from the settled low-phase values
        new = [(q, (v[d] & (M if g is None else en[g])) | (v[q] & ~(M if g is None else en[g]) & M))
               for d, q, rb, g, _ in self.flops["rise"]]
        mem = [s.edge() for s in self.srams]
        for q, x in new:
            v[q] = x
        for s, upd in zip(self.srams, mem):
            s.commit(upd)
        self._reset(self.flops["rise"])
        v[self.inputs["clk"]] = M
        self._eval()
        for _ in range(4):                             # high phase: latches on enabled gates
            changed = False
            for d, q, rb, g, _ in self.latches:
                e = en[g]
                if e:
                    x = ((v[d] & e) | (v[q] & ~e)) & v[rb] & M
                    if x != v[q]:
                        v[q], changed = x, True
            if not changed:
                break
            self._eval()
        else:
            raise RuntimeError("latches did not settle in the high phase")
        outs = {p: v[n] for p, n in self.outputs.items()}
        for d, q, rb, g, _ in self.flops["fall"]:      # falling edge
            v[q] = v[d] & v[rb]
        return outs

    def state(self) -> dict:
        """{cell index: lane int} of every flip-flop and storage latch."""
        return {k: self.v[q] for k, q in self.state_cells.items()}

    def sram(self, ref) -> "_Sram":
        return next(s for s in self.srams if s.ref == ref)


class _Sram:
    """One SRAM macro, bit-parallel: each word is 32 lane integers (bit planes)."""

    def __init__(self, sim, ref, pins, k):
        self.sim, self.ref, self.k = sim, ref, k
        n = sim.netid
        bus = lambda name: [n(pins[f"{name}<{i}>"]) for i in range(32 if name != "A_ADDR" else self._abits(pins))]  # noqa: E731
        self.addr, self.din, self.bm, self.dout = bus("A_ADDR"), bus("A_DIN"), bus("A_BM"), bus("A_DOUT")
        self.men, self.wen, self.ren = n(pins["A_MEN"]), n(pins["A_WEN"]), n(pins["A_REN"])
        self.words = 1 << len(self.addr)
        self.mem = defaultdict(lambda: [0] * 32)

    @staticmethod
    def _abits(pins):
        return sum(1 for p in pins if re.fullmatch(r"A_ADDR<\d+>", p))

    def _lanes_by_addr(self):
        v, M = self.sim.v, self.sim.M
        bits = [v[a] for a in self.addr]
        if all(b in (0, M) for b in bits):
            return [(sum(1 << i for i, b in enumerate(bits) if b), M)]
        groups = defaultdict(int)
        for lane in range(self.sim.lanes):
            a = sum(((b >> lane) & 1) << i for i, b in enumerate(bits))
            groups[a] |= 1 << lane
        return list(groups.items())

    def edge(self):
        """The update at a rising edge, from the current (pre-edge) values."""
        v, M = self.sim.v, self.sim.M
        men = v[self.men]
        w, r = men & v[self.wen], men & v[self.ren]
        if not (w | r):
            return None
        din = [v[x] for x in self.din]
        bm = [v[x] for x in self.bm]
        writes, reads = [], []
        for a, lanes in self._lanes_by_addr():
            old = self.mem[a]
            wl = w & lanes
            neww = [((o & ~(b & wl)) | (d & b & wl)) & M for o, d, b in zip(old, din, bm)] if wl else old
            if wl:
                writes.append((a, neww))
            if r & lanes:
                reads.append((r & lanes, neww))
        return writes, reads

    def commit(self, upd):
        if upd is None:
            return
        v, M = self.sim.v, self.sim.M
        writes, reads = upd
        for a, words in writes:
            self.mem[a] = words
        for lanes, words in reads:
            for x, wv in zip(self.dout, words):
                v[x] = (v[x] & ~lanes & M) | (wv & lanes)

    def load(self, addr, word, lanes=None):
        """Back-door write of one 32-bit word into `lanes` (default all)."""
        M = self.sim.M
        lanes = M if lanes is None else lanes
        old = self.mem[addr]
        self.mem[addr] = [(o & ~lanes & M) | (lanes if (word >> i) & 1 else 0) for i, o in enumerate(old)]
