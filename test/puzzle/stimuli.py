"""Input sequences for comparing anything against the puzzle chip, cycle by cycle.

Every sequence starts with rst_n low (the chip's state before its first reset is not
defined: four of its flip-flops have no reset). A sequence is a list of (rst_n, enable, I).
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sw"))
from escmodels.starchip import CELLS, N, REGIONS, verdict  # noqa: E402

SOLUTION_FILE = Path(__file__).resolve().with_name("solution_cells.txt")


def solution_bits(path: Path = SOLUTION_FILE) -> str:
    """The solution's 121 cells as a string of 0 and 1, from solution_cells.txt (the one
    copy, which every user reads)."""
    rows = [ln.strip() for ln in path.read_text().splitlines()
            if ln.strip() and not ln.startswith("#")]
    bits = "".join(rows)
    if len(rows) != N or any(len(r) != N for r in rows) or set(bits) - {"0", "1"}:
        raise ValueError(f"{path}: expected {N} rows of {N} cells, 0 or 1")
    return bits


SOLUTION_BITS = solution_bits()


def solution() -> list[int]:
    return [int(c) for c in SOLUTION_BITS]


def frame(cells, rng=None, idle=1, post=20, gaps=0.0):
    """Reset for 3 edges, `idle` idle edges, the cells (enable low for a random edge
    between cells with probability `gaps`), then `post` edges with enable low."""
    seq = [(0, 0, 0)] * 3 + [(1, 0, 0)] * idle
    for c in cells:
        while rng and gaps and rng.random() < gaps:
            seq.append((1, 0, rng.getrandbits(1)))
        seq.append((1, 1, c))
    return seq + [(1, 0, 0)] * post


def near_misses(rng: random.Random, count: int) -> list[list[int]]:
    """The solution with one star moved, a star added or removed, or two stars swapped."""
    out = []
    sol = solution()
    stars = [k for k, c in enumerate(sol) if c]
    for _ in range(count):
        b = sol[:]
        kind = rng.randrange(3)
        if kind == 0:
            b[rng.choice(stars)] = 0
            b[rng.choice([k for k in range(CELLS) if not b[k]])] = 1
        elif kind == 1:
            b[rng.randrange(CELLS)] ^= 1
        else:
            for _ in range(rng.randrange(2, 6)):
                b[rng.randrange(CELLS)] ^= 1
        out.append(b)
    return out


def count_correct_boards(rng: random.Random, count: int, touching: bool | None = None,
                         tries: int = 20000) -> list[list[int]]:
    """Boards with exactly two stars in every row, column and region (touching or not),
    found by a randomised search; used to reach the TWO"NOT TOUCH and success branches
    away from the one solution."""
    out: list[list[int]] = []
    seen: set[tuple[int, ...]] = set()
    pairs = [(a, b) for a in range(N) for b in range(a + 1, N)]
    # later[r][g]: cells of region g in rows r and below (a row holds at most 2 stars)
    later = [[0] * N for _ in range(N + 1)]
    for r in range(N - 1, -1, -1):
        for g in range(N):
            later[r][g] = later[r + 1][g] + min(2, sum(REGIONS[r][q] == g for q in range(N)))
    budget = [tries]

    def search(r: int, b: list[int], colc: list[int], regc: list[int]) -> bool:
        """Randomised backtracking, two stars a row; True when enough boards are found."""
        budget[0] -= 1
        if budget[0] < 0:
            return True
        key_state = (r, tuple(colc), tuple(regc))
        if key_state in dead:
            return False
        found_before = len(out)
        if r == N:
            if all(c == 2 for c in regc):
                s, _ = verdict(b)
                key = tuple(b)
                if (touching is None or touching == (s == 0)) and key not in seen:
                    seen.add(key)
                    out.append(b[:])
            return len(out) >= count
        rows_left = N - r - 1
        for q1, q2 in rng.sample(pairs, len(pairs)):
            g1, g2 = REGIONS[r][q1], REGIONS[r][q2]
            if colc[q1] == 2 or colc[q2] == 2:
                continue
            regc[g1] += 1
            regc[g2] += 1
            colc[q1] += 1
            colc[q2] += 1
            # every column still needing stars must be reachable by the remaining rows
            # and every region still needing stars must have enough cells in those rows
            if (regc[g1] <= 2 and regc[g2] <= 2 and all(2 - c <= rows_left for c in colc)
                    and all(2 - regc[g] <= later[r + 1][g] for g in range(N))):
                b[r * N + q1] = b[r * N + q2] = 1
                if search(r + 1, b, colc, regc):
                    return True
                b[r * N + q1] = b[r * N + q2] = 0
            regc[g1] -= 1
            regc[g2] -= 1
            colc[q1] -= 1
            colc[q2] -= 1
        if len(out) == found_before and r < N:
            # Nothing new below this state: skip it from now on. The key holds counts only
            # and the touching filter depends on the cells, so this prunes heuristically;
            # it is a stimulus generator, not a proof.
            dead.add(key_state)
        return False

    dead: set[tuple] = set()
    while len(out) < count and budget[0] > 0:
        search(0, [0] * CELLS, [0] * N, [0] * N)
    return out


def counter_stress(rng: random.Random, count: int) -> list[list[int]]:
    """Boards whose unit counts are 2 modulo 4 or 8 (6 or 10 stars in a unit), to catch a
    counter that wraps instead of saturating, and dense boards just short of all ones."""
    out = []
    for _ in range(count):
        kind = rng.randrange(4)
        if kind == 0:                          # every row 6 stars
            b = []
            for _ in range(N):
                row = [1] * 6 + [0] * 5
                rng.shuffle(row)
                b += row
        elif kind == 1:                        # all ones but one cell
            b = [1] * CELLS
            b[rng.randrange(CELLS)] = 0
        elif kind == 2:                        # one star only
            b = [0] * CELLS
            b[rng.randrange(CELLS)] = 1
        else:                                  # every row 10 stars
            b = []
            for _ in range(N):
                row = [1] * 10 + [0]
                rng.shuffle(row)
                b += row
        out.append(b)
    return out


def random_raw(rng: random.Random, length: int) -> list[tuple[int, int, int]]:
    """Arbitrary pin activity after a reset: resets at random, enable and I at random."""
    seq = [(0, 0, 0)] * rng.randrange(1, 4)
    p_en = rng.choice((0.3, 0.7, 0.95, 1.0))
    p_rst = rng.choice((0.0, 0.002, 0.01, 0.05))
    p_one = rng.random()
    for _ in range(length):
        seq.append((int(rng.random() >= p_rst), int(rng.random() < p_en),
                    int(rng.random() < p_one)))
    return seq


def named_sequences() -> list[tuple[str, list[tuple[int, int, int]]]]:
    """The seventeen sequences the firmware's tests (sw/tests/test_puzzle_chip.py) and the FPGA
    bench (fpga/tangprimer25k/puzzle_bundles.py) both use: the solution, every reply, gaps,
    short and long frames, resets mid-frame and mid-reply, and random activity (seed 91)."""
    rng = random.Random(91)
    sol = solution()
    touch = count_correct_boards(rng, 2, touching=True, tries=300000)
    return [("solution", frame(sol)),
            ("solution_no_idle_edge", frame(sol, idle=0)),
            ("try_again", frame([1] + [0] * (CELLS - 1))),
            ("empty_sky", frame([0] * CELLS)),
            ("big_bang", frame([1] * CELLS)),
            ("not_touch", frame(touch[0])),
            ("not_touch_gaps", frame(touch[1], rng, gaps=0.3)),
            ("near_miss", frame(near_misses(rng, 1)[0], rng, gaps=0.2)),
            ("random_board", frame([int(rng.random() < 0.3) for _ in range(CELLS)], rng)),
            ("short_frame", frame(sol[:120], post=30)),
            ("long_frame", frame(sol + [1] * 9)),
            ("enable_stays_high", frame(sol, post=0) + [(1, 1, 1)] * 20),
            ("second_frame_no_reset", frame(sol) + frame(sol)[3:]),
            ("reset_mid_reply", frame(sol, post=6) + frame(sol)),
            ("reset_mid_frame", frame(sol[:50], post=0) + frame(sol)),
            ("one_edge_reset", [(0, 0, 0)] + frame(sol)[3:]),
            ("raw", random_raw(rng, 200))]


def suite(rng: random.Random, boards: int = 1000) -> list[tuple[str, list[tuple[int, int, int]]]]:
    """Named sequences: the five reply witnesses' kinds, the solution, near misses,
    count-correct boards, counter stress, random boards with gaps, raw activity, and
    protocol corners (short, long, second frame without reset, reset mid-reply)."""
    sol = solution()
    cases: list[tuple[str, list]] = [("solution", frame(sol)),
                                     ("empty", frame([0] * CELLS)),
                                     ("full", frame([1] * CELLS))]
    for b in near_misses(rng, boards // 4):
        cases.append(("near_miss", frame(b, rng, idle=rng.randrange(0, 3))))
    touching = count_correct_boards(rng, 40, touching=True, tries=300000)
    if len(touching) < 10:
        raise RuntimeError("too few count-correct touching boards for the suite")
    for b in touching:
        cases.append(("count_ok_touching", frame(b)))
    for b in counter_stress(rng, boards // 10):
        cases.append(("counter_stress", frame(b)))
    for _ in range(boards // 2):
        p = rng.random()
        b = [int(rng.random() < p) for _ in range(CELLS)]
        cases.append(("random_board", frame(b, rng, idle=rng.randrange(0, 4),
                                            gaps=rng.choice((0, 0, 0.1, 0.5)))))
    for _ in range(boards // 4):
        cases.append(("raw", random_raw(rng, rng.randrange(50, 400))))
    cases += [("short_120", frame(sol[:120], post=40)),
              ("long_130", frame(sol + [1] * 9)),
              ("enable_stays_high", frame(sol, post=0) + [(1, 1, 1)] * 30),
              ("second_frame_no_reset", frame(sol) + frame(sol)[3:]),
              ("bad_then_good_no_reset", frame([1] + [0] * 120) + frame(sol)[3:]),
              ("reset_mid_reply", frame(sol, post=6) + frame(sol)),
              ("reset_mid_frame", frame(sol[:50], post=0) + frame(sol)),
              ("one_edge_reset", [(0, 0, 0)] + frame(sol)[3:]),
              ("no_idle_edge", frame(sol, idle=0))]
    return cases


if __name__ == "__main__":
    if sys.argv[1:] == ["--solution-bits"]:
        print(SOLUTION_BITS)
    elif sys.argv[1:] == ["--touching-bits"]:
        # a board with two stars in every row, column and region and touching stars (seed 1):
        # the board of equiv_puzzle.sh's float control
        board = count_correct_boards(random.Random(1), 1, touching=True, tries=300000)[0]
        assert verdict(board) != verdict(board, floating=1)   # the touching reply
        print("".join(map(str, board)))
    else:
        sys.exit("usage: stimuli.py --solution-bits | --touching-bits")
