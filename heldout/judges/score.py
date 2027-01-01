"""Run a judge's cases on a program: python heldout/judges/score.py NAME [--rev COMMIT] [--out FILE] [--jobs N]

`--rev` takes the program as it was at a commit. Assembler, simulator, judge and cases are always this tree's. The
result has the hashes of the judge, the bench, the program and of all else that a row depends on. The exit status is 1
if any row does not pass.

`--case TEXT` runs the cases with TEXT in their name. With --out they take the place of the same rows in a report that
is there already, if that was made from the same bytes and has every row once; the status is then that of all its rows.
Otherwise nothing is run or written."""
import argparse
import hashlib
import importlib
import json
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from pathlib import Path

import bench

HERE = Path(__file__).resolve().parent
TOOLS = ("sw/escasm/*.py", "sw/esciss/*.py", "sw/escmodels/*.py", "isa/*.yaml", "heldout/judges/uarts.py",
         "heldout/judges/score.py")
# the builds that a program may refuse, and the assertion it has to refuse them with
REFUSES = {("profibus_master", "as many retries as asked", 15): "MAX_RETRY 1 to 14 "}


class Mismatch(Exception):
    """The rows of a part cannot go into this report."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tools() -> str:
    """One hash over the assembler, the simulator, the models and what the judges share."""
    files = sorted({p for t in TOOLS for p in bench.REPO.glob(t)})
    return sha("".join(f"{p.relative_to(bench.REPO).as_posix()} {sha(p.read_bytes())}\n" for p in files).encode())


def blank(job) -> dict:
    """What says which row this is."""
    name, case, equ, _, disturb = job
    cases = importlib.import_module(name).CASES
    row = {"case": case, "build": equ, "source": "disturbance" if disturb is True else cases.get(case, ("defect",))[0]}
    return {**row, "memory": "inverted"} if disturb == "memory" else row


def key(row):
    return row["case"], json.dumps(row["build"], sort_keys=True), row["source"] == "disturbance", "memory" in row


def may_refuse(name, case, equ, error) -> bool:
    """Is this the refusal that is the program's correction, and no other failure to assemble?"""
    from escasm import AssertFailed
    want = REFUSES.get((name, case, equ.get("MAX_RETRY")))
    return want is not None and isinstance(error, AssertFailed) and f": assertion failed: {want}" in str(error)


def one(job):
    try:
        return score(job)
    except Exception as e:                # the bench's own fault: no verdict
        return {**blank(job), "status": "BENCH ERROR", "lines": [f"{type(e).__name__}: {e}"]}


def score(job):
    from escasm import AsmError
    name, case, equ, source, disturb = job
    j = importlib.import_module(name)
    row = blank(job)
    t0 = time.time()
    try:
        img = bench.image(j.PROGRAM, equ, source)
    except AsmError as e:                 # not a verdict on the protocol
        return {**row, "status": "REFUSED" if may_refuse(name, case, equ, e) else "NOT ASSEMBLED",
                "lines": [f"{type(e).__name__}: {e}"]}

    def run(wire=None):
        scope, host, _, verdict, ticks = j.chip(case, equ)
        scope.wire = wire
        m = bench.simulate(img, scope, host, ticks, junk=0xFFFFFFFF if disturb == "memory" else 0)
        v = verdict()
        if m.ff.valid:
            v.broke("chip fault", m.ff.tick, str(m.ff))
        return scope, v
    scope, v = run()
    if disturb is True:
        pin, a, b = j.old_control(scope, equ["CLK_KHZ"])
        scope, v = run(lambda t, level: level ^ (1 << pin) if a <= t < b else level)
        row["disturbance"] = {"pin": pin, "ticks": [a, b]}
    return {**row, "status": v.status, "rules": v.rules, "counts": v.counts, "lines": v.lines()[:6],
            "seconds": round(time.time() - t0, 1)}


def jobs_of(name, source):
    """Every row of a full run."""
    j = importlib.import_module(name)
    jobs = [(name, c, j.BUILDS[0], source, False) for c in j.CASES]
    first = next(iter(j.CASES))
    jobs += [(name, first, b, source, False) for b in j.BUILDS[1:]]
    # again with the other pattern in the words of the tape that the program does not load
    jobs += [(name, c, j.BUILDS[0], source, "memory") for c in getattr(j, "MEMORY", [first])]
    # builds at the edge of a parameter, which a program may refuse instead
    jobs += [(name, c, b, source, False) for c, b in getattr(j, "EXTRA", [])]
    if hasattr(j, "old_control"):
        jobs += [(name, c, j.BUILDS[0], source, True) for c in getattr(j, "DISTURBED", [first])]
    return jobs


def report_to_mend(path, now, jobs):
    """The report at `path`, if rows of a run with the inputs `now` belong into it."""
    if not Path(path).exists():
        raise Mismatch(f"{path} does not exist: a part needs the report of a full run")
    old = json.loads(Path(path).read_text(encoding="utf-8"))
    other = [k for k in now if old.get(k) != now[k]]
    if other:
        raise Mismatch(f"{path} was made from other inputs ({', '.join(other)}): run all cases")
    have, want = Counter(key(r) for r in old["rows"]), Counter(key(blank(x)) for x in jobs)
    if have != want or max(have.values()) > 1:
        raise Mismatch(f"{path} does not have each row of a full run once: run all cases")
    return old


def failed(rows) -> bool:
    return not rows or any(r["status"] not in ("PASS", "REFUSED") for r in rows)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--rev")
    ap.add_argument("--out")
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--case")
    a = ap.parse_args(argv)
    path = f"firmware/{importlib.import_module(a.name).PROGRAM}"
    raw = (subprocess.run(["git", "show", f"{a.rev}:{path}"], cwd=bench.REPO, capture_output=True, check=True).stdout
           if a.rev else (bench.REPO / path).read_bytes())
    every = jobs_of(a.name, raw.decode("utf-8"))
    jobs = [x for x in every if a.case in x[1]] if a.case is not None else every
    if not jobs:
        ap.error(f"no case of {a.name} has {a.case!r} in its name")
    now = {"judge": a.name, "judge_sha256": sha((HERE / f"{a.name}.py").read_bytes()),
           "bench_sha256": sha((HERE / "bench.py").read_bytes()), "tools_sha256": tools(), "program": path,
           "program_sha256": sha(raw)}
    try:
        old = report_to_mend(a.out, now, every) if a.out and a.case is not None else None
    except Mismatch as e:
        ap.error(str(e))
    rows = []
    with ProcessPoolExecutor(a.jobs) if a.jobs > 1 else nullcontext() as pool:
        for r in (pool.map if pool else map)(one, jobs):
            rows.append(r)
            how = (" (disturbed)" if r["source"] == "disturbance" else "") + (" (memory inverted)" if "memory" in r else "")
            print(f"  {r['status']:12} {r['case']} {r['build']}{how}: {', '.join(r.get('rules', []))} {r.get('counts', '')}",
                  flush=True)
            for x in r["lines"][:3]:
                print("      ", x)
    commit = subprocess.run(["git", "rev-parse", a.rev or "HEAD"], cwd=bench.REPO, capture_output=True,
                            text=True).stdout.strip()
    out = {**now, "revision": commit if a.rev else f"working tree on {commit}", "rows": rows}
    if old:                                            # the same bytes, so the kept rows keep their revision
        new = {key(r): r for r in rows}
        out = {**old, "rows": [new.get(key(r), r) for r in old["rows"]]}
    n = {s: sum(r["status"] == s for r in out["rows"])
         for s in ("PASS", "FAIL", "INCOMPLETE", "REFUSED", "NOT ASSEMBLED", "BENCH ERROR")}
    print(a.name, (a.rev or "tree")[:8], n)
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    return failed(out["rows"])


if __name__ == "__main__":
    sys.exit(main())
