"""Round 3's cases for the lockstep co-simulation (COSIM_CASES=round3, test/cosim/case_scope.py): the chip's Verilog
beside the simulator, each with its own far end, compared commit by commit, and each judged on its own pins and words.

Left out, because the co-simulation cannot play them: cases that move the chip's counter on by hand, and those whose
host stops taking words for a while. JUDGE_TICKS=N leaves out cases longer than N ticks, JUDGE_TICKS=N- those that are not, and
JUDGE_ONLY=RE all but those whose judge and case match."""
import importlib
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "judges")]     # bench.py is the second judges'
from names import JUDGES  # noqa: E402


def cases() -> dict:
    """name -> (program, parameters, ticks, factory), as fw_cases wants them."""
    limit, out = os.environ.get("JUDGE_TICKS", ""), {}
    n = int(limit.rstrip("-") or 0)
    for judge in JUDGES:
        j = importlib.import_module(judge)
        first = next(iter(j.CASES))
        for case, equ in [(c, j.BUILDS[0]) for c in j.CASES] + [(first, b) for b in j.BUILDS[1:]]:
            if case in getattr(j, "NOT_ON_RTL", ()):
                continue
            ticks = j.chip(case, equ)[4]
            if n and (ticks > n) != limit.endswith("-"):
                continue
            if not re.search(os.environ.get("JUDGE_ONLY", ""), f"{judge} {case}"):
                continue
            slug = re.sub(r"\W+", "_", case).strip("_")
            extra = "" if equ is j.BUILDS[0] else f"_build{j.BUILDS.index(equ)}"

            def factory(j=j, case=case, equ=equ):
                scope, host, _, verdict, _ = j.chip(case, equ)
                return scope, host, lambda b, h: verdict().lines()
            out[f"r3_{judge}_{slug}{extra}"] = (j.PROGRAM, equ, ticks, factory)
    return out


if __name__ == "__main__":
    c = cases()
    for n, (p, equ, ticks, _) in c.items():
        print(f"{ticks:9d} {n}")
    print(f"{len(c)} cases, {sum(x[2] for x in c.values()) / 1e6:.1f}M ticks")
