#!/usr/bin/env python3
"""The harness of held-out round 2 (README.md): the same checks for every protocol, fixed
before the first is written.

    python heldout/round2/harness.py copy ROLE NAME OUT      a stripped copy for one session
    python heldout/round2/harness.py check NAME [--rtl] [--mutants] [--judge]
    python heldout/round2/harness.py selftest [--rtl] [--judge]

A protocol NAME is these files, each from its own writer (README.md, The hand-in):

- `sheets/NAME.md`, the interface sheet (the model session): pins, parameters, the host's
  mailbox words both ways, and what the model checks;
- `sw/escmodels/NAME.py`, the bus model (the model session);
- `cases/NAME.py`, the bus-model cases (the model session): `PROGRAM`, the program's file
  name in `firmware/`, and `CASES = {case: (equ, ticks, factory)}`, a factory as
  `test/cosim/fw_cases.py` defines one (board, host, check[, bank B board]); optionally
  `JUDGES`, sigrok judges as `test/cosim/judges.py` defines them;
- `handins/NAME.json`, the hand-in (the firmware session): `{"program": file, "builds":
  [equ, ...]}`, each build a set of `.equ` values at which the program is to be certified.

The program itself is `firmware/PROGRAM`. A program takes its clock as `.default CLK_KHZ`
and its other parameters as `.default` names; equ values are set as `fw_cases.fw_image` sets
them. Once the program is in `firmware/`, its cases join `fw_cases.FIRMWARE_CASES`, so the
co-simulation, the proof table, the outside judges and the planted timing bugs run them as
they run every shipped program.

`check` runs, and writes `results/NAME.json`:

1. the certificate: every build assembles and every context is CHECKED, and so is the image
   of every case (a case may run the program at values the hand-in's builds do not name); a
   value set for a parameter the program does not have is an error, not a default build;
2. every case on the instruction-set simulator, which must end with no error from the case's
   check and no fault, and two controls on each, which the case's check must catch:
   - one bit wrong: a pulse of the busiest line inverted, on the wire, so the chip and the
     models both see it: the one nearest the middle of its edges that is no longer than its
     median pulse, so a bit and not the idle between two messages;
   - the clock off by two: the models stepped twice for each chip tick (the chip at half
     speed, as the device sees it) and once for every two (twice as fast); at least one of
     the two must be caught;
3. with --rtl, lockstep co-simulation of every case on the RTL (test/cosim, Icarus);
4. with --mutants, the planted timing bugs (test/mutation/fw_mutants.py) in the program;
5. with --judge, each sigrok judge of the cases file, with its control, which must be read
   and found wrong: a decoder that fails on it shows nothing.

A hand-in with no build, no case or no judge (when asked for) fails: there is nothing it
passed. An exception in a check is that check's error, and the rest still run.

The FPGA bench (bring-up stage 5 and the analyser) and a real part are run with the owner
at the bench, on the programs in `firmware/`, and recorded in RESULTS.md.

`selftest` runs the same checks on three programs of round 1 as if they were hand-ins, and on
a broken hand-in, which must fail: the harness's own control.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import re
import statistics
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
FW = REPO / "firmware"
COSIM = REPO / "test" / "cosim"
sys.path[:0] = [str(REPO / "sw"), str(COSIM)]
# The round's base commit, which every session's copy comes from (README.md)
BASE = "1a7eeff219eb03546207da5a65f087c7c4149ccb"

# ------------------------------------------------------------------------- stripped copies
# What each session's copy holds; everything else in the base commit is left out.
KEEP = {
    "firmware": ["docs/", "isa/", "sw/escasm/", "sw/esciss/", "sw/escert/",
                 "sw/escmodels/board.py", "sw/escmodels/host.py",
                 "test/requirements.txt", "LICENSE", "heldout/round2/README.md"],
    "model": ["sw/escmodels/", "test/requirements.txt", "LICENSE", "heldout/round2/README.md"],
}
# The firmware copy's escmodels package: the board and the host, no device model.
FW_MODELS_INIT = ('"""The board and the host script only: this copy has no device models."""\n\n'
                  "from .board import Board, Device, SplitBoard  # noqa: F401\n"
                  "from .host import HostFeed, HostScript  # noqa: F401\n")


def kept(role: str, path: str) -> bool:
    return any(path == k or (k.endswith("/") and path.startswith(k)) for k in KEEP[role])


def copy(role: str, name: str, out: Path, base: str = "HEAD", record: bool = True) -> list[str]:
    """Extract the commit `base`'s files (the command's default is the round's base commit) that `role` may see into `out` (no .git, so no
    history), with the protocol's sheet for the firmware session, and write the list of
    files and their SHA-256 to out/COPY-MANIFEST.txt and to copies/NAME-ROLE.txt."""
    if role not in KEEP:
        raise SystemExit(f"copy: role is one of {sorted(KEEP)}")
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"copy: {out} is not empty")
    commit = subprocess.run(["git", "rev-parse", base], cwd=REPO, capture_output=True,
                            text=True, check=True).stdout.strip()
    tar = subprocess.run(["git", "archive", "--format=tar", commit], cwd=REPO,
                         capture_output=True, check=True).stdout
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        for m in t.getmembers():
            if m.isfile() and kept(role, m.name):
                files[m.name] = t.extractfile(m).read()
    if role == "firmware":
        files["sw/escmodels/__init__.py"] = FW_MODELS_INIT.encode()
        sheet = HERE / "sheets" / f"{name}.md"
        if not sheet.exists():
            raise SystemExit(f"copy: the firmware session needs {sheet.relative_to(REPO).as_posix()} first")
        files[f"heldout/round2/sheets/{name}.md"] = sheet.read_bytes()
    lines = [f"# held-out round 2: the {role} session's copy for {name}, base {commit}"]
    for p in sorted(files):
        dst = out / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(files[p])
        lines.append(f"{hashlib.sha256(files[p]).hexdigest()}  {p}")
    text = "\n".join(lines) + "\n"
    (out / "COPY-MANIFEST.txt").write_text(text, encoding="utf-8", newline="\n")
    if record:
        rec = HERE / "copies" / f"{name}-{role}.txt"
        rec.parent.mkdir(exist_ok=True)
        rec.write_text(text, encoding="utf-8", newline="\n")
    return sorted(files)


# ------------------------------------------------------------------------------ protocols
def load_cases(name: str):
    path = HERE / "cases" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"heldout_round2_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def protocol(name: str) -> dict:
    """A round-2 protocol: its hand-in and its cases (registered in FIRMWARE_CASES)."""
    hand = json.loads((HERE / "handins" / f"{name}.json").read_text(encoding="utf-8"))
    mod = load_cases(name)
    if hand["program"] != mod.PROGRAM:
        raise SystemExit(f"{name}: the hand-in's program {hand['program']} is not the cases' {mod.PROGRAM}")
    import fw_cases
    missing = [c for c in mod.CASES if c not in fw_cases.FIRMWARE_CASES]
    if missing:
        raise SystemExit(f"{name}: cases {missing} not registered (is firmware/{mod.PROGRAM} there?)")
    return {"program": hand["program"], "builds": hand["builds"], "cases": list(mod.CASES),
            "judges": list(getattr(mod, "JUDGES", []))}


# Round 1's programs, as the self-test hands them in (the clocks RESULTS.md gives).
ROUND1 = {
    "dht22": {"program": "dht22.asm", "cases": ["dht22"],
              "builds": [{"CLK_KHZ": 4000}, {"CLK_KHZ": 25000}, {"CLK_KHZ": 50000}]},
    "ps2_host": {"program": "ps2_host.asm", "cases": ["ps2_host"],
                 "builds": [{"CLK_KHZ": 4000}, {"CLK_KHZ": 25000}, {"CLK_KHZ": 50000}]},
    "mbus_slave": {"program": "mbus_slave.asm", "cases": ["mbus_slave"],
                   "builds": [{"CLK_KHZ": 4000, "BAUD": 2400}, {"CLK_KHZ": 25000, "BAUD": 9600},
                              {"CLK_KHZ": 50000, "BAUD": 38400}]},
}
# The broken hand-in: ps2_host's request to send cut to 45 us (more than 60 us needed), as
# round 1's own control did, with the program's own .assert against it relaxed; the case must
# fail on it.
BROKEN = ("ps2_host", [(".default RTS_US, 100", ".default RTS_US, 45"),
                       (".assert 60 < RTS_US <= 1000", ".assert 0 < RTS_US <= 1000")])
# The certificate's control: i2c_ctrl with the stuck-bus handler's historic bug (its release
# EMIT 4 ticks late, sw/tests/test_escert.py), which escert must refuse.
LATE = ("i2c_ctrl.asm", "ADDI  r1, 14", "ADDI  r1, 8")
# Judges of shipped programs the self-test runs, to check the judge runner and its control.
SELF_JUDGES = ("i2c_ctrl", "ps2_device", "uart_rx")


# ---------------------------------------------------------------------------- the checks
def known(program, equ: dict, src: str | None = None):
    """Raise if `equ` names a parameter the program does not have (a paged image's is not
    checked: its files share names)."""
    if isinstance(program, dict):
        return
    text = src if src is not None else (FW / program).read_text(encoding="utf-8")
    unknown = [k for k in equ if not re.search(rf"^\s*\.default\s+{re.escape(k)}\b", text, re.M)]
    if unknown:
        raise ValueError(f"{program} has no parameter {', '.join(unknown)}")


def content(image) -> tuple:
    """What an image loads: two builds with the same are one program."""
    return tuple(repr(getattr(image, k)) for k in (
        "words", "entry_pcs", "ctx_enable", "pin_owned", "pin_owner", "pin_od", "tape", "ctx_bank",
        "ctx_pair", "ctx_page", "ctx_span"))


def build(program: str, equ: dict, src: str | None = None):
    """The program with `equ` set, as fw_cases.fw_image sets a case's parameters; `src` is a
    source to build in the program's place (the self-test's broken hand-in)."""
    from escasm import assemble
    known(program, equ, src)
    if src is not None:
        return assemble("".join(f".equ {k}, {v}\n" for k, v in equ.items()) + src,
                        base_dir=FW, name=program)
    mod = program.rsplit(".", 1)[0]
    head = "".join(f".equ {mod}.{k}, {v}\n" for k, v in equ.items())
    return assemble(head + f'.include "{program}"\n', base_dir=FW, name=program)


def check_cert(program: str, builds: list[dict], src: str | None = None, cases=()) -> dict:
    """Every build CHECKED, then the image of every case in `cases` that is none of them."""
    from escert import certify
    import fw_cases
    rows, ok, seen = [], bool(builds), []
    jobs = [({"equ": equ}, lambda equ=equ: build(program, equ, src)) for equ in builds]

    def case_image(c):
        known(fw_cases.FIRMWARE_CASES[c][0], fw_cases.FW_EQU.get(c, {}))
        return fw_cases.fw_image(c, fw_cases.FIRMWARE_CASES[c][0], FW)
    jobs += [({"equ": fw_cases.FW_EQU.get(c, {}), "case": c}, lambda c=c: case_image(c)) for c in cases]
    for row, make in jobs:
        try:
            image = make()
        except Exception as e:             # an .assert of the program, or a syntax error
            rows.append({**row, "error": f"{type(e).__name__}: {e}"})
            ok = False
            continue
        if "case" in row and content(image) in seen:
            continue                       # one of the builds, certified above
        seen.append(content(image))
        certs = certify(image, witness_trials=30)
        good = bool(certs) and all(c.status == "CHECKED" for c in certs)
        ok &= good
        rows.append({**row, "ok": good, "words": image.used_words,
                     "contexts": [k for k, e in enumerate(image.ctx_enable) if e],
                     "paired": [k for k, p in enumerate(image.ctx_pair) if p],
                     "spans": [k for k, s in enumerate(image.ctx_span) if s],
                     "certs": [{"ctx": c.ctx, "status": c.status,
                                "min_lead": None if c.min_lead == float("inf") else int(c.min_lead)}
                               for c in certs]})
    return {"ok": ok, "builds": rows}


class Rec:
    """The levels the chip reads, one per tick (bank A)."""

    def __init__(self, inner):
        self.inner, self.levels = inner, []

    def __call__(self, t, *a):
        v = self.inner(t, *a)
        if t >= 0:
            self.levels.append(v)
        return v


class Flip:
    """One line inverted on the wire for ticks [a, b): what the chip reads, the level the
    devices see next tick, and the board's record."""

    def __init__(self, inner, pin: int, a: int, b: int):
        self.inner, self.mask, self.a, self.b = inner, 1 << pin, a, b
        self.half = self._half if getattr(inner, "half", None) else None

    def _half(self, t, before, during):    # the falling-edge view: the same line, the same fault
        v = self.inner.half(t, before, during)
        return (v & ~self.mask | during & self.mask) if self.a <= t < self.b else v

    def __call__(self, t, *a):
        v = self.inner(t, *a)
        if self.a <= t < self.b:
            v ^= self.mask
            self.inner.bus = v
            if getattr(self.inner, "record", False) and self.inner.history:
                self.inner.history[-1] = v
        return v


class Scaled:
    """The devices stepped num times for every den chip ticks: num/den = 2 shows them the
    chip at half speed, 1/2 at twice its speed."""

    def __init__(self, inner, num: int, den: int):
        self.inner, self.num, self.den = inner, num, den
        self.half = None                   # (no view between ticks at another speed)
        self.acc, self.tm = 0, 0
        self.v = getattr(inner, "pullups", 0xFF)

    def __call__(self, t, *a):
        if t < 0:
            return self.inner(t, *a)
        self.acc += self.num
        while self.acc >= self.den:
            self.v = self.inner(self.tm, *a)
            self.tm += 1
            self.acc -= self.den
        return self.v


def run_case(case: str, image=None, wrap=None, ticks_scale: float = 1.0) -> dict:
    """One case on the ISS. `wrap(bank, board) -> callable` stands between the chip and each
    bank's board. The result: the check's errors, the chip's first fault, the levels by bank."""
    from esciss import Machine
    from esciss.machine import no_board_b
    import fw_cases
    fw, ticks, factory = fw_cases.FIRMWARE_CASES[case]
    if image is None:
        image = fw_cases.fw_image(case, fw, FW)
    board, host, check, *bb = factory()
    wrap = wrap or (lambda bank, bd: bd)
    wa = wrap("A", board)
    a, b = Rec(wa), Rec(wrap("B", bb[0])) if bb else None
    m = Machine(image, board=a, board_b=b or no_board_b, half=getattr(wa, "half", None), record=False)
    if host is not None:
        host.machine = m
    m.run(int(ticks * ticks_scale), stop_when_idle=False)
    try:
        errors = list(check(board, host))
    except Exception as e:                 # a check that cannot read what it got: an error too
        errors = [f"the check raised {type(e).__name__}: {e}"]
    fault = str(m.ff) if getattr(m.ff, "valid", False) else None
    return {"errors": errors, "fault": fault, "levels": {"A": a.levels, "B": b.levels if b else []}}


def busiest(levels: dict) -> tuple[str, int, int, int] | None:
    """(bank, pin, start, end): on the line with the most edges, the pulse nearest the middle
    of them that is no longer than the line's median pulse."""
    best = None
    for bank, pins in (("A", 8), ("B", 5)):
        lv = levels.get(bank, [])
        change = [(t, lv[t] ^ lv[t - 1]) for t in range(1, len(lv)) if lv[t] != lv[t - 1]]
        for p in range(pins):
            e = [t for t, x in change if x >> p & 1]
            if len(e) >= 3 and (best is None or len(e) > len(best[2])):
                best = (bank, p, e)
    if best is None:
        return None
    bank, p, e = best
    width = [z - a for a, z in zip(e, e[1:])]
    med, mid = statistics.median_low(width), (len(width) - 1) / 2
    i = min((k for k, w in enumerate(width) if w <= med), key=lambda k: abs(k - mid))
    return bank, p, e[i], e[i + 1]


def safe_case(case: str, *args, **kw) -> dict:
    """run_case, with an exception (a source that does not assemble, a host or a board that
    raises) as the case's error."""
    try:
        return run_case(case, *args, **kw)
    except Exception as e:
        return {"errors": [f"{type(e).__name__}: {e}"], "fault": None, "levels": {}, "raised": True}


def check_iss(cases: list[str], image_for=None) -> dict:
    rows, ok = [], bool(cases)
    for case in cases:
        try:
            image = image_for(case) if image_for else None
        except Exception as e:
            rows.append({"case": case, "ok": False, "controls_ok": False, "fault": None,
                         "errors": [f"{type(e).__name__}: {e}"], "flip": {"caught": False},
                         "clock": {"half_speed": {"caught": False}, "double_speed": {"caught": False}}})
            ok = False
            continue
        clean = safe_case(case, image)
        row = {"case": case, "errors": clean["errors"][:5], "fault": clean["fault"]}
        row["ok"] = not clean["errors"] and clean["fault"] is None

        def control(r):                    # (a run that raised is no catch: the check never judged it)
            return {"caught": bool(r["errors"]) and not r.get("raised"), "errors": r["errors"][:3],
                    "fault": r["fault"]}
        pulse = busiest(clean["levels"])
        if pulse is None:
            row["flip"] = {"caught": False, "note": "no line with three edges"}
        else:
            bank, p, a, b = pulse
            r = safe_case(case, image, wrap=lambda bk, bd: Flip(bd, p, a, b) if bk == bank else bd)
            row["flip"] = {"bank": bank, "pin": p, "ticks": [a, b], **control(r)}
        slow = safe_case(case, image, wrap=lambda bk, bd: Scaled(bd, 2, 1))
        fast = safe_case(case, image, wrap=lambda bk, bd: Scaled(bd, 1, 2), ticks_scale=2)
        row["clock"] = {"half_speed": control(slow), "double_speed": control(fast)}
        row["controls_ok"] = row["flip"]["caught"] and (row["clock"]["half_speed"]["caught"]
                                                       or row["clock"]["double_speed"]["caught"])
        ok &= row["ok"] and row["controls_ok"]
        rows.append(row)
    return {"ok": ok, "cases": rows}


def check_rtl(cases: list[str]) -> dict:
    """Lockstep co-simulation of the cases (test_cosim.test_firmware_with_bus_models)."""
    import os
    import run_parallel as rp
    # cocotb's make finds cocotb-config on PATH: the environment this harness runs in
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")
    err = rp.build()
    if err:
        return {"ok": False, "error": err[-1500:]}
    # each case its own simulator process, side by side (ROUND2_RTL_JOBS, default 4), each with
    # its own results file: the same comparisons as one process running them in turn
    from concurrent.futures import ThreadPoolExecutor
    jobs = max(1, int(os.environ.get("ROUND2_RTL_JOBS", "4")))
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        res = list(pool.map(lambda c: rp.run(f"round2_{c}", rp.BUS, 0, 0, firmware=c), cases))
    passed = sum(r[1] for r in res)
    fails = sum(r[2] for r in res)
    tail = "\n".join(f"{c}: {r[3][-1200:]}" for c, r in zip(cases, res) if r[2])
    return {"ok": bool(cases) and passed == len(cases) and fails == 0, "passed": passed, "failed": fails,
            "cases": {c: ("pass" if r[1] and not r[2] else "FAIL") for c, r in zip(cases, res)},
            "tail": tail[-3000:]}


def check_mutants(program: str, jobs: int = 4) -> dict:
    out = HERE / "results" / f"{program.rsplit('.', 1)[0]}-mutants.json"
    out.parent.mkdir(exist_ok=True)
    r = subprocess.run([sys.executable, str(REPO / "test" / "mutation" / "fw_mutants.py"), program,
                        "--jobs", str(jobs), "--json", str(out)], cwd=REPO, capture_output=True, text=True)
    tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
    return {"ok": r.returncode == 0, "json": str(out.relative_to(REPO)), "tail": tail}


def check_judges(judges: list) -> dict:
    import judges as J
    rows, ok = [], bool(judges)
    if judges and J.SIGROK is None:
        return {"ok": False, "error": "sigrok-cli is not on the PATH", "judges": []}
    for j in judges:
        try:                               # exactly what judges.py does with it
            _, lines, good, caught = J.judge_one(j)
        except Exception as e:
            lines, good, caught = [f"ERROR {type(e).__name__}: {e}"], False, False
        ok &= good and caught
        rows.append({"case": j.case, "decoder": j.by or j.stack[-1].split(":")[0], "ok": good,
                     "control_caught": caught, "lines": lines[:8]})
    return {"ok": ok, "judges": rows}


def check(name: str, p: dict, rtl=False, mutants=False, judge=False, jobs=4, write=True) -> dict:
    res = {"name": name, "program": p["program"]}
    res["cert"] = check_cert(p["program"], p["builds"], cases=p["cases"])
    res["iss"] = check_iss(p["cases"])
    if rtl:
        res["rtl"] = check_rtl(p["cases"])
    if mutants:
        res["mutants"] = check_mutants(p["program"], jobs)
    if judge:
        res["judge"] = check_judges(p["judges"])
    res["ok"] = all(v["ok"] for k, v in res.items() if isinstance(v, dict) and "ok" in v)
    if write:
        out = HERE / "results" / f"{name}.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8", newline="\n")
    return res


def summary(res: dict) -> list[str]:
    out = [f"{res['name']}: {'PASS' if res['ok'] else 'FAIL'}"]
    c = res["cert"]
    for b in c["builds"]:
        what = f"case {b['case']} {b['equ']}" if "case" in b else f"{b['equ']}"
        if "error" in b:
            out.append(f"  cert {what}: {b['error']}")
        else:
            leads = ", ".join(f"ctx {x['ctx']} {x['status']} lead {x['min_lead']}" for x in b["certs"])
            out.append(f"  cert {what}: {b['words']} words; {leads}")
    if not c["builds"] or not res["iss"]["cases"]:
        out.append("  a hand-in with no build or no case: nothing was checked")
    for r in res["iss"]["cases"]:
        cl = r["clock"]
        got = "clean" if r["ok"] else f"errors {r['errors'][:2]} fault {r['fault']}"
        out.append(f"  iss {r['case']}: {got}; "
                   f"controls: bit {'caught' if r['flip']['caught'] else 'MISSED'}, "
                   f"clock x0.5 {'caught' if cl['half_speed']['caught'] else 'missed'}, "
                   f"x2 {'caught' if cl['double_speed']['caught'] else 'missed'}")
    for k in ("rtl", "mutants", "judge"):
        if k in res:
            out.append(f"  {k}: {'pass' if res[k]['ok'] else 'FAIL'}")
            why = res[k].get("error") or res[k].get("tail") if not res[k]["ok"] else None
            if why:
                lines = why if isinstance(why, list) else why.strip().splitlines()
                out += [f"    {x}" for x in lines[-3:]]
    return out


def selftest(rtl=False, judge=False) -> int:
    """Round 1's three programs must pass every check with every control caught; the broken
    hand-in must fail the simulator check."""
    bad = []
    for name, p in ROUND1.items():
        res = check(name, dict(p, judges=[]), rtl=rtl, write=False)
        print("\n".join(summary(res)))
        if not res["ok"]:
            bad.append(f"{name} did not pass")
    name, patch = BROKEN
    src = (FW / ROUND1[name]["program"]).read_text()
    for a, b in patch:
        if src.count(a) != 1:
            raise SystemExit(f"selftest: {a!r} is not once in {name}'s source")
        src = src.replace(a, b)
    import fw_cases
    equ = fw_cases.FW_EQU.get(name, {})
    broken = build(ROUND1[name]["program"], equ, src=src)
    r = check_iss(ROUND1[name]["cases"], image_for=lambda case: broken)
    caught = not r["cases"][0]["ok"]
    print(f"broken hand-in ({name}, {patch[0][1]}): "
          f"{'FAILED, as it must' if caught else 'PASSED: the harness misses it'} {r['cases'][0]['errors'][:2]}")
    if not caught:
        bad.append("the broken hand-in passed")
    prog, a, b = LATE
    src = (FW / prog).read_text()
    if src.count(a) != 1:
        raise SystemExit(f"selftest: {a!r} is not once in {prog}")
    late = check_cert(prog, [{}], src=src.replace(a, b))
    st = [c["status"] for r in late["builds"] for c in r.get("certs", [])]
    print(f"late hand-in ({prog}, {b}): certificate {'refused, as it must' if not late['ok'] else 'GIVEN'} {st}")
    if late["ok"]:
        bad.append("escert certified the late hand-in")
    if judge:
        import judges as J
        js = [j for j in J.JUDGES if j.case in SELF_JUDGES]
        r = check_judges(js)
        print(f"judges: {'pass' if r['ok'] else 'FAIL'} " + "; ".join(
            f"{x['case']} {x['decoder']} {'ok' if x['ok'] else 'FAIL'} control {'caught' if x['control_caught'] else 'MISSED'}"
            for x in r["judges"]))
        if not r["ok"]:
            bad.append("a judge or its control")
    print("selftest: " + ("PASS" if not bad else "FAIL: " + "; ".join(bad)))
    return 0 if not bad else 1


def main() -> int:
    ap = argparse.ArgumentParser(prog="harness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("copy")
    c.add_argument("role", choices=sorted(KEEP))
    c.add_argument("name")
    c.add_argument("out", type=Path)
    c.add_argument("--base", default=BASE, help="default: the round's base commit")
    k = sub.add_parser("check")
    k.add_argument("name")
    for s in (k, sub.add_parser("selftest")):
        s.add_argument("--rtl", action="store_true")
        s.add_argument("--judge", action="store_true")
    k.add_argument("--mutants", action="store_true")
    k.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    if a.cmd == "copy":
        files = copy(a.role, a.name, a.out, a.base)
        print(f"copy: {len(files)} files for the {a.role} session in {a.out}")
        return 0
    if a.cmd == "selftest":
        return selftest(a.rtl, a.judge)
    res = check(a.name, protocol(a.name), a.rtl, a.mutants, a.judge, a.jobs)
    print("\n".join(summary(res)))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
