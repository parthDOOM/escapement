"""Bench item F diagnosis (22 December 2026): TD+/TD- at the chip's pins, eth_tx against eth_trx.

    python tdcap.py --host COM8 --la COM12 --tc TerminalCapture.exe

Analyser GP2 (channel 0) on row T+ (J6 top col 6, uio[0], chip side of the TD+ resistor), GP3
(channel 1) on row T- (J6 top col 5, uio[1]). For each program, the Pico W loads it as
ethbench does (tdshot.py) and sends test frames one at a time; each capture is armed first and
triggered by TD- rising, which only a frame does (both programs' link pulses drive TD+ alone),
so a capture that never triggers means no frame reached the pins. After eth_trx, one capture
triggered by TD+ rising shows its link pulses, so a silent TD- is not a dead lead. Records the
edges of each channel, the frame's span, its run-length histogram, and the laptop port's
broadcast counter around each program.
"""
import argparse
import json
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1].parent / "wt-i2c-contract" / "fpga" / "tangprimer25k"
sys.path[:0] = [str(TOOLS), str(TOOLS.parents[1] / "sw")]
from heldoutjudge import Analyser, Bench  # noqa: E402

RATE = 100_000_000
NS = 1e9 / RATE
IMPORT = "import gc; import bringup; gc.collect(); import ethbench; gc.collect(); import json; import tdshot"


def counters():
    out = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                          "$s = Get-NetAdapterStatistics -Name Ethernet; "
                          "\"$($s.ReceivedBroadcastPackets) $($s.ReceivedPacketErrors)\""],
                         capture_output=True, text=True, timeout=30).stdout.split()
    return int(out[0]), int(out[1])


def runs(levels):
    edges = [i for i in range(1, len(levels)) if levels[i] != levels[i - 1]]
    hist = Counter()
    for a, b in zip(edges, edges[1:]):
        hist[(levels[a], round((b - a) * NS / 10) * 10)] += 1
    return edges, hist


def describe(cap):
    d = {}
    for name in ("TDP", "TDN"):
        e, h = runs(cap[name])
        d[name] = {"edges": len(e), "first_ns": e[0] * NS if e else None, "last_ns": e[-1] * NS if e else None,
                   "span_us": (e[-1] - e[0]) * NS / 1000 if len(e) > 1 else 0,
                   "runs": {f"{'H' if lv else 'L'}{ns}": n for (lv, ns), n in sorted(h.items()) if n > 1}}
    both = sum(1 for p, n in zip(cap["TDP"], cap["TDN"]) if p and n)
    d["both_high_samples"] = both
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--la", required=True)
    ap.add_argument("--tc", required=True)
    a = ap.parse_args()
    out = HERE / "tdcap"
    out.mkdir(exist_ok=True)
    bench, la = Bench(a.host), Analyser(a.tc, a.la, out, 2.0)
    subprocess.run([bench.mp, "connect", a.host, "fs", "--no-verbose", "cp", str(HERE / "tdshot.py"), ":tdshot.py"],
                   check=True)
    rec = {"rate": RATE, "programs": {}}
    frame_plan = {"names": ["TDP", "TDN"], "rate": RATE, "pre": 2000, "post": 12000, "trig": (1, False)}
    pulse_plan = {"names": ["TDP", "TDN"], "rate": RATE, "pre": 500, "post": 2000, "trig": (0, False)}
    for kind in ("eth_tx", "eth_trx"):
        print(time.strftime("%H:%M:%S"), "setup", kind, bench.run(f"{IMPORT}\nprint(tdshot.setup('{kind}'))",
                                                                  resume=False, timeout=120).strip()[-120:], flush=True)
        b0, e0 = counters()
        caps = []
        for n in range(1, 4):
            try:
                cap, st = la.capture(frame_plan, lambda: bench.result(f"print(json.dumps(tdshot.shot({n})))"))
            except RuntimeError as x:
                print(f"  {kind} frame {n}: {x}", flush=True)
                caps.append({"frame": n, "triggered": False, "error": str(x)})
                time.sleep(1)
                continue
            (out / f"{kind}-{n}.json").write_text(json.dumps({"rate": RATE, **cap}), newline="\n")
            d = describe(cap)
            caps.append({"frame": n, "triggered": True, "status": st, "wire": d})
            print(f"  {kind} frame {n}: status {st}; TD+ {d['TDP']['edges']} edges over {d['TDP']['span_us']:.1f} us,"
                  f" TD- {d['TDN']['edges']} edges; runs TD+ {d['TDP']['runs']}", flush=True)
            time.sleep(1)
        time.sleep(2)
        b1, e1 = counters()
        entry = {"frames": caps, "laptop_broadcast": b1 - b0, "laptop_errors": e1 - e0}
        if kind == "eth_trx":
            try:
                cap, _ = la.capture(pulse_plan, lambda: time.sleep(0.05))
                (out / "eth_trx-pulse.json").write_text(json.dumps({"rate": RATE, **cap}), newline="\n")
                entry["link_pulse"] = describe(cap)
                print("  eth_trx link pulse (TD+ trigger):", entry["link_pulse"], flush=True)
            except RuntimeError as x:
                entry["link_pulse"] = {"error": str(x)}
                print("  eth_trx link pulse capture:", x, flush=True)
        entry["tripwires"] = bench.result("print(json.dumps(tdshot.stop()))")
        rec["programs"][kind] = entry
        print(f"  {kind}: laptop counted {entry['laptop_broadcast']} broadcast, {entry['laptop_errors']} errors;"
              f" tripwires {entry['tripwires']}", flush=True)
    (HERE / "tdcap.json").write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
