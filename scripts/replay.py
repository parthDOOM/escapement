"""Replay transfers that fail and the same ones protected: python scripts/replay.py [NAME] [--trace FILE] [--record]

The recordings in scripts/replay/ hold every level the chip saw on its pins and every level it drove, tick by tick. Two
runs each share one disturbance at one tick:

    i2c_eeprom    firmware/i2c_eeprom.asm, an EEPROM at 400 kHz. A controller writes two bytes, reads them back, and does
                  so again at another address.
        an unused pin changes     version 3.4.2's program alone; the same beside the corrected one, which drives
        the driving copy stops    the corrected program alone; the same as a pair
    adb           firmware/adb.asm of held-out round 3, a keyboard on the Apple Desktop Bus. The computer asks it twice for
                  what is new: a key has gone down, and has come up again.
        the driving copy stops    the program alone; the same as a pair
    repair        the EEPROM of version 3.4.2 again, with two unused pins that change at random, and the chip's host.
        two unused pins change    version 3.4.2's program alone; the same found out, replaced and given the pins while
                                  the controller goes on (scripts/repair.py, docs/32-UNDERSTUDY.md)

A replay trusts none of the file's conclusions. It assembles the programs, puts the recorded inputs on the simulated
chip's pins, and compares what the chip drives with the recording on every tick. What the host sent goes to the chip's
SPI port at the recorded ticks, and every answer has to be the recorded one. Then a decoder reads the bytes from the
recorded levels, and prints the first that is wrong with the transaction after it. Last it damages copies of the
recording, with the checksum made right again, and each has to be refused.

Without a NAME every recording is replayed. --record writes the file anew, with a model of the other end in place of the
recorded inputs."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "sw"), str(REPO / "scripts")]

import repair as R  # noqa: E402
from eschost.protocol import CTX_SWAP, WRITE_IMEM, parse_pair  # noqa: E402

FILES = {n: REPO / "scripts" / "replay" / f"{n}.json" for n in ("i2c_eeprom", "adb", "repair")}
FORMAT, TICKS = 1, 13_000
OLD, NEW = "scripts/repair/i2c_eeprom_342.asm", "firmware/i2c_eeprom.asm"
SCRIPT = [("write", R.DEV, 0x10, [0xDE, 0xAD]), ("read", R.DEV, 0x10, 2),
          ("write", R.DEV, 0x20, [0xBE, 0xEF]), ("read", R.DEV, 0x20, 2)]
PIN, STOP = {"pin_changes": 2562}, {"driver_stops": 2562}
RUNS = [("version 3.4.2's program alone", [OLD], PIN),
        ("the corrected program drives, 3.4.2's runs beside it", [NEW, OLD], PIN),
        ("the corrected program alone", [NEW], STOP),
        ("the corrected program as a pair", [NEW, NEW], STOP)]

# The computer's side of the Apple Desktop Bus, in us (heldout/round3/briefs/adb.md). A 1 is low for 35 of 100, a 0 for 65
ADB, ADB_PIN, ADB_MHZ, ADB_TICKS = "firmware/adb.asm", 0, 4, 32_000
ATTENTION, SYNC, CELL, ONE, ZERO = 800, 70, 100, 35, 65
TALK = 0x3C                              # device 3, talk, register 0
KEYS = [0x0EFF, 0x8EFF]                  # the key E down, and up; FF: no second key
ASKED = [100, 4000]                      # when the computer begins to ask
ADB_STOP = {"driver_stops": 10_200}      # while the chip holds the line low for the fifth bit of the first byte
ADB_RUNS = [("the program alone", [ADB], ADB_STOP), ("the program as a pair", [ADB, ADB], ADB_STOP)]

SEED, SERVED = 2, 3                      # of scripts/repair.py: a short repair


class Refused(Exception):
    """The recording is not what it says it is."""


def image_of(programs, equ=None):
    """The image of one program, or of two as a pair, each with the constants `equ` set."""
    given = "".join(f".equ {k}, {v}\n" for k, v in (equ or {}).items())
    first, *second = (R.assemble(given + (REPO / p).read_text(encoding="utf-8"), base_dir=(REPO / p).parent, name=p)
                      for p in programs)
    return R.with_understudy(first, 1, second[0]) if second else first


def words_sha(image):
    return hashlib.sha256(b"".join(w.to_bytes(4, "big") for w in image.words)).hexdigest()


def trace_sha(trace):
    body = {k: v for k, v in trace.items() if k != "sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def play(image, pins, stop, ticks, words=(), frames=(), after=lambda m: None):
    """Run `ticks` with `pins(t, out, oe)` as the world and the chip's host having given `words`, or sending `frames`
    with `after(m)` called after each. [(uio_out, uio_oe)] by tick, and the machine."""
    m = R.Machine(image, board=pins, record=True, log_tape=False)
    m.tape[:256] = R.MEMORY
    for w in words:
        m.host_rx_push(0, w)
        m.run(1, stop_when_idle=False)   # the host port takes one word a tick
    if stop:
        m.run(stop, stop_when_idle=False)
        m.host_ctx_stop(1)               # context 0, which drives
    port = Port(m)
    for t, sent, got in frames:
        if t < m.now:
            raise Refused(f"tick {t}: a frame begins before the last one has ended")
        m.run(t - m.now, stop_when_idle=False)
        answer = port(bytes.fromhex(sent)).hex()
        if answer != got:
            raise Refused(f"tick {t}: the chip answers {answer} to {sent[:8]}, the recording says {got}")
        after(m)
    m.run(ticks - m.now, stop_when_idle=False)
    return [(p["uio_out"] & p["uio_oe"], p["uio_oe"]) for p in m.pins], m


class Port(R.Chip):
    """The SPI port of a machine, and the frames that went through it."""

    def __init__(self, m):
        self.m, self.page, self.sck, self.frames = m, 0, 2, []

    def __call__(self, tx):
        at, rx = self.m.now, super().__call__(tx)
        self.frames.append([at, tx.hex(), rx.hex()])
        return rx


def changes(rows):
    """[tick, value...] at tick 0 and wherever a row differs from the one before."""
    return [[t, *r] for t, r in enumerate(rows) if not t or r != rows[t - 1]]


def by_tick(edges, ticks):
    if not edges or edges[0][0] != 0 or any(b[0] <= a[0] for a, b in zip(edges, edges[1:])) or edges[-1][0] >= ticks:
        raise Refused("the ticks of a recorded signal are out of order")
    out = []
    for (t, *v), end in zip(edges, [e[0] for e in edges[1:]] + [ticks]):
        out += [tuple(v)] * (end - t)
    return out


def sealed(trace):
    return {**trace, "sha256": trace_sha(trace)}


class I2c:
    """Transactions are [(byte, acknowledged, tick)]."""
    legend = "(+ acknowledged, - not; the controller does not acknowledge the last byte it reads)"

    @staticmethod
    def record():
        runs = []
        for name, programs, disturbed in RUNS:
            image = image_of(programs)
            ctl = R.I2cController(R.SCL, R.SDA, SCRIPT, mode="fast")
            board = R.Board(ctl, R.OneChange(disturbed.get("pin_changes", 1 << 40)))
            chip, _ = play(image, board, disturbed.get("driver_stops"), TICKS)
            runs.append({"name": name, "programs": programs, "words_sha256": words_sha(image), **disturbed,
                         "in": changes([(v,) for v in board.history]), "out": changes(chip)})
        return sealed({"format": FORMAT, "recorded_from": "the instruction set simulator, sw/esciss", "clock_mhz": R.MHZ,
                       "ticks": TICKS, "scl": R.SCL, "sda": R.SDA, "controller": SCRIPT, "runs": runs})

    @staticmethod
    def expected(trace):
        """What each transaction has to show on the bus: [(byte, acknowledged)]."""
        out, held, at = [], list(R.MEMORY), 0                    # the memory's own pointer starts at 0
        for kind, dev, *where, x in trace["controller"]:
            head = [(dev << 1, True), (where[0], True)] if where else []
            at = where[0] if where else at                       # without an address: on from where the last one ended
            if kind == "write":
                out.append(head + [(b, True) for b in x])
                held[at:at + len(x)] = x
                at += len(x)
            else:                        # the controller acknowledges every byte it reads but the last
                out.append(head + [(dev << 1 | 1, True)] + [(held[at + i], i < x - 1) for i in range(x)])
                at += x
        return out

    @staticmethod
    def decode(levels, trace):
        """The transactions on the bus from the levels alone. A repeated START goes on with the transaction."""
        scl, sda, out, bits, open_ = trace["scl"], trace["sda"], [], [], False
        for t in range(1, len(levels)):
            was, now = levels[t - 1], levels[t]
            c0, c1, d0, d1 = was >> scl & 1, now >> scl & 1, was >> sda & 1, now >> sda & 1
            if c0 and c1 and d0 != d1:
                bits = []
                if d0 and not open_:
                    out.append([])
                open_ = bool(d0)
            elif not c0 and c1 and open_:
                bits.append(d1)
                if len(bits) == 9:
                    out[-1].append((int("".join(map(str, bits[:8])), 2), not bits[8], t))
                    bits = []
        return out

    @staticmethod
    def spell(transaction):
        return " ".join(f"{b:02X}{'+' if ack else '-'}" for b, ack, *_ in transaction) or "nothing"

    @staticmethod
    def got(byte, ack):
        return f"{byte:02X} {'' if ack else 'not '}acknowledged"


class Repair(I2c):
    """The same bus, and a host that replaces the program."""

    @staticmethod
    def record():
        made = []

        def chip(image, controller, wires):
            board = R.Board(controller, wires)
            port = Port(R.Machine(image, board=board, record=True, log_tape=False))
            port.m.tape[:256], port.board = R.MEMORY, board
            port.begin = lambda host: port.frames.clear()
            made.append((port, controller))
            return port

        def row(name, programs, port, controller, **more):
            asked = [list(x) for x, _ in zip(R.Controller(SEED)._endless(), controller.results)]
            return {"name": name, "programs": programs, "words_sha256": words_sha(image_of(programs)), "pins_change": True,
                    "ticks": port.m.now, "controller": asked, **more, "in": changes([(v,) for v in port.board.history]),
                    "out": changes([(p["uio_out"] & p["uio_oe"], p["uio_oe"]) for p in port.m.pins])}

        alone, ctl = chip(R.assemble(R.OLD), R.Controller(SEED), R.LooseWires(SEED)), made[0][1]
        alone.run(4 * 1000 * R.MHZ)
        R.repair(SEED, SERVED, say=lambda *_: None, make=chip)
        runs = [row("version 3.4.2's program alone", [OLD], alone, ctl),
                row("version 3.4.2's program, repaired while it is in use", [OLD, NEW], *made[1], frames=made[1][0].frames)]
        return sealed({"format": FORMAT, "protocol": "repair", "recorded_from": "the instruction set simulator, sw/esciss",
                       "clock_mhz": R.MHZ, "scl": R.SCL, "sda": R.SDA, "runs": runs})


class Steps:
    """What the host of a repair brought about, from the chip's own state after each of its frames."""

    def __init__(self, run):
        self.name, self.told, self.driver, self.halted = run["name"], [], 0, False
        self.trap, self.new = R.assemble(R.TRAPPED).words[:256], image_of([NEW]).words[:256]
        self.trap_at = R.assemble("    HALT\n").words[0] >> 24       # (a copy that the host stopped is in the same state)

    def __call__(self, m):
        driver, x = parse_pair(m.dbg_read(0, 28), 0)["driver"], m.ctx[0]
        if driver != self.driver:
            self.driver = driver
            if driver == 0:
                self.holds(m, self.new, NEW)
            self.say(m, "the corrected copy drives, the old one follows" if driver else "the corrected program in the old one's place drives")
        if x.state == R.HALTED and not self.halted and m.imem[x.pc] >> 24 == self.trap_at:
            self.halted = True
            self.holds(m, self.trap, "the program with the trap")
            first, second = (m.dbg_read(0, r) >> R.SCL & 1 for r in (2, 1))
            if (first, second) != (1, 0):
                raise Refused(f"{self.name}: tick {m.now}: the copy that stopped had not lost a clock")
            self.say(m, "the old one has stopped at the trap: SCL high in its first look at the pins, low in its second")

    def say(self, m, what):
        self.told.append((m.now, what))

    def holds(self, m, words, name):
        k = next((k for k in range(256) if m.imem[k] != words[k]), None)
        if k is not None:
            raise Refused(f"{self.name}: tick {m.now}: word {k} of the page that the host wrote is not that of {name}")


class Computer(R.Device):
    """Asks at the times ASKED, and waits for no answer."""

    def __init__(self, pin, mhz):
        self.pin, self.low = pin, set()
        for us in ASKED:
            lows = [(us, us + ATTENTION)]
            for i in range(9):                                   # the command, and a stop bit 0
                at = us + ATTENTION + SYNC + CELL * i
                lows.append((at, at + (ONE if i < 8 and TALK >> 7 - i & 1 else ZERO)))
            self.low.update(t for a, b in lows for t in range(a * mhz, b * mhz))

    def step(self, t, bus):
        return (t in self.low) << self.pin, 0


class Adb:
    """Transactions are [(byte, True, tick)]: the computer's command and what the device says to it."""
    legend = ("(3C: the computer asks device 3 what is new; 0E FF: the key E has gone down; 8E FF: it has come up; "
              "FF: no second key)")

    @staticmethod
    def record():
        equ, runs = {"CLK_KHZ": 1000 * ADB_MHZ, "PIN_ADB": ADB_PIN}, []
        for name, programs, disturbed in ADB_RUNS:
            image, board = image_of(programs, equ), R.Board(Computer(ADB_PIN, ADB_MHZ))
            chip, _ = play(image, board, disturbed["driver_stops"], ADB_TICKS, KEYS)
            runs.append({"name": name, "programs": programs, "words_sha256": words_sha(image), **disturbed,
                         "host": KEYS, "in": changes([(v,) for v in board.history]), "out": changes(chip)})
        return sealed({"format": FORMAT, "protocol": "adb", "recorded_from": "the instruction set simulator, sw/esciss",
                       "clock_mhz": ADB_MHZ, "ticks": ADB_TICKS, "set": equ, "line": ADB_PIN, "command": TALK,
                       "keys": KEYS, "runs": runs})

    @staticmethod
    def expected(trace):
        return [[(trace["command"], True), (w >> 8, True), (w & 255, True)] for w in trace["keys"]]

    @staticmethod
    def decode(levels, trace):
        """The transactions on the line from its levels alone. A bit counts when the next one has begun in time, so the
        bits of an answer that breaks off count up to the break."""
        us, pin = trace["clock_mhz"], trace["line"]
        line = [v >> pin & 1 for v in levels]
        edges = [t for t in range(1, len(line)) if line[t] != line[t - 1]]
        edges = edges[not line[0]:]                              # the first is a fall
        lows, out = list(zip(edges[::2], edges[1::2])), []
        for k, (fall, rise) in enumerate(lows):
            if not 776 * us <= rise - fall <= 824 * us:
                continue
            bits = []                                            # (bit, tick of its rise, the line's fall after it)
            for (a, b), (c, _) in zip(lows[k + 1:], lows[k + 2:] + [(len(line), 0)]):
                if b - a > 90 * us:
                    break
                bits.append((int(b - a < 50 * us), b, c - a))
            out.append([])
            command, answer = bits[:9], bits[9:]
            if len(command) < 9 or any(not 95 * us <= n <= 105 * us for *_, n in command[:8]) or command[8][0]:
                continue
            groups = [command[:8]]
            # a start bit 1, in time after the stop bit's rise, and sixteen bits
            if answer and 160 * us <= command[8][2] - (command[8][1] - lows[k + 9][0]) <= 240 * us and answer[0][0]:
                whole = next((i for i, (*_, n) in enumerate(answer) if not 95 * us <= n <= 105 * us), len(answer))
                groups += [answer[1:9], answer[9:17]][:max(0, whole - 1) // 8]
            out[-1] = [(int("".join(str(b) for b, *_ in g), 2), True, g[-1][1]) for g in groups]
        return out

    @staticmethod
    def spell(transaction):
        return " ".join(f"{b:02X}" for b, *_ in transaction) or "nothing"

    @staticmethod
    def got(byte, ack):
        return f"{byte:02X}"


def bus(trace):
    return {"i2c": I2c, "adb": Adb, "repair": Repair}[trace.get("protocol", "i2c")]


def check(trace, run):
    """Raises Refused, or returns what a run shows: {name, seen, wrong: (transaction, byte) or None, differ, steps}."""
    trace = {**trace, **run}             # (the runs of a repair have a length and a controller each)
    n, name, want = trace["ticks"], run["name"], bus(trace).expected(trace)
    image = image_of(run["programs"], trace.get("set"))
    if words_sha(image) != run["words_sha256"]:
        raise Refused(f"{name}: recorded with other program words than {' and '.join(run['programs'])} give here")
    pins, drove = [v for v, in by_tick(run["in"], n)], by_tick(run["out"], n)
    for t, (level, (high, oe)) in enumerate(zip(pins, drove)):
        if (level ^ high) & oe:
            raise Refused(f"{name}: tick {t}: a pin does not have the level that the chip drives")

    def same(t, now):
        if now != drove[t]:
            raise Refused(f"{name}: tick {t}: the chip drives {held_low(now)}, the recording says {held_low(drove[t])}")

    def world(t, out, oe):
        if t < 0:
            return 0
        same(t, (out & oe, oe))          # here already, so that a damaged recording is refused at once
        return pins[t]

    steps = Steps(run) if "frames" in run else None
    chip, m = play(image, world, run.get("driver_stops"), n, run.get("host", ()), run.get("frames", ()), steps or (lambda m: None))
    assert len(chip) == n
    for t, now in enumerate(chip):
        same(t, now)
    seen = bus(trace).decode(pins, trace)
    wrong = next(((i, j) for i, w in enumerate(want) for j in range(len(w))
                  if i >= len(seen) or j >= len(seen[i]) or seen[i][j][:2] != w[j]), None)
    if wrong is None and [len(x) for x in seen] != [len(w) for w in want]:
        raise Refused(f"{name}: more on the bus than there should be")
    told = steps.told if steps else []
    if steps and len(told) != 3:
        raise Refused(f"{name}: tick {n}: the repair does not get to its end")
    return {"name": name, "seen": seen, "wrong": wrong, "differ": m.differ[0], "steps": told}


def held_low(row):
    high, oe = row
    return " and ".join(f"pin {p}" for p in range(8) if (oe & ~high) >> p & 1) + " low" if oe & ~high else "nothing low"


def replay(trace):
    if trace.get("format") != FORMAT:
        raise Refused(f"format {trace.get('format')}, and this script reads {FORMAT}")
    if trace_sha(trace) != trace.get("sha256"):
        raise Refused("the checksum does not match the contents")
    return [check(trace, run) for run in trace["runs"]]


def show(trace, run, r, say=print):
    want, spell = bus(trace).expected({**trace, **run}), bus(trace).spell
    say(f"  {r['name']}")
    for t, what in r["steps"]:
        say(f"    {t / trace['clock_mhz'] / 1000:.2f} ms: {what}")
    if r["wrong"] is None:
        say(f"    {'both' if len(want) == 2 else f'all {len(want)}'} transactions right"
            + ("; the chip reports that the two programs differ" if r["differ"] else ""))
        return
    i, j = r["wrong"]
    if i < len(r["seen"]) and j < len(r["seen"][i]):
        byte, ack, t = r["seen"][i][j]
        say(f"    transaction {i + 1}, byte {j + 1}: {bus(trace).got(byte, ack)}, "
            f"{t / trace['clock_mhz']:.1f} us; right is {spell(want[i][j:j + 1])}")
    else:
        say(f"    transaction {i + 1} breaks off in byte {j + 1}: {spell(r['seen'][i]) if i < len(r['seen']) else 'nothing'}; "
            f"right is {spell(want[i])}")
    if i + 1 < len(want):
        say(f"    the next one: {spell(r['seen'][i + 1]) if i + 1 < len(r['seen']) else 'nothing'}; "
            f"right is {spell(want[i + 1])}")


def damaged(trace):
    """(what, trace, number of the run) of copies with one thing changed."""
    def rows(run):
        n = run.get("ticks") or trace["ticks"]
        return [v for v, in by_tick(run["in"], n)], by_tick(run["out"], n)

    def change(k, edit):
        c = copy.deepcopy(trace)
        edit(c["runs"][k])
        return sealed(c), k

    def late_edge(run):
        pins, drove = rows(run)
        t = next(t for t in range(1, len(pins)) if drove[t] != drove[t - 1] and drove[t][1] & ~drove[t][0])
        drove[t], pins[t] = drove[t - 1], pins[t - 1]
        run["in"], run["out"] = changes([(v,) for v in pins]), changes(drove)

    no_stop = "no stop", lambda run: run.update(driver_stops=0)
    if bus(trace) is Adb:
        pin, us = 1 << trace["line"], trace["clock_mhz"]

        def level(run, t, high, ticks):
            pins, _ = rows(run)
            for i in range(t, t + ticks):
                pins[i] = pins[i] | pin if high else pins[i] & ~pin
            run["in"] = changes([(v,) for v in pins])

        def other_bit(run):                                      # the command's fourth bit becomes a 0: device 2
            level(run, round((ASKED[0] + ATTENTION + SYNC + 3 * CELL + ONE) * us), False, (ZERO - ONE) * us)

        def held_low(run):                                       # the line stays low when the chip lets go
            _, drove = rows(run)
            t = next(t for t in range(1, len(drove)) if drove[t - 1][1] & ~drove[t - 1][0] & pin and not drove[t][1] & ~drove[t][0] & pin)
            level(run, t, False, 20 * us)

        return [("another device holds the line", *change(1, held_low)),
                ("one edge of the chip a tick later", *change(1, late_edge)),
                ("one bit that the computer sends", *change(1, other_bit)),
                ("another key", *change(1, lambda run: run.update(host=[0x0DFF, 0x8DFF]))),
                (no_stop[0], *change(0, no_stop[1]))]
    scl, sda = trace["scl"], trace["sda"]

    def around(pins, t):
        """The ticks around t in which SDA keeps its level."""
        a = b = t
        while (pins[a - 1] ^ pins[t]) >> sda & 1 == 0:
            a -= 1
        while (pins[b] ^ pins[t]) >> sda & 1 == 0:
            b += 1
        return range(a, b)

    def lost_ack(run):
        pins, _ = rows(run)
        t = I2c.decode(pins, trace)[0][1][2]
        for i in around(pins, t):
            pins[i] |= 1 << sda
        run["in"] = changes([(v,) for v in pins])

    def other_bit(run):
        pins, _ = rows(run)
        rises = [t for t in range(1, len(pins)) if pins[t] >> scl & 1 and not pins[t - 1] >> scl & 1]
        third = rises[rises.index(I2c.decode(pins, trace)[0][2][2]) - 6]      # DE becomes FE
        for i in around(pins, third):
            pins[i] |= 1 << sda
        run["in"] = changes([(v,) for v in pins])

    def other_program(run):
        run["programs"], run["words_sha256"] = [NEW], words_sha(image_of([NEW]))

    if bus(trace) is Repair:
        def frames(run, command):
            return [i for i, (_, sent, _) in enumerate(run["frames"]) if int(sent[:2], 16) == command]

        def other_word(run):
            f = run["frames"][frames(run, WRITE_IMEM)[-1]]
            f[1] = f[1][:-1] + f"{int(f[1][-1], 16) ^ 1:x}"

        return [("one edge of the chip a tick later", *change(1, late_edge)),
                ("one bit that the controller sends", *change(1, other_bit)),
                ("one bit of the program that the host writes", *change(1, other_word)),
                ("no handing over", *change(1, lambda run: run["frames"].pop(frames(run, CTX_SWAP)[-1]))),
                ("the name of another program", *change(0, other_program))]
    return [("an acknowledgement taken out", *change(1, lost_ack)),
            ("one edge of the chip a tick later", *change(1, late_edge)),
            ("one bit that the controller sends", *change(1, other_bit)),
            ("the name of another program", *change(0, other_program)),
            (no_stop[0], *change(2, no_stop[1]))]


def one(path):
    """Replay one recording and say what it shows. Whether all was as it has to be."""
    try:
        trace = json.loads(path.read_text(encoding="utf-8"))
        runs = replay(trace)
    except (Refused, OSError, ValueError, KeyError, TypeError) as e:
        print(f"REFUSED: {e}")
        return False
    lengths = [run["ticks"] for run in trace["runs"]] if "ticks" not in trace else [trace["ticks"]]
    print(f"{path.name}, recorded from {trace['recorded_from']}: in {len(runs)} runs of {' and '.join(f'{n:,}' for n in lengths)} ticks "
          "the chip\ndrives its pins as recorded on every tick")
    print(bus(trace).legend)
    for k, (run, r) in enumerate(zip(trace["runs"], runs)):
        if not k % 2:
            t = run.get("pin_changes") or run.get("driver_stops")
            what = "An unused pin changes" if "pin_changes" in run else "The driving copy is stopped"
            print(f"\n{what} at tick {t}, {t / trace['clock_mhz']:.1f} us" if t else "\nTwo unused pins change at random")
        show(trace, run, r)
    print("\nDamaged copies of the recording:")
    good = [r["wrong"] is not None for r in runs] == [True, False] * (len(runs) // 2)
    for what, t, k in damaged(trace):
        try:
            check(t, t["runs"][k])
            print(f"  {what}: NOT NOTICED")
            good = False
        except Refused as e:
            print(f"  {what}: refused, {e}")
    return good


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name", nargs="?", choices=list(FILES))
    ap.add_argument("--trace", type=Path, help="a recording elsewhere")
    ap.add_argument("--record", action="store_true")
    a = ap.parse_args()
    if a.trace and a.record and not a.name:
        ap.error("--record --trace needs a NAME")
    todo = {a.name: a.trace or FILES[a.name]} if a.name else {None: a.trace} if a.trace else FILES
    good = []
    for name, path in todo.items():
        if a.record:
            text = json.dumps({"adb": Adb, "repair": Repair}.get(name, I2c).record(), separators=(",", ":"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text.replace('{"name"', '\n{"name"') + "\n", encoding="utf-8", newline="\n")
        good.append(one(path))
        print()
    print("PASS" if all(good) else "FAIL")
    return not all(good)


if __name__ == "__main__":
    sys.exit(main())
