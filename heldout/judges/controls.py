"""Test the judges themselves, without the chip: python heldout/judges/controls.py [NAME ...]

Every case is run with a reference device, which must pass. Each planted fault must fail by the rule it breaks. A run
cut short and one in which nothing happens must come out as incomplete."""
import importlib
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

JUDGES = ["smbus_host", "iso7816_reader", "i2s_tx", "midi_rx", "mdio_manager", "tm1637", "dmx512_rx", "hdlc", "ssi_master", "rcmm_tx", "joybus_console", "hd44780", "knx_tx", "profibus_master", "sdi12_sensor", "iolink_device"]


def one(job):
    name, what, case, fault, cut, status, rule = job
    try:
        v = importlib.import_module(name).reference(case, fault, cut=cut)
    except Exception as e:
        return False, what, f"{type(e).__name__}: {e}", []
    ok = v.status == status and (rule is None or rule in v.rules)
    return ok, what, f"{v.status} {', '.join(v.rules)} {v.counts}", v.lines()[:6]


def jobs(name):
    j = importlib.import_module(name)
    first = next(iter(j.CASES))
    out = [(name, c, c, None, 1.0, "PASS", None) for c in j.CASES]
    out += [(name, f"legal: {x}", first, x, 1.0, "PASS", None) for x in getattr(j, "LEGAL", [])]
    out += [(name, f"planted: {f}", c, f, 1.0, "FAIL", rule) for f, c, rule in j.CONTROLS]
    return out + [(name, "cut short", first, None, 0.2, "INCOMPLETE", None),
                  (name, "nothing happens", first, None, 0.001, "INCOMPLETE", None)]


def main(names):
    t0, bad, n = time.time(), 0, 0
    with ProcessPoolExecutor(min(12, os.cpu_count() or 1)) as pool:
        for name in names:
            print(name)
            for ok, what, text, lines in pool.map(one, jobs(name)):
                n, bad = n + 1, bad + (not ok)
                print(f"  {'ok ' if ok else 'BAD'} {what}: {text}", flush=True)
                if not ok:
                    print("      " + "\n      ".join(lines))
    print(f"{n} controls, {bad} wrong, {time.time() - t0:.0f} s")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or JUDGES))
