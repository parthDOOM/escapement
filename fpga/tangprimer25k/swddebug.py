"""Debugging both cores of an RP2040 through the chip: firmware/swd_idcode.asm at 25 MHz, unchanged, and swdbench.py's wiring.

    import swddebug; swddebug.run(seed=1)          (.\\bench.ps1 swddebug)

On each core in turn (Armv6-M Architecture Reference Manual, C1; RP2040 datasheet, 2.3.4 and 2.4.2):
  1. halts whatever it runs, reads r0 to r15 and xPSR, and lets it go on
  2. halts it again, writes CODE into its RAM and steps through one round of the loop: the address, r0 and the counter after each step
  3. lets it run to the breakpoint, with a count drawn for this run
Then both cores count at once, and each is halted while the other goes on. At the end the RP2040 is asked to reset itself, and each core is
read again: it says whether it has been reset since it was last read. After an error the same is tried over whichever port still answers. Both are
halted while that is asked, and a core that has not been reset stays so: the program in it may be ours, or half ours. PASSED, and the word PASS,
only if the steps went right, both cores were seen to start again and the chip was stopped.
Every access is a DP or AP read or write that the Pico W asks the chip for, some 35 ms each over the bring-up's host link."""
import swdbench
from bringup import Fail
from swdbench import AP_RD, AP_WR, DP_RD, DP_WR

CORES = (0x01002927, 0x11002927)                   # TARGETSEL
DHCSR, DCRSR, DCRDR, DFSR = 0xE000EDF0, 0xE000EDF4, 0xE000EDF8, 0xE000ED30
KEY, DEBUGEN, HALT, STEP, MASKINTS = 0xA05F0000, 1, 2, 4, 8
S_REGRDY, S_HALT, S_RESET, BKPT = 1 << 16, 1 << 17, 1 << 25, 2
PC, XPSR = 15, 16
RAM = (0x20040000, 0x20041000)                     # a bank of 4 KB for each core
COUNT = 0x100                                      # the counter, from there
CODE = (0x2000,                                    # 00       movs r0, #0
        0x3001,                                    # 02 loop: adds r0, #1
        0x6008,                                    # 04       str  r0, [r1]
        0x4290,                                    # 06       cmp  r0, r2
        0xD1FB,                                    # 08       bne  loop
        0xBE00,                                    # 0a       bkpt
        0xE7FE, 0)
STEPS = ((0x2, 0, None), (0x4, 1, None), (0x6, 1, 1), (0x8, 1, 1), (0x2, 1, 1), (0x4, 2, 1))     # address, r0, counter after each


class Debugger(swdbench.SwdBench):
    core = None; touched = False                   # has a core been halted

    def ok(self, cmd, data=None):
        st, v = self.xfer(cmd, data)
        if st & 0xF != 1: raise Fail("core %s: command 0x%x: status 0x%x" % (self.core, cmd, st))
        return v

    def select_core(self, k):                      # the DP that is not selected keeps its state, and its core goes on
        if k == self.core: return
        self.core = k; self.xfer(swdbench.WAKE | DP_WR[0xC], CORES[k]); v = self.ok(DP_RD[0])
        if v != swdbench.RP2040_DPIDR: raise Fail("core %d: DPIDR 0x%08x" % (k, v))
        self.ok(DP_WR[0], 0x1E); self.ok(DP_WR[8], 0); self.ok(DP_WR[4], 0x50000000)
        if self.ok(DP_RD[4]) & 0xA0000000 != 0xA0000000: raise Fail("core %d: no power-up" % k)
        self.ok(AP_WR[0], 0xA2000002)

    def read(self, a):
        self.ok(AP_WR[4], a); self.ok(AP_RD[0xC]); return self.ok(DP_RD[0xC])

    def write(self, a, v):
        self.ok(AP_WR[4], a); self.ok(AP_WR[0xC], v)

    def until(self, bit, what):
        for _ in range(50):
            v = self.read(DHCSR)
            if v & bit: return v
        raise Fail("core %d: %s: DHCSR 0x%08x" % (self.core, what, v))

    def halt(self): self.touched = True; self.write(DHCSR, KEY | DEBUGEN | HALT); self.until(S_HALT, "it does not halt")

    def go(self):
        self.write(DHCSR, KEY | DEBUGEN | MASKINTS)
        return self.read(DHCSR)

    def step(self):
        self.write(DHCSR, KEY | DEBUGEN | STEP | MASKINTS); self.until(S_HALT, "no end of a step")

    def reg(self, n): self.write(DCRSR, n); self.until(S_REGRDY, "no register"); return self.read(DCRDR)

    def set_reg(self, n, v): self.write(DCRDR, v); self.write(DCRSR, 1 << 16 | n); self.until(S_REGRDY, "no register")


def expect(what, got, want):
    if got != want: raise Fail("%s: 0x%x, not 0x%x" % (what, got, want))


def look(d, k):                                    # the target's own program, halted, read and let go
    d.select_core(k); d.halt(); r = [d.reg(n) for n in range(17)]
    expect("core %d: a second read of its address" % k, d.reg(PC), r[PC])
    d.write(DHCSR, KEY | DEBUGEN); expect("core %d: halted after it was let go" % k, d.read(DHCSR) & S_HALT, 0)
    d.say("swd: core %d halted at 0x%08x, sp 0x%08x, xPSR 0x%08x; read, and let go" % (k, r[PC], r[13], r[XPSR])); return r


def load(d, k, count):
    a = RAM[k]; d.select_core(k); d.halt(); d.write(DHCSR, KEY | DEBUGEN | HALT | MASKINTS)
    for i in range(0, len(CODE), 2):
        w = CODE[i] | CODE[i + 1] << 16; d.write(a + 2 * i, w); expect("core %d: its RAM" % k, d.read(a + 2 * i), w)
    d.write(a + COUNT, 0)
    for n, v in ((1, a + COUNT), (2, count), (XPSR, 1 << 24), (PC, a)): d.set_reg(n, v)


def program(d, k, count):                          # steps, then runs to the breakpoint
    a = RAM[k]; load(d, k, count)
    for i, (pc, r0, mem) in enumerate(STEPS):
        d.step(); expect("core %d, step %d: address" % (k, i + 1), d.reg(PC), a + pc); expect("core %d, step %d: r0" % (k, i + 1), d.reg(0), r0)
        if mem is not None: expect("core %d, step %d: counter" % (k, i + 1), d.read(a + COUNT), mem)
    d.write(DFSR, 0x1F); d.go(); d.until(S_HALT, "it does not reach the breakpoint")
    expect("core %d: stopped by" % k, d.read(DFSR) & 0x1F, BKPT); expect("core %d: at" % k, d.reg(PC), a + 0xA)
    expect("core %d: r0" % k, d.reg(0), count); expect("core %d: counter" % k, d.read(a + COUNT), count)
    d.say("swd: core %d: a program written into its RAM, %d steps as they should be, then to the breakpoint after %d rounds" % (k, len(STEPS), count))


def apart(d):                                      # both count without end; one is halted, the other goes on
    for k in (0, 1): load(d, k, 0); d.go()
    for k in (0, 1):
        d.select_core(k); d.halt(); a, b = [[d.read(RAM[c] + COUNT) for c in (0, 1)] for _ in range(2)]
        if a[k] != b[k] or a[1 - k] == b[1 - k]: raise Fail("core %d halted: counters %r, then %r" % (k, a, b))
        d.say("swd: core %d halted at %d; core %d counts on, from %d to %d" % (k, a[k], 1 - k, a[1 - k], b[1 - k])); d.go()


def watchdog(d): d.write(0x40010008, 0x1FFFC); d.write(0x40058000, 1 << 31)      # everything but the oscillators


def reset(d):
    for k in (0, 1): d.select_core(k); d.halt()
    watchdog(d); return restarted(d)


def restarted(d):                                  # what each core says after the reset was asked for; True if both started again
    good = 0
    for k in (0, 1):
        try:
            d.core = None; d.select_core(k); v = d.read(DHCSR); new = v & S_RESET
            if new: d.write(DHCSR, KEY); v = d.read(DHCSR)                       # its own program again: let go, and no longer debugged
            good += bool(new and not v & S_HALT); d.say("swd: core %d %s, and is %s" % (k, "has been reset" if new else "shows no reset", "halted" if v & S_HALT else "running"))
        except Exception as x: d.say("swd: core %d after the reset: not known (%s)" % (k, x))
    return good == 2


def recover(d):
    for k in (0, 1):                               # first no core may run on in a program that is half ours
        try: d.core = None; d.select_core(k); d.write(DHCSR, KEY | DEBUGEN | HALT | MASKINTS); d.read(DHCSR)
        except Exception as x: d.say("swd: core %d cannot be halted (%s)" % (k, x))
    for k in (0, 1):
        try: d.core = None; d.select_core(k); watchdog(d); break
        except Exception as x: d.say("swd: no reset over core %d's port (%s)" % (k, x))
    else: d.say("swd: the target was not reset: take its power away before it is used again"); return False
    return restarted(d)


PASSED = False


def run(bundles="bundles", io=None, out=print, seed=1, link=None):
    global PASSED
    PASSED = False; import random; random.seed(seed)
    if io is None and link is None: import barepico; io = barepico.open_io(sys_hz=swdbench.SYS_HZ)
    d = link or Debugger(io, bundles, out); first = regs = None; back = stopped = True
    try:
        d.setup(); regs = [look(d, k) for k in (0, 1)]
        for k in (0, 1): program(d, k, random.randrange(3, 10000))
        apart(d); back = reset(d)
    except (Exception, KeyboardInterrupt) as x:
        first = x; out("swd: FAIL  %s" % (x if isinstance(x, Fail) else repr(x)))
        try: back = recover(d) if d.touched else True
        except Exception as y: back = False; out("swd: and the target could not be reset (%r)" % y)
    try:
        if d.host is not None:
            d.host.stop()
            if d.host.status()["running"]: raise Fail("it still runs")
    except Exception as x: stopped = False; out("swd: the chip was not stopped (%r)" % x)
    PASSED = first is None and back and stopped
    out("swd: %s%s%s" % ("PASS: both cores halted, read, stepped, stopped at a breakpoint and let go" if PASSED else "FAIL",
                         "" if back else "; the target was not seen to restart", "" if stopped else "; the chip was not stopped"))
    if first is not None and not isinstance(first, Fail): raise first
    return regs if PASSED else None
