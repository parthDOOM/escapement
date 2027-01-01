#!/usr/bin/env python3
"""Rerun Escapement's main checks on your own machine: `make rerun`.

    python3 scripts/rerun.py [--jobs N] [--only STEP ...] [--list]

Six steps, each a slice of what CI runs in full, each printing what it measured beside the
figure the documents publish. The whole run took 23 minutes on four cores of a laptop. It needs
the tools in .devcontainer/Dockerfile (Python 3.11 with test/requirements.txt, pytest-xdist,
without which the software tests use one core, Icarus Verilog 13, sigrok-cli, and the outside
decoders of test/cosim/outside_decoders.sh). The container has all of them:

    docker build -f .devcontainer/Dockerfile -t escapement-rerun .
    docker run --rm -v "$PWD:/work" -w /work escapement-rerun make rerun

or open a GitHub Codespace on this repository and run `make rerun`.

  quickstart    one program from its source to the pins, on the simulator and the RTL
  certificates  escert on every program, and the admission kernel on every program
  tests         the assembler's, simulator's, checker's and kernel's own tests, the
                contract compiler's smoke tests, and the round-1 held-out programs' tests
  lockstep      the RTL against the simulator, instruction by instruction: the eight
                held-out programs with their bus models, random and corner programs
  judges        sigrok's decoders, written by other people, read the pins; each judge has a
                control (one pulse inverted) that must fail it
  planted       timing bugs planted in dht22, one per mutant: escert must refute each or
                certify it, and no certified mutant may fault on the simulator

Logs and a summary go to build/rerun/. What CI runs in full, and where its results are, is
in docs/04-VERIFICATION.md.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "build" / "rerun"
PY = sys.executable

# The figures README.md and docs/33-CERTIFICATES.md cite, which are the library's, and round 3's beside them. A change to the library or the kernel that
# moves one of them must change those too; this run then says which differs.
PUBLISHED = {
    "programs": 114,         # firmware/*.asm: 107 library programs, held-out round 3's six and the replay player
    "checked": 113,          # those escert certifies (`make cert` leaves out replay): 107 and 6
    "admitted": 41,          # programs the admission kernel accepts: 39 of the library and 2 of round 3
}

TESTS = ["test_escasm.py", "test_esciss.py", "test_escert.py", "test_escproof.py",
         "test_esccontract.py", "test_packages.py"] + sorted(
    p.name for p in (REPO / "sw" / "tests").glob("test_heldout_*.py"))

# The eight programs of the first held-out round (heldout/RESULTS.md), and three of the
# library's, run with their bus models on the RTL.
LOCKSTEP_FIRMWARE = ["mil1553_rt", "spdif_tx", "microwire_93c46", "dht22", "biss_c",
                     "ps2_host", "snes_pad", "mbus_slave", "uart_rx", "i2c_ctrl", "spi_target"]
LOCKSTEP_RANDOM, LOCKSTEP_CORNER = 40, 20


@dataclass
class Result:
    ok: bool
    measured: str
    expected: str


def log_path(key: str) -> Path:
    return OUT / f"{key}.log"


def run_logged(key: str, cmd: list[str], cwd: Path = REPO, env: dict | None = None) -> tuple[int, str]:
    """Run cmd, write its output to build/rerun/KEY.log, and return (exit code, output)."""
    r = subprocess.run(cmd, cwd=cwd, env=dict(os.environ, **(env or {})),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log_path(key).write_text(r.stdout, encoding="utf-8", newline="\n")
    return r.returncode, r.stdout


def step_quickstart(jobs: int) -> Result:
    code, out = run_logged("quickstart", ["make", "quickstart", f"PYTHON={PY}"])
    agree = "All steps agree." in out
    m = re.search(r"TESTS=(\d+) PASS=(\d+) FAIL=(\d+)", out)
    rtl = f"RTL {m.group(2)} of {m.group(1)} passed" if m else "RTL did not report"
    ok = code == 0 and agree and bool(m) and m.group(3) == "0"
    return Result(ok, f"simulator {'agrees' if agree else 'DISAGREES'}; {rtl}",
                  "simulator agrees; RTL 2 of 2 passed, digest equal")


def step_certificates(jobs: int) -> Result:
    report = OUT / "certificates.json"
    code, _ = run_logged("certificates", [PY, "-m", "escproof", "corpus", "--out", str(report)],
                         env={"PYTHONPATH": str(REPO / "sw")})
    if not report.exists():
        return Result(False, f"escproof corpus exited {code}, no report", "")
    d = json.loads(report.read_text(encoding="utf-8"))
    rows = [r for r in d["rows"] if r["firmware"] != "replay.asm"]
    checked = sum(1 for r in rows if r["escert"] and all(s == "CHECKED" for s in r["escert"]))
    got = {"programs": d["firmware"], "checked": checked, "admitted": d["accepted"]}
    unsound = d["accepted_without_escert_checked"]
    ok = code == 0 and unsound == 0 and checked == len(rows) and got == PUBLISHED
    return Result(ok,
                  f"{checked} of {len(rows)} CHECKED; kernel accepts {got['admitted']} of "
                  f"{got['programs']}; {unsound} accepted without CHECKED",
                  f"{PUBLISHED['checked']} of {PUBLISHED['checked']} CHECKED; kernel accepts "
                  f"{PUBLISHED['admitted']} of {PUBLISHED['programs']}; 0 accepted without CHECKED")


def step_tests(jobs: int) -> Result:
    xml = OUT / "tests.xml"
    par = ["-n", str(jobs)] if importlib.util.find_spec("xdist") and jobs > 1 else []
    code, _ = run_logged("tests", [PY, "-m", "pytest", "-q", *par, f"--junitxml={xml}",
                                   *[f"tests/{t}" for t in TESTS]], cwd=REPO / "sw")
    if not xml.exists():
        return Result(False, f"pytest exited {code}, no results", "")
    s = ET.parse(xml).getroot()
    s = s if s.tag == "testsuite" else s.find("testsuite")
    n, f, e, sk = (int(s.get(k, 0)) for k in ("tests", "failures", "errors", "skipped"))
    return Result(code == 0 and f == 0 and e == 0,
                  f"{n - f - e - sk} passed, {f + e} failed, {sk} skipped ({len(TESTS)} files)",
                  "none failed")


def step_lockstep(jobs: int) -> Result:
    spec = importlib.util.spec_from_file_location("run_parallel", REPO / "test/cosim/run_parallel.py")
    rp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rp)
    err = rp.build()
    if err:
        log_path("lockstep").write_text(err, encoding="utf-8", newline="\n")
        return Result(False, "testbench build failed", "")
    work = [(f"rerun_fw_{fw}", rp.BUS, 1, 0, fw) for fw in LOCKSTEP_FIRMWARE]
    for name, test, seed0, total in [("rand", rp.RANDOM, 1, LOCKSTEP_RANDOM),
                                     ("corner", rp.CORNER, 1_000_000, LOCKSTEP_CORNER)]:
        n = max(1, min(jobs, total))
        for j in range(n):
            count = total // n + (j < total % n)
            if count:
                work.append((f"rerun_{name}{j}", test, seed0, count))
                seed0 += count
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(lambda w: rp.run(*w), work))
    lines, failed, passed = [], 0, 0
    for job, p, f, tail, summary in results:
        lines.append(f"{job:28s} pass={p} fail={f}" + (f"  ({summary})" if summary else ""))
        if f:
            lines.append(tail)
        failed, passed = failed + f, passed + p
    log_path("lockstep").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return Result(failed == 0,
                  f"{passed} cases passed, {failed} failed ({len(LOCKSTEP_FIRMWARE)} programs, "
                  f"{LOCKSTEP_RANDOM} random, {LOCKSTEP_CORNER} corner)",
                  "none failed")


def step_judges(jobs: int) -> Result:
    code, out = run_logged("judges", [PY, "test/cosim/judges.py", "--jobs", str(jobs)])
    m = re.search(r"(\d+) judges; (\d+) pass with a control that fails", out)
    if not m:
        return Result(False, f"judges exited {code} without a total", "")
    n, good = int(m.group(1)), int(m.group(2))
    return Result(code == 0 and n == good and n > 0,
                  f"{good} of {n} judges pass, each with a control that fails",
                  "every judge passes; every control fails")


def step_planted(jobs: int) -> Result:
    code, out = run_logged("planted", [PY, "test/mutation/fw_mutants.py", "--per", "2",
                                       "--jobs", str(jobs), "dht22.asm"])
    m = re.search(r"^\| all \| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \|", out, re.M)
    if not m:
        return Result(False, f"fw_mutants exited {code} without a total", "")
    total, refuted, not_proven, certified, unsound, _invalid, error = map(int, m.groups())
    return Result(code == 0 and unsound == 0 and error == 0,
                  f"{total} mutants: {refuted} refuted, {not_proven} not proven, {certified} "
                  f"certified, {unsound} certified but faulting, {error} errors",
                  "0 certified but faulting, 0 errors")


STEPS: dict[str, tuple[str, Callable[[int], Result]]] = {
    "quickstart": ("One program from its source to the pins", step_quickstart),
    "certificates": ("Timing certificates and the admission kernel, every program", step_certificates),
    "tests": ("The tools' own tests and the held-out programs' tests", step_tests),
    "lockstep": ("RTL against the simulator, in lockstep", step_lockstep),
    "judges": ("Outside decoders read the pins, each with a control", step_judges),
    "planted": ("Bugs planted in a program", step_planted),
}


def tool_versions() -> list[str]:
    def first_line(cmd: list[str]) -> str:
        if not shutil.which(cmd[0]):
            return "not installed"
        r = subprocess.run(cmd, capture_output=True, text=True)
        return (r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr).strip() else "?"
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO,
                            capture_output=True, text=True).stdout.strip() or "?"
    cocotb = importlib.util.find_spec("cocotb")
    return [f"commit {commit}",
            f"python {sys.version.split()[0]}",
            f"iverilog: {first_line(['iverilog', '-V'])}",
            f"sigrok-cli: {first_line(['sigrok-cli', '--version'])}",
            f"cocotb: {'installed' if cocotb else 'not installed'}"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--only", nargs="+", choices=list(STEPS), help="run these steps alone")
    ap.add_argument("--list", action="store_true", help="list the steps and stop")
    args = ap.parse_args()
    if args.list:
        for key, (title, _) in STEPS.items():
            print(f"{key:13s} {title}")
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    print("Escapement rerun", *tool_versions(), sep="\n  ", flush=True)
    keys = args.only or list(STEPS)
    rows, start = [], time.time()
    for i, key in enumerate(keys, 1):
        title, fn = STEPS[key]
        print(f"\n[{i}/{len(keys)}] {title} ({key}) ...", flush=True)
        t0 = time.time()
        try:
            res = fn(args.jobs)
        except Exception as error:          # a missing tool: say so and go on to the next step
            res = Result(False, f"could not run: {error}", "")
        secs = time.time() - t0
        print(f"      {'PASS' if res.ok else 'FAIL'}  {res.measured}", flush=True)
        if res.expected:
            print(f"      expected: {res.expected}", flush=True)
        print(f"      {secs:.0f} s; log: {log_path(key).relative_to(REPO)}", flush=True)
        rows.append((key, res, secs))

    failed = [k for k, r, _ in rows if not r.ok]
    table = ["| Step | Result | Measured | Expected | Time |", "| --- | :---: | --- | --- | ---: |"]
    table += [f"| {k} | {'pass' if r.ok else 'FAIL'} | {r.measured} | {r.expected} | {s:.0f} s |"
              for k, r, s in rows]
    summary = "\n".join(["# Escapement rerun", "", *[f"- {v}" for v in tool_versions()], "",
                         *table, "", f"Total {time.time() - start:.0f} s."]) + "\n"
    (OUT / "summary.md").write_text(summary, encoding="utf-8", newline="\n")
    print("\n" + "\n".join(table))
    print(f"\n{len(rows) - len(failed)} of {len(rows)} steps pass in {(time.time() - start) / 60:.1f} "
          f"minutes; summary in build/rerun/summary.md.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
