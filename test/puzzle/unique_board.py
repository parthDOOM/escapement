"""Part B of the puzzle-chip proof: exactly one board meets the rules.

The rules are the reference model's (sw/escmodels/starchip.py): two stars in every row,
column and region of the 11 x 11 board, and no two stars touching, even diagonally. An
exhaustive search, row by row, counts every board that meets them; it must find one, and
that one must be the solution the proofs and tests use. Controls, each of which must find
more than one board: the same search without the touching rule, and without the regions.

    python test/puzzle/unique_board.py          # exit status 0 only if all of that holds
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "sw"))
from escmodels.starchip import N, REGIONS  # noqa: E402
from stimuli import solution  # noqa: E402


def boards(touch_rule: bool = True, region_rule: bool = True, limit: int = 10**6):
    """Every board meeting the rules (up to `limit`), as lists of 121 cells."""
    pairs = [(a, b) for a in range(N) for b in range(a + 1, N) if not touch_rule or b - a >= 2]
    found: list[list[int]] = []
    rows: list[tuple[int, int]] = []
    col = [0] * N
    reg = [0] * N
    # cells of each region in rows r.. (at most 2 a row): what is still reachable
    later = [[0] * N for _ in range(N + 1)]
    for r in range(N - 1, -1, -1):
        for g in range(N):
            later[r][g] = later[r + 1][g] + min(2, sum(REGIONS[r][q] == g for q in range(N)))

    def go(r: int) -> None:
        if len(found) >= limit:
            return
        if r == N:
            if all(c == 2 for c in col) and (not region_rule or all(g == 2 for g in reg)):
                b = [0] * (N * N)
                for rr, (q1, q2) in enumerate(rows):
                    b[rr * N + q1] = b[rr * N + q2] = 1
                found.append(b)
            return
        prev = rows[-1] if rows else ()
        for q1, q2 in pairs:
            if col[q1] == 2 or col[q2] == 2:
                continue
            if touch_rule and any(abs(q - p) <= 1 for q in (q1, q2) for p in prev):
                continue
            g1, g2 = REGIONS[r][q1], REGIONS[r][q2]
            col[q1] += 1
            col[q2] += 1
            reg[g1] += 1
            reg[g2] += 1
            ok = all(2 - c <= N - r - 1 for c in col)
            if region_rule:
                ok = ok and reg[g1] <= 2 and reg[g2] <= 2 and \
                    all(2 - reg[g] <= later[r + 1][g] for g in range(N))
            if ok:
                rows.append((q1, q2))
                go(r + 1)
                rows.pop()
            col[q1] -= 1
            col[q2] -= 1
            reg[g1] -= 1
            reg[g2] -= 1

    go(0)
    return found


def regions_agree() -> bool:
    """The proofs read the regions from starchip_ref.v (REGMAP), this search from escmodels'
    REGIONS: part B carries over to parts A and C only if the two tables are one."""
    import re
    v = (HERE / "starchip_ref.v").read_text()
    rows = re.findall(r"44'h([0-9a-fA-F]{11})", v.split("REGMAP", 1)[1].split(";", 1)[0])
    return [[int(c, 16) for c in r] for r in rows] == [list(r) for r in REGIONS]


def main() -> int:
    same = regions_agree()
    print("starchip_ref.v's regions are escmodels':", same)
    every = boards()
    print(f"boards meeting every rule: {len(every)}")
    ok = len(every) == 1 and every[0] == solution()
    print("the one board is the solution:", ok)
    no_touch = boards(touch_rule=False, limit=2)
    no_regions = boards(region_rule=False, limit=2)
    print(f"controls: without the touching rule {len(no_touch)}+ boards, "
          f"without regions {len(no_regions)}+ boards (each must be more than 1)")
    ok = ok and same and len(no_touch) > 1 and len(no_regions) > 1
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
