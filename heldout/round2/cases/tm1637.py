"""Held-out round 2, pool 12: TM1637 controller. The cases the program is judged by
(heldout/round2/README.md). Each runs the program as the controller of a TM1637 model
(sw/escmodels/tm1637.py), with a host that gives it the bytes of the datasheet's transfers
and drains the replies, and checks every transfer on the line, the display registers, the
display control and every reply.

The program's parameters are the sheet's: CTX, CLK_KHZ, BIT_KHZ, PIN_CLK, PIN_DIO.
"""

from escmodels import Board, HostFeed
from escmodels.tm1637 import Tm1637, key_code

PROGRAM = "tm1637.asm"

START, STOP, READ = 0x100, 0x200, 0x400
SEG = [0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F]   # 0 to 9, segments a to g


def tx(*bs):
    """One transfer: START with the first byte, STOP after the last; None is the key byte."""
    return [(READ if b is None else b) | (START if i == 0 else 0) | (STOP if i == len(bs) - 1 else 0)
            for i, b in enumerate(bs)]


def _want(words, keys, ack):
    """What the line, the TM1637 and the host should end with, worked out from the datasheet's
    command tables: the transfers, the six display registers, the display control, the replies."""
    transfers, display, control, auto, addr, cur, cmd, reads = [], [None] * 6, None, True, 0, None, None, 0
    replies = []
    for w in words:
        if w & START:
            cur, cmd = [], None
        if w & READ:
            b = keys[reads] if reads < len(keys) else 0xFF
            reads += 1
        else:
            b = w & 0xFF
            if not cur:
                if b >> 6 == 1:
                    auto, cmd = not b & 4, "data"
                elif b >> 6 == 2:
                    control, cmd = b & 0x0F, "control"
                elif b >> 6 == 3:
                    addr, cmd = b & 0x0F, "address"
            elif cmd == "address":
                if addr <= 5:
                    display[addr] = b
                if auto:
                    addr += 1
        cur.append(b)
        replies.append(b | (0 if ack else 0x100))
        if w & STOP:
            transfers.append(cur)
    return transfers, display, control, replies


def _case(clk_khz, bit_khz, words, keys=(), ack=True, pull_ns=50.0, release_ns=150.0, ctx=0,
          pins=(0, 1), poll=500):
    want_tx, want_disp, want_ctl, want_rep = _want(words, list(keys), ack)

    def factory():
        tm = Tm1637(pins[0], pins[1], 1e6 / clk_khz, bit_khz=bit_khz, pull_ns=pull_ns,
                    release_ns=release_ns, keys=keys, ack=ack)
        host = HostFeed({ctx: list(words)}, gap=200, drain=[ctx], poll=poll)

        def check(board, h):
            errs = []
            if tm.transfers != want_tx:
                errs.append(f"transfers {[[hex(b) for b in t] for t in tm.transfers]}, want "
                            f"{[[hex(b) for b in t] for t in want_tx]}")
            if tm.display != want_disp:
                errs.append(f"display {tm.display}, want {want_disp}")
            if tm.control != want_ctl:
                errs.append(f"display control {tm.control}, want {want_ctl}")
            if h.received[ctx] != want_rep:
                errs.append(f"replies {[hex(x) for x in h.received[ctx]]}, want {[hex(x) for x in want_rep]}")
            return errs + board.errors()
        return Board(tm, host), host, check
    return factory


def _ticks(words, clk_khz, bit_khz):
    """A word takes 18 half periods, 3 more for START and STOP, and the host's turn."""
    h = -(-clk_khz // (2 * bit_khz))
    return len(words) * (24 * h + 700) + 4000


# The datasheet's flow 1: the data command (auto increment), the address and six digits, the
# display on at 14/16, then the keys read: none, K1 on SG3, K2 on SG8.
AUTO = (tx(0x40) + tx(0xC0, *SEG[:6]) + tx(0x8F) + tx(0x42, None) + tx(0x42, None)
        + tx(0x42, None) + tx(0x88) + tx(0x80))
AUTO_KEYS = [0xFF, key_code(1, 3), key_code(2, 8)]
# Its flow 2: fixed address mode, one byte to an address, out of order; a write past C5H is
# ignored by the TM1637; then display control and a key read (K2 on SG1).
FIXED = (tx(0x44) + tx(0xC3, SEG[7]) + tx(0xC0, SEG[9]) + tx(0xC5, SEG[1]) + tx(0xC2, SEG[8])
         + tx(0xC6, 0xFF) + tx(0x8A) + tx(0x42, None))
FIXED_KEYS = [key_code(2, 1)]
# Auto increment run past the last register (C4H, then C5H and two bytes the TM1637 drops),
# then a key read.
PAST = tx(0x40) + tx(0xC4, SEG[2], SEG[3], 0x80, 0x80) + tx(0x8D) + tx(0x42, None)
PAST_KEYS = [key_code(1, 8)]
SHORT = tx(0x40) + tx(0xC0, SEG[1], SEG[2]) + tx(0x89) + tx(0x42, None)
SHORT_KEYS = [key_code(1, 1)]

# One case to a line: (parameters, ticks, factory).
CASES = {
    "tm1637_auto_25mhz": ({}, _ticks(AUTO, 25000, 100),   # the defaults: 100 kHz at 25 MHz
                          _case(25000, 100, AUTO, AUTO_KEYS)),
    "tm1637_fixed_4mhz": ({"CLK_KHZ": 4000, "BIT_KHZ": 100}, _ticks(FIXED, 4000, 100),
                          _case(4000, 100, FIXED, FIXED_KEYS, poll=100)),
    # the fastest CLK the program allows (249 kHz) with the TM1637 at its slowest: DIO pulled
    # 100 ns and let go 300 ns after CLK falls (tPZL, tPLZ)
    "tm1637_fast_slow_chip_50mhz": ({"CLK_KHZ": 50000, "BIT_KHZ": 249}, _ticks(AUTO, 50000, 249),
                                    _case(50000, 249, AUTO, AUTO_KEYS, pull_ns=100.0, release_ns=300.0)),
    # the same with a TM1637 that answers a tick after the edge
    "tm1637_fast_quick_chip_50mhz": ({"CLK_KHZ": 50000, "BIT_KHZ": 249}, _ticks(PAST, 50000, 249),
                                     _case(50000, 249, PAST, PAST_KEYS, pull_ns=0.0, release_ns=0.0)),
    # a TM1637 that does not acknowledge: every reply's [8] is 1 and the program goes on
    "tm1637_no_ack_25mhz": ({}, _ticks(SHORT, 25000, 100),
                            _case(25000, 100, SHORT, SHORT_KEYS, ack=False)),
    # the fastest CLK at 4 MHz (H = 19: 105.3 kHz for 106 asked)
    "tm1637_106khz_4mhz": ({"CLK_KHZ": 4000, "BIT_KHZ": 106}, _ticks(PAST, 4000, 106),
                           _case(4000, 106, PAST, PAST_KEYS, poll=100)),
    # context 3 on pins 6 and 7, at 33.333 MHz, CLK 200 kHz
    "tm1637_ctx3_33mhz": ({"CLK_KHZ": 33333, "BIT_KHZ": 200, "CTX": 3, "PIN_CLK": 6, "PIN_DIO": 7},
                          _ticks(SHORT, 33333, 200),
                          _case(33333, 200, SHORT, SHORT_KEYS, ctx=3, pins=(6, 7))),
}
