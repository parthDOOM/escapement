"""A TM1637 LED driver with key scan (the chip is the controller), written from Titan Micro
Electronics, *TM1637 LED Drive Control Special Circuit*, datasheet V2.4: the interface
interpretation, the command tables (data, address, display control), the key scan data, and
the switching and timing characteristics.

Two wires: CLK, which the controller drives, and DIO, open drain with a pull-up (the
datasheet's connection drawing has 10 kOhm on both). The TM1637 has no address: it takes
every transfer.

  * START: DIO falls while CLK is high; STOP: DIO rises while CLK is high. DIO changes only
    while CLK is low otherwise ("Interface interpretation").
  * A byte is 8 clocks, least significant bit first, taken at CLK's rising edge (pin table:
    "data input and output at rising edge"), then a 9th clock for ACK: the TM1637 pulls DIO
    low at the falling edge of the 8th clock and lets it go at the end of the 9th.
  * The first byte after START is a command, told by B7 B6: 01 data command (B1 B0: 00 write
    the display registers, 10 read the keys, 01 and 11 not permitted; B2: 0 address auto
    increment, 1 fixed address; B3: 1 test mode, for the maker), 10 display control (B3 on,
    B2 to B0 the pulse width), 11 address command (C0H to C5H; C6H or higher: the data is
    ignored until a valid address is set; C0H after power-on). Unused bits are 0.
  * After an address command, the bytes that follow in the same transfer are display data,
    to the address and on to the next one in auto increment mode.
  * After the read command (42H) the TM1637 sends the key byte: its bit 0 from the end of the
    command's 9th clock, each next bit after a falling edge, then ACK as for a byte it takes.
    No key: FFH. Bits 2 to 0 are 8 - n for key line SGn, bits 4 and 3 are 01 for K1 and 10 for
    K2, bits 7 to 5 are 1 (the key scan table: K1 with SG1 reads F7H).
  * A STOP inside a byte ends the transfer and the byte is lost.

The timing it checks (Switching and Timing characteristics, VDD 4.5 to 5.5 V):
  * CLK high and low 400 ns at least (PWCLK) inside a transfer;
  * at most 500 kHz (Fmax, rising edge to rising edge within a byte), and under 250 kHz while
    the keys are read ("the clock frequency should be less than 250K");
  * DIO set up 100 ns before a rising edge of CLK (tSETUP), and held 100 ns (tHOLD): the
    datasheet's figure for tHOLD is not in its text, so the model takes the stricter of the two
    readings and asks that the controller change DIO no sooner than 100 ns after CLK falls (it
    may not change DIO at all while CLK is high, so a hold after the rising edge always holds);
    a START or STOP at least 100 ns from either edge of CLK;
  * the wait before the key byte, tWAIT, 1 us from CLK's rise to its fall (CLK up to CLK down),
    in the 9th clock of the read command;
  * no START or STOP inside a byte, every transfer opened by START and closed by STOP, no clock
    outside a transfer, a valid command first, nothing after a command that takes no data;
  * the controller lets DIO go while the TM1637 sends: a key bit sent as 1 read as 0 is someone
    else holding the line.
It answers after `pull_ns` (DIO pulled low: tPZL, 100 ns at most) and `release_ns` (let go:
tPLZ, 300 ns at most) from the falling edge of CLK. `keys` is the key byte it sends at each
key read in turn (FFH once the list runs out). With `bit_khz` given (the interface sheet's
rate), CLK within a byte is never faster than that and no more than 10% slower.

`transfers` lists each transfer as its bytes on the line (the key byte included), `display`
the six display registers (None until written), `control` the last display control command's
low four bits, `errors()` every violation.
"""

from __future__ import annotations

import bisect

from .board import Device


def key_code(k: int | None, sg: int = 1) -> int:
    """The key byte for key K`k` (1 or 2) on line SG`sg` (1 to 8); no key (None): FFH."""
    if k is None:
        return 0xFF
    return 0xE0 | (0x10 if k == 1 else 0x08) | (8 - sg)


class Tm1637(Device):
    def __init__(self, clk: int, dio: int, tick_ns: float, bit_khz: float | None = None,
                 pull_ns: float = 50.0, release_ns: float = 150.0, keys=(), ack: bool = True):
        self.rests(tick_ns, clk=(clk, 1, 5000), dio=(dio, 1, 5000))
        self.clk, self.dio, self.tick = clk, dio, tick_ns
        self.period_ns = None if bit_khz is None else 1e6 / bit_khz
        self.pd = max(1, round(pull_ns / tick_ns))
        self.rd = max(1, round(release_ns / tick_ns))
        self.keys, self.ack = list(keys), ack
        self.display: list[int | None] = [None] * 6
        self.control: int | None = None
        self.auto, self.addr = True, 0
        self.transfers: list[list[int]] = []
        self.violations: list[str] = []
        self._prev: int | None = None
        self._rise: int | None = None
        self._fall: int | None = None
        self._start: int | None = None                 # the open transfer's START tick
        self._tx: list[int] | None = None              # the open transfer's bytes
        self._k = 0                                    # clocks of the byte so far (1 to 9)
        self._byte = 0
        self._cmd: str | None = None
        self._read = False                             # this byte is the TM1637's key byte
        self._read_next = False                        # the next one will be
        self._key = 0xFF
        self._reads = 0
        self._ack_rise: int | None = None
        self._dchg: int | None = None                  # the controller's last DIO change
        self._out: int | None = None                   # what the TM1637 does to DIO: 0 or None
        self._mine: int | None = None                  # the tick its output last changed
        self._plan: list[tuple[int, int, int | None]] = []
        self._seq = 0
        self._outside = False

    def errors(self) -> list[str]:
        out = [f"TM1637: {v}" for v in self.violations[:10]]
        if self._tx is not None and (self._tx or self._k):
            out.append(f"TM1637: a transfer not closed by STOP ({len(self._tx)} bytes, "
                       f"{self._k} clocks of the next)")
        return out

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    def _ns(self, a: int, b: int) -> float:
        return (b - a) * self.tick

    def _drive(self, at: int, level: int | None):
        self._seq += 1
        bisect.insort(self._plan, (at, self._seq, level))

    def _send(self, e: int, bit: int):
        self._drive(e + (self.rd if bit else self.pd), None if bit else 0)

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1                                      # bus is the level of tick t - 1
        prev, self._prev = self._prev, bus
        if prev is not None:
            c0, c1 = prev >> self.clk & 1, bus >> self.clk & 1
            d0, d1 = prev >> self.dio & 1, bus >> self.dio & 1
            if d0 != d1 and self._mine != e:           # a change the controller made
                if c0 != c1:
                    self._bad(f"t={e}: CLK and DIO changed in the same tick")
                elif c1:
                    self._condition(e, d1)
                else:
                    self._data(e)
            if c0 == 0 and c1 == 1:
                self._rising(e, d1)
            elif c0 == 1 and c1 == 0:
                self._falling(e)
        while self._plan and self._plan[0][0] <= t:
            level = self._plan.pop(0)[2]
            if level != self._out:
                self._out, self._mine = level, t
        return (1 << self.dio, 0) if self._out == 0 else (0, 0)

    def _data(self, e: int):
        """DIO changed while CLK is low."""
        self._dchg = e
        if self._tx is not None and self._fall is not None and self._ns(self._fall, e) < 100:
            self._bad(f"t={e}: DIO changed {self._ns(self._fall, e):.0f} ns after CLK fell "
                      f"(hold 100 ns)")

    def _condition(self, e: int, level: int):
        """DIO changed while CLK is high: START (falling) or STOP (rising)."""
        name = "START" if level == 0 else "STOP"
        if self._rise is not None and self._ns(self._rise, e) < 100:
            self._bad(f"t={e}: {name} {self._ns(self._rise, e):.0f} ns after CLK rose (100)")
        # CLK rises before every START inside a transfer and every STOP, so one clock is the
        # condition's own; more is a byte cut short
        if self._tx is not None and self._k > 1:
            self._bad(f"t={e}: {name} after {self._k - 1} clocks of a byte")
        if level == 0:
            if self._tx is not None and self._k <= 1:
                self._bad(f"t={e}: START inside a transfer (no STOP before it)")
            if self._tx is not None:
                self.transfers.append(self._tx)
            self._tx, self._start, self._cmd = [], e, None
            self._read = self._read_next = False
        else:
            if self._tx is None:
                return                                 # DIO let go on an idle bus
            self.transfers.append(self._tx)
            self._tx, self._start = None, None
            self._read = self._read_next = False
        self._k, self._byte = 0, 0

    def _rising(self, e: int, bit: int):
        if self._tx is None:
            if not self._outside:
                self._bad(f"t={e}: CLK pulses outside a transfer (no START)")
                self._outside = True
            self._rise = e
            return
        if self._fall is not None and (self._rise is None or self._fall > self._rise) \
                and self._ns(self._fall, e) < 400:
            self._bad(f"t={e}: CLK low {self._ns(self._fall, e):.0f} ns (PWCLK 400)")
        if self._k >= 1 and self._rise is not None:   # within a byte
            p = self._ns(self._rise, e)
            if p < 2000:
                self._bad(f"t={e}: {p:.0f} ns between rising edges of CLK (500 kHz: 2000)")
            if self._read and p <= 4000:
                self._bad(f"t={e}: a key bit {p:.0f} ns after the last (under 250 kHz: over 4000)")
            if self.period_ns and not self.period_ns - 1e-6 <= p <= 1.1 * self.period_ns:
                self._bad(f"t={e}: a CLK period of {p:.0f} ns in a byte, asked for "
                          f"{self.period_ns:.0f} (never faster, 10% slower at most)")
        if not self._read and self._k < 8 and self._dchg is not None \
                and self._ns(self._dchg, e) < 100:
            self._bad(f"t={e}: DIO changed {self._ns(self._dchg, e):.0f} ns before CLK rose "
                      f"(setup 100 ns)")
        self._rise = e
        self._k += 1
        k = self._k
        if k <= 8:
            if self._read and self._key >> (k - 1) & 1 and not bit:
                self._bad(f"t={e}: DIO low at key bit {k - 1}, which the TM1637 sends as 1")
            self._byte |= bit << (k - 1)
        else:
            self._ack_rise = e

    def _falling(self, e: int):
        if self._tx is None:
            self._fall = e
            return
        if self._k and self._rise is not None and (self._fall is None or self._rise > self._fall) \
                and self._ns(self._rise, e) < 400:
            self._bad(f"t={e}: CLK high {self._ns(self._rise, e):.0f} ns (PWCLK 400)")
        if not self._tx and not self._k and self._start is not None \
                and self._ns(self._start, e) < 100:
            self._bad(f"t={e}: CLK fell {self._ns(self._start, e):.0f} ns after START (100)")
        self._fall = e
        k = self._k
        if k == 8:
            self._byte_done(e)
        elif k == 9:
            if self._read_next and self._ns(self._ack_rise, e) < 1000:
                self._bad(f"t={e}: {self._ns(self._ack_rise, e):.0f} ns from CLK up to CLK down "
                          f"before the key byte (tWAIT 1 us)")
            self._k, self._byte = 0, 0
            if self._read_next:
                self._read, self._read_next = True, False
                self._key = self.keys[self._reads] if self._reads < len(self.keys) else 0xFF
                self._reads += 1
                self._send(e, self._key & 1)
            else:
                self._read = False
                self._drive(e + self.rd, None)
        elif self._read and 1 <= k <= 7:
            self._send(e, self._key >> k & 1)

    def _byte_done(self, e: int):
        b = self._byte
        self._tx.append(b)
        if len(self._tx) == 1:
            top = b >> 6
            if top == 0:
                self._bad(f"t={e}: first byte {b:02X}H is no command (B7 B6 00)")
            elif b & 0x30:
                self._bad(f"t={e}: command {b:02X}H has B5 B4 set (they are 0)")
            if top == 1:
                if b & 3 in (1, 3):
                    self._bad(f"t={e}: data command {b:02X}H: B1 B0 {b & 3:02b} is not permitted")
                if b & 8:
                    self._bad(f"t={e}: data command {b:02X}H sets the test mode")
                self.auto = not b & 4
                self._read_next = b & 3 == 2
                self._cmd = "data"
            elif top == 2:
                self.control, self._cmd = b & 0x0F, "control"
            elif top == 3:
                self.addr, self._cmd = b & 0x0F, "address"
        elif self._cmd == "address":
            if self.addr <= 5:
                self.display[self.addr] = b
            if self.auto:
                self.addr += 1
        elif not (self._read and len(self._tx) == 2):
            self._bad(f"t={e}: byte {b:02X}H after a command that takes no data")
        if self.ack:
            self._drive(e + self.pd, 0)


def selftest() -> list[str]:
    """Drive the TM1637 from a scripted controller at 100 kHz and 40 ns ticks: a display write
    in auto increment mode, a display control and two key reads, decoded clean with the keys
    read back; then a 400 ns period, a change 40 ns before a rising edge, a key read at 255 kHz,
    a controller holding DIO in a key read, a STOP inside a byte and the wrong rate for the
    sheet are caught, and a TM1637 that does not acknowledge reads as ACK 1."""
    from .board import Board

    class Ctl(Device):
        def __init__(self, ops, h=125, off=None, hold_bit=None):
            off = h // 2 if off is None else off
            self.plan, self.samples = [(1, None)] * 20, []
            for op in ops:
                d = self.plan[-1][1]
                if op == "S":
                    self.plan += [(1, None)] * h + [(1, 0)] * h
                elif op == "P":
                    self.plan += [(0, d)] * off + [(0, 0)] * (h - off) + [(1, 0)] * h \
                        + [(1, None)] * h
                else:
                    kind, b, n = op[0], op[1], op[2] if len(op) > 2 else 9
                    bits = [b >> i & 1 for i in range(8)] + [1] if kind == "B" else [1] * 9
                    if kind == "R" and hold_bit is not None:
                        bits[hold_bit] = 0
                    for b1 in bits[:n]:
                        lvl = None if b1 else 0
                        self.plan += [(0, d)] * off + [(0, lvl)] * (h - off) + [(1, lvl)] * h
                        self.samples.append(len(self.plan) - 1)
                        d = lvl
            self.plan += [(1, None)] * 40
            self.got: list[int] = []
            self._s = set(self.samples)

        def step(self, t, bus):
            if t >= len(self.plan):
                return 0, 0
            if t - 1 in self._s:
                self.got.append(bus >> 1 & 1)
            ck, d = self.plan[t]
            return (0 if ck else 1) | (2 if d == 0 else 0), (1 if ck else 0)

    def run(ops, bit_khz=None, ack=True, keys=(), **kw):
        tm = Tm1637(0, 1, 40.0, bit_khz=bit_khz, ack=ack, keys=keys)
        ctl = Ctl(ops, **kw)
        b = Board(tm, ctl)
        for t in range(len(ctl.plan) + 20):
            b(t, 0, 0)
        return tm, ctl, b

    def nine(bits, i):
        v = bits[9 * i:9 * i + 9]
        return sum(x << j for j, x in enumerate(v))

    digits = [0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D]
    clean = ["S", ("B", 0x40), "P", "S", ("B", 0xC0)] + [("B", x) for x in digits] + ["P",
             "S", ("B", 0x8C), "P", "S", ("B", 0x42), ("R", 0), "P", "S", ("B", 0x42), ("R", 0), "P"]
    bad = []
    k1, k2 = key_code(1, 3), key_code(2, 8)
    tm, ctl, b = run(clean, bit_khz=100, keys=[k1, k2])
    words = [nine(ctl.got, i) for i in range(len(ctl.got) // 9)]
    want = [0x40, 0xC0] + digits + [0x8C, 0x42, k1, 0x42, k2]
    if b.errors() or tm.display != digits or tm.control != 0x0C or words != want \
            or tm.transfers != [[0x40], [0xC0] + digits, [0x8C], [0x42, k1], [0x42, k2]]:
        bad.append(f"clean: {b.errors()[:3]} {tm.display} {[hex(w) for w in words]}")
    if (k1, k2) != (0xF5, 0xE8) or key_code(1, 1) != 0xF7 or key_code(2, 1) != 0xEF:
        bad.append("key codes differ from the datasheet's table")
    short = ["S", ("B", 0x40), "P"]
    for name, ops, kw in (
            ("a 400 ns period", short, {"h": 5}),
            ("a change 40 ns before a rising edge", short, {"off": 124}),
            ("a key read at 255 kHz", ["S", ("B", 0x42), ("R", 0), "P"], {"h": 49}),
            ("the controller holding DIO in a key read", ["S", ("B", 0x42), ("R", 0), "P"],
             {"hold_bit": 2}),
            ("a STOP inside a byte", ["S", ("B", 0xC0, 4), "P"], {}),
            ("no START", [("B", 0x40), "P"], {})):
        if not run(ops, keys=[0xFF], **kw)[2].errors():
            bad.append(f"missed: {name}")
    for khz in (200, 50):
        if not run(short, bit_khz=khz)[2].errors():
            bad.append(f"missed: CLK at 100 kHz, {khz} kHz asked for")
    tm, ctl, b = run(short, ack=False)
    if b.errors() or nine(ctl.got, 0) != 0x140:
        bad.append(f"no ACK: {b.errors()[:3]} {nine(ctl.got, 0):#x}")
    return bad
