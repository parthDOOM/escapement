"""The puzzle chip on the bench (README.md, "The puzzle chip"): firmware 91 emulates the chip
of the 2026 ASIC reverse-engineering puzzle, and here the Pico is the puzzle's tester. It
plays the puzzle chip's clock, reset, enable and data into the chip and reads its byte and
success output just before every rising edge, as the reference model says they must be.

    import puzzlebench; puzzlebench.run()            (.\\bench.ps1 puzzle)

Pins (the firmware's, through the bring-up wiring): the puzzle's clk, rst_n, enable and I
are bank B inputs 0 to 3, ui_in[3] to ui_in[6] (GP4 to GP7); success is bank B output 4,
uo_out[7] (GP17); O[7:0] is uio[7:0], driven by the chip. ui_in[0] (CS_n) stays high, so
the host link is idle while the puzzle runs.

For each image in puzzle/ (puzzle_bundles.py: net_589 taken as 0, then as 1):
  1. load it and START; the puzzle's clk and rst_n start low
  2. every sequence of seqs.jsonl, each after two periods of reset (they run back to back,
     and the model starts each from reset): in each clock period the inputs change with clk
     low, O and success are read after the low phase, then clk rises for the high phase.
     From the second rising edge on, what was read must be what the model says ("exp0", or
     "exp1" for the net_589 = 1 image where it differs)
  3. the control: on every sequence where net_589's value changes the reply, the chip must
     show its own image's value and not the other's
  4. after the sequences: no context faulted, every context's smallest lead at or above its
     certificate's bound, the proof tripwires clear
  5. the clock as played: its shortest low phase, high phase and period, measured by the
     Pico, must be no shorter than the firmware's rating, or the run proves nothing
The observations are printed as "puzzle-obs" lines, for puzzle_bundles.py judge on the laptop.
"""
import gc
import json

import barepico
import bringup
from bringup import Fail, P

SYS_HZ = 125_000_000
F_CHIP = 25_000_000
CS = 0x01                      # ui_in[0] CS_n high: the host link idle
CLK, SHIFT = 0x08, 4           # puzzle clk on ui_in[3]; rst_n, enable, I on ui_in[4..6]
PREFIX = "00"                  # two periods with rst_n low before every sequence
OBS = "puzzle-obs "            # the console lines that carry the observations


class PuzzleBench:
    def __init__(self, io, d="puzzle", out=print, low_us=40, high_us=20):
        self.io, self.dir, self.say = io, d, out
        self.low_us, self.high_us = low_us, high_us
        self.b = bringup.Bringup(io, d, out=out, proof=None)
        self.host = None

    def setup(self):
        io = self.io
        io.select()
        hz = io.set_clock(F_CHIP)
        if hz != F_CHIP:
            raise Fail("the clock PWM makes %s Hz, not 25 MHz (open_io(sys_hz=%d))" % (hz, SYS_HZ))
        io.reset(True)
        io.sleep_ms(2)
        io.reset(False)
        io.sleep_ms(2)
        self.b.connect()
        self.host = h = self.b.host
        st = h.status()
        if st["version"] < P.PAGES_VERSION or st["running"]:
            raise Fail("status after reset: %r; run the bring-up first (.\\bench.ps1 bringup)" % st)
        self.say("puzzle: chip at %.3f MHz; clock played low %d us, high %d us" % (
            hz / 1e6, self.low_us, self.high_us))

    def play(self, seq):
        """One sequence, after two periods of reset (the sequences run back to back on one
        START, and the model starts each from reset): returns (observed hex from the
        sequence's second rising edge on, shortest low, high and period in us)."""
        seq = PREFIX + seq
        io, plat = self.io, self.io.platform
        wr, rd_uo, rd_uio = plat.write_ui_in_byte, plat.read_uo_out_byte, plat.read_uio_byte
        now, diff = io.ticks_us, io.ticks_diff
        lo_us, hi_us = self.low_us, self.high_us
        obs = []
        lo_min = hi_min = per_min = 1 << 30
        t_rise = None
        for k in range(len(seq)):
            v = CS | (int(seq[k]) << SHIFT)
            wr(v)                                 # clk falls; this period's inputs
            t_fall = now()
            if t_rise is not None:
                hi_min = min(hi_min, diff(t_fall, t_rise))
            while diff(now(), t_fall) < lo_us:
                pass
            o, u = rd_uo(), rd_uio()              # just before the rising edge
            wr(v | CLK)
            t = now()
            lo_min = min(lo_min, diff(t, t_fall))
            if t_rise is not None:
                per_min = min(per_min, diff(t, t_rise))
            t_rise = t
            if k > len(PREFIX):
                obs.append("%02x%x" % (u, (o >> 7) & 1))
            while diff(now(), t_rise) < hi_us:
                pass
        wr(CS | (int(seq[-1]) & 1) << SHIFT)      # clk low, rst_n as it was, enable and I low
        hi_min = min(hi_min, diff(now(), t_rise))
        return "".join(obs), lo_min, hi_min, per_min

    def image(self, fn, log):
        io, h, say = self.io, self.host, self.say
        gc.collect()
        bd = bringup.load_bundle(self.dir + "/" + fn)
        fl = bd["floating"]
        mine, other = ("exp1", "exp0") if fl else ("exp0", "exp1")
        bad = []
        say("puzzle: %s (net_589 = %d)" % (fn, fl))
        io.write_ui(CS)                           # puzzle clk and rst_n low before START
        io.uio_drive(0, 0)
        io.uio_pullups()
        words = list(bd["words"]) + [0] * (256 - len(bd["words"]))
        tape = [0] * 256
        for a, w in bd["tape"].items():
            tape[int(a)] = w
        self.b.load(words, bd["cfg"], tape)
        h.start()
        io.sleep_ms(2)
        runs = passed = ctl = ctl_ok = 0
        lo = hi = per = 1 << 30
        with open(self.dir + "/seqs.jsonl") as f:
            while True:
                line = f.readline()
                if not line:
                    break
                s = json.loads(line)
                want = s.get(mine, s["exp0"])
                obs, a, b, c = self.play(s["seq"])
                lo, hi, per = min(lo, a), min(hi, b), min(per, c)
                runs += 1
                if obs == want:
                    passed += 1
                else:
                    k = 0
                    while k < min(len(obs), len(want)) and obs[k:k + 3] == want[k:k + 3]:
                        k += 3
                    bad.append("%s: before edge %d the chip showed %s, the model %s" % (
                        s["name"], k // 3 + 1, obs[k:k + 3] or "nothing", want[k:k + 3] or "nothing"))
                if "exp1" in s:                   # net_589 changes this reply: the control
                    ctl += 1
                    if obs != s[other]:
                        ctl_ok += 1
                log.write(json.dumps({"image": fn, "name": s["name"], "obs": obs}) + "\n")
                del s, obs, want
                gc.collect()
        sig = self.b.read_sig()
        tw = h.tripwires()
        h.stop()
        io.write_ui(CS)
        say("puzzle:   %d of %d sequences as the model says" % (passed, runs))
        for x in bad[:5]:
            say("puzzle:     " + x)
        say("puzzle:   control: %d of %d sequences whose reply net_589 changes show %d, not %d"
            % (ctl_ok, ctl, fl, 1 - fl))
        if not ctl or ctl_ok != ctl:
            bad.append("control: %d of %d runs told net_589's two values apart" % (ctl_ok, ctl))
        if sig["first_fault"] >> 31:
            bad.append("a context faulted: %s" % bringup._fault(sig["first_fault"]))
        lead, cert_bad = self.b.check_cert(bd, sig)
        say("puzzle:   no fault%s; proof tripwires 0x%03x" % (lead, tw))
        bad += cert_bad
        if tw:
            bad.append("tripwires set: " + "; ".join(P.tripwire_names(tw)))
        r = bd["rated_ticks"]
        us = 1e6 / F_CHIP
        say("puzzle:   clock as played: shortest low %d us, high %d us, period %d us (rated "
            "%.2f, %.2f and %.2f us)" % (lo, hi, per, r["low"] * us, r["high"] * us, r["period"] * us))
        if lo < r["low"] * us or hi < r["high"] * us or per < r["period"] * us:
            bad.append("the clock as played was faster than the firmware's rating")
        log.write(json.dumps({"image": fn, "timing_us": {"low": lo, "high": hi, "period": per}}) + "\n")
        return bad


class _Obs:
    """The observations, one JSON line each, printed with a prefix between sequences (never
    while the clock plays): the Pico's flash has no room for them, the laptop keeps the
    console log, and puzzle_bundles.py judge reads the prefixed lines from it."""

    def __init__(self, out):
        self.out = out

    def write(self, line):
        self.out(OBS + line.rstrip("\n"))


def run(d="puzzle", io=None, out=print, low_us=40, high_us=20):
    """Both images through every sequence: prints each check and a verdict; returns the
    failures (an empty list when the chip was the model throughout), or None if the bench
    could not start."""
    if io is None:
        io = barepico.open_io(sys_hz=SYS_HZ)
    s = PuzzleBench(io, d, out, low_us, high_us)
    files = [f for f in ("puzzle_chip.json", "puzzle_chip_float1.json")
             if f in bringup._bundle_files(d)]
    if len(files) != 2:
        out("puzzle: FAIL  '%s' needs puzzle_chip.json and puzzle_chip_float1.json "
            "(puzzle_bundles.py, then .\\bench.ps1 puzzle)" % d)
        return None
    try:
        s.setup()
    except Fail as x:
        out("puzzle: FAIL  %s" % x)
        return None
    fails = []
    log = _Obs(out)
    for fn in files:
        try:
            bad = s.image(fn, log)
        except Fail as x:
            bad = [str(x)]
            s.host.stop()
        out("puzzle: %s  %s%s" % ("FAIL" if bad else "PASS", fn, ": " + "; ".join(bad) if bad else ""))
        fails += [fn + ": " + x for x in bad]
    io.write_ui(CS)
    io.uio_pullups()
    out("puzzle: %s" % ("PASS: the chip was the puzzle's chip, as the model says, before every "
                        "rising edge of every sequence, with net_589 at 0 and at 1" if not fails else
                        "FAIL (%d)" % len(fails)))
    return fails
