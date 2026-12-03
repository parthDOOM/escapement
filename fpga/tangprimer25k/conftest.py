"""The bench's own tests (make bench-test): the board scripts in this directory run under
CPython against the simulated chip of sw/tests/demoboard_mock.py. They import the bring-up
script and its protocol module as the Pico does (flat, from sw/rp2350 and sw/eschost via
sw), the mock from sw/tests, and the bench scripts from here."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
for p in (REPO / "sw", REPO / "sw" / "tests", REPO / "sw" / "rp2350", HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
