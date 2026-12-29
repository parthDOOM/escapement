"""python -m escrtl FOLDER [-o FILE] [--yosys PATH] [--check]

Translates the chip whose Verilog is in FOLDER. FOLDER/chip.yaml names its files, clock and pins;
if there is none, --yosys drafts it, to be looked at and changed. With --yosys the Verilog is read
again and FOLDER/netlist.json.gz rewritten; without it the kept netlist is used, so that everything
after Yosys runs anywhere. Before a program is written it has done on the simulator what the netlist
says, for 1,000 steps. --check plays 6,000 inputs that reach the design's decisions to the original,
under Icarus Verilog, and to the program, on the simulator, and compares every output.

A design too long for one program becomes two that run in step: FILE and FILE with _2. For speed:
--two --trials 2500 --starts 22 --seconds 2000, which takes minutes on all cores.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

from . import Unsupported, compile_chip, draft, fastest, keep, load, refresh
from .check import check, differs


def main() -> int:
    ap = argparse.ArgumentParser(prog="escrtl", usage=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("-o", "--output", type=Path, help="write the program here (default: standard output)")
    ap.add_argument("--yosys", help="read the Verilog again with this Yosys")
    ap.add_argument("--top", help="for a draft: the top module")
    ap.add_argument("--clock", choices=("timer", "pin", "pins"), help="for a draft: the chip's own time, one clock pin, any change of the pins")
    ap.add_argument("--drop", default="", help="for a draft: outputs to leave out, with commas")
    ap.add_argument("--one", dest="two", action="store_false", default=None, help="one program, or none")
    ap.add_argument("--two", dest="two", action="store_true", help="two programs, which are faster")
    ap.add_argument("--trials", type=int, default=500, help="how many programs to try; more can find a better one")
    ap.add_argument("--starts", type=int, default=1, help="for the fastest program: search from this many starting points, on all cores")
    ap.add_argument("--seconds", type=float, default=120, help="where to stop, for each start, with a design that is far too big")
    ap.add_argument("--check", nargs="?", type=int, const=6000, metavar="STEPS")
    ap.add_argument("--iverilog", default="iverilog")
    a = ap.parse_args()
    say = lambda x: print(x, file=sys.stderr, flush=True)      # noqa: E731
    try:
        if not (a.folder / "chip.yaml").exists():
            if not a.yosys:
                say(f"{a.folder}/chip.yaml is missing; --yosys PATH drafts it")
                return 2
            with tempfile.TemporaryDirectory() as t:
                spec, data = draft.draft(a.folder, a.yosys, Path(t) / "n.json", a.top, a.clock, tuple(x for x in a.drop.split(",") if x))
            (a.folder / "chip.yaml").write_text(draft.text(spec), encoding="utf-8", newline="\n")
            keep(a.folder, data)
            say(f"drafted {a.folder}/chip.yaml: {draft.summary(spec)}")
        elif a.yosys:
            refresh(a.folder, a.yosys)
        chip = load(a.folder)
        k = dict(seconds=a.seconds, two=a.two, trials=a.trials)
        p = fastest(chip, a.starts, os.cpu_count() or 1, **k) if a.starts > 1 else compile_chip(chip, **k)
    except Unsupported as e:
        say(f"{a.folder.name}: cannot be translated: {e}")
        return 1
    except FileNotFoundError as e:
        say(f"no Yosys at {e.filename}" if e.filename == a.yosys else str(e))
        return 2
    if not a.check and (wrong := differs(chip, p)):
        say(f"{a.folder.name}: a fault in this translator, nothing written: {wrong}")
        return 1
    if a.check:                                  # before anything is written, too
        try:
            r = check(a.folder, chip, p, a.check, a.iverilog, a.yosys)
        except FileNotFoundError:
            say(f"no Icarus Verilog at {a.iverilog}: not checked against the original, nothing written")
            return 2
        if r.wrong:
            say(r.text())
            return 1
    if a.output:
        a.output.write_text(p.text, encoding="utf-8", newline="\n")
        for t in p.more:
            a.output.with_stem(a.output.stem + "_2").write_text(t, encoding="utf-8", newline="\n")
        unit = {"timer": "clocks of the chip", "pin": "clocks", "pins": "changes of the pins"}[chip.clock]
        period = p.image().symbols["PERIOD"]
        say(f"{chip.name}: {p.words} words{' in two programs' if p.more else ''}, {p.tape} tape words, "
            f"a step every {period} ticks: {50_000_000 // period:,} {unit} a second at 50 MHz")
    else:
        for t in (p.text, *p.more):
            sys.stdout.buffer.write(t.encode())
    if a.check:
        say(r.text())
        return 0 if r.ok else 1
    for n in chip.notes:
        say("note: " + n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
