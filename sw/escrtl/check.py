"""The program against the chip's own Verilog, on inputs that `explore` finds.

Two judges, both under Icarus: the source as the author wrote it, and the netlist Yosys makes of
it. They can differ. A register that nothing resets starts undefined in the source and at some
level in silicon, and a few ways of writing Verilog simulate differently from what synthesis
makes of them. The program follows the netlist, and the report says where the source does not.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from esciss import Machine
from escmodels.rtlchip import Player, differences

from . import original
from .explore import explore
from .model import Model
from .netlist import Chip, run_yosys


@dataclass
class Report:
    steps: int
    covered: int
    decisions: int
    outputs: int                                 # different levels of the outputs that were seen
    wrong: list                                  # (step, program, judge)
    against: str                                 # what it was compared with
    late: str = ""                               # what the certificate lacks
    source: str = ""                             # how the source compares with its netlist
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.wrong and not self.late

    def text(self) -> str:
        L = [f"checked on {self.steps} steps against {self.against}: " + ("every output equal" if not self.wrong else f"{len(self.wrong)} steps differ"),
             f"the inputs took {self.covered} of the design's {self.decisions} decisions both ways; " +
             (f"its outputs showed {self.outputs} different words" if self.outputs > 1 else "its outputs never moved: the search found no input that moves them")]
        if self.wrong:
            k, s, e = self.wrong[0]
            L.append(f"first at step {k}: the program shows {s}, the original {e} (level and enable of each output, highest pin first)")
        L.append(f"NOT certified: {self.late}" if self.late else "certified for all inputs: no output can be late")
        return "\n".join([*L, *([self.source] if self.source else []), *("note: " + n for n in self.notes)])


def certified(image) -> str:
    """Empty if escert shows for all inputs that no output can be late, else what it says."""
    from escert import analyse
    for k in range(4):
        if image.ctx_enable[k]:
            c = analyse(image, k, max_states=2_000_000)
            if c.status != "CHECKED":
                return str(c)
    return ""


def simulate(chip: Chip, image, words: list[int]) -> list[str]:
    """The program on the simulator, at the shortest period it states."""
    p = Player(chip, image, words)
    m = Machine(image, board=p.bank_a, board_b=p.bank_b, record=False)
    m.run(p.end(), stop_when_idle=False)
    if m.ff.valid:
        raise RuntimeError(f"the program stopped with a fault: {m.ff}")
    return p.seen


def differs(chip: Chip, program, steps: int = 1000) -> str:
    """Empty if the program does what the netlist says, on that many steps of inputs that reach the design's decisions."""
    words, _, _ = explore(chip, steps)
    m = Model(chip)
    try:
        bad = differences(simulate(chip, program.image(), words), [m.step(w) for w in words])
    except RuntimeError as e:
        return str(e)
    return f"at step {bad[0][0]} the program shows {bad[0][1]}, the netlist {bad[0][2]}" if bad else ""


def check(folder: Path, chip: Chip, program, steps: int = 6000, iverilog: str = "iverilog", yosys: str | None = None) -> Report:
    data, spec, _ = chip.source
    words, covered, decisions = explore(chip, steps, jobs=os.cpu_count() or 1)
    ports = original.ports_of(data, spec)
    why = ""
    try:
        source = original.run(folder, chip, ports, words, iverilog)
    except subprocess.CalledProcessError as e:
        source, why = None, f"the source does not run under Icarus: {(e.stderr or '').splitlines()[0][:160] if e.stderr else e}"
    except subprocess.TimeoutExpired:
        source, why = None, "the source does not come to an end under Icarus"
    netlist = None
    if yosys:
        with tempfile.TemporaryDirectory() as t:
            run_yosys(Path(folder).resolve(), spec, Path(t) / "n.json", yosys)
            netlist = original.run(folder, chip, ports, words, iverilog, netlist=Path(t) / "n.v")
    judge = netlist or source
    if judge is None:
        raise RuntimeError(why + "; with --yosys its netlist can be the judge")
    if source and netlist:
        d = differences(netlist, source)
        if d:
            why = (f"the source simulates differently from its own netlist in {len(d)} of these steps, first at step {d[0][0]}; "
                   "the program does what the netlist does, as silicon would")
        else:
            why = "the source and its netlist agree on all of them"
    image = program.image()
    seen = simulate(chip, image, words)
    m = Model(chip)
    assert not differences([m.step(w) for w in words], judge) or not netlist, "the netlist was read wrongly"
    return Report(len(words), covered, decisions, len(set(judge)), differences(seen, judge),
                  "the netlist of the original" if netlist else "the original Verilog", certified(image), why, chip.notes)
