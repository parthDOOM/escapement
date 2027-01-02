"""Running a project against a model of the other end, and comparing what that end saw with what the project expects.
Timing that is CHECKED says nothing about the bytes; this does, for the steps the scenario has."""
from __future__ import annotations

from . import _ready  # noqa: F401
from .problems import Problem

from escasm import load_isa  # noqa: E402

NO_BOARD = {"status": "NOT_RUN", "reason": "a simulator and a model of the other end, no board"}


class Run:
    """What the other end saw. `record` is plain data; `transactions` has one entry for each step."""

    def __init__(self, checked, backend, seen, hardware=None):
        self.checked, self.transactions, self.hardware = checked, seen["steps"], hardware or NO_BOARD
        self.edges, self.ticks = seen.get("edges"), seen.get("ticks")
        first = next((m for m in (s.get("mismatch") for s in seen["steps"]) if m), None)
        first = first or seen.get("mismatch")
        planned = len(checked.project.scenario["steps"])
        if first is None and seen["fault"]:
            first = {"what": "fault", "expected": "none", "actual": seen["fault"]}
        if first is None and len(seen["steps"]) != planned:
            first = {"what": "steps", "expected": planned, "actual": len(seen["steps"])}
        self.mismatch = first
        self.record = {"status": "FAIL" if first else "PASS", "backend": backend, "other_end": seen["other_end"],
                       "steps": seen["steps"], "steps_planned": planned, "fault": seen["fault"],
                       **{k: seen[k] for k in ("ticks", "host_reads", "registers", "capture", "bus_errors", "simulator") if k in seen}}
        if first:
            self.record["first_mismatch"] = first

    @property
    def passed(self):
        return self.mismatch is None

    def require_expected(self):
        m = self.mismatch
        if m:
            where = f"step {m['step']}, " if "step" in m else ""
            at = f", {m['us']:.2f} us" if "us" in m else ""
            raise Problem("peer.mismatch", f"{where}{m['what']}{at}", field=self.checked.project.scenario_file,
                          expected=m["expected"], actual=m["actual"],
                          next=m.get("next", "correct the project, or the expectation if that was wrong"))
        return self

    def report(self):
        return {**self.checked.record, "peer": self.record, "hardware": self.hardware,
                "replacement": {"status": "NOT_ASSESSED"}}


class Simulator:
    """The chip's instruction set simulator, tick by tick."""
    name = "simulator"
    can = ("simulate",)

    def run(self, project, checked=None):
        """Check the project, then run its scenario. An image whose timing is not CHECKED is not run."""
        checked = checked or project.check()
        if checked.project is not project or checked.digest != project.digest:
            raise Problem("timing.stale", "this check is about another project", next="check the project again")
        checked.require_checked()
        return Run(checked, self.name, project.template.device.run(checked.image, project))


def fault(machine, image):
    """The chip's first fault in words, or None."""
    f = machine.ff
    if not f.valid:
        return None
    isa = load_isa()
    name = lambda table, v: next((k for k, n in table.items() if n == v), str(v))
    why = name(isa.fault_causes, f.cause)
    if why == "ADMIT":
        why += "/" + name(isa.admit_subcodes, f.subcode)
    return f"{why} in context {f.ctx} at {image.lines.get(f.pc, f'address {f.pc}')}, tick {f.tick}"
