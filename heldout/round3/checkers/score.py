"""Run a checker's cases on a program: python heldout/round3/checkers/score.py NAME [--rev COMMIT] [--out FILE] [--jobs N]

`--rev` takes the program as it was at a commit. Assembler, simulator, judge and cases are always this tree's. The
result has the hashes of the judge, the bench and the program. The exit status is 1 if any row does not pass."""
import argparse
import hashlib
import importlib
import json
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "judges")]
import bench  # noqa: E402


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def one(job):
    try:
        return score(job)
    except Exception as e:                # the bench's own fault: no verdict
        return {"case": job[1], "build": job[2], "source": "", "status": "BENCH ERROR",
                "lines": [f"{type(e).__name__}: {e}"]}


def score(job):
    name, case, equ, source, disturb = job
    j = importlib.import_module(name)
    row = {"case": case, "build": equ, "source": "disturbance" if disturb is True else j.CASES.get(case, ("defect",))[0]}
    if disturb == "memory":
        row["memory"] = "inverted"
    t0 = time.time()
    try:
        img = bench.image(j.PROGRAM, equ, source)
    except Exception as e:                # not a verdict on the protocol
        may = (case, equ) in getattr(j, "EXTRA", [])
        return {**row, "status": "REFUSED" if may else "NOT ASSEMBLED", "lines": [f"{type(e).__name__}: {e}"]}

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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--rev")
    ap.add_argument("--out")
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--case")
    a = ap.parse_args()
    j = importlib.import_module(a.name)
    path = f"firmware/{j.PROGRAM}"
    raw = (subprocess.run(["git", "show", f"{a.rev}:{path}"], cwd=bench.REPO, capture_output=True, check=True).stdout
           if a.rev else (bench.REPO / path).read_bytes())
    source = raw.decode("utf-8")
    jobs = [(a.name, c, j.BUILDS[0], source, False) for c in j.CASES]
    first = next(iter(j.CASES))
    jobs += [(a.name, first, b, source, False) for b in j.BUILDS[1:]]
    # again with the other pattern in the words of the tape that the program does not load
    jobs += [(a.name, c, j.BUILDS[0], source, "memory") for c in getattr(j, "MEMORY", [first])]
    # builds at the edge of a parameter, which a program may refuse instead
    jobs += [(a.name, c, b, source, False) for c, b in getattr(j, "EXTRA", [])]
    if hasattr(j, "old_control"):
        jobs += [(a.name, c, j.BUILDS[0], source, True) for c in getattr(j, "DISTURBED", [first])]
    if a.case:
        jobs = [x for x in jobs if a.case in x[1]]
    rows = []
    with ProcessPoolExecutor(a.jobs) as pool:
        for r in pool.map(one, jobs):
            rows.append(r)
            print(f"  {r['status']:12} {r['case']} {r['build']}{' (disturbed)' if 'disturbance' in r else ''}{' (memory inverted)' if 'memory' in r else ''}: "
                  f"{', '.join(r.get('rules', []))} {r.get('counts', '')}", flush=True)
            for x in r["lines"][:3]:
                print("      ", x)
    commit = subprocess.run(["git", "rev-parse", a.rev or "HEAD"], cwd=bench.REPO, capture_output=True, text=True).stdout
    out = {"judge": a.name, "judge_sha256": sha((HERE / f"{a.name}.py").read_bytes()),
           "bench_sha256": sha((HERE.parents[1] / "judges" / "bench.py").read_bytes()), "program": path, "program_sha256": sha(raw),
           "revision": commit.strip() if a.rev else f"working tree on {commit.strip()}", "rows": rows}
    n = {s: sum(r["status"] == s for r in rows) for s in ("PASS", "FAIL", "INCOMPLETE", "REFUSED", "NOT ASSEMBLED", "BENCH ERROR")}
    print(a.name, (a.rev or "tree")[:8], n)
    if a.out and a.case and Path(a.out).exists():      # these rows only: keep the others
        old = json.loads(Path(a.out).read_text(encoding="utf-8"))
        new = {(r["case"], json.dumps(r["build"]), "disturbance" in r, "memory" in r): r for r in rows}
        out["rows"] = [new.pop((r["case"], json.dumps(r["build"]), "disturbance" in r, "memory" in r), r) for r in old["rows"]]
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    return any(r["status"] not in ("PASS", "REFUSED") for r in rows)


if __name__ == "__main__":
    sys.exit(main())
