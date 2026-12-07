"""Certify a program at every clock its asserts admit, a band of clocks at a time.

A program whose timing comes from CLK_KHZ assembles to a different image at nearly every
clock: uart_tx has 400 distinct images between 4 and 50 MHz, nec_tx one per kHz. Certifying
each would be brute force, and most of it is not needed. Over a run of consecutive clocks
the images usually differ only in immediates: the waits between edges (ADDT), the steps
added to a register that holds a time (ADDI), and constants loaded or compared (MOVI,
MOVHI, CMPI; nec_tx's "previous leader" start is minus 108 ms in ticks). Every other word,
each varying instruction's opcode and registers, the tape and the configuration are the
same. `certify(image, ranges=...)` analyses such a run once, letting each varying immediate
be any value between its smallest and largest in the run, each time its instruction runs.
(Only ADDT is widened in an image with a line unit context; see escert.analyse.) That
covers every image of the run (and more), so a run that certifies this way is proved at
every clock in it. The range is taken over the run, not from its ends, because an
immediate such as `TBIT - T1H` (a difference of two floors) need not grow with the clock.

This is behavioural cartography (André and Fribourg, RP 2010; IMITATOR) over one integer
parameter, the clock: tiles of parameter values proved together, found by trying a tile
and splitting it. Cartography covers the integer points of its domain; so does this, and
the clock is an integer number of kHz.

A run that does not certify is halved, and each half is tried with its own (narrower)
ranges, down to a single build, which is certified as usual. A single build that is not
CHECKED is a real result: a clock the asserts admit where escert cannot prove the timing.

    python -m escert.band STEM [STEM ...] [--lo KHZ] [--hi KHZ] [--json FILE] [--quiet]

Progress goes to stderr every 30 s (clocks built, then clocks certified and analyses so
far), and --json is rewritten after each program, so a long sweep can be watched and a
stopped one keeps the programs it finished.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from escasm import Image, assemble
from escasm.asm import AsmError, page_view

from . import ISA, RANGE_OPS, _decode, _uses_line, certify


def _imm_mask(word: int) -> int:
    """The bits of word's immediate field."""
    msb, lsb = ISA.by_op[(word >> 24) & 0xFF].fields["imm"]
    return ((1 << (msb - lsb + 1)) - 1) << lsb

FW = Path(__file__).resolve().parents[2] / "firmware"


def build(stem: str, khz: int, base_dir: Path = FW) -> Image | None:
    """The image of firmware/STEM.asm at khz, or None if its asserts refuse that clock."""
    try:
        return assemble(f'.equ {stem}.CLK_KHZ, {khz}\n.include "{stem}.asm"\n', base_dir=str(base_dir))
    except AsmError:
        return None


def signature(im: Image) -> tuple[str, dict[int, dict[int, int]]]:
    """(everything but the widenable immediates, {ctx: {pc: immediate}}), per enabled
    context's page view (the pcs escert analyses). Widenable: ADDT, and ADDI, MOVI, MOVHI
    and CMPI unless a context uses the line unit (RANGE_OPS)."""
    d = json.loads(im.to_json())
    d.pop("symbols", None)                  # the clock-dependent constants themselves
    d["words"] = None
    line = any(en and _uses_line(page_view(im, k), k) for k, en in enumerate(im.ctx_enable))
    wide = ("ADDT",) if line else RANGE_OPS
    masked, imms = {}, {}
    for k, en in enumerate(im.ctx_enable):
        if not en:
            continue
        w = page_view(im, k).words
        m, i = [], {}
        for pc, word in enumerate(w):
            name, f = _decode(word, len(w) - 1)
            if name in wide:
                m.append(-1 - RANGE_OPS.index(name))    # the opcode and registers stay
                m.append(word & ~_imm_mask(word))
                i[pc] = f["imm"]
            else:
                m.append(word)
        masked[k], imms[k] = m, i
    return json.dumps([d, masked], sort_keys=True), imms


@dataclass
class Run:
    """Consecutive admitted clocks [lo, hi] whose images share a signature."""
    lo: int
    hi: int
    n: int
    image: Image                            # the build at lo
    sig: str
    rng: dict = field(default_factory=dict)  # {ctx: {pc: [min, max]}} over the run

    def add(self, khz: int, imms: dict) -> None:
        self.hi, self.n = khz, self.n + 1
        for k, i in imms.items():
            for pc, v in i.items():
                r = self.rng[k][pc]
                r[0], r[1] = min(r[0], v), max(r[1], v)

    def varying(self) -> dict:
        return {k: {pc: tuple(r) for pc, r in i.items() if r[0] != r[1]} for k, i in self.rng.items()}


class Progress:
    """Calls log(message()) at most once every EVERY seconds, for a long sweep's log."""

    EVERY = 30.0

    def __init__(self, log=None):
        self.log, self.last = log, time.time()

    def __call__(self, message) -> None:
        if self.log is not None and time.time() - self.last >= self.EVERY:
            self.last = time.time()
            self.log(message())


def scan(stem: str, lo: int, hi: int, base_dir: Path = FW,
         progress: Progress | None = None) -> tuple[list[Run], int]:
    """(runs, refused) over every integer kHz in [lo, hi]. A refused clock ends a run."""
    runs: list[Run] = []
    cur, refused = None, 0
    for khz in range(lo, hi + 1):
        if progress is not None:
            progress(lambda: f"{stem}: built {khz - lo} of {hi - lo + 1} clocks, {len(runs)} runs, "
                             f"{refused} refused")
        im = build(stem, khz, base_dir)
        if im is None:
            refused += 1
            cur = None
            continue
        sig, imms = signature(im)
        if cur is not None and sig == cur.sig:
            cur.add(khz, imms)
        else:
            cur = Run(khz, khz, 1, im, sig, {k: {pc: [v, v] for pc, v in i.items()} for k, i in imms.items()})
            runs.append(cur)
    return runs, refused


@dataclass
class Result:
    lo: int
    hi: int
    n: int                                  # admitted builds covered
    status: str                             # CHECKED, or the statuses of a single build
    detail: str = ""


def prove(run: Run, stem: str, base_dir: Path = FW, stats: dict | None = None) -> list[Result]:
    """Certify a run with its immediate ranges; halve it until each part certifies or is a
    single build."""
    stats = stats if stats is not None else {}
    stats["analyses"] = stats.get("analyses", 0) + 1
    certs = certify(run.image, ranges=run.varying())
    if all(c.status == "CHECKED" for c in certs):
        stats["done"] = stats.get("done", 0) + run.n
        return [Result(run.lo, run.hi, run.n, "CHECKED")]
    if run.n == 1:
        stats["done"] = stats.get("done", 0) + 1
        stats["bad"] = stats.get("bad", 0) + 1
        return [Result(run.lo, run.hi, 1, "/".join(c.status for c in certs),
                       "; ".join(str(f) for c in certs for f in c.findings))]
    mid = (run.lo + run.hi) // 2
    out = []
    for part in scan(stem, run.lo, mid, base_dir)[0] + scan(stem, mid + 1, run.hi, base_dir)[0]:
        out += prove(part, stem, base_dir, stats)
    return out


def every_clock(stem: str, lo: int = 4000, hi: int = 50000, base_dir: Path = FW, log=None) -> dict:
    """Certify STEM at every admitted kHz in [lo, hi]. With log, report progress through it
    every 30 s: clocks built, then clocks certified and analyses so far."""
    t0 = time.time()
    progress = Progress(log)
    runs, refused = scan(stem, lo, hi, base_dir, progress)
    admitted = sum(r.n for r in runs)
    if log is not None:
        log(f"{stem}: {admitted} clocks admitted in {len(runs)} runs, {refused} refused; certifying")
    stats: dict = {}
    results = []
    for run in runs:
        results += prove(run, stem, base_dir, stats)
        progress(lambda: f"{stem}: {stats.get('done', 0)} of {admitted} clocks certified, "
                         f"{stats['analyses']} analyses, {stats.get('bad', 0)} not CHECKED, "
                         f"{time.time() - t0:.0f} s")
    return {"stem": stem, "lo": lo, "hi": hi, "admitted": admitted, "refused": refused,
            "runs": len(runs), "analyses": stats.get("analyses", 0),
            "not_checked": [vars(r) for r in results if r.status != "CHECKED"],
            "bands": [(r.lo, r.hi, r.n) for r in results if r.status == "CHECKED"],
            "seconds": round(time.time() - t0, 1)}


def _log(message: str) -> None:
    print(f"  [{time.strftime('%H:%M:%S')}] {message}", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m escert.band", description=__doc__.split("\n")[0])
    ap.add_argument("stems", nargs="+")
    ap.add_argument("--lo", type=int, default=4000)
    ap.add_argument("--hi", type=int, default=50000)
    ap.add_argument("--json", help="write the results here (one object per program), after each program")
    ap.add_argument("--quiet", action="store_true", help="no progress lines on stderr")
    a = ap.parse_args(argv)
    out, bad = [], 0
    for stem in a.stems:
        r = every_clock(stem, a.lo, a.hi, log=None if a.quiet else _log)
        out.append(r)
        bad += len(r["not_checked"])
        print(f"{stem:18s} admitted {r['admitted']:6d} refused {r['refused']:6d} runs {r['runs']:5d} "
              f"analyses {r['analyses']:5d} not CHECKED {len(r['not_checked'])} {r['seconds']:.0f} s", flush=True)
        for nc in r["not_checked"][:5]:
            print(f"    {nc['lo']} kHz: {nc['status']} {nc['detail'][:150]}", flush=True)
        if a.json:
            Path(a.json).write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
