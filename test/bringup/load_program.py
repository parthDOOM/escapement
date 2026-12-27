"""One program of your own on the chip's RTL: `make load PROGRAM=mine/pulse.asm` (docs/30-TUTORIAL.md).

make_bundle.py assembles and certifies the program and predicts what the chip will hold when it ends.
escapement_demo.run, which does the same on a real board, then resets the chip, writes the program over its
SPI port, reads it back, starts it and compares. Nothing here reaches into the chip: it sees its pins only.
Every change of uio[7:0] while the program runs goes to PROGRAM's folder as NAME.chip.jsonl, in the
simulator's trace format (python -m esciss --trace), counted from the cycle in which RUN goes high.
"""

import json
import os
import tempfile
from pathlib import Path

import cocotb
from cocotb.task import bridge
from cocotb.triggers import First, Timer

import bringup
import escapement_demo
import make_bundle
from demoboard_mock import MockBoard
from test_bringup_rtl import PERIOD, RtlChip, _now_ns

RUN = 2                          # uo_out[2]: a context is running


async def record(dut, rows):
    """The chip's side of uio[7:0] at every change, from the first cycle of the run to its end."""
    while True:
        await dut.uo_out.value_change
        await Timer(1, unit="ns")
        if dut.uo_out.value.is_resolvable and int(dut.uo_out.value) >> RUN & 1:
            break
    start = _now_ns()
    while int(dut.uo_out.value) >> RUN & 1:
        rows.append({"t": (_now_ns() - start) // PERIOD, "uio_out": int(dut.uio_out.value),
                     "uio_oe": int(dut.uio_oe.value)})
        await First(dut.uio_out.value_change, dut.uio_oe.value_change, dut.uo_out.value_change)
        await Timer(1, unit="ns")


@cocotb.test()
async def load(dut):
    program = Path(os.environ["LOAD_PROGRAM"])
    folder = Path(tempfile.mkdtemp(prefix="load_"))
    make_bundle.write_bundle(folder, program.stem, make_bundle.bundle(program))
    rows, chip = [], RtlChip(dut)
    await chip.start()
    cocotb.start_soon(record(dut, rows))
    board = MockBoard(chip, op_ns=160)          # a pin write of 160 ns: 4 clocks, the shortest SCK phase

    def run():
        return escapement_demo.run(str(folder / (program.stem + ".json")), io=board.io(bringup))

    ok = await bridge(run)()
    trace = program.with_suffix(".chip.jsonl")
    trace.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8", newline="\n")
    print("pins recorded in", os.path.relpath(trace, Path(__file__).resolve().parents[2]), flush=True)
    assert ok, "the chip and the simulator differ"
