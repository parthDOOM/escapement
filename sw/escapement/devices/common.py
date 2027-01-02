"""What the other ends share: levels that change at given ticks, and time that passes quickly while nothing can happen."""
from __future__ import annotations

from .. import _ready  # noqa: F401
from ..problems import Problem
from ..reading import fields, hexbytes, sequence, spell, whole

from esciss.decode import decode  # noqa: E402

RUNNING = 1
QUEUED = ("EMIT", "EMITR", "EMITX", "SAMPLE")


class World:
    """The pins of bank A as the other end drives them, {pin: [(tick, level), ...]} in order, with pull-ups where neither it
    nor the chip drives. Keeps the edges of the named pins, and not every tick. A device that has `next(t)`, the tick at which
    it does something by itself, can be left out of the ticks before that."""

    def __init__(self, drives=None, watch=None, devices=()):
        self.drives = {p: list(v) for p, v in (drives or {}).items()}
        self.devices, self.bus, self.moved = list(devices), 0xFF, 0
        for p, v in self.drives.items():                     # before its first change a pin has its first level
            self.bus = self.bus & ~(1 << p) | v[0][1] << p if v and v[0][0] <= 0 else self.bus
        self.watch = dict(watch or {})
        self.edges = {n: [[0, self.bus >> p & 1]] for n, p in self.watch.items()}
        self.fights, self.chip = [], None

    def add(self, pin, changes):
        self.drives.setdefault(pin, []).extend(changes)

    def __call__(self, t, out, oe):
        if t < 0:
            return self.bus
        self.chip, low, high = (out, oe), 0, 0
        for p, v in self.drives.items():
            while len(v) > 1 and v[1][0] <= t:
                v.pop(0)
            if v and v[0][0] <= t:
                low, high = (low, high | 1 << p) if v[0][1] else (low | 1 << p, high)
        for d in self.devices:
            a, b = d.step(t, self.bus)
            low, high = low | a, high | b
        fight = (oe & out & low | oe & ~out & high) & 0xFF
        if fight:
            self.fights.append((t, fight))
        level = (oe & out | ~oe & ~low) & 0xFF
        if level != self.bus:
            for n, p in self.watch.items():
                if (level ^ self.bus) >> p & 1:
                    self.edges[n].append([t, level >> p & 1])
            self.bus, self.moved = level, t
        return level

    def next(self, t):
        """The next tick from t on at which the other end changes a pin or looks at one, or None."""
        ahead = [c for v in self.drives.values() for c, _ in v if c >= t]
        return min([*ahead, *(n for d in self.devices if (n := d.next(t)) is not None)], default=None)


def _quiet(m, world, until):
    """How many ticks can be left out because nothing in the chip or around it changes in them: a multiple of eight, so that
    every context's slots stay where they are. 0 if anything may happen."""
    t = m.now
    if t - world.moved < 8 or m.outputs() != world.chip or not all(hasattr(d, "next") for d in world.devices) or m.lu.mode or m.mon.owner is not None or m._ctx_start or any(v is not None for v in m._host_rx_push):
        return 0
    ahead = [until, world.next(t)]
    if m.cap.en or m.cap.stage:
        if m.cap.stage or m.cap.snap:
            return 0
        ahead.append(-(-t >> 24) << 24)                      # a record of its own at every wrap of its 24-bit time
    for k, x in enumerate(m.ctx):
        if x.fifo:
            ahead.append(x.fifo[0].deadline)
        if x.state != RUNNING:
            continue
        inst = decode(m.imem[m.imem_index(k, x.pc)])
        left = (x.tmr - t + (1 << 31)) % (1 << 32) - (1 << 31)
        if inst.name == "POP" and not x.rx or inst.name in QUEUED and len(x.fifo) == 4:      # (a full queue frees a place when its first is due)
            continue
        if inst.name == "WAITP" and (m.s2 & inst.f["mask"]) == inst.f["value"] or inst.name not in ("WAITP", "WAITT") or x.passed or left <= 0:
            return 0
        ahead.append(t + left)
    n = min(a for a in ahead if a is not None) - t - 8
    return max(0, n - n % 8)


def leap(m, n):
    """Leave n ticks out: everything that is due at a tick is due n later."""
    for x in m.ctx:
        for f in x.inflight:
            f.commit_tick += n
    m.now += n


def pass_time(m, world, until, stop=lambda: False, leaps=True):
    """Simulate to the tick `until`, or to a fault, or to `stop()`."""
    while m.now < until and not m.ff.valid and not stop():
        n = _quiet(m, world, until) if leaps else 0
        if n >= 32:
            leap(m, n)
        else:
            m.run(min(8 - m.now % 8, until - m.now), stop_when_idle=False)     # (`stop` is asked at the same ticks with leaps and without)


def first_wrong(want, got, what="byte", show="{:02X}".format, at=None, us=None):
    """The first place where two lists differ, as a mismatch without its step, or None."""
    for j in range(max(len(want), len(got))):
        a, b = (x[j] if j < len(x) else None for x in (want, got))
        if a != b:
            bad = {"what": f"{what} {j + 1}", "index": j, "expected": "nothing more" if a is None else show(a), "actual": "nothing more" if b is None else show(b)}
            return bad | ({"us": round(at[j], 3)} if at and j < len(at) else {"us": round(us, 3)} if us is not None else {})
    return None


def edges(line):
    return [[t, v] for t, v in enumerate(line) if not t or v != line[t - 1]]


def memory_after(raw, steps=32):
    """[{"offset", "data"}]: what the chip's own host has to find in the memory in the end."""
    after = []
    for i, x in enumerate(sequence(raw.get("memory_after", []), "peer.memory_after", 0, steps), 1):
        at = f"peer.memory_after[{i}]"
        fields(x, at, ["offset", "data"])
        data = hexbytes(x["data"], f"{at}.data", 1, 256)
        after.append({"offset": whole(x["offset"], f"{at}.offset", 0, 256 - len(data)), "want": data})
    return after


def memory_read(plan, tape):
    """What is there, {} if the project does not ask. `tape` is the whole memory."""
    memory = [{"offset": x["offset"], "expected": spell(x["want"]), "read": " ".join(f"{w:02X}" for w in tape[x["offset"]:x["offset"] + len(x["want"])])}
              for x in plan["memory_after"]]
    wrong = next((x for x in memory if x["expected"] != x["read"]), None)
    return {**({"host_reads": memory} if memory else {}),
            **({"mismatch": {"what": f"the memory from {wrong['offset']}", "expected": wrong["expected"], "actual": wrong["read"]}} if wrong else {})}


def no_conflict(world, out):
    """Two drivers on one wire are wrong whatever was received."""
    if world.fights and "mismatch" not in out:
        t, pins = world.fights[0]
        out["mismatch"] = {"what": "the wires", "expected": "one driver on each", "actual": f"two on pin {pins.bit_length() - 1} at tick {t}"}
    return out


__all__ = ["Problem", "World", "edges", "first_wrong", "leap", "memory_after", "memory_read", "no_conflict", "pass_time"]
