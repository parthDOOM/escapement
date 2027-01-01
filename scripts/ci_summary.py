#!/usr/bin/env python3
"""Add one check's result to a CI summary file (JSON), for the results page on the site.

    ci_summary.py SUMMARY formal FORMAL_DIR [SPLIT_JSON...]     (split_core.py --json, one a share)
    ci_summary.py SUMMARY bmc    BMC_JSON...                    (split_bmc.py --json, one a share)
    ci_summary.py SUMMARY junit  NAME FILE.xml...
    ci_summary.py SUMMARY cert   LOG
    ci_summary.py SUMMARY equiv  LOG
    ci_summary.py SUMMARY mutation RESULTS_JSON
    ci_summary.py SUMMARY fw-mutants RESULTS_JSON     (fw_mutants.py --merge ... --json)

Each call appends a check {name, status, detail, items} to SUMMARY, creating it with the
commit and run from the GitHub Actions environment. The site's build collects the
summaries of the latest master runs (site/tools/ci_results.py). Exit status is 0 even for
a failed check: the step that ran the check decides whether the job fails.
"""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

# formal-props' and formal-v2's SymbiYosys tasks, by output directory (the bounded core check is formal-bmc's,
# split per assertion group: mode bmc)
QUICK = [
    ("esc_core_cover", "Core cover: each property's precondition is reachable"),
    ("esc_core_ahead", "B1-B9 values registered a cycle early (k-induction)"),
    ("esc_ctx_kind", "P2 never late, per context (k-induction)"),
    ("esc_ctx_cover", "Per-context cover: a stop flushing a queue mid-run, a restarted context queueing again"),
    ("esc_gate_kind", "The core's gated registers equal copies clocked at every edge (k-induction)"),
    ("esc_gate_cover", "Core clock-gate cover"),
    ("esc_pins_kind", "Pin registers and an understudy's driver against the specification (k-induction)"),
    ("esc_pins_cover", "Pin register cover: an understudy drives, the copies differ"),
    ("esc_greg_prove", "G1-G3 clock-gated banks (k-induction)"),
    ("esc_greg_cover", "Clock-gate cover"),
    ("esc_lreg_prove", "G4 latch banks (k-induction)"),
    ("esc_lreg_cover", "Latch bank cover"),
    ("esc_host_prove", "S1 configuration frozen during a run (PDR)"),
    ("esc_host_cover", "Host interface cover"),
    ("esc_host_tape", "Y8 the host takes a fetched tape word in the cycle after its grant (PDR)"),
    ("esc_line_kind", "L2 line unit's registered values (k-induction)"),
    ("esc_top_prove", "C6 live-write grant at the top level (k-induction)"),
    ("esc_top_cover", "Live-write grant cover"),
    ("esc_mon_kind", "M1-M7 bus timing monitor (k-induction)"),
    ("esc_mon_cover", "Bus monitor cover"),
    ("esc_cap_kind", "C1-C5, C7-C12 capture unit, against its reference model (k-induction)"),
    ("esc_cap_cover", "Capture unit cover"),
    ("esc_core_park", "A parked fetch takes the word the store would return (k-induction)"),
    ("esc_core_park_cover", "Parked fetch cover"),
    # (the instruction proof in nine parts)
    ("esc_core_isa_flow", "Each committed instruction does what the semantics say: the commit observed, its outcome, the state, PC and link (k-induction)"),
    ("esc_core_isa_regs", "Each committed instruction does what the semantics say: the registers and the result written (isa_rd) (k-induction)"),
    ("esc_core_isa_vals", "Each committed instruction does what the semantics say: sh, lc, tmr and ish (k-induction)"),
    ("esc_core_isa_time", "Each committed instruction does what the semantics say: the timer-passed flag (k-induction)"),
    ("esc_core_isa_head", "Each committed instruction does what the semantics say: the event FIFO's count and first two entries (k-induction)"),
    ("esc_core_isa_tail", "Each committed instruction does what the semantics say: the event FIFO's last two entries (k-induction)"),
    ("esc_core_isa_tel", "Each committed instruction does what the semantics say: telemetry and the IRQ (k-induction)"),
    ("esc_core_isa_flag", "Each committed instruction does what the semantics say: the flags (k-induction)"),
    ("esc_core_isa_unit", "Each committed instruction does what the semantics say: the first-fault record, and what goes to and comes from the units (k-induction)"),
    ("esc_core_isa_hand", "What an instruction hands the line unit and the monitor is what section 7 says (k-induction)"),
    ("esc_core_isa_grid", "A waiting instruction is retried 4 ticks later, a paired HALT 2 (k-induction)"),
    ("esc_core_isa_cover", "Instruction checker cover"),
    ("esc_core_monh", "M14-M15 what the core hands the bus monitor (k-induction)"),
    ("esc_core_monh_cover", "Monitor hand-off cover"),
    ("esc_host_check_kind", "X1-X11 host interface against its protocol model (k-induction)"),
    ("esc_host_check_kind_open", "X1-X11 with the frame engine's clock gate held open, for the two covers"),
    ("esc_host_check_cover", "Host protocol model cover: every strobe and write"),
    ("esc_host_check_cover_spec", "Host protocol cover at the protocol's timing: a run starts, X1 compares a MISO bit"),
    ("esc_core_tape", "Y1-Y7 the tape port's users against its model (k-induction)"),
    ("esc_core_tape_cover", "Tape path cover"),
    ("esc_tape_macro_cover", "Tape memory macro cover"),
    ("esc_core_dg", "DG1-DG3 execution digest against its model (k-induction)"),
    ("esc_core_dg_cover", "Digest cover: every kind of active edge"),
    # (formal-v2)
    ("esc_under_kind2", "An understudy keeps step with its lead, a tick apart (k-induction)"),
    ("esc_under_cover", "Understudy cover: the claim is not empty"),
    ("esc_under_last", "The one store that a pair can lose is lost in a run from reset (the task has to fail)"),
    ("esc_under_rev_lu", "Nothing its understudy does reaches a lead, with the pair's line unit (k-induction)"),
    ("esc_under_ni_kind", "Nothing its lead does reaches an understudy (k-induction)"),
    ("esc_under_ni_base", "Nothing its lead does reaches an understudy, 10 steps from reset"),
    ("esc_under_ni_lu", "Nothing its lead does reaches an understudy, with the pair's line unit (k-induction)"),
    ("esc_under_ni_lubase", "Nothing its lead does reaches an understudy, with the pair's line unit, 10 steps from reset"),
    ("esc_ni_ind_kind", "Nothing aimed at other contexts reaches a context (k-induction)"),
    ("esc_ni_ind_base", "Nothing aimed at other contexts reaches a context, 10 steps from reset"),
    ("esc_ni_units_kind", "Nothing aimed at other contexts reaches a context that uses the line unit or the monitor alone (k-induction)"),
    ("esc_ni_units_base", "Nothing aimed at other contexts reaches a context that uses the line unit or the monitor alone, 10 steps from reset"),
    ("esc_core_tw", "The proof tripwires stay 0 (k-induction)"),
    ("esc_line_bmc", "Line unit, 32 steps from reset"),
    ("esc_cap_bmc", "Capture unit, 24 steps from reset"),
    ("esc_mon_bmc", "Bus timing monitor, 24 steps from reset"),
    ("esc_core_monh_bmc", "What the core hands the bus monitor, 16 steps from reset"),
    ("esc_core_tape_bmc", "The tape port's users, 18 steps from reset"),
    ("esc_core_dg_bmc", "Execution digest, 12 steps from reset"),
    ("esc_tape_macro_bmc", "Y9 the tape's memory macro returns the word last written, 20 half-clock steps"),
]
# every task in formal-props and formal-v2 (Makefile) must be listed above, or the results page
# undercounts them (version 3.2 found six missing; the 3.4.1 review found 14, as 67 of the job's
# 80 tasks; 4.0 all 18 of formal-v2): sw/tests/test_ci_summary.py checks the lists match


def secs_of(d: Path):
    log = d / "logfile.txt"
    if not log.exists():
        return None
    m = re.search(r"Elapsed clock time \[H:MM:SS \(secs\)\]: \S+ \((\d+)\)", log.read_text(errors="replace"))
    return int(m.group(1)) if m else None


def status_of(d: Path):
    """PASS too for a task that says `expect fail` and failed: sby writes its own verdict, 0, behind the status."""
    s = d / "status"
    words = s.read_text().split() if s.exists() else ["NOT RUN"]
    return "PASS" if words[:2] == ["FAIL", "0"] else words[0]


def formal(args):
    root = Path(args[0])
    items = [{"name": label, "status": status_of(root / d), "secs": secs_of(root / d)} for d, label in QUICK]
    n_core = 0
    for split in [Path(a) for a in args[1:]] or [None]:
        if not split or not split.exists():
            items.append({"name": "Core, unbounded (PDR)" + (f": {split.name}" if split else ""), "status": "NOT RUN", "secs": None})
            continue
        for t in json.loads(split.read_text())["tasks"]:
            where = t["where"][0] + (f" and {len(t['where']) - 1} more" if len(t["where"]) > 1 else "")
            items.append({"name": f"Core, unbounded (PDR): {where}", "status": t["status"], "secs": t["secs"],
                          "text": t["text"]})
            n_core += 1
    ok = sum(i["status"] == "PASS" for i in items)
    detail = f"{ok} of {len(items)} tasks pass; {n_core} unbounded core proof tasks"
    return {"name": "Formal proofs", "status": "pass" if ok == len(items) else "fail", "detail": detail,
            "items": items}


def bmc(args):
    """formal/split_bmc.py --json: one task per assertion group, bounded from reset."""
    shares = [json.loads(Path(a).read_text()) for a in args]      # (a share's file missing: no result)
    res = shares[0]
    assert all((s["depth"], s["engine"]) == (res["depth"], res["engine"]) for s in shares)
    tasks = [t for s in shares for t in s["tasks"]]
    items = [{"name": f"Core, bounded: {t['where'][0]}" + (f" and {len(t['where']) - 1} more"
                                                         if len(t["where"]) > 1 else ""),
              "status": "cached" if t["status"] == "SKIP" else t["status"],
              "secs": t.get("secs"), "text": t.get("text") or t.get("passed")} for t in tasks]
    passed = sum(t["status"] == "PASS" for t in tasks)
    cached = sum(t["status"] == "SKIP" for t in tasks)
    lines = sum(len(t["where"]) for t in tasks)
    detail = f"{passed} of {len(tasks)} tasks pass to depth {res['depth']} from reset"
    if cached:
        detail += f", prior passes reused for {cached}"
    detail += f" ({lines} assertion lines, {res['engine']})"
    return {"name": f"Core properties, bounded to {res['depth']} steps",
            "status": "pass" if tasks and passed + cached == len(tasks) else "fail", "detail": detail, "items": items}


def junit(args):
    name, files = args[0], args[1:]
    tests = fails = skipped = 0
    for f in files:
        if not Path(f).exists():
            return {"name": name, "status": "fail", "detail": f"no results file {f}"}
        root = ET.parse(f).getroot()
        for case in root.iter("testcase"):
            tests += 1
            if case.find("failure") is not None or case.find("error") is not None:
                fails += 1
            elif case.find("skipped") is not None:
                skipped += 1
    detail = f"{tests - skipped - fails} of {tests - skipped} pass" + (f", {skipped} skipped" if skipped else "")
    return {"name": name, "status": "pass" if fails == 0 and tests else "fail", "detail": detail,
            "tests": tests, "failures": fails}


def cert(args):
    # make cert prints "== firmware" and then one "ctx N: VERDICT ..." line per context
    blocks = Path(args[0]).read_text(errors="replace").split("== ")[1:]
    total = len(blocks)
    checked = sum(1 for b in blocks if re.findall(r"ctx \d+: (\w+)", b)
                  and all(v == "CHECKED" for v in re.findall(r"ctx \d+: (\w+)", b)))
    return {"name": "Timing certificates", "status": "pass" if total and checked == total else "fail",
            "detail": f"{checked} of {total} firmware CHECKED for all inputs"}


def equiv(args):
    text = Path(args[0]).read_text(errors="replace")
    found = re.findall(r"miter: (\d+) outputs \((\d+) bits\)", text)  # the last: the chip
    m = found[-1] if found else None
    ok = re.search(r"PASS: \S+ is sequentially equivalent to the RTL", text) is not None
    detail = (f"sequentially equivalent; {m[1]} output bits compared" if m else "") if ok else "not proved"
    return {"name": "Netlist equals RTL", "status": "pass" if ok else "fail", "detail": detail}


def mutation(args):
    res = json.loads(Path(args[0]).read_text())
    c = res["counts"]
    killed, eq, survived = c.get("KILLED", 0), c.get("EQUIVALENT", 0), c.get("SURVIVED", 0)
    invalid = c.get("BADPATCH", 0) + c.get("COMPILE-ERROR", 0)
    detail = f"{killed} of {killed + survived} killed"
    if eq:
        detail += f"; {eq} more proved to change no output"
    if c.get("EXCLUDED"):
        detail += f"; {c['EXCLUDED']} excluded with a written argument (unread reset and start values, logic dead under P2, SRAM ties)"
    if invalid:
        detail += f"; {invalid} did not apply or build"
    by_suite = Counter((r.get("killed_by") or "").split(" ")[0] for r in res.get("results", [])
                       if r["result"] == "KILLED")
    return {"name": "Planted RTL faults", "status": "pass" if survived == 0 and invalid == 0 else "fail",
            "detail": detail, "counts": c, "killed_by": dict(by_suite)}


def fw_mutants(args):
    res = json.loads(Path(args[0]).read_text())
    c = Counter(r["result"] for r in res)
    benched = [r for r in res if r["result"] == "CHECKED" and "protocol" in r]
    broken = sum(1 for r in benched if any(p for _, p in r["protocol"]))
    detail = (f"{len(res)} mutants: {c['REFUTED']} refuted with a reproducer, {c['NOT_PROVEN']} not "
              f"proved either way, {c['CHECKED']} certified, {c['UNSOUND']} certified yet faulted")
    if benched:
        detail += f"; of {len(benched)} certified with a bench, {broken} break the protocol there"
    if c["ERROR"] or c["INVALID"]:
        detail += (f"; {c['ERROR']} crashed, {c['INVALID']} invalid (did not assemble, or assembled "
                   f"to the program's own image)")
    return {"name": "Planted firmware timing bugs", "detail": detail, "counts": dict(c),
            "status": "pass" if res and not c["UNSOUND"] and not c["ERROR"] else "fail"}


MODES = {"formal": formal, "bmc": bmc, "junit": junit, "cert": cert, "equiv": equiv, "mutation": mutation,
         "fw-mutants": fw_mutants}


def main():
    summary, mode, rest = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
    data = json.loads(summary.read_text()) if summary.exists() else {
        "sha": os.environ.get("GITHUB_SHA", ""),
        "run": (f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/"
                f"{os.environ['GITHUB_RUN_ID']}") if "GITHUB_RUN_ID" in os.environ else "",
        "checks": []}
    try:
        check = MODES[mode](rest)
    except Exception as e:  # a missing or unreadable result is itself a failed check
        check = {"name": mode, "status": "fail", "detail": f"no result ({e.__class__.__name__})"}
    data["checks"].append(check)
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text(json.dumps(data, indent=1) + "\n")
    print(f"{check['name']}: {check['status']} ({check.get('detail', '')})")


if __name__ == "__main__":
    main()
