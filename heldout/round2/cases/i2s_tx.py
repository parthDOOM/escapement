"""Held-out round 2, pool 2: I2S transmitter (Philips format, 16-bit stereo). The cases the
program is judged by (heldout/round2/README.md). Each runs the program against the I2S receiver
model (sw/escmodels/i2s.py) and checks the frames it decoded against the words the host sent.

The program's parameters are the sheet's: CTX, CLK_KHZ, FS_HZ, PIN_SCK, PIN_WS, PIN_SD, UNDER.
"""

from escmodels import Board
from escmodels.host import HostFeed, HostScript
from escmodels.i2s import I2sReceiver

PROGRAM = "i2s_tx.asm"
UNDER = 0xFF                                 # the sheet's default tape word for silent frames

# Frames as (left, right): both signs' extremes, alternating bits, one-hot ends. None is
# (0, 0), so a silent frame is never mistaken for a sent one.
FRAMES = [(0x8000, 0x7FFF), (0xFFFF, 0x0001), (0x1234, 0xEDCB), (0xAAAA, 0x5555),
          (0x0F0F, 0xF0F0), (0x0001, 0x8000)]


def word(f):
    return f[0] << 16 | f[1]


def _check(rx, sent, under=UNDER, ctx=0):
    """The decoded frames are the sent ones in order, then nothing but silence, except where
    `sent` holds gaps (None: one or more silent frames allowed there); the program's count of
    silent frames is the number decoded, give or take the frames still in flight at the end
    (it decides a frame's silence half a frame ahead, so up to 2 more)."""
    def check(board, host):
        errs = []
        got = list(rx.frames)
        silent = sum(1 for f in got if f == (0, 0))
        real = [f for f in got if f != (0, 0)]
        want = [f for f in sent if f is not None]
        if real != want:
            errs.append(f"frames {[(hex(a), hex(b)) for a, b in real]}, sent "
                        f"{[(hex(a), hex(b)) for a, b in want]}")
        if got and got[0] == (0, 0):
            errs.append("a silent frame before the first word")
        if None not in sent:                  # no gap: silence only after the last word
            k = len(want)
            if got[:k] != want:
                errs.append("silence between words the host had already given")
        if host.machine is not None:          # the ISS run; the RTL's twin replays its pushes,
            n = host.machine.tape[under]      # and its commits, registers and all, equal the ISS's
            if not silent <= n <= silent + 2:
                errs.append(f"UNDER counts {n} silent frames, {silent} were sent")
        return errs + rx.errors() + board.errors()
    return check


def _feed(clk_khz, fs_hz, frames=FRAMES, ctx=0, pins=(0, 1, 2)):
    def factory():
        rx = I2sReceiver(*pins, 1e6 / clk_khz, fs_hz)
        host = HostFeed({ctx: [word(f) for f in frames]}, gap=200)
        return Board(rx, host), host, _check(rx, frames, ctx=ctx)
    return factory


def _underrun():
    """The host gives two words, then nothing for about five frames, then three more: the
    program fills the gap with silent frames and counts them, and the clock never stops."""
    def factory():
        rx = I2sReceiver(0, 1, 2, 40.0, 16000)
        a, b = FRAMES[:2], FRAMES[2:5]
        pushes = [(0, 0, word(a[0])), (100, 0, word(a[1]))]
        pushes += [(10_000 + 2000 * i, 0, word(f)) for i, f in enumerate(b)]
        host = HostScript(pushes)
        return Board(rx, host), host, _check(rx, a + [None] + b)
    return factory


# One case to a line: (parameters, ticks, factory). A frame is 64 H ticks.
CASES = {
    "i2s_tx_16k_25mhz": ({}, 12_000,   # the defaults: 16 kHz at 25 MHz (so the planted bugs run on it)
                         _feed(25000, 16000)),
    "i2s_tx_48k_50mhz": ({"CLK_KHZ": 50000, "FS_HZ": 48000}, 8_000, _feed(50000, 48000)),
    "i2s_tx_8k_25mhz": ({"CLK_KHZ": 25000, "FS_HZ": 8000}, 16_000, _feed(25000, 8000, FRAMES[:4])),
    "i2s_tx_26k_25mhz_ctx2": ({"CLK_KHZ": 25000, "FS_HZ": 26000, "CTX": 2, "PIN_SCK": 5, "PIN_WS": 7, "PIN_SD": 6}, 8_000, _feed(25000, 26000, ctx=2, pins=(5, 7, 6))),
    "i2s_tx_underrun": ({"CLK_KHZ": 25000, "FS_HZ": 16000}, 20_000, _underrun()),
}


def _judges():
    """sigrok's i2s decoder reads the first case's run: the six frames in order, then only
    silence. Built on first use: judges.py imports the cases, so it cannot be imported here
    at load time."""
    from judges import Judge, text
    want = []
    for left, right in FRAMES:
        want += [f"Left channel: {left:08x}", f"Right channel: {right:08x}"]

    def ok(lines):
        got = text(lines)
        rest = got[len(want):]
        return got[:len(want)] == want and all(x.endswith(": 00000000") for x in rest)
    return [Judge("i2s_tx_16k_25mhz", ["i2s:sck=sck:ws=ws:sd=sd"], {"sck": 0, "ws": 1, "sd": 2},
                  ok, "sd", note="sigrok i2s: the six frames, then silence")]


def __getattr__(name):
    if name == "JUDGES":
        return _judges()
    raise AttributeError(name)
