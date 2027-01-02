"""Every program the admission kernel accepts, run at random, each first commit attempt compared
with its certified states (docs/28-CONTRACTS.md, "Admission certificates").

    python contracts/results/kernel_soundness.py [TICKS] [SEEDS] [JOBS]     (from the repository)
    python contracts/results/kernel_soundness.py random [PROGRAMS] [JOBS]   random programs instead (6,000)
    python contracts/results/kernel_soundness.py paired [PROGRAMS] [JOBS]   the same in a context with its partner's slots
    python contracts/results/kernel_soundness.py two [PROGRAMS] [JOBS]      two of them in a pair with an understudy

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
    from test_escproof import Follow, Noise
    path = REPO / "firmware" / name
    image = assemble(path.read_text(encoding="utf-8"), base_dir=path.parent, name=name)
    try:
        cert = certify(image, CLOCK)
        admit(image, json.loads(json.dumps(cert)), CLOCK)
    except Exception:
        return name, None, []
    ctxs = [int(k) for k in cert["contexts"]]
    rng = random.Random(f"{name}:{seed}")
    quiet, dense = seed % 2 == 1, seed % 4 < 2
    a, b = Noise(rng, 8), Noise(rng, 5)
    if quiet:
        a.next = b.next = 1 << 40
    m = Machine(image, board=lambda t, out, oe: (a.at(t) & ~oe) | (out & oe), board_b=lambda t, ob: b.at(t))
    follow = Follow(image, cert)
    for _ in range(ticks):
        if rng.random() < (0.02 if dense else 0.0005):
            m.host_rx_push(rng.choice(ctxs), rng.getrandbits(32) if rng.random() < 0.5 else rng.randrange(64))
        follow.tick(m)
        for k in ctxs:
            if m.ctx[k].tx and rng.random() < (0.5 if dense else 0.01):
                m.host_tx_pop(k)
        del m.pins[:], m.commits[:]
    return name, follow.checked, [(seed, *x) for x in follow.outside]


def run_random(seed, kind="one"):
    """(admitted, runs that faulted, admitted without escert's CHECKED), or None if it does not fit a page."""
    from escasm import assemble
    from escasm.asm import AsmError
    from escert import certify as escert
    from esciss import Machine
    from escproof import admit, certify
    from escproof.kernel import Rejected
    from test_escproof import Noise, duo, paired, random_program
    rng = random.Random(seed)
    try:
        image = (duo(rng) if kind == "two" else assemble(paired(rng, rng.randrange(4))) if kind == "paired"
                 else assemble(random_program(rng)))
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
    return 1, faults, int(any(c.status != "CHECKED" for c in escert(image)))


def main_random(kind, programs=6000, jobs=8):
    with ProcessPoolExecutor(jobs) as ex:
        rows = [r for r in ex.map(run_random, range(programs), [kind] * programs, chunksize=20) if r is not None]
    admitted, faults, unchecked = (sum(c) for c in zip(*rows))
    print(f"{len(rows):,} random programs, {admitted:,} admitted, {faults} of their runs faulted, "
          f"{unchecked} admitted that escert leaves open")
    return 1 if faults else 0


if __name__ == "__main__":
    kinds = {"random": "one", "paired": "paired", "two": "two"}
    if sys.argv[1:2] and sys.argv[1] in kinds:
        sys.exit(main_random(kinds[sys.argv[1]], *map(int, sys.argv[2:])))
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
