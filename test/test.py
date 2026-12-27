# SPDX-FileCopyrightText: © 2026 Escapement contributors
# SPDX-License-Identifier: Apache-2.0
"""Chip-level tests through the real pins, on RTL and on the gate-level netlist.

The host side talks the docs/12-HOST-PROTOCOL.md SPI protocol on ui_in[2:0]/uo_out[0];
protocol pins are connected to bus models (sw/escmodels), exactly as on the ISS.
"""

import os
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, First, Timer, ValueChange
from cocotb.utils import get_sim_time

from escasm import assemble, assemble_file
from eschost import AsyncHost
from escmodels import Board, UartRx, UartTx
from esciss import Machine
from esctape import decode_capture, decode_records, edges
from spi_master import SpiMaster

FW = Path(__file__).resolve().parents[1] / "firmware"
CLK_NS = float(os.environ.get("CLK_NS", 40))  # 25 MHz by default (rated up to 50 MHz, D-5);
# set for gate-level timing runs (test/Makefile SDF=...) and their overclocked control


class UiBit:
    """A single bit of dut.ui_in, usable where SpiMaster expects a signal handle.

    Keeps a shadow of the whole bus in Python: reading dut.ui_in back would return the
    old value when two bits are written in the same simulation timestep."""

    shadow = {}

    def __init__(self, dut, bit):
        self.dut, self.bit = dut, bit
        UiBit.shadow.setdefault(id(dut), 0b001)

    @property
    def value(self):
        return (UiBit.shadow[id(self.dut)] >> self.bit) & 1

    @value.setter
    def value(self, v):
        cur = UiBit.shadow[id(self.dut)]
        cur = (cur & ~(1 << self.bit)) | ((int(v) & 1) << self.bit)
        UiBit.shadow[id(self.dut)] = cur
        self.dut.ui_in.value = cur


class UoBit:
    def __init__(self, dut, bit):
        self.dut, self.bit = dut, bit

    @property
    def value(self):
        return (int(self.dut.uo_out.value) >> self.bit) & 1


# v3: protocol pins change a quarter period after the falling edge, not on it: the top level
# samples them there too (project.v pin_h, the both-edge sample), and on the edge itself a
# timing run would race that flop. The models still read the outputs at the falling edge.
PIN_LAG_NS = CLK_NS / 4


async def run_board(dut, board):
    """Drive uio_in from the board model once per cycle (mid-cycle)."""
    t = 0
    while True:
        await FallingEdge(dut.clk)
        v = board(t, int(dut.uio_out.value), int(dut.uio_oe.value))
        await Timer(PIN_LAG_NS, unit="ns")
        dut.uio_in.value = v
        t += 1


async def run_board_b(dut, board_b):
    """Drive ui_in[7:3], the pin bank B inputs (v1.2), from a bank B model once per cycle,
    through the same shadow as the SPI host's bits."""
    t = 0
    while True:
        await FallingEdge(dut.clk)
        ib = board_b(t, int(dut.uo_out.value[7:3])) & 0x1F   # not the host link, uo_out[2:0]
        await Timer(PIN_LAG_NS, unit="ns")
        cur = (UiBit.shadow[id(dut)] & 0x07) | (ib << 3)
        UiBit.shadow[id(dut)] = cur
        dut.ui_in.value = cur
        t += 1


async def bring_up(dut, board, board_b=None):
    cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0b001          # CS_n high
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)
    cocotb.start_soon(run_board(dut, board))
    spi = SpiMaster(dut, dut.clk, UiBit(dut, 0), UiBit(dut, 1), UiBit(dut, 2), UoBit(dut, 0),
                    half=6)
    if board_b is not None:
        cocotb.start_soon(run_board_b(dut, board_b))
    return AsyncHost(spi.xfer)


@cocotb.test()
async def test_identity_over_spi(dut):
    host = await bring_up(dut, Board())
    s = await host.status()
    assert s["version"] == 12 and not s["running"] and not s["host_err"], s


@cocotb.test(skip="yes" in (os.environ.get("GATES"), os.environ.get("FPGA")))
async def test_store_reads_only_for_the_host_while_stopped(dut):
    """D-29: while the chip is stopped, the program store's and the tape's macros are enabled
    only for the host: never in an idle cycle, and during a READ_IMEM or READ_TAPE frame (the
    host holds its read enable for the frame). (11-15: a mutant that read the store in every
    stopped cycle passed every suite; 11-21: one that enabled the tape in every cycle after
    reset did too, as only the store was watched; each changes nothing but power.) It reads the
    macros' enable pins by name, which a netlist renames and an FPGA build (FPGA=yes,
    fpga/README.md) does not have, so it is skipped there."""
    from cocotb.triggers import RisingEdge
    host = await bring_up(dut, Board())
    words = [0x11111111, 0x22222222, 0x33333333]
    await host.write_imem(0x40, words)
    await host.write_tape(0x20, words)
    men = {"store": dut.user_project.u_sram.sram.A_MEN,
           "tape": dut.user_project.u_tape.sram.A_MEN}
    count = {"store": 0, "tape": 0, "cycles": 0}

    async def watch():
        while True:
            await RisingEdge(dut.clk)
            count["cycles"] += 1
            for k, s in men.items():
                count[k] += int(s.value)

    w = cocotb.start_soon(watch())
    await ClockCycles(dut.clk, 2000)
    for k in men:
        assert count[k] == 0, f"{k} enabled in {count[k]} of {count['cycles']} idle stopped cycles"
    assert await host.read_imem(0x40, 3) == words
    assert count["store"] > 0, "the store was never enabled for a READ_IMEM"
    assert count["tape"] == 0, "the tape was enabled for a READ_IMEM"
    count["store"] = 0
    assert await host.read_tape(0x20, 3) == words
    w.cancel()
    assert count["tape"] > 0, "the tape was never enabled for a READ_TAPE"
    assert count["store"] == 0, "the store was enabled for a READ_TAPE"


@cocotb.test()
async def test_output_delays_match_the_build(dut):
    """Whether this run has live delays, measured on the pins: every uo_out change lags the
    last input change (clk, rst_n, ena, ui_in, uio_in) by exactly 0 in a zero-delay RTL run,
    and by more than 0 with SDF delays (test/Makefile SDF=...). The overclocked control
    alone could not tell dead delays from a design with margin: on 11-13 its 12 ns run passed
    on live delays (the latch-based core borrows), and 10 ns failed. GL without SDF (unit or
    zero delays, by cell model) is reported, not judged."""
    lags, last = [], [0.0]

    async def inputs():
        sigs = (dut.clk, dut.rst_n, dut.ena, dut.ui_in, dut.uio_in)
        while True:
            await First(*(ValueChange(s) for s in sigs))
            last[0] = get_sim_time(unit="ns")

    async def outputs():
        while True:
            await ValueChange(dut.uo_out)
            lags.append(get_sim_time(unit="ns") - last[0])

    host = await bring_up(dut, Board())
    cocotb.start_soon(inputs())
    cocotb.start_soon(outputs())
    for _ in range(6):
        await host.status()                  # MISO toggles: about 6 uo_out changes per read
    assert len(lags) >= 20, lags
    lo, hi = min(lags), max(lags)
    dut._log.info("uo_out changes %d, lag after the last input change %.3f..%.3f ns",
                  len(lags), lo, hi)
    if os.environ.get("SDF"):
        assert lo > 0.05, "SDF run without live delays: an output changed %.3f ns after an input" % lo
    elif os.environ.get("GATES") != "yes":
        assert hi == 0, "zero-delay RTL run with an output %.3f ns after an input" % hi


@cocotb.test()
async def test_attention_pin(dut):
    """uo_out[1] is IRQ-or-fault (docs/info.md): high for an IRQ alone, low again after
    IRQ_CLEAR, and high for a fault alone."""
    host = await bring_up(dut, Board())
    attn = lambda: (int(dut.uo_out.value) >> 1) & 1   # noqa: E731
    assert attn() == 0
    await host.load(assemble(".entry 0, s\ns: IRQ 0x5A\nHALT"))
    await host.start()
    await ClockCycles(dut.clk, 40)
    assert attn() == 1 and (await host.read_dbg(0, 14)) >> 31 == 0     # IRQ, no fault
    await host.irq_clear(0x1)
    await ClockCycles(dut.clk, 8)
    assert attn() == 0
    await host.stop()
    await host.write_imem(0, [0])            # ILLEGAL at the entry (load() skips zero words)
    await host.start()
    await ClockCycles(dut.clk, 40)
    assert attn() == 1 and (await host.read_dbg(0, 13)) & 0x100 == 0      # fault, no IRQ
    await host.stop()


@cocotb.test()
async def test_load_and_run_uart_tx(dut):
    """Load firmware over SPI (with readback verify), run it, decode UART on uio[0]."""
    rx = UartRx(0, 25e6 / 115200)
    board = Board(rx)
    host = await bring_up(dut, board)
    image = assemble_file(FW / "uart_tx.asm")
    n = await host.load(image)
    dut._log.info(f"loaded {n} words over SPI and verified")
    await host.start()
    assert (await host.status())["running"]
    await ClockCycles(dut.clk, 4 * 10 * 218 + 2000)
    assert rx.bytes == [0x55, 0x4B, 0x21, 0x0A], rx.bytes
    assert not board.errors(), board.errors()
    state = (await host.read_dbg(0, 7) >> 2) & 3
    fault = await host.read_dbg(0, 14)
    tele = await host.read_dbg(0, 9)
    dut._log.info(f"ctx0 state {state}, min_lead {tele >> 16}, wait_full {tele & 0xFFFF}")
    assert state == 2 and fault >> 31 == 0      # HALTED, no fault
    await host.stop()
    assert not (await host.status())["running"]


@cocotb.test()
async def test_digest_matches_iss(dut):
    """v1.1 execution digest (11-SEMANTICS 10.1): after the program halts, ONE read of
    sel 16 over SPI must equal the ISS's prediction for the same image. On the gate-level
    netlist this is gates against the independent Python model, tick for tick, in 32 bits."""
    board = Board(UartRx(0, 25e6 / 115200))
    host = await bring_up(dut, board)
    image = assemble_file(FW / "uart_tx.asm")
    await host.load(image)
    await host.start()
    await ClockCycles(dut.clk, 4 * 10 * 218 + 2000)
    assert (await host.read_dbg(0, 7) >> 2) & 3 == 2           # HALTED
    chip = await host.read_dbg(0, 16)
    await ClockCycles(dut.clk, 500)
    again = await host.read_dbg(0, 16)                         # frozen after HALT
    m = Machine(image)
    m.run(200_000)                                             # until idle
    dut._log.info(f"digest chip 0x{chip:08x} ISS 0x{m.dg:08x}")
    assert chip == again == m.dg


def _uart_bytes(pin_edges, tpb):
    """Decode 8N1 bytes from (tick, level) edges of an idle-high line."""
    out, i = [], 0
    while i < len(pin_edges):
        t0, lv = pin_edges[i]
        if lv != 0:
            i += 1
            continue
        level_at = lambda t: [l for (u, l) in pin_edges if u <= t][-1]  # noqa: E731
        out.append(sum(level_at(t0 + (k + 1.5) * tpb) << k for k in range(8)))
        nxt = t0 + 9.5 * tpb
        while i < len(pin_edges) and pin_edges[i][0] <= nxt:
            i += 1
    return out


@cocotb.test()
async def test_logic_analyzer_over_spi(dut):
    """v1.1 capture: arm, record a UART peer on uio[1], STOP, READ_TAPE over SPI, decode."""
    tpb = 25e6 / 115200
    msg = b"Hi"
    board = Board(UartTx(1, tpb, msg, start=6000, gap_bits=1.0))
    host = await bring_up(dut, board)
    src = '.equ logic_analyzer.MASK, 0x02\n.include "logic_analyzer.asm"\n'
    image = assemble(src, base_dir=FW)
    await host.load(image)
    await host.start()
    await ClockCycles(dut.clk, 6000 + int(len(msg) * 11 * tpb) + 3000)
    await host.stop()
    status, cfg = await host.read_dbg(0, 17), await host.read_dbg(0, 18)
    assert not (status >> 30) & 1, hex(status)                 # no overflow
    n = status & 0xFF
    tape = [0] * 256
    tape[:n] = await host.read_tape(0, n)
    recs = decode_capture(tape, status, cfg)
    got = _uart_bytes(edges(recs, 1), tpb)
    dut._log.info(f"captured {n} records over SPI: {bytes(got)!r}")
    assert bytes(got) == msg


@cocotb.test()
async def test_streaming_capture_over_spi(dut):
    """v1.3 streaming capture through the real tape port arbiter (project.v): the logic
    analyser streams a UART peer into an 8-word ring while context 1 hammers the tape
    with LDT/STT. The host reads and acknowledges records during the run; a message far
    longer than the ring arrives complete, with no overflow and no failed fetch."""
    tpb = 25e6 / 38400
    msg = b"Hi!"
    board = Board(UartTx(1, tpb, msg, start=30000, gap_bits=1.0))   # after the load
    host = await bring_up(dut, board)
    t0 = get_sim_time(unit="ns")                                    # board tick 0
    src = """
.equ logic_analyzer.STREAM, 1
.equ logic_analyzer.MASK, 0x02
.equ logic_analyzer.BASE, 0x80
.equ logic_analyzer.LIM, 0x88
.include "logic_analyzer.asm"
.entry 1, storm
storm:
    MOVI  r2, 0x10
    LDLC  4000
spin:
    STT   r1, r2, 0
    LDT   r3, r2, 1
    DJNZ  spin
    HALT
"""
    image = assemble(src, base_dir=FW)
    await host.load(image)
    await host.start()
    end = t0 + CLK_NS * (30000 + int(len(msg) * 11 * tpb) + 3000)
    words, rptr, polls = [], 0x80, 0
    while get_sim_time(unit="ns") < end:
        w, rptr, st = await host.stream_poll(0x80, 0x88, rptr)
        words += w
        polls += 1
        assert not (st >> 30) & 1, f"overflow: status 0x{st:08x}"
    await host.stop()
    w, rptr, st = await host.stream_poll(0x80, 0x88, rptr)    # records staged at STOP
    words += w
    got = _uart_bytes(edges(decode_records(words), 1), tpb)
    dut._log.info(f"streamed {len(words)} records through an 8-word ring in {polls} polls: "
                  f"{bytes(got)!r}")
    assert len(words) > 16 and bytes(got) == msg
    assert not (await host.status())["host_err"]


RELOAD = """
.entry 0, a
.entry 1, b
.own 0, 0
.own 1, 1
a:  ADDT 40
    EMIT 1, 1, 1
    ADDT 40
    EMIT 1, 0, 1
    JMP a
b:  ADDT {up}
    EMIT 2, 2, 2
    ADDT {down}
    EMIT 2, 0, 2
    JMP b
"""


class PinLog:
    """A board that drives nothing and logs every change of the chip's uio outputs."""

    def __init__(self):
        self.log, self.last = [], None

    def __call__(self, t, out, oe):
        if (out, oe) != self.last:
            self.log.append((t, out, oe))
            self.last = (out, oe)
        return 0

    def edges(self, bit):
        """(tick, level) of each change of the pin's driven level; None while released."""
        out, prev = [], "start"
        for t, o, e in self.log:
            lv = (o >> bit & 1) if e >> bit & 1 else None
            if lv != prev:
                out.append((t, lv))
                prev = lv
        return out


@cocotb.test()
async def test_live_reload_over_spi(dut):
    """v1.7 (S3) live reload through SPI, the host interface, project.v's free-slot grant and
    the program store: context 1 is stopped, given new timing and restarted while context 0
    keeps toggling its pin every 40 ticks. Not one of context 0's edges moves, and context 1
    comes back with the new pattern (ADDT 56 before the rise, 12 before the fall: low 56 and
    high 12 ticks instead of 24 and 24; the ISS gives the same). Both contexts share one page
    here, a layout the host's plan_reload refuses (the non-interference proof assumes no write
    lands in a page another running context fetches from), so the words are written directly:
    the test shows what the chip itself does with such a write."""
    old, new = assemble(RELOAD.format(up=24, down=24)), assemble(RELOAD.format(up=56, down=12))
    runs = [(a, [new.words[a]]) for a in range(256) if old.words[a] != new.words[a]]
    pins = PinLog()
    host = await bring_up(dut, pins)
    await host.load(old)
    await host.start()
    await ClockCycles(dut.clk, 3000)
    await host.reload(1, runs)
    st = await host.status()
    assert st["running"] and not st["host_err"] and (st["ctx_state"] >> 2) & 3 == 1, st
    await ClockCycles(dut.clk, 3000)
    await host.stop()
    assert await host.read_imem(runs[0][0], len(runs[0][1])) == runs[0][1]
    e0 = [t for t, lv in pins.edges(0)]
    gaps0 = {b - a for a, b in zip(e0[1:-1], e0[2:-1])}         # first drive to the STOP
    assert gaps0 == {40}, sorted(gaps0)
    assert all(lv is not None for _, lv in pins.edges(0)[1:-1])  # never released in the run
    e1 = pins.edges(1)
    rel = [i for i, (_, lv) in enumerate(e1) if lv is None and i > 0]
    assert rel, "context 1's pin was never released"
    before = [b[0] - a[0] for a, b in zip(e1[1:rel[0]], e1[2:rel[0]])]
    after = e1[rel[0] + 1:]
    highs = [b[0] - a[0] for a, b in zip(after, after[1:]) if a[1] == 1 and b[1] == 0]
    lows = [b[0] - a[0] for a, b in zip(after, after[1:]) if a[1] == 0 and b[1] == 1]
    dut._log.info(f"ctx0 {len(e0)} edges, gaps {sorted(gaps0)}; ctx1 before {set(before)}, "
                  f"after high {set(highs)} low {set(lows)}")
    assert before and set(before) == {24}
    assert highs and lows and set(highs) == {12} and set(lows) == {56}


@cocotb.test()
async def test_live_writes_never_take_a_fetch(dut):
    """v1.7 (S3) / v2 C6: a program word written during a run takes the store only in a cycle
    with no fetch. Contexts 0, 1 and 3 run tight loops (five instructions in 24, 26 and 28
    ticks: each fetches in about five of every six of its slots; context 2 is off) while the host writes
    128 words into the unused upper half of the store. Every edge of all three keeps its
    spacing, and the words read back. (Mutation campaign 11-13: the grant taking any slot
    during a run, project.v `| running` for `| ~running`, survived every simulation; the
    formal proof C6 catches it, the campaign runs simulations.)"""
    import random
    prog = assemble("""
    .entry 0, a
    .entry 1, b
    .entry 3, c
    .own 0, 0
    .own 1, 1
    .own 2, 3
    a:  ADDT 12
        EMIT 1, 1, 1
        ADDT 12
        EMIT 1, 0, 1
        JMP a
    b:  ADDT 13
        EMIT 2, 2, 2
        ADDT 13
        EMIT 2, 0, 2
        JMP b
    c:  ADDT 14
        EMIT 4, 4, 4
        ADDT 14
        EMIT 4, 0, 4
        JMP c
    """)
    assert max(a for a in range(256) if prog.words[a]) < 128
    rng = random.Random(1113)
    words = [rng.getrandbits(32) for _ in range(128)]
    pins = PinLog()
    host = await bring_up(dut, pins)
    await host.load(prog)
    await host.start()
    await ClockCycles(dut.clk, 400)
    await host.write_imem(128, words)                      # during the run
    st = await host.clear_err()
    assert st["running"] and not st["host_err"], st
    await ClockCycles(dut.clk, 400)
    await host.stop()
    assert await host.read_imem(128, 128) == words
    for pin, half in ((0, 12), (1, 13), (2, 14)):
        e = [t for t, lv in pins.edges(pin)]
        gaps = {b - a for a, b in zip(e[1:-1], e[2:-1])}  # first drive to the STOP
        assert len(e) > 100 and gaps == {half}, (pin, len(e), sorted(gaps))


@cocotb.test()
async def test_pages_over_spi(dut):
    """v2 program pages through SPI, the host interface, project.v and the four
    macros: two UART transmitters, both at address 0, context 0 at 115200 baud on pin 0 from
    page 3 and context 1 at 57600 on pin 1 from page 1 (impossible on one 256-word store:
    both programs start at 0). host.load sends IMEM_PAGE and WRITE_CFG byte 14, and reads
    every page back. Both receivers decode their message, and the digest equals the ISS's."""
    from escasm import paged

    def tx(ctx, pin, baud):
        return assemble(f".equ uart_tx.CTX, {ctx}\n.equ uart_tx.PIN, {pin}\n"
                        f".equ uart_tx.BAUD, {baud}\n" '.include "uart_tx.asm"\n', base_dir=FW)
    image = paged({3: tx(0, 0, 115200), 1: tx(1, 1, 57600)})
    rx0, rx1 = UartRx(0, 25e6 / 115200), UartRx(1, 25e6 / 57600)
    board = Board(rx0, rx1)
    host = await bring_up(dut, board)
    n = await host.load(image)
    dut._log.info(f"loaded {n} words over SPI in two pages and verified")
    await host.start()
    await ClockCycles(dut.clk, 4 * 10 * 434 + 2000)
    assert rx0.bytes == [0x55, 0x4B, 0x21, 0x0A], rx0.bytes
    assert rx1.bytes == [0x55, 0x4B, 0x21, 0x0A], rx1.bytes
    assert not board.errors(), board.errors()
    for k in (0, 1):
        assert (await host.read_dbg(k, 7) >> 2) & 3 == 2, k    # HALTED
    chip = await host.read_dbg(0, 16)
    m = Machine(image)
    m.run(400_000)
    dut._log.info(f"digest chip 0x{chip:08x} ISS 0x{m.dg:08x}")
    assert chip == m.dg
    await host.stop()


@cocotb.test()
async def test_slow_bitbang_host_like_the_demo_board(dut):
    """The demo board's bit-bang (sw/rp2350/bringup.py, Link): MOSI, sample MISO
    BEFORE the rising edge, SCK high, SCK low, with microsecond gaps as in MicroPython.
    Sampling after the edge would read the next bit (the chip updates MISO ~3 clocks in)."""
    host_board = Board()
    await bring_up(dut, host_board)
    gap = 60                                   # 2.4 us between pin writes at 25 MHz
    ui = UiBit.shadow

    async def setbit(bit, v):
        cur = ui[id(dut)]
        ui[id(dut)] = (cur & ~(1 << bit)) | ((v & 1) << bit)
        dut.ui_in.value = ui[id(dut)]
        await ClockCycles(dut.clk, gap)

    async def xfer(data, sample_before=True):
        out = []
        await setbit(0, 0)
        for byte in data:
            r = 0
            for i in range(7, -1, -1):
                await setbit(2, (byte >> i) & 1)
                if sample_before:
                    r = (r << 1) | (int(dut.uo_out.value) & 1)
                await setbit(1, 1)
                if not sample_before:
                    r = (r << 1) | (int(dut.uo_out.value) & 1)
                await setbit(1, 0)
            out.append(r)
        await setbit(0, 1)
        return out

    good = await xfer([0x00, 0, 0, 0])
    st = good[0]
    assert st & 0x0F == 12 and not st & 0x80, hex(st)   # understudies (4.0): protocol version 12
    bad = await xfer([0x00, 0, 0, 0], sample_before=False)
    assert bad != good                          # the wrong discipline really is wrong
