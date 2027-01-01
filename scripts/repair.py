"""Repair a program while it is in use: python scripts/repair.py [--seed N] [--json FILE] [--moments]

`i2c_eeprom` as released in version 3.4.2 has a real fault, found on a bench with two loose wires: a change on a pin it
does not use, a few ticks before SCL falls, makes it lose a clock (fpga/esp32/README.md, "A fault it found"). Here the
corrected program serves an I2C controller while the faulty one runs beside it as the silent copy. A host then finds the
fault, replaces the program and hands the pins to the new one, with the commands of docs/12-HOST-PROTOCOL.md. The chip
is the simulator, the controller a model that checks every acknowledgement and every byte it reads. test/test_repair.py
runs the same steps on the chip's Verilog, through its SPI pins.

--moments looks at the fault alone: one change of one unused pin, at each of the 9 ticks up to each of 11 falls of SCL.

Three runs without the repair come first: the faulty program alone, the faulty program driving the pair, and the
corrected one alone. Every run has the same loose wires and the same transfers."""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "sw")]

from escasm import assemble, assemble_file  # noqa: E402
from escert import certify  # noqa: E402
from esciss import Machine  # noqa: E402
from escmodels import Board, I2cController  # noqa: E402
from escmodels.board import Device  # noqa: E402
from eschost import Host  # noqa: E402
from eschost.live import plan_update, with_understudy  # noqa: E402

MHZ = 25
MEMORY = [a * 37 + 11 & 255 for a in range(256)]      # what the EEPROM holds before the first transfer
HALTED = 2                               # a context's state in READ_DBG 7, bits 3 and 2
SCL, SDA, LOOSE = 2, 3, (0, 1)
DEV = 0x50
OLD = (REPO / "scripts" / "repair" / "i2c_eeprom_342.asm").read_text(encoding="utf-8")
# the diagnostic copy: in the two places where the old program looks at the pins a second time, stop if SCL has fallen
# between the looks
LOOKS = {"lo1": "    GETP  r1                    ; an unwatched pin changed: re-take the sample\n    JMP   lo1\n",
         "lo0": "    GETP  r1\n    JMP   lo0\n"}
TRAPPED = OLD
for _at, _look in LOOKS.items():
    assert OLD.count(_look) == 1
    TRAPPED = TRAPPED.replace(_look, _look.replace(f"    JMP   {_at}\n",
                              f"    TSTI  r1, 1 << 2            ; SCL low by now: a clock is lost\n    JNZ   {_at}\n    HALT\n"))


class LooseWires(Device):
    """The unused pins move at random moments, up to `every` ticks apart."""

    def __init__(self, seed, every=1600):
        self.rng, self.every = random.Random(seed), every
        self.next = {p: self.rng.randrange(every) for p in LOOSE}
        self.v = dict.fromkeys(LOOSE, 0)

    def step(self, t, bus):
        low = high = 0
        for p in LOOSE:
            if t >= self.next[p]:
                self.v[p] ^= 1
                self.next[p] = t + 1 + self.rng.randrange(self.every)
            low, high = low | (not self.v[p]) << p, high | self.v[p] << p
        return low, high


class Controller(I2cController):
    """Transfers without end: write two bytes, read them back, read on from where the last read ended. It knows what each
    has to bring, and notes when each ended. `addressed=False` for a time makes it send only reads without an address."""

    def __init__(self, seed, gap=1500):
        super().__init__(SCL, SDA, [], mode="fast")
        self.rng, self.gap = random.Random(seed), gap
        self.mem, self.pointer = dict(enumerate(MEMORY)), None
        self.ended, self.want, self.stop, self.addressed = [], [], False, True
        self.script = self._endless()
        self._gen = self._run()

    def _endless(self):
        n = 0
        while not self.stop:
            a = 8 * self.rng.randrange(32) + self.rng.randrange(6)
            data = [n >> 8 & 255, n & 255]
            if self.addressed or self.pointer is None:
                self.mem.update({a: data[0], a + 1: data[1]})
                self.want.append(("write", [True] * 4, []))
                yield ("write", DEV, a, data)
                self.want.append(("read", [True] * 3, data))
                yield ("read", DEV, a, 2)
                self.pointer = a + 2
            byte = self.mem[self.pointer]
            self.pointer = self.pointer + 1 & 255
            self.want.append(("read on", [True], [byte]))
            yield ("cur", DEV, 1)
            n += 1

    def _start(self):
        yield from self._hold(self.gap)
        yield from super()._start()

    def step(self, t, bus):
        r = super().step(t, bus)
        if len(self.results) > len(self.ended):
            self.ended.append(t)
        return r

    def wrong(self):
        """[(number, what, got)] of the transfers that did not bring what they had to."""
        return [(i, w[0], r["acks"], r["data"]) for i, (r, w) in enumerate(zip(self.results, self.want))
                if (r["acks"], r["data"]) != (w[1], w[2])]


def machine(image, board, tape=MEMORY):
    m = Machine(image, board=board, record=False)
    m.tape[:256] = tape                  # the host's WRITE_TAPE before the start
    return m


class Chip:
    """The simulator behind the chip's SPI port: a frame takes its time at `sck` MHz, and acts when it ends."""

    def __init__(self, image, *devices, sck=2):
        self.board = Board(*devices, record=False)
        self.m, self.page, self.sck = machine(image, self.board), 0, sck

    def begin(self, host):
        """The image is loaded and running."""

    def run(self, ticks):
        self.m.run(ticks, stop_when_idle=False)

    @property
    def now(self):
        return self.m.now

    def tape(self, host):
        """The end of the run, and what the tape holds."""
        return list(self.m.tape)

    def __call__(self, tx):
        m, c = self.m, tx[0]
        m.run(8 * len(tx) * MHZ // self.sck, stop_when_idle=False)
        out = bytearray(len(tx))
        out[0] = 0x80 | 0xC
        if c == 0x30:
            out[-4:] = m.dbg_read(tx[1] >> 4 & 3, (tx[1] >> 2 & 0x10) | tx[1] & 0xF).to_bytes(4, "big")
        elif c == 0x22:
            m.host_ctx_stop(tx[1])
        elif c == 0x23:
            m.host_ctx_start(tx[1])
        elif c == 0x24:
            self.page = tx[1]
        elif c == 0x25:
            m.host_ctx_swap(tx[1] >> 4 & 1, tx[1] & 15, bool(tx[1] & 32))
        elif c == 0x50:
            m.host_irq_clear(tx[1])
        elif c == 0x10:
            for i in range((len(tx) - 2) // 4):
                m.imem_write(tx[1] + i, int.from_bytes(tx[2 + 4 * i:6 + 4 * i], "big"), self.page)
        elif c == 0x40:
            m.host_rx_push(tx[1], int.from_bytes(tx[2:6], "big"))
        elif c == 0x00:
            out[1:3] = bytes((0, sum((len(m.front(k).rx) >= 2) << 4 + k for k in range(4))))
        elif c not in (0x01, 0x51):
            raise ValueError(f"command {c:02X} is not played here")
        m.run(4, stop_when_idle=False)
        return bytes(out)


def ms(ticks):
    return round(ticks / MHZ / 1000, 3)


def summary(ctl, since=0):
    """Of the transfers that ended after tick `since`."""
    ends = [t for t in ctl.ended if t >= since]
    gaps = [b - a for a, b in zip(ctl.ended, ctl.ended[1:]) if b >= since]
    return {"transfers": len(ends), "wrong": sum(ctl.ended[i] >= since for i, *_ in ctl.wrong()),
            "longest_between_ends_us": round(max(gaps, default=0) / MHZ, 1)}


def plain(image, seed, ticks):
    """A run that nobody touches."""
    ctl = Controller(seed)
    m = machine(image, Board(ctl, LooseWires(seed), record=False))
    m.run(ticks, stop_when_idle=False)
    bad = ctl.wrong()
    return {**summary(ctl), "first_wrong": bad[0] if bad else None}


def repair(seed, transfers=12, say=print, make=Chip):
    fixed = assemble_file(REPO / "firmware" / "i2c_eeprom.asm")
    old, trap = assemble(OLD), assemble(TRAPPED)
    first, diag, last = (with_understudy(x, 1, fixed) for x in (old, trap, fixed))
    for name, im in (("old beside new", first), ("diagnostic beside new", diag), ("new beside new", last)):
        assert all(c.status == "CHECKED" for c in certify(im)), name
    ctl = Controller(seed)
    chip = make(first, ctl, LooseWires(seed))
    host = Host(chip)
    chip.begin(host)
    log = []

    def stage(name, **facts):
        row = {"stage": name, "at_ms": ms(chip.now), **summary(ctl, stage.since), **facts}
        stage.since = chip.now
        log.append(row)
        say(f"{row['at_ms']:8.2f} ms  {name}: {row['transfers']} transfers, {row['wrong']} wrong"
            + "".join(f", {k.replace('_', ' ')} {v}" for k, v in facts.items()))
        return row
    stage.since = 0

    def serve(n):
        """Let n more transfers go by."""
        goal = len(ctl.results) + n
        while len(ctl.results) < goal:
            chip.run(500)

    # 1. the corrected copy drives before the first transfer, the faulty one follows in silence
    assert host.pair_swap(0, 64) == 1
    host.pair_watch(0)
    serve(transfers)
    s = host.pair_state(0)
    stage("the faulty copy runs beside the good one", driver=s["driver"], they_differ=s["differ"])
    assert s["driver"] == 1 and s["differ"]

    # 2. a copy with a trap at the suspect place, in the page of the silent one
    host.reload(0, plan_update(first, diag, 0), paged=True)
    wait = 0
    while host.read_dbg(0, 7) >> 2 & 3 != HALTED:
        serve(1)
        wait += 1
        assert wait < 400, "the trap was never reached"
    r = {f"r{k}": host.read_dbg(0, k) for k in range(3)}
    where = host.read_dbg(0, 7)
    pc = where >> 8 & 0xFF
    stage("a trap in the silent copy", transfers_until_caught=wait, address=pc, before=f"{r['r2'] & 0xFF:08b}",
          after=f"{r['r1'] & 0xFF:08b}")
    assert r["r2"] >> SCL & 1 and not r["r1"] >> SCL & 1, "SCL high in the first look and low in the second"
    assert host.pair_state(0)["driver"] == 1

    # 3. the corrected program into the same page. It takes part from the next transfer with an address on, but a copy
    # that starts alone can come out a few ticks beside the other: then it is started again until the two agree
    runs, starts, s = plan_update(diag, last, 0), 0, {"differ": True}
    while s["differ"]:
        host.reload(0, runs, paged=True)
        runs, starts = [], starts + 1
        assert starts <= 20, "the copies do not get into step"
        serve(3)
        host.pair_watch(0)
        serve(transfers)
        s = host.pair_state(0)
    stage("the corrected copy runs beside the good one", driver=s["driver"], they_differ=s["differ"], started=starts)
    assert s == {"driver": 1, "live": [0, 1], "differ": False, "swapping": False}

    # 4. and drives, from a moment between two transfers
    before = len(ctl.results)
    assert host.pair_swap(0, 1024, driver=1) == 0
    serve(transfers)
    s = host.pair_state(0)
    stage("the corrected copy drives", driver=s["driver"], they_differ=s["differ"], swapped_after_transfer=before)
    assert s == {"driver": 0, "live": [0, 1], "differ": False, "swapping": False}
    assert not host.read_dbg(0, 14) >> 31, "a fault was recorded"

    # the end: no transfer wrong, and the memory holds what was written
    ctl.stop = True
    while not ctl.done:
        chip.run(500)
    total, end = summary(ctl), chip.now
    tape = chip.tape(host)
    held = all(tape[a] & 255 == v for a, v in ctl.mem.items())
    return {"stages": log, **total, "memory_right": held, "ms": ms(end), "bus_errors": len(chip.board.errors())}


def too_early(seed):
    """The control for step 3: the new copy starts with its address pointer at 0. While the controller only reads on
    from where it was, the two copies differ, and the flag must say so."""
    fixed = assemble_file(REPO / "firmware" / "i2c_eeprom.asm")
    image = with_understudy(fixed, 1)
    ctl = Controller(seed)
    chip = Chip(image, ctl, LooseWires(seed))
    host, m = Host(chip), chip.m
    host.pair_swap(0, 64)
    while len(ctl.results) < 9:
        m.run(500, stop_when_idle=False)
    ctl.addressed = False
    m.run(20000, stop_when_idle=False)
    host.reload(0, [], paged=True)
    m.run(3000, stop_when_idle=False)
    host.pair_watch(0)
    n = len(ctl.results)
    while len(ctl.results) < n + 6:
        m.run(500, stop_when_idle=False)
    flagged = host.pair_state(0)["differ"]
    host.pair_swap(0, 1024)              # the mistake: hand over all the same
    n = m.now
    while sum(t > n for t in ctl.ended) < 6:
        m.run(500, stop_when_idle=False)
    return {"flagged": flagged, **summary(ctl, n)}


class OneChange(Device):
    """Pin 0, which the program does not use, goes from high to low once, at tick `at`."""

    def __init__(self, at):
        self.at = at

    def step(self, t, bus):
        return (0, 1) if t < self.at else (1, 0)


def one_change(job):
    """Whether a write and two reads are right with one change at tick `at`; and the ticks at which SCL fell."""
    kind, at = job
    old, fixed = assemble(OLD), assemble_file(REPO / "firmware" / "i2c_eeprom.asm")
    image = {"the 3.4.2 program alone": old, "the 3.4.2 program driving a pair": with_understudy(old, 1, fixed),
             "the corrected program alone": fixed, "the corrected program as a pair": with_understudy(fixed, 1)}[kind]
    ctl = I2cController(SCL, SDA, [("write", DEV, 0x10, [0xDE, 0xAD]), ("read", DEV, 0x10, 2), ("read", DEV, 0x11, 1)],
                        mode="fast")
    board = Board(ctl, OneChange(at))
    Machine(image, board=board, record=False).run(26000, stop_when_idle=False)
    lv = board.level(SCL)
    return ([(r["acks"], r["data"]) for r in ctl.results]
            == [([True] * 4, []), ([True] * 3, [0xDE, 0xAD]), ([True] * 3, [0xAD])],
            [t for t in range(1, len(lv)) if lv[t - 1] and not lv[t]])


def moments():
    from concurrent.futures import ProcessPoolExecutor
    kinds = ("the 3.4.2 program alone", "the 3.4.2 program driving a pair", "the corrected program alone",
             "the corrected program as a pair")
    never = 1 << 40
    with ProcessPoolExecutor() as pool:
        for kind in kinds:
            ok, falls = one_change((kind, never))
            jobs = [(kind, t - k) for t in falls[3:14] for k in range(9)]
            bad = sum(not good for good, _ in pool.map(one_change, jobs))
            print(f"{kind}: right without a change: {ok}; {bad} of {len(jobs)} single changes break it", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--json")
    ap.add_argument("--moments", action="store_true")
    a = ap.parse_args()
    if a.moments:
        return moments()
    fixed, old = assemble_file(REPO / "firmware" / "i2c_eeprom.asm"), assemble(OLD)
    out = {"seed": a.seed}
    print("without a repair, 4 ms each:")
    for name, im in (("the faulty program alone", old), ("the faulty program driving a pair", with_understudy(old, 1, fixed)),
                     ("the corrected program alone", fixed)):
        out[name] = r = plain(im, a.seed, 4000 * MHZ)
        print(f"  {name}: {r['transfers']} transfers, {r['wrong']} wrong"
              + (f", the first: number {r['first_wrong'][0]}, {r['first_wrong'][1]}, acknowledged {r['first_wrong'][2]}"
                 if r["wrong"] else ""))
    print("the repair:")
    out["repair"] = r = repair(a.seed)
    print(f"  {r['transfers']} transfers in {r['ms']} ms, {r['wrong']} wrong; at most {r['longest_between_ends_us']} us from "
          f"the end of one to the end of the next ({out['the corrected program alone']['longest_between_ends_us']} without a "
          f"repair); memory {'right' if r['memory_right'] else 'WRONG'}")
    out["handed over too early"] = e = too_early(a.seed)
    print(f"handed over before a transfer with an address: the chip {'says' if e['flagged'] else 'does NOT say'} that the "
          f"copies differ; {e['wrong']} of the next {e['transfers']} transfers wrong")
    ok = (out["the faulty program alone"]["wrong"] and out["the faulty program driving a pair"]["wrong"]
          and not out["the corrected program alone"]["wrong"] and not r["wrong"] and r["memory_right"] and not r["bus_errors"]
          and e["flagged"] and e["wrong"])
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("PASS" if ok else "FAIL")
    return not ok


if __name__ == "__main__":
    sys.exit(main())
