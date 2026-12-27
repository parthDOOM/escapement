# SPDX-FileCopyrightText: © 2026 Escapement contributors
# SPDX-License-Identifier: Apache-2.0
"""Workload activity for power analysis (docs/history/DECISIONS.md D-29).

    make GATES=yes COMPILE_ARGS=-DPOWER_VCD COCOTB_TEST_MODULES=power POWER_WORKLOAD=uart_tx

Runs one workload on the gate-level netlist and records a VCD of the design for exactly
the measurement window (tb.v holds the dump on while `dump_on` is high). OpenSTA then
reads it (scripts/power_vcd.tcl) to report power from real switching activity instead
of the default static guess, which assumes 10% toggling everywhere and cannot know
that a gated clock is idle.

Workloads (POWER_WORKLOAD):
  uart_tx         firmware/uart_tx.asm sending 4 bytes at 115200 baud: a typical
                  emulation, mostly waiting on deadlines (window: the transmission)
  logic_analyzer  capture of a 115200 baud peer into the tape (tape writes, capture)
  idle            loaded, stopped chip with the host link quiet
  eth_tx          firmware/eth_tx.asm sending one 60-byte 10BASE-T frame through the line
                  unit (needs CLK_NS=25, 40 MHz): the host pushes the frame, then the window
                  covers its transmission, the busiest the line unit gets
  uart_pair       uart_tx as above with an understudy in contexts 0 and 1
  wait1, wait4    one context, or four, in a WAITP that nothing ends
  four            a program in each context, those of test/microscope: a UART at 115200 and one
                  at 57600 baud, a WS2812 string and DMX512, on pins 0 to 3

The clock is test.py's CLK_NS (40 ns, 25 MHz, by default); the UART workloads keep 115200
baud at any clock. Analyse the result at the same period (POWER_PERIOD in
scripts/power-workload.sh), and set POWER_CYCLES so the window covers the same time.
"""

import os
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles
from cocotb.utils import get_sim_time

from escasm import assemble, assemble_file
from escmodels import Board, UartRx, UartTx
from test import CLK_NS, bring_up

FW = Path(__file__).resolve().parents[1] / "firmware"
WINDOW = int(os.environ.get("POWER_CYCLES", "8000"))
PEER_START = 40_000          # board ticks: after the SPI load (~17k cycles), inside the window
CLK_KHZ = round(1e6 / CLK_NS)
FOUR = (("uart_tx", "PIN, 0"), ("ws2812_gen", "PIN_D, 1"), ("dmx512_tx", "PIN_TX, 2"), ("uart_tx", "PIN, 3"))


@cocotb.test()
async def power_workload(dut):
    w = os.environ.get("POWER_WORKLOAD", "uart_tx")
    tpb = CLK_KHZ * 1000 / 115200
    if w == "uart_tx":
        board = Board(UartRx(0, tpb))
        image = assemble(f'.equ uart_tx.CLK_KHZ, {CLK_KHZ}\n.include "uart_tx.asm"\n',
                         base_dir=FW)
    elif w == "eth_tx":
        assert CLK_KHZ == 40000, "eth_tx needs CLK_NS=25"
        board = Board()
        image = assemble_file(FW / "eth_tx.asm")
    elif w == "logic_analyzer":
        board = Board(UartTx(1, tpb, b"Hi", start=PEER_START, gap_bits=1.0))
        image = assemble('.equ logic_analyzer.MASK, 0x02\n.include "logic_analyzer.asm"\n',
                         base_dir=FW)
    elif w == "idle":
        board = Board()
        image = assemble_file(FW / "uart_tx.asm")
    elif w == "uart_pair":
        from eschost.live import with_understudy
        board = Board(UartRx(0, tpb))
        image = with_understudy(assemble(f'.equ uart_tx.CLK_KHZ, {CLK_KHZ}\n.include "uart_tx.asm"\n',
                                         base_dir=FW), page=1)
    elif w in ("wait1", "wait4"):
        board = Board()
        n = int(w[-1])
        image = assemble("\n".join(f".entry {k}, main" for k in range(n))
                         + "\nmain:\n    ADDT 0xFFFFFF\n    WAITP 0x01, 0x00\n    JMP main\n")
    elif w == "four":
        from escasm import paged
        board = Board()
        image = paged({k: assemble(f".equ {m}.CTX, {k}\n.equ {m}.CLK_KHZ, {CLK_KHZ}\n.equ {m}.{pin}\n"
                                   + (f".equ {m}.BAUD, 57600\n" if k == 3 else "") + f'.include "{m}.asm"\n',
                                   base_dir=FW) for k, (m, pin) in enumerate(FOUR)})
    else:
        raise ValueError(w)
    host = await bring_up(dut, board)
    await host.load(image)
    if w == "four":                          # the tape: 60 LEDs and their colours, sent as DMX512 slots too
        await host.write_tape(0, [60] + [a * 0x9E3779B1 & 0xFFFFFF for a in range(1, 128)])
    if w != "idle":
        await host.start()
    await ClockCycles(dut.clk, 20)
    st = await host.status()                 # before the window: SPI traffic stays out
    assert st["running"] == (w != "idle") and not st["fault"], st
    if w == "eth_tx":                        # the frame: its length, then 15 words
        frame = bytes(range(60))
        for word in [60] + [int.from_bytes(frame[i:i + 4], "little") for i in range(0, 60, 4)]:
            while (await host.status())["rx_full"] & 1:
                await ClockCycles(dut.clk, 50)
            await host.mbx_push(0, word)
    if w == "logic_analyzer":                # open the window just before the peer talks
        now = int(get_sim_time("ns") // CLK_NS) - 15      # board tick (bring_up: +15)
        assert now < PEER_START - 200, f"load ran past the peer start ({now})"
        await ClockCycles(dut.clk, PEER_START - 200 - now)
    dut.dump_on.value = 1
    await ClockCycles(dut.clk, WINDOW)       # the simulation, and the VCD, end here
    dut._log.info(f"workload {w}: {WINDOW} cycles recorded; status before {st}")
