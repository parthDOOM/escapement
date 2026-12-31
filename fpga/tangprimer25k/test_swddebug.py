"""swddebug.py against a model of the RP2040's two debug ports and cores, on the level of DP and AP accesses. How swd_idcode puts such
accesses on the wire is test_swdbench.py's and the firmware's own tests' subject.

    python -m pytest -q test_swddebug.py"""
import swddebug as s
import pytest
from swdbench import RP2040_DPIDR


class Core:
    """The few Armv6-M instructions of CODE, and the debug registers."""
    def __init__(self, mem, fault):
        self.r, self.mem, self.fault, self.halted, self.dfsr, self.dcrdr, self.z = [7] * 13 + [0x20042000, 1, 0x10001234, 1 << 24], mem, fault, False, 0, 0, 0
        self.own = True                                                                   # still in a program of its own, which is not modelled

    def one(self):
        pc = self.r[15]; op = self.mem.get(pc & ~3, 0) >> 8 * (pc & 2) & 0xFFFF; nxt = pc + 2; r = self.r
        if op == 0x2000: r[0] = 0
        elif op == 0x3001: r[0] = r[0] + 1 & 0xFFFFFFFF
        elif op == 0x6008: self.mem[r[1]] = r[0]
        elif op == 0x4290: self.z = r[0] == r[2]
        elif op == 0xD1FB: nxt = nxt if self.z else pc - 6
        elif op == 0xBE00:
            if self.fault != "no breakpoint": self.halted, self.dfsr, nxt = True, self.dfsr | 2, pc
        else: assert op == 0xE7FE, hex(op); nxt = pc
        r[15] = nxt

    def tick(self, n):
        for _ in range(n):
            if self.halted or self.own: return
            self.one()

    def read(self, a):
        if a == s.DHCSR: return s.S_REGRDY | (s.S_HALT if self.halted else 0)
        return self.dcrdr if a == s.DCRDR else self.dfsr if a == s.DFSR else self.mem.get(a, 0)

    def write(self, a, v):
        if a == s.DHCSR:
            assert v >> 16 == 0xA05F
            if v & s.STEP: assert self.halted; self.one(); self.one() if self.fault == "two steps" else None
            else: self.halted = bool(v & s.HALT) and self.fault != "no halt"; self.dfsr |= self.halted
        elif a == s.DFSR: self.dfsr &= ~v
        elif a == s.DCRDR: self.dcrdr = v
        elif a == s.DCRSR:
            n = v & 31
            if v >> 16: self.r[n] = self.dcrdr; self.own &= n != 15
            else: self.dcrdr = self.r[n]
        else: self.mem[a] = v


class Link(s.Debugger):
    def __init__(self, faults=(None, None), together=False):
        self.lines, self.host, self.writes, mem = [], None, [], {}
        self.say, self.cores, self.sel, self.tar, self.rd, self.together = self.lines.append, [Core(mem, f) for f in faults], None, 0, 0, together

    def setup(self): pass

    def xfer(self, cmd, data=None, timeout_ms=0):
        ap, rnw, a = cmd >> 1 & 1, cmd >> 2 & 1, (cmd >> 3 & 3) << 2
        if cmd >> 30 & 1: self.sel = s.CORES.index(data); return 0, 0
        for c in self.cores: c.tick(997)
        c = self.cores[self.sel]
        if not ap: return 1, 0 if not rnw else {0: RP2040_DPIDR, 4: 0xF0000000, 12: self.rd}[a]
        if rnw: self.rd = c.read(self.tar)
        elif a == 4: self.tar = data
        elif a == 12:
            self.writes.append((self.tar, data)); c.write(self.tar, data)
            if self.together and self.tar == s.DHCSR: self.cores[1 - self.sel].halted = c.halted
        return 1, 0


def test_both_cores_are_debugged_and_reset():
    d = Link(); regs = s.run(link=d, out=d.lines.append, seed=5)
    assert s.PASSED, d.lines
    assert [r[15] for r in regs] == [0x10001234] * 2 and d.writes[-1] == (0x40058000, 1 << 31)
    assert all((s.DHCSR, s.KEY) in d.writes for _ in s.CORES)


@pytest.mark.parametrize("faults,together,says", [
    ((None, "no halt"), False, "core 1: it does not halt"), (("two steps", None), False, "core 0, step 1: address"),
    ((None, "no breakpoint"), False, "core 1: it does not reach the breakpoint"), ((None, None), True, "halted")])
def test_a_core_that_does_not_do_as_told_fails(faults, together, says):
    d = Link(faults, together); s.run(link=d, out=d.lines.append)
    assert not s.PASSED and any("FAIL" in x and says in x for x in d.lines), d.lines
