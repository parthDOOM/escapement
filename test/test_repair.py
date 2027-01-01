# SPDX-FileCopyrightText: © 2026 Escapement contributors
# SPDX-License-Identifier: Apache-2.0
"""The repair of scripts/repair.py on the complete chip's Verilog: the same host, the same commands, over the SPI pins.

    cd test && make SIM=verilator COCOTB_TEST_MODULES=test_repair        (REPAIR_SEED=N, REPAIR_TRANSFERS=N)"""
import os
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
import repair as R  # noqa: E402


@cocotb.test()
async def test_a_program_is_repaired_while_it_serves(dut):
    cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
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
            host.load(self.image)
            host.write_tape(0, R.MEMORY)
            host.start()
            self.t0 = ticks()
            cocotb.start_soon(run_board(dut, self.board))    # the bus and the loose wires, from here on

        @resume
        async def _wait(self, n):
            await ClockCycles(dut.clk, n)

        def run(self, n):
            self._wait(n)

        @property
        def now(self):
            return ticks() - self.t0

        def tape(self, host):
            host.stop()
            return host.read_tape(0, 256)

    r = await bridge(R.repair)(int(os.environ.get("REPAIR_SEED", 1)), int(os.environ.get("REPAIR_TRANSFERS", 12)),
                               say=dut._log.info, make=Chip)
    dut._log.info(f"{r['transfers']} transfers in {r['ms']} ms, {r['wrong']} wrong, at most "
                  f"{r['longest_between_ends_us']} us from one end to the next, memory right: {r['memory_right']}")
    assert not r["wrong"] and r["memory_right"] and not r["bus_errors"]
