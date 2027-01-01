"""Does the checker reject a broken `ds1302.asm` at the chip's own pins? python heldout/round3/development/ds1302_broken.py

Written after the hand-in. Each line changes the program in one place and names a case that should then fail. The program
and the checker stay as they were handed in."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROUND = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROUND / "checkers"), str(ROUND.parent / "judges")]
import ds1302 as d  # noqa: E402
import score  # noqa: E402

A, B, P = "the brief's exchanges", "bursts of all lengths that matter", "write protection"
L, X = "500 kHz, each time at its limit", "20 clocks too many"
BROKEN = [
    ("a bit 20 ticks later", "fell:\n    RDTIME r2\n    ADDI  r2, LAT", "fell:\n    RDTIME r2\n    ADDI  r2, LAT + 20", L),
    ("ignores write protection", "    JNZ   skip                  ; write protected\n", "", P),
    ("stores a clock burst as it comes", "    STT   r2, r4, BUF\n    STT   r2, r4, BUF\n", "    STT   r2, r4, 0\n    STT   r2, r4, 0\n", "a clock burst of 5 bytes"),
    ("lets go of IO 4 us late", "free:\n", "free:\n    LDLC  40\nlate:\n    NOP\n    DJNZ  late\n", A),
    ("a burst reads from register 1", "    MOVHI r4, 1\n    JMP   load", "    ADDI  r4, 1\n    MOVHI r4, 1\n    JMP   load", B),
    ("a single read goes on to the next", "    JZ    burst\n    CMPI  r4, RAM_END\n    JZ    burst\nload:", "    JZ    burst\n    CMPI  r4, RAM_END\n    JZ    burst\n    MOVHI r4, 1\nload:", X),
    ("control keeps its low bits", "    SHR   r2, 7\n    SHL   r2, 7\n    CALL  keep", "    CALL  keep", P),
    ("waits for its host", "    TXREADY\n    JZ    kept\n    PUSH", "    PUSH", "our host takes no words"),
    ("bit 7 does not matter", "    TSTI  r2, 0x80\n    JZ    skip\n", "", "a command with bit 7 = 0"),
    ("looks at IO one turn late", "bit:\n", "bit:\n    NOP\n    NOP\n    NOP\n    NOP\n    NOP\n    GETP  r1\n", "500 kHz, data right only at the edge"),
    ("our host is not heard", "set1:\n    STT   r2, r3, 0\n    STT   r2, r3, 0\n", "set1:\n", A)]


def run(x):
    what, old, new, case = x
    text = (ROUND.parents[1] / "firmware" / "ds1302.asm").read_text(encoding="utf-8")
    assert text.count(old) == 1, what
    r = score.one(("ds1302", case, d.BUILDS[0], text.replace(old, new), False))
    return f"{r['status']:10} {what} ({case}): {', '.join(r.get('rules', []))} {r['lines'][:1] if r['status'] != 'FAIL' else ''}", r["status"] == "FAIL"


if __name__ == "__main__":
    with ProcessPoolExecutor(6) as pool:
        rows = list(pool.map(run, BROKEN))
    print("\n".join(t for t, _ in rows) + f"\n{sum(ok for _, ok in rows)} of {len(rows)} rejected")
