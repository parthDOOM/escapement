"""A PROFIBUS DP station on an RS-485 line (the chip is the master's data link), written from
the sources the interface sheet names (the standard, IEC 61158, is not public): the
open-source DP master profirust (src/consts.rs, src/fdl/telegram.rs, src/fdl/parameters.rs,
src/fdl/active.rs, src/phy/serial.rs) and Siemens, SIMATIC NET FDL Programming Interface.

  * characters 8E1: a start bit, D0 to D7, even parity, a stop bit;
  * telegrams: SD1 10h DA SA FC FCS ED; SD2 68h LE LEr 68h DA SA FC (DSAP SSAP) data FCS ED,
    LE = the octets DA to the last data octet, 3 to 249, LEr = LE; SD3 A2h and 11 octets FCS
    ED; SC E5h alone; ED 16h; the FCS the sum of DA to the last data octet, modulo 256;
  * DA and SA with bit 7 set announce a DSAP and an SSAP after FC; a request's FC has bit 6
    set, and types 0, 4 and 6 (SDN) get no reply;
  * a synchronisation pause of 33 bit times (TSYN) of an idle line before every telegram a
    master sends; a responder waits min TSDR (11 bit times at least) before answering; a master
    that gets no response waits the slot time (from the request's end) before it sends again.

Pins: RX to the chip (the line: idle high); TX and DE from it (its data and its driver
enable). The station drives the line while it answers; the chip's driver must be off then.

It reads the master's characters from the line (RX), as a station on the wire does, and checks
the master's side:
  * every character's edges within a quarter bit of their places from its start edge (the
    model's window: UART receivers sample mid-bit), start, parity and stop right, and each
    next character within a bit of the last one's stop bit (the model's reading: a telegram's
    characters back to back);
  * every telegram whole: a known start delimiter, LE equal to LEr, the FCS and ED;
  * the line idle 33 bit times before each telegram; after a request that got no response
    (from this station, or to an address where there is none), the slot time before the next;
  * the driver off from a bit after the telegram's last stop bit, whoever the telegram was for,
    never on without a telegram, and never on while the station answers (the line would carry
    both).

`respond(octets)` gives a request's answer: a list of octets (DA SA FC ...; the station frames
it), "SC", or None; `faults` lists, per request to this station that would be answered, what
to do wrong: None, "silent", "fcs" or "parity". `requests` lists the master's telegrams' octets
(DA to the last data octet; SC never comes from a master), `errors()` every violation.
"""

from __future__ import annotations

from .board import Device

SD1, SD2, SD3, SC, ED = 0x10, 0x68, 0xA2, 0xE5, 0x16


def telegram(octets) -> list[int]:
    """Frame DA SA FC ... as the FDL does: SD1, SD3 or SD2 by length, the FCS, ED."""
    n = len(octets)
    fcs = sum(octets) & 0xFF
    if n == 3:
        return [SD1] + list(octets) + [fcs, ED]
    if n == 11:
        return [SD3] + list(octets) + [fcs, ED]
    return [SD2, n, n, SD2] + list(octets) + [fcs, ED]


def char_bits(o: int, parity_wrong=False) -> list[int]:
    d = [o >> i & 1 for i in range(8)]
    return [0] + d + [(sum(d) & 1) ^ parity_wrong, 1]


def expects_reply(octets) -> bool:
    return (octets[2] & 0x0F) not in (0, 4, 6)


class DpStation(Device):
    def __init__(self, rx: int, tx: int, de: int, tick_ns: float, baud: int, address: int,
                 respond, faults=(), tsdr_bits: int = 30, slot_bits: int = 200):
        self.rx, self.tx, self.de, self.tick = rx, tx, de, tick_ns
        self.tb = 1e9 / baud / tick_ns                 # a bit, ticks
        self.addr, self.respond, self.faults = address, respond, list(faults)
        self.tsdr, self.slot = tsdr_bits, slot_bits
        self.requests: list[list[int]] = []
        self.answers: list = []
        self.violations: list[str] = []
        self._prev: int | None = None
        self._line = 1
        self._low_end = 0                              # the line's last low, its end
        self._idle_from = 0                            # where the idle before the current low began
        self._ch: dict | None = None                   # a character being read
        self._chars: list[tuple[int, int, int]] = []   # the telegram's (start, end, octet)
        self._out: list[tuple[int, int]] = []          # the station's line levels (tick, level)
        self._answer_until = -1
        self._silent_end: int | None = None            # a request's end that got no answer
        self._served = 0
        self._de_on: int | None = None
        self._sent_end: int | None = None              # the last character's end, this time the driver is on
        self._level = 1                                # the station's drive: 1 let go

    def errors(self) -> list[str]:
        return [f"PROFIBUS: {v}" for v in self.violations[:10]]

    def at_end(self, t, bus):
        if not bus >> self.de & 1 or self._de_on is None or self._ch is not None:
            return []
        since = self._sent_end if self._sent_end is not None else self._de_on
        if t - since <= (2 if self._sent_end is not None else 35) * self.tb:
            return []
        return [f"PROFIBUS: t={t}: the driver still on, {(t - since) / self.tb:.1f} bits after "
                f"{'the last stop bit' if self._sent_end is not None else 'it went on, with nothing sent'}"]

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1
        prev, self._prev = self._prev, bus
        de, tx = bus >> self.de & 1, bus >> self.tx & 1
        if prev is not None:
            de0 = prev >> self.de & 1
            if de and not de0:
                self._de_on, self._sent_end = e, None
            if de0 and not de and self._de_on is not None:
                last_end = self._sent_end
                if self._ch is not None:
                    self._bad(f"t={e}: the driver off inside a character")
                elif last_end is None:
                    self._bad(f"t={e}: the driver on from t={self._de_on} with nothing sent")
                elif not last_end - 1 <= e <= last_end + self.tb:
                    self._bad(f"t={e}: the driver off {(e - last_end) / self.tb:.2f} bits after the "
                              f"last stop bit (0 to 1)")
        while self._out and self._out[0][0] <= t:
            self._level = self._out.pop(0)[1]
        answering = t <= self._answer_until
        if de and answering:
            self._bad(f"t={t}: the master's driver on while the station answers")
        master = tx if de else 1                       # the master's side of the line (tick e)
        line = master & (self._level if answering else 1)
        # the master's characters as the line carried them (RX, tick e), as a station reads them
        self._master_line(e, (bus >> self.rx & 1) if de else 1, de)
        if not line:
            if self._line:                             # a low after idle: the idle began at the last low's end
                self._idle_from = self._low_end
            self._low_end = t + 1
        self._line = line
        m = 1 << self.rx
        return (0, m) if line else (m, 0)

    # ---- the master's characters, read from the line while its driver is on
    def _master_line(self, e: int, lvl: int, de: int):
        c = self._ch
        if c is None:
            if not lvl and de:
                if self._chars and e - self._chars[-1][1] > self.tb + 1:
                    self._bad(f"t={e}: {(e - self._chars[-1][1]) / self.tb:.2f} bit times between "
                              f"characters (back to back)")
                if not self._chars:
                    self._begin(e)
                self._ch = {"s": e, "edges": [], "lvl": 0}
            elif self._chars and e - self._chars[-1][1] > 2 * self.tb:
                self._telegram()
            return
        if lvl != c["lvl"]:
            c["edges"].append(e)
            c["lvl"] = lvl
        if e >= c["s"] + 10.75 * self.tb:
            self._char_done(e)

    def _begin(self, e: int):
        quiet = (e - self._idle_from) / self.tb       # e is the start bit's low (read a tick late)
        if quiet < 33 - 0.05:
            self._bad(f"t={e}: a telegram after {quiet:.1f} idle bit times (TSYN 33)")
        if self._silent_end is not None:
            waited = (e - self._silent_end) / self.tb
            if waited < self.slot - 0.05:
                self._bad(f"t={e}: {waited:.1f} bit times after a request with no response "
                          f"(the slot time, {self.slot})")
            self._silent_end = None

    def _char_done(self, e: int):
        c, self._ch = self._ch, None
        s = c["s"]
        bits, lvl, edges = [], 0, list(c["edges"])
        for k in range(11):
            mid = s + (k + 0.5) * self.tb
            while edges and edges[0] <= mid:
                lvl ^= 1
                edges.pop(0)
            bits.append(lvl)
        for x in c["edges"]:
            o = (x - s) / self.tb
            if abs(o - round(o)) > 0.25:
                self._bad(f"t={x}: an edge {o:.2f} bits into a character (a quarter bit at most off)")
        if bits[0] or not bits[10] or sum(bits[1:10]) & 1:
            self._bad(f"t={s}: a character without start, stop or even parity")
        octet = sum(bits[1 + i] << i for i in range(8))
        self._chars.append((s, round(s + 11 * self.tb), octet))
        self._sent_end = self._chars[-1][1]

    def _telegram(self):
        chars, self._chars = self._chars, []
        os = [o for _, _, o in chars]
        end = chars[-1][1]
        sd = os[0]
        if sd == SD1:
            body, rest = os[1:4], os[4:]
        elif sd == SD3:
            body, rest = os[1:12], os[12:]
        elif sd == SD2 and len(os) >= 4 and os[1] == os[2] and os[3] == SD2:
            body, rest = os[4:4 + os[1]], os[4 + os[1]:]
        else:
            self._bad(f"t={chars[0][0]}: a telegram {[hex(x) for x in os[:6]]} with no known start")
            return
        if len(rest) != 2 or rest[0] != sum(body) & 0xFF or rest[1] != ED:
            self._bad(f"t={chars[0][0]}: FCS or ED wrong, or the length: {[hex(x) for x in os]}")
            return
        self.requests.append(body)
        if not expects_reply(body):
            return
        if (body[0] & 0x7F) != self.addr:
            self._silent_end = end                     # nobody there: the slot time, as for a silent one
            return
        ans = self.respond(body)
        fault = self.faults[self._served] if self._served < len(self.faults) else None
        self._served += 1
        if ans is None or fault == "silent":
            self._silent_end = end
            self.answers.append(None)
            return
        frame = [SC] if ans == "SC" else telegram(ans)
        if fault == "fcs" and ans != "SC":
            frame[-2] ^= 0x01
        self.answers.append(frame)
        t = end + self.tsdr * self.tb
        for i, o in enumerate(frame):
            for k, bit in enumerate(char_bits(o, fault == "parity" and i == len(frame) - 1)):
                self._out.append((round(t + k * self.tb), bit))
            t += 11 * self.tb
        self._out.append((round(t), 1))
        self._answer_until = round(t)
        if fault in ("fcs", "parity"):
            self._silent_end = None                    # it answered: no slot wait asked


def selftest() -> list[str]:
    """Drive the station from a scripted master at 1 us ticks and 9600 bit/s: an FDL status
    request answered SD1 and a Diagnosis read (SAP 60) answered SD2, clean; then 20 idle bit
    times before a telegram, a wrong FCS, 2 bit times between characters, a repetition 100 bit
    times after a request that got no response (slot 200), and the driver left on into the
    answer, are caught."""
    from .board import Board
    tick, baud = 1000.0, 9600
    tb = 1e9 / baud / tick

    def respond(o):
        if o[2] & 0x0F == 0x09:                        # FDL status
            return [o[1] & 0x7F, 5, 0x00]
        if o[0] & 0x80:                                # SAPs: Diagnosis
            return [o[1], o[0], 0x08, o[4], o[3], 0x08, 0x0C, 0x00, 0x05, 0x80, 0x22]
        return None

    status = [5, 2, 0x49]
    diag = [5 | 0x80, 2 | 0x80, 0x6D, 60, 62]

    class Master(Device):
        def __init__(self, plan):                      # plan: (start bit, telegram octets, gap bits, de_extra)
            n = int(max(s for s, *_ in plan) * tb + 4000 * tb)
            self.tx, self.de = bytearray([1]) * n, bytearray(n)
            for start, octs, gap, de_extra in plan:
                t = start * tb
                frame = telegram(octs)
                self.de[round(t - tb):round(t + (11 * len(frame) + gap * (len(frame) - 1)) * tb + de_extra * tb)] = \
                    b"\x01" * (round(t + (11 * len(frame) + gap * (len(frame) - 1)) * tb + de_extra * tb) - round(t - tb))
                for o in frame:
                    for k, bit in enumerate(char_bits(o)):
                        a = round(t + k * tb)
                        self.tx[a:round(t + (k + 1) * tb)] = bytes([bit]) * (round(t + (k + 1) * tb) - a)
                    t += (11 + gap) * tb
            self.n = n

        def step(self, t, bus):
            if t >= self.n:
                return 0, 0
            lo = (0 if self.tx[t] else 2) | (0 if self.de[t] else 4)
            hi = (2 if self.tx[t] else 0) | (4 if self.de[t] else 0)
            return lo, hi

    def run(plan, faults=()):
        st = DpStation(0, 1, 2, tick, baud, 5, respond, faults=faults, tsdr_bits=30, slot_bits=200)
        m = Master(plan)
        b = Board(st, m)
        for t in range(m.n):
            b(t, 0, 0)
        return st, b

    bad = []
    st, b = run([(40, status, 0, 0), (260, diag, 0, 0)])
    if b.errors() or st.requests != [status, diag] or len(st.answers) != 2:
        bad.append(f"clean: {b.errors()[:3]} {st.requests} {st.answers}")

    for name, plan, faults in (
            ("20 idle bit times before a telegram", [(40, status, 0, 0), (40 + 6 * 11 + 30 + 66 + 20, status, 0, 0)], ()),
            ("2 bit times between characters", [(40, diag, 2, 0)], ()),
            ("a repetition 100 bit times after no response", [(40, status, 0, 0), (40 + 66 + 100, status, 0, 0)],
             ("silent",)),
            ("the driver left on into the answer", [(40, status, 0, 40)], ())):
        if not run(plan, faults)[1].errors():
            bad.append(f"missed: {name}")
    # a wrong FCS: a raw frame
    st = DpStation(0, 1, 2, tick, baud, 5, respond, slot_bits=200)
    m = Master([(40, status, 0, 0)])
    frame = telegram(status)
    frame[-2] ^= 1
    t = 40 * tb
    for o in frame:
        for k, bit in enumerate(char_bits(o)):
            a, z = round(t + k * tb), round(t + (k + 1) * tb)
            m.tx[a:z] = bytes([bit]) * (z - a)
        t += 11 * tb
    b = Board(st, m)
    for t in range(m.n):
        b(t, 0, 0)
    if not b.errors():
        bad.append("missed: a wrong FCS")
    return bad
