"""Held-out round 2, pool 20: Joybus console (N64 and GameCube controller ports). The cases the
program is judged by (heldout/round2/README.md). Each runs the program as the console against
a controller model (sw/escmodels/joybus.py) with a host that gives it commands and drains its
reports, and checks every command the controller decoded and every report: the status word
and the bytes, worked out from what the controller was set to answer.

The program's parameters are the sheet's: CTX, CLK_KHZ, PIN_DATA, TAPE.
"""

from escmodels import Board, HostFeed
from escmodels.joybus import JoybusDevice, n64_state

PROGRAM = "joybus_console.asm"


def cmd(bs, nread):
    """The host's word: up to 3 command bytes, the first in [31:24]; how many; the bytes to read."""
    w = 0
    for i, b in enumerate(bs):
        w |= b << (24 - 8 * i)
    return w | len(bs) << 6 | nread


def _report(ans, nread):
    """The program's words for a command asked `nread` bytes, the controller answering `ans`
    (None: no answer): the status, then the bytes four to a word."""
    if ans is None:
        return [0x100] if nread else [0x200]
    got = ans[:nread]
    status = len(got) | (0x100 if len(ans) < nread else 0)
    words = []
    for i in range(0, len(got), 4):
        chunk = got[i:i + 4] + [0] * (4 - len(got[i:i + 4]))
        words.append(chunk[0] << 24 | chunk[1] << 16 | chunk[2] << 8 | chunk[3])
    return [status] + words


def _case(clk_khz, script, replies, delay_us=4.0, scale=1.0, ctx=0, pin=0):
    """`script`: (command bytes, bytes to read). The want follows the controller's answers in
    turn."""
    seqs = {tuple(k): [list(a) for a in v] if v and isinstance(v[0], (list, tuple)) else [list(v)]
            for k, v in replies.items()}
    want_words, want_cmds = [], []
    for bs, n in script:
        want_cmds.append(list(bs))
        seq = seqs.get(tuple(bs))
        ans = None if not seq else (seq.pop(0) if len(seq) > 1 else seq[0])
        want_words += _report(ans, n)
    us = clk_khz // 1000
    ticks = sum(8 * len(bs) * 4 + 3 + 140 + 4 * 8 * n for bs, n in script) * us + 300 * us * len(script) + 2000

    def factory():
        dev = JoybusDevice(pin, 1e6 / clk_khz, replies=replies, delay_us=delay_us, scale=scale)
        host = HostFeed({ctx: [cmd(bs, n) for bs, n in script]}, gap=200, drain=[ctx], poll=100)

        def check(board, h):
            errs = []
            if dev.commands != want_cmds:
                errs.append(f"commands {dev.commands}, want {want_cmds}")
            if h.received[ctx] != want_words:
                errs.append(f"reports {[hex(x) for x in h.received[ctx]]}, want {[hex(x) for x in want_words]}")
            return errs + board.errors()
        return Board(dev, host), host, check
    return ticks, factory


def _c(equ, clk_khz, script, replies, **kw):
    ticks, factory = _case(clk_khz, script, replies, **kw)
    return equ, ticks, factory


N64_INFO = [0x05, 0x00, 0x02]                            # an N64 controller, no accessory
A, START, DUP, L, CRIGHT = 0x8000, 0x1000, 0x0800, 0x0020, 0x0001
N64 = {(0x00,): N64_INFO, (0xFF,): N64_INFO,
       (0x01,): [n64_state(), n64_state(A, 40, -20), n64_state(START | DUP | L | CRIGHT, -128, 127)]}
GC_INFO = [0x09, 0x00, 0x20]
GC = {(0x00,): GC_INFO,
      (0x40, 0x03, 0x00): [[0x00, 0x80, 0x80, 0x80, 0x80, 0x80, 0x1F, 0x1F],
                           [0x11, 0x80, 0xFF, 0x00, 0x80, 0x80, 0xE0, 0x10]],
      (0x43, 0x00, 0x00): [0x00, 0x80, 0x80, 0x80, 0x80, 0x80, 0x00, 0x00, 0x1F, 0x1F]}
PAK = {(0x00,): [0x05, 0x00, 0x01],                        # an accessory inserted
       (0x02, 0x80, 0x01): [0x84] * 32 + [0xB6]}           # 32 bytes and a CRC byte

# One case to a line: (parameters, ticks, factory).
CASES = {
    # the defaults: 25 MHz, an N64 controller: Info, three states, Reset, and an unknown command
    "joy_n64_25mhz": _c({}, 25000, [((0x00,), 3), ((0x01,), 4), ((0x01,), 4), ((0x01,), 4),
                                    ((0xFF,), 3), ((0x55,), 3)], N64),
    # a GameCube controller at 50 MHz: Info, two polls (3 command bytes, 8 back), a long poll
    "joy_gc_50mhz": _c({"CLK_KHZ": 50000}, 50000, [((0x00,), 3), ((0x40, 0x03, 0x00), 8),
                                                   ((0x40, 0x03, 0x00), 8), ((0x43, 0x00, 0x00), 10)], GC),
    # the slowest clock the program allows, a controller 5% slow answering 60 us late:
    # an accessory read of 33 bytes
    "joy_slow_pad_20mhz": _c({"CLK_KHZ": 20000}, 20000, [((0x00,), 3), ((0x02, 0x80, 0x01), 33)], PAK,
                             delay_us=60.0, scale=1.05),
    # a controller 5% fast answering at once, on context 3, pin 7, at 33.333 MHz
    "joy_fast_pad_33mhz": _c({"CLK_KHZ": 33333, "CTX": 3, "PIN_DATA": 7}, 33333,
                             [((0x00,), 3), ((0x01,), 4), ((0x01,), 4)], N64, delay_us=2.0,
                             scale=0.95, ctx=3, pin=7),
    # more bytes asked than the controller sends (Info read as 5: 3 and the shortfall, its
    # Stop Bit taken for a bit and dropped), then normal commands again
    "joy_short_25mhz": _c({}, 25000, [((0x00,), 5), ((0x01,), 4), ((0x00,), 3)], N64),
}
