"""Probing a device (README.md): the chip asks an I2C target what timing it accepts. The
Pico W's half; probe_bundles.py is the laptop's.

    import probebench; probebench.run("pio")          (.\\bench.ps1 probe pio)
    import probebench; probebench.run("ssd1306")      (.\\bench.ps1 probe ssd1306)
    import probebench; probebench.run("emu", f_chip=50_000_000)
                                    (.\\bench.ps1 probe emu -Opts "f_chip=50_000_000")

For each probed quantity (escprobe.i2c: SCL low, SCL high, data setup, data hold) the
Pico loads that trial program (probe/<mode>.json), STARTs it, and runs the threshold
search (probesearch.py, escprobe/search.py): every trial PUSHes a command with the value
and POPs whether the address was acknowledged, always after the same value sent to the
control address CONTROL7, which nothing on the bus answers.

  pio       the ground truth (probetarget.py): the Pico's own PIO target at 0x0C, which
            acknowledges only if every SCL low phase of the address lasted at least the
            threshold; it is set to each of `low_ns` in turn and only SCL low is probed.
            The thresholds found must differ by the difference set, to within a tick.
  ssd1306   the display at 0x3C on the same bus: all four quantities.
  eeprom    the same for an AT24C256 at 0x50. The probe writes nothing: it only sends the address.
  emu       the display emulated (escprobe.emulate) by the chip itself, at 0x3D: one image
            holds the probe on context 0 and the emulator on context 1, which reads SCL and
            SDA and acknowledges on uio[7], wired to SDA. Low and hold (no rule) must be
            accepted down to the shortest the probe sends; high and setup are probed with
            the measured window and with it moved by 10 ticks, and the two thresholds must
            differ by 10, to within a tick (emu_checks). Run at the clock the window was
            measured at (f_chip=50_000_000).

Every trial is printed as a "probe-obs" line (mode, value, both acknowledgements), and
each search's result too; probe_bundles.py judge checks them again on the laptop. A search
that found no threshold fails the run: nothing answered at that address (no display on the
bus), or it answered whatever it was sent.
Wiring: the bring-up's; SCL uio[2] (GP19), SDA uio[3] (GP20), with the SSD1306 module on
them (its pull-ups give the bus its rise time; the Pico's alone are slow).
"""
import gc
import json

import barepico
import bringup
import probesearch as search
from bringup import Fail, P

SYS_HZ = 125_000_000
F_CHIP = 25_000_000
# the chip's clock is a whole divider of the Pico's system clock: 50 MHz needs 100 MHz
SYS_FOR = {25_000_000: 125_000_000, 50_000_000: 100_000_000}
CONTROL7 = 0x55                     # an address no device on the bus has
OBS = "probe-obs "
ADDR = {"pio": 0x0C, "ssd1306": 0x3C, "eeprom": 0x50, "emu": 0x3D}


class ProbeBench:
    def __init__(self, io, d="probe", out=print, f_chip=F_CHIP):
        self.io, self.dir, self.say, self.f_chip = io, d, out, f_chip
        self.b = bringup.Bringup(io, d, out=out, proof=None)
        self.host = None
        self.bd = None
        self.mode = None

    def setup(self):
        io = self.io
        io.select()
        hz = io.set_clock(self.f_chip)
        if hz != self.f_chip:
            raise Fail("the clock PWM makes %s Hz, not %s" % (hz, self.f_chip))
        io.reset(True)
        io.sleep_ms(2)
        io.reset(False)
        io.sleep_ms(2)
        self.b.connect()
        self.host = h = self.b.host
        st = h.status()
        if st["version"] < P.PAGES_VERSION or st["running"]:
            raise Fail("status after reset: %r; run the bring-up first" % st)
        io.uio_drive(0, 0)
        io.uio_pullups()

    def load(self, name):
        h = self.host
        if self.mode is not None:
            h.stop()
        gc.collect()
        bd = bringup.load_bundle(self.dir + "/" + name + ".json")
        if not bd["cert"] or [c[1] for c in bd["cert"] if c[1] != "CHECKED"]:
            raise Fail("%s: escert %r" % (name, bd["cert"]))
        mode = bd["mode"]
        tape = [0] * 256
        for a, w in bd["tape"].items():
            tape[int(a)] = w
        self.b.load(list(bd["words"]) + [0] * (256 - len(bd["words"])), bd["cfg"], tape)
        h.start()
        self.io.sleep_ms(2)
        self.bd, self.mode = bd, mode

    def ack(self, addr7, v, timeout_ms=50):
        """One transaction: True if addr7 acknowledged at value v."""
        h, io = self.host, self.io
        h.mbx_push(0, ((addr7 & 0x7F) << 1) | (v << 8))
        t0 = io.ticks_us()
        while True:
            r = h.mbx_pop(0)
            if r is not None:
                return r == 0
            if io.ticks_diff(io.ticks_us(), t0) > timeout_ms * 1000:
                st = h.status()
                raise Fail("no result for %s v=%d within %d ms (status %r)" % (self.mode, v, timeout_ms, st))
            io.sleep_us(200)

    def probe(self, mode, addr7, repeats, set_ns=None, name=None):
        self.load(name or mode)
        bd, out = self.bd, self.say

        def logged(a, v):
            ok = self.ack(a, v)
            out(OBS + json.dumps({"mode": mode, "addr": a, "v": v, "ack": ok}))
            return ok
        try:
            trial = search.AddressedTrial(logged, addr7, CONTROL7, mode)
        except ValueError as x:
            raise Fail(str(x))
        res = search.threshold(trial, 0, (1 << bd["bits"]) - 1, repeats)
        th = res["threshold"]
        ticks = None if th is None else th + bd["offset"]
        sig = self.b.read_sig()
        fault = sig["first_fault"] >> 31
        rec = {"mode": mode, "addr": addr7, "repeats": repeats, "threshold_v": th,
               "ticks": ticks, "ns": None if ticks is None else ticks * 1_000_000_000 // self.f_chip,
               "f_chip": self.f_chip, "set_ns": set_ns,
               "sharp": res["sharp"], "rejected_below_v": res["rejected_below"],
               "reason": res["reason"], "control_acks": trial.control_acks,
               "trials": len(res["log"]) * repeats, "fault": bool(fault)}
        if "emu" in bd:
            rec["rule"] = bd["emu"]["rule"]
            rec["bundle"] = bd["name"]
        out(OBS + json.dumps({"result": rec}))
        out("probe: %-5s at 0x%02x: %s" % (
            mode, addr7, ("%d ticks (%d ns), %s" % (ticks, rec["ns"], "sharp" if res["sharp"] else res["reason"]))
            if ticks is not None else "no threshold: " + res["reason"]))
        return rec

    def measured(self, case):
        self.load("measured-" + case)
        h, io = self.host, self.io
        bd = self.bd
        h.mbx_push(0, bd["command"])
        reply, target, irq = None, [], 0
        start = io.ticks_us()
        while io.ticks_diff(io.ticks_us(), start) < 50_000:
            word = h.mbx_pop(0)
            if word is not None:
                reply = word
            word = h.mbx_pop(1)
            if word is not None:
                target.append(word)
            irq = h.read_dbg(0, 13)
            if irq or (reply is not None and len(target) == 2):
                break
            io.sleep_us(200)
        io.sleep_ms(1)            # let the scheduled release and STOP retire
        sig = self.b.read_sig()
        rec = {"case": case, "reply": reply, "target": target, "irq": irq,
               "fault": sig["first_fault"], "uio": sig["uio"],
               "leads": [[sig["tele"][k] >> 16, bound] for k, _, bound in bd["cert"]],
               "timing": bd["timing"], "source": bd["source"]}
        self.say(OBS + json.dumps({"measured": rec}))
        return rec

    def check_measured_wiring(self):
        io = self.io
        mask = 0xCC
        for drive, expected in ((4, 0x44), (8, 0x88)):
            if io.read_uio() & mask != mask:
                raise Fail("the measured I2C bus must idle high on pins 2, 3, 6 and 7")
            io.uio_drive(drive, 0)
            try:
                io.sleep_ms(2)
                low = ~io.read_uio() & mask
                if low != expected:
                    raise Fail("jumper check with pin mask %02x low: saw %02x, expected %02x"
                               % (drive, low, expected))
            finally:
                io.uio_drive(0, 0)
                io.uio_pullups()
                io.sleep_ms(2)
        self.say("probe: measured I2C jumpers verified on SCL and SDA")


def emu_checks(results, out=print):
    """probe_bundles.emu_checks, on the Pico: no rule, the shortest the probe sends is
    accepted; the measured and moved windows of a quantity differ by the move, +/- 1."""
    bad, by_mode = [], {}
    for r in results:
        if "rule" not in r:
            continue
        if r["rule"] is None:
            if r["reason"] != "accepts lo":
                bad.append("emulator %s, no rule: %s ticks, not the shortest the probe sends" % (r["mode"], r["ticks"]))
        elif r["ticks"] is not None:
            by_mode.setdefault(r["mode"], []).append(r)
    for mode in ("high", "setup"):
        rs = sorted(by_mode.get(mode, []), key=lambda r: r["rule"])
        if len(rs) != 2:
            if [r for r in results if r.get("mode") == mode and r.get("rule")]:
                bad.append("emulator %s: a run found no threshold" % mode)
            continue
        got, want = rs[1]["ticks"] - rs[0]["ticks"], rs[1]["rule"] - rs[0]["rule"]
        out("probe: emulator %s: rules %d and %d -> thresholds %d and %d, %d apart, set %d; the bench adds %d"
            % (mode, rs[0]["rule"], rs[1]["rule"], rs[0]["ticks"], rs[1]["ticks"], got, want, rs[0]["ticks"] - rs[0]["rule"]))
        if abs(got - want) > 1:
            bad.append("emulator %s: thresholds %d ticks apart, set %d" % (mode, got, want))
    return bad


def run(device="pio", modes=None, repeats=5, low_ns=(1200, 600), d="probe", io=None,
        out=print, target=None, f_chip=None):
    """Prints every trial and each search's result; returns the results, or None if the
    bench could not start. `target(low_ns)` makes the ground-truth target (tests pass a
    simulated one; on the bench it is probetarget.Target). `f_chip`: the chip's clock, 25
    or 50 MHz (a tick of 40 or 20 ns); the Pico's system clock follows it (SYS_FOR)."""
    if f_chip is None:
        f_chip = 50_000_000 if device == "measured" else F_CHIP
    if device == "measured" and f_chip != 50_000_000:
        out("probe: FAIL  the measured target requires a 50 MHz core clock")
        return None
    if io is None:
        io = barepico.open_io(sys_hz=SYS_FOR[f_chip])
    s = ProbeBench(io, d, out, f_chip)
    try:
        s.setup()
    except Fail as x:
        out("probe: FAIL  %s" % x)
        return None
    results, fails = [], []
    try:
        if device == "pio":
            if target is None:
                import probetarget
                target = probetarget.Target
            for ns in low_ns:
                t = target(ns)
                t.start()
                out("probe: ground truth, the PIO target acknowledges SCL low >= %d ns" % ns)
                try:
                    r = s.probe("low", ADDR["pio"], repeats, set_ns=ns)
                finally:
                    t.close()
                results.append(r)
            ok = [r for r in results if r["ticks"] is not None and not r["control_acks"]]
            if len(ok) == len(low_ns) == 2:
                want = (low_ns[0] - low_ns[1]) * f_chip // 1_000_000_000
                got = ok[0]["ticks"] - ok[1]["ticks"]
                out("probe: control: the thresholds differ by %d ticks, set %d ticks apart" % (got, want))
                if abs(got - want) > 1:
                    fails.append("the thresholds differ by %d ticks, not %d" % (got, want))
            else:
                fails.append("a ground-truth search found no threshold")
        elif device == "measured":
            s.check_measured_wiring()
            for case in ("late-data", "stretch", "timeout"):
                r = s.measured(case)
                results.append(r)
                expected = (None, [], 0x1EE) if case == "timeout" else (0xA5, [0x405A, 1], 0)
                if (r["reply"], r["target"], r["irq"]) != expected or r["fault"]:
                    fails.append("%s: %r" % (case, r))
        elif device == "emu":
            import os
            names = sorted(n[:-5] for n in os.listdir(d) if n.startswith("emu-") and n.endswith(".json"))
            if not names:
                raise Fail("no emulator bundles in %s/" % d)
            for name in names:
                bd = bringup.load_bundle(d + "/" + name + ".json")
                emu = bd["emu"]
                if emu["f_chip"] != f_chip:
                    raise Fail("the window was measured at %d Hz: run with f_chip=%d" % (emu["f_chip"], emu["f_chip"]))
                mode = bd["mode"]
                bd = None
                gc.collect()
                out("probe: emulator at 0x%02x, %s rule %s" % (ADDR["emu"], mode, emu["rule"]))
                results.append(s.probe(mode, ADDR["emu"], repeats, name=name))
            fails += emu_checks(results, out)
        else:
            for mode in modes or ("low", "high", "setup", "hold"):
                r = s.probe(mode, ADDR[device], repeats)
                results.append(r)
                if r["ticks"] is None:
                    fails.append("%s: no threshold (%s)" % (mode, r["reason"]))
        for r in results:
            if r.get("control_acks"):
                fails.append("%s: the control address was acknowledged at v %r" % (r["mode"], r["control_acks"][:5]))
            if r["fault"]:
                fails.append("%s: a context faulted" % r["mode"])
    except Fail as x:
        fails.append(str(x))
    finally:
        s.host.stop()
        io.uio_pullups()
    out("probe: %s" % ("PASS" if not fails else "FAIL: " + "; ".join(fails)))
    return results
