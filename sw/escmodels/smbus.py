"""An SMBus target device (the chip is the host, the controller), written from the System
Management Bus (SMBus) Specification Version 3.2, 12 January 2022.

SCL and SDA are open drain; the device only pulls them low. It decodes every message from
START to STOP and acts on it by its command table, `cmds` {command: kind}, a kind one of
  "byte"   Write Byte / Read Byte (6.5.4, 6.5.5)
  "word"   Write Word / Read Word, the low byte first
  "block"  Block Write / Block Read (6.5.7): a count, then that many bytes
  "call"   Process Call (6.5.6): a word written, a word read back (here: the word + 1)
and without a command: Send Byte (a lone byte written, 6.5.2), Receive Byte (a read with no
command before it, 6.5.3: `status`), and Quick Command (the address alone, 6.5.1).
Packet Error Checking (6.4): a byte written past the protocol's last is the PEC, CRC-8 of
x^8 + x^2 + x + 1 over every byte from the first START, addresses included; the device
checks it, NACKs it when it is wrong (6.4.1, "encouraged") and then does not act on the
message. When it sends and the controller ACKs its last byte, it sends its PEC (6.4.1.3);
`bad_pec` makes the first PEC it sends wrong.

The device may hold SCL low after a byte's ACK bit: `stretch_us` every time, and `hold_ms`
once, after the byte numbered `hold_at` in the run (counted from 0 over every byte the
device ACKs or sends); past tTIMEOUT,MIN (25 ms) it gives up the message and lets go (4.2.2).

It checks the controller against Table 2's 100 kHz class: fSMB at most 100 kHz (10 us from
one SCL rise to the next in a message), tLOW >= 4.7 us, tHIGH 4.0 to 50 us, tSU:DAT >= 250 ns
for the controller's bits, tHD:STA >= 4.0 us, tSU:STA >= 4.7 us, tSU:STO >= 4.0 us, tBUF
>= 4.7 us, and tLOW:CEXT (Note 6): the controller's own SCL low time, its low phases less
the device's stretching, at most 10 ms from START or an ACK to the next ACK or STOP. And after
a timeout, the controller ends the message (a STOP) before it starts another.

`log` lists each message as (what, details); `writes` the (command, value) acted on;
`errors()` every violation.
"""

from __future__ import annotations


from .board import Device

NS = dict(tLOW=4700, tHIGH=4000, tHIGH_MAX=50000, tSU_DAT=250, tHD_STA=4000, tSU_STA=4700,
          tSU_STO=4000, tBUF=4700, period=10000, CEXT=10_000_000, TIMEOUT=25_000_000)


EPS = 1e-6                                # both edges of a time are seen a tick late alike: the
                                          # tick counts are exact, and get no allowance


def pec8(data, crc=0):
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x107) if crc & 0x80 else crc << 1
    return crc & 0xFF


class SmbusDevice(Device):
    def __init__(self, scl, sda, addr7, tick_ns, cmds=None, regs=None, status=0x5A,
                 stretch_us=0.0, hold_ms=0.0, hold_at=None, bad_pec=False, quick_read=False):
        self.scl, self.sda, self.addr7, self.tick = scl, sda, addr7, tick_ns
        self.cmds, self.regs, self.status = dict(cmds or {}), dict(regs or {}), status
        self.lim = {k: v / tick_ns for k, v in NS.items()}
        self.stretch = round(stretch_us * 1000 / tick_ns)
        self.hold = round(hold_ms * 1e6 / tick_ns)
        self.hold_at, self.bad_pec = hold_at, bad_pec
        self.quick_read = quick_read          # the read bit is a Quick Command: no data follows
        self.log: list[tuple] = []
        self.writes: list[tuple[int, int]] = []
        self.violations: list[str] = []
        self.timeouts = 0
        self._p = None                        # previous (scl, sda)
        self._rise = self._fall = self._start = self._stop = None
        self._sda_ch = None                   # the controller's last SDA change
        self._last_rise_in_msg = None
        self._msg = None                      # the message: bytes on the line, from START
        self._bit = 0                         # bits of the byte so far (0..8; 8 = the ACK slot)
        self._shift = 0
        self._out: list[int] | None = None    # the 8 bits the device sends, else None
        self._acks = False                    # the device drives the ACK slot
        self._sending_pec = False
        self._drive_low = False               # SDA
        self._scl_low_until = None            # stretching: SCL held until this tick
        self._stretched = 0                   # ticks of the device's own stretching in this byte
        self._cext = 0                        # the controller's low time in this byte
        self._nbytes = 0                      # bytes ACKed or sent in the run (hold_at)
        self._timed_out = False
        self._pec_sent_bad = False
        self._read = None                     # the bytes the device has to send
        self._need_stop = False               # a timeout: the controller owes a STOP

    def errors(self):
        out = [f"SMBus: {v}" for v in self.violations[:10]]
        if self._need_stop:
            out.append("SMBus: no STOP after the clock-low timeout")
        return out

    def at_end(self, t, bus):
        scl, sda = (bus >> self.scl) & 1, (bus >> self.sda) & 1
        if not scl and self._scl_low_until is None and self._fall is not None:
            low = t - self._fall - self._stretched
            if low > self.lim["CEXT"]:
                return [f"SMBus: t={t}: the controller has held SCL low {self._us(low) / 1000:.2f} ms (10)"]
        elif scl and self._msg is not None:
            high = t - max(self._start, self._rise or 0)
            if high > self.lim["tHIGH_MAX"] + 1:
                return [f"SMBus: t={t}: a message left open, SCL high {self._us(high):.0f} us (50 at most)"]
        elif scl and not sda and self._msg is None and not self._drive_low:
            return [f"SMBus: t={t}: SDA low with no message"]
        return []

    def _bad(self, t, m):
        if len(self.violations) < 100:
            self.violations.append(f"t={t}: {m}")

    def _us(self, ticks):
        return ticks * self.tick / 1000

    # ---------------------------------------------------------------- the line
    def step(self, t, bus):
        if t < 0:
            return 0, 0
        e = t - 1
        scl, sda = (bus >> self.scl) & 1, (bus >> self.sda) & 1
        if self._p is None:
            self._p = (scl, sda)
            return self._drive(t)
        ps, pd = self._p
        self._p = (scl, sda)
        if scl and ps and pd != sda:          # SDA changes while SCL is high: START or STOP
            (self._on_start if not sda else self._on_stop)(e)
        elif pd != sda and not self._drive_low and not (self._out and self._bit < 8):
            self._sda_ch = e                  # the controller's change
        if not ps and scl:
            self._on_rise(e, sda)
        elif ps and not scl:
            self._on_fall(e)
        return self._drive(t)

    def _drive(self, t):
        low = 0
        if self._drive_low:
            low |= 1 << self.sda
        if self._scl_low_until is not None:
            if t < self._scl_low_until:
                low |= 1 << self.scl
            else:
                self._scl_low_until = None
                if self._timed_out:           # let go after the timeout: reset
                    self._reset()
        return low, 0

    def _reset(self):
        self._msg, self._out, self._acks, self._drive_low = None, None, False, False
        self._read, self._sending_pec = None, False

    def _on_start(self, e):
        if self._timed_out:
            self._timed_out = False           # the controller took the bus up again
        if self._msg is None:
            if self._stop is not None and e - self._stop < self.lim["tBUF"] - EPS:
                self._bad(e, f"tBUF {self._us(e - self._stop):.2f} us (4.7)")
            self._msg = {"bytes": [], "reads": []}
            self._cext = 0
        else:                                 # a repeated START: its address comes next
            self._msg.setdefault("rs", len(self._msg["bytes"]))
            if self._rise is not None and e - self._rise < self.lim["tSU_STA"] - EPS:
                self._bad(e, f"tSU:STA {self._us(e - self._rise):.2f} us (4.7)")
        self._start, self._bit, self._shift = e, 0, 0
        self._out, self._acks, self._drive_low, self._read = None, False, False, None
        self._last_rise_in_msg = None
        self._addr_next = True

    def _on_stop(self, e):
        if self._rise is not None and e - self._rise < self.lim["tSU_STO"] - EPS:
            self._bad(e, f"tSU:STO {self._us(e - self._rise):.2f} us (4.0)")
        if self._msg is not None:
            if self._cext > self.lim["CEXT"]:
                self._bad(e, f"the controller held SCL low {self._us(self._cext) / 1000:.2f} ms before the STOP (10)")
            self._end(e)
        self._need_stop = False
        self._msg, self._stop = None, e
        self._out, self._acks, self._drive_low, self._read = None, False, False, None

    def _on_rise(self, e, sda):
        if self._fall is not None:
            low = e - self._fall
            if low < self.lim["tLOW"] - EPS:
                self._bad(e, f"tLOW {self._us(low):.2f} us (4.7)")
            if self._msg is not None:
                self._cext += max(0, low - self._stretched)
            self._stretched = 0
        if self._msg is not None and self._last_rise_in_msg is not None:
            if e - self._last_rise_in_msg < self.lim["period"] - EPS:
                self._bad(e, f"SCL at {1e6 / ((e - self._last_rise_in_msg) * self.tick):.0f} kHz (100 at most)")
        self._last_rise_in_msg = e
        controller_bit = not (self._out is not None and self._bit < 8) and not (self._acks and self._bit == 8)
        if controller_bit and self._sda_ch is not None and e - self._sda_ch < self.lim["tSU_DAT"] - EPS:
            self._bad(e, f"tSU:DAT {(e - self._sda_ch) * self.tick:.0f} ns (250)")
        self._rise = e
        if self._msg is None:
            return
        if self._bit < 8:
            self._shift = (self._shift << 1) | sda
        else:
            self._ack_bit = sda
            if self._cext > self.lim["CEXT"]:
                self._bad(e, f"the controller held SCL low {self._us(self._cext) / 1000:.2f} ms in a byte (10)")
            self._cext = 0
        self._bit += 1

    def _on_fall(self, e):
        if self._rise is not None and self._msg is not None and self._rise > self._start:
            high = e - self._rise                 # (the first fall after a START: tHD:STA)
            if high < self.lim["tHIGH"] - EPS:
                self._bad(e, f"tHIGH {self._us(high):.2f} us (4.0)")
            if high > self.lim["tHIGH_MAX"]:
                self._bad(e, f"tHIGH {self._us(high):.2f} us (50 at most)")
        if self._start is not None and (self._fall is None or self._fall < self._start):
            if e - self._start < self.lim["tHD_STA"] - EPS:
                self._bad(e, f"tHD:STA {self._us(e - self._start):.2f} us (4.0)")
        self._fall = e
        if self._msg is None or self._timed_out:
            return
        if self._bit == 8:                    # the byte is in: decide the ACK slot
            self._byte_in(e)
        elif self._bit == 9:                  # the ACK slot is over
            self._after_ack(e)
        if self._out is not None and self._bit < 8:
            self._drive_low = self._out[self._bit] == 0
        elif not (self._acks and self._bit == 8):
            self._drive_low = False

    def _byte_in(self, e):
        b = self._shift & 0xFF
        msg = self._msg
        if self._out is not None:             # a byte the device sent: the controller ACKs
            self._acks = False
            self._drive_low = False
            return
        if self._addr_next:
            self._addr_next = False
            if self._need_stop:
                self._bad(e, "a message after the clock-low timeout with no STOP first")
            msg["bytes"].append(b)
            if b >> 1 != self.addr7:
                self._msg = None              # another device's: not ours
                return
            self._acks, self._drive_low = True, True
            if b & 1 and not (self.quick_read and len(msg["bytes"]) == 1):
                self._plan_read()
            return
        msg["bytes"].append(b)
        ok = self._pec_ok_or_none(msg)
        self._acks = True
        self._drive_low = ok is not False     # a wrong PEC: NACK
        if ok is False:
            msg["pec_wrong"] = True

    def _after_ack(self, e):
        """The ACK slot is over (SCL fell after it): stretch, then send the next bit or byte."""
        self._bit, self._shift = 0, 0
        ack = self._ack_bit
        if self._acks or self._out is not None:
            if self.hold and self.hold_at == self._nbytes:
                self._scl_low_until = e + 1 + self.hold
                self._timed_out = self.hold >= self.lim["TIMEOUT"]
                self._need_stop = self._timed_out
                self._stretched += self.hold
                self.timeouts += self._timed_out
            elif self.stretch:
                self._scl_low_until = e + 1 + self.stretch
                self._stretched += self.stretch
            self._nbytes += 1
        sent = self._out is not None
        self._acks = False
        self._drive_low = False
        self._out = None
        if self._read is not None and (not sent or ack == 0):
            if self._read:
                b = self._read.pop(0)
                self._msg["reads"].append(b)
                self._out = [(b >> (7 - i)) & 1 for i in range(8)]
                self._drive_low = self._out[0] == 0
                self._bit = 0
            else:
                self._read = None

    def _plan_read(self):
        msg = self._msg
        w = msg["bytes"][1:-1]                # what was written before the repeated START
        if not w:                              # Receive Byte
            data = [self.status]
        else:
            cmd = w[0]
            kind = self.cmds.get(cmd)
            v = self.regs.get(cmd, 0)
            if kind == "byte":
                data = [v & 0xFF]
            elif kind == "word":
                data = [v & 0xFF, v >> 8 & 0xFF]
            elif kind == "block":
                data = [len(v)] + list(v)
            elif kind == "call":
                r = (w[1] | w[2] << 8) + 1 if len(w) >= 3 else 0
                data = [r & 0xFF, r >> 8 & 0xFF]
            else:
                data = []
        p = pec8(msg["bytes"] + data)
        if self.bad_pec and not self._pec_sent_bad:
            p ^= 0x01
            self._pec_sent_bad = True
        self._read = data + [p]

    def _proto_len(self, w):
        """How many bytes the write part has without a PEC, by its command (None: unknown)."""
        if len(w) == 0:
            return 0
        kind = self.cmds.get(w[0])
        if kind is None:
            return 1                          # Send Byte
        if kind == "byte":
            return 2
        if kind in ("word", "call"):
            return 3
        if kind == "block":
            return 2 + w[1] if len(w) > 1 else None
        return None

    def _pec_ok_or_none(self, msg):
        w = msg["bytes"][1:]
        n = self._proto_len(w[:-1] if len(w) > 1 else w)
        if n is not None and len(w) == n + 1 and n >= 1:
            return pec8(msg["bytes"][:-1]) == w[-1]
        return None

    def _end(self, e):
        msg = self._msg
        b = msg["bytes"]
        reads = msg["reads"]
        if not b:
            self.log.append(("empty",))       # a START and a STOP
            return
        if len(b) == 1 and not reads:
            self.log.append(("quick", b[0] & 1))
            return
        w = b[1:]
        if b[0] & 1:                          # S addr R: Receive Byte
            self.log.append(("receive", reads))
            return
        # the write part: up to the repeated START (where it was seen on the line)
        k = msg["rs"] - 1 if "rs" in msg else None
        wpart = w if k is None else w[:k]
        n = self._proto_len(wpart)
        pec = None
        if n is not None and len(wpart) == n + 1:
            pec = pec8(b[:1 + n]) == wpart[-1]
            wpart = wpart[:n]
        if msg.get("pec_wrong"):
            pec = False
        if k is not None:                     # a read: what the device sent (its PEC last, if asked)
            self.log.append(("read", wpart[0] if wpart else None, reads))
            return
        if pec is False:
            self.log.append(("refused", wpart))
            return
        kind = self.cmds.get(wpart[0]) if wpart else None
        if kind is not None and (n is None or len(wpart) < n):
            self.log.append(("short", wpart))  # cut short (a STOP before its last byte)
            return
        if kind is None:
            self.log.append(("send", wpart[0], pec))
            self.writes.append((None, wpart[0]))
            return
        if kind == "byte":
            v = wpart[1]
        elif kind == "word":
            v = wpart[1] | wpart[2] << 8
        elif kind == "block":
            v = bytes(wpart[2:])
        else:
            v = None
        if v is not None:
            self.regs[wpart[0]] = v
            self.writes.append((wpart[0], v))
        self.log.append(("write", wpart[0], v, pec))


def selftest() -> list[str]:
    """Drive the device from a scripted controller, open loop: Write Word with PEC, then Read
    Word with PEC, decode clean (the device acts on the write and its PEC is right). Caught: a
    low phase of 4 us, a high phase of 3 us, data set 100 ns before SCL rises, SCL at 125 kHz,
    a bus free time of 3 us, a wrong PEC (the device refuses the write and NACKs it)."""
    from .board import Board
    TICK = 40.0
    us = lambda x: round(x * 1000 / TICK)

    class Ctl(Device):
        def __init__(self, msgs, low=5.2, high=4.8, dat=0.4, buf=5.0):
            self.plan = [(1, 1)] * us(10)                 # (scl, sda) a tick
            for i, msg in enumerate(msgs):
                if i:
                    self.plan += [(1, 1)] * us(buf)
                self.plan += [(1, 0)] * us(4.4)              # START
                for j, (bits, restart) in enumerate(msg):
                    if restart:                              # a repeated START
                        self.plan += [(0, 0)] * us(dat) + [(0, 1)] * us(low - dat) + [(1, 1)] * us(4.8)
                        self.plan += [(1, 0)] * us(4.4)
                    for b in bits:
                        prev = self.plan[-1][1]
                        self.plan += [(0, prev)] * us(dat) + [(0, b)] * us(low - dat) + [(1, b)] * us(high)
                self.plan += [(0, 0)] * us(dat) + [(0, 0)] * us(low - dat) + [(1, 0)] * us(4.4)
                self.plan += [(1, 1)]                        # STOP (the bus free time follows)
            self.plan += [(1, 1)] * us(10)

        def step(self, t, bus):
            scl, sda = self.plan[t] if t < len(self.plan) else (1, 1)
            return (0 if scl else 1) | (0 if sda else 2), 0

    def byte(b, ack_release=True):
        return [(b >> (7 - i)) & 1 for i in range(8)] + [1]

    def run(pec_fix=0, **kw):
        a = 0x0B
        w = [a << 1, 0x02, 0x34, 0x12]
        p = pec8(w) ^ pec_fix
        wr = [(sum((byte(x) for x in w + [p]), []), False)]
        rd_bits = byte(a << 1) + byte(0x02)
        rd = [(rd_bits, False), (byte(a << 1 | 1), True),
              ([1] * 8 + [0] + [1] * 8 + [0] + [1] * 8 + [1], False)]   # 2 bytes ACKed, the PEC NACKed
        dev = SmbusDevice(0, 1, a, TICK, {0x02: "word"}, {0x02: 0})
        ctl = Ctl([wr, rd], **kw)
        b = Board(dev, ctl)
        for t in range(len(ctl.plan) + 100):
            b(t, 0, 0)
        return dev

    bad = []
    d = run()
    want = [("write", 0x02, 0x1234, True), ("read", 0x02, [0x34, 0x12, pec8([0x16, 0x02, 0x17, 0x34, 0x12])])]
    if d.violations or d.writes != [(0x02, 0x1234)] or d.log != want:
        bad.append(f"clean: {d.violations[:3]} {d.writes} {d.log}")
    for name, kw in (("tLOW 4 us", {"low": 4.0}), ("tHIGH 3 us", {"high": 3.0}),
                     ("data 100 ns before the rise", {"dat": 5.1}), ("125 kHz", {"low": 4.7, "high": 3.3}),
                     ("tBUF 3 us", {"buf": 3.0})):
        if not run(**kw).violations:
            bad.append(f"missed: {name}")
    d = run(pec_fix=1)
    if d.writes or d.log[0] != ("refused", [0x02, 0x34, 0x12]):
        bad.append(f"missed: a wrong PEC ({d.writes} {d.log[:1]})")
    return bad
