#!/usr/bin/env python3
"""Run SymbiYosys tasks, optionally skipping the ones whose inputs have not changed since
they last passed.

    python3 fcache.py [--skip] [--jobs N] [--shard K/N] FILE.sby[:TASK] ...     (from formal/)

Each task is keyed on a hash of everything it reads: its .sby file, every file in the
file's [files] section (the RTL and the formal harness), and the Yosys build. A task that
passes has its key recorded in formal/.fcache.json. With --skip, a task whose key matches
its last PASS is not run and prints SKIP. A firmware or docs change then costs no formal
time, and an edit to the line unit leaves a proof that never reads it alone. A task that
failed, timed out or never ran always runs.

Without --skip every task runs, and the passes are still recorded, so a full run leaves the
cache warm for the iterations after it. Release campaigns never use --skip.

FILE.sby alone runs every task the file declares; FILE.sby:TASK runs one. --jobs runs that many
side by side (default 1). --shard K/N runs the K-th of N shares of the tasks, dealt by the
seconds each took in CI (costs.json), so that CI can spread them over several machines.
split_core.py and split_bmc.py use the same key per assertion group (their --skip) and the
same shares (their --shard).
"""
import argparse
import functools
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".fcache.json"
# {"core" | "bmc" | "proof": {group_id or FILE.sby:TASK: seconds on a CI machine}} (version 4's runs,
# 2026-12-26): used only to deal shares, never as a limit
COSTS = HERE / "costs.json"


def sby_sections(text):
    out, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"\[(\w+)\]", line.strip())
        if m:
            cur = m.group(1)
            out[cur] = []
        elif cur:
            out[cur].append(line)
    return out


def sby_tasks(sby):
    """The tasks a .sby file declares, or [None] when it has no [tasks] section."""
    sec = sby_sections((HERE / sby).read_text())
    names = [s.split(":")[0].split()[0] for s in sec.get("tasks", [])
             if s.strip() and not s.strip().startswith("#")]
    return names or [None]


@functools.lru_cache(maxsize=None)
def tool_id():
    """The Yosys build (every engine ships in the same suite) and the sby script itself."""
    v = subprocess.run(["yosys", "-V"], capture_output=True, text=True).stdout.strip()
    sby = shutil.which("sby")
    h = hashlib.sha256(Path(sby).read_bytes()).hexdigest()[:16] if sby else "no-sby"
    return f"{v} sby:{h}"


def task_key(sby, task, extra=""):
    """sha256 of the .sby text, every file it lists (each with its name), the tools, the
    task name and `extra` (the generated task text for the split tools)."""
    h = hashlib.sha256()
    text = (HERE / sby).read_text()
    h.update(f"{sby}\0{task}\0{tool_id()}\0{extra}\0".encode())
    h.update(text.encode())
    for f in sby_sections(text).get("files", []):
        f = f.strip()
        if not f or f.startswith("#"):
            continue
        path = (HERE / f.split()[-1]).resolve()   # "[files]" lines may be "name path"
        h.update(f"\0{f}\0".encode())
        h.update(path.read_bytes())
    return h.hexdigest()


def solve_secs(log):
    """The solver's own seconds in an sby logfile: from the first engine's start to the last
    engine's finish. sby's elapsed clock also counts building the model and, in a split run,
    waiting in the job queue. None if the engines never started or never finished."""
    def stamps(what):
        return [int(h) * 3600 + int(m) * 60 + int(s) for h, m, s in re.findall(
            r"^SBY +(\d+):(\d\d):(\d\d) \[[^\]]+\] engine_\d+: " + what, log, re.M)]
    start, end = stamps("starting process"), stamps(r"finished \(")
    if not start or not end:
        return None
    return (max(end) - min(start)) % 86400      # a run that crosses midnight


def group_id(task, text):
    """What identifies an assertion group across commits: a lemma group's name, or the
    assertion's text for a group named after its source line (line numbers move)."""
    return text if re.search(r"_\d+$", task) else task


def history(path):
    """{group_id: solver seconds} of the groups that passed in a split tool's --json FILE
    (two groups with the same assertion text keep the longer time)."""
    out = {}
    for t in json.loads(Path(path).read_text())["tasks"]:
        secs = t["solve_secs"] if t.get("solve_secs") is not None else t.get("secs")
        if t["status"] == "PASS" and secs is not None:
            g = group_id(t["task"], t.get("text", ""))
            out[g] = max(out.get(g, 0), secs)
    return out


def history_limit(secs, factor, timeout, floor=600):
    """A group's time limit from its last PASS: factor x as long, at least floor, at most
    timeout. A proof that used to take seconds and stalls then stops in minutes, as a
    TIMEOUT (a failure to investigate), instead of running to the general limit."""
    return timeout if secs is None else min(timeout, max(floor, int(factor * secs)))


def run_tasks(sby, tasks, jobs, cwd=HERE):
    """Run the named tasks of one .sby file, `jobs` at a time, one sby process per task.
    Not `sby -j`: sby starts every task's clock when it creates the task, so under -j a
    queued task's timeout also counts the time it waited for a job slot (sby_core.py,
    SbyTask.start_clock_time); here a task's clock starts when its process does.
    Each process gets its work directory by -d (the name sby would give it, FILE_TASK):
    without -d, every task of a file shares FILE/status.sqlite, and each `sby -f` deletes
    that database at its start while the others are still writing it (libexec/sby,
    remove_db), which crashed tasks running side by side.
    A work directory left by an earlier run is removed first: if sby then does not start, there
    is no status file for the caller to read, and no old verdict to take for this one's."""
    from concurrent.futures import ThreadPoolExecutor
    stem = Path(sby).name[:-4]
    for t in tasks:
        shutil.rmtree(Path(cwd) / f"{stem}_{t}", ignore_errors=True)
    def one(t):
        subprocess.run(["sby", "-f", "-d", f"{stem}_{t}", str(sby), t], cwd=cwd,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        list(pool.map(one, tasks))


def share(names, spec, kind, key=lambda n: n):
    """Share K of N (`spec` is "K/N", K from 1; None: all of them) of `names`: the longest first to
    the least-loaded share. One without a recorded time counts as the longest. The deal depends
    on the names and costs.json alone, so the N shares hold every name exactly once."""
    if not spec:
        return list(names)
    k, n = (int(x) for x in spec.split("/"))
    if not 1 <= k <= n:
        sys.exit(f"--shard {spec}: K is 1 to N")
    cost = json.loads(COSTS.read_text()).get(kind, {}) if COSTS.exists() else {}
    est = {x: cost.get(key(x), max(cost.values(), default=1)) for x in names}
    load, mine = [0] * n, []
    for x in sorted(names, key=lambda x: (-est[x], x)):
        i = load.index(min(load))
        load[i] += est[x]
        if i == k - 1:
            mine.append(x)
    print(f"share {spec}: {len(mine)} of {len(names)}, about {load[k - 1] // 60} min of proofs", flush=True)
    return mine


class Cache:
    def __init__(self, path=CACHE):
        self.path = Path(path)
        try:
            self.data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.data = {}

    def passed(self, name, key):
        e = self.data.get(name)
        return e["when"] if e and e.get("key") == key else None

    def record(self, name, key):
        self.data[name] = {"key": key, "when": time.strftime("%Y-%m-%d %H:%M")}
        self.path.write_text(json.dumps(self.data, indent=1, sort_keys=True) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--skip", action="store_true",
                    help="skip a task whose inputs match its last PASS (never in a release campaign)")
    ap.add_argument("--jobs", type=int, default=1, help="tasks side by side (default 1)")
    ap.add_argument("--shard", metavar="K/N", help="only the K-th of N shares, dealt by costs.json")
    ap.add_argument("targets", nargs="+", metavar="FILE.sby[:TASK]")
    a = ap.parse_args()

    runs = []
    for t in a.targets:
        sby, _, task = t.partition(":")
        runs += [(sby, task)] if task else [(sby, n) for n in sby_tasks(sby)]

    name_of = {f"{sby}:{task}" if task else sby: (sby, task) for sby, task in runs}
    cache, worst, todo = Cache(), 0, []
    for name in share(list(name_of), a.shard, "proof"):
        key = task_key(*name_of[name])
        when = cache.passed(name, key) if a.skip else None
        if when:
            print(f"SKIP     {name:24s} unchanged since its PASS of {when}", flush=True)
            continue
        todo.append((name, key))

    def one(name):                       # (a work directory each: see run_tasks)
        sby, task = name_of[name]
        t0 = time.time()
        r = subprocess.run(["sby", "-f", "-d", f"{sby[:-4]}_{task}" if task else sby[:-4], sby] + ([task] if task else []),
                           cwd=HERE, capture_output=True, text=True)
        return r, time.time() - t0
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        for (name, key), (r, secs) in zip(todo, pool.map(one, [n for n, _ in todo])):
            worst |= report(cache, name, key, r, secs)
    return worst


def report(cache, name, key, r, secs):
    """Prints a finished task's line, and its log if it did not pass; records a pass. 1 if it did not."""
    done = re.findall(r"DONE \((\w+)", r.stdout)
    status = done[-1] if done else "ERROR"
    ok = r.returncode == 0 and status in ("PASS", "FAIL")     # (0 after FAIL: a task that says `expect fail`, and did)
    if ok:
        status = "PASS"
        cache.record(name, key)
    else:
        print(r.stdout[-3000:], end="")
    print(f"{status:8s} {name:24s} {secs:6.0f} s", flush=True)
    return int(not ok)


if __name__ == "__main__":
    sys.exit(main())
