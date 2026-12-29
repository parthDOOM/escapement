"""The results page's data: the latest master run of each verification workflow, with the
summaries its jobs wrote (scripts/ci_summary.py), into public/data/ci.json.

    python tools/ci_results.py [OUT]        (needs the GitHub CLI, authenticated)

Run by the site workflow before the build. When a lookup fails, the page reports that
the workflow's results are unavailable. Builds without GitHub CLI skip the export.
"""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = os.environ.get("GITHUB_REPOSITORY", "parthDOOM/escapement")
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "public/data/ci.json")

# Workflow and the purpose of its checks.
WORKFLOWS = [
    ("formal", "Proofs, reachability checks and planted controls"),
    ("equivalence", "The routed netlist against the RTL of the same build"),
    ("mutation", "Planted RTL faults exercised by the test suite"),
    ("fw-mutants", "Planted firmware timing bugs checked with escert and the simulator"),
    ("test", "Software, certificates, chip tests and lockstep co-simulation, on every push"),
    ("gds", "LibreLane layout, Tiny Tapeout precheck, gate-level tests and GDS read-back"),
]
# The precheck, gate-level test and equivalence are steps of the layout workflow, in its one job
# (D-69) or its second (D-102). Archived runs have separate jobs and a separate equivalence workflow.
READBACK = "GDS read back, cells by geometry, and its equivalence"
GDS_CHECKS = {"gds": "Layout build (LibreLane)", "Build GDS": "Layout build (LibreLane)",
              "precheck": "Tiny Tapeout precheck", "Precheck": "Tiny Tapeout precheck",
              "gl_test": "Chip tests on the gate-level netlist", "GL test": "Chip tests on the gate-level netlist",
              READBACK: "GDS read-back and equivalence"}


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise RuntimeError(r.stderr.strip())
    return r.stdout


def latest(wf):
    runs = json.loads(gh("run", "list", "-R", REPO, "-w", wf, "-b", "master", "-L", "10",
                         "--json", "databaseId,status,conclusion,headSha,updatedAt,url"))
    completed = next((i for i, r in enumerate(runs) if r["status"] == "completed"), len(runs))
    return (runs[completed] if completed < len(runs) else None), completed > 0


def summaries(run_id, pattern="ci-summary-*"):
    checks = []
    with tempfile.TemporaryDirectory() as td:
        try:
            gh("run", "download", str(run_id), "-R", REPO, "-p", pattern, "-D", td)
        except RuntimeError:
            return checks
        for f in sorted(Path(td).rglob("summary.json")):
            try:
                rows = json.loads(f.read_text(encoding="utf-8"))["checks"]
                if not isinstance(rows, list) or any(not {"name", "status"} <= row.keys() for row in rows):
                    raise ValueError("invalid checks")
                checks.extend(rows)
            except (OSError, ValueError, KeyError, AttributeError, TypeError) as e:
                print(f"ci_results: run {run_id}, {f.parent.name}: {e}")
    return checks


def layout_states(run_id):
    jobs = json.loads(gh("run", "view", str(run_id), "-R", REPO, "--json", "jobs"))["jobs"]
    # Older runs name separate jobs. Current runs report these checks as steps.
    entries = jobs + [step for job in jobs for step in job.get("steps", [])]
    states = {item["name"]: item["conclusion"] or item["status"] for item in entries}
    # Without a layout the second job is skipped and lists no steps: its checks did not run.
    if states.get("checks") == "skipped":
        states |= {step: "skipped" for step in ("Precheck", "GL test", "Equivalence", READBACK)}
    return states


def layout_checks(states):
    checks = {}
    for step, label in GDS_CHECKS.items():
        if step == "gds" and not {"precheck", "gl_test"} <= states.keys():
            continue
        if step in states:
            status = states[step]
            checks[label] = {"name": label, "status": status}
            if status != "success":
                checks[label]["detail"] = status.replace("_", " ")
    return list(checks.values())


def lookup(wf):
    try:
        run, running = latest(wf)
        return run, running, False
    except (RuntimeError, ValueError) as e:
        print(f"ci_results: {wf}: {e}")
        return None, False, True


def equivalence(layout, running, unavailable, states):
    legacy = "Equivalence" not in states and {"precheck", "gl_test"} <= states.keys() and "Build GDS" not in states
    if legacy or (layout is None and not unavailable):
        run, running, unavailable = lookup("equivalence")
        return run, running, unavailable, summaries(run["databaseId"]) if run else []
    if layout is None:
        return None, running, unavailable, []
    status = states.get("Equivalence", "unavailable")
    checks = summaries(layout["databaseId"], "ci-summary-equivalence") if status == "success" else []
    # Keep the card tied to the inline proof on this layout, including when its summary is unavailable.
    return {**layout, "conclusion": status}, running, False, checks


def main():
    if not shutil.which("gh"):
        print("ci_results: no GitHub CLI, results page data not written")
        return
    layout, layout_running, layout_unavailable = lookup("gds")
    states = {}
    if layout:
        try:
            states = layout_states(layout["databaseId"])
        except (RuntimeError, ValueError) as e:
            print(f"ci_results: gds steps: {e}")
    out = []
    for wf, what in WORKFLOWS:
        if wf == "equivalence":
            run, running, unavailable, checks = equivalence(layout, layout_running, layout_unavailable, states)
        elif wf == "gds":
            run, running, unavailable = layout, layout_running, layout_unavailable
            checks = layout_checks(states)
        else:
            run, running, unavailable = lookup(wf)
            checks = summaries(run["databaseId"]) if run else []
        entry = {"workflow": wf, "what": what, "running": running, "unavailable": unavailable}
        if run:
            entry |= {"conclusion": run["conclusion"], "sha": run["headSha"], "date": run["updatedAt"],
                      "url": run["url"], "checks": checks}
        out.append(entry)
        print(f"ci_results: {wf}: {entry.get('conclusion', 'unavailable' if unavailable else 'no completed run')}, {len(checks)} checks")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"repo": REPO, "generated": datetime.datetime.now(datetime.timezone.utc)
                               .strftime("%Y-%m-%dT%H:%M:%SZ"), "workflows": out}, indent=1) + "\n",
                   encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
