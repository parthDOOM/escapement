"""The emulator's bench run seen from outside (README.md, Probing a device): a second Pico
running gusmanb's LogicAnalyzer firmware records SCL and SDA while the bench Pico replays
trials of `bench.ps1 probe emu`, and each recording is judged here.

    python fpga/tangprimer25k/probewitness.py --console build/probe-emu-<time>.log
        --la COM12 --host COM8 --tc <TerminalCapture.exe> --out <dir>      (one line)

The analyser's GP2 is on SCL's row (uio[2], the Pico W's GP19) and GP3 on SDA's (uio[3],
GP20). The chip probes itself there (one image: the probe on context 0, the emulator on
context 1), so its own verdicts are checked against the wire. For each high-phase run in
the console (the measured window and the window moved by 10 ticks) two trials are replayed,
at the threshold the bench found and one value below it, and each recording must show:

- the address byte 0x7A (0x3D, write) on SCL's eight rises;
- the acknowledgement the chip reported: SDA low half way through the ninth high phase;
- the eight high phases at the threshold one tick (20 ns at 50 MHz) longer than one value
  below, to within a sample.

It reports the high phase on the wire at each threshold, so the two windows' thresholds can
be compared as the wire shows them, and the acknowledgement's lag after the eighth fall.
Controls, each of which must fail: the same judgement of a recording with SDA held high
through the ninth clock (no acknowledgement left), and of one with an address bit's level
flipped.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from bisect import bisect_left, bisect_right
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from heldoutjudge import Analyser, Bench  # noqa: E402

OBS = "probe-obs "
ADDR, BYTE = 0x3D, 0x7A
F_CHIP = 50_000_000


def edges(x: list[int], up: bool) -> list[int]:
    return [i for i in range(1, len(x)) if x[i] != x[i - 1] and x[i] == int(up)]


def judge(cap: dict, rate: int) -> dict:
    """What the wire shows of one transaction: the byte, the acknowledgement, the eight high
    phases (ns) and the acknowledgement's lag after the eighth fall (ns)."""
    scl, sda = cap["SCL"], cap["SDA"]
    ns = 1e9 / rate
    starts = [i for i in edges(sda, False) if scl[i] and scl[i - 1]]
    if not starts:
        return {"error": "no START"}
    st = starts[-1]                         # the START before the address (the clear's STOP precedes it)
    rises = [i for i in edges(scl, True) if i > st][:9]
    falls = [i for i in edges(scl, False) if i > st]
    if len(rises) < 9:
        return {"error": f"{len(rises)} SCL rises after the START"}
    byte = 0
    for r in rises[:8]:
        byte = (byte << 1) | sda[r]
    highs = []
    for r in rises[:8]:
        f = next(i for i in falls if i > r)
        highs.append((f - r) * ns)
    f9 = next(i for i in falls if i > rises[8])
    mid = (rises[8] + f9) // 2
    ack = sda[mid] == 0
    f8 = next(i for i in falls if i > rises[7])
    lag = None
    if ack:
        downs = [i for i in edges(sda, False) if f8 < i <= rises[8]]
        lag = (downs[-1] - f8) * ns if downs else 0.0
    return {"byte": byte, "ack": ack, "highs": highs, "lag_ns": lag}


def held_high(cap: dict) -> dict:
    """The control: SDA high from the eighth fall to the end."""
    scl, sda = cap["SCL"], list(cap["SDA"])
    st = [i for i in edges(sda, False) if scl[i] and scl[i - 1]][-1]
    f8 = [i for i in edges(scl, False) if i > st][8]
    return {"SCL": scl, "SDA": sda[:f8] + [1] * (len(sda) - f8)}


def flipped_bit(cap: dict, k: int = 1) -> dict:
    """The control: address bit k's level inverted through its high phase."""
    scl, sda = cap["SCL"], list(cap["SDA"])
    st = [i for i in edges(sda, False) if scl[i] and scl[i - 1]][-1]
    r = [i for i in edges(scl, True) if i > st][k]
    f = next(i for i in edges(scl, False) if i > r)
    return {"SCL": scl, "SDA": sda[:r] + [1 - v for v in sda[r:f]] + sda[f:]}


def thresholds(console: Path) -> list[dict]:
    out = []
    for line in console.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if line.startswith(OBS):
            r = json.loads(line[len(OBS):]).get("result")
            if r and r.get("mode") == "high" and r.get("rule") and r.get("threshold_v"):
                out.append(r)
    return out


def measured_transfer(cap: dict, rate: int) -> dict:
    """Decode the register transaction and time the target's ACK and data edges."""
    scl, sda = cap["SCL"], cap["SDA"]
    rises, falls = edges(scl, True), edges(scl, False)
    data_edges = sorted(edges(sda, False) + edges(sda, True))
    starts = [i for i in edges(sda, False) if scl[i] and scl[i - 1]]
    stops = [i for i in edges(sda, True) if scl[i] and scl[i - 1]]
    if len(starts) != 2 or len(stops) != 1 or not starts[1] < stops[0]:
        raise ValueError("expected START, repeated START and STOP")
    minimums = {"high": float("inf"), "low": float("inf"), "period": float("inf")}
    target_lags, target_setup, byte_acks = [], [], []
    for start, end, count in ((starts[0], starts[1], 3), (starts[1], stops[0], 2)):
        clocks = [i for i in rises if start < i < end]
        if len(clocks) != count * 9 + 1:  # the extra rise prepares repeated START or STOP
            raise ValueError(f"unexpected clock count {len(clocks)} for {count} bytes")
        data_clocks = clocks[:-1]
        for pos in range(0, len(data_clocks), 9):
            v = 0
            for r in data_clocks[pos:pos + 8]:
                v = v * 2 + sda[r]
            byte_acks.append([v, sda[data_clocks[pos + 8]]])
        for k, r in enumerate(data_clocks):
            f = falls[bisect_left(falls, r) - 1]
            minimums["low"] = min(minimums["low"], r - f)
            minimums["high"] = min(minimums["high"], falls[bisect_right(falls, r)] - r)
            minimums["period"] = min(minimums["period"], clocks[k + 1] - r)
            target_bit = k % 9 == 8 if count == 3 else 8 <= k <= 16
            if target_bit:
                j = bisect_right(data_edges, r)
                if j and data_edges[j - 1] > f:
                    target_lags.append(data_edges[j - 1] - f)
                    target_setup.append(r - data_edges[j - 1])
    if not target_lags:
        raise ValueError("no target data transitions observed")
    ns = 1e9 / rate
    return {"bytes_and_ack_bits": byte_acks,
            "min_phase_ns": {k: round(v * ns) for k, v in minimums.items()},
            "max_target_lag_ns": round(max(target_lags) * ns),
            "min_target_setup_ns": round(min(target_setup) * ns),
            "sample_ns": ns}


def measured_violations(case: str, wire: dict, reply: dict) -> list[str]:
    expected = [[0x84, 0], [0x40, 0], [0x5A, 0], [0x85, 0], [0xA5, 1]]
    bad = []
    if wire["bytes_and_ack_bits"] != expected:
        bad.append(f"{case}: unexpected bytes or ACK bits on the wire")
    if (reply["reply"], reply["target"], reply["irq"], reply["fault"]) != (0xA5, [0x405A, 1], 0, 0):
        bad.append(f"{case}: unexpected FPGA result")
    # The full measurement interval, including one sample of uncertainty,
    # must fit inside the limits.
    resolution = wire["sample_ns"]
    for phase, limit in (("high", 600), ("low", 1300), ("period", 2500)):
        if wire["min_phase_ns"][phase] - resolution < limit:
            bad.append(f"{case}: SCL {phase} does not establish the {limit} ns minimum")
    if case == "late-data" and wire["max_target_lag_ns"] + resolution > 900:
        bad.append(f"{case}: target lag does not establish the 900 ns maximum")
    if wire["min_target_setup_ns"] - resolution < 100:
        bad.append(f"{case}: target setup does not establish the 100 ns minimum")
    return bad


def run_measured(a):
    bench, la = Bench(a.host), Analyser(a.tc, a.la, a.out, a.arm)
    bench.run("import json, barepico, measuredprobe\n"
              "io = barepico.open_io(sys_hz=100_000_000)\n"
              "s = measuredprobe.ProbeBench(io, f_chip=50_000_000)\ns.setup()", resume=False)
    bad = []
    try:
        for case in ("late-data", "stretch"):
            plan = {"names": ["SCL", "SDA"], "rate": a.rate, "pre": 1000,
                    "post": a.rate * 15 // 10_000, "trig": (1, True)}
            cap, reply = la.capture(plan, lambda: bench.result(f"print(json.dumps(s.measured({case!r})))"))
            (a.out / f"{case}.json").write_text(json.dumps({"rate": a.rate, **cap}), newline="\n")
            wire = measured_transfer(cap, a.rate)
            (a.out / f"{case}-result.json").write_text(
                json.dumps({"reply": reply, "wire": wire}, indent=2) + "\n", newline="\n")
            print(f"witness {case} wire {wire} and chip {reply}")
            bad += measured_violations(case, wire, reply)
    finally:
        bench.run("s.host.stop()\nio.uio_pullups()")
    for item in bad:
        print("witness " + item)
    print("witness " + ("PASS" if not bad else "FAIL"))
    return int(bool(bad))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--console", type=Path)
    ap.add_argument("--measured", action="store_true")
    ap.add_argument("--la", required=True)
    ap.add_argument("--host", required=True)
    ap.add_argument("--tc", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--rate", type=int)
    ap.add_argument("--arm", type=float, default=2.0)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    if a.measured:
        a.rate = a.rate or 50_000_000
        return run_measured(a)
    if not a.console:
        ap.error("--console is required for emulator captures")
    a.rate = a.rate or 100_000_000
    runs = thresholds(a.console)
    if len(runs) != 2:
        print(f"witness: FAIL: {len(runs)} high runs with a threshold in {a.console}, not 2")
        return 1
    bench, la = Bench(a.host), Analyser(a.tc, a.la, a.out, a.arm)
    plan = {"names": ["SCL", "SDA"], "rate": a.rate, "pre": 2_000, "post": a.rate // 5_000,   # 200 us
            "trig": (1, True)}
    bench.run("import gc, json, barepico, probebench\n"
              f"io = barepico.open_io(sys_hz=probebench.SYS_FOR[{F_CHIP}])\n"
              f"s = probebench.ProbeBench(io, 'probe', f_chip={F_CHIP})\n"
              "s.setup()\nprint(1)", resume=False)
    bad, seen = [], {}
    for r in runs:
        bench.run(f"s.load({r['bundle'][:-5]!r})\nprint(1)")
        for v in (r["threshold_v"], r["threshold_v"] - 1):
            time.sleep(0.2)
            cap, chip_ack = la.capture(plan, lambda v=v: bench.result(f"print(json.dumps(s.ack({ADDR}, {v})))"))
            (a.out / f"{r['bundle'][:-5]}-v{v}.json").write_text(json.dumps({"rate": a.rate, **cap}), newline="\n")
            w = judge(cap, a.rate)
            seen[(r["rule"], v)] = w
            print(f"witness: rule {r['rule']} v {v}: chip {'ACK' if chip_ack else 'NACK'}; wire {w}")
            if "error" in w:
                bad.append(f"rule {r['rule']} v {v}: {w['error']}")
                continue
            if w["byte"] != BYTE:
                bad.append(f"rule {r['rule']} v {v}: byte 0x{w['byte']:02x} on the wire")
            if w["ack"] != chip_ack:
                bad.append(f"rule {r['rule']} v {v}: the chip said {chip_ack}, the wire {w['ack']}")
            if v == r["threshold_v"] and not chip_ack:
                bad.append(f"rule {r['rule']}: the threshold {v} was refused on this trial")
            c1, c2 = judge(held_high(cap), a.rate), judge(flipped_bit(cap), a.rate)
            if w["ack"] and c1.get("ack"):
                bad.append("CONTROL: SDA held high still reads as an acknowledgement")
            if c2.get("byte") == BYTE:
                bad.append("CONTROL: a flipped address bit still reads 0x7A")
        hi, lo = seen.get((r["rule"], r["threshold_v"])), seen.get((r["rule"], r["threshold_v"] - 1))
        if hi and lo and "highs" in hi and "highs" in lo:
            d = sorted(hi["highs"])[4] - sorted(lo["highs"])[4]
            tick = 1e9 / F_CHIP
            print(f"witness: rule {r['rule']}: high on the wire {sorted(hi['highs'])[4]:.0f} ns at the threshold, "
                  f"{sorted(lo['highs'])[4]:.0f} ns one below; acknowledgement {hi['lag_ns']} ns after the eighth fall")
            if a.rate < 2 * F_CHIP:
                print(f"witness: rule {r['rule']}: one tick ({tick:.0f} ns) is under two samples at "
                      f"{a.rate // 1_000_000} MS/s: the difference is not judged")
            elif abs(d - tick) > 1e9 / a.rate + 1:
                bad.append(f"rule {r['rule']}: the high phases differ by {d:.0f} ns, not one tick")
    bench.run("s.host.stop()\nio.uio_pullups()\nprint(1)")
    for b in bad:
        print("witness:   " + b)
    print("witness: " + ("PASS" if not bad else "FAIL"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
