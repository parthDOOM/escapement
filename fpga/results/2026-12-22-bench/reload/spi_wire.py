"""Bench item 6: the SPI READ targets compiled from the SPI contracts, on the FPGA, read by the
Pico W as controller while the analyser records SCK and MISO (22 December 2026).

    python spi_wire.py --host COM8 --la COM12 --tc TerminalCapture.exe

Uses item 13's deployment images (`deploy-mode0.bin`, `deploy-mode3.bin`: the SPI target on
context 2, bank B: SCK pin 0 = ui[3], MOSI pin 1 = ui[4], MISO pin 2 = uo[5], CS pin 3 = ui[6])
and reloadhost.R on the Pico. For each mode, a fresh load (not a live reload), then four READs of
two bytes at different addresses, each captured at 12.5 MS/s (analyser GP2 on SCK, GP3 on MISO).
Each capture is judged on the wire alone, by the contract's rules for the chip as target
(contracts/spi-read-mode{0,3}-50mhz.yaml, controller):
  - the 16 data bits, MISO at each SCK rise after the 16 command and address clocks, must be the
    tape's two bytes at the address the Pico sent;
  - t_hold: no MISO change within 200 ns after an SCK rise (less one sample);
  - t_setup: no MISO change within 100 ns before an SCK rise (less one sample);
and a control, the same capture with one MISO pulse inside the data inverted, must fail the
byte check. t_release (MISO released within 4 us of CS rising) needs CS, a third channel the
analyser does not have, and is not judged here. The Pico W is a slow controller (tens of
microseconds a phase), so these show the target's behaviour at that pace, not at the contract's
400 kHz limit.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[2] / "wt-i2c-contract" / "fpga" / "tangprimer25k"
sys.path[:0] = [str(TOOLS), str(TOOLS.parents[1] / "sw"), str(TOOLS.parents[1] / "sw" / "rp2350")]

from heldoutjudge import Analyser, Bench  # noqa: E402

# 12.5 MS/s: the Pico W's SCK period is about 200 us, so the 32 clocks take about 6.7 ms; 90,000
# samples after the trigger (7.2 ms, the largest window used before) hold them. Attempt 1 at
# 25 MS/s with 60,000 samples held only 12 clocks (spi-attempt1/).
# Attempt 2 at 90,000 held 30 of the 32 rises: the data clocks are slower (each also reads MISO
# over the link), so 120,000 (9.6 ms).
RATE = 12_500_000
POST = 120_000
NS = 1e9 / RATE
# One generator for the whole tape. Attempts 1 and 2 (and item 19's reload_bench.py) built a new
# Random(7) for every byte, which made all 256 bytes 0xA5.
_rng = random.Random(7)
TAPE = [_rng.randrange(256) for _ in range(256)]
assert len(set(TAPE)) > 100


def judge(cap, mode, want):
    sck, miso = cap["SCK"], cap["MISO"]
    rises = [i for i in range(1, len(sck)) if sck[i] and not sck[i - 1]]
    changes = [i for i in range(1, len(miso)) if miso[i] != miso[i - 1]]
    bad = []
    if len(rises) < 32:
        return {"error": f"{len(rises)} SCK rises, not 32"}, ["too few SCK rises"]
    bits = [miso[i] for i in rises[16:32]]
    got = [int("".join(map(str, bits[:8])), 2), int("".join(map(str, bits[8:16])), 2)]
    if got != want:
        bad.append(f"bytes {got}, the tape {want}")
    lo, hi = rises[0], rises[31]
    hold, setup = [], []
    for c in changes:
        if not lo <= c <= hi:
            continue
        prev = max((r for r in rises if r <= c), default=None)
        nxt = min((r for r in rises if r > c), default=None)
        if prev is not None:
            hold.append((c - prev) * NS)
        if nxt is not None:
            setup.append((nxt - c) * NS)
    if hold and min(hold) < 200 - NS:
        bad.append(f"MISO changed {min(hold):.0f} ns after an SCK rise (t_hold 200 ns)")
    if setup and min(setup) < 100 - NS:
        bad.append(f"MISO changed {min(setup):.0f} ns before an SCK rise (t_setup 100 ns)")
    return {"bytes": got, "want": want, "rises": len(rises), "miso_changes_in_frame": len(hold),
            "min_hold_ns": min(hold) if hold else None, "min_setup_ns": min(setup) if setup else None}, bad


def control(cap):
    """One MISO pulse inside the data (between the 20th and 21st SCK rises) inverted."""
    sck, miso = cap["SCK"], list(cap["MISO"])
    rises = [i for i in range(1, len(sck)) if sck[i] and not sck[i - 1]]
    if len(rises) < 22:
        return cap
    a, b = rises[19], rises[21]
    for i in range(a, b):
        miso[i] ^= 1
    return {"SCK": sck, "MISO": miso}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--la", required=True)
    ap.add_argument("--tc", required=True)
    ap.add_argument("--arm", type=float, default=2.0)
    a = ap.parse_args()
    out = HERE / "spi-captures"
    out.mkdir(exist_ok=True)
    bench, la = Bench(a.host), Analyser(a.tc, a.la, out, a.arm)
    log, bad, rec = [], [], {"rate": RATE, "captures": []}

    def say(t):
        line = f"{time.strftime('%H:%M:%S')} {t}"
        print(line, flush=True)
        log.append(line)

    import subprocess
    subprocess.run([bench.mp, "connect", a.host, "fs", "--no-verbose", "cp", str(HERE / "deploy-mode3.bin"),
                    ":deploy-mode3.bin"], check=True)
    say("setup: " + bench.run("import gc, json, reloadhost\nr = reloadhost.R()\nprint(json.dumps(r.setup()))",
                              resume=False).strip())
    rng = random.Random(6)
    for mode in (0, 3):
        n, ok = bench.result(f"print(json.dumps(r.load('deploy-mode{mode}.bin', {TAPE})))")
        bench.run("r.h.start()")
        # The mode's idle level (CS high, SCK high in mode 3) before arming, so the first capture's
        # trigger edge is the READ's own (attempt 2's first mode-3 capture triggered early).
        bench.run(f"r.ui(reloadhost.CS{' | reloadhost.SCK' if mode == 3 else ''})")
        say(f"mode {mode}: loaded {n} words read back, tape {'equal' if ok else 'DIFFERENT'}; started")
        if not ok:
            bad.append(f"mode {mode}: tape read-back")
        plan = {"names": ["SCK", "MISO"], "rate": RATE, "pre": 500, "post": POST, "trig": (0, mode == 3)}
        for k in range(4):
            addr = rng.randrange(256)
            time.sleep(0.2)
            cap, got_pico = la.capture(plan, lambda: bench.result(f"print(json.dumps(r.spi_read({mode}, {addr}, 2)))"))
            (out / f"mode{mode}-{k}.json").write_text(json.dumps({"rate": RATE, **cap}), newline="\n")
            want = [TAPE[addr], TAPE[(addr + 1) % 256]]
            w, problems = judge(cap, mode, want)
            cw, cprob = judge(control(cap), mode, want)
            if not any("bytes" in p for p in cprob):
                problems.append("CONTROL: the capture with a MISO pulse inverted still reads the tape")
            if got_pico != want:
                problems.append(f"the Pico read {got_pico}")
            rec["captures"].append({"mode": mode, "addr": addr, "pico": got_pico, "wire": w,
                                    "control": cw.get("bytes"), "problems": problems})
            say(f"mode {mode} READ {addr:#04x}: Pico {got_pico}, wire {w}, control reads {cw.get('bytes')}"
                + ("" if not problems else f" -- {problems}"))
            bad += [f"mode {mode} READ {addr:#04x}: {p}" for p in problems]
        bench.run("r.h.stop()")
    ff, tw, st, where = bench.result("print(json.dumps(r.finish()))")
    say(f"end: first fault {ff:#x}, tripwires {tw:#x}")
    if ff or tw:
        bad.append(f"first fault {ff:#x}, tripwires {tw:#x}")
    rec.update(pass_=not bad, problems=bad, log=log)
    (HERE / "spi-wire.json").write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8", newline="\n")
    say("spi wire: " + ("PASS" if not bad else "FAIL: " + "; ".join(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
