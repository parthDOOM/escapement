"""The admission kernel's soundness check, as sw/tests/test_escproof.py's
test_library_states_lie_inside_their_certified_states runs it, on the round-2 programs the
kernel accepts: every context's first commit attempt must lie inside its certified state.
Each program runs 20,000 ticks per seed, with input pins that change at random or stay quiet
and with sparse (6 words) or dense (a word every 150 to 400 ticks) mailbox traffic.
Usage: python soundness-round2.py REPO [SEEDS] [PROGRAM,...]"""
import random
import sys
from pathlib import Path

repo = Path(sys.argv[1]).resolve()
seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 12
sys.path[:0] = [str(repo / "sw"), str(repo / "sw" / "tests")]
import test_escproof as T  # noqa: E402  (its helpers: certify, admit, State, concrete, covers, Noise)
from escasm import assemble  # noqa: E402
from esciss import Machine  # noqa: E402

PROGS = ["dmx512_rx", "hd44780", "hdlc", "i2s_tx", "joybus_console", "midi_rx", "smbus_host"]
PROGS = sys.argv[3].split(",") if len(sys.argv) > 3 else PROGS
total = 0
for name in PROGS:
    path = repo / "firmware" / f"{name}.asm"
    image = assemble(path.read_text(encoding="utf-8"), base_dir=path.parent, name=path.name)
    cert = T.certify(image, T.CLOCK)
    T.admit(image, cert, T.CLOCK)
    ctxs = [int(k) for k in cert["contexts"]]
    states = {k: {int(pc): T.State.from_json(s) for pc, s in cert["contexts"][str(k)].items()} for k in ctxs}
    n_prog = 0
    for seed in range(seeds):
        for quiet in (False, True):
            for dense in (False, True):
                rng = random.Random(seed * 4 + 2 * quiet + dense)
                a, b = T.Noise(rng, 8), T.Noise(rng, 5)
                qa, qb = rng.getrandbits(8), rng.getrandbits(5)
                pa = (lambda t: qa) if quiet else a.at
                pb = (lambda t: qb) if quiet else b.at
                m = Machine(image, board=lambda t, out, oe, pa=pa: (pa(t) & ~oe) | (out & oe),
                            board_b=lambda t, ob, pb=pb: pb(t))
                if dense:
                    pushes, t = {}, rng.randrange(400)
                    while t < 20_000:
                        pushes[t] = (rng.choice(ctxs), rng.getrandbits(32))
                        t += rng.randrange(150, 400)
                else:
                    pushes = {rng.randrange(20_000): (rng.choice(ctxs), rng.getrandbits(32)) for _ in range(6)}
                first = {k: True for k in ctxs}
                for _ in range(20_000):
                    if m.now in pushes:
                        m.host_rx_push(*pushes[m.now])
                    attempts = [k for k in ctxs if m.now >= k + 3 and m.now % 4 == (k + 3) % 4
                                and m.ctx[k].state == 1]
                    for k in attempts:
                        if first[k]:
                            pc = m.ctx[k].pc
                            small = T.concrete(m, k)
                            assert T.covers(states[k][pc], small), (name, seed, quiet, dense, m.now, k, pc)
                            n_prog += 1
                    before = len(m.commits)
                    m.run(1, stop_when_idle=False)
                    mine = {c["ctx"]: c for c in m.commits[before:]}
                    for k in attempts:
                        first[k] = k in mine and mine[k]["outcome"] != "W"
                    for k in ctxs:
                        if m.ctx[k].tx and rng.random() < 0.5:
                            m.host_tx_pop(k)
    total += n_prog
    print(f"{name:16s} {n_prog:8,d} first commit attempts, all inside their certified states", flush=True)
print(f"total {total:,d}")
