"""A DMX512-A transmitter for judging a receiver, written from ANSI E1.11-2024 (DMX512-A) as
this repository reads it (escmodels/dmx.py): a packet is a BREAK (low), a MARK AFTER BREAK
(high), then slots, each a start bit, 8 data bits LSB first and two stop bits at 250 kbit/s,
with any mark between slots; the START Code is the first slot.

`DmxSource` drives one pin from a script, every edge at its own tick (the bit time is a float,
so a sender a little fast or slow is exact over a packet):
  ("packet", start, slots, opts)   a BREAK, a MARK AFTER BREAK, the START Code and the slots;
                                   opts: "brk" and "mab" (us, 100 and 12), "bit" (us, 4.0),
                                   "mark" (us between slots, 0), "stop_low" (a slot index whose
                                   first stop bit is sent low: a framing error)
  ("mark", us)                     the line high (the mark before the next break)
  ("low", us)                      the line low (an invalid break, if shorter than a BREAK)
It ends high. Packets go out as given: the script decides whether they are good, and the
receiver's judge (escmodels/dmx.py with table "rx") says which are.
"""

from __future__ import annotations

from .board import Device


class DmxSource(Device):
    def __init__(self, pin: int, tick_ns: float, script, lead_us: float = 20.0):
        self.pin, self.tick = pin, tick_ns
        t = lead_us * 1000 / tick_ns                       # ticks, as a float
        edges: list[tuple[float, int]] = [(0.0, 1)]          # (tick, level from then on)

        def level(at, v):
            edges.append((at, v))

        for item in script:
            if item[0] == "mark":
                level(t, 1)
                t += item[1] * 1000 / tick_ns
            elif item[0] == "low":
                level(t, 0)
                t += item[1] * 1000 / tick_ns
                level(t, 1)
            else:
                _, start, slots, *rest = item
                o = rest[0] if rest else {}
                us = lambda x: x * 1000 / tick_ns
                level(t, 0)
                t += us(o.get("brk", 100.0))
                level(t, 1)
                t += us(o.get("mab", 12.0))
                bit = us(o.get("bit", 4.0))
                for i, b in enumerate([start] + list(slots)):
                    bits = [0] + [(b >> k) & 1 for k in range(8)] + [0 if o.get("stop_low") == i else 1, 1]
                    for v in bits:
                        level(t, v)
                        t += bit
                    t += us(o.get("mark", 0.0))
                level(t, 1)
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
    """The source into the repository's receiver judge (dmx.py, Table 7): good packets with
    and without marks between slots, at 3.92 and 4.08 us bits, decode clean and whole; caught: a
    BREAK of 80 us, a MARK AFTER BREAK of 6 us, a bit of 4.2 us; a framing error is reported and
    the rest of its packet discarded."""
    from .board import Board
    from .dmx import DmxRx
    TICK = 40.0

    def run(script):
        src = DmxSource(0, TICK, script)
        rx = DmxRx(0, 1e9 / TICK, table="rx")
        b = Board(src, rx)
        for t in range(src.end + 2000):
            b(t, 0, 0)
        rx._finish()
        return rx

    bad = []
    s1, s2 = list(range(1, 30)), [0xFF, 0x00, 0x55, 0xAA]
    rx = run([("packet", 0, s1), ("mark", 50), ("packet", 0, s2, {"mark": 7, "bit": 3.92}),
              ("mark", 900), ("packet", 0x17, s2, {"bit": 4.08}), ("mark", 1300)])
    got = [p["slots"] for p in rx.packets]
    if rx.violations or got != [[0] + s1, [0] + s2, [0x17] + s2]:
        bad.append(f"clean: {rx.violations[:3]} {got}")
    for name, opts in (("a BREAK of 80 us", {"brk": 80}), ("a MAB of 6 us", {"mab": 6}),
                       ("a bit of 4.2 us", {"bit": 4.2})):
        if not run([("packet", 0, s2), ("mark", 1000), ("packet", 0, s2, opts), ("mark", 1300),
                    ("packet", 0, s2)]).violations:
            bad.append(f"missed: {name}")
    rx = run([("packet", 0, s1, {"stop_low": 3}), ("mark", 1300), ("packet", 0, s2)])
    if not rx.violations or rx.packets[0]["slots"] != [0, 1, 2] or not rx.packets[0].get("discard"):
        bad.append(f"missed: a framing error ({rx.packets[0]})")
    return bad
