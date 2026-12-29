#!/usr/bin/env python3
"""The translated chips against the Verilog they come from, on the complete Escapement's RTL.

    python test/chips/run.py [vectors] [lists] [phases] [limits] [bugs] [--quick] [--jobs N] [--out DIR] [--chip NAME]

Needs Verilator. The expected outputs in vectors/ were written by Icarus running each chip's own
source; `vectors` writes them again and says if any has changed. chip.cpp loads the program over the host port and plays the same input words
into the pins.

    lists    every word of every list, at the shortest period the program states
    phases   the first words at every alignment of the clock with the program's loops
    limits   shorter and shorter periods, until some alignment fails
    bugs     the netlist with one cell changed, translated and played: the outputs have to differ
             from the original's exactly when the change shows in the netlist itself

--quick: a tenth."""

from __future__ import annotations

import argparse
import copy
import gzip
import json
import os
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(REPO / "sw"), str(HERE)]

from escasm import assemble  # noqa: E402
from eschost import protocol as P  # noqa: E402
from escmodels.rtlchip import Player, differences, first_sample, shown  # noqa: E402
from escrtl import compile_chip, image_of, load, original, read_chip  # noqa: E402
from escrtl.model import Model  # noqa: E402
from chip_stimuli import LISTS  # noqa: E402

NAMES = ("hc595", "rc5", "spi_pwm", "i2c_regs")


def expected(name: str) -> tuple[list[int], list[str]]:
    v = json.loads(gzip.decompress((HERE / "vectors" / f"{name}.json.gz").read_bytes()))
    return LISTS[name](v["seed"], v["steps"]), v["outputs"]


def frames(image) -> list[str]:
    """The host's frames that load and start an image."""
    fs = [P.plan_stop()]
    for page, _, w in P.page_loads(image):
        fs += [P.plan_imem_page(page or 0), P.plan_write_imem(0, w)]
    i = image
    if any(i.tape):
        fs.append(P.plan_write_tape(0, i.tape))
    fs += [P.plan_write_cfg(i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask, i.ctx_bank_mask,
                            i.ctx_pair_mask, i.ctx_page_packed, i.ctx_span_mask), P.plan_start()]
    return [f"f {bytes(f).hex()}" for f, _ in fs]


STEPS = {"hc595": 6000, "rc5": 12000, "spi_pwm": 24000, "i2c_regs": 60000}


def vectors(name: str) -> None:
    chip, to = load(HERE / name), HERE / "vectors" / f"{name}.json.gz"
    words = LISTS[name](20261229, STEPS[name])
    out = original.run(HERE / name, chip, original.ports_of(chip.source[0], chip.spec), words)
    blob = json.dumps({"seed": 20261229, "steps": len(words), "outputs": out}, separators=(",", ":")).encode()
    same = to.exists() and gzip.decompress(to.read_bytes()) == blob
    to.write_bytes(gzip.compress(blob, mtime=0))
    print(f"{name}: {len(words)} steps, {'as before' if same else 'changed'}, {sum('x' in o for o in out)} with an x, {len(set(out))} different output words", flush=True)


BEGIN = RUN = 0      # from the end of loading, and from the rise of uo_out[2], to tick 0 of the run: measured once


def calibrate(exe: Path) -> None:
    global BEGIN, RUN
    im = assemble(".entry 0, s\n.own 0, 0\ns:\n    RDTIME r0\n    SETT r0\n    ADDT 1000\n    EMIT 1, 1, 1\n    HALT\n")
    r = subprocess.run([str(exe)], input="\n".join(["job cal kind=3 mine=0 period=0", *frames(im), "w 0000", "go\n"]), capture_output=True, text=True, check=True)
    BEGIN, RUN = (int(x) - (3 + 1000 + 1) for x in r.stdout.split()[2:])      # RDTIME commits on tick 3; a pin shows an event one tick after its deadline


def job(name: str, chip, image, words, period=None, high=None, wait=0) -> str:
    pl = Player(chip, image, words, period, high, start=0)
    clk = pl.clk["A"] | pl.clk["B"] << 8
    k = dict(kind={"pin": 0, "pins": 1, "timer": 2}[chip.clock], clk=clk, idle=0 if chip.clk_rise else clk, mine=pl.mine,
             od=sum(1 << p for p in pl.od), period=pl.period, high=pl.high, lead=pl.lead,
             wait=wait, first=BEGIN + first_sample(image) if chip.clock == "timer" else 0)
    level = "".join(f"{b:02x}{a:02x}" for a, b in pl.level)
    return "\n".join([f"job {name} " + " ".join(f"{a}={b}" for a, b in k.items())] + frames(image) + [f"w {level}", "go\n"])


def seen(chip, line: str) -> tuple[str, int, int, list[str]]:
    name, state, ticks, hexes = line.split()
    outs = sorted({(b, p) for b, p, _, _ in chip.outputs}, reverse=True)
    od = {int(x[1]) for x in chip.spec.get("open_drain", ())}
    return name, int(state), int(ticks), [shown(outs, od, *bytes.fromhex(hexes[j:j + 6])) for j in range(0, len(hexes), 6)]


def play(exe: Path, chip, jobs: list[str], want: list[str], lanes: int):
    """(name, how many steps differ, the first of them, ticks) of every job."""
    def one(js):
        r = subprocess.run([str(exe)], input="".join(js), capture_output=True, text=True)
        out = []
        for line in r.stdout.splitlines():
            n, state, ticks, s = seen(chip, line)
            d = differences(s, want[:len(s)])
            out.append((n, len(d) if not state else -1, d[:1], ticks, len(s)))
        if r.returncode or len(out) != len(js):
            raise RuntimeError(f"the bench ended with {r.returncode}: {r.stderr[-300:]}")
        return out
    with ThreadPoolExecutor(lanes) as pool:
        for f in as_completed([pool.submit(one, jobs[i::lanes]) for i in range(lanes) if jobs[i::lanes]]):
            yield from f.result()


# ---- a changed netlist

SWAP = {"$eq": "$ne", "$ne": "$eq", "$add": "$sub", "$sub": "$add", "$and": "$or", "$or": "$and", "$logic_and": "$logic_or",
        "$logic_or": "$logic_and", "$lt": "$le", "$le": "$lt", "$gt": "$ge", "$ge": "$gt", "$not": "$pos", "$xor": "$or",
        "$reduce_or": "$reduce_and", "$reduce_and": "$reduce_or", "$reduce_bool": "$logic_not", "$logic_not": "$reduce_bool"}


def changes(data: dict, live: set[str]):
    """(what, changed netlist): one cell each, of those that some output depends on."""
    top = next(iter(data["modules"]))
    cells = data["modules"][top]["cells"]
    for n in sorted(live):
        t = cells[n]["type"]
        def new():      # noqa: E306
            d = copy.deepcopy(data)
            return d, d["modules"][top]["cells"][n]
        if t in SWAP:
            d, c = new()
            c["type"] = SWAP[t]
            yield f"{n}:{t}->{SWAP[t]}", d
        if t == "$mux":
            d, c = new()
            x = c["connections"]
            x["A"], x["B"] = x["B"], x["A"]
            yield f"{n}:mux-swapped", d
        if t == "$pmux":
            for i in range(len(cells[n]["connections"]["S"])):
                d, c = new()
                c["connections"]["S"][i] = "0"
                yield f"{n}:choice-{i}-gone", d
        for p in ("A", "B"):
            bits = cells[n]["connections"].get(p, ())
            if t in ("$eq", "$ne", "$add", "$sub", "$lt", "$le") and all(b in ("0", "1") for b in bits):
                d, c = new()
                b = c["connections"][p]
                b[0] = "1" if b[0] == "0" else "0"
                yield f"{n}:{t}-constant", d
        if t in ("$dff", "$adff") and len(cells[n]["connections"]["D"]) > 1:
            d, c = new()
            b = c["connections"]["D"]
            b[0], b[1] = b[1], b[0]
            yield f"{n}:two-bits-crossed", d


def changed(name: str, steps: int, step: int, offset: int, begin: int):
    """In a worker: every `step`-th change from `offset` on, as (what, its job, does the netlist show it)."""
    global BEGIN
    BEGIN = begin
    kept = load(HERE / name)
    spec = kept.spec
    data = json.loads(gzip.decompress((HERE / name / "netlist.json.gz").read_bytes()))
    words, want = expected(name)
    out = []
    for what, d in list(changes(data, kept.cells))[offset::step]:
        try:
            chip = read_chip(d, spec, name)
            m = Model(chip)
            shows = bool(differences([m.step(w) for w in words[:steps]], want[:steps]))
            out.append((what, job(what.replace(" ", ""), chip, compile_chip(chip, trials=40, two=False).image(), words[:steps]), shows))
        except Exception as e:      # noqa: BLE001  (a change can make a loop, or a program that does not fit)
            out.append((what, None, f"{type(e).__name__}: {e}"[:80]))
    return out


# ----

def compile_bench() -> Path:
    d, m = Path(os.environ.get("CHIPS_BUILD", REPO / "build/chips")), REPO / "macro"
    d.mkdir(parents=True, exist_ok=True)
    s = [REPO / "src" / f"{n}.v" for n in ("project", "escapement_host", "escapement_sram", "escapement_sram_big")] + sorted((REPO / "src").glob("esc_*.v"))
    s += [m / "RM_IHPSG13_1P_256x32_c2_bm_bist/RM_IHPSG13_1P_core_behavioral_bm_bist.v"]
    s += [m / f"RM_IHPSG13_1P_{n}_c2_bm_bist/RM_IHPSG13_1P_{n}_c2_bm_bist.v" for n in ("256x32", "1024x32")]
    r = subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "0", "-O3", "--no-timing", "-Wno-fatal", "-Wno-lint", "-Wno-style", "-DFUNCTIONAL",
                        "-CFLAGS", "-O2 -std=c++20", "--top-module", "tt_um_escapement", "--Mdir", str(d), "-o", "chip", *map(str, s),
                        str(HERE / "chip.cpp")], capture_output=True, text=True)
    if r.returncode:
        sys.exit((r.stdout + r.stderr)[-3000:])
    return d / "chip"


def main() -> int:
    ap = argparse.ArgumentParser(usage=__doc__)
    ap.add_argument("what", nargs="*")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--chip", choices=NAMES)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    known = ("lists", "phases", "limits", "bugs")
    if set(a.what) - {*known, "vectors"}:
        ap.error(" or ".join(known))
    if "vectors" in a.what:
        for name in [a.chip] if a.chip else NAMES:
            vectors(name)
        a.what.remove("vectors")
        if not a.what:
            return 0
    exe, ok, log = compile_bench(), True, {}
    calibrate(exe)
    q = 10 if a.quick else 1
    for what in a.what or known:
        print(f"{what}:", flush=True)
        for name in [a.chip] if a.chip else NAMES:
            t0 = time.time()
            chip, image = load(HERE / name), assemble((REPO / f"firmware/chips/{name}.asm").read_text(encoding="utf-8"))
            words, want = expected(name)
            period, high = image.symbols["PERIOD"], image.symbols.get("HIGH", 0)
            if what == "lists":
                r = list(play(exe, chip, [job("all", chip, image, words[:len(words) // q])], want, 1))
                good = all(x[1] == 0 for x in r)
                print(f"  {name}: {r[0][4]} steps, {r[0][1]} differ, period {period}, {r[0][3]} ticks, {time.time() - t0:.0f} s", *r[0][2], flush=True)
                if name == "i2c_regs":           # and once more as two programs that run in step
                    t0, p = time.time(), image_of(*((REPO / f"firmware/chips/{name}_{x}.asm").read_text(encoding="utf-8") for x in ("pair", "pair_2")))
                    r = list(play(exe, chip, [job("two", chip, p, words[:len(words) // q])], want, 1))
                    good &= r[0][1] == 0
                    print(f"  {name} as two programs, {sum(w != 0 for w in p.words)} words: {r[0][4]} steps, {r[0][1]} differ, period {p.symbols['PERIOD']}, {time.time() - t0:.0f} s", *r[0][2], flush=True)
            elif what in ("phases", "limits") and chip.clock == "timer":
                continue                         # it makes its own clock: there is nothing to align
            elif what == "phases":
                n = 400 // (4 if a.quick else 1)
                hs = [None] if chip.clock == "pins" else [high, period // 2, period - image.symbols["LOW"]]
                js = [job(f"p{p}h{h}w{w}", chip, image, words[:n], p, h, w) for p in range(period, period + 14) for h in hs for w in range(0, 28, 1 if q == 1 else 5)]
                r = list(play(exe, chip, js, want, a.jobs))
                good = all(x[1] == 0 for x in r)
                print(f"  {name}: {len(r)} alignments of {n} steps, {sum(x[1] != 0 for x in r)} differ, {time.time() - t0:.0f} s", *[x[:2] for x in r if x[1]][:4], flush=True)
            elif what == "limits":
                n, fail = 300, None
                for p in range(period, period // 2, -2):
                    hs = [None] if chip.clock == "pins" else [min(high, p // 2)]
                    js = [job(f"p{p}h{h}w{w}", chip, image, words[:n], p, h, w) for h in hs for w in range(0, 28, 1 if q == 1 else 5)]
                    if any(x[1] for x in play(exe, chip, js, want, a.jobs)):
                        fail = p
                        break
                good = True
                print(f"  {name}: stated period {period}; some alignment fails from {fail} down, {time.time() - t0:.0f} s", flush=True)
            else:
                steps, stride = {"hc595": 3000, "rc5": 4000, "spi_pwm": 4000, "i2c_regs": 8000}[name], q
                with ProcessPoolExecutor(a.jobs) as pool:
                    todo = [x for f in [pool.submit(changed, name, steps, a.jobs * stride, i * stride, BEGIN) for i in range(a.jobs)] for x in f.result()]
                shows = {w.replace(" ", ""): s for w, j, s in todo if j}
                r = {x[0]: x for x in play(exe, chip, [j for _, j, _ in todo if j], want, a.jobs)}
                c = Counter((shows[n], x[1] != 0) for n, x in r.items())
                wrong = [n for n, x in r.items() if shows[n] != (x[1] != 0)]
                good = not wrong and c[True, True] > 0
                refused = [(w, s) for w, j, s in todo if not j]
                print(f"  {name}: {len(todo)} changes: {c[True, True]} show in the netlist and on the chip, {c[False, False]} in neither, "
                      f"{len(wrong)} in only one, {len(refused)} not translated, {time.time() - t0:.0f} s", wrong[:3], refused[:3], flush=True)
                log[name] = sorted(f"{n}: {'shows' if shows[n] else 'does not show'}, {x[1]} steps differ" for n, x in r.items()) + [f"{w}: {s}" for w, s in refused]
            ok &= good
        print(f"  {'PASS' if ok else 'FAIL'}", flush=True)
    if a.out and log:
        a.out.mkdir(parents=True, exist_ok=True)
        for n, lines in log.items():
            (a.out / f"bugs-{n}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
