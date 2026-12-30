"""Classic CAN bus (2.0A, and 2.0B's extended frames) with one receiving node, for
checking a firmware transmitter. The rules are Bosch's CAN Specification 2.0 (Sep. 1991),
part B (both frame formats); ISO 11898-1:2024 is the current standard and is not read
here (it is sold).

The chip drives TXD (push-pull, 1 = recessive) into a modelled transceiver; the bus is
dominant (0) when TXD is 0 or when this receiver drives it (ACK). The bus level is
returned on RXD.

The receiver keeps a bit clock as part B 10 defines it: a bit of SYNC_SEG, PROP_SEG,
PHASE_SEG1 and PHASE_SEG2 time quanta (`timing`, default the one bit time Bosch fixes,
for SLIO devices: 1 + 1 + 4 + 4 quanta, sample point at 60%, with the widest jump width
min(4, PHASE_SEG1) = 4). It hard-synchronises on a recessive-to-dominant edge in bus
idle and resynchronises on the others: one synchronisation a bit, only after a recessive
sample; an edge before the sample point lengthens PHASE_SEG1, one after it shortens
PHASE_SEG2, by its phase error or the jump width, whichever is less. It samples each bit,
removes stuff bits (and flags a stuff error after six identical bits), checks the CRC-15
(polynomial 0x4599, part B 3.2.1), checks the fixed-form delimiters, and drives the ACK
slot dominant when the CRC matched.

Between frames (part B 3.2.5): after a frame's end, three bits of intermission. A
dominant bit sampled in the first or second is an overload condition (3.2.4), reported
here as a violation: no node may start a frame then. One sampled in the third is a start
of frame; after it the bus is idle, and any recessive-to-dominant edge is one. Before the
first frame, and after a stuff error, the node integrates: 11 recessive bits first.

The transmitter's bit rate: each recessive-to-dominant edge it sends, from the start of
frame up to the ACK slot, against the nominal grid. The rate is the last of them
against its bit count; it is a violation when it is off by more than `rate_tol`, by
default the oscillator tolerance df the receiver's timing allows (Hartwich and Bassemir,
"The Configuration of the CAN Bit Timing", Bosch, 6th iCC 1999: df <= min(PS1, PS2) /
(2 (13 NBT - PS2)) and df <= SJW / (20 NBT); 1.587% for the SLIO timing, Bosch's
1.58%, part B 9). A transmitter's own rounding counts against the same budget as its
crystal, so this is the most a perfect crystal could leave. Decoded frames are kept in
.frames, each with its measured "rate_err".
"""

from __future__ import annotations

import math

from .board import Device


def can_tolerance(prop: int, ps1: int, ps2: int, sjw: int) -> float:
    """The oscillator tolerance df a CAN bit timing allows (time quanta), after Hartwich
    and Bassemir, section 4: the smaller of its two conditions."""
    nbt = 1 + prop + ps1 + ps2
    return min(min(ps1, ps2) / (2 * (13 * nbt - ps2)), sjw / (20 * nbt))


def crc15(bits: list[int]) -> int:
    crc = 0
    for b in bits:
        nxt = b ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if nxt:
            crc ^= 0x4599
    return crc


def frame_bits(ident: int, data: bytes, rtr: int = 0, ext: bool = False, dlc: int | None = None) -> list[int]:
    """A classic data or remote frame from SOF through the CRC sequence, unstuffed: 2.0A
    (11-bit identifier), or 2.0B with ext (29-bit: base identifier, SRR, IDE, extension,
    RTR, r1, r0). A remote frame carries no data; its DLC is `dlc`, or len(data)."""
    dlc = len(data) if dlc is None else dlc
    if ext:
        bits = [0] + [(ident >> (28 - i)) & 1 for i in range(11)] + [1, 1]
        bits += [(ident >> (17 - i)) & 1 for i in range(18)] + [rtr, 0, 0]
    else:
        bits = [0] + [(ident >> (10 - i)) & 1 for i in range(11)] + [rtr, 0, 0]
    bits += [(dlc >> (3 - i)) & 1 for i in range(4)]
    for byte in (b"" if rtr else data):
        bits += [(byte >> (7 - i)) & 1 for i in range(8)]
    crc = crc15(bits)
    return bits + [(crc >> (14 - i)) & 1 for i in range(15)]


def stuff_can(bits: list[int]) -> list[int]:
    """After five equal bits the complement is inserted; it starts the next run."""
    out: list[int] = []
    last, run = None, 0
    for b in bits:
        out.append(b)
        run = run + 1 if b == last else 1
        last = b
        if run == 5:
            out.append(1 - b)
            last, run = 1 - b, 1
    return out


def encode_frame(ident: int, data: bytes, ack: bool = True, rtr: int = 0, ext: bool = False,
                 dlc: int | None = None, bad_crc: bool = False) -> list[int]:
    """Bus levels of a whole frame: stuffed SOF..CRC, CRC delimiter, ACK slot (dominant if
    a receiver acknowledged), ACK delimiter, seven recessive bits of end of frame.
    bad_crc flips the last CRC bit before stuffing."""
    bits = frame_bits(ident, data, rtr, ext, dlc)
    if bad_crc:
        bits[-1] ^= 1
    return stuff_can(bits) + [1, 0 if ack else 1, 1] + [1] * 7


class CanSource(Device):
    """Other nodes on the bus: plays `frames`, a list of (start tick, levels), one level
    per bit of `period` ticks (fractional for an offset clock), on `pin` as an
    open-drain bus (dominant 0 pulls it low, recessive leaves the pull-up)."""

    def __init__(self, pin: int, frames: list[tuple[int, list[int]]], period: float):
        self.pin, self.period = pin, period
        self.frames = sorted(frames)

    def step(self, t, bus):
        for t0, lv in self.frames:
            if t < t0:
                break
            k = int((t - t0) / self.period)
            if k < len(lv):
                return ((1 << self.pin) if lv[k] == 0 else 0), 0
        return 0, 0


class CanBus(Device):
    """bit_ticks may be fractional; `timing` is (PROP_SEG, PHASE_SEG1, PHASE_SEG2, SJW) in
    time quanta; `sample`, if given, moves the sample point (a fraction of the bit) and
    leaves the jump width and tolerance to `timing`."""

    def __init__(self, tx: int, rx: int, bit_ticks: float, sample: float | None = None,
                 ack: bool = True, timing: tuple[int, int, int, int] = (1, 4, 4, 4),
                 rate_tol: float | None = None):
        self.rest = {tx: (1, 20 * bit_ticks)}          # (an error flag is 12 dominant bits at most)
        prop, ps1, ps2, sjw = timing
        assert 1 <= sjw <= min(4, ps1, ps2), "SJW is 1 to min(4, PHASE_SEG1) (part B 10)"
        assert 8 <= 1 + prop + ps1 + ps2 <= 25, "a bit is 8 to 25 time quanta (part B 10)"
        self.tx, self.rx, self.bit = tx, rx, bit_ticks
        tq = bit_ticks / (1 + prop + ps1 + ps2)
        self.sp = sample * bit_ticks if sample is not None else (1 + prop + ps1) * tq
        self.sjw = sjw * tq
        self.rate_tol = can_tolerance(*timing) if rate_tol is None else rate_tol
        self.ack = ack
        self.frames: list[dict] = []
        self.violations: list[str] = []
        self._mode = "integrate"    # integrate (11 recessive bits), idle, frame, intermission
        self._idle_since = 0
        self._sof = None            # tick of the SOF edge of the frame being received
        self._raw: list[int] = []   # sampled bits (with stuff bits)
        self._bits: list[int] = []  # destuffed bits
        self._edges: list[tuple[int, int]] = []   # (tick, bit) of each edge the sender made
        self._run_val, self._run = None, 0
        self._stuffing = True
        self._ack_from = self._ack_to = -1
        self._prev = 1
        self._t0 = 0.0              # start of the bit being received (its SYNC_SEG)
        self._nb = 0.0              # start of the next bit
        self._sampled = self._synced = False
        self._last = 1              # the level at the last sample point
        self._inter = 0             # intermission bits sampled
        self._last_edge = 0         # tick of the last recessive-to-dominant edge
        self._last_dom = 0          # tick of the last dominant level

    def step(self, t, bus):
        txd = (bus >> self.tx) & 1
        dominant = (txd == 0) or (self._ack_from <= t < self._ack_to)
        level = 0 if dominant else 1
        edge = level == 0 and self._prev == 1
        if edge:
            self._last_edge = t
        if level == 0:
            self._last_dom = t
        if self._mode in ("integrate", "idle"):
            if edge and (self._mode == "idle" or t - self._idle_since >= 11 * self.bit):
                self._bit_at(t)                         # hard synchronisation
                self._start(t)
            elif level == 0:
                self._idle_since = t
        else:
            if self._sampled and t >= self._nb:
                self._bit_at(self._nb)                  # the next bit time begins
            if edge:
                self._resync(t)
            if not self._sampled and t >= self._t0 + self.sp:
                self._sampled, self._last = True, level
                if self._mode == "frame":
                    self._sample(t, level)
                else:
                    self._intermission(t, level)
        self._prev = level
        return ((1 << self.rx) if dominant else 0), 0

    # ------------------------------------------------------------ bit clock
    def _bit_at(self, t0):
        self._t0, self._nb = t0, t0 + self.bit
        self._sampled = self._synced = False

    def _resync(self, t):
        if self._synced or self._last != 1:
            return                                      # rules 1 and 2
        if self._mode == "frame" and (self._ack_from < 0 or t < self._ack_from):
            self._edges.append((t, len(self._raw)))
        if not self._sampled:                           # phase error >= 0: lengthen PS1
            self._bit_at(t if t - self._t0 <= self.sjw else self._t0 + self.sjw)
        elif self._nb - t <= self.sjw:                  # phase error < 0: shorten PS2
            self._bit_at(t)
        else:
            self._nb -= self.sjw
        self._synced = True

    def _intermission(self, t, b):
        self._inter += 1
        if b == 0 and self._inter < 3:
            self.violations.append(f"t={t}: dominant in bit {self._inter} of intermission "
                                   "(a frame may start only after its three bits)")
        if b == 0:
            self._start(self._last_edge)
            self._sample(t, 0)                          # this bit is the start of frame
        elif self._inter == 3:
            self._mode = "idle"

    # ------------------------------------------------------------ receiver
    def _start(self, t):
        self._mode = "frame"
        self._sof = t
        self._raw, self._bits, self._edges = [], [], []
        self._run_val, self._run, self._stuffing = None, 0, True
        self._crc_done = False
        self._ack_from = self._ack_to = -1

    def _sample(self, t, b):
        self._raw.append(b)
        if self._stuffing:
            if self._run == 5:
                if b == self._run_val:
                    self.violations.append(f"t={t}: stuff error (six identical bits)")
                    self._sof, self._mode = None, "integrate"
                    self._idle_since = self._last_dom   # 11 recessive bits from the last dominant
                    return
                self._run_val, self._run = b, 1       # stuff bit: dropped
                if self._crc_done:                    # (a stuff bit may follow the CRC)
                    self._stuffing = False
                return
            if self._crc_done:
                self._stuffing = False                # no stuff bit: this is the delimiter
            elif b == self._run_val:
                self._run += 1
            else:
                self._run_val, self._run = b, 1
        self._bits.append(b)
        self._parse(t)

    def _field(self, a, n):
        return int("".join(map(str, self._bits[a:a + n])), 2)

    def _parse(self, t):
        bits = self._bits
        n = len(bits)
        if n < 19:
            return
        # 2.0A: SOF, identifier 1-11, RTR 12, IDE 13 (dominant), r0, DLC 15-18, data from 19.
        # 2.0B (IDE recessive): base identifier 1-11, SRR 12, IDE 13, extension 14-31, RTR 32,
        # r1, r0, DLC 35-38, data from 39.
        ext = bits[13] == 1
        if ext and n < 39:
            return
        hdr = 39 if ext else 19
        rtr = bits[32] if ext else bits[12]
        dlc = min(self._field(hdr - 4, 4), 8)
        ndata = 0 if rtr else dlc                       # a remote frame has no data field
        end_data = hdr + 8 * ndata
        end_crc = end_data + 15
        if n == end_crc:
            self._crc_done = True                       # delimiters are fixed form
            self._crc_ok = crc15(bits[:end_data]) == self._field(end_data, 15)
        elif n == end_crc + 1:
            if bits[-1] != 1:
                self.violations.append(f"t={t}: CRC delimiter not recessive")
            # the ACK slot is the bit after the CRC delimiter: drive it if the CRC matched
            if self.ack and self._crc_ok:
                self._ack_from = math.ceil(self._nb)
                self._ack_to = math.ceil(self._nb + self.bit)
        elif n == end_crc + 3 and bits[-1] != 1:
            self.violations.append(f"t={t}: ACK delimiter not recessive")
        elif n == end_crc + 10:
            if any(b != 1 for b in bits[end_crc + 3:]):
                self.violations.append(f"t={t}: end of frame not recessive")
            data = [self._field(hdr + 8 * i, 8) for i in range(ndata)]
            ident = (self._field(1, 11) << 18) | self._field(14, 18) if ext else self._field(1, 11)
            te, k = self._edges[-1] if len(self._edges) > 1 else (self._sof, 0)
            rate_err = (k * self.bit / (te - self._sof) - 1) if k else 0.0
            if abs(rate_err) > self.rate_tol:
                self.violations.append(f"t={t}: sender's bit rate {rate_err * 100:+.3f}% off, "
                                       f"beyond the {self.rate_tol * 100:.3f}% this bit timing allows")
            self.frames.append({"id": ident, "rtr": rtr, "ide": bits[13],
                                "dlc": self._field(hdr - 4, 4), "data": data,
                                "crc_ok": self._crc_ok, "ack_seen": bits[end_crc + 1] == 0,
                                "raw_bits": len(self._raw), "rate_err": rate_err})
            self._sof, self._mode, self._inter = None, "intermission", 0

    def errors(self):
        return list(self.violations[:5])


class CanNode(CanBus):
    """A whole node: CanBus's receiver with a sender beside it, on one bus with the chip. It sends `frames`, a list of
    (identifier, data, extended), each at the first bit the bus is free (part B 3.2.5: after the intermission), or `gap`
    ticks after the one before if that is later. If another node's start of frame comes first, it joins in that bit.

    A dominant bit where it sends a recessive one, up to the end of the arbitration field, means that it lost: it stops
    sending, receives, and tries again (3.1.3). Any other difference but the ACK slot's is a bit error (6.1). After an error,
    its own or one it finds in the chip's frame, it sends a flag of six dominant bits (3.2.3) and waits for 11 recessive ones,
    the delimiter and the intermission. With `third`, another node on the bus acknowledges this one's frames, as some node does
    on every working bus; without it nobody does, and this node goes on as a controller in self-test mode.

    `late` is the transceivers' delay in ticks: from TXD to the bus, and from the bus to RXD. .frames holds the chip's frames,
    .sent this node's; .both counts the starts in one bit time with the chip's, .lost the frames it gave way with."""

    def __init__(self, tx, rx, bit_ticks, frames=(), gap=0, late=(0, 0), third=True, **k):
        k.setdefault("rate_tol", 1.0)                       # (a start shared with this node says nothing about the chip's rate)
        super().__init__(tx, rx, bit_ticks, **k)
        self.todo, self.gap, self.sent, self.third = list(frames), gap, [], third
        self.both = self.lost = self.bit_errors = 0
        self._out, self._at, self._due, self._flag = None, 0, 0, (0, 0)
        self.pulls = False
        self._txd, self._rxd, self._txp, self._chip = [1] * late[0], [0] * late[1], 1, -10 ** 9

    def step(self, t, bus):
        self._txd.append((bus >> self.tx) & 1)
        txd = self._txd.pop(0)
        if self._txp and not txd:
            self._chip = t                                  # the chip's last recessive-to-dominant edge
        self._txp = txd
        if self._out is None and self.todo and t >= self._due:
            free = (self._mode == "idle" and t >= self._nb
                    or self._mode == "integrate" and t - self._idle_since >= 11 * self.bit)
            if free or self._mode == "frame" and not self._raw and not self._sampled:
                ident, data, ext = self.todo[0]
                self._out, self._at, self._began = encode_frame(ident, bytes(data), ack=self.third, ext=ext), 0, t
                self._arb = len(stuff_can(frame_bits(ident, bytes(data), ext=ext)[:33 if ext else 13]))
        mine = 0 if self._flag[0] <= t < self._flag[1] else 1 if self._out is None else self._out[self._at]
        self.pulls = not mine or self._ack_from <= t < self._ack_to       # this node's own part of the level
        self._rxd.append(super().step(t, bus | 1 << self.tx if txd and mine else bus & ~(1 << self.tx))[0])
        return self._rxd.pop(0), 0

    def _bit_at(self, t0):
        if self._out is not None and self._sampled and self._mode == "frame":
            self._at += 1                                   # the next bit begins
        super()._bit_at(t0)

    def _error(self):
        self._out, self._sof, self._mode, self._idle_since = None, None, "integrate", self._last_dom
        self._flag = (math.ceil(self._nb), math.ceil(self._nb + 6 * self.bit))

    def _sample(self, t, b):
        if self._out is not None and b != self._out[self._at]:
            assert self._at == len(self._raw)
            if self._at < self._arb and b == 0:
                self._out, self.lost = None, self.lost + 1
                self.both += abs(self._chip_sof() - self._began) < self.bit
            elif self._at != len(self._out) - 9:            # (the ACK slot)
                self.bit_errors += 1
                self.violations.append(f"t={t}: bit {self._at} of this node's frame read back as {b}")
                return self._error()
        n, bad, ack = len(self.frames), len(self.violations), self.ack
        self.ack = ack and self._out is None
        super()._sample(t, b)
        self.ack = ack
        if len(self.violations) > bad:
            return self._error()
        if len(self.frames) > n and self._out is not None:
            self.sent.append(self.frames.pop())
            self.todo.pop(0)
            self._out, self._due = None, t + self.gap

    def _chip_sof(self):
        return self._sof if self._sof is not None else -10 ** 9
