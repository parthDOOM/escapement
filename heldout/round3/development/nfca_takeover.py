"""Why runs of `nfca` with an understudy differ from the undisturbed one in "a host just too late":
python heldout/round3/development/nfca_takeover.py

phases.py plays six stops in each direction to the end, and compares each with the undisturbed pair whose lead copy drives.
Six of the twelve differ. This script also plays the undisturbed pair whose understudy drives, and asks three things: does the
checker find anything in any run, is a run that differs the same as that one, and where does the difference begin."""
import os
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ["COSIM_CASES"] = "round3"
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import takeovers as T  # noqa: E402

CASE = "r3_nfca_a_host_just_too_late"


def play(job):
    driver, at = job
    r, trace = T.Run(CASE, driver, True), []
    see = r.board
    r.board = lambda t, o, e: (trace.append((o & e, e)), see(t, o, e))[1]
    r.m.run(r.ticks if at is None else at, stop_when_idle=False)
    if at is not None:
        r.m.host_ctx_stop(1 << 2 * r.p + driver)
        r.m.run(r.ticks - at, stop_when_idle=False)
    return job, r.check(see, r.host), trace, list(r.host.words), list(r.host.log), r.host.poll


if __name__ == "__main__":
    own = sorted(set(T.to_the_end((CASE, 0, None, True, False))["moves"]))
    places = sorted(random.Random(CASE).sample(own, 6))                     # as phases.py takes them
    with ProcessPoolExecutor(12) as pool:
        runs = list(pool.map(play, [(0, None), (1, None)] + [(d, t) for t in places for d in (0, 1)]))
    lead, under = runs[0], runs[1]
    print(f"{sum(bool(r[1]) for r in runs)} of {len(runs)} runs have a finding of the checker, {sum(r[3] != lead[3] for r in runs)} another word for our host")
    other = [r for r in runs[2:] if r[2] != lead[2]]
    print(f"{len(other)} of 12 stopped runs differ from the undisturbed pair whose lead copy drives; "
          f"{sum(r[2] == under[2] for r in other)} of these are tick by tick the undisturbed pair whose understudy drives")
    a, b = next((x, y) for x, y in zip(lead[4], under[4]) if x != y)
    t = next(i for i, (x, y) in enumerate(zip(lead[2], under[2])) if x != y)
    print(f"the first difference: our host gives word {a[2]:03X} at tick {b[0]} in place of {a[0]}, one of its looks ({lead[5]} ticks) later, and the "
          f"next frame begins later, at tick {next(i for i in range(t, len(under[2])) if under[2][i][0])} in place of {t}")
