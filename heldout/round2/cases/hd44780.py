"""Held-out round 2, pool 13: HD44780U character LCD, 4-bit bus. The cases the program is
judged by (heldout/round2/README.md). Each runs the program as the MPU of an HD44780U model
(sw/escmodels/hd44780.py), from power on: the program initializes the LCD by instruction,
then a host gives it instructions, data and reads; the cases check every transfer the LCD
took, its display and character generator RAM, and every reply.

The program's parameters are the sheet's: CTX, CLK_KHZ, PIN_RS, PIN_RW, PIN_E, PIN_D4,
POWER_MS.
"""

from escmodels import Board, HostFeed
from escmodels.hd44780 import Hd44780

PROGRAM = "hd44780.asm"

RS, RD = 0x100, 0x200


def ins(*bs):
    return list(bs)


def text(s):
    return [RS | c for c in s.encode()]


def _want(words):
    """The LCD after the host's words, from Table 6, and the replies: the transfers as
    (RS, R/W, byte) (the 0010 that enters 4-bit mode first; busy flag reads are not listed),
    DDRAM, CGRAM, and the bytes read. Covers the instructions the cases use."""
    log, ddram, cgram, replies = [(0, 0, 0x20)], {}, [None] * 64, []
    ac, cg, inc, lines = 0, False, True, 1

    def addrs():
        return list(range(0x50)) if lines == 1 else list(range(0x28)) + list(range(0x40, 0x68))

    def move(a, up):
        if cg:
            return (a + (1 if up else -1)) & 0x3F
        o = addrs()
        return o[(o.index(a) + (1 if up else -1)) % len(o)]

    for w in words:
        rs, b = w >> 8 & 1, w & 0xFF
        if w & RD:
            if rs:
                b = cgram[ac] if cg else ddram[ac]
                ac = move(ac, inc)
                log.append((1, 1, b))
            else:
                b = ac                            # BF 0 and the address counter
            replies.append(b)
            continue
        log.append((rs, 0, b))
        if rs:
            if cg:
                cgram[ac] = b
            else:
                ddram[ac] = b
            ac = move(ac, inc)
        elif b == 0x01:
            ddram.update({a: 0x20 for a in addrs()})
            ac, cg, inc = 0, False, True
        elif b & 0xFC == 0x04:
            inc = bool(b & 2)
        elif b & 0xF0 == 0x10 and not b & 8:
            ac = move(ac, bool(b & 4))
        elif b & 0xE0 == 0x20:
            lines = 2 if b & 8 else 1
        elif b & 0xC0 == 0x40:
            ac, cg = b & 0x3F, True
        elif b & 0x80:
            ac, cg = b & 0x7F, False
    return log, ddram, cgram, replies


def _ticks(words, clk_khz, fosc_khz, power_ms=0):
    ns = power_ms * 1e6 + 5e6
    for w in words:
        ns += (1.52e6 if w in (0x01, 0x02, 0x03) else 37e3) * 270 / fosc_khz + 30e3
    return int(ns * 1.2 * clk_khz / 1e6) + 5000


def _case(clk_khz, words, fosc_khz=270.0, ddr_ns=200.0, power_ms=0, ctx=0, pins=(0, 1, 2, 4),
          poll=500):
    want_log, want_dd, want_cg, want_rep = _want(words)
    powered = 0.0 if power_ms else 40e6

    def factory():
        lcd = Hd44780(*pins, 1e6 / clk_khz, fosc_khz=fosc_khz, ddr_ns=ddr_ns, powered_ns=powered)
        host = HostFeed({ctx: list(words)}, gap=200, drain=[ctx], poll=poll)

        def check(board, h):
            errs = []
            if len(lcd.init) != 3:
                errs.append(f"{len(lcd.init)} initialization transfers 0011, want 3")
            if lcd.log != want_log:
                errs.append(f"transfers {[(r, w, hex(b)) for r, w, b in lcd.log]}, want "
                            f"{[(r, w, hex(b)) for r, w, b in want_log]}")
            if lcd.ddram != want_dd:
                diff = sorted(a for a in set(lcd.ddram) | set(want_dd) if lcd.ddram.get(a) != want_dd.get(a))
                errs.append(f"DDRAM differs at {[hex(a) for a in diff[:8]]}")
            if lcd.cgram != want_cg:
                errs.append(f"CGRAM {lcd.cgram}, want {want_cg}")
            if h.received[ctx] != want_rep:
                errs.append(f"replies {[hex(x) for x in h.received[ctx]]}, want {[hex(x) for x in want_rep]}")
            return errs + board.errors()
        return Board(lcd, host, pullups=0xFF & ~(1 << pins[2])), host, check   # E pulled down
    return factory


# The datasheet's 4-bit initialization ends with the function set, display off, clear and
# entry mode (Figure 24); then the display on, a line of text on each of two lines, and the
# text read back with the address counter.
HELLO = (ins(0x28, 0x08, 0x01, 0x06, 0x0C) + text("HELLO") + ins(0xC0) + text("WORLD")
         + ins(0x80) + [RD | RS] * 5 + [RD] + ins(0xC2) + [RD | RS] * 3)
# One line: a character of the character generator (8 rows) written and read back, then
# shown at the start of the line.
GLYPH = [0x04, 0x0E, 0x1F, 0x04, 0x04, 0x1F, 0x0E, 0x04]
CGR = (ins(0x20, 0x08, 0x01, 0x06, 0x0C, 0x48) + [RS | g for g in GLYPH] + ins(0x48)
       + [RD | RS] * 8 + ins(0x80) + [RS | 1] + text("AB") + ins(0x80) + [RD | RS] * 3)
# Two lines: writing from 26H runs on past the first line's end (27H) to the second (40H);
# then decrement mode, the cursor moved, and reads back.
WRAP = (ins(0x28, 0x08, 0x01, 0x06, 0x0C, 0xA6) + text("wxyz") + [RD] + ins(0x04, 0xC5)
        + text("321") + ins(0x14, 0x14) + [RD] + ins(0x06, 0xA6) + [RD | RS] * 4)
SHORT = ins(0x28, 0x0C, 0x01, 0x06) + text("Ok") + ins(0x80) + [RD | RS] * 2 + [RD]

# One case to a line: (parameters, ticks, factory).
CASES = {
    "hd44780_hello_25mhz": ({}, _ticks(HELLO, 25000, 270),   # the defaults: 25 MHz, POWER_MS 0
                            _case(25000, HELLO)),
    # the LCD at its slowest: a 190 kHz oscillator and its data 360 ns after E rises
    "hd44780_slow_lcd_4mhz": ({"CLK_KHZ": 4000}, _ticks(CGR, 4000, 190),
                              _case(4000, CGR, fosc_khz=190.0, ddr_ns=360.0, poll=100)),
    # the LCD at its fastest: 350 kHz, its data a tick after E rises
    "hd44780_fast_lcd_50mhz": ({"CLK_KHZ": 50000}, _ticks(WRAP, 50000, 350),
                               _case(50000, WRAP, fosc_khz=350.0, ddr_ns=0.0)),
    # from power on: the program waits 41 ms before initializing
    "hd44780_power_4mhz": ({"CLK_KHZ": 4000, "POWER_MS": 41}, _ticks(SHORT, 4000, 270, 41),
                           _case(4000, SHORT, power_ms=41, poll=100)),
    # context 3, DB4 to DB7 on pins 0 to 3, RS, R/W and E on 4, 5 and 6, at 33.333 MHz
    "hd44780_ctx3_33mhz": ({"CLK_KHZ": 33333, "CTX": 3, "PIN_D4": 0, "PIN_RS": 4, "PIN_RW": 5,
                            "PIN_E": 6}, _ticks(SHORT, 33333, 270),
                           _case(33333, SHORT, ctx=3, pins=(4, 5, 6, 0))),
}
