#!/usr/bin/env python3
"""Two independently written programs as one pair (firmware/pairs), on the complete chip's RTL.

    python test/pairs/run.py [plain] [stops] [crash] [source] [bits] [--quick] [--jobs N] [--out DIR]

Needs Verilator. chip.cpp drives the chip over its host port and holds the pin to firmware/pairs/uart-slots.md on every tick:

    plain    random words, half of them about to arrive at the tick on which a slot decides
    stops    the same, and one of the two programs, drawn at random, stopped at a random tick and started again alone
    crash    program A with a bug that stops it on a byte with six ones or more; the host starts it again and gives it the pin back.
             To compare, the same with the second program stopped before the first word
    source   A or B changed: an instruction left out or done twice, a constant one off, a delay quartered, a branch turned round
    bits     A or B with one bit of one word changed, every bit of every word

A changed program runs alone, as the lead copy beside the other program, and as the understudy, on the same words at the same ticks.
Alone it shows whether the change reaches the pin; in the pair the difference flag has to say the same.
Either program leads, at 25, 40 and 50 MHz; the changed programs run at 25. The seeds are fixed, so a run repeats. --quick: a tenth."""

from __future__ import annotations

import argparse
import copy
import os
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "sw"))

from escasm import assemble, understudy  # noqa: E402
from eschost import protocol as P  # noqa: E402
from eschost.live import with_understudy  # noqa: E402

SRC = {k: (REPO / f"firmware/pairs/uart_slots_{k}.asm").read_text(encoding="utf-8") for k in "ab"}
CLOCKS = {25000: (4096, 217, 34017), 40000: (4096, 347, 34017), 50000: (8192, 434, 39649)}   # slot, bit, the clock on which a slot begins
OLD = "    ADDT  127\n"
SLOW = SRC["a"].replace(OLD, """    MOV   r1, r0                      ; go through the ones of the byte, one turn each: 16 ticks a turn
    SHL   r1, 24
    MOVI  r2, 1
ones:
    MOV   r3, r1
    SUB   r3, r2
    AND   r1, r3
    JNZ   ones
""" + OLD)
assert SRC["a"].count(OLD) == 1


def build(src: str, khz: int = 25000):
    return assemble(f".equ CLK_KHZ, {khz}\n" + src)


def job(name: str, mode: str, image, **k) -> str:
    """The job as text: its parameters, and the frames by which Host.load and start put the image on the chip."""
    fs = [P.plan_stop()]
    for page, _, words in P.page_loads(image):
        fs += [P.plan_imem_page(page or 0), P.plan_write_imem(0, words)]
    i = image
    fs += [P.plan_write_cfg(i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask, i.ctx_bank_mask,
                            i.ctx_pair_mask, i.ctx_page_packed, i.ctx_span_mask, i.ctx_under_mask), P.plan_start()]
    return "\n".join([f"job {name} {mode} " + " ".join(f"{a}={b}" for a, b in k.items())] + [f"f {bytes(f).hex()}" for f, _ in fs] + ["go\n"])


def traffic(words: int, seeds: int, kill: int):
    images = {(c, o): with_understudy(build(SRC[o[0]], c), 1, build(SRC[o[1]], c)) for c in CLOCKS for o in ("ab", "ba")}
    return [[job(f"{o}-{c}-{s}", "traffic", im, words=words, seed=1000 * kill + s + 1, slot=CLOCKS[c][0], bit=CLOCKS[c][1],
                 base=CLOCKS[c][2], kill=kill)] for s in range(seeds) for (c, o), im in images.items()]


def crash(words: int, seeds: int):
    out = []
    for c, (slot, bit, _) in CLOCKS.items():
        a, b = build(SLOW, c), build(SRC["b"], c)
        k = dict(words=words, slot=slot, bit=bit, base=0, crash=1)
        for s in range(seeds):
            out += [[job(f"pair:ab-{c}-{s}", "traffic", with_understudy(a, 1, b), seed=s + 1, bug=0, **k)],
                    [job(f"pair:ba-{c}-{s}", "traffic", with_understudy(b, 1, a), seed=s + 1, bug=1, **k)],
                    [job(f"alone-{c}-{s}", "traffic", with_understudy(a, 1, b), seed=s + 1, lone=1, **k)]]
    return out


def changed(kind: str, step: int, lanes: int):
    """The changed programs in `lanes` groups, each after the two programs as they are, whose pin is the reference."""
    im = {k: build(SRC[k]) for k in "ab"}

    def three(name, k, bad, **g):
        o, n = im["ba"["ab".index(k)]], "ab".index(k)
        f = dict(slot=4096, bit=217, words=6, seed=1, **g)         # (understudy: the host's checks of a program are not in question here)
        return (job(name + "/alone", "fixed", bad, ref=f"{n}0", pair=0, who=1, **f) + job(name + "/lead", "fixed", understudy(bad, 1, o), ref=f"{n}1", who=1, **f)
                + job(name + "/under", "fixed", understudy(o, 1, bad), ref=f"{n}2", who=2, **f))

    def bits():
        for k in "ab":
            for i in range(max(i for i, w in enumerate(im[k].words) if w) + 1):
                for b in range(32):
                    x = copy.copy(im[k])
                    x.words = list(x.words)
                    x.words[i] ^= 1 << b
                    yield f"{k}.{i}.{b}", k, x

    def source():
        for k in "ab":
            lines = SRC[k].split("\n")
            for i in range(next(i for i, l in enumerate(lines) if re.match(r"(main|start):", l)), len(lines)):
                m = re.match(r"^(\s*(?:\w+:)?\s*)([A-Z]+)\b(\s*[^;]*)", lines[i])
                if not m:
                    continue
                pre, op, arg = m.group(1), m.group(2), m.group(3).rstrip()
                *h, last = arg.split(",")
                h, last = "".join(x + "," for x in h), last.strip()
                v = {"out": f"{pre}NOP", "twice": f"{pre}{op}{arg}\n    {op}{arg}"}
                if op in ("JZ", "JNZ"):
                    v["turned"] = f"{pre}{'JNZ' if op == 'JZ' else 'JZ'}{arg}"
                if op in ("ADDT", "LDLC", "TSTI", "MOVI", "ADDI", "SHL"):
                    v |= {"plus1": f"{pre}{op} {h} ({last}) + 1", "minus1": f"{pre}{op} {h} ({last}) - 1"}
                if op == "ADDT":
                    v["quarter"] = f"{pre}{op} (({last}) + 3) // 4"
                for n, t in v.items():
                    x = build("\n".join(lines[:i] + [t] + lines[i + 1:]))
                    if x.words != im[k].words:
                        yield f"{k}.L{i + 1}.{op}.{n}", k, x

    groups = [["".join(three(f"as-it-is-{k}", k, im[k], golden=1) for k in "ab")] for _ in range(lanes)]
    for n, (name, k, x) in enumerate(list(bits() if kind == "bits" else source())[::step]):
        groups[n % lanes].append(three(name, k, x))
    return [g for g in groups if len(g) > 1]


def sum_traffic(lines: list[str]) -> bool:
    groups, why = defaultdict(Counter), Counter()
    for l in lines:
        name, verdict, rest = [x.strip() for x in l.split("|")]
        g = groups["to compare, the second program switched off" if name.startswith("alone") else "the pair"]
        why[verdict] += 1
        g["runs"] += 1
        for a, b in re.findall(r"(sent|got|stops|driver|crashes|lost|late starts|worst|flag reads|ticks) (\d+)", rest):
            g[a] = max(g[a], int(b)) if a == "worst" else g[a] + int(b)
    print("  verdicts:", dict(why))
    for k, v in groups.items():
        print(f"  {k}:", ", ".join(f"{a} {b}" for a, b in v.items() if b))
    return set(why) == {"ok"} and groups["the pair"]["sent"] == groups["the pair"]["got"]


def sum_changed(lines: list[str]) -> bool:
    runs, c, bad = defaultdict(dict), Counter(), []
    for l in lines:
        if "golden" in l:
            if "flag 0" not in l or "state RR" not in l:
                bad.append(l)
            continue
        name, *f = [x.strip() for x in l.split("|")]
        name, how = name.rsplit("/", 1)
        runs[name][how] = (f[0] == "pins same", f[1] == "flag 1", "F" in f[2][6:])
    for name, r in runs.items():
        (same, _, x), lead, under = r["alone"], r["lead"], r["under"]
        kind = "crash" if x or lead[2] or under[2] else "show on the pin" if not same else "do not show"
        c[kind] += 1
        for n, (s, flag, _) in (("leading", lead), ("as the understudy", under)):
            c[kind, f"flag up, {n}"] += flag
            c[kind, f"the pair's pin right, {n}"] += s
            if not s and not flag or kind == "show on the pin" and not flag or kind == "do not show" and (flag or not s):
                bad.append(f"{name}, {n}")
    print(f"  {len(runs)} changed programs")
    for k in ("show on the pin", "do not show", "crash"):
        print(f"  {c[k]} {k}:", ", ".join(f"{x[1]} {v}" for x, v in c.items() if isinstance(x, tuple) and x[0] == k))
    print("  a wrong pin without the flag, or the flag without a change:", bad[:10] or "none")
    return not bad and len(runs) > 0


def compile_chip() -> Path:
    d, m = Path(os.environ.get("PAIRS_BUILD", REPO / "build/pairs")), REPO / "macro"
    d.mkdir(parents=True, exist_ok=True)
    s = [REPO / "src" / f"{n}.v" for n in ("project", "escapement_host", "escapement_sram", "escapement_sram_big")] + sorted((REPO / "src").glob("esc_*.v"))
    s += [m / "RM_IHPSG13_1P_256x32_c2_bm_bist/RM_IHPSG13_1P_core_behavioral_bm_bist.v"]
    s += [m / f"RM_IHPSG13_1P_{n}_c2_bm_bist/RM_IHPSG13_1P_{n}_c2_bm_bist.v" for n in ("256x32", "1024x32")]
    r = subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "0", "-O3", "--no-timing", "-Wno-fatal", "-Wno-lint", "-Wno-style", "-DFUNCTIONAL",
                        "-CFLAGS", "-O2 -std=c++20", "--top-module", "tt_um_escapement", "--Mdir", str(d), "-o", "chip", *map(str, s),
                        str(Path(__file__).with_name("chip.cpp"))], capture_output=True, text=True)
    if r.returncode:
        sys.exit((r.stdout + r.stderr)[-3000:])
    return d / "chip"


def main() -> int:
    ap = argparse.ArgumentParser(usage=__doc__)
    ap.add_argument("what", nargs="*")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    q, exe, ok = 10 if a.quick else 1, compile_chip(), True
    make = {"plain": lambda: traffic(400, 40 // q, 0), "stops": lambda: traffic(200, 40 // q, 12), "crash": lambda: crash(200, max(24 // q, 2)),
            "source": lambda: changed("source", q, a.jobs), "bits": lambda: changed("bits", q, a.jobs)}
    if set(a.what) - set(make):
        ap.error("plain, stops, crash, source or bits")
    for w in a.what or make:
        jobs, lines, t0 = make[w](), [], time.time()
        print(f"{w}:", flush=True)
        with ThreadPoolExecutor(a.jobs) as pool:
            fs = [pool.submit(subprocess.run, [str(exe)], input="".join(j), capture_output=True, text=True) for j in jobs]
            for n, f in enumerate(as_completed(fs), 1):
                r = f.result()
                lines += r.stdout.splitlines()
                if r.returncode:
                    ok = False
                    print("  the bench ended with", r.returncode, r.stderr[-300:])
                if n % max(len(fs) // 6, 1) == 0:
                    print(f"  {n} of {len(fs)}, {time.time() - t0:.0f} s", flush=True)
        good = (sum_changed if w in ("source", "bits") else sum_traffic)(lines)
        ok &= good
        print(f"  {'PASS' if good else 'FAIL'}", flush=True)
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            (a.out / f"{w}.txt").write_text("\n".join(sorted(lines)) + "\n", encoding="utf-8", newline="\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
