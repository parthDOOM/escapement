"""HDMI-CEC device on a one-wire open-drain bus, for checking firmware as follower and
as initiator.

Written from the HDMI Specification 1.3 (22 June 2006), Supplement 1, Consumer
Electronics Control. (The CEC 1.4 text, HDMI 1.4b's Supplement 1, is given to adopters or
on an emailed request; HDMI 2.1b, the current specification, is for adopters and relies
on 1.4b. Neither was read.)

- 5.2.1: start bit low 3.7 ms (3.5 to 3.9), total 4.5 ms (4.3 to 4.7).
- 5.2.2: data bit 2.4 ms, the next starting 2.05 to 2.75 ms after; a 1 rises 0.4 to 0.8
  ms after its fall, a 0 1.3 to 1.7 ms; safe sample 0.85 to 1.25 ms (the model samples at
  1.05). A follower acknowledging holds the line low until 1.5 ms (1.3 to 1.7).
- 6: a block is 8 data bits MSB first, EOM and ACK. The initiator sends ACK as a 1; a
  follower that accepts a frame addressed to it pulls the line low (a 0); for broadcast
  (destination 15) a follower that rejects it pulls low. The low of a frame's last ACK is
  measured like any other bit's, after the frame has ended.
- 7.1: a frame not acknowledged, a broadcast refused, or a low seen by the initiator while
  it sends a 1 outside the ACK bit is retransmitted, up to 5 times. The model reports an
  initiator that sends the same frame more than 5 times after a failure.
- 7.4: a period between falling edges shorter than 2.05 ms (start bit excepted) is a line
  error; followers notify it with a low of 1.4 to 1.6 nominal bit periods (3.36 to 3.84
  ms), and the initiator stops. The model, as a follower, notifies one (3.6 ms) unless
  `notify_errors` is off, and takes a low of 3.36 to 3.84 ms as a notification, not a bad
  bit.
- 9: arbitration runs from the start bit to the end of the initiator address; an
  initiator that sends a 1 there and samples a 0 has lost: it stops and becomes a
  follower (every device here receives every frame). A 0 sampled for a 1 later is an
  error (7.1).
- 9.1, Table 4: before a frame the line is inactive for a signal free time counted from
  the start of the previous frame's final bit: at least 7 (and under 10) bit periods for
  the present initiator's next frame, at least 5 (under 7) for a new initiator, at least
  3 (under 5) after an unsuccessful attempt. The model checks every frame's lower bound,
  and a retransmission's upper bound too (a retry is pending by definition; for the
  others it cannot tell when the frame became pending). After an error notification it
  counts from the notification's end, where the line becomes inactive (the table counts
  from a final bit, which such a frame does not end with).
"""

from __future__ import annotations

from .board import Device


class CecDevice(Device):
    """A CEC device with logical address `la` on `pin`. It records every frame it sees
    in `frames` (list of dicts: start tick, bytes, eoms, acks = the ACK bit level per
    block) and acknowledges frames to `la`. It transmits the frames in `send`, each
    (earliest tick, bytes), after the signal free time, with retries; the outcome of
    each is appended to `results` ("ack", "nack", "lost", "error"). Timing violations by
    any initiator are recorded."""

    def __init__(self, pin: int, la: int, tick_ns: float = 40.0, send=(), retries: int = 4,
                 ack: bool = True, force_start: int | None = None, notify_errors: bool = True):
        self.pin, self.la, self.ack = pin, la, ack
        self.force_start = force_start    # first frame: start at this tick, whatever the bus
        self.notify_errors = notify_errors
        self.tick = tick_ns
        self.send = list(send)
        self.retries = retries
        self.frames: list[dict] = []
        self.results: list[tuple[str, int]] = []
        self.violations: list[str] = []
        self.notifications: list[int] = []   # ticks of error notifications seen
        u = lambda us: round(us * 1000 / tick_ns)     # noqa: E731
        self.u = u
        self.prev = 1
        self.free_since = 0
        # receiver
        self.fall = None          # tick of the last falling edge
        self.rx = None            # frame being received: dict, or None
        self.bit = 0              # bit index within the block (0-9)
        self.byte = 0
        self.ack_until = -1       # this device drives the line low until then
        self.err_from = None      # an error notification: the low began here
        self.tail = None          # the frame's last ACK, sampled low: its low began here
        self.last = None          # the previous frame: initiator, first byte, ok, final fall
        self.repeats = 0          # retransmissions of the same frame so far
        # transmitter
        self.tx = None            # (bytes, tries)
        self.tx_bits: list[int] = []
        self.tx_start = None
        self.tx_k = 0
        self.need_free = 5
        self.own_ok = False       # the previous frame on the bus was ours, and succeeded

    # ------------------------------------------------------------------ helpers
    def _bits_of(self, data):
        bits = []
        for i, b in enumerate(data):
            bits += [(b >> (7 - k)) & 1 for k in range(8)] + [int(i == len(data) - 1), 1]
        return bits

    def step(self, t, bus):
        lvl = (bus >> self.pin) & 1
        low = 0
        # ---------------- receive / measure (every device, initiator included)
        if self.prev == 1 and lvl == 0:
            self._falling(t)
        elif self.prev == 0 and lvl == 1:
            self._rising(t)
        if self.rx is not None and self.fall is not None and t == self.fall + self.u(1050):
            self._sample(t, lvl)
        limit = self.u(4700) if self.rx is not None and self.rx["in_start"] else self.u(2750)
        if self.rx is not None and self.fall is not None and lvl == 1 and t - self.fall > limit + 2:
            self._end_rx()            # (an initiator stops after a refused block)
        if lvl == 0:
            self.free_since = None
        elif self.free_since is None:
            self.free_since = t
        # ---------------- transmit
        if self.tx is None and self.send and self.send[0][0] <= t:
            self.tx = (self.send.pop(0)[1], 0)
            self.need_free = 7 if self.own_ok else 5
        forced = self.force_start is not None and t + 1 == self.force_start
        if self.tx is not None and self.tx_start is None and (forced or (
                self.force_start is None and self.free_since is not None and self.rx is None
                and t - self.free_since >= self.need_free * self.u(2400))):
            self.force_start = None
            self.tx_start = t + 1
            self.tx_bits = self._bits_of(self.tx[0])
            self.tx_k = -1                               # the start bit
        if self.tx_start is not None:
            low = self._tx_level(t, lvl)
        if t < self.ack_until:
            low = 1
        self.prev = lvl
        return (low << self.pin), 0

    # ------------------------------------------------------------------ transmitter
    def _tx_level(self, t, lvl):
        u = self.u
        s = self.tx_start
        if t < s:
            return 0
        if self.tx_k == -1:
            if t < s + u(3700):
                return 1
            if t < s + u(4500):
                return 0
            self.tx_start, self.tx_k = s + u(4500), 0
            s = self.tx_start
        k = self.tx_k
        if k >= len(self.tx_bits):
            return 0
        b = self.tx_bits[k]
        dt = t - s
        if dt == u(1050):                                  # sample our own bit
            ackbit = k % 10 == 9
            if ackbit:
                acked = lvl == 0
                bcast = (self.tx[0][0] & 0xF) == 0xF
                if (not acked) if not bcast else acked:
                    self._tx_done(t, "nack")
                    return 0
                if k == len(self.tx_bits) - 1:
                    self._tx_done(t, "ack")
                    return 0
            elif b == 1 and lvl == 0:                      # arbitration ends with the
                self._tx_done(t, "lost" if k < 4 else "error")   # initiator address
                return 0
        if dt >= u(2400):
            self.tx_k += 1
            self.tx_start = s + u(2400)
            return self._tx_level(t, lvl)
        return int(dt < (u(600) if b else u(1500)))

    def _tx_done(self, t, how):
        data, tries = self.tx
        self.tx_start = None
        if how == "ack" or tries >= self.retries:
            self.results.append((how, t))
            self.tx = None
        else:
            self.tx = (data, tries + 1)
            self.need_free = 5 if how == "lost" else 3

    # ------------------------------------------------------------------ receiver
    def _falling(self, t):
        if self.err_from is not None:
            return                                         # inside a notification
        if self.rx is not None and self.fall is not None:
            period = (t - self.fall) * self.tick / 1000     # us
            if self.bit == 0 and not self.rx["bytes"] and self.rx.get("in_start"):
                if not 4300 <= period <= 4700:
                    self.violations.append(f"t={t}: start bit {period:.0f} us")
                self.rx["in_start"] = False
            elif period < 2050:                            # 7.4: a line error
                self.violations.append(f"t={t}: bit period {period:.0f} us")
                self.rx["failed"] = True
                self._end_rx()
                if self.last is not None:
                    self.last["errored"] = True
                self.err_from = t
                if self.notify_errors and self.tx_start is None:
                    self.ack_until = t + self.u(3600)
                return
            elif period > 2750:
                self.violations.append(f"t={t}: bit period {period:.0f} us")
        self.fall = t
        if self.rx is None:
            self.rx = {"start": t, "bytes": [], "eoms": [], "acks": [], "in_start": True,
                       "hdr": None, "failed": False}
            self.bit = 0
            self.byte = 0
            return
        # an ACK bit of a frame to us: pull low until 1.5 ms
        if self.bit == 9 and self.ack:
            hdr = self.rx["hdr"]
            if hdr is not None and (hdr & 0xF) == self.la and (hdr & 0xF) != 0xF and (hdr >> 4) != self.la:
                self.ack_until = t + self.u(1500)

    def _rising(self, t):
        if self.err_from is not None:
            low = (t - self.err_from) * self.tick / 1000
            if low < 3360 and not self.notify_errors:
                self.violations.append(f"t={t}: a line error no follower notified (7.4)")
            elif not 3360 <= low <= 3840:
                self.violations.append(f"t={t}: error notification low {low:.0f} us")
            else:
                self.notifications.append(self.err_from)
            if self.last is not None and self.last.get("errored"):
                self.last["final"] = t       # the free time counts from the line's release
            self.err_from = None
            return
        if self.tail is not None:                          # the frame's last ACK ends
            low = (t - self.tail) * self.tick / 1000
            if 3360 <= low <= 3840:                        # a notification
                self.notifications.append(self.tail)
                if self.last is not None:
                    self.last["final"] = t
            elif not 1300 <= low <= 1700:
                self.violations.append(f"t={t}: the last ACK low {low:.0f} us (5.2.2: 1300 to 1700)")
            self.tail = None
            return
        if self.fall is None or self.rx is None:
            return
        low = (t - self.fall) * self.tick / 1000
        if self.rx.get("in_start"):
            if not 3500 <= low <= 3900:
                self.violations.append(f"t={t}: start bit low {low:.0f} us")
        elif 3360 <= low <= 3840:                          # another follower's notification
            self.notifications.append(self.fall)
            self.rx["failed"] = True
            self._end_rx()
            if self.last is not None:
                self.last["final"] = t       # the free time counts from the line's release
        elif t > self.ack_until:
            if not (400 <= low <= 800 or 1300 <= low <= 1700):
                self.violations.append(f"t={t}: bit low {low:.0f} us")

    def _sample(self, t, lvl):
        if self.rx.get("in_start"):
            return
        if self.bit < 8:
            self.byte = (self.byte << 1) | lvl
        elif self.bit == 8:
            self.rx["eoms"].append(lvl)
            self.rx["bytes"].append(self.byte)
            if len(self.rx["bytes"]) == 1:
                self.rx["hdr"] = self.byte
                self._free_time(t)
        else:
            self.rx["acks"].append(lvl)
        self.bit += 1
        if self.bit == 10:
            self.bit, self.byte = 0, 0
            if self.rx["eoms"][-1]:
                self.tail = self.fall if lvl == 0 else None
                self._end_rx()

    def _free_time(self, t):
        """Table 4, at the header: the signal free time before this frame."""
        f, prev = self.rx, self.last
        init = f["hdr"] >> 4
        if prev is None:
            return
        free = (f["start"] - prev["final"]) * self.tick / 2400e3     # bit periods
        same = prev["init"] == init
        retry = same and not prev["ok"] and prev["first"] == f["hdr"]
        self.repeats = self.repeats + 1 if retry else 0
        if self.repeats > 5:
            self.violations.append(f"t={t}: initiator {init} sent the same frame more than 5 "
                                   "times after a failure (7.1)")
        if retry:
            lo, hi, what = 3, 5, "after an unsuccessful attempt"
        elif same:
            lo, hi, what = 7, None, "for the present initiator's next frame"
        else:
            lo, hi, what = 5, None, "for a new initiator"
        if free < lo or (hi is not None and free >= hi):
            self.violations.append(f"t={t}: signal free time {free:.2f} bit periods {what} "
                                   f"(Table 4: at least {lo}{'' if hi is None else f', under {hi}'})")

    def _end_rx(self):
        if self.rx is not None and self.rx["bytes"]:
            f = self.rx
            self.frames.append({"start": f["start"], "bytes": f["bytes"], "eoms": f["eoms"], "acks": f["acks"]})
            bcast = (f["hdr"] & 0xF) == 0xF
            ok = (not f["failed"] and bool(f["eoms"]) and f["eoms"][-1] == 1
                  and len(f["acks"]) == len(f["bytes"])
                  and all(a == (1 if bcast else 0) for a in f["acks"]))
            self.last = {"init": f["hdr"] >> 4, "first": f["hdr"], "ok": ok, "final": self.fall}
            self.own_ok = ok and (f["hdr"] >> 4) == self.la
        self.rx = None
        self.fall = None

    def at_end(self, t, bus):
        since = next((x for x in (self.err_from, self.tail, self.fall) if x is not None), None)
        if (bus >> self.pin) & 1 or since is None or (t - since) * self.tick / 1000 <= 3900:
            return []
        return [f"cec la {self.la}: t={t}: the line held low {(t - since) * self.tick / 1000:.0f} us "
                "(3900 at most, a start bit)"]

    def errors(self):
        return [f"cec la {self.la}: {v}" for v in self.violations[:5]]
