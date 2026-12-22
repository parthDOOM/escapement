"""Held-out round 2, pool 4: MDIO, IEEE 802.3 clause 22 manager. The cases the program is judged
by (heldout/round2/README.md). Each runs the program as the station management entity against
one or two PHY models (sw/escmodels/mdio.py), with a host that gives it frames and drains the
read replies, and checks every frame on the line, every reply and every register written.

The program's parameters are the sheet's: CTX, CLK_KHZ, MDC_KHZ, PIN_MDC, PIN_MDIO.
"""

from escmodels import Board, HostFeed
from escmodels.mdio import MdioPhy, frame_word

PROGRAM = "mdio_manager.asm"

# A PHY's registers at reset, as a 10/100 PHY might hold them: the control and status
# registers and the two identifier registers (clause 22.2.4)
REGS = {0: 0x3100, 1: 0x7849, 2: 0x0022, 3: 0x1561, 4: 0x01E1}


def wr(phy, reg, data):
    return frame_word(0b01, phy, reg, data)


def rd(phy, reg):
    return frame_word(0b10, phy, reg)


def _case(clk_khz, mdc_khz, frames, phys=((1, REGS, 150.0),), ctx=0, pins=(0, 1), poll=500):
    """`frames`: the host's words in order. `phys`: (address, registers, delay_ns) of each PHY
    on the bus. The want is worked out from the PHYs' registers as the frames change them: a
    read of a PHY gives (10, its register) in [17:0]; of an address with no PHY, (11, 0xFFFF)."""
    regs = {a: dict(r) for a, r, _ in phys}
    want_line, want_replies, want_writes = [], [], {a: [] for a in regs}
    for w in frames:
        op, a, reg = w >> 28 & 3, w >> 23 & 31, w >> 18 & 31
        if op == 0b01:
            want_line.append(w)
            if a in regs:
                regs[a][reg] = w & 0xFFFF
                want_writes[a].append((reg, w & 0xFFFF))
        else:
            reply = (0b10 << 16 | regs[a].get(reg, 0xFFFF)) if a in regs else 0x3FFFF
            want_line.append(w & ~0x3FFFF | reply)
            want_replies.append(reply)

    def factory():
        models = [MdioPhy(pins[0], pins[1], 1e6 / clk_khz, addr=a, regs=r, delay_ns=d,
                          mdc_khz=mdc_khz) for a, r, d in phys]
        host = HostFeed({ctx: list(frames)}, gap=200, drain=[ctx], poll=poll)

        def check(board, h):
            errs = []
            line = models[0].frames
            if line != want_line:
                errs.append(f"frames on the line {[hex(x) for x in line]}, want {[hex(x) for x in want_line]}")
            if h.received[ctx] != want_replies:
                errs.append(f"replies {[hex(x) for x in h.received[ctx]]}, want {[hex(x) for x in want_replies]}")
            for m in models:
                if m.writes != want_writes[m.addr]:
                    errs.append(f"PHY {m.addr} written {m.writes}, want {want_writes[m.addr]}")
            return errs + board.errors()
        return Board(*models, host), host, check
    return factory


# Every case's frames: writes of all-ones, all-zeros and alternating bits read back, the
# identifier registers, and an address with no PHY.
BASIC = [rd(1, 2), rd(1, 3), wr(1, 0, 0x1140), rd(1, 0), wr(1, 4, 0xAAAA), rd(1, 4),
         wr(1, 4, 0x5555), rd(1, 4), wr(1, 0x1F, 0xFFFF), rd(1, 0x1F), wr(1, 0x1F, 0), rd(1, 0x1F)]
SHORT = [rd(1, 2), wr(1, 0, 0x8000), rd(1, 0), rd(1, 1)]
TWO = [rd(1, 2), rd(2, 2), wr(1, 4, 0x0101), wr(2, 4, 0x0202), rd(1, 4), rd(2, 4), rd(5, 4),
       wr(5, 4, 0x1234), rd(2, 0)]
PHY2 = {0: 0x1000, 2: 0x0141, 3: 0x0E50, 4: 0x01E1}

# One case to a line: (parameters, ticks, factory). A frame is 64 bits of 2H ticks.
CASES = {
    "mdio_basic_25mhz": ({}, 12 * 64 * 32 + 6000,   # the defaults: 800 kHz at 25 MHz
                        
                         _case(25000, 800, BASIC)),
    # the fastest MDC the program allows (H = 14 at 50 MHz, 1.79 MHz), and the PHY at the
    # end of its window: 300 ns after each rising edge
    "mdio_fast_slow_phy_50mhz": ({"CLK_KHZ": 50000, "MDC_KHZ": 1786}, 4 * 64 * 28 + 4000,
                                 _case(50000, 1786, SHORT, phys=((1, REGS, 300.0),))),
    # the same MDC with a PHY that answers at once (a tick after the edge)
    "mdio_fast_quick_phy_50mhz": ({"CLK_KHZ": 50000, "MDC_KHZ": 1786}, 4 * 64 * 28 + 4000,
                                  _case(50000, 1786, SHORT, phys=((1, REGS, 0.0),))),
    # two PHYs on one bus, and an address nobody answers (reads give 11 and 0xFFFF; the
    # write to it goes on the line and changes nothing)
    "mdio_two_phys_25mhz": ({"CLK_KHZ": 25000, "MDC_KHZ": 800}, 9 * 64 * 32 + 6000,
                            _case(25000, 800, TWO, phys=((1, REGS, 150.0), (2, PHY2, 250.0)))),
    # a slow chip clock: 4 MHz, MDC 100 kHz (H = 20)
    "mdio_4mhz": ({"CLK_KHZ": 4000, "MDC_KHZ": 100}, 4 * 64 * 40 + 2000,
                  _case(4000, 100, SHORT, poll=100)),
    # context 3 on pins 6 and 7, at 33.333 MHz, MDC 1 MHz (H = 17)
    "mdio_ctx3_33mhz": ({"CLK_KHZ": 33333, "MDC_KHZ": 1000, "CTX": 3, "PIN_MDC": 6, "PIN_MDIO": 7},
                        4 * 64 * 34 + 5000, _case(33333, 1000, SHORT, ctx=3, pins=(6, 7))),
}


def _judges():
    """sigrok's mdio decoder reads the first case's run: its summary of each frame, the
    operation, the data (hex) and the PHY and register addresses (decimal), in order, and no
    frame error. Built on first use: judges.py imports the cases, so it cannot be imported
    here at load time."""
    from judges import Judge, eq
    regs, want = dict(REGS), []
    for w in BASIC:
        op, a, reg = w >> 28 & 3, w >> 23 & 31, w >> 18 & 31
        if op == 0b01:
            regs[reg] = w & 0xFFFF
            want.append(f"WRITE: {w & 0xFFFF:04X} PHYAD: {a:02d} REGAD: {reg:02d}")
        else:
            want.append(f"READ:  {regs.get(reg, 0xFFFF):04X} PHYAD: {a:02d} REGAD: {reg:02d}")
    return [Judge("mdio_basic_25mhz", ["mdio:mdc=mdc:mdio=mdio"], {"mdc": 0, "mdio": 1}, eq(want),
                  "mdio", ann="mdio=decode:frame-error",
                  note="sigrok mdio: every frame's operation, data, PHY and register")]


def __getattr__(name):
    if name == "JUDGES":
        return _judges()
    raise AttributeError(name)
