#!/usr/bin/env python3
"""The unbounded core proof (esc_core.sby `pdr`), split into one SymbiYosys task per
assertion and run in parallel.

    python3 split_core.py [--jobs N] [--timeout SECONDS] [--json FILE]
                          [--history FILE [--slow F] [--floor S]] [TASK ...]   (from formal/)

One ABC PDR run over every assertion proves them one at a time on one core. Here each
task keeps the assertions written on one source line (a `for` loop gives several) and
removes the rest, so independent properties proceed side by side. The groups are read
from the elaborated design (Yosys names every assertion cell after its source line), so
the split follows the RTL as it changes. The script and files are those of the `pdr` task
in esc_core.sby; the engine is its ABC pdr, or rIC3 for a group listed in ENGINES (below),
by its task name or by the tag that ends its assertion's line.
Each group is proved without the other assertions as lemmas, which never makes a result
unsound; a group in LEMMAS (below) assumes them, and says why that is sound.

Assertions whose source line carries `lemma-group: NAME` are proved together in one task
named NAME, so each serves as a lemma for the others. Proving more assertions in one
task never makes a result unsound either.

Named TASKs run only those groups (the names it prints, such as `faulted` or
`esc_core_889`).

Each group runs as its own sby process, --jobs at a time, so its --timeout counts its own
run, not time spent waiting for a job slot (fcache.run_tasks). The --json FILE records each
group's solver time. Given such a file from an earlier run as --history, a group that
passed there is limited to SLOW (10) times that time, at least --floor (600 s): a proof that
used to take seconds and stops converging then ends as a TIMEOUT within minutes, a failure
to investigate. v2 (2026-11-12): `commit` took 13 s on v1.6 and ran 2.5 h on a4a3836 before its
cause was found (55d53e7 made lu_sel a register; sel_def is now in that group). Groups are
matched across commits by lemma-group name, or by assertion text (line numbers move); the
longest by history start first.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from fcache import Cache, group_id, history, history_limit, run_tasks, share, solve_secs, task_key

HERE = Path(__file__).resolve().parent
# ABC's pdr, as sby runs it (`pdr -v -l`), keeps an "anytime" schedule: each output gets a
# slice of wall-clock time and is retried in a later pass with a longer one ("Timing out on
# output 16 in frame 12 (retrying in next anytime pass)"), so how long it takes depends on
# the machine's speed and load. The 7-assertion group `faulted` proved in 1,858 s locally
# and ran past CI's 10,800 s limit for v3 (run 43664480396, the same tools; 897 s on CI for
# v2). rIC3's IC3 engine has no such schedule and proves that group in 1,075 s locally, so
# `faulted` runs on it. Switching ABC's schedule off instead (`pdr -l -l`) was slower: still
# at frame 7 of the 43 the anytime run needed after 1,800 s; and without the schedule ABC
# calls a group whose property is constant once its assumptions are folded UNDECIDED
# (esc_core_1386). Every other group keeps ABC's pdr, which proved each of them on CI in
# that run (2026-11-15). R2 (`// R2`, esc_core.v) followed `faulted` (2026-12-06): ABC took 760 to
# 3,578 s on five green CI runs, ran past the version 3.4 chain's one-hour limit, and on
# master's 1991c4b (run 47551135011) was still searching when the job's 5-hour limit
# stopped it, 2 h 56 min in; rIC3 proves it in 118 s locally.
ENGINE = "abc pdr"
ENGINES = {"faulted": "aiger rIC3 -e ic3", "R2": "aiger rIC3 -e ic3"}
# A group, by its line's tag, proved by k-induction with every other assertion of the core assumed,
# as the isa tasks are: each of those is proved by its own task of this run, none of them with this
# group assumed, so together they hold in every reachable state. The file adds the facts esc_core.v
# does not assert, before endmodule in the task's copy of the core, and they are proved with the group.
# (a tag that ends a line, or a lemma-group's name)
LEMMAS = {"R1": "esc_core_R1.vh", "book": "esc_core_book.vh", "ffrec": "esc_core_ffrec.vh"}
# (Two such groups must not assume each other: at one step each would hold only because the other is assumed. So the
# assertions of the other groups with lemmas are left out of each one's task, not assumed, except by a group in AFTER:
# ffrec assumes book, which is proved with ffrec left out.)
AFTER = {"ffrec": {"book"}}
LEMMA_ENGINE, LEMMA_DEPTH = "smtbmc yices", 4
# Groups proved in one task with another, since they need its facts at the same step and it needs theirs: what the line
# unit is asked (lineio) and a lead's refused CONFIG (cut_lead) follow from the pair's registers (book). Alone, PDR was
# still searching for each after 4 h. What a commit may rest on (commit) is there for its time: ABC's pdr needed 13 s to
# 2.3 h for it, by version and by machine, and ran past 4 h on run 51911809160; with the pair's facts it takes 4 s.
JOIN = {"lineio": "book", "cut_lead": "book", "commit": "book"}
# These read the core as the `pdr` task does (ESC_CORE_PDR), so that P2 (never late), which esc_ctx.sby proves from the
# commit group's facts, is not assumed where those facts are proved. R1 and ffrec need P2 and assume it.
WITHOUT_P2 = {"book"}
SBY = HERE / "esc_core.sby"
OUT = HERE / "esc_core_split.sby"


def engine(n, line=""):
    """Task n's engine: ENGINES by the task's name, or by the `// TAG` that ends its first
    assertion's source line (`// R2`), which stays when the line moves and the name
    (`esc_core_1632`) changes."""
    tag = re.search(r"//\s*(\w+)\s*$", line)
    return ENGINES.get(n) or (tag and ENGINES.get(tag.group(1))) or ENGINE


def with_lemmas(core, tag):
    """(text of esc_core.v with LEMMAS[tag] before its endmodule, the lines of the added assertions)."""
    lines, more = core.splitlines(), (HERE / LEMMAS[tag]).read_text(encoding="utf-8").splitlines()
    end = max(i for i, x in enumerate(lines) if x.startswith("endmodule"))
    new = lines[:end] + more + lines[end:]
    return "\n".join(new) + "\n", [end + 1 + i for i, x in enumerate(more) if "assert (" in x.split("//")[0]]


def sections(text):
    out, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"\[(\w+)\]", line.strip())
        if m:
            cur = m.group(1)
            out[cur] = []
        elif cur:
            out[cur].append(line)
    return out


def task_names(sec):
    """The tasks esc_core.sby declares (its [tasks] section), each with the names a prefix may
    call it by: its own, and the tags after it (`isa_flow isa_part`)."""
    rows = [s.split() for s in sec["tasks"] if s.strip() and not s.strip().startswith("#")]
    return {r[0]: set(r) for r in rows}


def task_lines(lines, task, tasks):
    """The lines of a section that apply to `task`, prefixes removed. A prefix is any task
    or tag the file declares (`t:` and `~t:`; `tasks` is task_names()), so a task added to
    esc_core.sby later is handled without changing this script (v2's `tw` once leaked through a
    fixed list)."""
    res = []
    known = set().union(*tasks.values())
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"(~?)(\w+):\s*(.*)", s)
        if m and m.group(2) in known:
            if (m.group(1) == "") == (m.group(2) in tasks[task]):
                res.append(m.group(3))
        elif m:
            sys.exit(f"esc_core.sby: '{s}' is prefixed by a task the file does not declare")
        else:
            res.append(s)
    return res


def assertion_groups(script, files, listing_name="esc_core_split.list"):
    """(file, line) of every assertion cell in the design the pdr task proves."""
    srcdir = HERE.parent / "src"
    cmds = []
    for s in script:
        cmds.append(s)
        if s.startswith("prep"):
            break
    listing = HERE / listing_name
    cmds.append(f"tee -q -o {listing} select -list n:$assert$*")
    subprocess.run(["yosys", "-q", "-p", "; ".join(cmds)], cwd=srcdir, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    groups = sorted({(m.group(1), int(m.group(2))) for m in
                     re.finditer(r"\$assert\$([\w.]+):(\d+)\$", listing.read_text())})
    listing.unlink()
    return groups


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    ap.add_argument("--timeout", type=int, default=3600, help="seconds per task")
    ap.add_argument("--json", help="also write each task's result to this file")
    ap.add_argument("--skip", action="store_true",
                    help="skip a group whose inputs match its last PASS (fcache.py; never in a release campaign)")
    ap.add_argument("--history", metavar="JSON",
                    help="an earlier --json FILE: a group that passed there gets SLOW x its solver "
                         "time as its limit (at least --floor, at most --timeout)")
    ap.add_argument("--slow", type=float, default=10, help="the --history factor (default 10)")
    ap.add_argument("--floor", type=int, default=600, help="the least --history limit (default 600 s)")
    ap.add_argument("--shard", metavar="K/N", help="only the K-th of N shares, dealt by costs.json (fcache.share)")
    ap.add_argument("only", nargs="*", metavar="TASK", help="run only these tasks")
    a = ap.parse_args()

    sec = sections(SBY.read_text())
    script = task_lines(sec["script"], "pdr", task_names(sec))
    files = [f.strip() for f in sec["files"] if f.strip()]
    groups = assertion_groups(script, files)
    raw = {f: (HERE.parent / "src" / f).read_bytes() for f, _ in groups}
    src = {f: b.decode().splitlines() for f, b in raw.items()}

    tasks = {}                        # task name -> [(file, line), ...]
    for f, ln in groups:
        m = re.search(r"lemma-group:\s*(\w+)", src[f][ln - 1])
        n = m.group(1) if m else f"{Path(f).stem}_{ln}"
        tasks.setdefault(JOIN.get(n, n), []).append((f, ln))
    unknown = set(a.only) - set(tasks)
    if unknown:
        sys.exit(f"no such task: {' '.join(sorted(unknown))} (tasks: {' '.join(tasks)})")
    def text_of(n):
        (f, ln), more = tasks[n][0], len(tasks[n]) - 1
        return src[f][ln - 1].strip() if not more else f"group {n}: {f}:{ln} and {more} more"
    names = share(a.only or list(tasks), a.shard, "core", lambda n: group_id(n, text_of(n)))

    past = history(a.history) if a.history else {}
    prev = {n: past.get(group_id(n, text_of(n))) for n in names}
    limit = {n: history_limit(prev[n], a.slow, a.timeout, a.floor) for n in names}
    def lemma_tag(n):
        tag = re.search(r"//\s*(\w+)\s*$", src[tasks[n][0][0]][tasks[n][0][1] - 1])
        return n if n in LEMMAS else tag and tag.group(1) in LEMMAS and tag.group(1)
    with_lem = [n for n in tasks if lemma_tag(n)]
    # a task with lemmas reads its own copy of the core, and only it assumes the other groups
    lem = {}
    for n in names:
        tag = re.search(r"//\s*(\w+)\s*$", src[tasks[n][0][0]][tasks[n][0][1] - 1])
        tag = n if n in LEMMAS else tag and tag.group(1)
        if tag in LEMMAS:
            text, added = with_lemmas(raw["esc_core.v"].decode(), tag)
            copy = HERE / f"esc_core_split_{tag}.v"
            copy.write_text(text, encoding="utf-8", newline="\n")
            lem[n] = (copy.name, added)
            files.append(copy.name)
    eng = {n: LEMMA_ENGINE if n in lem else engine(n, src[tasks[n][0][0]][tasks[n][0][1] - 1]) for n in names}
    body = ["# Generated by split_core.py from esc_core.sby; do not edit.", "[tasks]",
            *[f"{n} with_lemmas" if n in lem else n for n in names],
            "", "[options]", "mode prove", *[f"{n}: depth {LEMMA_DEPTH}" for n in lem],
            *[f"{n}: timeout {limit[n]}" for n in names], "",
            "[engines]", *[f"{n}: {eng[n]}" for n in names], "", "[script]"]
    for s in script:
        body.append(f"~with_lemmas: {s}" if lem else s)
        if s.startswith(("flatten t:esc_cg", "opt_clean")):          # the clock gates, here too
            body += [f"{n}: {s}" for n in lem]
        if s.startswith("read"):         # from any starting tick, as the isa tasks
            body += [f"{n}: " + s.replace("esc_core.v", lem[n][0]).replace("-DESC_CORE_PDR", ("-DESC_CORE_PDR " if n in WITHOUT_P2 else "") + "-DFORMAL_ANYNOW") for n in lem]
        if s.startswith("prep"):
            for n in names:
                own, added = lem.get(n, ("esc_core.v", []))
                at = [(own if f == "esc_core.v" else f, ln) for f, ln in tasks[n]] + [(own, ln) for ln in added]
                keep = " ".join(f"n:$assert${f}:{ln}$*" for f, ln in at)
                body += [f"{n}: {s}"] if n in lem else []
                # every assertion of the group must be in this task's design: one that an `ifdef leaves out would pass unproved
                body += [f"{n}: select -assert-any n:$assert${f}:{ln}$*" for f, ln in at]
                if n in lem:
                    body += [f"{n}: chformal -assert -remove n:$assert${own if f == 'esc_core.v' else f}:{ln}$*" for g in with_lem if g != n and g not in AFTER.get(n, ()) for f, ln in tasks[g]]
                body.append(f"{n}: chformal {'-assert2assume' if n in lem else '-assert -remove'} n:$assert$* {keep}"
                            f"{' %u' * (len(at) - 1)} %d")
    body += ["", "[files]", *files, ""]
    OUT.write_text("\n".join(body))

    print(f"{len(names)} assertion groups, {a.jobs} at a time, {a.timeout} s each")

    # fcache.py's key per group: esc_core.sby, the files it lists and the tools, plus this
    # group's engine, mode and generated script (the timeout is left out: a PASS is a PASS)
    cache, keys, skipped = Cache(), {}, {}
    for n in names:
        keys[n] = task_key(SBY.name, "pdr-split:" + n,
                           "\n".join([eng[n], "mode prove", *[l for l in body if l.startswith(n + ":")
                                                                     and not l.startswith(n + ": timeout ")],
                                      *([(HERE / lem[n][0]).read_text(encoding="utf-8")] if n in lem else [])]))
        when = cache.passed("pdr-split:" + n, keys[n]) if a.skip else None
        if when:
            skipped[n] = when
    run = [n for n in names if n not in skipped]
    t0 = time.time()
    if run:
        # the longest first by --history (groups it does not know first of all), so a long
        # one never starts last
        run.sort(key=lambda n: -(prev[n] if prev[n] is not None else float("inf")))
        run_tasks(OUT.name, run, a.jobs)
    wall = time.time() - t0

    worst, record = 0, []
    for n in names:
        f, ln = tasks[n][0]
        if n in skipped:
            print(f"SKIP     {f}:{ln:<4d} unchanged since its PASS of {skipped[n]}")
            record.append({"task": n, "where": [f"{g}:{k}" for g, k in tasks[n]], "status": "SKIP",
                           "passed": skipped[n]})
            continue
        d = HERE / f"esc_core_split_{n}"
        status = (d / "status").read_text().split()[0] if (d / "status").exists() else "ERROR"
        # a group picks its assertions by line number: sby's copy of each file must be the
        # one the numbers were read from, not one edited while the group waited its turn
        if any((d / "src" / g).read_bytes() != raw[g] for g in {g for g, _ in tasks[n]}
               if (d / "src" / g).exists()):
            status = "STALE"
        log = (d / "logfile.txt").read_text() if (d / "logfile.txt").exists() else ""
        m = re.search(r"Elapsed clock time \[H:MM:SS \(secs\)\]: \S+ \((\d+)\)", log)
        secs = m.group(1) if m else "?"
        solve = solve_secs(log)
        text = text_of(n)
        print(f"{status:8s} {secs:>6s} s  {f}:{ln:<4d} {text[:70]}")
        if status == "TIMEOUT" and prev[n] is not None and limit[n] < a.timeout:
            print(f"         stalled: limit {limit[n]} s = {a.slow:g} x its {prev[n]} s in {a.history}")
        worst = max(worst, {"PASS": 0, "UNKNOWN": 1, "TIMEOUT": 1}.get(status, 2))
        if status == "PASS":
            cache.record("pdr-split:" + n, keys[n])
        record.append({"task": n, "where": [f"{g}:{k}" for g, k in tasks[n]], "status": status,
                       "secs": int(secs) if secs.isdigit() else None, "solve_secs": solve,
                       "limit": limit[n], "prev_secs": prev[n], "text": text})
    print(f"wall time {wall:.0f} s")
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps({"engine": ENGINE, "engines": {n: e for n, e in eng.items() if e != ENGINE}, "jobs": a.jobs, "wall_secs": round(wall),
                                            "tasks": record}, indent=1) + "\n")
    return worst


if __name__ == "__main__":
    sys.exit(main())
