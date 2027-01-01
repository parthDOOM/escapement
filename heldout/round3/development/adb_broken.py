"""Does the checker reject a broken `adb.asm` at the chip's own pins? python heldout/round3/development/adb_broken.py

Written after the first score, in which no row failed. Each line changes the program in one place and names a case that
should then fail. The program and the checker stay as they were handed in."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROUND = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROUND / "checkers"), str(ROUND.parent / "judges")]
import adb  # noqa: E402
import score  # noqa: E402

A, S, C0, C3 = ("the brief's exchanges", "service requests, and turned off and on", "another device answers too, a 1 of ours lost",
                "collisions in register 3, and moves")
BROKEN = [
    ("starts after 130 us", ".equ T_ANS, 200", ".equ T_ANS, 130", "one answer"),
    ("a 1 is low for 37 us", ".equ T35, 35", ".equ T35, 37", "one answer"),
    ("requests service for 200 us", ".equ T_SRQ, 300", ".equ T_SRQ, 200", A),
    ("does not look at the line after a 1", "    WAITP ADB, ADB\n    JNZ   clash\n    ADDT  T100 - T35", "    ADDT  T100 - T35", C0),
    ("forgets a collision in talk 3", "    JZ    low\n    MOVI  r1, 0\n    MOVHI r1, 2", "    JZ    low\n    MOVI  r1, 0\n    MOVHI r1, 0", C3),
    ("keeps the word it has sent", "    SHR   r5, 17                ; the word is gone\n    SHL   r5, 17\n", "", "another device answers too and gives way"),
    ("a reset leaves the mailbox", "    RXREADY\n    JZ    none\n    POP   r0\n    RXREADY\n    JZ    none\n    POP   r0\n", "", "a reset of 2.8 ms"),
    ("waits for its host", "    TXREADY\n    JZ    idle\n    PUSH", "    PUSH", "our host takes no words"),
    ("ignores bit 13", "    JNC   idle                  ; service requests are off\n", "", S),
    ("any handler ID moves it", "    CMPI  r1, 0xFE\n    JNZ   idle\n", "", "handler IDs and moves")]


def run(x):
    what, old, new, case = x
    text = (ROUND.parents[1] / "firmware" / "adb.asm").read_text(encoding="utf-8")
    assert text.count(old) == 1, what
    r = score.one(("adb", case, adb.BUILDS[0], text.replace(old, new), False))
    return f"{r['status']:10} {what} ({case}): {', '.join(r.get('rules', []))}", r["status"] == "FAIL"


if __name__ == "__main__":
    with ProcessPoolExecutor(6) as pool:
        rows = list(pool.map(run, BROKEN))
    print("\n".join(t for t, _ in rows) + f"\n{sum(ok for _, ok in rows)} of {len(rows)} rejected")
