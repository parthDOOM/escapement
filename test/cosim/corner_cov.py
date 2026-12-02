#!/usr/bin/env python3
"""Corner coverage of the simulation suites (v3.4 bug hunt, item K).

    python3 test/cosim/corner_cov.py [--jobs N] [--only SRC,...] [--json OUT] [--corner-seeds N]

Replays, on the ISS alone, every case the co-simulation runs (test_cosim.py with its
default seed counts, as `make cosim-parallel` and CI run it), the firmware cases, and the
line unit lockstep's generator (test/line, its default seeds and profiled runs), with the
ISS's corner counters on (sw/esciss/cover.py). The ISS is deterministic and is what the RTL
is compared against, cycle by cycle, so a corner the ISS reaches in a case is a corner that
case puts the RTL through. Prints, per corner, how many cases of each source reach it and
how many times.

--corner-seeds N adds the corner-biased programs (progen.gen_corner_program, seeds
CORNER_SEED0 .. + N) as one more source.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import os
import random
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(REPO / "sw"), str(HERE), str(REPO / "test" / "line")]

from esciss import Machine, cover  # noqa: E402
from esciss.machine import default_board, no_board_b  # noqa: E402

MAX_TICKS = 4000


def iss(image, board, max_ticks=MAX_TICKS, stop_when_idle=True, board_b=no_board_b,
        half=None, iss_host=None, iss_tape=None):
    """The ISS side of test_cosim.cosim_one; iss_tape may be a TapeHost or (the corner
    cases) a progen.HostEvents, both stepped from the board in every cycle."""
    def iss_board(t, o, oe):
        if t >= 0:
            iss_tape.iss_cycle(m, t)
        return board(t, o, oe)

    m = Machine(image, board=iss_board if iss_tape else board, board_b=board_b, half=half)
    if iss_host is not None:
        iss_host.machine = m
    m.run(max_ticks, stop_when_idle=stop_when_idle)
    return m


def host_board(seed, board):
    """test_random_programs' board for a seed with a mailbox host."""
    from progen import make_host
    host = make_host(seed)
    if host is None:
        return board, {}
    iss_host = host()

    def b(t, o, oe):
        if t >= 0:
            iss_host.step(t, None)
        return board(t, o, oe)
    return b, {"iss_host": iss_host}


# --------------------------------------------------------------------------- the cases
# Each source lists (source, key) work items; run_item(source, key) runs one on the ISS.

def items(source: str, args) -> list:
    import test_cosim as tc
    from fw_cases import FIRMWARE_CASES
    if source == "random":
        return list(range(1, 201))
    if source == "pair":
        return list(range(1, 201))
    if source == "host":
        return list(range(1, 61))
    if source == "lu":
        return list(range(1, 41))
    if source == "lub":
        return list(range(1, 31))
    if source == "pages":
        return list(range(1, 1 + 3 * 40, 3))
    if source == "span":
        return ["all"]
    if source == "directed":
        return (["uart_tx", "spec_s11", "stream200", "stream1500", "reload", "span_dir"]
                + [f"v11:{n}" for n in tc.V11_DIRECTED] + [f"v12:{n}" for n in tc.V12_DIRECTED]
                + [f"v14:{n}" for n in tc.V14_DIRECTED])
    if source == "firmware":
        return list(FIRMWARE_CASES)
    if source == "line":
        from run import PROFILED
        return [(s, "") for s in range(1, 9)] + list(PROFILED)
    if source == "corner":
        from progen import CORNER_SEED0
        return list(range(CORNER_SEED0, CORNER_SEED0 + args.corner_seeds))
    raise SystemExit(f"unknown source {source}")


def run_item(source: str, key) -> list[Counter]:
    """Runs one work item; returns one Counter per case it holds."""
    cover.ON = True
    out = []

    def case(fn):
        cover.reset()
        try:
            fn()
        except AssertionError as e:             # the ISS's own checks (v3.3: B1's case 2)
            cover.hit(f"ISS_assert: {e}")
            print(f"{source} {key}: ISS assertion: {e}", file=sys.stderr)
        out.append(Counter(cover.HITS))

    from escasm import AsmError, assemble, paged
    import progen
    if source in ("random", "pair", "host"):
        seed = key
        try:
            image = assemble(progen.gen_program(seed))
        except AsmError:
            return out
        board = progen.make_board(seed)
        bb = progen.make_board_b(seed)
        if source == "pair":
            en = image.ctx_enable
            pair = [int(bool(en[k]) and not en[k ^ 2]) for k in range(4)]
            if not any(pair):
                return out
            image.ctx_pair = [bool(p) for p in pair]
        if source == "host":
            import test_cosim as tc
            r, a = tc.host_schedule(seed)
            case(lambda: iss(image, board, board_b=bb, iss_tape=tc.TapeHost(acks=a)))
            return out
        b, kw = host_board(seed, board)
        case(lambda: iss(image, b, board_b=bb, **kw))
    elif source == "lu":
        case(lambda: iss(assemble(progen.gen_lu_program(key)), progen.lu_board(key),
                         max_ticks=6000, stop_when_idle=False))
    elif source == "lub":
        case(lambda: iss(assemble(progen.gen_lu_program(key, bank_b=True)), progen.lu_board(key),
                         max_ticks=6000, stop_when_idle=False, board_b=progen.lu_board_b(key)))
    elif source == "pages":
        import test_cosim as tc
        try:
            one = assemble(progen.gen_program(key))
        except AsmError:
            return out
        image = tc.paged_case(key, one)
        case(lambda: iss(image, progen.make_board(key), board_b=progen.make_board_b(key)))
    elif source == "span":
        import test_cosim as tc
        runs = 0
        for seed in range(1, 1 + 4 * 60):
            c = tc.span_case(seed)
            if c is None:
                continue
            image, k = c
            case(lambda: iss(image, progen.make_board(seed), board_b=progen.make_board_b(seed)))
            runs += 1
            if runs >= 60:
                break
    elif source == "directed":
        _directed(key, case)
    elif source == "firmware":
        from fw_cases import FIRMWARE_CASES, fw_image
        fw, ticks, factory = FIRMWARE_CASES[key]
        image = fw_image(key, fw, REPO / "firmware")
        board_i, host_i, check_i, *bb = factory()
        case(lambda: iss(image, board_i, max_ticks=ticks, iss_host=host_i, stop_when_idle=False,
                         board_b=bb[0] if bb else no_board_b, half=getattr(board_i, "half", None)))
    elif source == "line":
        import lockstep
        seed, prof = key
        with tempfile.TemporaryDirectory() as d:
            argv = sys.argv
            sys.argv = ["lockstep.py", str(seed), "200000", d] + ([prof] if prof else [])
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    case(lockstep.main)
            finally:
                sys.argv = argv
    elif source == "corner":
        c = progen.corner_case(key)
        case(lambda: iss(c["image"], c["board"], max_ticks=c["ticks"], stop_when_idle=False,
                         half=c["half"], iss_tape=c["events"]()))
    return out


def _directed(key: str, case) -> None:
    import test_cosim as tc
    from escasm import assemble, paged
    from escmodels import Board
    from progen import loopback_board
    if key == "uart_tx":
        src = (REPO / "firmware" / "uart_tx.asm").read_text()
        case(lambda: iss(assemble(src), loopback_board, max_ticks=20000))
    elif key == "spec_s11":
        src = ".entry 0, s\n.own 0, 0\ns: ADDT 10\n EMIT 0x01, 0x01, 0x01\n HALT\n"
        case(lambda: iss(assemble(src), loopback_board, max_ticks=20000))
    elif key.startswith("stream"):
        image, board, stream = tc.streaming_case(int(key[6:]))
        case(lambda: iss(image, board, max_ticks=6000, stop_when_idle=False,
                         iss_tape=tc.TapeHost(stream=stream)))
    elif key == "reload":
        # test_v17_live_reload: the RTL decides when each program word goes in (imem_free);
        # here the words go in the stopped context's own fetch slots, which is when the
        # store is free of fetches for it. Same stops, restarts and extra strobes.
        for pair, k in (("", 1), (".pair 3", 3)):
            src = tc.RELOAD_PROG.format(pair=pair, k=k)
            old, new = assemble(src.format(up=24, down=24)), assemble(src.format(up=56, down=12))
            cases = [(s, None) for s in (301, 302, 303, 304, 517)]
            cases.append((301, {d: (1 << k) | (1 << (k ^ 2 if pair else 2)) for d in range(1, 7)}))
            for stop_at, extra in cases:
                r = tc.Reload(1 << k, old, new, stop_at, stop_at + 2, extra)
                t, todo = stop_at + 1, list(r.todo)
                while todo:
                    if t % 4 == k:
                        a, w = todo.pop(0)
                        r.writes.append((t, a, w))
                    t += 1
                r.start_at = max(t, stop_at + 2)
                case(lambda: r.iss_run(old, default_board, 1200))
    elif key == "span_dir":
        for name, src in tc.SPAN_DIRECTED.items():
            for k in range(4):
                for pair in ("", f".pair {k}"):
                    o = (k + 1) % 4 if ((k + 1) % 4) != (k ^ 2) else (k + 3) % 4
                    image = assemble(src.format(k=k, pair=pair, o=o))
                    for p in (0, 2):
                        im = paged({p: image}) if p else image
                        case(lambda: iss(im, loopback_board))
    elif key.startswith("v11:"):
        src, board, ticks = tc.V11_DIRECTED[key[4:]]
        case(lambda: iss(assemble(src), board, max_ticks=ticks, stop_when_idle=False))
    elif key.startswith("v12:"):
        src, board_b, ticks = tc.V12_DIRECTED[key[4:]]
        case(lambda: iss(assemble(src), loopback_board, max_ticks=ticks, stop_when_idle=False,
                         board_b=board_b))
    elif key.startswith("v14:"):
        src, host, ticks = tc.V14_DIRECTED[key[4:]]
        board, kw = (lambda t, o, oe: 0), {}
        if host:
            iss_host = host()
            board, kw = Board(iss_host), {"iss_host": iss_host}
        case(lambda: iss(assemble(src), board, max_ticks=ticks, stop_when_idle=False, **kw))


SOURCES = ["random", "pair", "host", "lu", "lub", "pages", "span", "directed", "firmware", "line"]


def _work(item):
    source, key = item
    return source, key, [dict(c) for c in run_item(source, key)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--only", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--corner-seeds", type=int, default=0)
    a = ap.parse_args()
    sources = [s for s in a.only.split(",") if s] or SOURCES + (["corner"] if a.corner_seeds else [])
    work = [(s, k) for s in sources for k in items(s, a)]
    total: dict[str, Counter] = {s: Counter() for s in sources}
    cases: dict[str, Counter] = {s: Counter() for s in sources}
    ncases: Counter = Counter()
    with ProcessPoolExecutor(max_workers=a.jobs) as pool:
        for source, key, outs in pool.map(_work, work, chunksize=1):
            for c in outs:
                ncases[source] += 1
                total[source].update(c)
                cases[source].update({k: 1 for k in c})
    names = sorted(set().union(*[set(c) for c in total.values()]))
    res = {"ncases": dict(ncases), "total": {s: dict(c) for s, c in total.items()},
           "cases": {s: dict(c) for s, c in cases.items()}}
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1, sort_keys=True))
    print("cases: " + ", ".join(f"{s} {ncases[s]}" for s in sources))
    for n in names:
        print(f"{n:42s} " + "  ".join(f"{s}:{cases[s][n]}/{total[s][n]}" for s in sources
                                       if total[s][n]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
