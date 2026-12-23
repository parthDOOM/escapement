"""Packages: separately built services composed into one deployment, one reloaded live.

A package (`packages/*.yaml`) names a timed contract, the context and program page it gets
in the deployment, and how it may be replaced while the others run:

    package: spi-memory-read
    contract: contracts/spi-read-mode0-50mhz.yaml
    context: 1
    page: 1
    reload: {quiescent: idle}      # the label of its idle wait; omit: never reloaded live

`compose()` compiles each contract, places every image in its page (escasm.paged refuses a
context, page or pin claimed twice, or tape set two ways) and then checks the deployment as
it will run: escert must certify every context CHECKED, the admission certificate
(escproof) must be accepted for the whole image, and for every live-reloadable package
`plan_reload` (eschost.live) must accept replacing it by itself, which checks shared pages,
pins that read back, the tape, the capture unit, the line unit and the monitor.

`live_reload()` replaces one package while the rest run, as a host does it:

  1. `plan_reload(running, new, ctx)`: refused before anything is touched;
  2. the package that runs must be at its quiescent point: its PC in the idle block that starts
     at the label it declares and its FIFO empty (READ_DBG selects 7 and 10); else refused. One
     that an earlier attempt left stopped (step 3) can be replaced at once;
  3. CTX_STOP; read the PC again (a stop that landed outside the idle block, because the
     peer began a transaction in between, leaves the context stopped and is reported);
  4. the program words that differ (WRITE_IMEM), then CTX_START.

The package restarts with its registers, FIFO and mailboxes reset; the tape is kept. Its
state is not carried over: a versioned state contract is future work.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from escasm import paged
from escert import certify as escert_certify

from esciss.machine import RUNNING

from .live import plan_reload

ROOT = Path(__file__).resolve().parents[2]
IDLE_BLOCK = 5          # RDTIME, ADDI, SETT, WAITP, JNZ: the generated idle wait


@dataclass
class Package:
    name: str
    contract_path: str
    context: int
    page: int
    quiescent: str | None
    image: object = None
    contract: object = None
    manifest: dict = field(default_factory=dict)


def build(manifest: dict | str | Path) -> Package:
    from esccontract import load
    from esccontract import i2c, spi
    if not isinstance(manifest, dict):
        manifest = yaml.safe_load(Path(manifest).read_text(encoding="utf-8"))
    contract = load(ROOT / manifest["contract"])
    if contract.context != manifest["context"]:
        raise ValueError(f"{manifest['package']}: the contract is written for context {contract.context}, "
                         f"the package asks for {manifest['context']}")
    compiler = spi if contract.name == "spi-memory-read" else i2c
    result = compiler.compile_contract(contract)
    if result.verdict != "PASS":
        raise ValueError(f"{manifest['package']}: {result.verdict}: {result.reason}")
    return Package(manifest["package"], manifest["contract"], manifest["context"], manifest["page"],
                   (manifest.get("reload") or {}).get("quiescent"), result.image, contract, manifest)


def compose(packages: list[Package], clock_hz: int):
    from escproof import admit, certify
    for attr in ("page", "context"):
        seen = {}
        for p in packages:
            other = seen.setdefault(getattr(p, attr), p)
            if other is not p:                             # (one package given twice included)
                raise ValueError(f"{attr} {getattr(p, attr)} is taken by two packages ({other.name} and {p.name})")
    if len({id(p) for p in packages}) != len(packages):
        raise ValueError("a package is given twice")
    for p in packages:
        if p.contract is not None and p.contract.clock_hz != clock_hz:
            raise ValueError(f"{p.name} is compiled for {p.contract.clock_hz} Hz, the deployment runs at {clock_hz} Hz: "
                             "every interval of its contract would change")
    image = paged({p.page: p.image for p in packages})
    certs = escert_certify(image)
    if not certs or any(c.status != "CHECKED" for c in certs):
        raise ValueError(f"the deployment is not certified: {[str(c).splitlines()[0] for c in certs]}")
    admission = certify(image, clock_hz)
    summary = admit(image, admission, clock_hz)
    for p in packages:
        if p.quiescent:
            # refused if a program in p's page, or p's restart, could disturb another package
            plan_reload(image, image, p.context, any_program=True)
    return image, {"escert": [str(c).splitlines()[0] for c in certs], "admission": summary}


def idle_pcs(pkg: Package):
    base = next(v for k, v in pkg.image.symbols.items() if k.split(".")[-1] == pkg.quiescent)
    return set(range(base, base + IDLE_BLOCK))


class IssDebug:
    """READ_DBG for the ISS: select 7 (PC, state) and select 10 (FIFO count)."""

    def __init__(self, machine):
        self.m = machine

    def pc_state(self, k):
        return self.m.ctx[k].pc, self.m.ctx[k].state

    def fifo_count(self, k):
        return len(self.m.ctx[k].fifo)


def live_reload(machine, running, new, pkg: Package, was: Package | None = None, on_stop=None):
    """Replace the package `was` (default: another build of pkg) by pkg, `new` being the whole
    image with it, in a running ISS machine. Returns a report; refusals change nothing. A context
    that no longer runs (stopped by an earlier attempt, halted or faulted) needs no idle check."""
    dbg = IssDebug(machine)
    was = was or pkg
    k = pkg.context
    if was.context != k:
        return {"outcome": "refused", "reason": f"{was.name} runs in context {was.context}, {pkg.name} in {k}",
                "tick": machine.now}
    if was.quiescent is None:
        return {"outcome": "refused", "reason": f"{was.name} has no reload entry: it is never replaced live",
                "tick": machine.now}
    try:
        runs = plan_reload(running, new, k)
    except ValueError as error:
        return {"outcome": "refused", "reason": f"plan_reload: {error}", "tick": machine.now}
    idle = idle_pcs(was)                           # where the program now running waits
    pc, state = dbg.pc_state(k)
    was_running = state == RUNNING
    if was_running and (pc not in idle or dbg.fifo_count(k)):
        return {"outcome": "refused", "reason": f"context {k} is not at its quiescent point (PC {pc}, "
                f"{dbg.fifo_count(k)} events queued)", "tick": machine.now}
    started = machine.now
    if on_stop:
        on_stop(machine)                           # a test may let the peer act in between
    machine.host_ctx_stop(1 << k)
    machine.run(1, stop_when_idle=False)
    pc, state = dbg.pc_state(k)
    if was_running and pc not in idle:
        return {"outcome": "stopped", "reason": f"context {k} stopped at PC {pc}, outside its quiescent point; "
                "it stays stopped and the running image is unchanged", "tick": machine.now}
    words = 0
    for addr, block in runs:                       # IMEM_PAGE, then WRITE_IMEM within the page
        for i, w in enumerate(block):
            machine.imem_write((addr + i) % 256, w, page=(addr + i) // 256)
            words += 1
    machine.host_ctx_start(1 << k)
    return {"outcome": "reloaded", "words": words, "runs": len(runs), "stopped_at": started,
            "started_at": machine.now, "tick": machine.now}
