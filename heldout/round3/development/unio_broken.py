"""Does the checker reject a broken `unio.asm` at the chip's own pins? python heldout/round3/development/unio_broken.py

Written after the hand-in. Each line changes the program in one place and names a case that should then fail. The program
and the checker stay as they were handed in."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROUND = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROUND / "checkers"), str(ROUND.parent / "judges")]
import score  # noqa: E402
import unio  # noqa: E402

A, G, S = "the brief's exchanges", "no device at the address", "one status byte", "our host late with a byte"
MID = "    WAITT                       ; GETI would wait as well, but escert can bound this\n    ADDT  H - QS\n    MOV   r5, r1\n    GETI  r1                    ; [1] at a quarter, [0] at three quarters\n    CMPI  r1, 1\n    JZ    byte\n"
BROKEN = [
    ("half bits 1% long", ".equ H, CLK_KHZ // (2 * BIT_KHZ)", ".equ H, CLK_KHZ * 101 // (200 * BIT_KHZ)", S),
    ("a standby pulse of 590 us", ".equ T_STANDBY, (601 *", ".equ T_STANDBY, (590 *", S),
    ("drives SCIO high in the SAK bit", "    EMIT  S, S, 0\n.if FRAC > 0                    ; all", "    EMIT  S, S, S\n.if FRAC > 0                    ; all", S),
    ("a MAK after the last byte", "nomak:\n    EMIT  S, S, S\n", "nomak:\n    EMIT  S, 0, S\n", S),
    ("takes a free line for a SAK", MID, MID.replace("    CMPI  r1, 1\n    JZ    byte\n", "    TSTI  r1, 1\n    JNZ   byte\n"), G),
    ("no standby pulse after an error", "dropped:\n    RDTIME r1\n    SETT  r1\n    ADDT  T_STANDBY\n", "dropped:\n    RDTIME r1\n    SETT  r1\n", "a device that stops answering after a byte"),
    ("says a dropped byte had a SAK", "    ADDI  r5, 0x200\n", "    ADDI  r5, 0x100\n", G),
    ("holds for half a bit", "    ADDT  3 * H + 2\n", "    ADDT  H\n", "our host late by a bit or less"),
    ("always holds", "    RXREADY\n    JZ    hold\n", "    JMP   hold\n", A),
    ("reads at a third of a bit", ".equ QS, H // 2 + 2 ", ".equ QS, H // 3 + 2 ", "the slave's edges 0.24 of a bit late"),
    ("a header of 4 us", ".equ T_HDR, (6 *", ".equ T_HDR, (4 *", S)]


def run(x):
    what, old, new, case = x
    text = (ROUND.parents[1] / "firmware" / "unio.asm").read_text(encoding="utf-8")
    assert text.count(old) == (2 if what.startswith("drives") else 1), (what, text.count(old))
    r = score.one(("unio", case, unio.BUILDS[0], text.replace(old, new), False))
    return f"{r['status']:10} {what} ({case}): {', '.join(r.get('rules', []))} {r['lines'][:1] if r['status'] != 'FAIL' else ''}", r["status"] == "FAIL"


if __name__ == "__main__":
    with ProcessPoolExecutor(6) as pool:
        rows = list(pool.map(run, BROKEN))
    print("\n".join(t for t, _ in rows) + f"\n{sum(ok for _, ok in rows)} of {len(rows)} rejected")
