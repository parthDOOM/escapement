#!/usr/bin/env python3
"""Pallet (firmware/pallet) between two complete chips, on the RTL, one wire and two clocks.

    python test/pallet/run.py [calm] [stops] [again] [alone] [noise] [--quick] [--jobs N] [--out DIR]

Needs Verilator. two.cpp loads the controller's end with the regulator on one chip and the far end with the motor on the other, and
reads the wire by firmware/pallet/pallet.md. Here every drive and every speed on the wire is held to the same regulator and motor
worked out in Python, so a beat that is lost, repeated or late shows from there on. Clocks up to 200 ppm off, 0 to 100 ns of wire.

    calm     nothing goes wrong; a load comes on halfway, in every other run one under which the motor cannot reach its speed
    stops    one of the six copies, drawn at random, stopped at a random tick
    again    copies stopped and started again alone, one after another
    alone    to compare: the same stops as in `stops` without second copies
    noise    40 us of random levels on the wire

The seeds are fixed, so a run repeats. --quick: a fifth."""

from __future__ import annotations

import argparse
import os
import random
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "sw"))

from escasm import assemble_file, paged, understudy  # noqa: E402
from eschost import protocol as P  # noqa: E402

FW = REPO / "firmware/pallet"
KP, KI, TAU = 1, 6, 7
LOADS = (9000, 45000)                 # with the second the motor stays below 65,535 - 45,000


def images(pairs: bool = True):
    """The two chips: the controller's end and the regulator, each with its understudy; the far end with its own, and the motor."""
    a, law, node, motor = (assemble_file(FW / f"{n}.asm") for n in ("controller", "law", "node", "motor"))
    two = understudy if pairs else (lambda i: i)
    return paged({0: two(a), 1: two(law)}), paged({0: two(node), 1: motor})


def model(ref: int, load: int, at: int | None, beats: int) -> tuple[list[int], list[int]]:
    """(drives, speeds) beat by beat from the first drive of a new `ref` on. A drive is worked out from the speed that came two beats
    before it, and shows in the speed of the beat after it. The load counts from the motor's step `at`."""
    drives, speeds, total, v = [], [0], 0, 0
    for k in range(beats):
        e = ref - (speeds[k - 2] if k >= 2 else 0)
        drive = (e << KP) + (total + e >> KI)
        total += e if 0 <= drive <= 65535 else 0
        drives.append(min(max(drive, 0), 65535))
        v = max(0, v + (((drives[k] - (load if at is not None and k >= at else 0)) << 8) - v >> TAU))
        speeds.append(v >> 8)
    return drives, speeds


def frames(image) -> list[bytes]:
    fs = [P.plan_stop()]
    for page, _, words in P.page_loads(image):
        fs += [P.plan_imem_page(page or 0), P.plan_write_imem(0, words)]
    i = image
    fs += [P.plan_write_tape(0, i.tape), P.plan_write_cfg(i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask,
                                                          i.ctx_bank_mask, i.ctx_pair_mask, i.ctx_page_packed, i.ctx_span_mask, i.ctx_under_mask), P.plan_start()]
    return [bytes(f) for f, _ in fs]


def job(name: str, chips: tuple[str, str], seed: int, **k) -> str:
    r = random.Random(seed)
    k = dict(seed=seed, ppm_a=round(r.uniform(-200, 200), 1), ppm_b=round(r.uniform(-200, 200), 1), phase=r.randrange(20000), delay=r.randrange(0, 100001, 500), **k)
    return f"job {name} " + " ".join(f"{a}={b}" for a, b in k.items()) + "\n" + chips[0] + chips[1] + "go\n"


def judge(line: str, noisy: bool) -> dict:
    name, why, wire, answer, pins, stopped, words = [x.strip() for x in line.split("|")]
    d = {"name": name, "why": why, "stopped": stopped.split(), **{a: int(b) for a, b in re.findall(r"([a-z]+) (-?\d+)", wire + " changes" + pins.split("changes")[1])}}
    d["answer"], d["pins"] = [int(x) for x in answer.split()[1:3]], [int(x) for x in re.findall(r"-?\d+", pins)[:2]]
    c = [int(x[1:], 16) for x in words.split() if x[0] == "c"]
    a = [int(x[1:], 16) for x in words.split() if x[0] == "a"]
    drives, speeds = [w & 0xFFFF for w in c], [w & 0xFFFF for w in a]
    k = next((i for i, x in enumerate(drives) if x), len(drives))
    n = len(drives) - k
    loads = range(n // 2 - 20, n) if "load" in name else [None]            # the beat in which the host's word reached the motor
    heavy = int(re.search(r"load(\d+)", name)[1]) if "load" in name else 0
    d["same"] = n > 0 and any(drives[k:] == dr[:n] and speeds[k:] == sp[:len(speeds) - k] for dr, sp in (model(30000, heavy, at, n) for at in loads))
    d["first"] = next((k + i for i, (x, y) in enumerate(zip(drives[k:], model(30000, 0, None, n + 1)[0])) if x != y), None)
    d["numbers"] = all((x >> 16 & 255) == (i & 255) and x >> 26 == (x >> 10 & 63) and x >> 25 & 1 == (x >> 16 & 1) for i, x in enumerate(c[k:], c[k] >> 16 & 255 if n else 0))
    d["in time"] = 2160000 <= d["answer"][0] and d["answer"][1] <= 2220000 and 1760000 <= d["pins"][0] and d["pins"][1] <= 1820000       # pallet.md
    d["good"] = why == "ok" and d["in time"] and not d["off"] and d["beats"] == d["sent"] and not d["clashes"] and d["beats"] >= d["wanted"] - 2 and (noisy or d["same"] and d["numbers"] and d["unanswered"] <= 1)
    return d


def compile_two() -> Path:
    d, m = Path(os.environ.get("PALLET_BUILD", REPO / "build/pallet")), REPO / "macro"
    d.mkdir(parents=True, exist_ok=True)
    s = [REPO / "src" / f"{n}.v" for n in ("project", "escapement_host", "escapement_sram", "escapement_sram_big")] + sorted((REPO / "src").glob("esc_*.v"))
    s += [m / "RM_IHPSG13_1P_256x32_c2_bm_bist/RM_IHPSG13_1P_core_behavioral_bm_bist.v"]
    s += [m / f"RM_IHPSG13_1P_{n}_c2_bm_bist/RM_IHPSG13_1P_{n}_c2_bm_bist.v" for n in ("256x32", "1024x32")]
    r = subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "0", "-O3", "--no-timing", "-Wno-fatal", "-Wno-lint", "-Wno-style", "-DFUNCTIONAL",
                        "-CFLAGS", "-O2 -std=c++20", "--top-module", "tt_um_escapement", "--Mdir", str(d), "-o", "two", *map(str, s),
                        str(Path(__file__).with_name("two.cpp"))], capture_output=True, text=True)
    if r.returncode:
        sys.exit((r.stdout + r.stderr)[-3000:])
    return d / "two"


def main() -> int:
    ap = argparse.ArgumentParser(usage=__doc__)
    ap.add_argument("what", nargs="*")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    q, exe, ok = 5 if a.quick else 1, compile_two(), True
    chips = {p: tuple("".join(f"f{e} {f.hex()}\n" for f in frames(i)) for e, i in enumerate(images(p))) for p in (True, False)}
    make = {"calm": lambda: [job(f"calm-load{LOADS[s % 2]}-{s}", chips[True], s, beats=600, load_at=350, load=LOADS[s % 2]) for s in range(40 // q)],
            "stops": lambda: [job(f"stops-{s}", chips[True], 1000 + s, beats=80, mode=1) for s in range(1500 // q)],
            "again": lambda: [job(f"again-{s}", chips[True], 2000 + s, beats=600, mode=2) for s in range(150 // q)],
            "alone": lambda: [job(f"alone-{s}", chips[False], 1000 + s, beats=80, mode=1, who=w) for s, w in zip(range(200 // q), (0, 2, 4) * 99)],
            "noise": lambda: [job(f"noise-{s}", chips[True], 3000 + s, beats=120, mode=3) for s in range(100 // q)]}
    if set(a.what) - set(make):
        ap.error("calm, stops, again, alone or noise")
    for w in a.what or make:
        jobs, t0 = make[w](), time.time()
        lanes = [jobs[i::a.jobs] for i in range(min(a.jobs, len(jobs)))]
        with ThreadPoolExecutor(a.jobs) as pool:
            out = list(pool.map(lambda x: subprocess.run([str(exe)], input="".join(x), capture_output=True, text=True), lanes))
        lines = [x for r in out for x in r.stdout.splitlines()]
        rs = [judge(x, w == "noise") for x in lines]
        bad = [r for r in rs if not r["good"]]
        n = sum(r["stops"] for r in rs)
        print(f"{w}: {len(rs)} runs of {len(jobs)}, {sum(r['beats'] for r in rs)} beats, {n} stops, {time.time() - t0:.0f} s")
        if w == "alone":
            good = len(bad) == len(rs) == len(jobs)
            print(f"  to compare, without second copies: {len(bad)} of {len(rs)} stops ended it")
        else:
            good = not bad and len(rs) == len(jobs)
            print(f"  every drive and speed as worked out: {sum(r['same'] for r in rs)}; a beat off its tick: {sum(r['off'] for r in rs)}; unanswered: {sum(r['unanswered'] for r in rs)}; "
                  f"the end of a command to its answer: {min(r['answer'][0] for r in rs) / 1000:.1f} to {max(r['answer'][1] for r in rs) / 1000:.1f} ns; "
                  f"to its levels: {min(r['pins'][0] for r in rs) / 1000:.1f} to {max(r['pins'][1] for r in rs) / 1000:.1f} ns, within {max(r['pins'][1] - r['pins'][0] for r in rs) / 1000:.1f} ns in the worst run, "
                  f"{sum(r['changes'] for r in rs)} changes; let go: {sum(r['released'] for r in rs)}")
            if n:
                print("  stopped (chip, context):", dict(sorted(Counter(x[:2] for r in rs for x in r["stopped"]).items())))
        for r in bad[:4] if not good else []:
            print("  ", {k: v for k, v in r.items()})
        print("  PASS" if good else "  FAIL", flush=True)
        ok &= good
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            (a.out / f"{w}.txt").write_text("\n".join(sorted(lines)) + "\n", encoding="utf-8", newline="\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
