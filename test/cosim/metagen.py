"""Programs for tests that need no reference model (3.4.2).

The simulator and the RTL are written from one specification, so a rule the specification has
wrong is wrong in both, and lockstep passes. These tests compare a run with another run of the
same chip that must look the same:

    idle     how long a program waited for its host changes nothing it does afterwards, once it
             takes its time anew (2^31 and 2^32 ticks included, 43 s and 86 s at 50 MHz)
    restart  a context restarted after any other program does what the same program does from START
    ended    work that has ended leaves nothing behind for what follows

`python test/cosim/metagen.py idle|restart|ended N [first seed]` runs N programs on the ISS;
sw/tests/test_metamorphic.py runs some of each in CI, and test_cosim.py's test_long_idle runs
idle programs in lockstep on the RTL, whose tick counter it moves on. They found the four cases
of 3.4.2 that decisions D-87 to D-89 describe.
"""

from __future__ import annotations

import collections
import random
import sys
from bisect import bisect_right
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parents[1] / "sw"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from escasm import assemble                      # noqa: E402
from esciss import Machine                       # noqa: E402
from esciss.machine import ISA, RUNNING          # noqa: E402
from progen import _lu_words                     # noqa: E402

M32 = 0xFFFFFFFF
JUMPS = [(1 << 31) - 4000, (1 << 31) + 6000, 3 << 30, (1 << 32) - 9000, (1 << 32) + 4000]
# the instructions whose result is compared (not RDTIME's, a time)
READS = {"GETL", "GETM", "GETC", "GETI", "LDT", "STSH", "GETP"}

# pin 0 carries events, pin 1 is the line unit's, pin 2 is an input
_CFGS = [_lu_words(d=1, n=1, r=2, tx_pins=1, cells=1, P=16, S=8, poly=0x8005),
         _lu_words(d=1, n=1, r=2, tx_pins=1, cells=2, P=4, S=1),
         [1 | 1 << 3 | 2 << 6 | 1 << 11 | 1 << 20, 8 | 4 << 20, 0],
         [1 | 1 << 3 | 2 << 6 | 1 << 11 | 1 << 20 | 1 << 18 | 3 << 12, 9 | 0x80 << 12 | 4 << 20,
          0x2800 | 3 << 16]]
HEAD = (".entry 0, main\n.own 0, 0\n.own 1, 0\n"
        + "".join(f".tape {0x80 + 8 * i}, " + ", ".join(hex(w) for w in b) + "\n"
                  for i, b in enumerate(_CFGS))
        + ".tape 0x10, " + ", ".join(hex(0x9E3779B9 * (i + 1) & M32) for i in range(16)) + "\n")
_WAIT = " RDTIME r0\n SETT r0\n ADDT 0xFFFFFF\n GETL r0\n"       # until the job ends


def _li(r: int, v: int) -> str:
    return f" MOVI r{r}, {v & 0xFFFF}\n MOVHI r{r}, {v >> 16 & 0xFFFF}\n"


def _sync(rng, lo=40, hi=90) -> str:
    return f" RDTIME r2\n ADDI r2, {rng.randrange(lo, hi)}\n SETT r2\n"


def _conf(rng) -> str:
    return _li(3, 3 << 28 | (0x80 + 8 * rng.randrange(len(_CFGS)))) + " LINE r3\n"


KINDS = ("emit expect sample send recv crc off getl mon capt waitp tape exwait reply shift lc cancel "
         "late mbx").split()


def piece(rng, n: int, pop: bool = False) -> str:
    """One piece of a program. It takes its time anew and leaves no register in use. With `pop` a
    wait for the host may stand at each place where the program itself holds no tick: before it
    takes the time, and where only the chip holds one (the end of an EXPECT window or a job)."""
    def host() -> str:
        return " POP r1\n" if pop and rng.random() < 0.5 else ""

    k = rng.choice(KINDS)
    s = host()
    if k == "emit":
        s += _sync(rng) + "".join(f" EMIT 1, {rng.randrange(2)}, 1\n ADDT {rng.randrange(4, 40)}\n"
                                  for _ in range(rng.randrange(1, 7))) + " WAITT\n"
    elif k == "expect":
        s += (_sync(rng) + f" EXPECT {rng.choice([4, 1, 2])}, {rng.choice([0, 4, 1])}, "
              f"{rng.choice(['HOLD', 'ARRIVE'])}, {rng.randrange(128)}\n ADDT {rng.randrange(130, 200)}\n WAITT\n")
    elif k == "exwait":
        s += _sync(rng) + f" EXPECT 4, 4, ARRIVE, {rng.randrange(128)}\n"
        s += " ADDT 200\n WAITT\n" if rng.random() < 0.5 else ""
        s += host()
    elif k == "sample":
        s += _sync(rng) + "".join(f" SAMPLE {rng.choice([2, 0])}, {rng.choice(['LSB', 'MSB'])}\n ADDT 9\n"
                                  for _ in range(rng.randrange(1, 5))) + host() + " GETI r0\n PUSH r0\n"
    elif k == "send":
        s += _conf(rng) + _li(1, rng.choice([0, 7, 8, 40]) << 8 | 0x10 | rng.randrange(2) << 15) + _WAIT
        s += host() + _sync(rng) + " SEND r1\n" + host() + _WAIT + " PUSH r0\n"
    elif k == "recv":
        s += _conf(rng) + _li(1, 1 << 28 | rng.choice([1, 2, 4]) << 8 | 0x50) + " LINE r1\n"
        s += f" RDTIME r2\n SETT r2\n ADDT {rng.choice([100, 900])}\n" + host() + " GETL r0\n PUSH r0\n"
        s += " MOVI r0, 0\n LINE r0\n" if rng.random() < 0.5 else ""
    elif k == "crc":
        s += _conf(rng) + _li(1, 2 << 28 | rng.choice([1, 31, 33, 200]) << 8 | 0x10 | rng.randrange(2) << 16)
        s += " LINE r1\n" + host() + _WAIT + " PUSH r0\n GETM r0, 4\n PUSH r0\n"
    elif k == "off":
        s += _conf(rng) + " MOVI r0, 0\n LINE r0\n"
    elif k == "getl":
        s += _conf(rng) + _WAIT + " PUSH r0\n"
    elif k == "mon":
        s += _li(0, 1 << 31 | rng.randrange(4) << 29 | rng.randrange(3) << 25 | rng.randrange(1, 4) << 23
                 | rng.randrange(3) << 19 | rng.randrange(1, 4) << 17 | rng.choice([0, 5, 40]))
        s += _li(1, rng.randrange(2) << 31 | rng.choice([0, 12, 60, 500])) + " MON r0, r1\n"
        s += " NOP\n" * rng.randrange(12) + f" GETM r0, {rng.randrange(2)}\n PUSH r0\n"
    elif k == "capt":
        s += _li(0, 1 << 31 | rng.randrange(2) << 24 | rng.randrange(8) << 16 | 0x70 << 8 | 0x60) + " CAPT r0\n"
        s += " NOP\n" * rng.randrange(12) + " GETC r0\n PUSH r0\n"
    elif k == "waitp":
        s += _sync(rng, 100, 300) + f" WAITP 4, {rng.choice([0, 4])}\n"
    elif k == "tape":
        s += f" MOVI r0, {rng.randrange(0x20, 0x28)}\n LDT r1, r0, 0\n STT r1, r0, 1\n LDT r2, r0, 1\n PUSH r2\n"
    elif k == "reply":                           # to a receive's end; a late one is dropped
        s += _conf(rng) + _li(1, 1 << 28 | 1 << 8 | 0x50) + " LINE r1\n" + _WAIT + " PUSH r0\n" + host()
        s += rng.choice([" ADDT 60\n", " MOVI r2, 60\n ADDTR r2\n"]) + _li(1, 8 << 8 | 0x10) + " SEND r1\n" + _WAIT
    elif k == "cancel":
        s += _conf(rng) + _li(1, 8 << 8 | 0x10) + _WAIT + _sync(rng, 40, 400) + " SEND r1\n"
        s += " NOP\n" * rng.randrange(4) + " MOVI r0, 0\n LINE r0\n"
    elif k == "shift":
        s += " MOVI r0, 0x1235\n LDSH r0\n" + _sync(rng) + " EMITX 1, LSB, 1\n STSH r0\n PUSH r0\n WAITT\n"
    elif k == "lc":
        s += f" LDLC {rng.randrange(1, 20)}\nq{n}: DJNZ q{n}\n"
    elif k == "late" and rng.random() < 0.15:    # an event counted from an old timer: refused
        s += host() + f" ADDT {rng.randrange(1, 400)}\n" * rng.randrange(1, 3) + " EMIT 1, 1, 1\n"
    elif k == "mbx":
        s += f" MOVI r0, {rng.randrange(9)}\n PUSH r0\n"
    return s


def idle_program(seed: int) -> str:
    rng = random.Random(seed)
    n = rng.randrange(2, 8)
    return HEAD + "main:\n" + "".join(piece(rng, i, True) for i in range(n)) + " HALT\n"


def board(seed: int):
    """Random edges on pin 2; the driven pins read back. A function of the tick it is given."""
    rng = random.Random(seed)
    edges = sorted(rng.randrange(20, 60000) for _ in range(400))

    def b(t: int, out: int, oe: int) -> int:
        return (0xFF & ~4 & ~oe) | (out & oe) | ((bisect_right(edges, t) & 1 ^ 1) << 2)
    return b


def op_name(word: int) -> str:
    info = ISA.by_op.get(word >> 24)
    return info.name if info else "?"


class IdleRun:
    """One idle program on the ISS. A POP gets its word once the chip has been quiet for `quiet`
    ticks and then `idle` ticks more, which pass in steps of 2^29 or less, 12 ticks apart, so that
    the chip sees time pass as it does (it looks at a wait every 4 ticks). Ticks of the record are
    counted without the steps; with `move` false the steps are there and take no time, the run to
    compare with. `events[t]` is what the host does in cycle t: ("pop",), ("push",),
    ("step", d)."""

    def __init__(self, seed: int, idle: int, move: bool = True, quiet: int = 2000, ticks: int = 60000):
        self.image, self.events = assemble(idle_program(seed)), {}
        self.off, bd = 0, board(seed)
        self.m = m = Machine(self.image, board=lambda t, o, oe: bd(t - self.off, o, oe))
        steps, q = [], 0
        rec = m._record_commit

        def record(cm, t):
            rec(cm, t)
            m.commits[-1]["t"] = t - self.off
        m._record_commit = record
        x = m.ctx[0]
        while m.now - self.off < ticks and x.state == RUNNING:
            t = m.now - self.off
            if x.tx:
                m.host_tx_pop(0)
                self._at(t, "pop")
            wait = (op_name(m.imem[x.pc]) == "POP" and not x.rx and not x.fifo and not x.chk.active
                    and not m.lu.busy())
            q = q + 4 if wait else 0
            if steps:
                d = steps.pop()
                if d:
                    self._at(t, "step", d)
                    m.now += d
                    self.off += d
                    for f in x.inflight:
                        f.commit_tick += d
                elif not steps:
                    m.host_rx_push(0, 7)
                    self._at(t, "push")
                    q = 0
            elif q >= quiet:
                left = idle & ~3
                steps = [0] * 4
                while left:
                    d = min(left, 1 << 29)
                    left -= d
                    steps += [0, 0, d if move else 0]
            m.run(4, stop_when_idle=False)
        for i, p in enumerate(m.pins):
            p["t"] = i
        self.ticks = m.now - self.off

    def _at(self, t: int, *what) -> None:
        self.events.setdefault(t, []).append(what)


def _value(c: dict, t0: int = 0):
    name = op_name(c["insn"])
    if name not in READS or c["outcome"] != "C":
        return None
    v = c["post"][f"r{c['insn'] >> 22 & 3}"]
    # a capture record holds a tick: from the start of the run or the restart
    return (v >> 24, v - t0 & 0xFFFFFF) if name == "LDT" and v >> 24 >= 0xF8 else v


def trace(m, t0: int = 0, n0: int = 0, pc0: int = 0) -> list:
    return [(c["t"] - t0, c["pc"] - pc0, op_name(c["insn"]), c["outcome"], _value(c, t0), c["post"]["z"])
            for c in m.commits[n0:]]


def _go(m, ticks: int = 40000) -> None:
    for _ in range(ticks // 4):
        if m.ctx[0].state != RUNNING:
            return
        if m.ctx[0].tx:
            m.host_tx_pop(0)
        m.run(4, stop_when_idle=False)


def idle(seed: int) -> tuple:
    runs = [IdleRun(seed, JUMPS[seed % len(JUMPS)], move) for move in (False, True)]
    return tuple((trace(r.m), r.m.ctx[0].state, r.m.ff.subcode) for r in runs)


def restart(seed: int) -> tuple:
    rng = random.Random(seed)
    first = HEAD + "main:\n" + "".join(piece(rng, i) for i in range(rng.randrange(1, 6)))
    first += rng.choice([" HALT\n", " HALT\n", " EMIT 0, 0, 0\n", "w: JMP w\n"])
    look = rng.choice(["", "", " GETC r0\n", " GETM r0, 0\n", " GETX r0\n", " GETI r0\n",
                       " GETM r0, 3\n PUSH r0\n GETM r0, 4\n", " GETL r0\n"])
    then = (HEAD + "main:\n" + look + "".join(piece(rng, i) for i in range(rng.randrange(1, 6)))
            + " LDLC 600\nzz: DJNZ zz\n MOVI r0, 0x60\n"
            + "".join(f" LDT r1, r0, {i}\n PUSH r1\n" for i in range(3)) + " HALT\n")
    a, b = assemble(first), assemble(then)
    bd, off = board(seed), [1 << 20]             # (the first program sees an even input)
    m = Machine(a, board=lambda t, o, oe: bd(t - off[0], o, oe))
    _go(m, rng.randrange(60, 4000))
    if rng.random() < 0.4 or m.ctx[0].state == RUNNING:
        m.host_ctx_stop(1)
    m.run(200, stop_when_idle=False)
    for i, w in enumerate(b.words):
        m.imem_write(i, w, i >> 8)
    m.tape = list(b.tape)                        # (a restart keeps the tape; START's is the image's)
    m.host_ctx_start(1)
    while m.ctx[0].state != RUNNING:
        m.run(1, stop_when_idle=False)
    t0, n0 = m.now, len(m.commits)
    off[0] = t0
    _go(m)
    f = Machine(b, board=bd)
    _go(f)
    return (trace(f), f.ctx[0].state), (trace(m, t0, n0), m.ctx[0].state)


# everything off, and the queue empty: no piece before this may show in what follows
_REST = (_conf(random.Random(1)) + _WAIT + " MOVI r1, 0\n LINE r1\n MOVI r0, 0\n CAPT r0\n"
         + "".join(_li(0, k << 29) + _li(1, 1 << 31) + " MON r0, r1\n" for k in range(4))
         + " RDTIME r2\n SETT r2\n ADDT 650\n EMIT 3, 3, 3\n ADDT 50\n WAITT\n GETI r0\n MOVI r0, 0\n LDSH r0\n")


def ended(seed: int) -> tuple:
    rng = random.Random(seed)
    pre = "".join(piece(rng, 100 + i) for i in range(rng.randrange(1, 6)))
    suf = " NOP\nsuf: NOP\n" + "".join(piece(rng, i) for i in range(rng.randrange(1, 6))) + " HALT\n"
    out = []
    for p in (" NOP\n", pre):
        img = assemble(HEAD + "main:\n" + p + _REST + suf)
        at, bd, off = img.symbols["suf"], board(seed), [1 << 30]
        m = Machine(img, board=lambda t, o, oe: bd(max(0, t - off[0]), o, oe))
        while m.ctx[0].state == RUNNING and m.ctx[0].pc != at and m.now < 80000:
            if m.ctx[0].tx:
                m.host_tx_pop(0)
            m.run(4, stop_when_idle=False)
        if m.ctx[0].pc != at:                    # the first part faulted: nothing follows it
            return None, None
        t0, n0 = m.now, len(m.commits)
        off[0], m.tape = t0, list(img.tape)
        _go(m)
        out.append((trace(m, t0, n0, at), m.ctx[0].state))
    return tuple(out)


MODES = {"idle": idle, "restart": restart, "ended": ended}


def check(job: tuple) -> str | None:
    """None if the two runs of this seed look the same, else the first difference."""
    mode, seed = job
    a, b = MODES[mode](seed)
    if a == b:
        return None
    for p, q in zip(a[0], b[0]):
        if p != q:
            return f"{mode} seed {seed}: {p} against {q}"
    return f"{mode} seed {seed}: {len(a[0])} and {len(b[0])} commits, end {a[1:]} against {b[1:]}"


def main() -> int:
    from multiprocessing import Pool
    mode, n = sys.argv[1], int(sys.argv[2])
    first = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    with Pool(4) as pool:
        bad = [r for r in pool.imap(check, [(mode, s) for s in range(first, first + n)], chunksize=8) if r]
    kinds = collections.Counter(r.split("'")[1] if "'" in r else "length" for r in bad)
    print(f"{mode}: {n} programs, {len(bad)} differ {dict(kinds) or ''}")
    print("\n".join(bad[:5]))
    return int(bool(bad))


if __name__ == "__main__":
    sys.exit(main())
