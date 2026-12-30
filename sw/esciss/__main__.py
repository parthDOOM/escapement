"""CLI: python -m esciss image.json --ticks N [--trace out.jsonl] [--understudy] [--stop CTX:TICK]

image may be an escasm image JSON or (convenience) an .asm source file.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from escasm import AsmError, Image, assemble_file, understudy

from .machine import Machine


def ctx_tick(arg: str) -> tuple[int, int]:
    ctx, sep, tick = arg.partition(":")
    if not sep or ctx not in ("0", "1", "2", "3") or not tick.isdecimal() or int(tick) < 1:
        raise argparse.ArgumentTypeError(f"{arg!r} is not a context 0 to 3 and a tick, such as 0:300")
    return int(ctx), int(tick)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="esciss", description="Escapement ISS")
    ap.add_argument("image", help="image JSON from escasm (or an .asm file)")
    ap.add_argument("--ticks", type=int, required=True, help="maximum run cycles")
    ap.add_argument("--trace", help="write JSON-lines trace here")
    ap.add_argument("--no-stop-when-idle", action="store_true",
                    help="run all ticks even when every context is idle")
    ap.add_argument("--understudy", action="store_true",
                    help="run a second copy of the program as its understudy (docs/32)")
    ap.add_argument("--stop", type=ctx_tick, metavar="CTX:TICK",
                    help="stop one context at a tick, as the host's CTX_STOP does; no effect once the run is over")
    args = ap.parse_args(argv)

    path = Path(args.image)
    try:
        image = assemble_file(path) if path.suffix == ".asm" else Image.from_json(path.read_text(encoding="utf-8"))
    except (AsmError, OSError, UnicodeDecodeError) as e:
        ap.exit(1, f"{path}: {e}\n")
    except (ValueError, KeyError, TypeError, AttributeError):
        ap.exit(1, f"{path}: not an image from escasm\n")
    if args.ticks < 1:
        ap.error("--ticks must be 1 or more")
    if args.understudy:
        try:
            image = understudy(image)
        except ValueError as e:
            ap.error(str(e))
    m = Machine(image)
    t0 = time.perf_counter()
    over = False
    if args.stop and args.stop[1] < args.ticks:
        over = m.run(args.stop[1], stop_when_idle=not args.no_stop_when_idle)
        m.host_ctx_stop(1 << args.stop[0])
    if not over:
        m.run(args.ticks - len(m.pins), stop_when_idle=not args.no_stop_when_idle)
    dt = time.perf_counter() - t0
    if args.trace:
        m.write_trace(args.trace)

    fin = m.final_state()
    last_t = m.pins[-1]["t"] if m.pins else None
    counts = {o: sum(1 for c in m.commits if c["outcome"] == o) for o in "CWF"}
    print(f"run cycles: {len(m.pins)} (last t = {last_t}), {dt:.2f} s")
    print(f"commits: {len(m.commits)} (C {counts['C']}, W {counts['W']}, F {counts['F']})")
    for k, c in enumerate(fin["contexts"]):
        print(f"ctx{k}: {c['state']:8s} pc={c['pc']:3d} r0={c['r0']:#010x} r1={c['r1']:#010x} "
              f"r2={c['r2']:#010x} r3={c['r3']:#010x} tmr={c['tmr']} min_lead={c['min_lead']} "
              f"max_occ={c['max_occupancy']} wait_full={c['wait_full']} "
              f"irq={c['irq_pending']}:{c['irq_code']}")
    ff = fin["first_fault"]
    if ff["valid"]:
        print(f"first fault: cause={ff['cause']} subcode={ff['subcode']} ctx={ff['ctx']} "
              f"pc={ff['pc']} tick={ff['tick']}")
    else:
        print("first fault: none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
