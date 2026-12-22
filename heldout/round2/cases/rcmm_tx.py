"""Held-out round 2, pool 22: RC-MM infrared transmitter. The cases the program is judged by
(heldout/round2/README.md). Each runs the program against an RC-MM receiver model
(sw/escmodels/rcmm.py) with a host that gives it messages, and checks every message decoded
from the LED against the host's, and the receiver's checks of the carrier, the marks and
spaces, the signal-free and repetition times.

The program's parameters are the sheet's: CTX, CLK_KHZ, PIN_IR.
"""

from escmodels import Board, HostFeed
from escmodels.rcmm import RcmmReceiver

PROGRAM = "rcmm_tx.asm"


def word(bits, n):
    return bits | (1 << 24 if n == 24 else 0)


def oem(customer, payload):
    """A 24-bit OEM-mode message: 000011, the customer ID (6 bits), 12 bits of payload."""
    return (0b000011 << 18 | customer << 12 | payload, 24)


def _case(clk_khz, msgs, ctx=0, pin=0):
    p = (clk_khz * 1000 + 18000) // 36000
    ticks = (len(msgs) * 1000 + 300) * p + 2000

    def factory():
        rx = RcmmReceiver(pin, 1e6 / clk_khz)
        host = HostFeed({ctx: [word(b, n) for b, n in msgs]}, gap=200)

        def check(board, h):
            rx.finish()
            errs = []
            if rx.messages != list(msgs):
                errs.append(f"messages {[(hex(b), n) for b, n in rx.messages]}, want "
                            f"{[(hex(b), n) for b, n in msgs]}")
            return errs + board.errors()
        return Board(rx, host), host, check
    return ticks, factory


def _c(equ, clk_khz, msgs, **kw):
    ticks, factory = _case(clk_khz, msgs, **kw)
    return equ, ticks, factory


# 12-bit messages: 2 mode bits, then data (keyboard mode 10, mouse 01, game pad 11)
KEYS = [(0b10 << 10 | 0x1A5, 12), (0b01 << 10 | 0x3C3, 12)]
MIXED = [(0b11 << 10 | 0x0F0, 12), oem(0b100000, 0x5A3), (0x000, 12), (0xFFFFFF, 24), (0xFFF, 12)]

# One case to a line: (parameters, ticks, factory). The host gives every message at once: the
# program spaces them 1000 periods apart.
CASES = {
    "rcmm_25mhz": _c({}, 25000, KEYS),
    "rcmm_4mhz": _c({"CLK_KHZ": 4000}, 4000, MIXED),
    "rcmm_50mhz": _c({"CLK_KHZ": 50000}, 50000, [oem(0b100000, 0x123), (0b10 << 10 | 0x2D2, 12)]),
    "rcmm_ctx3_33mhz": _c({"CLK_KHZ": 33333, "CTX": 3, "PIN_IR": 7}, 33333,
                          [(0xFFFFFF, 24), (0x000000, 24)], ctx=3, pin=7),
}
