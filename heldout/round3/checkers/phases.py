"""Stop the driving copy of a pair in each phase of longer cases: python .../phases.py NAME [--json FILE] [--jobs N] CASE ...

scripts/takeovers.py stops a program at every tick of its shortest case. Here the cases are longer, and the stops are those
around each change of the line: from BEFORE ticks before it to AFTER ticks after it, and EVERY ticks apart in between.
Each is tried with the lead copy driving and with the understudy driving, by that script's own sweep: the run with the stop
has to be the same as the one without, pins, mailboxes and registers, within 24 ticks, and then the rest is the same too,
the next exchange included. Some stops of each case are also played to the end and judged by the checker: the pair, and a
single copy stopped at the same tick."""
import argparse
import json
import os
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ["COSIM_CASES"] = "round3"
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts"))
import takeovers as T  # noqa: E402

BEFORE, AFTER, EVERY, PLAYED = 4, 28, 997, 6
_snapshot = T.snapshot


def undisturbed(name):
    return T.to_the_end((name, 0, None, True, False))


def part(job):
    name, driver, first, last, ticks = job
    wanted = set(ticks)
    T.snapshot = lambda m: _snapshot(m) if m.now in wanted else None
    return T.sweep((name, driver, first, last, True, False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("case", nargs="+", help="part of a case's name in the co-simulation")
    ap.add_argument("--json")
    ap.add_argument("--jobs", type=int, default=12)
    a = ap.parse_args()
    names = [n for n in T.FIRMWARE_CASES if n.startswith(f"r3_{a.name}_") and any(c in n for c in a.case) and "_build" not in n]
    out = {}
    with ProcessPoolExecutor(a.jobs) as pool:
        refs = dict(zip(names, pool.map(undisturbed, names)))
        sweeps, ends = [], []
        for n in names:
            end, moves = T.FIRMWARE_CASES[n][1], refs[n]["moves"]
            own = set(moves)                                       # when the chip's pins change
            r = T.Run(n, 0)
            marks = own | {t for t in range(0, end, EVERY)}
            out[n] = {"ticks": end, "errors_undisturbed": refs[n]["errors"], "stops": [0, 0], "seen": [0, 0], "what": [], "at": [],
                      "played": 0, "played_wrong": 0, "alone": 0, "alone_wrong": 0}
            board = r.board
            if hasattr(board, "levels"):                           # and when the line does
                r.m.run(end, stop_when_idle=False)
                marks |= {t for p in board.levels for t, _ in p if t > 0}
            ticks = sorted({t for m in marks for t in range(m - BEFORE, m + AFTER) if 0 <= t < end - T.SETTLE})
            size = max(1, len(ticks) // 6)
            for d in (0, 1):
                for i in range(0, len(ticks), size):
                    some = ticks[i:i + size]
                    sweeps.append((n, pool.submit(part, (n, d, some[0], some[-1] + 1, some))))
            rng = random.Random(n)
            places = sorted(rng.sample(sorted(own), min(PLAYED, len(own))))
            ends += [(n, pool.submit(T.to_the_end, (n, d, t, pair, False))) for t in places for d, pair in ((0, True), (1, True), (0, False))]
            print(f"{n}: {len(ticks)} ticks around {len(marks)} marks", flush=True)
        for n, f in sweeps:
            r, x = f.result(), out[n]
            x["stops"][r["driver"]] += r["stops"]
            x["seen"][r["driver"]] += r["bad"]
            x["what"] = sorted({*x["what"], *r["what"]})
            x["at"] += [(r["driver"], t) for t in r["bad_at"]]
        for n, f in ends:
            r, x = f.result(), out[n]
            k = "played" if r["pair"] else "alone"
            x[k] += 1
            x[f"{k}_wrong"] += bool(r["errors"]) or (r["pair"] and r["trace"] != refs[n]["trace"])
    for n, x in out.items():
        print(f"{n}: stops {x['stops']}, seen {x['seen']} {x['what']}; to the end {x['played_wrong']} of {x['played']} wrong; "
              f"a single copy {x['alone_wrong']} of {x['alone']} wrong {x['errors_undisturbed'] or ''}")
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    return any(sum(x["seen"]) or x["played_wrong"] or x["errors_undisturbed"] for x in out.values())


if __name__ == "__main__":
    sys.exit(main())
