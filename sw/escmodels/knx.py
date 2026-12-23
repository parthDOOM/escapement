"""A KNX TP1 bus seen through a transceiver in analog mode (the chip is a sender), with the
devices that acknowledge its telegrams and, if asked, a rival sender. Written from KNX
Association, *Serial Data Transmission and KNX Protocol* (KNX Tutor Seminar,
Serial Data Transmission_E0808f), 2.3.7 and 2.3.8, and onsemi, *NCN5121 Transceiver for KNX
Twisted Pair Networks*, NCN5121/D Rev. 5 (January 2026), "KNX Bus Interfacing", the analog
mode and the Set Repetition Service:

  * 9.6 kbit/s; a 1 is the bus at rest, a 0 an active pulse of 35 us at the start of its
    104 us bit; a 0 overrides a 1 (CSMA/CA: a sender that sends a 1 and hears a 0 has lost);
  * characters start-stop: a start bit, D0 to D7, even parity, a stop bit, and 2 bit times
    before the next (t4): 13 bit times each;
  * the telegram: control field 1 0 R 1 P P 0 0 (R 0 in a repetition; P P 00 system,
    10 alarm, 01 and 11 normal and low), source, receiver, the length octet (its low 4 bits the
    length L), L + 1 more, then the check field: odd parity over all characters (the cross
    check), so L + 8 characters in all;
  * after the telegram a break of one character, then the acknowledgement: IACK CCh, INACK 0Ch,
    BUSY C0h; 50 bit times of bus idle after it (t3); system and alarm priority and
    repetitions go as soon as the bus is free, the lower priorities 3 bit times later (t1);
  * the NCN5121's repetitions: after BUSY when the bus has been idle 150 bit times at least,
    after INACK, a corrupt acknowledgement or none within 30 bit times when it has been idle 50;
    3 of each at most.

Pins: TX from the chip, high for an active pulse; RX to the chip, low while the bus carries a
pulse, anyone's, `rx_delay_ns` later.

It checks the chip's transmissions:
  * every pulse 34 to 36 us (the sources give 35 without a tolerance) and on a bit boundary:
    within 2 us of its character's start plus a whole number of 1/9600 s bits;
  * every character a start bit, eight data bits, even parity and a stop bit, and the next one
    13 bit times after it, no sooner;
  * every telegram whole: control field 1 0 R 1 P P 0 0, L + 8 characters, the check field
    right; cut short only when it lost arbitration;
  * the bus idle before a telegram: 50 bit times since the last pulse ended, 150 after a BUSY,
    and 3 more for a low priority telegram (P P 01 or 11) that is not a repetition;
  * against a rival: no 0 of the chip's where the rival sends a 1 (the rival must win here),
    and no pulse at all once the chip has sent a 1 against the rival's 0.

`acks` is the response to each whole telegram of the chip's in turn: "ack", "nak", "busy",
"none" or "bad" (CCh with its parity bit wrong); "ack" after the list. `rival` is (n, bytes):
a sender that starts its telegram (the check field added) in the same bit as the chip's n-th
attempt; it is acknowledged CCh. `attempts` lists the chip's attempts as (bytes, whole),
`errors()` every violation.
"""

from __future__ import annotations

from .board import Device

BIT_NS = 1e9 / 9600
ACK_CODES = {"ack": 0xCC, "nak": 0x0C, "busy": 0xC0}


def check_field(bs) -> int:
    x = 0
    for b in bs:
        x ^= b
    return ~x & 0xFF


def char_bits(b: int, parity_wrong: bool = False) -> list[int]:
    """A character's 13 bit times: start, D0 to D7, even parity, stop, 2 idle."""
    d = [b >> i & 1 for i in range(8)]
    return [0] + d + [(sum(d) & 1) ^ parity_wrong, 1, 1, 1]


class KnxBus(Device):
    def __init__(self, tx: int, rx: int, tick_ns: float, acks=(), rival=None,
                 rx_delay_ns: float = 1000.0):
        self.tx, self.rx, self.tick = tx, rx, tick_ns
        self.bt = BIT_NS / tick_ns                     # a bit, ticks (not whole)
        self.tol = 2000.0 / tick_ns
        self.pw = round(35000.0 / tick_ns)
        self.d = max(0, round(rx_delay_ns / tick_ns))
        self.acks, self.rival = list(acks), rival
        self.attempts: list[tuple[list[int], bool]] = []
        self.violations: list[str] = []
        self._prev: int | None = None
        self._act = bytearray()                        # per tick: 1 while a pulse is on the bus
        self._own: list[tuple[int, int]] = []          # the devices' pulses, (start, end)
        self._quiet_from = -10 ** 9                    # the last pulse's end, anyone's
        self._need = 50                                # bit times idle before the next telegram
        self._p0: int | None = None                    # the chip's pulse in progress
        self._att: dict | None = None                  # the chip's attempt in progress
        self._whole = 0
        self._rival: dict | None = None                # the rival's bits, from the chip's start

    def errors(self) -> list[str]:
        return [f"KNX: {v}" for v in self.violations[:10]]

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    def _send(self, start: float, chars) -> float:
        """The devices' pulses for (byte, parity_wrong) characters from `start`; returns the
        last character's start."""
        c = start
        for i, (b, pw) in enumerate(chars):
            c = start + i * 13 * self.bt
            for k, bit in enumerate(char_bits(b, pw)):
                if not bit:
                    s = round(c + k * self.bt)
                    self._own.append((s, s + self.pw))
        self._own.sort()
        return c

    # ---- the bus, tick by tick
    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1
        prev, self._prev = self._prev, bus
        chip = bus >> self.tx & 1
        if prev is not None:
            c0 = prev >> self.tx & 1
            if chip and not c0:
                self._pulse(e)
            elif c0 and not chip:
                if self._p0 is not None:
                    w = (e - self._p0) * self.tick
                    if not 34000 <= w <= 36000:
                        self._bad(f"t={self._p0}: a pulse of {w / 1000:.2f} us (35)")
                self._p0 = None
        if self._att is not None and e > self._att["c"] + 13 * self.bt + self.tol:
            self._finish()
        while self._own and self._own[0][1] < t:
            self._own.pop(0)
        own = bool(self._own) and self._own[0][0] <= t
        act = 1 if chip or own else 0
        if self._act and self._act[-1] and not act:
            self._quiet_from = t
        self._act.append(act)
        old = self._act[t - self.d] if t - self.d >= 0 else 0
        m = 1 << self.rx
        return (m, 0) if old else (0, m)

    def at_end(self, t, bus):
        if self._p0 is not None and (t - self._p0) * self.tick > 36000 + self.tick:
            return [f"KNX: t={t}: a pulse of {(t - self._p0) * self.tick / 1000:.1f} us and still on (35)"]
        return []

    # ---- the chip's transmissions
    def _pulse(self, e: int):
        self._p0 = e
        a = self._att
        if a is None:
            self._begin(e)
            return
        g = round((e - a["start"]) / self.bt)
        k = round((e - a["c"]) / self.bt)
        if abs(e - (a["c"] + k * self.bt)) > self.tol:
            self._bad(f"t={e}: a pulse {((e - a['c']) - k * self.bt) * self.tick / 1000:.1f} us "
                      f"off the bit boundary")
        if 11 <= k <= 12:
            self._bad(f"t={e}: a character {k} bit times after the last (13)")
        if k >= 13:
            self._char_done(a)
            a["c"], a["cells"] = e, {0}
            g = round((e - a["start"]) / self.bt)
        else:
            a["cells"].add(k)
        a["g"].add(g)

    def _begin(self, e: int):
        self._att = {"start": e, "c": e, "cells": {0}, "g": {0}, "bytes": [], "bad": False,
                     "quiet": (e - self._quiet_from) / self.bt}
        if self.rival is not None and self.rival[0] == len(self.attempts):
            bs = list(self.rival[1]) + [check_field(self.rival[1])]
            last = self._send(e, [(b, False) for b in bs])
            self._send(last + 26 * self.bt, [(0xCC, False)])
            bits = [bit for b in bs for bit in char_bits(b)]
            self._rival = {"bits": bits, "end": round(last + 13 * self.bt)}

    def _char_done(self, a):
        bits = [0 if k in a["cells"] else 1 for k in range(11)]
        b = sum(bits[1 + i] << i for i in range(8))
        if bits[9] != sum(bits[1:9]) & 1 or bits[10] != 1:
            a["bad"] = True
        a["bytes"].append(b)

    def _lost(self, a) -> bool:
        r = self._rival
        if r is None or a["start"] > r["end"]:
            return False
        lost = None
        for g, rb in enumerate(r["bits"]):
            cb = 0 if g in a["g"] else 1
            if lost is None:
                if cb == 0 and rb == 1:
                    self._bad(f"t={a['start']}: the chip's 0 in bit {g} overrode the rival's 1")
                elif cb == 1 and rb == 0:
                    lost = g
            elif cb == 0:
                self._bad(f"t={a['start']}: a pulse in bit {g}, after losing arbitration in bit {lost}")
                break
        self._rival = None
        return lost is not None

    def _finish(self):
        a, self._att = self._att, None
        self._char_done(a)
        bs = a["bytes"]
        if self._lost(a):
            # it began too soon all the same (its priority bits may be cut off: 50 or 150 at least)
            if a["quiet"] < self._need - 0.05:
                self._bad(f"t={a['start']}: a telegram after {a['quiet']:.1f} bit times of bus idle ({self._need})")
            self._need = 50
            self.attempts.append((bs, False))
            return
        ctl = bs[0]
        need = self._need + (3 if ctl & 0x24 == 0x24 else 0)
        if a["quiet"] < need - 0.05:
            self._bad(f"t={a['start']}: a telegram after {a['quiet']:.1f} bit times of bus idle ({need})")
        if a["bad"]:
            self._bad(f"t={a['start']}: a character with odd parity or no stop bit")
        if ctl & 0xD3 != 0x90:
            self._bad(f"t={a['start']}: control field {ctl:02X}h, not 1 0 R 1 P P 0 0")
        if len(bs) < 7 or len(bs) != (bs[5] & 0x0F) + 8:
            self._bad(f"t={a['start']}: {len(bs)} characters, not the length field's L + 8")
        elif check_field(bs[:-1]) != bs[-1]:
            self._bad(f"t={a['start']}: check field {bs[-1]:02X}h, want {check_field(bs[:-1]):02X}h")
        self.attempts.append((bs, True))
        kind = self.acks[self._whole] if self._whole < len(self.acks) else "ack"
        self._whole += 1
        self._need = 150 if kind == "busy" else 50
        if kind != "none":
            code = 0xCC if kind == "bad" else ACK_CODES[kind]
            self._send(a["c"] + 26 * self.bt, [(code, kind == "bad")])   # 15 bit times after the stop bit


def telegram(ctl: int, src: int, dst: int, npci: int, tpdu) -> list[int]:
    """A standard telegram without its check field: control, source, receiver, the length
    octet (address type, hop count, length L = len(tpdu) - 1), the TPDU."""
    return [ctl, src >> 8, src & 0xFF, dst >> 8, dst & 0xFF, npci | (len(tpdu) - 1)] + list(tpdu)


def repeated(bs: list[int]) -> list[int]:
    """The same telegram as a repetition: R cleared, the check field with it."""
    out = list(bs)
    if out[0] & 0x20:
        out[0] ^= 0x20
        out[-1] ^= 0x20
    return out


def selftest() -> list[str]:
    """Drive the bus from a scripted sender at 1 us ticks: a group write answered INACK and its
    repetition answered IACK, clean; then a 30 us pulse, characters 12 bit times apart, a wrong
    check field, a telegram 40 bit times after the acknowledgement, a low priority telegram after
    51, a repetition after BUSY after 60, a sender that keeps on against a winning rival, are
    caught; a sender that stops where it loses and tries again later is clean."""
    from .board import Board
    tick = 1000.0                                     # 1 us ticks: the bus's logic, quickly
    bt = BIT_NS / tick
    pw = round(35000 / tick)
    g1 = telegram(0xBC, 0x1101, 0x0A01, 0xE0, [0x00, 0x81])
    g1 = g1 + [check_field(g1)]

    class Sender(Device):
        def __init__(self, plan):
            self.pulses = []
            for start, bs, upto, width in plan:
                bits = [bit for b in bs for bit in char_bits(b)]
                for g, bit in enumerate(bits[:upto]):
                    if not bit:
                        s = round(start + g * bt)
                        self.pulses.append((s, s + width))
            self.pulses.sort()
            self.fill()

        def fill(self):
            self.level = bytearray(max(e for _, e in self.pulses) + 1)
            for s, e in self.pulses:
                self.level[s:e] = b"\x01" * (e - s)

        def step(self, t, bus):
            on = t < len(self.level) and self.level[t]
            return (0, 1) if on else (1, 0)

    def after_ack(first_start, n_chars, bits):
        """The start of a telegram `bits` bit times after the acknowledgement of one that
        started at `first_start` with `n_chars` characters (its last pulse ends 9 bits and
        35 us after it starts)."""
        ack = first_start + ((n_chars - 1) * 13 + 26) * bt
        return round(ack + 9 * bt + pw + bits * bt) + 2

    def run(plan, acks=(), rival=None, length=None):
        bus = KnxBus(0, 1, tick, acks=acks, rival=rival, rx_delay_ns=0)
        s = Sender(plan)
        b = Board(bus, s, pullups=0xFE)       # TX pulled down: the transmitter off at reset
        end = length or (max(e for _, e in s.pulses) + int(60 * bt))
        for t in range(end):
            b(t, 0, 0)
        return bus, b

    bad = []
    t0 = 1000
    rep = repeated(g1)
    t1 = after_ack(t0, len(g1), 50)
    bus, b = run([(t0, g1, None, pw), (t1, rep, None, pw)], acks=["nak"])
    if b.errors() or bus.attempts != [(g1, True), (rep, True)]:
        bad.append(f"clean: {b.errors()[:3]} {bus.attempts}")
    wrong = g1[:-1] + [g1[-1] ^ 1]
    low = repeated(g1)
    low[0] |= 0x20                                    # R 1 again, priority low (11)
    low[-1] = check_field(low[:-1])
    for name, plan, acks in (
            ("a 30 us pulse", [(t0, g1, None, round(30000 / tick))], ()),
            ("a wrong check field", [(t0, wrong, None, pw)], ()),
            ("a telegram 40 bit times after the acknowledgement",
             [(t0, g1, None, pw), (after_ack(t0, len(g1), 40), rep, None, pw)], ["nak"]),
            ("a low priority telegram 51 bit times after",
             [(t0, g1, None, pw), (after_ack(t0, len(g1), 51), low, None, pw)], ()),
            ("a repetition 60 bit times after BUSY",
             [(t0, g1, None, pw), (after_ack(t0, len(g1), 60), rep, None, pw)], ["busy"])):
        if not run(plan, acks)[1].errors():
            bad.append(f"missed: {name}")
    # characters 12 bit times apart: shift the second character's pulses a bit early
    spaced = Sender([(t0, g1, None, pw)])
    spaced.pulses = [(s - round(bt), e - round(bt)) if s > t0 + 12 * bt and s < t0 + 26 * bt else (s, e)
                     for s, e in spaced.pulses]
    spaced.fill()
    bus = KnxBus(0, 1, tick, rx_delay_ns=0)
    b = Board(bus, spaced, pullups=0xFE)
    for t in range(t0 + int(400 * bt)):
        b(t, 0, 0)
    if not b.errors():
        bad.append("missed: characters 12 bit times apart")
    # a rival with system priority (B0h) wins in the control field's bit 3 (the chip's BCh)
    rv = telegram(0xB0, 0x1102, 0x0A02, 0xE0, [0x00, 0x80])
    loss = 1 + 2                                      # start bit, D0, D1 equal; D2: 1 against 0
    retry = after_ack(t0, len(rv) + 1, 53)
    _, b = run([(t0, g1, None, pw)], rival=(0, rv))
    if not b.errors():
        bad.append("missed: a sender that keeps on against a winning rival")
    bus, b = run([(t0, g1, loss + 1, pw), (retry, g1, None, pw)], rival=(0, rv))
    if b.errors() or [w for _, w in bus.attempts] != [False, True] or bus.attempts[1][0] != g1:
        bad.append(f"arbitration: {b.errors()[:3]} {bus.attempts}")
    return bad
