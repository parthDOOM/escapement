"""Which co-simulation cases a run covers: COSIM_CASES and COSIM_SHARD.

COSIM_CASES=all, the default, covers every case: the shipped firmware's and, once its program
is in firmware/, held-out round 2's (heldout/round2/README.md). CI splits them over two jobs.
The verification job runs `main`, every case but round 2's. The round-2 job runs `round2`,
round 2's cases alone, split over its runners by COSIM_SHARD=K/N: every N-th of round 2's
cases, in the order they are registered, from the K-th (K counts from 1). Round 2's cases are
long (80.6M ticks in all, ISO 7816's eight 27.8M of them, against about 6 minutes for the
slowest job of the rest), so in the verification job they would make it hours longer.

COSIM_CASES=judges runs the cases of heldout/judges alone (heldout/judges/rtl.py), split the same way. They are no part of
`all`: they judge the same sixteen programs a second time. COSIM_CASES=round3 does the same with the cases of
heldout/round3/checkers (rtl.py there).

fw_cases registers the cases through this choice, so the parallel runner, the proof table,
the outside judges and the pad audit all run the same set.
"""

from __future__ import annotations

import os

SCOPES = ("all", "main", "round2", "judges", "round3")


def scope() -> str:
    """COSIM_CASES: all (default), main, round2, judges or round3."""
    s = os.environ.get("COSIM_CASES", "") or "all"
    if s not in SCOPES:
        raise ValueError(f"COSIM_CASES={s!r}: one of {', '.join(SCOPES)}")
    return s


def shard(names: list[str]) -> list[str]:
    """Round 2's case names this run covers: all of them, or with COSIM_SHARD=K/N every N-th
    from the K-th."""
    v = os.environ.get("COSIM_SHARD", "")
    if not v:
        return list(names)
    try:
        k, n = (int(x) for x in v.split("/"))
    except ValueError:
        raise ValueError(f"COSIM_SHARD={v!r}: K/N") from None
    if not 1 <= k <= n:
        raise ValueError(f"COSIM_SHARD={v!r}: K from 1 to N")
    return list(names)[k - 1::n]
