"""An ISO/IEC 7816-3 card with the T = 0 protocol (the chip is the reader: the interface
device, or terminal), written from ETSI TS 102 221 V18.4.0 (2026-05), "Smart Cards;
UICC-Terminal interface; Physical and logical characteristics", which specifies the same
electrical layer, character frame and T = 0 protocol as ISO/IEC 7816-3 and leaves the reset
timing to it. That timing (RST low for 400 clock cycles at least, an answer 400 to 40,000
cycles after RST rises) is ISO/IEC 7816-3's as the secondary sources give it; the standard
itself was not at hand.

The card counts time in its clock's cycles, as a card does: an etu is F / D = 372 cycles (the
default; this card does not take part in a PPS exchange). The line is I/O, open drain with the
reader's pull-up: either side pulls it low or lets it go.

The card answers a reset with `atr` (bytes, sent in the direct convention, TS '3B', or the
inverse, TS '3F'), `atr_delay` cycles after RST rises. Then it runs T = 0 (TS 102 221
7.2.2): it takes a five-byte header (CLA INS P1 P2 P3) and answers with procedure bytes:
  READ BINARY (INS 'B0'): P3 bytes of its memory from offset P1 P2, after `nulls` NULL bytes
    ('60') and the ACK (INS); '6C' and the right length if P3 is not that length (when
    `exact` is set); then '90 00';
  UPDATE BINARY (INS 'D6'): the ACK, or before each byte INS's complement when `per_byte`
    is set, then P3 bytes into its memory, then '90 00';
  anything else: '6D 00'.
Each character is a start bit, 8 data bits and even parity, 10 etu, then a guard time. A
receiver that finds the parity wrong pulls I/O low at 10.5 etu for 1 to 2 etu, and the sender
sends the character again (7.2.2.4). `bad` lists the card's characters (counted from 0 after
each reset) that it first sends with the parity wrong, which the reader must refuse; `nack`
lists the reader's characters (counted from 0 after each reset) whose first `nack_times`
arrivals in the run the card refuses although their parity is right, which the reader must
send again.

It checks the reader's side:
  * CLK: 1 to 5 MHz, high 40 to 60% of the period (5.1.4);
  * a reset: RST low for 400 cycles of a running clock at least, I/O let go (high) by then;
  * every character the reader sends: each edge at (n +- 0.2) etu from the start bit's
    leading edge (7.2.1), the parity even, at least 12 etu between the leading edges of two
    consecutive characters, either way (7.2.2.1), and, after the card refused one, sent again
    no sooner than 2 etu after the reader could see the refusal at 11 etu;
  * its error signal on a character of the card's: low from (10.5 +- 0.2) etu for 1 to 2 etu,
    on a character whose parity was wrong, and on every one of those;
  * the reader never pulls I/O low while the card sends a 1, however briefly, nor in the
    guard time (a low gone again by 11 etu is no error signal), and lets it go by the end of
    its own character's parity bit.

`atrs` lists each answer to reset as the card sent it; `got` the reader's characters as the
card accepted them (bytes, after each reset); `apdus` each command as (header, data in, data
out, SW1 SW2); `errors()` every violation.
"""

from __future__ import annotations

from .board import Device

ETU = 372                                 # clock cycles (F = 372, D = 1)


def to_line(b: int, inverse: bool) -> list[int]:
    """The 10 levels of a character, start bit first: direct, logic 1 high and LSB first;
    inverse, logic 1 low and MSB first. The parity makes the logic ones even."""
    bits = [(b >> (7 - i if inverse else i)) & 1 for i in range(8)]
    bits.append(sum(bits) & 1)
    return [0] + [1 - x if inverse else x for x in bits]


def from_line(levels: list[int], inverse: bool) -> tuple[int, bool]:
    """(byte, parity right) from the 9 levels after the start bit."""
    logic = [1 - x if inverse else x for x in levels]
    b = sum(v << (7 - i if inverse else i) for i, v in enumerate(logic[:8]))
    return b, sum(logic) % 2 == 0


class Card(Device):
    def __init__(self, io: int, clk: int, rst: int, tick_ns: float, atr: list[int],
                 inverse: bool = False, atr_delay: int = 1000, mem: bytes = bytes(range(64)),
                 nulls: int = 0, per_byte: bool = False, exact: bool = False, bad=(),
                 nack=(), nack_times: int = 1, turn: float = 16.0):
        self.io, self.clk, self.rst, self.tick = io, clk, rst, tick_ns
        self.atr, self.inverse, self.atr_delay = list(atr), inverse, atr_delay
        self.mem = bytearray(mem)
        self.nulls, self.per_byte, self.exact = nulls, per_byte, exact
        self.bad, self.nack, self.nack_times, self.turn = set(bad), set(nack), nack_times, turn
        self.atrs: list[list[int]] = []
        self.got: list[list[int]] = []
        self.apdus: list[tuple] = []
        self.violations: list[str] = []
        # the clock
        self._prev = None
        self._rise = self._fall = None
        self._cyc = 0                         # rising edges of CLK so far
        self._started = False
        # reset
        self._rst_low_from = 0                # cycle count when RST went low (or the clock began)
        self._in_reset = True
        self._session = None
        # the line
        self._drive: int | None = None        # what the card drives (None: let go)
        self._tx = None                       # the character being sent: dict
        self._rx = None                       # the reader's character being received: dict
        self._last_start = None               # cycle (float) of the last leading edge, either way
        self._last_reader = None              # cycle of the reader's last leading edge
        self._resend_after = None             # earliest restart after the card refused one
        self._want = None                     # the session's request: ("send", b) or ("recv",)
        self._ncard = self._nreader = 0       # characters since the reset, each way
        self._seen: dict[int, int] = {}       # reader character index -> arrivals refused
        self._send_at = None
        self._period = None
        self._bad_sent: set[int] = set()      # card characters already sent once wrong
        self._refused_start = None

    # ------------------------------------------------------------------ helpers
    def errors(self) -> list[str]:
        return [f"7816: {v}" for v in self.violations[:10]]

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    def _now(self, t: int) -> float:
        """The time of tick t in clock cycles (fractions from the last period)."""
        if self._rise is None or self._period is None:
            return float(self._cyc)
        return self._cyc + (t - self._rise) / self._period

    # ------------------------------------------------------------------ the session (T = 0)
    def _t0(self):
        for b in self.atr:
            yield ("send", b)
        self.atrs.append(list(self.atr))
        while True:
            hdr = []
            for _ in range(5):
                hdr.append((yield ("recv",)))
            cla, ins, p1, p2, p3 = hdr
            off = p1 << 8 | p2
            data_in, data_out = [], []
            if ins == 0xB0:
                n = p3 or 256
                avail = max(0, min(len(self.mem) - off, 256))
                if self.exact and n != avail:
                    sw = (0x6C, avail & 0xFF)
                else:
                    for _ in range(self.nulls):
                        yield ("send", 0x60)
                    yield ("send", ins)
                    data_out = [self.mem[off + i] if off + i < len(self.mem) else 0 for i in range(n)]
                    for b in data_out:
                        yield ("send", b)
                    sw = (0x90, 0x00)
            elif ins == 0xD6:
                for _ in range(self.nulls):
                    yield ("send", 0x60)
                if not self.per_byte:
                    yield ("send", ins)
                for i in range(p3):
                    if self.per_byte:
                        yield ("send", ins ^ 0xFF)
                    data_in.append((yield ("recv",)))
                for i, b in enumerate(data_in):
                    if off + i < len(self.mem):
                        self.mem[off + i] = b
                sw = (0x90, 0x00)
            else:
                sw = (0x6D, 0x00)
            yield ("send", sw[0])
            yield ("send", sw[1])
            self.apdus.append((tuple(hdr), data_in, data_out, sw))

    def _next(self, value=None):
        try:
            self._want = self._session.send(value)
        except StopIteration:
            self._want = None

    # ------------------------------------------------------------------ the device
    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1                                  # bus is tick t - 1's level
        prev, self._prev = self._prev, bus
        if prev is None:
            self._period = None
            return self._out()
        ck0, ck1 = (prev >> self.clk) & 1, (bus >> self.clk) & 1
        r0, r1 = (prev >> self.rst) & 1, (bus >> self.rst) & 1
        io0, io1 = (prev >> self.io) & 1, (bus >> self.io) & 1
        if ck0 == 0 and ck1 == 1:
            self._clock_rise(e)
        elif ck0 == 1 and ck1 == 0:
            self._fall = e
        if r0 == 1 and r1 == 0:                    # a reset begins (a warm reset)
            self._reset_low()
        elif r0 == 0 and r1 == 1:
            self._reset_high(io1)
        now = self._now(e)
        if not self._in_reset:
            self._line(e, now, io0, io1)
        return self._out()

    def _out(self):
        if self._drive is None or self._drive == 1:
            return 0, 0
        return 1 << self.io, 0

    def _clock_rise(self, e):
        if self._rise is not None:
            p = (e - self._rise) * self.tick
            if not 200 <= p <= 1000:
                self._bad(f"t={e}: a CLK period of {p:.0f} ns (1 to 5 MHz)")
            if self._fall is not None and self._fall > self._rise:
                duty = (self._fall - self._rise) / (e - self._rise)
                if not 0.4 <= duty <= 0.6:
                    self._bad(f"t={e}: CLK high {duty:.0%} of its period (40 to 60%)")
            self._period = e - self._rise
        else:
            self._period = None
            self._rst_low_from = 0
        self._rise = e
        self._cyc += 1

    def _reset_low(self):
        self._in_reset, self._session, self._want = True, None, None
        self._drive, self._tx, self._rx = None, None, None
        self._rst_low_from = self._cyc

    def _reset_high(self, io):
        low = self._cyc - self._rst_low_from
        if low < 400:
            self._bad(f"RST low for {low} clock cycles (400 at least)")
        if not io:
            self._bad("I/O held low when RST rose (the reader must have let it go)")
        self._in_reset = False
        self._ncard = self._nreader = 0
        self._bad_sent = set()                 # (refusals in _seen count over the whole run)
        self._last_start = self._last_reader = self._resend_after = None
        self.got.append([])
        self._session = self._t0()
        self._next()
        self._send_at = self._cyc + self.atr_delay

    # ------------------------------------------------------------------ the line
    def _line(self, e, now, io0, io1):
        tx, rx = self._tx, self._rx
        if tx is not None:
            self._sending(e, now, io0, io1)
            return
        if rx is not None:
            self._receiving(e, now, io0, io1)
            return
        if io0 == 1 and io1 == 0 and self._drive is None:   # the reader's start bit
            self._start_rx(e, now)
            return
        if self._want and self._want[0] == "send" and self._send_at is not None and now >= self._send_at:
            self._start_tx(now)

    def _start_tx(self, now):
        b = self._want[1]
        levels = to_line(b, self.inverse)
        wrong = self._ncard in self.bad and self._ncard not in self._bad_sent
        if wrong:
            levels[9] ^= 1                         # the parity wrong, this once
            self._bad_sent.add(self._ncard)
        self._tx = {"start": float(self._cyc), "levels": levels, "byte": b, "wrong": wrong,
                    "err_from": None, "err_to": None, "pulled": False}
        self._last_start = float(self._cyc)
        self._drive = 0

    def _sending(self, e, now, io0, io1):
        tx = self._tx
        k = (now - tx["start"]) / ETU              # etu into the character
        if k < 10:
            n = int(k)
            if self._drive == 1 and io1 == 0 and not tx["pulled"]:   # (_drive: what bus shows)
                tx["pulled"] = True                    # said once a character
                self._bad(f"t={e}: I/O low while the card sent a 1 ({k:.2f} etu into '{tx['byte']:02X}')")
            self._drive = tx["levels"][n]
            return
        self._drive = None                         # the guard time: let go
        if io0 == 1 and io1 == 0 and tx["err_from"] is None:
            tx["err_from"] = k
        if io0 == 0 and io1 == 1 and tx["err_from"] is not None and tx["err_to"] is None:
            tx["err_to"] = k
        if k < 11.0:
            return
        if "signalled" not in tx:                  # the sender looks at 11 etu (7.2.2.4)
            tx["signalled"] = io1 == 0
        signalled = tx["signalled"]
        if not signalled:
            if tx["wrong"]:
                self._bad(f"t={e}: no error signal on '{tx['byte']:02X}', sent with its parity wrong")
            if tx["err_from"] is not None:
                self._bad(f"t={e}: I/O low from {tx['err_from']:.2f} etu in the guard time, and high again "
                          f"by 11: no error signal")
            self._tx = None
            self._ncard += 1
            self._next()
            self._send_at = tx["start"] + 12 * ETU     # the card's own guard time: 12 etu
            return
        if k < 13.0:                               # the signal began by 10.7 and lasts 2.2 at most
            return
        a, b = tx["err_from"], tx["err_to"] if tx["err_to"] is not None else k
        if a is None or not 10.3 <= a <= 10.7:
            self._bad(f"t={e}: the reader's error signal began at {a if a is None else round(a, 2)} etu (10.5 +- 0.2)")
        elif not 1.0 - 0.2 <= b - a <= 2.0 + 0.2:
            self._bad(f"t={e}: the reader's error signal lasted {b - a:.2f} etu (1 to 2)")
        if not tx["wrong"]:
            self._bad(f"t={e}: an error signal on '{tx['byte']:02X}', whose parity was right")
        self._tx = None
        self._send_at = tx["start"] + 13.5 * ETU   # sent again, 2 etu after 11 at least

    def _start_rx(self, e, now):
        if self._last_start is not None and now - self._last_start < (12 - 0.2) * ETU:
            self._bad(f"t={e}: the reader's character {(now - self._last_start) / ETU:.2f} etu after "
                      f"the last one (12 at least)")
        if self._resend_after is not None and now < self._resend_after:
            self._bad(f"t={e}: a refused character sent again {(now - self._refused_start) / ETU:.2f} "
                      f"etu after it began (2 etu after the refusal seen at 11, so 13 at least)")
        self._rx = {"start": now, "levels": [], "edges": [], "err": False}
        self._last_start = self._last_reader = now
        self._resend_after = None

    def _receiving(self, e, now, io0, io1):
        rx = self._rx
        k = (now - rx["start"]) / ETU
        if k < 10 and io0 != io1:
            rx["edges"].append(k)
            if abs(k - round(k)) > 0.2:
                self._bad(f"t={e}: an edge {k:.2f} etu into the reader's character (n +- 0.2)")
        n = len(rx["levels"])
        if n < 10 and k >= n + 0.5:
            rx["levels"].append(io1)
            if n == 0 and io1 != 0:
                self._bad(f"t={e}: the reader's start bit was not low at 0.5 etu")
            if n == 9:
                b, ok = from_line(rx["levels"][1:], self.inverse)
                rx["byte"] = b
                idx = self._nreader
                if not ok:
                    self._bad(f"t={e}: the reader sent '{b:02X}' with its parity wrong")
                refuse = not ok or (idx in self.nack and self._seen.get(idx, 0) < self.nack_times)
                rx["err"] = refuse
                if refuse:
                    self._seen[idx] = self._seen.get(idx, 0) + 1
            return
        if n < 10:
            return
        if rx["err"]:
            if 10.5 <= k < 12.0:
                self._drive = 0                    # the error signal: 1.5 etu
                return
            self._drive = None
            if k < 12.0:
                return
            self._resend_after = rx["start"] + (13 - 0.2) * ETU
            self._refused_start = rx["start"]
            self._rx = None
            return
        if k < 10.5:
            if k > 10.2 and not io1 and "held" not in rx:
                rx["held"] = True
                self._bad(f"t={e}: the reader still holds I/O low {k:.2f} etu into its character (10)")
            return
        self._rx = None
        self.got[-1].append(rx["byte"])
        self._nreader += 1
        if self._want and self._want[0] == "recv":
            self._next(rx["byte"])
            self._send_at = rx["start"] + self.turn * ETU
        else:
            self._bad(f"t={e}: the reader sent '{rx['byte']:02X}' when it was the card's turn")


def selftest() -> list[str]:
    """Drive the card from a scripted reader, open loop (its times worked out from the card's):
    a reset, the answer '3B 00', then READ BINARY of 2 bytes, decode clean; so do a card
    character sent with its parity wrong and refused, and a reader character the card refuses
    and the reader sends again 13 etu after it began. Caught: RST low for 300 cycles, CLK high
    30% of its period, an edge 0.3 etu late, two characters 11 etu apart, a wrong parity not
    refused, and a refused character sent again after 12.5 etu."""
    from .board import Board
    P = 8                                       # ticks a clock cycle: 320 ns at 40 ns
    R = 500

    class Reader(Device):
        def __init__(self, end, rst_at=R, chars=(), errs=(), duty=0.5, late=None):
            self.rst_at, self.duty = rst_at * P, duty
            self.low = bytearray(end * P)
            for c0, b in chars:
                for n, v in enumerate(to_line(b, False)):
                    if v == 0:
                        a, z = (c0 + n * ETU) * P, (c0 + (n + 1) * ETU) * P
                        if late == (c0, n):
                            a += int(0.3 * ETU * P)
                        self.low[a:z] = b"\x01" * (z - a)
            for a, z in errs:
                self.low[a * P:z * P] = b"\x01" * ((z - a) * P)

        def step(self, t, bus):
            clk = (t % P) < self.duty * P
            rst = t >= self.rst_at
            low = t < len(self.low) and self.low[t]
            return (0 if clk else 2) | (0 if rst else 4) | (1 if low else 0), (2 if clk else 0) | (4 if rst else 0)

    def run(rst_at=R, gap=12, bad=(), signal=False, nack=(), resend=13, duty=0.5, late_bit=None):
        c0 = rst_at + 1000                     # the card's first character (atr_delay 1000)
        c1 = c0 + 12 * ETU
        errs = []
        if bad:                                 # the second ATR character, sent wrong once
            if signal:
                errs.append((int(c1 + 10.5 * ETU), int(c1 + 12 * ETU)))
                c1 += int(13.5 * ETU)
        h = c1 + 16 * ETU
        chars = []
        for i, b in enumerate([0x00, 0xB0, 0x00, 0x00, 0x02]):
            chars.append((h, b))
            h += int((resend if i in nack else 0) * ETU)
            if i in nack:
                chars.append((h, b))
            h += gap * ETU
        end = h + 16 * ETU + 6 * 12 * ETU
        late = (chars[1][0], 7) if late_bit else None
        card = Card(0, 1, 2, 40.0, [0x3B, 0x00], bad=bad, nack=nack)
        b = Board(card, Reader(end, rst_at, chars, errs, duty, late), pullups=1)
        for t in range(end * P):
            b(t, 0, 0)
        return card

    bad_runs = []
    for name, kw in (("clean", {}), ("a wrong parity refused", {"bad": {1}, "signal": True}),
                     ("a refused character sent again", {"nack": {2}})):
        c = run(**kw)
        if c.violations or c.atrs != [[0x3B, 0x00]] or c.apdus != [((0, 0xB0, 0, 0, 2), [], [0, 1], (0x90, 0))]:
            bad_runs.append(f"{name}: {c.violations[:3]} {c.atrs} {c.apdus}")
    for name, kw in (("RST low for 300 cycles", {"rst_at": 300}), ("CLK high 30%", {"duty": 0.3}),
                     ("an edge 0.3 etu late", {"late_bit": True}), ("11 etu apart", {"gap": 11}),
                     ("a wrong parity not refused", {"bad": {1}}),
                     ("sent again after 12.5 etu", {"nack": {2}, "resend": 12.5})):
        if not run(**kw).violations:
            bad_runs.append(f"missed: {name}")
    return bad_runs
