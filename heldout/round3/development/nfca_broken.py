"""Does the checker reject a broken `nfca.asm` at the chip's own pin? python heldout/round3/development/nfca_broken.py

Written after the hand-in. Each line changes the program in one place and names a case that should then fail. The program
and the checker stay as they were handed in."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROUND = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROUND / "checkers"), str(ROUND.parent / "judges")]
import nfca  # noqa: E402
import score  # noqa: E402

A, J, L, C = "the brief's exchanges", "a host just too late", "a host late with the third byte", "frames as close as they may be"
PAR = "    MOV   r5, r0\n    SHR   r5, 9\n    XOR   r5, r0\n"
BROKEN = [
    ("a pause of 1.8 us", ".equ L, (PAUSE_NS", ".equ L, (1800", A),
    ("even parity", PAR, PAR + "    MOVI  r1, 1\n    XOR   r5, r1\n", A),
    ("drops the fractions of a tick", ".equ FRAC, ((64 * CLK_KHZ % 13560) << 32) // 13560", ".equ FRAC, 0", "a frame of 64 bytes"),
    ("frames too close", ".equ T_SHORT, (423 *", ".equ T_SHORT, (300 *", C),
    ("long frames too close", ".equ T_LONG, (88 *", ".equ T_LONG, (70 *", C),
    ("a pause in a 0 after a 1", "    JNZ   datas\n", "", A),
    ("no pause in a 0 after a 0", "    JNZ   datas\n", "    JMP   datas\n", A),
    ("a CRC that starts from 0", "    MOVI  r3, 0x6363\n", "    MOVI  r3, 0\n", A),
    ("adds a CRC to every frame", "    TSTI  r4, CRC\n    JZ    whole\n", "", A),
    ("a CRC after a late byte", "late:\n", "late:\n    MOVI  r4, CRC | LAST\n    JMP   last\n", L),
    ("does not drop the rest", "    SHL   r3, 1\n    JNC   next\n", "    JMP   next\n", L),
    ("looks for the next word a byte early", "byte:\n    ADDI  r0, 1\n", "byte:\n    TSTI  r4, LAST\n    JNZ   fine\n    RXREADY\n    JZ    late\nfine:\n    ADDI  r0, 1\n",
     "a word that is there two bits before it is due"),
    ("calls a cut frame whole", "    OR    r0, r3\n    PUSH", "    PUSH", J)]


def run(x):
    what, old, new, case = x
    text = (ROUND.parents[1] / "firmware" / "nfca.asm").read_text(encoding="utf-8")
    assert text.count(old) == 1, (what, text.count(old))
    r = score.one(("nfca", case, nfca.BUILDS[0], text.replace(old, new), False))
    return f"{r['status']:10} {what} ({case}): {', '.join(r.get('rules', []))} {r['lines'][:1] if r['status'] != 'FAIL' else ''}", r["status"] == "FAIL"


if __name__ == "__main__":
    with ProcessPoolExecutor(6) as pool:
        rows = list(pool.map(run, BROKEN))
    print("\n".join(t for t, _ in rows) + f"\n{sum(ok for _, ok in rows)} of {len(rows)} rejected")
