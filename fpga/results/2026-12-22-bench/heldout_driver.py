"""fpga/tangprimer25k/heldoutjudge.py, unchanged, with its Pico W session started in a
temporary folder (bench item 5, 22 December 2026).

heldoutjudge's first command imports heldoutbench and builds HeldoutBench(io), whose bundles
default to "bundles" in the current folder. Here heldoutbench.py and the seven bundles sit in
/esc_heldout1222/ on the Pico (copied and verified by SHA-256 beforehand), so that first
command, the one mpremote sends without `resume`, is prefixed with a chdir there and the
folder and / on sys.path. Every later command resumes that session. Arguments as heldoutjudge.

    python heldout_driver.py --la COMy --host COM8 --tc TerminalCapture.exe --out DIR
"""

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "wt-i2c-contract" / "fpga" / "tangprimer25k"
sys.path[:0] = [str(TOOLS), str(TOOLS.parents[1] / "sw"), str(TOOLS.parents[1] / "sw" / "rp2350")]

import heldoutjudge as hj  # noqa: E402

FOLDER = "/esc_heldout1222"
PREFIX = f"import os, sys\nos.chdir({FOLDER!r})\nsys.path[:0] = [{FOLDER!r}, '/']\n"
_run = hj.Bench.run


def run(self, code, resume=True, timeout=60):
    return _run(self, code if resume else PREFIX + code, resume, timeout)


hj.Bench.run = run

if __name__ == "__main__":
    sys.exit(hj.main())
