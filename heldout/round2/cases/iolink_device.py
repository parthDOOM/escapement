"""Held-out round 2, pool 18: IO-Link Device. The cases the program is judged by
(heldout/round2/README.md). Each runs the program as the Device against an IO-Link Master
model (sw/escmodels/iolink.py) that wakes it, finds its transmission rate, starts it up and
runs it, with a host that gives it input Process Data and takes its MasterCommands. The cases
work out what each message should be answered with, or that it should get no answer, from the
specification's rules, and check every answer, every MasterCommand the host is told of, and
the model's timing checks.

The program's parameters are the sheet's: CTX, CLK_KHZ, COM, PIN_RX, PIN_TX, PIN_EN,
VENDOR_ID, DEVICE_ID, TAPE.
"""

from escmodels import Board, HostFeed
from escmodels.iolink import RATE, IolMaster, ck6, message

PROGRAM = "iolink_device.asm"

MINCYC = {1: 0x58, 2: 0x17, 3: 0x04}


def rd(addr, typ=0, ch=1):
    return message(0x80 | ch << 5 | addr, typ)


def wr(addr, val, typ=0, ch=1):
    return message(ch << 5 | addr, typ, [val])


class Script:
    """The Master's steps, and the answer each message should get: the Device's state, page 1
    and Process Data followed as the specification says (B.1, Table B.2, A.2)."""

    def __init__(self, com, vendor=0x0888, device=0x0A0B0C):
        self.com, self.steps, self.want, self.told = com, [], [], []
        self.page = [0, 0, MINCYC[com], 0x00, 0x11, 0x08, 0x00, vendor >> 8, vendor & 255,
                     device >> 16, device >> 8 & 255, device & 255, 0, 0, 0, 0]
        self.state, self.pd = 0, None                  # 0 SIO, 1 STARTUP, 2 PREOPERATE, 3 OPERATE
        self.t = 0.0                                   # ns from the Master's start
        self.window_end = 0.0                          # the last answer window's end
        self.pushes = []                               # (ns, value): the host's Process Data

    def tb(self, com=None):
        return 1e9 / RATE[com or self.com]

    def gap(self, ns):
        self.steps.append(("gap", ns))
        self.t += ns

    def push_pd(self, v, before=False):
        """The host gives Process Data: before the wake-up (the program takes it as it starts
        listening) or 0.1 ms after the last answer window (in time for the next message, with
        the next one 3 ms or more later: the program looks every 65536 ticks)."""
        self.pushes.append((0.0 if before else self.window_end + 0.1e6, v))
        self.pd = v

    def wurq(self):
        self.steps += [("wurq",), ("gap", 520e3)]      # TREN
        self.t += 80e3 + 520e3
        self.state = 1

    def lapse(self, ns):
        """A pause after which the Device has gone to SIO (TDSIO, Fallback)."""
        self.gap(ns)
        self.state = 0

    def msg(self, octets, com=None, raw=False):
        """Send; the answer the Device owes, if any."""
        com = com or self.com
        self.steps.append(("msg", com, octets))
        self.t += (11 * len(octets) + 52) * self.tb(com)
        self.window_end = self.t
        self.gap(2 * self.tb(com))
        self.want.append(None if raw else self._answer(octets, com))

    def _answer(self, o, com):
        if com != self.com or self.state == 0 or len(o) not in (2, 3):
            return None
        mc, ckt = o[0], o[1]
        read = mc & 0x80
        if len(o) != (2 if read else 3):
            return None
        x = 0x52 ^ mc ^ (ckt & 0xC0) ^ (o[2] if len(o) == 3 else 0)
        if ck6(x) != ckt & 0x3F:
            return None
        typ = ckt >> 6
        if typ != (2 if self.state == 3 else 0):
            return None
        ch, addr = mc >> 5 & 3, mc & 31
        od = None
        cmd = None
        if read:
            od = self.page[addr] if ch == 1 and addr < 16 else 0
        elif ch == 1:
            if addr == 0:
                cmd = o[2]
            elif addr in (1, 4, 9, 10, 11):
                self.page[addr] = o[2]
        ans = [] if od is None else [od]
        status = 0x40 if self.pd is None else 0
        if self.state == 3:
            ans.append(self.pd or 0)
        x = 0x52 ^ status
        for a in ans:
            x ^= a
        ans.append(status | ck6(x))
        if cmd is not None:                            # carried out after the answer
            if cmd == 0x97:
                self.state = 1
            elif cmd == 0x9A and self.state == 1:
                self.state = 2
            elif cmd == 0x99 and self.state in (1, 2):
                self.state = 3
            self.told.append(cmd | self.state << 8)
        return ans

    def startup(self, tries=(3, 2, 1)):
        """Wake-up, the rate search with TDMT between attempts, the reads of page 1, then
        MasterIdent, PREOPERATE, the MasterCycleTime and OPERATE."""
        self.wurq()
        for c in tries:
            self.msg(rd(2), com=c)
            if c == self.com:
                break
            self.gap(37 * self.tb(c) + 37 * self.tb(self.com))   # TDMT
        for a in range(1, 14):
            self.msg(rd(a))
        self.msg(wr(0, 0x95))
        self.msg(wr(0, 0x9A))
        self.msg(wr(1, MINCYC[self.com]))
        self.msg(rd(1))
        self.msg(wr(0, 0x99))

    def cycles(self, n, cycle_ns):
        for _ in range(n):
            self.msg(rd(2, 2))
            self.gap(cycle_ns)


def _case(clk_khz, script: Script, echo=True, ctx=0, pins=(0, 1, 2)):
    t0 = 2000                                          # the model's first tick of the script
    at = [t0 + round(ns * clk_khz / 1e6) for ns, _ in script.pushes]
    pd = [v for _, v in script.pushes]

    def factory():
        m = IolMaster(pins[0], pins[1], pins[2], 1e6 / clk_khz, script.com, script.steps, echo=echo)
        host = HostFeed({ctx: pd}, gap=max([200] + [b - a for a, b in zip(at, at[1:])]), drain=[ctx],
                        poll=200, start=at[0] if at else 0)

        def check(board, h):
            m.finish()
            errs = []
            if m.answers != script.want:
                bad = [(i, a, w) for i, (a, w) in enumerate(zip(m.answers, script.want)) if a != w]
                errs.append(f"{len(bad)} answers differ, first: message {bad[0][0]} got "
                            f"{bad[0][1]} want {bad[0][2]}")
            if h.received[ctx] != script.told:
                errs.append(f"told {[hex(x) for x in h.received[ctx]]}, want {[hex(x) for x in script.told]}")
            return errs + board.errors()
        return Board(m, host), host, check
    ticks = int(IolMaster(0, 1, 2, 1e6 / clk_khz, script.com, script.steps).length) + 2000
    return ticks, factory


def _c(equ, clk_khz, script, **kw):
    ticks, factory = _case(clk_khz, script, **kw)
    return equ, ticks, factory


def _main():
    """The defaults: COM2 at 25 MHz. The rate search (COM3 unanswered), startup, then OPERATE
    with the host's Process Data, 5Ah before startup and A5h during the cycles."""
    s = Script(2)
    s.push_pd(0x5A, before=True)
    s.startup()
    s.cycles(2, 3e6)
    s.push_pd(0xA5)
    s.cycles(3, 3e6)
    return s


def _com3():
    s = Script(3)
    s.push_pd(0x3C, before=True)
    s.startup()
    s.cycles(6, 0.5e6)
    return s


def _errors():
    """COM2 at 8 MHz, after the wake-up: a checksum error, the wrong M-sequence type, a
    message of one octet, one of four, a write to a read-only address, reads of page 2 and
    of the diagnosis channel; each unanswered or answered as the specification says."""
    s = Script(2)
    s.wurq()
    bad = rd(2)
    bad[1] ^= 1
    s.msg(bad)                                         # checksum error
    s.gap(1e6)
    s.msg(rd(2, 2))                                    # TYPE_2_1 in STARTUP
    s.gap(1e6)
    s.msg(rd(2)[:1], raw=True)                         # one octet
    s.gap(1e6)
    s.msg(wr(1, 0x20) + [0x00], raw=True)              # four
    s.gap(1e6)
    s.msg(wr(2, 0x33))                                 # MinCycleTime is read only
    s.msg(rd(2))
    s.msg(rd(0x10))                                    # page 2: 0
    s.msg(rd(3, 0, ch=2))                              # diagnosis: 0
    s.msg(wr(9, 0x77))                                 # DeviceID 1 is R/W
    s.msg(rd(9))
    return s


def _fallback():
    """COM1 at 4 MHz: found after COM3 and COM2; OPERATE, then Fallback, still answered 3
    cycles later, unanswered after 460 ms (SIO); a wake-up with no message for 200 ms
    (TDSIO): unanswered again; a wake-up and startup."""
    s = Script(1)
    s.push_pd(0x81, before=True)
    s.startup()
    s.cycles(2, 20e6)
    s.msg(wr(0, 0x5A, 2))
    s.gap(60e6)
    s.msg(rd(2, 2))                                    # 3 cycles later: still answered
    s.lapse(460e6)
    s.msg(rd(2, 2))
    s.msg(rd(2))
    s.wurq()
    s.lapse(200e6)                                     # TDSIO 150 ms, looked at every 16 ms
    s.msg(rd(2))
    s.wurq()
    s.msg(rd(2))
    return s


def _ctx3():
    """Context 3, RX, TX and EN on pins 5, 6, 7 at 33.333 MHz, COM2; no Process Data from the
    host: PD status invalid in every answer; no echo on RX."""
    s = Script(2)
    s.startup(tries=(2,))
    s.cycles(3, 2e6)
    return s


# One case to a line: (parameters, ticks, factory).
CASES = {
    "iol_startup_25mhz": _c({}, 25000, _main()),
    "iol_com3_50mhz": _c({"CLK_KHZ": 50000, "COM": 3}, 50000, _com3()),
    "iol_errors_8mhz": _c({"CLK_KHZ": 8000}, 8000, _errors(), echo=False),
    "iol_fallback_com1_4mhz": _c({"CLK_KHZ": 4000, "COM": 1}, 4000, _fallback()),
    "iol_ctx3_33mhz": _c({"CLK_KHZ": 33333, "CTX": 3, "PIN_RX": 5, "PIN_TX": 6, "PIN_EN": 7}, 33333,
                         _ctx3(), echo=False, ctx=3, pins=(5, 6, 7)),
}
