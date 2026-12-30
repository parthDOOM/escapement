#!/usr/bin/env python3
"""What a hard stop costs a program that builds its frame on the tape, `can_tx`, once a copy has joined alone.

    python test/pairs/joined.py [--jobs N]

A pair sends one CAN frame on the simulator, and the copy that drives is stopped at 240 places of it, 48 ticks in a row at
each of five. A stop spoils the frame if the bus model does not get it whole. In four of the six rounds one copy was stopped and
started again alone before the frame, so it settles up to one instruction slot from the other; in the other two both started
together. docs/32-UNDERSTUDY.md, "When a copy joins alone", gives the totals: 26 of 960, and none of 480."""

from __future__ import annotations

import argparse
import copy
import multiprocessing
import os
import random
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "sw"))

from escasm import assemble_file, understudy  # noqa: E402
from escmodels import Board, CanBus  # noqa: E402
from esciss import Machine  # noqa: E402

PLACES, IN_A_ROW = 5, 48
ROUNDS = [("alone", k) for k in range(4)] + [("together", k) for k in range(2)]


def send(m: Machine, words: list[int]) -> None:
    for w in words:
        m.host_rx_push(0, w)
        m.run(60, stop_when_idle=False)


def answer(m: Machine, ticks: int):
    """The program's status word, or None."""
    for _ in range(ticks // 200):
        m.run(200, stop_when_idle=False)
        got = m.host_tx_pop(0)
        if got is not None:
            return got
    return None


def one_round(job: tuple[str, int]) -> tuple[str, int, int, int]:
    how, seed = job
    bus = CanBus(0, 1, 100)
    board = Board(bus, record=False)
    m = Machine(understudy(assemble_file(REPO / "firmware" / "can_tx.asm")), board=board, record=False)
    m.run(400, stop_when_idle=False)
    if how == "alone":
        driver = 1 << m.driver[0]
        m.host_ctx_stop(driver)
        m.run(37 + seed, stop_when_idle=False)
        m.host_ctx_start(driver)
        m.run(3001, stop_when_idle=False)
        send(m, [0x123 << 16 | 1, 0x11000000, 0])            # a frame through the pair as it is now
        assert answer(m, 60000) == 1
        m.run(1000, stop_when_idle=False)
    before = len(bus.frames)
    send(m, [0x5E2 << 16 | 2, 0xA55A1234, 0])
    rng, at, spoiled = random.Random(seed), 0, 0
    for place in sorted(rng.randrange(200, 9000) for _ in range(PLACES)):
        m.run(place - at, stop_when_idle=False)
        at = place
        here = copy.deepcopy((m, board, bus))
        for k in range(IN_A_ROW):
            m2, board2, bus2 = copy.deepcopy(here)
            m2.run(k, stop_when_idle=False)
            m2.host_ctx_stop(1 << m2.driver[0])
            status = answer(m2, 40000)
            m2.run(2500, stop_when_idle=False)
            new = bus2.frames[before:]
            spoiled += not (status == 1 and len(new) == 1 and new[0]["id"] == 0x5E2 and new[0]["data"] == [0xA5, 0x5A]
                            and new[0]["crc_ok"] and not board2.errors())
    return how, seed, PLACES * IN_A_ROW, spoiled


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=min(len(ROUNDS), os.cpu_count() or 1))
    args = ap.parse_args()
    total = {"alone": [0, 0], "together": [0, 0]}
    with multiprocessing.Pool(args.jobs) as pool:
        for how, seed, stops, spoiled in pool.imap_unordered(one_round, ROUNDS):
            print(f"  {how}, round {seed}: {spoiled} of {stops} stops spoiled the frame", flush=True)
            total[how][0] += spoiled
            total[how][1] += stops
    a, t = total["alone"], total["together"]
    print(f"after a copy joined alone: {a[0]} of {a[1]}\nboth started together: {t[0]} of {t[1]}")
    return 0 if a[0] and not t[0] else 1


if __name__ == "__main__":
    sys.exit(main())
