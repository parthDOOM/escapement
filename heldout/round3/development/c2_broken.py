"""Does the checker reject a broken `c2.asm` at the chip's own pins? python heldout/round3/development/c2_broken.py

Written after the second hand-in. Each line changes the program in one place and names a case that should then fail. The
program and the checker stay as they were handed in."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROUND = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROUND / "checkers"), str(ROUND.parent / "judges")]
import c2  # noqa: E402
import score  # noqa: E402

A, L, N = "the brief's exchanges", "each length", "WAIT with the most zeros"
BROKEN = [
    ("C2CK low for 6 us in a frame", ".equ L, P // 5", ".equ L, 150 + P // 5", {"CK_NS": 8000}, A),
    ("keeps C2D into the target's field", "take:\n    EMIT  CK | D, 0, CK", "take:\n    EMIT  CK, 0, CK", {}, A),
    ("C2D changes a tick after the rising edge", "    ADDT  1\n    EMITX D, LSB, D\n    ADDT  L - 1\n    EMIT  CK, CK, CK\n    ADDT  P - L\n",
     "    ADDT  L\n    EMIT  CK, CK, CK\n    ADDT  1\n    EMITX D, LSB, D\n    ADDT  P - L - 1\n", {}, A),
    ("no STOP after an address write", "    LDLC  10\n    CALL  out\n    CALL  strobe\n", "    LDLC  10\n    CALL  out\n", {}, A),
    ("one zero more in WAIT", ".equ ZEROS, 0x100000000 - WAIT_MAX - 1", ".equ ZEROS, 0x100000000 - WAIT_MAX - 2", {}, "a WAIT with one zero too many"),
    ("one zero fewer in WAIT", ".equ ZEROS, 0x100000000 - WAIT_MAX - 1", ".equ ZEROS, 0x100000000 - WAIT_MAX", {}, N),
    ("a reset of 18 us", ".equ T_RESET, 25 *", ".equ T_RESET, 18 *", {}, A),
    ("reads a bit before it is there", ".equ SW, L + V + 3", ".equ SW, L + 3", {}, "each bit there only from 120 ns after the rise to the next fall"),
    ("drops the fraction of a tick", ".equ FRAC, ((CK_NS * CLK_KHZ % 1000000) << 32) // 1000000", ".equ FRAC, 0", {"CLK_KHZ": 33333}, L),
    ("begins a write before its data is there", "dwrite:\n    POP   r0                    ; C2CK is high for as long as that takes\n    CALL  setup",
     "dwrite:\n    RDTIME r1\n    ADDI  r1, LAT\n    SETT  r1\n    EMIT  CK, 0, CK\n    POP   r0\n    CALL  setup", {}, "our host is late with the data word")]


def run(x):
    what, old, new, equ, case = x
    text = (ROUND.parents[1] / "firmware" / "c2.asm").read_text(encoding="utf-8")
    assert text.count(old) == 1, what
    r = score.one(("c2", case, {"CLK_KHZ": 25000, **equ}, text.replace(old, new), False))
    return f"{r['status']:10} {what} ({case}): {', '.join(r.get('rules', []))} {r['lines'][:1] if r['status'] != 'FAIL' else ''}", r["status"] == "FAIL"


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(run, BROKEN))
    print("\n".join(t for t, _ in rows) + f"\n{sum(ok for _, ok in rows)} of {len(rows)} rejected")
