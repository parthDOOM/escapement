"""Compare a cycle model against the recovered gate netlist, many runs at once.

    python test/puzzle/compare.py --puzzle-repo PUZZLE_REPO [--boards N] [--seed S]
        [--floating 0|1]

`run_lanes(net, seqs)` returns, per sequence, the (O, success) after every edge from the
netlist; `first_difference` reports where a model departs from it. Exit status 1 on any
difference.
"""

from __future__ import annotations

import argparse
import random
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "sw"))
from gatenet import GateNet  # noqa: E402
from stimuli import suite  # noqa: E402
from escmodels.starchip import StarChip  # noqa: E402


def run_lanes(net: GateNet, seqs, width: int = 512):
    """Netlist outputs after each edge for each sequence (sequences padded with idle edges)."""
    out = []
    for at in range(0, len(seqs), width):
        batch = seqs[at:at + width]
        L, T = len(batch), max(len(s) for s in batch)
        sim = net.sim(lanes=L)
        res = [[] for _ in batch]
        for t in range(T):
            pins = [0, 0, 0]
            for lane, s in enumerate(batch):
                r, e, i = s[t] if t < len(s) else (1, 0, 0)
                pins[0] |= r << lane
                pins[1] |= e << lane
                pins[2] |= i << lane
            sim.cycle(*pins)
            Os = [sim.out(f"O[{b}]") for b in range(8)]
            su = sim.out("success")
            for lane, s in enumerate(batch):
                if t < len(s):
                    o = sum(((Os[b] >> lane) & 1) << b for b in range(8))
                    res[lane].append((o, (su >> lane) & 1))
        out += res
    return out


def model_run(seq, model_cls=StarChip):
    m = model_cls()
    return [m.edge(*x) for x in seq]


def first_difference(a, b):
    for t, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return t, x, y
    if len(a) != len(b):                            # one ran out: the first missing step
        t = min(len(a), len(b))
        return t, a[t] if t < len(a) else None, b[t] if t < len(b) else None
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--puzzle-repo", type=Path, required=True)
    ap.add_argument("--boards", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--floating", type=int, choices=(0, 1), default=0,
                    help="value of the undriven net_589 in both the netlist and the model")
    args = ap.parse_args()
    net = GateNet(args.puzzle_repo, ties={"net_589": args.floating})
    cases = suite(random.Random(args.seed), args.boards)
    gold = run_lanes(net, [s for _, s in cases])
    bad = Counter()
    replies = Counter()
    for (name, seq), g in zip(cases, gold):
        d = first_difference(g, model_run(seq, lambda: StarChip(args.floating)))
        if d:
            if not bad[name]:
                print(f"{name}: edge {d[0]} netlist {d[1]} model {d[2]}")
            bad[name] += 1
        replies[bytes(o for o, _ in g if o).split(b"\0")[0][:16]] += 1
    edges = sum(len(s) for _, s in cases)
    print(f"{len(cases)} sequences, {edges} edges; replies seen: "
          + ", ".join(f"{k.decode(errors='replace')!r} x{v}" for k, v in replies.most_common()))
    print("differences:", dict(bad) if bad else "none")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
