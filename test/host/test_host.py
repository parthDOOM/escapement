"""Unit tests for escapement_host against docs/12-HOST-PROTOCOL.md."""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

from eschost import AsyncHost
from spi_master import SpiMaster


class Pulses:
    """Counts single-cycle strobes and records the data seen with them."""

    def __init__(self, dut):
        self.dut = dut
        self.start = self.stop = 0
        self.irq_clear, self.push, self.pop = [], [], []
        self.ctx_stop, self.ctx_start = [], []             # v1.7 (S3)
        self.ctx_swap = []                                 # 4.0: (strobe, {cancel, n})
        cocotb.start_soon(self._watch())

    async def _watch(self):
        d = self.dut
        while True:
            await RisingEdge(d.clk)
            if int(d.start.value):
                self.start += 1
            if int(d.stop.value):
                self.stop += 1
            if int(d.irq_clear.value):
                self.irq_clear.append(int(d.irq_clear.value))
            if int(d.mbx_rx_push.value):
                m = int(d.mbx_rx_push.value)
                ctx = m.bit_length() - 1
                self.push.append((m, (int(d.mbx_rx_data.value) >> (32 * ctx)) & 0xFFFFFFFF))
            if int(d.mbx_tx_pop.value):
                self.pop.append(int(d.mbx_tx_pop.value))
            if int(d.ctx_stop.value):
                self.ctx_stop.append(int(d.ctx_stop.value))
            if int(d.ctx_start.value):
                self.ctx_start.append(int(d.ctx_start.value))
            if int(d.ctx_swap.value):
                self.ctx_swap.append((int(d.ctx_swap.value), int(d.swap_v.value)))


async def setup(dut, half=8, jitter=0, seed=1):
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    for s in ("running", "ctx_state", "irq_pending", "fault_valid", "mbx_rx_full",
              "mbx_tx_data", "mbx_tx_empty", "core_busy"):
        getattr(dut, s).value = 0
    dut.mbx_tx_empty.value = 0xF
    dut.rst_n.value = 0
    spi = SpiMaster(dut, dut.clk, dut.cs_n, dut.sck, dut.mosi, dut.miso, half, jitter, seed)
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)
    return AsyncHost(spi.xfer), spi, Pulses(dut)


@cocotb.test()
async def test_status_and_identity(dut):
    host, _, _ = await setup(dut)
    dut.ctx_state.value = 0b10_01_11_00
    dut.irq_pending.value = 0b0101
    dut.mbx_rx_full.value = 0b0011
    dut.mbx_tx_empty.value = 0b1010
    s = await host.status()
    assert s["version"] == 12 and not s["host_err"] and not s["running"]
    assert s["irq"] and s["ctx_state"] == 0b10011100
    assert s["rx_full"] == 0b0011 and s["tx_empty"] == 0b1010 and s["irq_pending"] == 0b0101
    dut.running.value = 1
    dut.fault_valid.value = 1
    s = await host.status()
    assert s["running"] and s["fault"]


async def imem_round_trip(dut, half, jitter, seed):
    host, _, _ = await setup(dut, half, jitter, seed)
    rng = random.Random(seed)
    words = [rng.randrange(1 << 32) for _ in range(256)]
    st = await host.write_imem(0, words)
    assert not st["host_err"]
    got = await host.read_imem(0, 256)
    assert got == words, f"first diff at {next(i for i in range(256) if got[i] != words[i])}"
    # Partial read from an odd address, wrapping past 255.
    got = await host.read_imem(250, 10)
    assert got == words[250:] + words[:4]


@cocotb.test()
async def test_imem_round_trip_at_sck_limit(dut):
    """f_SCK = f_clk/8 exactly (SCK high/low = 4 clocks), all 256 words."""
    await imem_round_trip(dut, half=4, jitter=0, seed=11)


@cocotb.test()
async def test_imem_round_trip_jittered(dut):
    """SCK half-periods randomly 4..12 clocks."""
    await imem_round_trip(dut, half=8, jitter=4, seed=12)


@cocotb.test()
async def test_cfg_start_stop(dut):
    host, _, pulses = await setup(dut)
    await host.write_cfg(0b1011, 0x44332211, 0xF0, 0xBEEF, 0x81)
    assert int(dut.ctx_enable.value) == 0b1011 and int(dut.entry_pcs.value) == 0x44332211
    assert int(dut.pin_owned.value) == 0xF0 and int(dut.pin_owner.value) == 0xBEEF
    assert int(dut.pin_od.value) == 0x81 and int(dut.ctx_bank.value) == 0
    assert int(dut.ctx_pair.value) == 0
    await host.start()
    await host.stop()
    assert (pulses.start, pulses.stop) == (1, 1)
    dut.running.value = 1
    st = await host.start()          # START while running: ignored, host error
    st = await host.status()
    assert pulses.start == 1 and st["host_err"]
    await host.write_cfg(0, 0, 0, 0, 0)  # WRITE_CFG while running: ignored
    assert int(dut.ctx_enable.value) == 0b1011
    await host.clear_err()
    assert not (await host.status())["host_err"]


@cocotb.test()
async def test_cfg_bank_b(dut):
    """v1.2: WRITE_CFG bytes 10-13 set pin bank B; a 9-byte (v1.1) frame leaves them."""
    host, spi, _ = await setup(dut)
    await host.write_cfg(0b0001, 0x00000000, 0x15F0, 0x2A5BEEF, 0x81, 0b0110)
    assert int(dut.pin_owned.value) == 0x15F0 and int(dut.pin_owner.value) == 0x2A5BEEF
    assert int(dut.ctx_bank.value) == 0b0110 and int(dut.pin_od.value) == 0x81
    await spi.xfer(bytes((0x12, 0b0011, 1, 2, 3, 4, 0x0F, 0x12, 0x34, 0x00)))
    assert int(dut.ctx_enable.value) == 0b0011 and int(dut.entry_pcs.value) == 0x04030201
    assert int(dut.pin_owned.value) == 0x150F and int(dut.pin_owner.value) == 0x2A51234
    assert int(dut.ctx_bank.value) == 0b0110 and int(dut.pin_od.value) == 0


@cocotb.test()
async def test_cfg_pair(dut):
    """v1.7: WRITE_CFG byte 10 bits 7:4 set the pair-mode contexts, beside bank B in bits
    3:0; a 9-byte frame leaves both."""
    host, spi, _ = await setup(dut)
    await host.write_cfg(0b0011, 0, 0, 0, 0, 0b0110, 0b0011)
    assert int(dut.ctx_pair.value) == 0b0011 and int(dut.ctx_bank.value) == 0b0110
    await spi.xfer(bytes((0x12, 0b0001, 1, 2, 3, 4, 0x0F, 0x12, 0x34, 0x00)))
    assert int(dut.ctx_pair.value) == 0b0011 and int(dut.ctx_bank.value) == 0b0110
    await host.write_cfg(0b0001, 0, 0, 0, 0, 0b1001, 0b1100)
    assert int(dut.ctx_pair.value) == 0b1100 and int(dut.ctx_bank.value) == 0b1001


@cocotb.test()
async def test_live_write_in_a_free_slot(dut):
    """v1.7 (S3): WRITE_IMEM during a run writes each word in a free fetch slot."""
    host, _, _ = await setup(dut)
    await host.write_imem(5, [0x11111111, 0x11111111])
    dut.running.value = 1
    await host.write_imem(5, [0x22222222, 0x33333333])
    assert not (await host.status())["host_err"]
    dut.running.value = 0
    assert await host.read_imem(5, 2) == [0x22222222, 0x33333333]


@cocotb.test()
async def test_live_write_waits_for_a_free_slot(dut):
    host, _, _ = await setup(dut)
    await host.write_imem(5, [0x11111111])
    dut.running.value = 1
    dut.tb_free.value = 0
    await host.write_imem(5, [0x44444444])
    assert int(dut.imem_wpend.value) and not (await host.status())["host_err"]
    dut.tb_free.value = 1
    await ClockCycles(dut.clk, 2)
    assert not int(dut.imem_wpend.value)
    dut.running.value = 0
    assert await host.read_imem(5, 1) == [0x44444444]


@cocotb.test()
async def test_live_write_refusals(dut):
    """A second word while one waits, a command that would move a waiting word's address,
    and the tape during a run: host error, and the waiting word still lands where aimed."""
    host, _, _ = await setup(dut)
    await host.write_imem(5, [0x11111111, 0x66666666, 0x99999999])
    await host.write_tape(5, [0x55555555])                  # a refused read still reads mem_addr
    await host.write_tape(9, [0x77777777])
    dut.running.value = 1
    dut.tb_free.value = 0
    await host.write_imem(5, [0xAAAAAAAA, 0xBBBBBBBB])      # B completes while A waits
    assert (await host.status())["host_err"]
    await host.clear_err()
    await host.read_tape(9, 1)                              # would move A's address
    assert (await host.status())["host_err"]
    await host.clear_err()
    await host.write_imem(7, [0xCCCCCCCC])                  # so would this
    assert (await host.status())["host_err"]
    await host.clear_err()
    dut.tb_free.value = 1
    await ClockCycles(dut.clk, 2)
    await host.write_tape(9, [0x88888888])                  # the tape during a run
    assert (await host.status())["host_err"]
    await host.clear_err()
    dut.running.value = 0
    assert await host.read_imem(5, 3) == [0xAAAAAAAA, 0x66666666, 0x99999999]
    assert await host.read_tape(9, 1) == [0x77777777]


@cocotb.test()
async def test_refused_write_imem_writes_nothing(dut):
    """D-82 (v3.4): a WRITE_IMEM whose address byte is refused while a word waits is not
    carried out, even when the waiting word lands before the refused frame's first word: the
    rest of the frame is ignored. Before the fix that word was written after the waiting one."""
    host, _, _ = await setup(dut)
    await host.write_imem(5, [0x11111111, 0x66666666, 0x99999999])
    await host.write_imem(9, [0x12121212])
    dut.running.value = 1
    dut.tb_free.value = 0                                   # every context RUNNING
    await host.write_imem(5, [0xAAAAAAAA])                  # waits for a free slot
    assert int(dut.imem_wpend.value) and not (await host.status())["host_err"]

    async def free_after_address():                         # a context halts after the byte
        while int(dut.u_host.idx.value) != 2:
            await RisingEdge(dut.clk)
        dut.tb_free.value = 1

    cocotb.start_soon(free_after_address())
    await host.write_imem(9, [0xCCCCCCCC])
    assert (await host.status())["host_err"]
    await host.clear_err()
    await ClockCycles(dut.clk, 4)
    dut.running.value = 0
    assert await host.read_imem(5, 3) == [0xAAAAAAAA, 0x66666666, 0x99999999]
    assert await host.read_imem(9, 1) == [0x12121212]


@cocotb.test()
async def test_refused_word_ends_its_frame(dut):
    """D-82 (v3.4): a word refused because the one before it still waits ends the frame:
    a later word of the same frame is not written, even after the waiting word has landed (so
    nothing shifts to the refused word's address)."""
    host, _, _ = await setup(dut)
    await host.write_imem(5, [0x11111111, 0x66666666, 0x99999999])
    dut.running.value = 1
    dut.tb_free.value = 0

    async def free_after_second_word():                     # B's last byte is byte 9
        while int(dut.u_host.idx.value) != 10:
            await RisingEdge(dut.clk)
        dut.tb_free.value = 1

    cocotb.start_soon(free_after_second_word())
    await host.write_imem(5, [0xAAAAAAAA, 0xBBBBBBBB, 0xCCCCCCCC])
    assert (await host.status())["host_err"]
    await host.clear_err()
    dut.running.value = 0
    assert await host.read_imem(5, 3) == [0xAAAAAAAA, 0x66666666, 0x99999999]


@cocotb.test()
async def test_read_refused_at_its_address_byte(dut):
    """A READ_TAPE or READ_IMEM whose address byte arrives while a written word waits is refused
    then, even if the word lands before the read's first data byte (11-15: a mutant that refused
    it only when the word still waited at that byte passed every suite)."""
    host, _, _ = await setup(dut)
    await host.write_tape(0, list(range(16)))                # (a refused read still reads
    await host.write_imem(0, list(range(16)))                # mem_addr: no X on miso)
    for read in (host.read_tape, host.read_imem):
        dut.running.value = 1
        dut.tb_free.value = 0
        await host.write_imem(5, [0xAAAAAAAA])               # waits for a free slot
        assert int(dut.imem_wpend.value) and not (await host.status())["host_err"]

        async def free_after_address():                       # the slot frees between the bytes
            while int(dut.u_host.idx.value) != 2:
                await RisingEdge(dut.clk)
            dut.tb_free.value = 1

        cocotb.start_soon(free_after_address())
        await read(9, 1)
        assert not int(dut.imem_wpend.value)                  # the word landed in the read
        assert (await host.status())["host_err"], read.__name__
        await host.clear_err()
    dut.running.value = 0


@cocotb.test()
async def test_ctx_stop_and_start(dut):
    """v1.7 (S3): CTX_STOP / CTX_START strobe their mask during a run; CTX_START refuses a
    context that is RUNNING or not enabled, both refuse while stopped (host error, no strobe)."""
    host, _, pulses = await setup(dut)
    await host.write_cfg(0b0011, 0, 0, 0, 0)
    dut.running.value = 1
    dut.ctx_state.value = 0b00_00_01_01                     # contexts 0 and 1 RUNNING
    await host.ctx_stop(0b0010)
    assert pulses.ctx_stop == [0b0010] and not (await host.status())["host_err"]
    dut.ctx_state.value = 0b00_00_10_01                     # context 1 HALTED
    await host.ctx_start(0b0010)
    assert pulses.ctx_start == [0b0010] and not (await host.status())["host_err"]
    for mask in (0b0001, 0b0100, 0b0011):                   # RUNNING; not enabled; both
        await host.ctx_start(mask)
        assert (await host.status())["host_err"], mask
        await host.clear_err()
    assert pulses.ctx_start == [0b0010]
    dut.running.value = 0
    dut.ctx_state.value = 0
    await host.ctx_stop(0b0010)
    assert (await host.status())["host_err"]
    await host.clear_err()
    await host.ctx_start(0b0010)
    assert (await host.status())["host_err"]
    assert pulses.ctx_stop == [0b0010] and pulses.ctx_start == [0b0010]


@cocotb.test()
async def test_ctx_swap(dut):
    """4.0: CTX_SWAP strobes its pair with {cancel, n} during a run; it is refused while stopped and for a pair
    that has no understudy: not configured, or with a context off (host error, no strobe)."""
    host, _, pulses = await setup(dut)
    want = []
    for under in range(4):
        for enable in (0b1111, 0b1011, 0b1110, 0b0011, 0b1101, 0b0111):
            dut.running.value = 0
            await host.write_cfg(enable, 0, 0, 0, 0, 0, 0, 0, 0, under)
            for run in (0, 1):
                dut.running.value = run
                for p in (0, 1):
                    n, cancel = (enable + under + p) & 15, bool(enable & 1)
                    await host.ctx_swap(p, n, cancel)
                    ok = run and under >> p & 1 and enable >> 2 * p & 3 == 3
                    assert (await host.status())["host_err"] == (not ok), (under, enable, run, p)
                    if ok:
                        want.append((1 << p, cancel << 4 | n))
                    await host.clear_err()
    assert pulses.ctx_swap == want and len(want) > 8


@cocotb.test()
async def test_ctx_start_refusal_for_every_context_and_state(dut):
    """v1.7 (S3): CTX_START's rule per context, each of the four in each state: refused while
    RUNNING (state 1), strobed while IDLE (0), HALTED (2) or FAULTED (3), with every context
    enabled. (Mutation campaign 11-13: context 3's RUNNING bit, wrong two ways, survived; the
    test above uses contexts 0 and 1 only.)"""
    host, _, pulses = await setup(dut)
    await host.write_cfg(0b1111, 0, 0, 0, 0)
    dut.running.value = 1
    want = []
    for k in range(4):
        for st in (0, 1, 2, 3):
            others = sum(1 << (2 * j) for j in range(4) if j != k)   # the others RUNNING
            dut.ctx_state.value = others | (st << (2 * k))
            await host.ctx_start(1 << k)
            err = (await host.status())["host_err"]
            assert err == (st == 1), (k, st, err)
            if err:
                await host.clear_err()
            else:
                want.append(1 << k)
    assert pulses.ctx_start == want


@cocotb.test()
async def test_read_dbg(dut):
    host, _, _ = await setup(dut)
    for ctx in range(4):
        for sel in (0, 7, 14, 15, 16, 19, 31):      # v1.1: 5-bit select
            v = await host.read_dbg(ctx, sel)
            expect = ((0xD0 | ctx) << 24) | (sel << 16) | (0xBEEF ^ sel)
            assert v == expect, (ctx, sel, hex(v))


@cocotb.test()
async def test_mailboxes_and_irq_clear(dut):
    host, _, pulses = await setup(dut)
    await host.mbx_push(2, 0xCAFEF00D)
    assert pulses.push == [(0b0100, 0xCAFEF00D)]
    dut.mbx_rx_full.value = 0b0100
    await host.mbx_push(2, 0x12345678)
    assert len(pulses.push) == 1 and (await host.status())["host_err"]
    await host.clear_err()
    data = 0
    for k in range(4):
        data |= (0xA0000000 | k) << (32 * k)
    dut.mbx_tx_data.value = data
    dut.mbx_tx_empty.value = 0b1101          # only ctx 1 has data
    assert await host.mbx_pop(1) == 0xA0000001 and pulses.pop == [0b0010]
    assert await host.mbx_pop(3) is None and pulses.pop == [0b0010]
    await host.irq_clear(0b1001)
    assert pulses.irq_clear == [0b1001]


@cocotb.test()
async def test_unknown_command_and_aborted_frame(dut):
    host, spi, pulses = await setup(dut)
    await spi.xfer(bytes((0x99, 0, 0)))
    assert (await host.status())["host_err"]
    await host.clear_err()
    # Abort a WRITE_IMEM in the middle of a word: nothing is written, next frame is clean.
    await host.write_imem(9, [0x0BADF00D])
    await spi.xfer(bytes((0x10, 9, 0xDE, 0xAD, 0xBE, 0xEF)), abort_after_bits=8 * 4 + 3)
    assert await host.read_imem(9, 1) == [0x0BADF00D]
    s = await host.status()
    assert s["version"] == 12 and not s["host_err"] and pulses.start == 0


@cocotb.test()
async def test_tape_space(dut):
    """v1.1 WRITE_TAPE/READ_TAPE reach the tape only; the program store is untouched."""
    host, _, _ = await setup(dut)
    await host.write_imem(0x20, [0x11111111, 0x22222222])
    await host.write_tape(0x20, [0xA5A5A5A5, 0x5A5A5A5A, 0xDEADBEEF])
    assert await host.read_tape(0x20, 3) == [0xA5A5A5A5, 0x5A5A5A5A, 0xDEADBEEF]
    assert await host.read_imem(0x20, 2) == [0x11111111, 0x22222222]
    s = await host.status()
    assert not s["host_err"], s
    dut.running.value = 1                        # writes while running are refused
    await host.write_tape(0x20, [0])
    dut.running.value = 0
    assert (await host.status())["host_err"]
    await host.clear_err()
    assert await host.read_tape(0x20, 1) == [0xA5A5A5A5]


# --------------------------------------------------------------------------- v1.3


async def busy_pattern(dut, density, seed):
    """Drive core_busy: high in a random `density` share of cycles."""
    rng = random.Random(seed)
    while True:
        await RisingEdge(dut.clk)
        dut.core_busy.value = int(rng.random() < density)


@cocotb.test()
async def test_tape_read_while_running(dut):
    """v1.3: READ_TAPE during a run returns the right words even when the core holds the
    port in 90% of cycles: each word waits for a free cycle, and host error stays clear."""
    host, _, _ = await setup(dut, half=4)
    words = [(0x9E3779B9 * (i + 1)) & 0xFFFFFFFF for i in range(24)]
    await host.write_tape(0x30, words)
    dut.running.value = 1
    busy = cocotb.start_soon(busy_pattern(dut, 0.9, 7))
    assert await host.read_tape(0x30, 24) == words
    assert await host.read_tape(0x3C, 1) == [words[12]]
    busy.cancel()
    dut.core_busy.value = 0
    s = await host.status()
    assert s["running"] and not s["host_err"], s


@cocotb.test()
async def test_tape_read_stale_sets_host_error(dut):
    """If the port is never free before a word is sent, host error is set (the word is
    undefined); the host clears it and reads again."""
    host, _, _ = await setup(dut, half=4)
    await host.write_tape(0x10, [0x12345678, 0x9ABCDEF0])
    dut.running.value = 1
    dut.core_busy.value = 1
    await host.read_tape(0x10, 2)
    s = await host.clear_err()                   # status byte before the clear
    assert s["host_err"], s
    dut.core_busy.value = 0
    assert await host.read_tape(0x10, 2) == [0x12345678, 0x9ABCDEF0]
    assert not (await host.clear_err())["host_err"]


@cocotb.test()
async def test_tape_read_stale_first_word(dut):
    """The first word of a READ_TAPE is checked too. The frame ends before the last byte of
    that word, where the engine would fetch (and check) the next word, so only the first
    word's fetch can set host error here."""
    host, spi, _ = await setup(dut, half=4)
    await host.write_tape(0x10, [0x12345678])
    dut.running.value = 1
    dut.core_busy.value = 1
    await spi.xfer(bytes((0x14, 0x10, 0x00, 0x00, 0x00, 0x00)))   # READ_TAPE, addr, 4 of 5 bytes
    dut.core_busy.value = 0
    s = await host.clear_err()                   # status byte before the clear
    assert s["host_err"], s


@cocotb.test()
async def test_reset_clears_config_and_keeps_memories(dut):
    """sec. 9: a reset clears the configuration, fires no strobe, starts nothing, and writes
    no memory word: the program store and the tape keep what was loaded before it."""
    host, spi, pulses = await setup(dut)
    imem = [(0x9E3779B9 * (i + 3)) & 0xFFFFFFFF for i in range(8)]
    tape = [(0x85EBCA6B * (i + 5)) & 0xFFFFFFFF for i in range(8)]
    await host.write_imem(0, imem)
    await host.write_tape(0, tape)
    await spi.xfer(bytes((0x12,)) + bytes((0xFF,) * 15))           # every configuration bit set
    config = ("ctx_enable", "entry_pcs", "pin_owned", "pin_owner", "pin_od", "ctx_bank", "ctx_pair", "ctx_page", "ctx_span", "ctx_under")
    assert all(int(getattr(dut, s).value) for s in config)
    seen = (pulses.start, pulses.stop, len(pulses.irq_clear), len(pulses.push), len(pulses.pop))
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 8)
    for s in config:
        assert int(getattr(dut, s).value) == 0, s
    assert (pulses.start, pulses.stop, len(pulses.irq_clear), len(pulses.push), len(pulses.pop)) == seen
    s = await host.status()
    assert not s["host_err"] and not s["running"], s
    assert await host.read_imem(0, 8) == imem
    assert await host.read_tape(0, 8) == tape


@cocotb.test()
async def test_tape_ack(dut):
    """TAPE_ACK gives one tape_ack strobe with the byte, while running or stopped."""
    host, _, _ = await setup(dut)
    seen = []

    async def watch():
        while True:
            await RisingEdge(dut.clk)
            if int(dut.tape_ack.value):
                seen.append(int(dut.tape_ack_v.value))
    w = cocotb.start_soon(watch())
    await host.tape_ack(0x5A)
    dut.running.value = 1
    await host.tape_ack(0xC3)
    await ClockCycles(dut.clk, 4)
    w.cancel()
    assert seen == [0x5A, 0xC3]
    assert not (await host.status())["host_err"]


@cocotb.test()
async def test_tape_reads_use_one_cycle_per_word(dut):
    """D-29: a READ_TAPE word costs one SRAM access (a granted cycle), not one per cycle."""
    host, _, _ = await setup(dut)
    await host.write_tape(0, list(range(8)))
    grants = []

    async def watch():
        while True:
            await RisingEdge(dut.clk)
            if int(dut.tape_gnt.value):
                grants.append(1)
    w = cocotb.start_soon(watch())
    assert await host.read_tape(0, 8) == list(range(8))
    w.cancel()
    assert len(grants) == 10                    # addresses 0-9: one word held, one fetched ahead


# ---------------------------------------------------------------- v2: program pages


@cocotb.test()
async def test_imem_pages_are_separate(dut):
    """Program memory starts on page 0. Each of its four pages has 256 words and wraps
    within the page. IMEM_PAGE selects the page for reads and writes. The tape has no pages."""
    host, spi, _ = await setup(dut)
    assert int(dut.mem_page.value) == 0, "reset must select program page 0"
    rng = random.Random(21)
    pages = [[rng.randrange(1 << 32) for _ in range(256)] for _ in range(4)]
    for p in (2, 0, 3, 1):
        await host.imem_page(p)
        assert int(dut.mem_page.value) == p
        assert not (await host.write_imem(0, pages[p]))["host_err"]
    await host.write_tape(0, [0x0BADF00D])
    for p in (3, 1, 0, 2):
        await host.imem_page(p)
        got = await host.read_imem(0, 256)
        assert got == pages[p], (p, next(i for i in range(256) if got[i] != pages[p][i]))
        assert await host.read_imem(254, 4) == pages[p][254:] + pages[p][:2]
    await host.imem_page(1)
    assert await host.read_tape(0, 1) == [0x0BADF00D]
    await host.write_imem(255, [0x11111111, 0x22222222])   # wraps to word 0 of page 1
    assert await host.read_imem(255, 2) == [0x11111111, 0x22222222]
    await host.imem_page(2)
    assert await host.read_imem(255, 2) == [pages[2][255], pages[2][0]]
    await spi.xfer(bytes((0x24, 0x7D)))                     # only bits 1:0
    assert int(dut.mem_page.value) == 1
    assert not (await host.status())["host_err"]


@cocotb.test()
async def test_cfg_page_byte(dut):
    """WRITE_CFG byte 14 sets each context's page; a 9- or 13-byte frame leaves it (0
    after reset); it is ignored during a run, like the rest of WRITE_CFG."""
    host, spi, _ = await setup(dut)
    assert int(dut.ctx_page.value) == 0
    await host.write_cfg(0b1111, 0, 0, 0, 0, 0, 0, 0b11_10_01_00)
    assert int(dut.ctx_page.value) == 0b11100100
    await host.write_cfg(0b0011, 0, 0, 0, 0, 0b0110, 0b0011)          # 13 bytes
    assert int(dut.ctx_page.value) == 0b11100100 and int(dut.ctx_bank.value) == 0b0110
    await spi.xfer(bytes((0x12, 0b0001, 1, 2, 3, 4, 0x0F, 0x12, 0x34, 0x00)))   # 9 bytes
    assert int(dut.ctx_page.value) == 0b11100100
    await host.write_cfg(0b0001, 0, 0, 0, 0, 0, 0, 0b00_01_10_11)
    assert int(dut.ctx_page.value) == 0b00011011
    dut.running.value = 1
    await host.write_cfg(0b0001, 0, 0, 0, 0, 0, 0, 0xFF)
    assert int(dut.ctx_page.value) == 0b00011011 and (await host.status())["host_err"]


@cocotb.test()
async def test_cfg_span_byte(dut):
    """3.1: WRITE_CFG byte 15 sets the contexts that span (bits 3:0); a 14-byte or shorter
    frame leaves it (0 after reset); bytes after the 15th are ignored; it is ignored during a
    run, like the rest of WRITE_CFG."""
    host, spi, _ = await setup(dut)
    assert int(dut.ctx_span.value) == 0
    await host.write_cfg(0b0011, 0, 0, 0, 0, 0, 0, 0b01_00_01_00, 0b0011)
    assert int(dut.ctx_span.value) == 0b0011 and int(dut.ctx_page.value) == 0b01000100
    await host.write_cfg(0b0001, 0, 0, 0, 0, 0, 0, 0b00_01_00_00)          # 15 bytes
    assert int(dut.ctx_span.value) == 0b0011 and int(dut.ctx_page.value) == 0b00010000
    await spi.xfer(bytes((0x12, 0b0001, 1, 2, 3, 4, 0x0F, 0x12, 0x34, 0x00)))   # 9 bytes
    assert int(dut.ctx_span.value) == 0b0011
    await spi.xfer(bytes((0x12,)) + bytes(13) + bytes((0x00, 0xF4)) + bytes((0x0F,) * 20))
    assert int(dut.ctx_span.value) == 0b0100                               # only bits 3:0, once
    dut.running.value = 1
    await host.write_cfg(0b0001, 0, 0, 0, 0, 0, 0, 0, 0b1111)
    assert int(dut.ctx_span.value) == 0b0100 and (await host.status())["host_err"]


@cocotb.test()
async def test_imem_page_while_a_word_waits(dut):
    """IMEM_PAGE during a run is accepted, but refused while a live word waits (the page is
    part of the waiting word's address): host error, the page unchanged, and the word lands
    in the page it was aimed at."""
    host, _, _ = await setup(dut)
    for p in range(4):
        await host.imem_page(p)
        await host.write_imem(7, [0x10101010 * (p + 1)])
    await host.imem_page(2)
    dut.running.value = 1
    await host.imem_page(3)                                 # no word waits: accepted
    assert int(dut.mem_page.value) == 3 and not (await host.status())["host_err"]
    dut.tb_free.value = 0
    await host.write_imem(7, [0xCAFEF00D])
    assert int(dut.imem_wpend.value)
    await host.imem_page(1)
    assert (await host.status())["host_err"] and int(dut.mem_page.value) == 3
    await host.clear_err()
    dut.tb_free.value = 1
    await ClockCycles(dut.clk, 2)
    assert not int(dut.imem_wpend.value)
    dut.running.value = 0
    for p, want in ((3, 0xCAFEF00D), (1, 0x20202020), (2, 0x30303030), (0, 0x10101010)):
        await host.imem_page(p)
        assert await host.read_imem(7, 1) == [want], p


@cocotb.test()
async def test_sram_macro_ties(dut):
    """Every SRAM macro is tied as its datasheet requires: A_DLY high (the delay select; the
    vendor model only reports another value, with $display and $stop, which no test saw) and
    the BIST port off (A_BIST_EN low). No model gives A_DLY a function, so only its tie shows
    it. (exclusion audit 3.4, 12-01: escapement_sram_const_6c8bc178 and escapement_sram_big_const_1c5ab090
    survived every suite and were excluded.)"""
    await setup(dut)
    macros = {"tape": dut.u_tape.sram, "store": dut.u_sram.sram}
    for name, m in macros.items():
        assert int(m.A_DLY.value) == 1, f"{name}: A_DLY must be tied high"
        assert int(m.A_BIST_EN.value) == 0, f"{name}: the BIST port must be off"
