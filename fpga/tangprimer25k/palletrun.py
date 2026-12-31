#!/usr/bin/env python3
"""Pallet on the bench: the chip on the FPGA with the Pico W, and the far end on a second Pico. README.md, Pallet, has the wires.

    python palletrun.py wire | calm | stops | alone | all [--quick] [--seed N]

    wire     the second Pico pulls the wire low and lets go, and the Pico W looks: the resistor has to win against its pull-down
    calm     4,000,000 beats, a minute; the load changes all the time
    stops    8,000,000 beats, while one of the four copies after another is stopped at a random moment and started again. `--seed`: other moments
    alone    to compare: 40 stops without second copies

The far end has to be waiting when the chip starts, so it goes first. It compares every drive and every number with those it works out
itself. Everything printed goes to build/pallet-runs/. The ports are found by themselves; ESC_PICO and ESC_FAR name them otherwise."""
import argparse
import datetime
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "build" / "pallet-runs"
HOST = "import sys, gc; sys.path.insert(0, '/pb'); import barepico, bringup; gc.collect(); import palletbench as b; gc.collect(); "
FAR = "import palletfar as f; "


def mp(port, *a, **k):
    return subprocess.run([sys.executable, "-m", "mpremote", "connect", port, *a], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, **k)


def ports():
    """(the Pico W, the second Pico): asked what they are."""
    import serial.tools.list_ports as lp
    host, far = os.environ.get("ESC_PICO"), os.environ.get("ESC_FAR")
    for p in lp.comports():
        if p.vid == 0x2E8A and p.device not in (host, far) and not (host and far):
            name = mp(p.device, "exec", "import os; print(os.uname().machine)").stdout
            if "Pico W" in name:
                host = host or p.device
            elif "RP2040" in name:
                far = far or p.device
    if not host or not far:
        sys.exit(f"found the Pico W on {host} and the second Pico on {far}: both have to be plugged in, and nothing else may hold their ports")
    return host, far


class Side:
    """A script running on one of the boards; its lines, as they come."""
    def __init__(self, who, port, code, log):
        self.who, self.log, self.rows, self.q = who, log, [], queue.Queue()
        self.p = subprocess.Popen([sys.executable, "-u", "-m", "mpremote", "connect", port, "exec", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.p.stdout:
            self.q.put(line.rstrip())
        self.q.put(None)

    def row(self, seconds):
        """The next line that is a result, or None when the script has ended."""
        end = time.time() + seconds
        while True:
            try:
                line = self.q.get(timeout=max(0.01, end - time.time()))
            except queue.Empty:
                self.p.kill()
                sys.exit(f"{self.who}: nothing for {seconds} s")
            if line is None:
                return None
            if line:
                print(f"{self.who}: {line}"[:300], flush=True)
                self.log.write(f"{datetime.datetime.now():%T} {self.who}: {line}\n")
            if line.startswith("{"):
                self.rows.append(json.loads(line))
                return self.rows[-1]


def silence(host):
    r = mp(host, "exec", HOST + "b.quiet()")
    if r.returncode:
        sys.exit("the Pico W: " + (r.stdout + r.stderr)[-400:])


def both(host, far, log, beats, code, seconds, wait=20):
    """The far end first, then the chip: (its report, the chip's)."""
    silence(host)
    f = Side("far end", far, FAR + f"f.play({beats}, wait_s={wait})", log)
    assert f.row(30) == {"far": "ready", "beats": beats}
    c = Side("chip", host, HOST + code, log)
    r = c.row(seconds + 60)
    return f.row(seconds + 60) or {}, r or {}


def main() -> int:
    ap = argparse.ArgumentParser(usage=__doc__)
    ap.add_argument("what", choices=("wire", "calm", "stops", "alone", "all"))
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    host, far = ports()
    OUT.mkdir(parents=True, exist_ok=True)
    ok = True
    for w in ("wire", "calm", "stops", "alone") if a.what == "all" else (a.what,):
        name = OUT / f"{w}-{datetime.datetime.now():%m%d-%H%M%S}.txt"
        with name.open("w", encoding="utf-8", newline="\n") as log:
            if w == "wire":
                look = "from machine import Pin; print(Pin(9, Pin.IN, Pin.PULL_DOWN).value())"
                seen = []
                for code in ("from machine import Pin; Pin(2, Pin.OUT, value=0)", "from machine import Pin; Pin(2, Pin.IN)"):
                    mp(far, "resume", "exec", code)
                    seen.append(mp(host, "exec", look).stdout.strip())
                good = seen == ["0", "1"]
                print(f"wire: pulled low the Pico W reads {seen[0]}, let go {seen[1]}")
            elif w == "alone":
                n = 6 if a.quick else 40
                silence(host)
                f = Side("far end", far, FAR + f"[f.play(100000, run=i) for i in range({n})]", log)
                assert f.row(30)["far"] == "ready"
                c = Side("chip", host, HOST + f"b.alone({n})", log)
                got = []
                while len(got) < n:
                    r = f.row(60)
                    if r is None:
                        break
                    if "PASS" in r:
                        got.append(r)
                while c.row(60):
                    pass
                good = len(got) == n and not any(r["PASS"] for r in got) and all(r["beats"] > 500 for r in got)
                print(f"alone: {sum(not r['PASS'] for r in got)} of {n} stops ended the control: {sum(not r['wrong_number'] for r in got)} in silence, "
                      f"{sum(r['wrong_number'] > 0 for r in got)} with an old command again and again")
            else:
                beats = (400000 if a.quick else 4000000) * (2 if w == "stops" else 1)
                s = beats * 15 // 1000000
                f, c = both(host, far, log, beats, f"b.go('pairs', {s - 4}, {2 if w == 'stops' else 0}, {a.seed})", s)
                good = bool(f.get("PASS") and c.get("PASS") and f["beats"] == beats)
            print(f"{w}: {'PASS' if good else 'FAIL'}   {name}", flush=True)
            log.write(f"{w}: {'PASS' if good else 'FAIL'}\n")
        ok &= good
        if not good:
            break
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
