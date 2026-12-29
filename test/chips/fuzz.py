"""Random small designs in Verilog, to test the translator on logic nobody chose.

    python test/chips/fuzz.py DIR N [SEED]          writes DIR/fNNNN/src/design.v
    python test/chips/fuzz.py keep N SEED YOSYS [FILE]  writes random.json.gz, or FILE: N of them for sw/tests/test_escrtl.py and
                                                    test/cosim, each with its netlist, a list of inputs and what Icarus says,
                                                    and those of FOUND
    python test/chips/fuzz.py hunt N SEED YOSYS [SECONDS]  N new designs on all cores, each as up to six programs, on the simulator
                                                    against the netlist's model; prints every program that differs

Each has a clock, a reset or none, up to eight inputs and up to eight outputs, a few registers of
random widths with ifs, cases, arithmetic, shifts, comparisons (signed ones too), sometimes a small
memory, a table, a clock divided from the first one, or a register that a pin clocks.
"""

from __future__ import annotations

import random
import re
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
FOUND = (930181, 2300018, 5500220)               # each showed a fault in the translator


class Design:
    def __init__(self, seed: int):
        self.r = r = random.Random(seed)
        self.n_in, self.n_out = r.randrange(1, 9), r.randrange(1, 9)
        self.regs = {f"r{i}": r.choice((1, 1, 1, 2, 3, 4, 4, 5, 7, 8, 8, 8, 10, 12, 16, 16, 17, 20, 24, 28, 32, 33, 40)) for i in range(r.randrange(1, 9))}
        self.wires: dict[str, int] = {}
        self.mem = (r.choice((2, 4, 8, 8, 16)), r.choice((1, 4, 8, 8, 12))) if r.random() < 0.2 else None
        self.deep = r.choice((1, 2, 2, 3))
        self.only: list[str] = []

    def names(self):
        if self.only:                            # what changes with the clock is no data for a clock made from it
            return [(n, self.regs[n]) for n in self.only] + [("in", self.n_in)]
        return [*self.regs.items(), *self.wires.items(), ("in", self.n_in)]

    def bit(self, d: int) -> str:
        r = self.r
        k = r.random()
        if d <= 0 or k < 0.3:
            n, w = r.choice(self.names())
            return n if w == 1 else f"{n}[{r.randrange(w)}]"
        if k < 0.55:
            a, w = self.word(d - 1)
            b = self.const(w) if r.random() < 0.7 else self.fit(*self.word(d - 1), w)
            op = r.choice(("==", "==", "!=", "<", ">=", ">", "<="))
            if r.random() < 0.15 and w > 1:
                return f"($signed({a}) {op} $signed({b}))"
            return f"({a} {op} {b})"
        if k < 0.65:
            return f"({r.choice('&|^')}{self.name()[0]})"
        if k < 0.75:
            return f"(!{self.bit(d - 1)})"
        return f"({self.bit(d - 1)} {r.choice(('&&', '||', '^', '&', '|'))} {self.bit(d - 1)})"

    def name(self) -> tuple[str, int]:
        return self.r.choice(self.names())

    def const(self, w: int) -> str:
        r = self.r
        v = r.choice((r.getrandbits(w), r.getrandbits(min(w, 3)), (1 << w) - 1, 1 << w - 1, 0)) & (1 << w) - 1
        return f"{w}'d{v}"

    @staticmethod
    def fit(a: str, w: int, want: int) -> str:
        return a if w == want else f"{{{want - w}'d0, {a}}}" if w < want else f"cut{want}({a})"

    def word(self, d: int) -> tuple[str, int]:
        r = self.r
        k = r.random()
        if self.only and 0.25 <= k < 0.33:
            k = 0.9
        if d <= 0 or k < 0.25:
            n, w = self.name()
            if w > 2 and r.random() < 0.4:
                lo = r.randrange(w - 1)
                hi = r.randrange(lo + 1, w)
                return f"{n}[{hi}:{lo}]", hi - lo + 1
            return n, w
        if k < 0.33 and self.mem:
            w = self.mem[1]
            return f"m[idx({self.word(0)[0]})]", w
        a, w = self.word(d - 1)
        if k < 0.62:
            b = self.const(w) if r.random() < 0.5 else self.fit(*self.word(d - 1), w)
            op = r.choice(("+", "+", "-", "&", "|", "^", "*" if w <= 8 else "+"))
            if r.random() < 0.08 and w <= 12:
                op, b = r.choice("/%"), f"{w}'d{r.randrange(1, 1 << w)}"
            return f"trim{w}({a} {op} {b})", w
        if k < 0.72:
            s = r.choice(("<<", ">>", ">>>"))
            by = str(r.randrange(w + 1)) if r.random() < 0.5 else self.fit(*self.word(0), 3)
            return (f"trim{w}($signed({a}) >>> {by})" if s == ">>>" else f"trim{w}({a} {s} {by})"), w
        if k < 0.85:
            b, bw = self.word(d - 1)
            if w + bw <= 40:
                return f"{{{a}, {b}}}", w + bw
        b = self.fit(*self.word(d - 1), w)
        return f"({self.bit(d - 1)} ? {a} : {b})", w

    def to(self, w: int, d: int) -> str:
        return self.fit(*self.word(d), w)

    def body(self, targets: list[str], d: int, ind: str) -> list[str]:
        r, L = self.r, []
        for _ in range(r.randrange(1, 4)):
            k = r.random()
            t = r.choice(targets)
            w = self.regs[t]
            if d > 0 and k < 0.4:
                L += [f"{ind}if ({self.bit(self.deep)}) begin", *self.body(targets, d - 1, ind + "  "), f"{ind}end"]
                if r.random() < 0.6:
                    L += [f"{ind}else begin", *self.body(targets, d - 1, ind + "  "), f"{ind}end"]
            elif d > 0 and k < 0.52:
                n, sw = self.name()
                sel = n if sw <= 4 else f"{n}[3:0]"
                sw = min(sw, 4)
                L.append(f"{ind}case ({sel})")
                for v in r.sample(range(1 << sw), min(1 << sw, r.randrange(1, 7))):
                    L += [f"{ind}  {sw}'d{v}: begin", *self.body(targets, d - 1, ind + "    "), f"{ind}  end"]
                if r.random() < 0.6:
                    L += [f"{ind}  default: begin", *self.body(targets, 0, ind + "    "), f"{ind}  end"]
                L.append(f"{ind}endcase")
            elif k < 0.6 and w > 1:
                L.append(f"{ind}{t} <= {{{t}[{w - 2}:0], {self.bit(1)}}};")
            elif k < 0.75:
                L.append(f"{ind}{t} <= {t} {r.choice('+-')} {w}'d1;")
            else:
                L.append(f"{ind}{t} <= {self.to(w, self.deep)};")
        return L

    def text(self) -> str:
        r = self.r
        L = []
        names = list(self.regs)
        for i in range(r.randrange(3)):
            w = r.choice((1, 4, 8, 12))
            L.append(f"  wire [{w - 1}:0] w{i} = {self.to(w, self.deep)};")
            self.wires[f"w{i}"] = w
        reset = r.random() < 0.8
        asyn = r.random() < 0.5
        start = {n: r.getrandbits(w) if r.random() < 0.3 else 0 for n, w in self.regs.items()}
        groups = [names]
        clocks = ["posedge clk"]
        if len(names) > 2 and r.random() < 0.3:  # some registers on another clock
            k = r.randrange(1, len(names))
            groups = [names[:k], names[k:]]
            clocks.append(r.choice(("negedge clk", "posedge slow", "posedge pclk", "negedge pclk")))
        for g, c in zip(groups, clocks):
            edge = f"@({c}{' or negedge rst_n' if reset and asyn else ''})"
            L.append(f"  always {edge}")
            if reset:
                L += ["    if (!rst_n) begin", *[f"      {n} <= {self.regs[n]}'d{start[n]};" for n in g], "    end else begin"]
            else:
                L.append("    begin")
            self.only = g if c == "posedge slow" else []
            L += self.body(g, r.choice((1, 2, 2, 3)), "      ")
            self.only = []
            L.append("    end")
        if self.mem:
            n, w = self.mem
            L += [f"  always @(posedge clk) if ({self.bit(1)}) m[idx({self.word(0)[0]})] <= {self.to(w, 1)};"]
        outs = [self.bit(r.choice((0, 0, 1, 2))) for _ in range(self.n_out)]
        H = ["`default_nettype none", "module design_top (input wire clk, input wire rst_n, input wire pclk,",
             f"  input wire [{self.n_in - 1}:0] in, output wire [{self.n_out - 1}:0] out);"]
        H += [f"  reg [{w - 1}:0] {n};" for n, w in self.regs.items()]
        text = "\n".join(L)
        if "posedge slow" in text:
            H += ["  reg [1:0] div;", "  wire slow = div[1];",
                  "  always @(posedge clk" + (" or negedge rst_n" if asyn and reset else "") + ")" + (" if (!rst_n) div <= 0; else" if reset else "") + " div <= div + 2'd1;"]
        if self.mem:
            n, w = self.mem
            a = (n - 1).bit_length()
            H += [f"  reg [{w - 1}:0] m [0:{n - 1}]; integer k; initial for (k = 0; k < {n}; k = k + 1) m[k] = 0;",
                  f"  function [{max(a, 1) - 1}:0] idx(input [39:0] x); idx = x[{max(a, 1) - 1}:0]; endfunction"]
        if not reset:
            H.append("  initial begin " + " ".join(f"{n} = 0;" for n in self.regs) + (" div = 0;" if "posedge slow" in text else "") + " end")
        used = "\n".join([text, *outs])
        for w in range(1, 41):
            if f"trim{w}(" in used or f"cut{w}(" in used:
                H += [f"  function [{w - 1}:0] {k}{w}(input [39:0] x); {k}{w} = x[{w - 1}:0]; endfunction" for k in ("trim", "cut") if f"{k}{w}(" in used]
        return "\n".join([*H, text, f"  assign out = {{{', '.join(outs)}}};", "endmodule", ""])


def keep(n: int, seed: int, yosys: str, to: Path) -> None:
    """The first n designs from `seed` on that say something, outputs that move, and those of FOUND: at most 90 steps."""
    import gzip
    import itertools
    import json
    import tempfile
    sys.path.insert(0, str(HERE.parents[1] / "sw"))
    from escrtl import Unsupported, compile_chip, original, read_chip
    from escrtl.draft import draft
    from escrtl.explore import search
    out: list = []
    seeds = itertools.chain(itertools.takewhile(lambda _: len(out) < n, itertools.count(seed)), FOUND)
    for seed in seeds:
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "design.v").write_text(Design(seed).text(), encoding="utf-8")
            try:
                spec, data = draft(d, yosys, d / "n.json")
                chip = read_chip(data, spec, f"f{seed}")
                for two in (False, True) if chip.clock == "timer" else (False,):
                    compile_chip(chip, two=two, trials=20)
            except (Unsupported, ValueError):
                continue
            words, _, _ = search(chip, 90, 1)
            want = original.run(d, chip, original.ports_of(data, spec), words, netlist=d / "n.v")
            if len(set(want)) < 8 and seed not in FOUND:
                continue
            for m in data["modules"].values():
                for part in ("cells", "netnames", "memories"):
                    for x in m.get(part, {}).values():
                        a = x.pop("attributes", {})
                        if part == "netnames" and "init" in a:
                            x["attributes"] = {"init": a["init"]}
            out.append({"name": chip.name, "verilog": (d / "design.v").read_text(encoding="utf-8"), "spec": spec, "netlist": data, "words": words, "outputs": want})
            print(chip.name, chip.clock, len(chip.regs), "registers", len(chip.mems), "memories", flush=True)
    to.write_bytes(gzip.compress(json.dumps(out, separators=(",", ":")).encode(), mtime=0))


OURS = ("F flags was_r1 was_flags table1 table2 step loop start PERIOD OUT CTX r0 r1 r2 r5 keep w0_ n0 held tape reg x1 helper STEP KEEP "
        "null was_F").split()                    # names that the translator's own could meet


def odd(seed: int) -> str:
    """A design of the hunt: every third with many small registers, every second with names from OURS."""
    d = Design(seed)
    if seed % 3 == 0:
        r = random.Random(seed)
        d.regs = {f"r{i}": r.choice((1, 1, 1, 1, 2, 3, 4, 8, 12, 16)) for i in range(r.randrange(5, 10))}
        d.deep = 2
    text = d.text()
    if seed % 2:
        to = OURS[:]
        random.Random(seed).shuffle(to)
        new = dict(zip(sorted(set(re.findall(r"\b(?:r\d|m)\b", text))), to))
        text = re.sub(r"\b(?:r\d|m)\b", lambda k: new[k[0]], text)
    return text


def tried(seed: int, yosys: str) -> tuple[int, list[str]]:
    """(programs, those that differ) of one design; no programs if the translator refuses it."""
    sys.path[:0] = [str(HERE.parents[1] / "sw")]
    from escmodels.rtlchip import differences
    from escrtl import Unsupported, compile_chip, read_chip
    from escrtl.check import simulate
    from escrtl.draft import draft
    from escrtl.explore import search
    from escrtl.model import Model
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "design.v").write_text(odd(seed), encoding="utf-8")
        try:
            spec, data = draft(Path(t), yosys, Path(t) / "n.json")
            chip = read_chip(data, spec, f"f{seed}")
        except Unsupported:
            return 0, []
    words, _, _ = search(chip, 60, 1)
    m, texts, bad = Model(chip), set(), []
    want = [m.step(w) for w in words]
    for two in (False, True) if chip.clock == "timer" else (False,):
        for trials in (0, 4, 25):
            try:
                p = compile_chip(chip, two=two, trials=trials, seconds=40)
            except Unsupported:
                continue
            if (p.text, p.more) not in texts:
                texts.add((p.text, p.more))
                if d := differences(simulate(chip, p.image(), words), want):
                    bad.append(f"design {seed}, {'two programs' if two else 'one program'}, {trials} trials: {len(d)} steps differ, first {d[0]}")
    return len(texts), bad


def hunt(n: int, seed: int, yosys: str, seconds: float) -> int:
    end, count = time.monotonic() + seconds, [0, 0, 0]
    with ProcessPoolExecutor() as pool:
        todo = {pool.submit(tried, s, yosys) for s in range(seed, seed + n)}
        try:
            for f in as_completed(todo, timeout=seconds):
                programs, bad = f.result()
                count = [count[0] + bool(programs), count[1] + programs, count[2] + len(bad)]
                print(*bad, sep="\n", end="\n" if bad else "", flush=True)
                if time.monotonic() > end:
                    break
        except TimeoutError:
            pass
        pool.shutdown(cancel_futures=True)
    print(f"{count[0]} designs, {count[1]} programs, {count[2]} differ", flush=True)
    return 1 if count[2] else 0


def main() -> None:
    if sys.argv[1] == "hunt":
        sys.exit(hunt(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], float((sys.argv + ["", "1e9"])[5] or 1e9)))
    if sys.argv[1] == "keep":
        return keep(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], Path((sys.argv + [str(HERE / "random.json.gz")])[5]))
    out, n, seed = Path(sys.argv[1]), int(sys.argv[2]), int((sys.argv + ["", "1"])[3] or 1)
    for i in range(n):
        d = out / f"f{seed + i:05d}" / "src"
        d.mkdir(parents=True, exist_ok=True)
        (d / "design.v").write_text(Design(seed + i).text(), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
