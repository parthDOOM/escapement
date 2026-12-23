"""Held-out round 2, pool 7: HDLC framing (flags, bit stuffing, CRC-16/X.25), sender and
receiver. The cases the program is judged by (heldout/round2/README.md). The sender's cases
feed it frames and read the line with the tap model (sw/escmodels/hdlc.py); the receiver's
drive its line with the source model and check what it passes to the host, frame by frame; the
loopback wires the sender to the receiver.

The program's parameters are the sheet's: CTX_TX, CTX_RX, CLK_KHZ, BAUD, PIN_TXC, PIN_TXD,
PIN_RXC, PIN_RXD, RX_BAUD, TAPE, TABLE.
"""

from escmodels import Board, HostFeed
from escmodels.board import Device
from escmodels.hdlc import HdlcSource, HdlcTap

PROGRAM = "hdlc.asm"
TAPE = 0xD0

# Payloads that stuff: runs of five and more 1s, flag and escape values inside, a 1 run
# across a byte boundary
F1 = bytes([0xFF, 0x03, 0xC0, 0x21, 0x7E, 0x7D, 0x00])
F2 = bytes([0x1F, 0xF8, 0x3E, 0x7C, 0xFE])
F3 = bytes(range(0x40, 0x60))


def words(*frames):
    """The sender's host words: each byte, bit 8 on a frame's last."""
    out = []
    for f in frames:
        out += [b for b in f[:-1]] + [0x100 | f[-1]]
    return out


def rx_frames(ws):
    """The receiver's host words as frames: (kind, the bytes for kinds 1 and 2, else None)."""
    out, cur = [], []
    for w in ws:
        if w >> 24:
            k = w >> 24
            if (w & 0xFFFF) != len(cur):
                out.append(("count", w & 0xFFFF, len(cur)))
            out.append((k, bytes(cur) if k in (1, 2) else None))
            cur = []
        else:
            cur.append(w & 0xFF)
    return out


def with_fcs(p, wrong=False):
    from escmodels.hdlc import fcs16
    f = fcs16(p) ^ 0xFFFF ^ (1 if wrong else 0)
    return p + bytes([f & 0xFF, f >> 8])


class Wire(Device):
    """The sender's clock and data wired to the receiver's pins, a tick later."""

    def __init__(self, pairs):
        self.pairs = pairs

    def step(self, t, bus):
        lo = hi = 0
        for a, b in self.pairs:
            if (bus >> a) & 1:
                hi |= 1 << b
            else:
                lo |= 1 << b
        return lo, hi


def _tx(clk_khz, baud, frames, host=None, want=None, aborts=0, sent=None, pins=(0, 1), ctx=0):
    def factory():
        tap = HdlcTap(pins[0], pins[1], 1e6 / clk_khz, baud)
        h = host() if host else HostFeed({ctx: words(*frames)}, gap=100)

        def check(board, hh):
            errs = []
            w = list(want if want is not None else frames)
            if tap.frames != w:
                errs.append(f"frames on the line {[f.hex() for f in tap.frames]}, want {[f.hex() for f in w]}")
            if tap.aborts != aborts:
                errs.append(f"{tap.aborts} aborts on the line, want {aborts}")
            if hh.machine is not None:
                got = (hh.machine.tape[TAPE + 1], hh.machine.tape[TAPE + 2])
                exp = (len(w) if sent is None else sent, aborts)
                if got != exp:
                    errs.append(f"tape: {got[0]} sent, {got[1]} aborted; want {exp}")
            return errs + board.errors()
        return Board(tap, h), h, check
    return factory


def _rx(clk_khz, period, script, want, baud, send, pins=(2, 3), ctx=1, poll=200):
    """The receiver's case, full duplex as a link is: the source drives the receiver while the
    sender sends `send` at `baud`, read by the tap. (A receiver clocked by the far end works at
    whatever rate it is given, up to its limit; the harness's clock control is caught by the
    sender's side.)"""
    def factory():
        src = HdlcSource(pins[0], pins[1], period, script)
        tap = HdlcTap(0, 1, 1e6 / clk_khz, baud)
        h = HostFeed({0: words(*send)}, gap=100, drain=[ctx], poll=poll)

        def check(board, hh):
            errs = []
            got = rx_frames(hh.received[ctx])
            if got != want:
                errs.append(f"frames to the host {got}, want {want}")
            if tap.frames != list(send) or tap.aborts:
                errs.append(f"the sender's frames {[f.hex() for f in tap.frames]}, {tap.aborts} aborts")
            return errs + board.errors()
        return Board(src, tap, h), h, check
    return factory


def _loop(clk_khz, baud, frames):
    def factory():
        tap = HdlcTap(0, 1, 1e6 / clk_khz, baud)
        h = HostFeed({0: words(*frames)}, gap=100, drain=[1], poll=200)

        def check(board, hh):
            errs = []
            if tap.frames != list(frames):
                errs.append(f"frames on the line {[f.hex() for f in tap.frames]}")
            got = rx_frames(hh.received[1])
            want = [(1, with_fcs(f)) for f in frames]
            if got != want:
                errs.append(f"frames received {got}, want {want}")
            return errs + board.errors()
        return Board(tap, Wire([(0, 2), (1, 3)]), h), h, check
    return factory


def first(frame):
    return [frame[0] | 0x200] + frame[1:]


class LateFeed(HostFeed):
    """A feed that gets `later` words at tick `at`: a host that falls behind mid-frame."""

    def __init__(self, first, later, at):
        super().__init__({0: list(first)}, gap=100)
        self.later, self.at = list(later), at

    def step(self, t, bus):
        if t == self.at:
            self.queues[0] += self.later
        return super().step(t, bus)


def ticks(clk_khz, baud, bits):
    return int(clk_khz * 1000 / baud * bits) + 3000


def bits_of(*frames):
    return sum(len(f) + 4 for f in frames) * 10 + 64


# The receiver's errors, then a good frame: a wrong FCS (2), not whole octets (4), under 4
# octets (5), an abort mid-frame (3), and a good one (1)
ERR_SCRIPT = [("flags", 2), ("frame", F2, {"fcs": True}), ("flags", 1),
              ("frame", F2, {"extra": 3}), ("flags", 1), ("frame", b"\x42"), ("flags", 1),
              ("frame", F1, {"cut": 30}), ("ones", 9), ("flags", 1), ("frame", F2), ("flags", 2)]
ERR_WANT = [(2, with_fcs(F2, wrong=True)), (4, None), (5, None), (3, None), (1, with_fcs(F2))]

CASES = {
    # the defaults: the sender at 64 kbit/s, 25 MHz, three frames that stuff
    "hdlc_tx": ({}, ticks(25000, 64000, bits_of(F1, F2, F3)), _tx(25000, 64000, [F1, F2, F3])),
    # the host gives a frame's first two bytes, then nothing for a while: the sender aborts
    # it (eight 1s), sends flags, and the next frame goes out whole. (After the round, 23
    # December 2026: the host marks that frame's first byte, [9], since it never finished the
    # one before; and the case below, a host that does go on with it.)
    "hdlc_tx_late_host": ({}, ticks(25000, 64000, 400), _tx(
        25000, 64000, [], host=lambda: LateFeed([0x11, 0x22], first(words(F2)), 60_000),
        want=[F2], aborts=1, sent=1)),
    # the same stall, and then the rest of that frame and another: the rest is dropped (it went
    # out as a frame of its own, with a good FCS, until the review of 23 December 2026)
    "hdlc_tx_late_rest": ({}, ticks(25000, 64000, 500), _tx(
        25000, 64000, [], host=lambda: LateFeed(words(F1)[:2], words(F1)[2:] + words(F2), 60_000),
        want=[F2], aborts=1, sent=1)),
    # the receiver at 64 kbit/s: frames between flags, and mark idle (16 1s) between two;
    # the sender sends a frame meanwhile, at half the rate (so the bit control lands on the
    # receiver's clock, the busier line)
    "hdlc_rx": ({"BAUD": 32000}, ticks(25000, 64000, bits_of(F1, F2, F3) + 40),
                _rx(25000, 390, [("flags", 2), ("frame", F1), ("flags", 1), ("frame", F2), ("ones", 16),
                                 ("flags", 1), ("frame", F3), ("flags", 2)],
                    [(1, with_fcs(F1)), (1, with_fcs(F2)), (1, with_fcs(F3))], 32000, [F2])),
    # what the receiver must refuse, each said so, then a good frame
    "hdlc_rx_errors": ({"BAUD": 32000}, ticks(25000, 64000, 600), _rx(25000, 390, ERR_SCRIPT, ERR_WANT, 32000, [F1])),
    # the receiver at its fastest: 200 ticks a bit at 50 MHz (250 kbit/s)
    "hdlc_rx_50mhz_fastest": ({"CLK_KHZ": 50000, "BAUD": 125000, "RX_BAUD": 250000},
                              ticks(50000, 250000, 480), _rx(50000, 200, ERR_SCRIPT, ERR_WANT, 125000, [F1],
                                                             poll=100)),
    # the sender wired to the receiver, 125 kbit/s at 50 MHz: each frame received whole
    "hdlc_loopback_50mhz": ({"CLK_KHZ": 50000, "BAUD": 125000}, ticks(50000, 125000, bits_of(F1, F2, F3)),
                            _loop(50000, 125000, [F1, F2, F3])),
    # the sender at its fastest (H = 39 at 25 MHz, 320 kbit/s) on context 2, pins 4 and 5
    "hdlc_tx_fastest_ctx2": ({"CLK_KHZ": 25000, "BAUD": 320000, "CTX_TX": 2, "CTX_RX": 3, "PIN_TXC": 4,
                              "PIN_TXD": 5, "PIN_RXC": 6, "PIN_RXD": 7, "RX_BAUD": 125000},
                             ticks(25000, 320000, bits_of(F1, F2, F3)),
                             _tx(25000, 320000, [F1, F2, F3], pins=(4, 5), ctx=2)),
}
