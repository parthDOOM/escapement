"""The site's "stop the program" figure: a library program with an understudy
(docs/32-UNDERSTUDY.md) is stopped, crashed or replaced at a chosen tick, and beside it the
same program without one.

Everything is a run of the simulator with the project's own bus models. The pair's run is
compared with a run in which nothing happens, output and output enable of all pins on every
tick, and the figure shows how many ticks differ. The other device's own reading of the bus
says what arrived.
"""
from __future__ import annotations

import functools
import json

import escplay
from escasm import understudy
from esciss import Machine
from escmodels import Board, CanBus, HostScript, I2cTarget, UartRx

POINTS = 48                              # places to stop it, evenly spread over the time each program runs
QUIET = 0                                # a swap waits for 2^(QUIET + 4) ticks in which neither copy acts


class _Uart:
    title, firmware = "UART", "uart_tx.asm"
    blurb = "Four bytes at 115,200 baud."
    span, first, last = 9_000, 100, 8_400
    signals, open_drain = [{"name": "TX", "pin": 0}], False

    def __init__(self):
        self.rx = UartRx(0, escplay.TPB)
        self.board = Board(self.rx)

    def start(self, m):
        pass

    def result(self):
        got = " ".join("%02X" % b for b in self.rx.bytes)
        return f"receiver reads {got}" if got else "receiver reads nothing"


class _I2c:
    title, firmware = "I²C", "i2c_ctrl.asm"
    blurb = "Read register 5 of a sensor that stretches the clock."
    span, first, last = 3_400, 100, 3_000
    signals, open_drain = [{"name": "SCL", "pin": 2}, {"name": "SDA", "pin": 3}], True

    def __init__(self):
        dev = I2cTarget(scl=2, sda=3, addr7=0x42, regs={5: 0xA5}, mode="fast", tick_ns=escplay.TICK_NS, stretch_ticks=37)
        self.script = HostScript([(50, 0, 0x42 << 24 | 5 << 16 | 2)], drain=[0], poll=100)
        self.board = Board(dev, self.script)

    def start(self, m):
        self.script.machine = m

    def result(self):
        got = self.script.received[0]
        return "host gets no answer" if not got else (
            "host gets 0x%02X, all bytes acknowledged" % (got[0] & 0xFF) if not got[0] >> 8 & 0xFF
            else "host gets 0x%02X, a byte not acknowledged" % (got[0] & 0xFF))


class _Can:
    title, firmware = "CAN, line unit", "can_tx_lu.asm"
    blurb = "One frame at 1 Mbit/s, sent by the line unit."
    span, first, last = 2_400, 100, 2_000
    signals, open_drain = [{"name": "TXD", "pin": 0}], False

    def __init__(self):
        self.bus = CanBus(0, 1, 25)
        self.script = HostScript([(50, 0, 0x123 << 16 | 2), (54, 0, 0xDEAD0000), (400, 0, 0)])
        self.board = Board(self.bus, self.script)

    def start(self, m):
        self.script.machine = m

    def result(self):
        if not self.bus.frames:
            return "receiver sees no frame"
        f = self.bus.frames[0]
        return "receiver reads ID 0x%03X, data %s, CRC %s" % (
            f["id"], " ".join("%02X" % b for b in f["data"]), "good" if f["crc_ok"] else "bad")


PROGRAMS = {"uart": _Uart, "i2c": _I2c, "can": _Can}
ACTIONS = ["stop", "crash", "swap"]


def _act(m, action: str, twin: bool) -> None:
    if action == "stop":
        m.host_ctx_stop(1)
    elif action == "crash":                          # the first copy's words become 0, which is no instruction
        for a in range(256):
            m.imem_write(a, 0, 0)
    elif twin:
        m.host_ctx_swap(0, QUIET)
    else:                                            # one copy can only be stopped and started again
        m.host_ctx_stop(1)
        m.run(1, stop_when_idle=False)
        m.host_ctx_start(1)


def play(pid: str, twin: bool, action: str | None = None, at: int = 0) -> dict:
    """One run: the pins on every tick, the bus as the device sees it, who drove, and what arrived."""
    w = PROGRAMS[pid]()
    image, _ = escplay._assemble((escplay.FW / w.firmware).read_text(encoding="utf-8"), w.firmware)
    m = Machine(understudy(image, 1) if twin else image, board=w.board)
    w.start(m)
    took = None
    if action:
        m.run(at, stop_when_idle=False)
        _act(m, action, twin)
        while twin and m.now < w.span and not m.driver[0]:
            m.run(1, stop_when_idle=False)
        took = m.now if m.driver[0] else None
    m.run(w.span - m.now, stop_when_idle=False)
    mask = sum(1 << s["pin"] for s in w.signals)
    return {"pins": [(p["uio_out"], p["uio_oe"]) for p in m.pins], "bus": [h & mask for h in w.board.history],
            "took": took, "result": w.result()}


def differing(a: dict, b: dict) -> int:
    """Ticks on which any pin's level or output enable differs. A pin's level counts only while it is driven."""
    return sum(x[1] != y[1] or (x[0] ^ y[0]) & x[1] != 0 for x, y in zip(a["pins"], b["pins"], strict=True))


def _edges(bus: list, pin: int, start: int = 0) -> list:
    """[tick, level] at `start` and at every change after it."""
    out, last = [], None
    for t in range(start, len(bus)):
        v = bus[t] >> pin & 1
        if v != last:
            out.append([t, v])
            last = v
    return out


def points(pid: str) -> list[int]:
    w = PROGRAMS[pid]
    step = (w.last - w.first) / (POINTS - 1)
    return [round(w.first + n * step) for n in range(POINTS)]


@functools.lru_cache(maxsize=None)
def _quiet(pid: str, twin: bool) -> dict:
    """The run in which nothing happens."""
    return play(pid, twin)


def study(pid: str, n: int, action: str) -> dict:
    """What the figure shows for one point and action: the pair against its undisturbed run, and one copy alone."""
    w, at = PROGRAMS[pid], points(pid)[n]
    whole, pair, alone, one = _quiet(pid, True), play(pid, True, action, at), _quiet(pid, False), play(pid, False, action, at)
    pin = 1 << w.signals[0]["pin"]                   # a push-pull output that is let go: dashed from there on
    gone = None if w.open_drain or action == "swap" else next(
        (t for t in range(at, w.span) if not one["pins"][t][1] & pin and alone["pins"][t][1] & pin), None)
    return {"at": at, "took": pair["took"], "differ": differing(whole, pair), "ticks": len(pair["pins"]),
            "pair": pair["result"], "pair_ok": pair["result"] == whole["result"],
            "one": one["result"], "one_ok": one["result"] == alone["result"], "released": gone,
            "w": [_edges(one["bus"], s["pin"], at) for s in w.signals]}


def program(pid: str) -> dict:
    w, whole = PROGRAMS[pid], play(pid, True)
    return {"id": pid, "title": w.title, "firmware": w.firmware, "blurb": w.blurb, "span": w.span, "tick_ns": escplay.TICK_NS,
            "result": whole["result"], "points": points(pid),
            "signals": [{"name": s["name"], "w": _edges(whole["bus"], s["pin"])} for s in w.signals]}


def one_study(job: tuple) -> dict:
    return study(*job)


def everything(pid: str, run=map) -> dict:
    """The figure's data for a program: every action at every point."""
    jobs = [(pid, n, a) for a in ACTIONS for n in range(POINTS)]
    done = list(run(one_study, jobs))
    return {**program(pid), "runs": {a: done[i * POINTS:(i + 1) * POINTS] for i, a in enumerate(ACTIONS)}}


def wrong(d: dict) -> list[str]:
    """What in the data would contradict the page: the pair must not differ on any tick, and must have changed drivers."""
    return [f"{d['id']} {a} at {r['at']}: {r}" for a, rs in d["runs"].items() for r in rs
            if r["differ"] or not r["pair_ok"] or r["took"] is None or r["ticks"] != d["span"]]


def dump(x) -> str:
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False)
