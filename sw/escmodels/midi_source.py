"""A MIDI OUT for judging a receiver, written from the MIDI 1.0 Electrical Specification Update
(CA-033, 2014): 31.25 kbaud +- 1%, a start bit, 8 data bits LSB first and a stop bit, the line
idle high (at logic level, after the receiver's opto-isolator).

`MidiSource` drives one pin from a script, every edge at its own tick (the bit time a float):
  ("bytes", [b, ...], opts)   bytes, each a frame; opts: "baud" (31250), "gap" (us of idle
                              between frames, 0: back to back), "bad" (indices whose stop bit
                              is sent low: framing errors)
  ("idle", us)                the line high
It knows nothing of MIDI's messages: the script says what is sent, and the cases work out what
a receiver must make of it.
"""

from __future__ import annotations

from .board import Device


class MidiSource(Device):
    def __init__(self, pin: int, tick_ns: float, script, lead_us: float = 100.0):
        self.pin = pin
        t = lead_us * 1000 / tick_ns
        edges = [(0.0, 1)]
        for item in script:
            if item[0] == "idle":
                edges.append((t, 1))
                t += item[1] * 1000 / tick_ns
                continue
            _, data, *rest = item
            o = rest[0] if rest else {}
            bit = 1e9 / o.get("baud", 31250.0) / tick_ns
            gap = o.get("gap", 0.0) * 1000 / tick_ns
            bad = set(o.get("bad", ()))
            for i, b in enumerate(data):
                for v in [0] + [(b >> k) & 1 for k in range(8)] + [0 if i in bad else 1]:
                    edges.append((t, v))
                    t += bit
                edges.append((t, 1))
                t += gap
        self.end = int(t) + 1
        self.levels = bytearray(self.end + 1)
        edges.sort(key=lambda e: e[0])
        cur, k = 1, 0
        for i in range(len(self.levels)):
            while k < len(edges) and edges[k][0] <= i:
                cur = edges[k][1]
                k += 1
            self.levels[i] = cur

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        v = self.levels[t] if t < len(self.levels) else 1
        return (0, 1 << self.pin) if v else (1 << self.pin, 0)


def selftest() -> list[str]:
    """The source into the repository's UART receiver (uart.py, no rate table): bytes back to
    back and with gaps, at 31250 baud and 1% either way, decode as sent; a stop bit sent low is
    a framing error."""
    from .board import Board
    from .uart import UartRx
    TICK = 40.0

    def run(script, baud=31250.0):
        src = MidiSource(0, TICK, script)
        rx = UartRx(0, 1e9 / baud / TICK, table=None)
        b = Board(src, rx)
        for t in range(src.end + 3000):
            b(t, 0, 0)
        return rx

    bad = []
    data = [0x90, 0x3C, 0x7F, 0xF8, 0x40, 0x00, 0xFF, 0x00]
    for baud in (31250.0, 30937.5, 31562.5):
        rx = run([("bytes", data, {"baud": baud}), ("idle", 500), ("bytes", data, {"gap": 70, "baud": baud})], baud)
        if rx.bytes != data * 2 or rx.framing_errors:
            bad.append(f"clean at {baud}: {rx.bytes} {rx.framing_errors}")
    rx = run([("bytes", [0x12, 0x34, 0x56], {"bad": {1}, "gap": 100})])
    if not rx.framing_errors:
        bad.append("missed: a stop bit sent low")
    return bad
