"""Does the checker reject a broken `zxtape.asm` at the chip's own pin? python heldout/round3/development/zxtape_broken.py

Written after the hand-in. Each line changes the program in one place and names a case that should then fail. The program
and the checker stay as they were handed in."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROUND = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROUND / "checkers"), str(ROUND.parent / "judges")]
import score  # noqa: E402
import zxtape  # noqa: E402

S, L, W = "one short block", "a byte just too late", "a byte that is there two bits before it is due"
U, B = "bytes without the mark of a first one", "two blocks back to back"
BROKEN = [
    ("a pilot pulse missing", "    LDLC  PILOT\n", "    LDLC  PILOT - 1\n", S),
    ("the sync pulses swapped", "667 * CLK_KHZ", "735 * CLK_KHZ ", S),
    ("no fractions of a tick", ".equ F_ZERO, ((855 * CLK_KHZ % DIV) << 32) // DIV", ".equ F_ZERO, 0", "the FAQ's header and its data"),
    ("a wrong parity", "    MOV   r4, r3\n    SHL   r4, 24\n", "    MOV   r4, r3\n    ADDI  r4, 1\n    SHL   r4, 24\n", S),
    ("the parity begins at the second byte", "    XOR   r3, r4\n    MOV   r5, r4\n", "    MOV   r5, r4\n    XOR   r5, r3\n    MOV   r3, r5\n    MOV   r5, r4\n    TSTI  r4, FIRST\n    JZ    odd\n    MOVI  r3, 0\nodd:\n", S),
    ("waits for a late byte", "    RXREADY\n    JZ    late\n    POP   r4\n    JMP   byte\n",
     "    WAITT\n    POP   r4\n    RDTIME r5\n    ADDI  r5, 24\n    SETT  r5\n    JMP   byte\n", L),
    ("looks for the next byte a whole byte early", "    JZ    idle\n    RDTIME r1\n", "    JZ    idle\n    RXREADY\n    JZ    late\n    RDTIME r1\n", W),
    ("no rest", ".equ REST, CLK_KHZ // SPEED + 2", ".equ REST, CLK_KHZ // SPEED // 2", B),
    ("plays a byte without the mark", "    TSTI  r4, FIRST\n    JZ    idle\n    RDTIME r1\n", "    RDTIME r1\n", U),
    ("calls a cut block whole", "    ADDI  r3, 0x100\n", "", L),
    ("sets the level low after a block", "rest:\n", "rest:\n    WAITT\n    ADDT  40\n    EMIT  EAR, 0, EAR\n    MOVI  r0, 0\n", L)]


def run(x):
    what, old, new, case = x
    text = (ROUND.parents[1] / "firmware" / "zxtape.asm").read_text(encoding="utf-8")
    if what == "the sync pulses swapped":
        text = text.replace("667 * CLK_KHZ", "@").replace("735 * CLK_KHZ", "667 * CLK_KHZ").replace("@", "735 * CLK_KHZ")
    else:
        assert text.count(old) == 1, (what, text.count(old))
        text = text.replace(old, new)
    r = score.one(("zxtape", case, zxtape.BUILDS[0], text, False))
    return f"{r['status']:10} {what} ({case}): {', '.join(r.get('rules', []))} {r['lines'][:1] if r['status'] != 'FAIL' else ''}", r["status"] == "FAIL"


if __name__ == "__main__":
    with ProcessPoolExecutor(6) as pool:
        rows = list(pool.map(run, BROKEN))
    print("\n".join(t for t, _ in rows) + f"\n{sum(ok for _, ok in rows)} of {len(rows)} rejected")
