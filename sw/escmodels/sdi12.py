"""An SDI-12 data recorder (the chip is the sensor), written from "SDI-12: A Serial-Digital
Interface Standard for Microprocessor-Based Sensors", Version 1.4, 20 February 2023.

The line is at logic level: 1 marking, 0 spacing (3.1's negative logic, after a level
shifter). The recorder drives it while it sends a break or a command and releases it
otherwise; the board's pull-up then holds it marking, as an idle SDI-12 line is.

The recorder plays a script, one action at a time:
  ("break", ms)                 spacing for ms (7.0: 12 ms at least)
  ("mark", ms)                  drive marking for ms (after a break, 8.33 ms at least)
  ("cmd", text, opts)           send the command's characters (4.1: 1200 baud, 7 data bits
                                LSB first, even parity, 1 stop bit); opts: "gap_ms" between
                                characters (1.66 at most), "hold_ms" marking held after the
                                last stop bit before the recorder lets go (7.5 at most),
                                "bad" the index of a character sent with odd parity, "ppm"
                                the recorder's baud error
  ("wait", ms)                  released, listening
It decodes everything the sensor sends while it listens, and checks what section 7 asks of
a sensor:
  * a response's first start bit begins 8.33 ms - 0.40 to 15 ms + 0.40 after the end of the
    command's last stop bit;
  * no more than 1.66 ms of marking between a response's characters (no tolerance);
  * each character's edges on its bit boundaries at 1200 baud (within 10% of a bit), its
    start bit spacing, stop bit marking, parity even;
  * a response is the address, printable characters, then <CR><LF> (4.2, 4.4);
  * the sensor sends nothing while the recorder drives the line (the board reports a fight),
    and nothing that is not a response to a command or a service request.
The sensor's release of the line within 7.5 ms is judged by the board too: a case sends the
next break 7.9 ms after a response, and a sensor still driving fights it.

`exchanges` lists, per command, (command, response or None, ms from the command's end to the
response's first start bit); a response ends at its <CR><LF>. `unsolicited` lists what the
sensor sent with no command before it since the last response ended (a service request);
`errors()` lists every violation.
"""

from __future__ import annotations

from .board import Device

BAUD = 1200


def frame(ch: int, bad: bool = False) -> list[int]:
    """The 10 bits of a character on the line: start, 7 data LSB first, even parity, stop."""
    d = [(ch >> i) & 1 for i in range(7)]
    p = sum(d) & 1
    return [0] + d + [p ^ bad, 1]


class Sdi12Recorder(Device):
    def __init__(self, pin: int, tick_ns: float, script: list):
        self.pin, self.tick, self.script = pin, tick_ns, list(script)
        self.B = 1e9 / BAUD / tick_ns                 # ticks a bit
        self.exchanges: list[tuple[str, str | None, float | None]] = []
        self.unsolicited: list[str] = []
        self.violations: list[str] = []
        self.done = False
        self._gen = self._run()
        self._drive: int | None = None                # None released, else the level
        self._cmd_end: float | None = None            # tick the last command's stop bit ended
        self._cmd: str | None = None
        self._rx: list[int] = []                      # characters of the response so far
        self._rx_first: float | None = None
        self._char: dict | None = None                # the character being received
        self._last_end: float | None = None           # its predecessor's stop bit end
        self._prev = 1

    def ms(self, m: float) -> int:
        return round(m * 1e6 / self.tick)

    def errors(self) -> list[str]:
        out = [f"SDI-12: {v}" for v in self.violations[:10]]
        if not self.done:
            out.append("SDI-12: the recorder's script did not finish (the run is too short)")
        return out

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    # the recorder's side: a generator of the level it drives each tick (None: released)
    def _run(self):
        for act in self.script:
            kind = act[0]
            if kind == "break":
                self._close()
                for _ in range(self.ms(act[1])):
                    yield 0
            elif kind == "mark":
                for _ in range(self.ms(act[1])):
                    yield 1
            elif kind == "wait":
                for _ in range(self.ms(act[1])):
                    yield None
            elif kind == "cmd":
                text, o = act[1], (act[2] if len(act) > 2 else {})
                self._close()
                B = self.B * (1 + o.get("ppm", 0) / 1e6)
                for i, c in enumerate(text):
                    if i and o.get("gap_ms"):
                        for _ in range(self.ms(o["gap_ms"])):
                            yield 1
                    bits = frame(ord(c), bad=(i == o.get("bad")))
                    for k, b in enumerate(bits):
                        n = round((k + 1) * B) - round(k * B)
                        for _ in range(n):
                            yield b
                self._cmd, self._cmd_end, self._rx, self._rx_first = text, self.now, [], None
                self._last_end = None
                for _ in range(self.ms(o.get("hold_ms", 0))):
                    yield 1
            else:
                raise ValueError(f"unknown action {act!r}")
        self._close()
        self.done = True
        while True:
            yield None

    def _close(self):
        """Record the last command's exchange (its response, or none)."""
        if self._cmd is not None:
            resp = "".join(map(chr, self._rx)) if self._rx else None
            delay = None if self._rx_first is None else (self._rx_first - self._cmd_end) * self.tick / 1e6
            if resp is not None and not resp.endswith("\r\n"):
                self._bad(f"response {resp!r} to {self._cmd!r} does not end with <CR><LF>")
            self.exchanges.append((self._cmd, resp, delay))
            self._cmd = None
        elif self._rx:
            self.unsolicited.append("".join(map(chr, self._rx)))
        self._rx, self._rx_first = [], None

    # the sensor's side: decode what it sends while the recorder listens
    def _receive(self, t: int, level: int):
        c = self._char
        if c is not None:
            if level != self._prev:
                c["edges"].append((t, level))
            if t < c["t0"] + 9.5 * self.B:
                return
            self._finish(c)                  # at the stop bit's middle: the next start
            self._char = None                # bit may fall from its end on
            return
        if self._prev == 1 and level == 0:
            self._char = {"t0": t, "edges": []}

    def _finish(self, c):
        t0, B = c["t0"], self.B
        level, bits = 0, []
        edges = list(c["edges"])
        for i in range(10):                            # each bit's level at its middle
            mid = t0 + (i + 0.5) * B
            while edges and edges[0][0] <= mid:
                level = edges.pop(0)[1]
            bits.append(level)
        for e, _ in c["edges"]:
            off = (e - t0) / B
            if abs(off - round(off)) > 0.1:
                self._bad(f"t={e}: an edge {off:.2f} bits into a character, off its bit boundary")
                break
        if bits[0] != 0 or bits[9] != 1:
            self._bad(f"t={t0}: a character with start {bits[0]}, stop {bits[9]}")
        if sum(bits[1:9]) & 1:
            self._bad(f"t={t0}: a character with odd parity")
        ch = sum(b << i for i, b in enumerate(bits[1:8]))
        if self._rx_first is None:
            self._rx_first = t0
            if self._cmd is not None and self._cmd_end is not None:
                d = (t0 - self._cmd_end) * self.tick / 1e6
                if not 8.33 - 0.40 <= d <= 15.0 + 0.40:
                    self._bad(f"t={t0}: the response to {self._cmd!r} starts {d:.2f} ms after the "
                              f"command (8.33 - 0.40 to 15 + 0.40)")
        elif self._last_end is not None:
            gap = (t0 - self._last_end) * self.tick / 1e6
            if gap > 1.66:
                self._bad(f"t={t0}: {gap:.2f} ms of marking between a response's characters (1.66)")
        if not self._rx and self._cmd is not None and self._cmd[0] not in "?" and chr(ch) != self._cmd[0]:
            if not (len(self._cmd) == 4 and self._cmd[1] == "A"):
                self._bad(f"a response to {self._cmd!r} from address {chr(ch)!r}")
        if not (32 <= ch <= 126 or ch in (13, 10)):
            self._bad(f"t={t0}: a character 0x{ch:02x}, not printable")
        self._rx.append(ch)
        self._last_end = t0 + 10 * B
        if self._rx[-2:] == [13, 10]:        # <CR><LF> ends a response (4.2): what follows
            self._close()                    # before the next command is unsolicited
            self._last_end = None

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        self.now = t
        level = (bus >> self.pin) & 1
        if self._drive is None:
            self._receive(t, level)
        elif self._char is not None:
            self._char = None
        self._prev = level
        self._drive = next(self._gen)
        m = 1 << self.pin
        if self._drive is None:
            return 0, 0
        return (m, 0) if self._drive == 0 else (0, m)


def selftest() -> list[str]:
    """Drive the recorder against a scripted sensor: a clean exchange passes; an answer too
    early, a gap too long between characters and a character with odd parity are caught."""
    class Sensor(Device):
        def __init__(self, rec, at_ms=9.0, gap_ms=0.0, bad=None, text="0\r\n"):
            self.rec, self.at, self.gap, self.bad, self.text = rec, at_ms, gap_ms, bad, text
            self.out: list[tuple[int, int]] = []
            self.seen = None

        def step(self, t, bus):
            r = self.rec
            if r._cmd_end is not None and self.seen != r._cmd_end:
                self.seen = r._cmd_end
                at = r._cmd_end + r.ms(self.at)
                for i, c in enumerate(self.text):
                    for k, b in enumerate(frame(ord(c), bad=(i == self.bad))):
                        a = at + round(k * r.B)
                        self.out.append((a, b))
                    at += round(10 * r.B) + r.ms(self.gap)
                self.out.append((at, None))
            lvl = None
            for a, b in self.out:
                if a <= t:
                    lvl = b
            return (1, 0) if lvl == 0 else (0, 0)

    def run(wait=40, **kw):
        rec = Sdi12Recorder(0, 1e6 / 4000, [("break", 12), ("mark", 8.33), ("cmd", "0!"), ("wait", wait)])
        s = Sensor(rec, **kw)
        from .board import Board
        b = Board(rec, s)
        for t in range(rec.ms(55 + wait)):
            b(t, 0, 0)
        return rec
    bad = []
    r = run()
    if r.violations or r.exchanges != [("0!", "0\r\n", r.exchanges[0][2])] or not r.done:
        bad.append(f"clean: {r.exchanges} {r.violations[:3]}")
    r = run(wait=80, text="0\r\n0\r\n")                # a response, then a service request: two messages
    if r.violations or r.exchanges != [("0!", "0\r\n", r.exchanges[0][2])] or r.unsolicited != ["0\r\n"]:
        bad.append(f"response then service request: {r.exchanges} {r.unsolicited} {r.violations[:3]}")
    for name, kw in (("answer at 7 ms", {"at_ms": 7.0}), ("a 2 ms gap", {"gap_ms": 2.0}),
                     ("odd parity", {"bad": 1})):
        if not run(**kw).violations:
            bad.append(f"missed: {name}")
    return bad
