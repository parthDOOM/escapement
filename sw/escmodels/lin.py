"""LIN (Local Interconnect Network) frame receiver, as a responder sees the bus, and a
commander's header for testing a responder.

Written from the LIN Specification Package, Revision 2.2A (LIN Consortium, 31 December
2010). ISO 17987-3:2025 (second edition, July 2025) is the current standard; it is sold
and is not read here.

- 2.3.1.1: a break of at least 13 nominal bit times dominant (a responder takes one from 11
  of its own) and a delimiter of at least one nominal bit time.
- 2.3.1: the sync byte 0x55, the protected identifier (ID[5:0], P0 = ID0^ID1^ID2^ID4,
  P1 = not(ID1^ID3^ID4^ID5)), 1 to 8 data bytes and the checksum, every byte 8N1, LSB
  first; spaces between bytes may be any length that keeps the frame inside 2.3.2's
  maximum. The checksum (2.3.1.5) is the inverted eight-bit sum with carry over the
  protected identifier and the data (enhanced), or over the data only (classic, always for
  IDs 0x3C and 0x3D).
- 2.3.2: THeader_Max = 1.4 * 34 nominal bits, from the break's fall to the end of the
  identifier's stop bit; TResponse_Max = 1.4 * 10 (N + 1) nominal bits, from there to the
  end of the checksum's stop bit.
- 6.3: the commander's bit rate within 0.5% of nominal (FTOL_RES_MASTER), measured as 6.4.2
  does, between the sync byte's falling edges 8 bits apart; the response's within
  `response_tol` (0.5% when the commander publishes; a responder that does not synchronise
  is allowed 1.5%, FTOL_RES_SLAVE), from each response byte's start edge to its last
  falling edge. Each rate allows the tick's quantisation (an edge is seen to a tick).

A frame's bytes run to the next break, so a long space is read, not taken as the end.
"""

from __future__ import annotations

import math

from .board import Device

FTOL_RES_MASTER = 0.005
FTOL_RES_SLAVE = 0.015


def pid(ident: int) -> int:
    b = [(ident >> k) & 1 for k in range(6)]
    p0 = b[0] ^ b[1] ^ b[2] ^ b[4]
    p1 = 1 - (b[1] ^ b[3] ^ b[4] ^ b[5])
    return ident | p0 << 6 | p1 << 7


def checksum(data, pid_byte=None) -> int:
    s = 0
    for x in ([pid_byte] if pid_byte is not None else []) + list(data):
        s += x
        if s > 255:
            s -= 255
    return ~s & 0xFF


class LinReceiver(Device):
    def __init__(self, pin: int, tick_ns: float, baud: int = 19200,
                 response_tol: float = FTOL_RES_MASTER, unanswered=()):
        self.unanswered = set(unanswered)      # frame IDs no node publishes: a header alone is right
        self.headers: list[int] = []           # the ones seen so
        self.rests(tick_ns, bus=(pin, 1, 50e6 / baud)) # (a break is some 13 bits)
        self.pin, self.bit = pin, 1e9 / baud / tick_ns          # ticks per bit
        self.response_tol = response_tol
        self.levels: list[int] = []
        self.frames: list[dict] = []
        self.violations: list[str] = []

    def step(self, t, bus):
        self.levels.append((bus >> self.pin) & 1)
        return 0, 0

    def _rate(self, t0, b):
        """A byte's rate from its start edge to its last falling edge: (error, quantum),
        or None when it has no falling edge after the start."""
        lv, n = self.levels, len(self.levels)
        last = None
        for k in range(t0 + 1, min(n, int(t0 + 9.5 * b))):
            if lv[k - 1] and not lv[k]:
                last = k
        if last is None:
            return None
        j = round((last - t0) / b)
        return j * b / (last - t0) - 1, 1 / (last - t0)

    def finish(self):
        lv, b, t = self.levels, self.bit, 0
        n = len(lv)

        def low_run(a):
            k = a
            while k < n and lv[k] == 0:
                k += 1
            return k - a

        while t < n:
            if lv[t] == 1:
                t += 1
                continue
            s = t
            t += low_run(t)
            if (t - s) < 11 * b:
                continue                               # not a break
            if (t - s) < 13 * b:
                self.violations.append(f"t={s}: break {(t - s) / b:.3f} bits, under 13")
            d = t
            while t < n and lv[t] == 1:
                t += 1
            if (t - d) < b:
                self.violations.append(f"t={d}: delimiter {(t - d) / b:.3f} bits, under 1")
            got, starts = [], []
            while True:                                # bytes until the next break
                while t < n and lv[t] == 1:
                    t += 1
                if t >= n or low_run(t) >= 11 * b:
                    break
                at = lambda k: lv[min(n - 1, round(t + k * b))]   # noqa: E731
                if at(0.5) != 0:
                    self.violations.append(f"t={t}: start bit")
                    break
                if at(9.5) != 1:                       # a framing error: the frame ends
                    self.violations.append(f"t={t}: stop bit")   # here, and the scan goes on
                    break                              # from this edge (it may be a break)
                starts.append(t)
                got.append(sum(at(k + 1.5) << k for k in range(8)))
                t = round(t + 9.5 * b)
            if len(got) == 2 and got[0] == 0x55 and pid(got[1] & 0x3F) == got[1] and got[1] & 0x3F in self.unanswered:
                self.headers.append(got[1] & 0x3F)
                continue
            if len(got) < 3 or got[0] != 0x55:
                self.violations.append(f"t={s}: frame {got}")
                continue
            p, data, cs = got[1], got[2:-1], got[-1]
            ident = p & 0x3F
            if pid(ident) != p:
                self.violations.append(f"t={s}: PID parity {p:02x}")
            classic = ident in (0x3C, 0x3D)
            if cs != checksum(data, None if classic else p):
                self.violations.append(f"t={s}: checksum {cs:02x}")
            hdr_end = starts[1] + 10 * b
            header = (hdr_end - s) / b
            response = (starts[-1] + 10 * b - hdr_end) / b
            if header > 1.4 * 34:
                self.violations.append(f"t={s}: header {header:.2f} bits, over 1.4 x 34")
            if response > 1.4 * 10 * (len(data) + 1):
                self.violations.append(f"t={s}: response {response:.2f} bits, over "
                                       f"1.4 x {10 * (len(data) + 1)}")
            sync = self._rate(starts[0], b)
            if sync is not None and abs(sync[0]) > FTOL_RES_MASTER + sync[1]:
                self.violations.append(f"t={s}: commander's bit rate {sync[0] * 100:+.3f}% "
                                       f"(sync byte), beyond 0.5%")
            worst = 0.0
            for st in starts[2:]:
                r = self._rate(st, b)
                if r is None:
                    continue
                if abs(r[0]) > self.response_tol + r[1]:
                    self.violations.append(f"t={st}: response bit rate {r[0] * 100:+.3f}%, "
                                           f"beyond {self.response_tol * 100:.1f}%")
                worst = max(worst, abs(r[0]))
            self.frames.append({"id": ident, "data": data, "classic": classic,
                                "header_bits": header, "response_bits": response,
                                "sync_rate": None if sync is None else sync[0],
                                "response_rate": worst})


class LinCommander(Device):
    """A LIN commander's header on an open-drain bus, for testing a responder: for each
    header, a break of `brk` nominal bit times dominant (13 by default), a delimiter of
    `delim` (1), the sync byte 0x55, `space` bit times recessive (0), and the protected
    identifier `pid` (as given, so a wrong parity can be sent), each byte 8N1 LSB first;
    then the bus is left recessive for the response. The break and delimiter are rounded
    up to whole ticks, so they are never short of their nominal length. Headers start every
    `slot_bits` bit times from tick `start`; `scale` stretches the commander's bit time
    (its clock error). The commander only pulls the line low (dominant) or releases it."""

    def __init__(self, pin: int, tick_ns: float, headers, baud: int = 19200, start: int = 1000,
                 slot_bits: int = 200, scale: float = 1.0):
        self.pin = pin
        bit = 1e9 / baud / tick_ns * scale
        self.low: list[tuple[int, int]] = []          # dominant intervals [a, b)
        self.starts: list[int] = []
        for k, h in enumerate(headers):
            h = h if isinstance(h, dict) else {"pid": h}
            t0 = start + round(k * slot_bits * bit)
            self.starts.append(t0)
            brk = math.ceil(h.get("brk", 13) * bit)
            self.low.append((t0, t0 + brk))
            t = t0 + brk + math.ceil(h.get("delim", 1) * bit)   # after the delimiter
            for byte, space in ((0x55, 0), (h["pid"], h.get("space", 0))):
                t += round(space * bit)
                frame = [0] + [(byte >> i) & 1 for i in range(8)] + [1]
                for i, v in enumerate(frame):
                    if v == 0:
                        self.low.append((t + round(i * bit), t + round((i + 1) * bit)))
                t += round(10 * bit)
        self.low.sort()
        self._i = 0

    def step(self, t, bus):
        while self._i < len(self.low) and self.low[self._i][1] <= t:
            self._i += 1
        if self._i < len(self.low) and self.low[self._i][0] <= t:
            return 1 << self.pin, 0
        return 0, 0
