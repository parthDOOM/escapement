#!/usr/bin/env python3
"""How strict are the judges? The bus models' checks, measured without mutating them.

    python test/mutation/judge_probe.py clean   [--json FILE] [CASE ...]
    python test/mutation/judge_probe.py mutants --fw-mutants FILE [--json FILE] [--jobs J]
    python test/mutation/judge_probe.py report  FILE ...
    python -m pytest -p judge_probe ...           (JUDGE_PROBE_DIR=DIR: the unit tests' runs)

A firmware case passes when its bus models (sw/escmodels) report nothing. A model that
cannot report, or whose limits no case comes near, passes broken firmware too. Mutation
analysis is the usual measure of such an oracle (Jahangirova, Clark, Harman and Tonella,
ISSTA 2016): plant faults in the checks and see whether a test notices. Most of what it
would find here can be read off one run instead, because the checks are comparisons:

- a report (an append to a list named like violations or errors, or a raise) that never
  runs in any test is a check that no test trips; deleting it would go unnoticed;
- a comparison `a < b` moved by d (a limit loosened or tightened by d ticks) changes its
  outcome somewhere exactly when some evaluation had |a - b| <= d. Recording, for every
  comparison, the smallest |a - b| seen on each outcome gives the weak-mutation result
  (Howden, IEEE TSE 1982; Offutt and Lee, IEEE TSE 1994) for every such edit at once.
  Weak kills are necessary, not sufficient: the changed outcome must also reach a verdict,
  which only running the mutant (strong mutation) shows.

The models are rewritten as they are imported (an import hook; no file changes): each
single comparison becomes a call that evaluates it, records the outcome and the distance,
and returns the same result, and each report statement first counts a hit. A comparison
that is the test of an `if` whose branch reports is a guard, and its failing side is the
side that reports; on a passing run the smallest distance on the other side is the case's
margin against that limit.

`clean` runs every co-simulation case (test/cosim/fw_cases.py) on the ISS with the shipped
firmware. `mutants` rebuilds the certified firmware mutants that have a bench (from a
fw-mutants run's JSON) and runs their benches: which report sites fire for each, so each
broken mutant is seen by a set of checks, and a check that is the only one to see some
mutant is load-bearing. `report` merges runs into tables.
"""

from __future__ import annotations

import argparse
import ast
import importlib.abc
import importlib.machinery
import json
import os
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MODELS = "escmodels"
REPORT_RE = re.compile(r"violation|error|errs|bad|fault|problem|fail|mismatch|contention",
                       re.IGNORECASE)
REL = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
EQ = {ast.Eq: "==", ast.NotEq: "!="}
OPS = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
       ">=": lambda a, b: a >= b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b}


# ---------------------------------------------------------------------------------------
# the collector

class Collector:
    """Per site: for a comparison, [n_true, n_false, min |a-b| when true, min when false,
    min relative |a-b|/max(|a|,|b|) when true, when false]; for a report, its hit count.
    `fired` is the set of report sites hit since the last reset (one mutant's run)."""

    def __init__(self):
        self.sites: dict[str, dict] = {}     # id -> metadata
        self.cmp: dict[str, list] = {}
        self.hits: dict[str, int] = {}
        self.fired: set[str] = set()
        self.sums: dict | None = None        # site -> [count, sum of a - b], when tracked

    def c(self, site, a, b, op):
        r = OPS[op](a, b)
        self._record(site, r, a, b)
        return r

    def g(self, site, a, b, op):
        """A guard: recorded as itself and, when it sits in a helper that several checks
        call (`_viol(t, "tLOW", got, need)`), also per calling line of the same file, so
        each limit gets its own record."""
        r = OPS[op](a, b)
        self._record(site, r, a, b)
        caller = _caller(site)
        if caller:
            self._record(caller, r, a, b)
        return r

    def _record(self, site, r, a, b):
        if self.sums is not None and type(a) in (int, float) and type(b) in (int, float):
            t = self.sums.get(site)
            if t is None:
                t = self.sums[site] = [0, 0.0]
            t[0] += 1
            t[1] += a - b
        s = self.cmp.get(site)
        if s is None:
            s = self.cmp[site] = [0, 0, None, None, None, None]
        k = 0 if r else 1
        s[k] += 1
        if type(a) in (int, float) and type(b) in (int, float):
            d = abs(a - b)
            if s[2 + k] is None or d < s[2 + k]:
                s[2 + k] = d
            m = max(abs(a), abs(b))
            rel = d / m if m else 0.0
            if s[4 + k] is None or rel < s[4 + k]:
                s[4 + k] = rel

    def h(self, site):
        for s in (site, _caller(site)):
            if s:
                self.hits[s] = self.hits.get(s, 0) + 1
                self.fired.add(s)

    def snapshot(self) -> dict:
        return {"sites": self.sites, "cmp": self.cmp, "hits": self.hits}


COLLECTOR = Collector()


def _caller(site: str) -> str | None:
    """`site@line` for the line of the same file that called the function holding `site`
    (frames: _caller, the collector method, that function, its caller), else None."""
    f = sys._getframe(2)
    up = f.f_back
    if up is not None and up.f_code.co_filename == f.f_code.co_filename:
        return f"{site}@{up.f_lineno}"
    return None


# ---------------------------------------------------------------------------------------
# the rewrite

def _is_report(stmt) -> bool:
    if isinstance(stmt, ast.Raise):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        f = stmt.value.func
        if isinstance(f, ast.Attribute) and f.attr in ("append", "extend"):
            v = f.value
            name = v.id if isinstance(v, ast.Name) else v.attr if isinstance(v, ast.Attribute) else ""
            return bool(REPORT_RE.search(name))
    return False


def _reports_in(body) -> bool:
    for stmt in body:
        for n in ast.walk(stmt):
            if isinstance(n, ast.stmt) and _is_report(n):
                return True
    return False


def _guards(test, fail_if_true: bool, out: dict):
    """The comparisons in an if's test, each with the outcome on which the test (and so the
    reporting branch) is taken: through `not`, `and` and `or`."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        _guards(test.operand, not fail_if_true, out)
    elif isinstance(test, ast.BoolOp):
        for v in test.values:
            _guards(v, fail_if_true, out)
    elif isinstance(test, ast.Compare) and len(test.ops) == 1:
        out[id(test)] = fail_if_true


class Rewrite(ast.NodeTransformer):
    def __init__(self, module: str, source: str, coll: Collector):
        self.module, self.source, self.coll = module, source, coll
        self.guard: dict[int, bool] = {}

    def _site(self, node, kind, **meta) -> str:
        sid = f"{self.module}:{node.lineno}:{node.col_offset}"
        text = ast.get_source_segment(self.source, node) or ""
        self.coll.sites[sid] = {"module": self.module, "line": node.lineno, "kind": kind,
                                "text": " ".join(text.split())[:100], **meta}
        return sid

    def visit_If(self, node):
        if _reports_in(node.body):               # (an elif that reports too has its own test)
            _guards(node.test, True, self.guard)
        elif _reports_in(node.orelse) and not _reports_in(node.body):
            _guards(node.test, False, self.guard)
        return self._stmts(node)

    def _stmts(self, node):
        self.generic_visit(node)
        for field in ("body", "orelse", "finalbody"):
            body = getattr(node, field, None)
            if isinstance(body, list) and body and isinstance(body[0], ast.stmt):
                setattr(node, field, self._with_hits(body))
        return node

    visit_For = visit_While = visit_With = visit_Try = visit_FunctionDef = _stmts
    visit_AsyncFunctionDef = visit_ClassDef = visit_Module = visit_ExceptHandler = _stmts

    def _with_hits(self, body):
        out = []
        for stmt in body:
            if _is_report(stmt):
                sid = self._site(stmt, "raise" if isinstance(stmt, ast.Raise) else "report")
                call = ast.Expr(ast.Call(ast.Attribute(ast.Name("_jp_", ast.Load()), "h", ast.Load()),
                                         [ast.Constant(sid)], []))
                out.append(ast.copy_location(call, stmt))
            out.append(stmt)
        return out

    def visit_Compare(self, node):
        self.generic_visit(node)
        if len(node.ops) != 1:
            return node
        op = REL.get(type(node.ops[0])) or EQ.get(type(node.ops[0]))
        if op is None:
            return node
        fail = self.guard.get(id(node))
        sid = self._site(node, "guard" if fail is not None else "compare", op=op,
                         **({"fail_if": fail} if fail is not None else {}))
        call = ast.Call(ast.Attribute(ast.Name("_jp_", ast.Load()), "g" if fail is not None else "c",
                                      ast.Load()),
                        [ast.Constant(sid), node.left, node.comparators[0], ast.Constant(op)], [])
        return ast.copy_location(call, node)


class _Loader(importlib.machinery.SourceFileLoader):
    """Compiles from source through Rewrite, never from or to a .pyc."""

    def get_code(self, fullname):
        path = self.get_filename(fullname)
        source = self.get_data(path).decode("utf-8")
        tree = Rewrite(fullname, source, COLLECTOR).visit(ast.parse(source, path))
        ast.fix_missing_locations(tree)
        return compile(tree, path, "exec", dont_inherit=True)

    def exec_module(self, module):
        module.__dict__["_jp_"] = COLLECTOR
        super().exec_module(module)


class _Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname != MODELS and not fullname.startswith(MODELS + "."):
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        if spec is None or not str(spec.origin).endswith(".py"):
            return spec
        spec.loader = _Loader(fullname, spec.origin)
        return spec


def install():
    """Instrument escmodels from now on (before anything imports it)."""
    if any(isinstance(f, _Finder) for f in sys.meta_path):
        return
    if any(m == MODELS or m.startswith(MODELS + ".") for m in sys.modules):
        raise RuntimeError("escmodels was imported before the probe was installed")
    sys.meta_path.insert(0, _Finder())


# ---------------------------------------------------------------------------------------
# pytest plugin: python -m pytest -p judge_probe (JUDGE_PROBE_DIR set)

if os.environ.get("JUDGE_PROBE_DIR") and __name__ != "__main__":
    install()

    def pytest_sessionfinish(session, exitstatus):
        d = Path(os.environ["JUDGE_PROBE_DIR"])
        d.mkdir(parents=True, exist_ok=True)
        (d / f"suite-{os.getpid()}.json").write_text(json.dumps(
            {"kind": "suite", **COLLECTOR.snapshot()}), encoding="utf-8")


# ---------------------------------------------------------------------------------------
# runs

def _log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _setup_paths():
    for p in (REPO / "sw", REPO / "test" / "cosim", REPO / "test" / "mutation"):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))


def run_clean(names, out):
    """Every co-simulation case on the ISS with the shipped firmware: per case, its verdict
    and the guards' margins on that case."""
    install()
    _setup_paths()
    import fw_cases
    from esciss import Machine
    from esciss.machine import no_board_b
    cases = fw_cases.FIRMWARE_CASES
    names = names or sorted(cases)
    per_case, t0 = {}, time.time()
    for i, name in enumerate(names):
        fw, ticks, factory = cases[name]
        before = {k: list(v) for k, v in COLLECTOR.cmp.items()}
        COLLECTOR.cmp = {}
        COLLECTOR.fired = set()
        t = time.time()
        image = fw_cases.fw_image(name, fw, REPO / "firmware")
        board, host, check, *bb = factory()
        m = Machine(image, board=board, board_b=bb[0] if bb else no_board_b,
                    half=getattr(board, "half", None), record=False)
        if host is not None:
            host.machine = m
        problems = []
        try:
            m.run(ticks, stop_when_idle=False)
            problems = [str(x)[:120] for x in check(board, host)]
        except Exception as e:                # noqa: BLE001
            problems = [f"{type(e).__name__}: {e}"[:120]]
        per_case[name] = {"fw": fw if isinstance(fw, str) else sorted(fw.values()),
                          "problems": problems, "fired": sorted(COLLECTOR.fired),
                          "cmp": COLLECTOR.cmp, "seconds": round(time.time() - t, 1)}
        for k, v in per_case[name]["cmp"].items():   # merge into the totals
            b = before.get(k)
            before[k] = v if b is None else _merge_cmp(b, v)
        COLLECTOR.cmp = before
        _log(f"clean {i + 1}/{len(names)} {name}: {'PASS' if not problems else problems[0]} "
             f"({per_case[name]['seconds']} s, {len(per_case[name]['fired'])} reports, "
             f"{time.time() - t0:.0f} s total)")
    data = {"kind": "clean", **COLLECTOR.snapshot(), "cases": per_case}
    if out:
        Path(out).write_text(json.dumps(data), encoding="utf-8")
    return data


def _merge_cmp(a, b):
    def lo(x, y):
        return y if x is None else x if y is None else min(x, y)
    return [a[0] + b[0], a[1] + b[1], lo(a[2], b[2]), lo(a[3], b[3]), lo(a[4], b[4]), lo(a[5], b[5])]


def _mutant_job(job):
    """One certified firmware mutant: rebuild it and run its benches with the probe."""
    fw, op, line, var = job
    install()
    _setup_paths()
    import fw_mutants as fm
    src = (fm.FW / fw).read_text().split("\n")
    new = next(s[2] for s in fm.mutants("\n".join(src)) if s[0] == op and s[1] == line)
    src[line - 1] = new
    image = fm.build(fw, "\n".join(src), var)
    out = []
    for name, ticks, factory in fm.benches(fw, var):
        COLLECTOR.fired = set()
        w, problems = fm.bench_witness_one(image, name, ticks, factory)
        out.append({"bench": name, "fault": bool(w), "problems": problems or [],
                    "fired": sorted(COLLECTOR.fired)})
    return {"fw": fw, "op": op, "line": line, "build": var, "benches": out,
            "sites": COLLECTOR.sites}


def _completed(ex, fn, jobs):
    """Each job's result as it finishes, whatever the order, so that one slow job does not
    hold back the progress log."""
    from concurrent.futures import as_completed
    for f in as_completed([ex.submit(fn, j) for j in jobs]):
        yield f.result()


TRACE: list = []
LAST = [None, None]                   # the last level traced, per bank


def _trace_on():
    """Record every change of what the chip drives (bank A: levels and enables; bank B:
    levels), with its tick, by wrapping the boards the benches build."""
    from escmodels import board as bd
    if getattr(bd.Board, "_traced", False):
        return
    a_call, b_call = bd.Board.__call__, bd.SplitBoard.__call__

    def a(self, t, out, oe):
        v = (out & oe) | (oe << 8)
        if v != LAST[0]:
            LAST[0] = v
            TRACE.append((t, "A", out & oe, oe))
        return a_call(self, t, out, oe)

    def b(self, t, ob):
        if ob != LAST[1]:
            LAST[1] = ob
            TRACE.append((t, "B", ob, 0))
        return b_call(self, t, ob)
    bd.Board.__call__, bd.SplitBoard.__call__, bd.Board._traced = a, b, True


def _compare(clean, mut) -> dict:
    """How a mutant's pin trace differs from the shipped program's on one bench."""
    if clean == mut:
        return {"diff": "none"}
    cv, mv = [x[1:] for x in clean], [x[1:] for x in mut]
    if cv == mv:                              # the same levels in the same order, moved
        shift = max(abs(c[0] - m[0]) for c, m in zip(clean, mut))
        return {"diff": "timing", "max_shift": shift, "changes": len(clean)}
    i = next((k for k, (c, m) in enumerate(zip(cv, mv)) if c != m), min(len(cv), len(mv)))
    return {"diff": "levels", "at": (mut[i][0] if i < len(mut) else clean[i][0]),
            "changes": [len(clean), len(mut)]}


def _waveform_job(job):
    fw, op, line, var = job
    install()
    _setup_paths()
    _trace_on()
    import fw_mutants as fm
    text = (fm.FW / fw).read_text()
    src = text.split("\n")
    src[line - 1] = next(s[2] for s in fm.mutants(text) if s[0] == op and s[1] == line)
    images = {"clean": fm.build(fw, text, var), "mutant": fm.build(fw, "\n".join(src), var)}
    out = []
    for name, ticks, factory in fm.benches(fw, var):
        traces, verdicts = {}, {}
        for k, image in images.items():
            TRACE.clear()
            LAST[:] = [None, None]
            w, problems = fm.bench_witness_one(image, name, ticks, factory)
            traces[k], verdicts[k] = list(TRACE), (bool(w), problems or [])
        out.append({"bench": name, **_compare(traces["clean"], traces["mutant"]),
                    "mutant_problems": verdicts["mutant"][1]})
    return {"fw": fw, "op": op, "line": line, "build": var, "benches": out}


def _margin_job(job):
    """A mutant that only moves edges: which limit guards measured the move? Each bench is
    run with the shipped program and with the mutant, and each guard's smallest distance on
    its passing side is compared."""
    fw, op, line, var = job
    install()
    _setup_paths()
    import fw_mutants as fm
    text = (fm.FW / fw).read_text()
    src = text.split("\n")
    src[line - 1] = next(s[2] for s in fm.mutants(text) if s[0] == op and s[1] == line)
    images = {"clean": fm.build(fw, text, var), "mutant": fm.build(fw, "\n".join(src), var)}
    out = []
    for name, ticks, factory in fm.benches(fw, var):
        stats, sums = {}, {}
        for k, image in images.items():
            COLLECTOR.cmp, COLLECTOR.sums = {}, {}
            fm.bench_witness_one(image, name, ticks, factory)
            stats[k], sums[k] = COLLECTOR.cmp, COLLECTOR.sums
        COLLECTOR.sums = None
        moved = []
        for site in set(stats["clean"]) | set(stats["mutant"]):
            meta = COLLECTOR.sites.get(site.split("@")[0])
            if not meta or meta["kind"] != "guard" or meta["op"] not in ("<", "<=", ">", ">="):
                continue
            pi = 1 if meta["fail_if"] else 0
            c, m = stats["clean"].get(site), stats["mutant"].get(site)
            dc = c[2 + pi] if c else None
            dm = m[2 + pi] if m else None
            if dc != dm or sums["clean"].get(site) != sums["mutant"].get(site):
                moved.append({"site": site, "clean": dc, "mutant": dm,
                              "n": [(sums[k].get(site) or [0])[0] for k in ("clean", "mutant")],
                              "check": meta["text"] + (f" [at: {_line(meta['module'], int(site.split('@')[1]))}]"
                                                       if "@" in site else "")})
        out.append({"bench": name, "moved": sorted(moved, key=lambda x: x["site"])})
    return {"fw": fw, "op": op, "line": line, "build": var, "benches": out}


def run_margins(wave_json, out, jobs):
    """The timing-only mutants of a waveforms run: which guards saw their edges move."""
    wave = json.loads(Path(wave_json).read_text(encoding="utf-8"))["mutants"]
    todo = [(m["fw"], m["op"], m["line"], m.get("build")) for m in wave
            if any(b["diff"] == "timing" for b in m["benches"])
            and not any(b["diff"] == "levels" for b in m["benches"])]
    _log(f"{len(todo)} mutants that only move edges")
    from concurrent.futures import ProcessPoolExecutor
    done, t0 = [], time.time()
    with ProcessPoolExecutor(jobs) as ex:
        for i, r in enumerate(_completed(ex, _margin_job, todo)):
            done.append(r)
            n = sum(len(b["moved"]) for b in r["benches"])
            _log(f"margins {i + 1}/{len(todo)} {r['fw']}:{r['line']} {r['op']}: {n} guard margins moved "
                 f"({time.time() - t0:.0f} s)")
            if out and (i + 1) % 10 == 0:
                Path(out).write_text(json.dumps({"kind": "margins", "mutants": done}), encoding="utf-8")
    if out:
        Path(out).write_text(json.dumps({"kind": "margins", "mutants": done}), encoding="utf-8")
    return done


def run_waveforms(fw_json, out, jobs):
    """The certified mutants whose benches all pass: does the mutant change the pins?"""
    results = json.loads(Path(fw_json).read_text(encoding="utf-8"))
    todo = [(r["fw"], r["op"], r["line"], r.get("build")) for r in results
            if r["result"] == "CHECKED" and "protocol" in r and not any(p for _, p in r["protocol"])]
    _log(f"{len(todo)} certified mutants that pass every bench")
    from concurrent.futures import ProcessPoolExecutor
    done, t0 = [], time.time()
    with ProcessPoolExecutor(jobs) as ex:
        for i, r in enumerate(_completed(ex, _waveform_job, todo)):
            done.append(r)
            kinds = ", ".join(f"{b['bench']}: {b['diff']}"
                              + (f" {b['max_shift']}" if b["diff"] == "timing" else "") for b in r["benches"])
            _log(f"waveform {i + 1}/{len(todo)} {r['fw']}:{r['line']} {r['op']}: {kinds} ({time.time() - t0:.0f} s)")
            if out and (i + 1) % 20 == 0:
                Path(out).write_text(json.dumps({"kind": "waveforms", "mutants": done}), encoding="utf-8")
    if out:
        Path(out).write_text(json.dumps({"kind": "waveforms", "mutants": done}), encoding="utf-8")
    return done


def _changed_since(ref: str) -> set[str]:
    """Firmware files that differ from commit `ref` (a fw-mutants run's lines no longer
    point at the same instructions in them)."""
    import subprocess
    out = subprocess.run(["git", "diff", "--name-only", ref, "--", "firmware"], cwd=REPO,
                         capture_output=True, text=True, check=True).stdout
    return {Path(x).name for x in out.split()}


def run_mutants(fw_json, out, jobs, ref=None):
    results = json.loads(Path(fw_json).read_text(encoding="utf-8"))
    stale = _changed_since(ref) if ref else set()
    todo = [(r["fw"], r["op"], r["line"], r.get("build")) for r in results
            if r["result"] == "CHECKED" and "protocol" in r and r["fw"] not in stale]
    skipped = sum(1 for r in results if r["result"] == "CHECKED" and "protocol" in r and r["fw"] in stale)
    _log(f"{len(todo)} certified mutants with a bench"
         + (f"; {skipped} skipped, their firmware changed since {ref}: {sorted(stale)}" if skipped else ""))
    from concurrent.futures import ProcessPoolExecutor
    done, t0, sites = [], time.time(), {}
    with ProcessPoolExecutor(jobs) as ex:
        for i, r in enumerate(_completed(ex, _mutant_job, todo)):
            sites.update(r.pop("sites"))
            done.append(r)
            bad = sum(1 for b in r["benches"] if b["problems"])
            _log(f"mutant {i + 1}/{len(todo)} {r['fw']}:{r['line']} {r['op']}: "
                 f"{bad} of {len(r['benches'])} benches see it, "
                 f"{len({s for b in r['benches'] for s in b['fired']})} report sites ({time.time() - t0:.0f} s)")
            if out and (i + 1) % 20 == 0:
                Path(out).write_text(json.dumps({"kind": "mutants", "sites": sites, "mutants": done}),
                                     encoding="utf-8")
    data = {"kind": "mutants", "sites": sites, "mutants": done}
    if out:
        Path(out).write_text(json.dumps(data), encoding="utf-8")
    return data


def inventory() -> dict:
    """Every site of every model file, by rewriting each without running it."""
    coll = Collector()
    for p in sorted((REPO / "sw" / MODELS).glob("*.py")):
        name = MODELS if p.stem == "__init__" else f"{MODELS}.{p.stem}"
        src = p.read_text(encoding="utf-8")
        Rewrite(name, src, coll).visit(ast.parse(src, str(p)))
    return coll.sites


def _line(module: str, line: int) -> str:
    import linecache
    f = REPO / "sw" / (module.replace(".", "/") + ".py")
    return " ".join(linecache.getline(str(f), line).split())[:90]


def report(files, out=None) -> dict:
    """Merge clean, suite and mutants runs into the tables (markdown on stdout)."""
    sites = inventory()
    clean_cmp, suite_cmp, suite_hits, clean_hits = {}, {}, {}, {}
    cases, mutants = {}, []
    for f in files:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        tgt = {"clean": clean_cmp, "suite": suite_cmp}.get(d["kind"])
        if tgt is not None:
            for k, v in d["cmp"].items():
                tgt[k] = v if k not in tgt else _merge_cmp(tgt[k], v)
            hits = suite_hits if d["kind"] == "suite" else clean_hits
            for k, v in d["hits"].items():
                hits[k] = hits.get(k, 0) + v
        if d["kind"] == "clean":
            cases.update(d["cases"])
        if d["kind"] == "mutants":
            mutants += d["mutants"]

    def base(k):
        return k.split("@")[0]

    # 1. reports: can each check fail at all?
    reports = {k: v for k, v in sites.items() if v["kind"] == "report"}
    mut_hits = {}
    for m in mutants:
        for b in m["benches"]:
            for s in b["fired"]:
                mut_hits[s] = mut_hits.get(s, 0) + 1
    never = [k for k in reports if not suite_hits.get(k) and not mut_hits.get(k) and not clean_hits.get(k)]
    clean_fired = sorted({base(s) for c in cases.values() for s in c["fired"]})

    # 2. guards (per limit where a helper serves several): margins and weak kills
    rows = []
    for k in sorted({**clean_cmp, **suite_cmp}):
        b = base(k)
        meta = sites.get(b)
        if not meta or meta["kind"] != "guard" or meta["op"] not in ("<", "<=", ">", ">="):
            continue                          # margins only for limits; == has none
        if "@" not in k and any(x.startswith(k + "@") for x in clean_cmp):
            continue                          # reported per calling line instead
        fail_true = meta["fail_if"]
        pi, fi = (1, 0) if fail_true else (0, 1)       # index of the pass / fail outcome
        c, s = clean_cmp.get(k), suite_cmp.get(k)
        rows.append({
            "site": k, "module": meta["module"].split(".")[-1],
            "check": meta["text"] + (f" [at: {_line(meta['module'], int(k.split('@')[1]))}]"
                                     if "@" in k else ""),
            "clean_pass": c[pi] if c else 0, "clean_fail": c[fi] if c else 0,
            "margin": c[2 + pi] if c else None, "margin_rel": c[4 + pi] if c else None,
            "suite_fail": s[fi] if s else 0,
            "fail_dist": min(x for x in ((s or [None] * 6)[2 + fi], (c or [None] * 6)[2 + fi])
                             if x is not None) if ((s and s[2 + fi] is not None) or
                                                  (c and c[2 + fi] is not None)) else None})

    # 3. the firmware mutants: which checks see each broken one
    # A check sees a mutant when its bench's verdict fails: the model reports that fired
    # there, less those the shipped firmware fires on the same bench (expected events such
    # as lin_resp's unanswered header), or else the bench's own comparison of the data.
    seen_by, matrix = {}, []
    expected = {n: set(c["fired"]) for n, c in cases.items()}
    for m in mutants:
        checks = set()
        for b in m["benches"]:
            if not b["problems"]:
                continue
            new = set(b["fired"]) - expected.get(b["bench"], set())
            fired = {s for s in new if "@" in s} or {s for s in new if base(s) == s}
            fired = {s for s in fired if base(s) not in {base(x) for x in fired if "@" in x}} | \
                {s for s in fired if "@" in s}
            checks |= {f"model {s}" for s in fired}
            if not fired:
                checks.add(f"bench {b['bench']}")
        key = f"{m['fw']}:{m['line']} {m['op']}" + (f" ({m['build']})" if m.get("build") else "")
        matrix.append({"mutant": key, "checks": sorted(checks)})
        for ch in checks:
            seen_by.setdefault(ch, []).append(key)
    broken = [x for x in matrix if x["checks"]]
    sole = {}
    for x in broken:
        if len(x["checks"]) == 1:
            sole.setdefault(x["checks"][0], []).append(x["mutant"])

    summary = {"report_sites": len(reports), "never_fired": len(never),
               "clean_fired": clean_fired, "guards": len(rows),
               "guards_without_failing_eval": sum(1 for r in rows if r["fail_dist"] is None),
               "mutants": len(matrix), "broken": len(broken),
               "seen_by_one_check": sum(len(v) for v in sole.values())}
    print("# Judge strength\n")
    print(json.dumps(summary, indent=1))
    print("\n## Report sites no run ever reached\n")
    for k in never:
        print(f"- {k}: {reports[k]['text'][:90]}")
    print("\n## Guards: margin on the shipped cases, closest failing evaluation\n")
    print("| model | check | passes | margin (ticks) | margin | fails seen | closest fail |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: |")
    for r in sorted(rows, key=lambda r: (r["module"], r["site"])):
        mg = "" if r["margin"] is None else f"{r['margin']:.4g}"
        mr = "" if r["margin_rel"] is None else f"{100 * r['margin_rel']:.1f}%"
        fd = "" if r["fail_dist"] is None else f"{r['fail_dist']:.4g}"
        print(f"| {r['module']} | `{r['check'][:70]}` | {r['clean_pass']} | {mg} | {mr} | "
              f"{r['suite_fail'] + r['clean_fail']} | {fd} |")
    print("\n## Checks that alone see a broken firmware mutant\n")
    for ch, ms in sorted(sole.items(), key=lambda x: -len(x[1])):
        print(f"- {ch}: {len(ms)} ({', '.join(ms[:4])}{' ...' if len(ms) > 4 else ''})")
    unseen = [x["mutant"] for x in matrix if not x["checks"]]
    print(f"\n## Certified mutants no check sees ({len(unseen)})\n")
    print(", ".join(unseen))
    data = {"summary": summary, "never": never, "guards": rows, "matrix": matrix}
    if out:
        Path(out).write_text(json.dumps(data, indent=1), encoding="utf-8")
    return data


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("clean")
    c.add_argument("cases", nargs="*")
    c.add_argument("--json")
    m = sub.add_parser("mutants")
    m.add_argument("--fw-mutants", required=True)
    m.add_argument("--json")
    m.add_argument("--jobs", type=int, default=4)
    m.add_argument("--ref", help="the commit the fw-mutants run was made on: mutants of "
                   "firmware changed since are skipped")
    g = sub.add_parser("margins")
    g.add_argument("--waveforms", required=True)
    g.add_argument("--json")
    g.add_argument("--jobs", type=int, default=4)
    w = sub.add_parser("waveforms")
    w.add_argument("--fw-mutants", required=True)
    w.add_argument("--json")
    w.add_argument("--jobs", type=int, default=4)
    r = sub.add_parser("report")
    r.add_argument("files", nargs="+")
    r.add_argument("--json")
    a = ap.parse_args(argv)
    if a.cmd == "report":
        report(a.files, a.json)
        return 0
    if a.cmd == "clean":
        d = run_clean(a.cases, a.json)
        bad = [n for n, r in d["cases"].items() if r["problems"]]
        _log(f"{len(d['cases'])} cases, {len(bad)} with problems: {bad[:10]}")
        return 1 if bad else 0
    if a.cmd == "margins":
        run_margins(a.waveforms, a.json, a.jobs)
        return 0
    if a.cmd == "waveforms":
        run_waveforms(a.fw_mutants, a.json, a.jobs)
        return 0
    if a.cmd == "mutants":
        run_mutants(a.fw_mutants, a.json, a.jobs, a.ref)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
