"""Every program the admission kernel accepts, run at random, each first commit attempt compared
with its certified states (docs/28-CONTRACTS.md, "Admission certificates").

    python contracts/results/kernel_soundness.py [TICKS] [SEEDS] [JOBS]     (from the repository)
    python contracts/results/kernel_soundness.py random [PROGRAMS] [JOBS]   random programs instead (6,000)

Input pins change at random, or stay quiet; the hosts push and pop at random, densely or hardly
at all. A state outside its certified one is a bug in the kernel or in the simulator. A random program
the kernel admits runs with its input low, high and changing, and must not fault."""

import json
import random
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "sw"), str(REPO / "sw" / "tests")]
CLOCK = 25_000_000


def run(name, ticks, seed):
    from escasm import assemble
    from esciss import Machine
    from escproof import admit, certify
    from test_escproof import Noise, concrete, inside, parsed
    path = REPO / "firmware" / name
    image = assemble(path.read_text(encoding="utf-8"), base_dir=path.parent, name=name)
    try:
        cert = certify(image, CLOCK)
        admit(image, json.loads(json.dumps(cert)), CLOCK)
    except Exception:
        return name, None, []
    ctxs = [int(k) for k in cert["contexts"]]
    states = {k: parsed(cert, k) for k in ctxs}
    rng = random.Random(f"{name}:{seed}")
    quiet, dense = seed % 2 == 1, seed % 4 < 2
    a, b = Noise(rng, 8), Noise(rng, 5)
    if quiet:
        a.next = b.next = 1 << 40
    m = Machine(image, board=lambda t, out, oe: (a.at(t) & ~oe) | (out & oe), board_b=lambda t, ob: b.at(t))
    first, checked, bad = {k: True for k in ctxs}, 0, []
    for _ in range(ticks):
        if rng.random() < (0.02 if dense else 0.0005):
            m.host_rx_push(rng.choice(ctxs), rng.getrandbits(32) if rng.random() < 0.5 else rng.randrange(64))
        due = [k for k in ctxs if m.now >= k + 3 and m.now % 4 == (k + 3) % 4 and m.ctx[k].state == 1]
        for k in due:
            if first[k]:
                small = concrete(m, k)
                checked += 1
                if not inside(states[k][m.ctx[k].pc], small):
                    bad.append((seed, m.now, k, m.ctx[k].pc))
        before = len(m.commits)
        m.run(1, stop_when_idle=False)
        mine = {c["ctx"]: c for c in m.commits[before:]}
        for k in due:
            first[k] = k in mine and mine[k]["outcome"] != "W"
        for k in ctxs:
            if m.ctx[k].tx and rng.random() < (0.5 if dense else 0.01):
                m.host_tx_pop(k)
        del m.pins[:], m.commits[:]
    return name, checked, bad


def run_random(seed):
    """(admitted, runs that faulted, admitted without escert's CHECKED), or None if it does not fit a page."""
    from escasm import assemble
    from escasm.asm import AsmError
    from escert import certify as escert
    from esciss import Machine
    from escproof import admit, certify
    from escproof.kernel import Rejected
    from test_escproof import Noise, random_program
    try:
        image = assemble(random_program(random.Random(seed)))
    except AsmError as error:
        if "exceeds" in str(error):
            return None
        raise
    try:
        admit(image, json.loads(json.dumps(certify(image, CLOCK))), CLOCK)
    except Rejected:
        return 0, 0, 0
    noise, faults = Noise(random.Random(seed), 8), 0
    for board in (lambda t, out, oe: 0, lambda t, out, oe: 0xFF, lambda t, out, oe: noise.at(t)):
        m = Machine(image, board=board)
        m.run(4500)
        faults += m.final_state()["first_fault"]["valid"]
    return 1, faults, int(escert(image)[0].status != "CHECKED")


def main_random(programs=6000, jobs=8):
    with ProcessPoolExecutor(jobs) as ex:
        rows = [r for r in ex.map(run_random, range(programs), chunksize=20) if r is not None]
    admitted, faults, unchecked = (sum(c) for c in zip(*rows))
    print(f"{len(rows):,} random programs, {admitted:,} admitted, {faults} of their runs faulted, "
          f"{unchecked} admitted that escert leaves open")
    return 1 if faults else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["random"]:
        sys.exit(main_random(*map(int, sys.argv[2:])))
    ticks, seeds, jobs = (int(x) for x in (sys.argv[1:] + ["40000", "4", "8"][len(sys.argv) - 1:]))
    got: dict = {}
    with ProcessPoolExecutor(jobs) as ex:
        fs = [ex.submit(run, p.name, ticks, s) for p in sorted((REPO / "firmware").glob("*.asm")) for s in range(seeds)]
        for f in as_completed(fs):
            name, checked, bad = f.result()
            if checked is not None:
                n, b = got.get(name, (0, []))
                got[name] = n + checked, b + bad
    for name in sorted(got):
        n, bad = got[name]
        print(f"{name[:-4]:20s}{n:>9,} first commit attempts, " + ("all inside their certified states" if not bad
                                                                else f"{len(bad)} OUTSIDE: {bad[:3]}"))
    print(f"{len(got)} programs, {sum(n for n, _ in got.values()):,} attempts, "
          f"{sum(len(b) for _, b in got.values())} outside")
    sys.exit(1 if any(b for _, b in got.values()) else 0)
