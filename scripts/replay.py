"""Replay a transfer that fails and the same one protected: python scripts/replay.py [--trace FILE] [--record]

scripts/replay/i2c_eeprom.json holds four recorded runs of an I2C EEPROM program (firmware/i2c_eeprom.asm) at 400 kHz:
every level the chip saw on its pins and every level it drove, tick by tick. An I2C controller writes two bytes, reads
them back, and does so again at another address. Two runs each share one disturbance at one tick:

    an unused pin changes     version 3.4.2's program alone; the same beside the corrected one, which drives
    the driving copy stops    the corrected program alone; the same as a pair

A replay trusts none of the file's conclusions. It assembles the programs, puts the recorded inputs on the simulated
chip's pins, and compares what the chip drives with the recording on every tick. Then a decoder reads the bytes and the
acknowledgements from the recorded levels, and prints the first that is wrong with the transaction after it. Last it
damages copies of the recording, with the checksum made right again, and each has to be refused.

--record writes the file anew, with the controller model in place of the recorded inputs."""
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

FILE = REPO / "scripts" / "replay" / "i2c_eeprom.json"
FORMAT, TICKS = 1, 13_000
OLD, NEW = "scripts/repair/i2c_eeprom_342.asm", "firmware/i2c_eeprom.asm"
SCRIPT = [("write", R.DEV, 0x10, [0xDE, 0xAD]), ("read", R.DEV, 0x10, 2),
          ("write", R.DEV, 0x20, [0xBE, 0xEF]), ("read", R.DEV, 0x20, 2)]
PIN, STOP = {"pin_changes": 2562}, {"driver_stops": 2562}
RUNS = [("version 3.4.2's program alone", [OLD], PIN),
        ("the corrected program drives, 3.4.2's runs beside it", [NEW, OLD], PIN),
        ("the corrected program alone", [NEW], STOP),
        ("the corrected program as a pair", [NEW, NEW], STOP)]


class Refused(Exception):
    """The recording is not what it says it is."""


def image_of(programs):
    first, *second = (R.assemble_file(REPO / p) for p in programs)
    return R.with_understudy(first, 1, second[0]) if second else first


def words_sha(image):
    return hashlib.sha256(b"".join(w.to_bytes(4, "big") for w in image.words)).hexdigest()


def trace_sha(trace):
    body = {k: v for k, v in trace.items() if k != "sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def play(image, pins, stop, ticks):
    """Run `ticks` with `pins(t, out, oe)` as the world. [(uio_out, uio_oe)] by tick, and the machine."""
    m = R.Machine(image, board=pins, record=True, log_tape=False)
    m.tape[:256] = R.MEMORY
    if stop:
        m.run(stop, stop_when_idle=False)
        m.host_ctx_stop(1)               # context 0, which drives
    m.run(ticks - m.now, stop_when_idle=False)
    return [(p["uio_out"] & p["uio_oe"], p["uio_oe"]) for p in m.pins], m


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


def record():
    runs = []
    for name, programs, disturbed in RUNS:
        image = image_of(programs)
        ctl = R.I2cController(R.SCL, R.SDA, SCRIPT, mode="fast")
        board = R.Board(ctl, R.OneChange(disturbed.get("pin_changes", 1 << 40)))
        chip, _ = play(image, board, disturbed.get("driver_stops"), TICKS)
        runs.append({"name": name, "programs": programs, "words_sha256": words_sha(image), **disturbed,
                     "in": changes([(v,) for v in board.history]), "out": changes(chip)})
    trace = {"format": FORMAT, "recorded_from": "the instruction set simulator, sw/esciss", "clock_mhz": R.MHZ,
             "ticks": TICKS, "scl": R.SCL, "sda": R.SDA, "controller": SCRIPT, "runs": runs}
    return {**trace, "sha256": trace_sha(trace)}


def expected(script):
    """What each transaction has to show on the bus: [(byte, acknowledged)]."""
    out = []
    for kind, dev, at, x in script:
        head = [(dev << 1, True), (at, True)]
        if kind == "write":
            out.append(head + [(b, True) for b in x])
            held = {at + i: b for i, b in enumerate(x)}
        else:                            # the controller acknowledges every byte it reads but the last
            out.append(head + [(dev << 1 | 1, True)] + [(held[at + i], i < x - 1) for i in range(x)])
    return out


def decode(levels, scl, sda):
    """The transactions on the bus, each [(byte, acknowledged, tick)], from the levels alone. A repeated START goes on
    with the transaction."""
    out, bits, open_ = [], [], False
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


def check(trace, run):
    """Raises Refused, or returns what a run shows: {name, seen, wrong: (transaction, byte) or None, differ}."""
    n, name, want = trace["ticks"], run["name"], expected(trace["controller"])
    image = image_of(run["programs"])
    if words_sha(image) != run["words_sha256"]:
        raise Refused(f"{name}: recorded with other program words than {' and '.join(run['programs'])} give here")
    pins, drove = [v for v, in by_tick(run["in"], n)], by_tick(run["out"], n)
    for t, (level, (high, oe)) in enumerate(zip(pins, drove)):
        if (level ^ high) & oe:
            raise Refused(f"{name}: tick {t}: a pin does not have the level that the chip drives")
    chip, m = play(image, lambda t, *_: pins[t] if t >= 0 else 0, run.get("driver_stops"), n)
    for t, (a, b) in enumerate(zip(chip, drove, strict=True)):
        if a != b:
            raise Refused(f"{name}: tick {t}: the chip drives {held_low(a)}, the recording says {held_low(b)}")
    seen = decode(pins, trace["scl"], trace["sda"])
    wrong = next(((i, j) for i, w in enumerate(want) for j in range(len(w))
                  if i >= len(seen) or j >= len(seen[i]) or seen[i][j][:2] != w[j]), None)
    if wrong is None and [len(x) for x in seen] != [len(w) for w in want]:
        raise Refused(f"{name}: more on the bus than the controller sent")
    return {"name": name, "seen": seen, "wrong": wrong, "differ": m.differ[0]}


def held_low(row):
    high, oe = row
    return " and ".join(f"pin {p}" for p in range(8) if (oe & ~high) >> p & 1) + " low" if oe & ~high else "nothing low"


def replay(trace):
    if trace.get("format") != FORMAT:
        raise Refused(f"format {trace.get('format')}, and this script reads {FORMAT}")
    if trace_sha(trace) != trace.get("sha256"):
        raise Refused("the checksum does not match the contents")
    return [check(trace, run) for run in trace["runs"]]


def spell(transaction):
    return " ".join(f"{b:02X}{'+' if ack else '-'}" for b, ack, *_ in transaction) or "nothing"


def show(trace, run, r, say=print):
    want = expected(trace["controller"])
    say(f"  {r['name']}")
    if r["wrong"] is None:
        say(f"    all {len(want)} transactions right"
            + ("; the chip reports that the two programs differ" if r["differ"] else ""))
        return
    i, j = r["wrong"]
    if i < len(r["seen"]) and j < len(r["seen"][i]):
        byte, ack, t = r["seen"][i][j]
        say(f"    transaction {i + 1}, byte {j + 1}: {byte:02X} {'' if ack else 'not '}acknowledged, "
            f"{t / trace['clock_mhz']:.1f} us; right is {spell(want[i][j:j + 1])}")
    else:
        say(f"    transaction {i + 1} ends before byte {j + 1}")
    if i + 1 < len(want):
        say(f"    the next one: {spell(r['seen'][i + 1]) if i + 1 < len(r['seen']) else 'nothing'}; "
            f"right is {spell(want[i + 1])}")


def damaged(trace):
    """(what, trace, number of the run) of copies with one thing changed."""
    n, scl, sda = trace["ticks"], trace["scl"], trace["sda"]

    def rows(run):
        return [v for v, in by_tick(run["in"], n)], by_tick(run["out"], n)

    def around(pins, t):
        """The ticks around t in which SDA keeps its level."""
        a = b = t
        while (pins[a - 1] ^ pins[t]) >> sda & 1 == 0:
            a -= 1
        while (pins[b] ^ pins[t]) >> sda & 1 == 0:
            b += 1
        return range(a, b)

    def change(k, edit):
        c = copy.deepcopy(trace)
        edit(c["runs"][k])
        return {**c, "sha256": trace_sha(c)}, k

    def lost_ack(run):
        pins, _ = rows(run)
        t = decode(pins, scl, sda)[0][1][2]
        for i in around(pins, t):
            pins[i] |= 1 << sda
        run["in"] = changes([(v,) for v in pins])

    def late_edge(run):
        pins, drove = rows(run)
        t = next(t for t in range(1, n) if drove[t] != drove[t - 1])
        drove[t], pins[t] = drove[t - 1], pins[t - 1]
        run["in"], run["out"] = changes([(v,) for v in pins]), changes(drove)

    def other_bit(run):
        pins, _ = rows(run)
        rises = [t for t in range(1, n) if pins[t] >> scl & 1 and not pins[t - 1] >> scl & 1]
        third = rises[rises.index(decode(pins, scl, sda)[0][2][2]) - 6]      # DE becomes FE
        for i in around(pins, third):
            pins[i] |= 1 << sda
        run["in"] = changes([(v,) for v in pins])

    def other_program(run):
        run["programs"], run["words_sha256"] = [NEW], words_sha(image_of([NEW]))

    return [("an acknowledgement taken out", *change(1, lost_ack)),
            ("one edge of the chip a tick later", *change(1, late_edge)),
            ("one bit that the controller sends", *change(1, other_bit)),
            ("the name of another program", *change(0, other_program)),
            ("no stop", *change(2, lambda run: run.update(driver_stops=0)))]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--trace", type=Path, default=FILE)
    ap.add_argument("--record", action="store_true")
    a = ap.parse_args()
    if a.record:
        text = json.dumps(record(), separators=(",", ":")).replace('{"name"', '\n{"name"')
        a.trace.parent.mkdir(parents=True, exist_ok=True)
        a.trace.write_text(text + "\n", encoding="utf-8", newline="\n")
    try:
        trace = json.loads(a.trace.read_text(encoding="utf-8"))
        runs = replay(trace)
    except (Refused, OSError, ValueError, KeyError, TypeError) as e:
        print(f"REFUSED: {e}")
        return 1
    print(f"{a.trace.name}, recorded from {trace['recorded_from']}: in {len(runs)} runs of {trace['ticks']:,} ticks "
          "the chip\ndrives its pins as recorded on every tick")
    print("(+ acknowledged, - not; the controller does not acknowledge the last byte it reads)")
    for k, (run, r) in enumerate(zip(trace["runs"], runs)):
        if not k % 2:
            t = run.get("pin_changes") or run["driver_stops"]
            what = "An unused pin changes" if "pin_changes" in run else "The driving copy is stopped"
            print(f"\n{what} at tick {t}, {t / trace['clock_mhz']:.1f} us")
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
    print("\n" + ("PASS" if good else "FAIL"))
    return not good


if __name__ == "__main__":
    sys.exit(main())
