"""swddebug.py against a model of the RP2040's two debug ports and cores, on the level of DP and AP accesses. How swd_idcode puts such
accesses on the wire is test_swdbench.py's and the firmware's own tests' subject.

    python -m pytest -q test_swddebug.py"""
import swddebug as s
import pytest
from swdbench import RP2040_DPIDR


WATCHDOG = (0x40058000, 1 << 31)


class Core:
    """The few Armv6-M instructions of CODE, and the debug registers."""
    def __init__(self, mem, fault):
        self.r, self.mem, self.fault, self.halted, self.dfsr, self.dcrdr, self.z = [7] * 13 + [0x20042000, 1, 0x10001234, 1 << 24], mem, fault, False, 0, 0, 0
        self.own = True                                                                   # still in a program of its own, which is not modelled
        self.was_reset = self.ours_let_go = False

    def reset(self):
        self.own, self.was_reset, self.dfsr = True, True, 0
        self.halted = self.fault == "halted by the reset"
        self.r[15] = 0x10001234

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
        if a == s.DHCSR:
            new, self.was_reset = self.was_reset, False
            return s.S_REGRDY | (s.S_HALT if self.halted else 0) | (s.S_RESET if new else 0)
        return self.dcrdr if a == s.DCRDR else self.dfsr if a == s.DFSR else self.mem.get(a, 0)

    def write(self, a, v):
        if a == s.DHCSR:
            assert v >> 16 == 0xA05F
            if v & s.STEP: assert self.halted; self.one(); self.one() if self.fault == "two steps" else None
            else:
                self.halted = bool(v & s.HALT) and self.fault != "no halt"; self.dfsr |= self.halted
                self.ours_let_go |= not v & s.DEBUGEN and not self.own            # nobody looks after it any more, and it runs our program
        elif a == s.DFSR: self.dfsr &= ~v
        elif a == s.DCRDR: self.dcrdr = v
        elif a == s.DCRSR:
            n = v & 31
            if v >> 16: self.r[n] = self.dcrdr; self.own &= n != 15
            else: self.dcrdr = self.r[n]
        else: self.mem[a] = v


class Link(s.Debugger):
    def __init__(self, faults=(None, None), together=False, lost=None, resets=True):
        self.lost, self.resets, self.n = lost, resets, 0                                  # lost(access, core): that port does not answer
        self.lines, self.host, self.writes, mem = [], None, [], {}
        self.say, self.cores, self.sel, self.tar, self.rd, self.together = self.lines.append, [Core(mem, f) for f in faults], None, 0, 0, together

    def setup(self): pass

    def xfer(self, cmd, data=None, timeout_ms=0):
        ap, rnw, a = cmd >> 1 & 1, cmd >> 2 & 1, (cmd >> 3 & 3) << 2
        if cmd >> 30 & 1: self.sel = s.CORES.index(data); return 0, 0
        self.n += 1
        if self.lost and self.lost(self.n, self.sel): raise s.Fail("no reply")
        for c in self.cores: c.tick(997)
        c = self.cores[self.sel]
        if not ap: return 1, 0 if not rnw else {0: RP2040_DPIDR, 4: 0xF0000000, 12: self.rd}[a]
        if rnw: self.rd = c.read(self.tar)
        elif a == 4: self.tar = data
        elif a == 12:
            self.writes.append((self.tar, data))
            if (self.tar, data) == WATCHDOG: [x.reset() for x in self.cores if self.resets]
            else: c.write(self.tar, data)
            if self.together and self.tar == s.DHCSR: self.cores[1 - self.sel].halted = c.halted
        return 1, 0


def test_both_cores_are_debugged_and_reset():
    d = Link(); regs = s.run(link=d, out=d.lines.append, seed=5)
    assert s.PASSED, d.lines
    assert [r[15] for r in regs] == [0x10001234] * 2 and d.writes[-3:] == [WATCHDOG] + [(s.DHCSR, s.KEY)] * 2 and d.writes.count(WATCHDOG) == 1
    assert d.lines[-3:] == ["swd: core 0 has been reset, and is running", "swd: core 1 has been reset, and is running",
                            "swd: PASS: both cores halted, read, stepped, stopped at a breakpoint and let go"]
    assert not any(c.ours_let_go for c in d.cores)


@pytest.mark.parametrize("faults,together,says", [
    ((None, "no halt"), False, "core 1: it does not halt"), (("two steps", None), False, "core 0, step 1: address"),
    ((None, "no breakpoint"), False, "core 1: it does not reach the breakpoint"), ((None, None), True, "halted")])
def test_a_core_that_does_not_do_as_told_fails(faults, together, says):
    d = Link(faults, together); s.run(link=d, out=d.lines.append)
    assert not s.PASSED and any("FAIL" in x and says in x for x in d.lines), d.lines
    assert d.writes.count(WATCHDOG) == 1 and all(c.own and not c.halted for c in d.cores)       # and its own program is back
    assert d.lines[-1] == "swd: FAIL"


def test_the_first_error_is_kept_when_the_link_is_lost():
    """No port answers from some access on: nothing can be reset, and the result says what to do."""
    d = Link(lost=lambda n, core: n > 300); s.run(link=d, out=d.lines.append)
    fail = next(x for x in d.lines if "FAIL" in x)
    assert not s.PASSED and fail == "swd: FAIL  no reply" and WATCHDOG not in d.writes
    assert any("take its power away" in x for x in d.lines) and d.lines[-1].endswith("not seen to restart")


def test_one_port_is_enough_for_the_reset():
    d = Link(lost=lambda n, core: n > 300 and core == 0); s.run(link=d, out=d.lines.append)
    assert not s.PASSED and d.writes.count(WATCHDOG) == 1 and all(c.own for c in d.cores)
    assert any("core 0 after the reset: not known" in x for x in d.lines)
    assert "swd: core 1 has been reset, and is running" in d.lines and d.lines[-1].endswith("not seen to restart")


@pytest.mark.parametrize("faults", [(None, None), ("two steps", None)])
def test_a_reset_that_does_nothing_fails_the_run(faults):
    """Also where all the debugging went right. And a core with our program in it is left halted."""
    d = Link(faults, resets=False); regs = s.run(link=d, out=d.lines.append)
    assert not s.PASSED and regs is None and not any("PASS" in x for x in d.lines)
    assert WATCHDOG in d.writes and d.lines[-1] == "swd: FAIL; the target was not seen to restart"
    assert sum("shows no reset, and is halted" in x for x in d.lines) == 2
    assert all(c.halted and not c.ours_let_go for c in d.cores) and not d.cores[0].own


@pytest.mark.parametrize("core", [0, 1])
def test_one_core_that_was_not_reset_fails_the_run(core):
    d = Link(); d.cores[core].reset = lambda: None; s.run(link=d, out=d.lines.append)
    assert not s.PASSED and d.lines[-1] == "swd: FAIL; the target was not seen to restart"
    assert d.cores[core].halted and not d.cores[core].ours_let_go and not d.cores[1 - core].halted


def test_a_link_that_is_lost_after_the_reset_fails_the_run():
    """Everything before went right, and nobody saw the cores start again."""
    d = Link(lost=lambda n, core: WATCHDOG in d.writes); s.run(link=d, out=d.lines.append)
    assert not s.PASSED and d.lines[-1] == "swd: FAIL; the target was not seen to restart"
    assert sum("after the reset: not known (no reply)" in x for x in d.lines) == 2


class Host:
    def __init__(self, fails=None): self.fails, self.stopped = fails, 0

    def stop(self):
        self.stopped += 1
        if self.fails == "stop": raise OSError("no answer")

    def status(self): return {"running": self.fails == "runs on"}


@pytest.mark.parametrize("fails", ["stop", "runs on"])
def test_a_chip_that_is_not_stopped_fails_the_run(fails):
    d = Link(); d.host = Host(fails); regs = s.run(link=d, out=d.lines.append)
    assert not s.PASSED and regs is None and d.lines[-1] == "swd: FAIL; the chip was not stopped" and not any("PASS" in x for x in d.lines)
    d = Link(); d.host = Host(); s.run(link=d, out=d.lines.append)
    assert s.PASSED and d.host.stopped == 1 and "PASS" in d.lines[-1]


def test_every_error_is_said_and_the_first_one_raised():
    """The step, the recovery and the shutdown all fail, each in its own way."""
    def step(): d.say = None; raise ZeroDivisionError("the step")                          # (recover() says what it finds)
    d = Link(); d.step, d.host = step, Host("stop"); say = d.lines.append
    with pytest.raises(ZeroDivisionError, match="the step"): s.run(link=d, out=say)
    at = [next(i for i, x in enumerate(d.lines) if t in x) for t in ("the step", "could not be reset", "no answer")]
    assert at == sorted(at) and not s.PASSED and d.lines[-1] == "swd: FAIL; the target was not seen to restart; the chip was not stopped"


def test_a_pass_does_not_outlive_its_run():
    d = Link(); s.run(link=d, out=d.lines.append); assert s.PASSED
    d = Link(); d.setup = lambda: 1 // 0
    with pytest.raises(ZeroDivisionError): s.run(link=d, out=d.lines.append)
    assert not s.PASSED


def test_a_core_that_the_reset_leaves_halted_is_let_go():
    d = Link(("halted by the reset", None)); s.run(link=d, out=d.lines.append)
    assert s.PASSED and not d.cores[0].halted and d.lines[-3] == "swd: core 0 has been reset, and is running"


def test_any_other_error_is_cleaned_up_after_and_raised():
    d = Link(); d.step = lambda: 1 // 0
    with pytest.raises(ZeroDivisionError): s.run(link=d, out=d.lines.append)
    assert WATCHDOG in d.writes and all(c.own for c in d.cores) and any("ZeroDivisionError" in x for x in d.lines)


def test_an_untouched_target_is_not_reset():
    d = Link(lost=lambda n, core: True); s.run(link=d, out=d.lines.append)
    assert not s.PASSED and not d.writes and d.lines[-1] == "swd: FAIL"


def test_a_chip_that_does_not_stop_does_not_hide_the_first_error():
    d = Link(("two steps", None)); d.host = type("Host", (), {"stop": lambda self: 1 // 0})(); s.run(link=d, out=d.lines.append)
    assert any("core 0, step 1" in x for x in d.lines) and any("the chip was not stopped" in x for x in d.lines)
