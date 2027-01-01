# SPDX-FileCopyrightText: © 2026 Escapement contributors
# SPDX-License-Identifier: Apache-2.0
"""scripts/four_pages.py on the complete chip's Verilog: the same host and the same commands, over the SPI pins.

    cd test && make SIM=verilator COCOTB_TEST_MODULES=test_four_pages

The pages are read back from the chip at the end."""
import sys
from pathlib import Path

import cocotb
from cocotb.task import bridge, resume
from cocotb.triggers import ClockCycles
from cocotb.utils import get_sim_time

from test import CLK_NS, UiBit, UoBit, run_board
from cocotb.clock import Clock
from escmodels import Board
from spi_master import SpiMaster

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import four_pages as F  # noqa: E402


async def on_the_chip(dut, job, **kw):
    clock = cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
    dut.ena.value, dut.ui_in.value, dut.uio_in.value, dut.rst_n.value = 1, 1, 0xFF, 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)
    spi = SpiMaster(dut, dut.clk, UiBit(dut, 0), UiBit(dut, 1), UiBit(dut, 2), UoBit(dut, 0), half=6)
    ticks = lambda: round(get_sim_time("ns") / CLK_NS)                               # noqa: E731

    class Chip:
        def __init__(self, image, *devices):
            self.image, self.board, self.t0 = image, Board(*devices, record=False), 0

        def __call__(self, tx):
            return resume(spi.xfer)(tx)

        def begin(self, host):
            for p in range(4):                               # a load writes only the words that its image uses
                host.imem_page(p)
                host.write_imem(0, [0] * 256)
            host.load(self.image)
            host.start()
            self.t0 = ticks()
            tasks.append(cocotb.start_soon(run_board(dut, self.board)))    # the receivers, from here on

        @resume
        async def _wait(self, n):
            await ClockCycles(dut.clk, n)

        def run(self, n):
            self._wait(n)

        @property
        def now(self):
            return ticks() - self.t0

        def pages(self, host):
            host.stop()
            out = []
            for p in range(4):
                host.imem_page(p)
                out.append([w for a in range(0, 256, 32) for w in host.read_imem(a, 32)])
            host.imem_page(0)
            return out

    tasks = [clock]
    result = await bridge(job)(*kw.pop("args", ()), say=dut._log.info, make=Chip)
    for t in tasks:
        t.cancel()
    return result


@cocotb.test()
async def test_every_page_is_changed_while_two_streams_go_on(dut):
    new = await on_the_chip(dut, F.run, args=(True,))
    ref = await on_the_chip(dut, F.run, args=(False,))       # the same pauses, nothing changed
    dut._log.info(f"the update: {new}\nthe same pauses: {ref}")
    assert all(new["pages_as_wanted"]) and all(ref["pages_as_wanted"])
    assert [s["driver"] for s in new["steps"]] == [1, 0, 3, 2]
    for pin in ("pin 0", "pin 2"):
        for x in (new[pin], ref[pin]):
            assert x["sent"] == x["received"] == x["right"] and not x["faults"]
        assert new[pin]["longest_gap_slots"] <= ref[pin]["longest_gap_slots"] + 1


@cocotb.test()
async def test_what_does_not_go_through(dut):
    r = await on_the_chip(dut, F.refusals)
    assert all(r.values()), r
