"""An IO-Link Master port seen through the Device's transceiver (the chip is the Device),
written from IO-Link Community, *IO-Link Interface and System Specification* V1.1.4 (June
2024): 5.3.3.1 and Figure 21 (the UART frame: start, D0 to D7, even parity, stop), Table 9
(COM1 4,8, COM2 38,4, COM3 230,4 kbit/s; the eye diagram of Figure 23: the level of bit n
right from (n - r) to (n - s) bit times after the start edge, r 0,65, s 0,22), Table 10
(the wake-up pulse TWU 75 to 85 us; TREN at most 500 us), 7.3.2.2 (the Master tries COM3,
COM2, COM1 and waits TDMT, 27 to 37 bit times, between attempts), A.1 (MC, CKT, CKS and the
checksum: seed 52h, the XOR of all octets with the checksum bits 0, compressed by equations
A.1), A.2 (TYPE_0, TYPE_2_1) and A.3 (t2 at most 3 bit times between the Device's frames,
tA 1 to 10 bit times from the Master's last stop bit to the Device's first start bit).

Pins: RX to the Device (the C/Q line through the transceiver: idle high, a start bit low;
low during the wake-up pulse); TX and EN from it (its data, and its driver enable). With
`echo`, RX also shows what the Device sends while EN is high, as a transceiver's receiver
does.

The script is a list of steps: ("wurq",) a wake-up pulse of 80 us; ("gap", ns) a pause;
("msg", com, octets) a Master message at COM1, 2 or 3, its frames back to back (t1 = 0),
then a window of 52 bit times for the answer (tA 10 at most and 3 frames with t2 3). Use
`message()` for the octets.

It checks the Device's side:
  * nothing sent outside an answer window, and the driver never on while the Master sends;
  * every frame a start bit, D0 to D7, even parity and a stop bit, at the Device's rate, each
    edge within -0,22 to +0,35 bit times of its place from the start edge (the eye of
    Figure 23);
  * tA 1 to 10 bit times; t2 3 bit times at most;
  * the CKS checksum right;
  * the driver off from 0,22 bit times before the answer's last stop bit ends (its level
    must hold that long) to a bit time after it, after an answer of one octet too, and never
    on outside an answer window, without a frame or for good after the last one.
`answers` holds, for each message, the octets of the Device's answer (None: no answer);
`errors()` lists every violation. Which answer each message should get is the cases' to say.
"""

from __future__ import annotations

import bisect

from .board import Device

RATE = {1: 4800, 2: 38400, 3: 230400}


def ck6(x: int) -> int:
    """Equations A.1: an XOR octet compressed to 6 bits."""
    b = [x >> i & 1 for i in range(8)]
    return ((b[7] ^ b[5] ^ b[3] ^ b[1]) << 5 | (b[6] ^ b[4] ^ b[2] ^ b[0]) << 4
            | (b[7] ^ b[6]) << 3 | (b[5] ^ b[4]) << 2 | (b[3] ^ b[2]) << 1 | (b[1] ^ b[0]))


def message(mc: int, typ: int, od=()) -> list[int]:
    """A Master message: MC, CKT (the M-sequence type and the checksum), then any octets."""
    x = 0x52 ^ mc ^ (typ << 6)
    for o in od:
        x ^= o
    return [mc, typ << 6 | ck6(x)] + list(od)


def answer_ok(octets) -> bool:
    x = 0x52
    for o in octets[:-1]:
        x ^= o
    x ^= octets[-1] & 0xC0
    return ck6(x) == octets[-1] & 0x3F


def frame_bits(o: int) -> list[int]:
    d = [o >> i & 1 for i in range(8)]
    return [0] + d + [sum(d) & 1, 1]


class IolMaster(Device):
    def __init__(self, rx: int, tx: int, en: int, tick_ns: float, com: int, script, echo=True):
        self.rx, self.tx, self.en, self.tick, self.com, self.echo = rx, tx, en, tick_ns, com, echo
        self.td = 1e9 / RATE[com] / tick_ns            # the Device's bit, ticks
        self.violations: list[str] = []
        self.answers: list[list[int] | None] = []
        self._chg: list[tuple[int, int]] = [(0, 1)]   # the Master's RX level changes
        self.msgs: list[dict] = []
        t = 2000.0                                     # ticks
        for step in script:
            if step[0] == "wurq":
                self._chg += [(round(t), 0), (round(t + 80000 / tick_ns), 1)]
                t += 80000 / tick_ns
            elif step[0] == "gap":
                t += step[1] / tick_ns
            else:
                _, com_m, octets = step
                tb = 1e9 / RATE[com_m] / tick_ns
                start = t
                for o in octets:
                    lvl = 1
                    for k, bit in enumerate(frame_bits(o)):
                        if bit != lvl:
                            self._chg.append((round(t + k * tb), bit))
                            lvl = bit
                    t += 11 * tb
                self.msgs.append({"start": round(start), "end": t, "tb": tb, "com": com_m,
                                  "until": t + 52 * tb, "frames": []})
                self.answers.append(None)
                t += 52 * tb
        self.length = round(t) + 100
        self._ticks = [c for c, _ in self._chg]
        self._prev: int | None = None
        self._f: dict | None = None                    # a Device frame being received
        self._en_on: int | None = None

    def errors(self) -> list[str]:
        return [f"IO-Link: {v}" for v in self.violations[:10]]

    def _bad(self, m: str):
        if len(self.violations) < 100:
            self.violations.append(m)

    def _level(self, t: int) -> int:
        i = bisect.bisect_right(self._ticks, t) - 1
        return self._chg[i][1] if i >= 0 else 1

    def _msg_at(self, e: int):
        """The message whose answer window holds tick e, or None; and whether the Master is
        sending then."""
        for i, m in enumerate(self.msgs):
            if m["start"] <= e < m["end"]:
                return i, True
            if m["end"] <= e < m["until"]:
                return i, False
        return None, False

    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1
        prev, self._prev = self._prev, bus
        tx, en = bus >> self.tx & 1, bus >> self.en & 1
        f = self._f
        if f is not None and e >= f["s"] + 10.7 * self.td:
            self._frame_done()                         # first: the next start bit may be this tick's
            # (an edge after 10.7 bit times is the next frame's start bit, checked by t2)
        if prev is not None:
            tx0, en0 = prev >> self.tx & 1, prev >> self.en & 1
            if en and not en0:
                self._en_on = e
                i, sending = self._msg_at(e)
                if i is None:
                    self._bad(f"t={e}: the driver on outside an answer window")
                elif sending:
                    self._bad(f"t={e}: the driver on while the Master sends")
            if en0 and not en:
                self._driver_off(e)
            # the Device's frames as the line carried them: RX when the transceiver echoes
            # the line (a bit wrong on the wire reaches the Master too), else TX
            src, src0 = ((bus >> self.rx & 1), (prev >> self.rx & 1)) if self.echo else (tx, tx0)
            if src != src0 and en:
                self._edge(e, src)
        if en:
            i, sending = self._msg_at(e)
            if sending:
                self._bad(f"t={e}: the driver on while the Master sends")
        lvl = self._level(t)
        if self.echo and en and not tx:
            lvl = 0
        m = 1 << self.rx
        return (0, m) if lvl else (m, 0)

    def _edge(self, e: int, level: int):
        f = self._f
        if f is None:
            if level == 0:                             # a start bit
                self._f = {"s": e, "edges": []}
            return
        f["edges"].append((e, level))

    def _frame_done(self):
        f, self._f = self._f, None
        s, td = f["s"], self.td
        bits, lvl = [], 0
        edges = list(f["edges"])
        for k in range(11):
            mid = s + (k + 0.5) * td
            while edges and edges[0][0] <= mid:
                lvl = edges.pop(0)[1]
            bits.append(lvl)
        for e, _ in f["edges"]:
            o = (e - s) / td
            k = round(o)
            if not (k - 0.22 <= o <= k + 0.35) or not 1 <= k <= 10:
                self._bad(f"t={e}: an edge {o:.2f} bit times into a frame (the eye: n - 0.22 to n + 0.35)")
        if bits[0] != 0 or bits[10] != 1 or sum(bits[1:10]) & 1:
            self._bad(f"t={s}: a frame without start, stop or even parity: {bits}")
        octet = sum(bits[1 + i] << i for i in range(8))
        i, sending = self._msg_at(s)
        if i is None or sending:
            self._bad(f"t={s}: a frame {octet:02X}h outside an answer window")
            return
        m = self.msgs[i]
        fr = m["frames"]
        if not fr:
            ta = (s - m["end"]) / m["tb"]
            if not 1 <= ta <= 10:
                self._bad(f"t={s}: tA {ta:.2f} bit times (1 to 10)")
        else:
            t2 = (s - (fr[-1][0] + 11 * self.td)) / self.td
            if not -0.22 <= t2 <= 3:
                self._bad(f"t={s}: t2 {t2:.2f} bit times (0 to 3; the eye allows a start 0.22 early)")
        fr.append((s, octet))
        self.answers[i] = [o for _, o in fr]

    def _driver_off(self, e: int):
        i, _ = self._msg_at(self._en_on if self._en_on is not None else e)
        if i is None:
            return
        last_end = self._last_end(i)
        if last_end is None:
            if self._en_on is not None:
                self._bad(f"t={e}: the driver on from t={self._en_on} with nothing sent")
            return
        if not last_end - 0.22 * self.td <= e <= last_end + self.td:
            self._bad(f"t={e}: the driver off {(e - last_end) / self.td:.2f} bit times after the "
                      f"last stop bit's end (-0.22, the eye's s, to 1)")

    def _last_end(self, i: int):
        """Where the last stop bit of answer `i` ends, so far (None: no frame yet)."""
        if self._f is not None:                        # the last frame still being read
            return self._f["s"] + 11 * self.td
        fr = self.msgs[i]["frames"]
        return fr[-1][0] + 11 * self.td if fr else None

    def at_end(self, t, bus):
        if not bus >> self.en & 1 or self._en_on is None:
            return []
        i, _ = self._msg_at(self._en_on)
        end = None if i is None else self._last_end(i)
        # the next frame of an answer may start 3 bit times after the last one's end
        if end is not None and t - end <= 4 * self.td or end is None and t - self._en_on <= 12 * self.td:
            return []
        return [f"IO-Link: t={t}: the driver still on, {(t - (end or self._en_on)) / self.td:.1f} bit times "
                f"after {'the last stop bit' if end is not None else 'it went on, with nothing sent'}"]

    def finish(self):
        """Check the answers' checksums (call after the run)."""
        for i, a in enumerate(self.answers):
            if a is not None and not answer_ok(a):
                self._bad(f"answer {i} {[hex(x) for x in a]}: CKS checksum wrong")


def selftest() -> list[str]:
    """Drive the Master from a scripted Device at 40 ns ticks: a COM2 Device that answers a
    read with OD and CKS 4 bit times after the message, clean; then an answer at tA 11, one 5%
    slow (its last edges outside the eye), one with t2 of 5 bit times, one with a wrong
    checksum, and one sent while the Master sends, are caught."""
    from .board import Board
    tick = 40.0
    td = 1e9 / 38400 / tick

    class Dev(Device):
        def __init__(self, master, ta=4.0, slow=1.0, t2=0.0, bad_ck=False, early=False):
            self.lv = {}
            for m in master.msgs:
                if m["com"] != 2:
                    continue
                od = 0x17
                x = 0x52 ^ od ^ 0x40
                ans = [od, 0x40 | (ck6(x) ^ (1 if bad_ck else 0))]
                t = m["start"] + td if early else m["end"] + ta * td
                for o in ans:
                    self.lv[round(t - td / 2)] = ("en", 1)
                    for k, bit in enumerate(frame_bits(o)):
                        self.lv[round(t + k * td * slow)] = ("tx", bit)
                    t += 11 * td * slow + t2 * td
                self.lv[round(t - t2 * td)] = ("en", 0)
            self.tx, self.en = 1, 0

        def step(self, t, bus):
            if t in self.lv:
                k, v = self.lv[t]
                setattr(self, k, v)
            hi = (2 if self.tx else 0) | (4 if self.en else 0)
            return (~hi & 6), hi

    script = [("wurq",), ("gap", 600e3), ("msg", 3, message(0xA2, 0)), ("gap", 1000e3),
              ("msg", 2, message(0xA2, 0))]

    def run(**kw):
        m = IolMaster(0, 1, 2, tick, 2, script)
        d = Dev(m, **kw)
        b = Board(m, d)
        for t in range(m.length):
            b(t, 0, 0)
        m.finish()
        return m, b

    bad = []
    m, b = run()
    if b.errors() or m.answers != [None, [0x17, 0x40 | ck6(0x52 ^ 0x17 ^ 0x40)]]:
        bad.append(f"clean: {b.errors()[:3]} {m.answers}")
    for name, kw in (("tA 11", {"ta": 11.0}), ("a Device 5% slow", {"slow": 1.05}),
                     ("t2 of 5 bit times", {"t2": 5.0}), ("a wrong checksum", {"bad_ck": True}),
                     ("an answer while the Master sends", {"early": True})):
        if not run(**kw)[1].errors():
            bad.append(f"missed: {name}")
    return bad
