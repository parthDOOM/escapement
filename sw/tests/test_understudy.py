"""The understudy (4.0, docs/11-SEMANTICS.md 9.1) on the simulator: the lead stops, faults or is replaced at
any tick and no pin of the pair moves on another tick than it would have."""

from __future__ import annotations

import random
import re
import shutil
import json
import sys
from pathlib import Path

import pytest

from escasm import Image, assemble, assemble_file, understudy
from escmodels import Board, I2cController
from esciss import Machine
from esciss.machine import no_board_b

REPO = Path(__file__).resolve().parents[2]
FW = REPO / "firmware"
sys.path.insert(0, str(REPO / "test" / "cosim"))
from fw_cases import FIRMWARE_CASES, fw_image  # noqa: E402

# one program of each kind: made edges, answered edges, open drain, bank B, pair mode, tape, mailboxes, the line unit
CASES = ["spi_tx", "ws2812_lu", "can_tx_lu", "can_tx", "ws2812", "uart_tx_gen", "spi_mode3", "spi_target", "i2c_ctrl", "jtag_idcode", "swd_idcode",
         "lin_tx", "flexray_tx", "snes_pad", "microwire_93c46", "onewire"]
LEVELS = [("uio_out", "uio_oe"), ("ob", None)]


def pins(m):
    """What the board sees of the pins on every tick."""
    return [(p["uio_out"] & p["uio_oe"], p["uio_oe"], p["ob"]) for p in m.pins]


class Pair:
    """The host's side of a pair: models written for the program's own context reach it as the lead."""

    def __init__(self, m, ctx):
        self.m, self.c = m, ctx

    def host_rx_push(self, ctx, word):
        self.m.host_rx_push(ctx & 2 if ctx == self.c else ctx, word)

    def host_tx_pop(self, ctx):
        return self.m.host_tx_pop(ctx & 2 if ctx == self.c else ctx)

    def __getattr__(self, name):
        return getattr(self.m, name)


def run(name, kill=None, twin=True):
    """The case `name` with an understudy; `kill`: (tick, what), done to the driver."""
    fw, ticks, factory = FIRMWARE_CASES[name]
    image = fw_image(name, fw, FW)
    c = image.ctx_enable.index(True)
    board, host, check, *bb = factory()
    m = Machine(understudy(image) if twin else image, board=board, board_b=bb[0] if bb else no_board_b)
    if host is not None:
        host.machine = Pair(m, c) if twin else m
    if kill is None:
        m.run(ticks, stop_when_idle=False)
    else:
        at, what = kill
        m.run(at, stop_when_idle=False)
        what(m, 2 * (c >> 1) + m.driver[c >> 1] if twin else c)
        m.run(ticks - at, stop_when_idle=False)
    return m, check(board, host)


def stop(m, c):
    m.host_ctx_stop(1 << c)


def upset(m, c):
    """A soft error: the context's PC lands on a word that is no instruction, and it faults."""
    m.imem[1023], m.ctx[c].inflight = 0, []
    m.ctx_page = list(m.ctx_page)
    m.ctx_page[c], m.ctx[c].pc = 3, 255


@pytest.mark.parametrize("name", CASES)
def test_the_pins_do_not_show_that_the_lead_died(name):
    ref, errs = run(name)
    assert not errs, errs
    want = pins(ref)
    moves = [t for t in range(1, len(want)) if want[t] != want[t - 1]]
    rnd = random.Random(name)
    for what in (stop, upset):
        at = rnd.randrange(moves[0], moves[-1])
        m, errs = run(name, (at, what))
        assert pins(m) == want and not errs, (at, what.__name__, errs)
        assert m.driver != [0, 0]
    alone, errs = run(name, (at, stop), twin=False)            # control
    assert pins(alone) != want


@pytest.mark.parametrize("name", [n for n in CASES if n not in ("ws2812", "onewire")])     # (context 3: another slot)
def test_the_pair_moves_its_pins_one_tick_later_than_the_program_alone(name):
    """Models that answer the chip see the tick, so only until the first answer may differ."""
    alone, _ = run(name, twin=False)
    m, _ = run(name)
    a, b = pins(alone), pins(m)
    first = next(t for t in range(1, len(a)) if a[t] != a[t - 1])
    assert b[first + 1] == a[first] and b[:first + 1] == a[:1] + a[:first]


def test_the_understudy_is_the_lead_one_tick_ago():
    fw, ticks, factory = FIRMWARE_CASES["i2c_ctrl"]
    board, host, check = factory()
    m = Machine(understudy(fw_image("i2c_ctrl", fw, FW)), board=board)
    host.machine = m
    before = None
    for _ in range(ticks):
        lead = [m.dbg_read(0, s) for s in range(14)]
        m.run(1, stop_when_idle=False)
        assert before is None or [m.dbg_read(1, s) for s in range(14)] == lead
        before = lead
    assert not check(board, host) and m.dbg_read(0, 28) == 0b0110


@pytest.mark.parametrize("phase", range(4))
def test_restarting_both_at_once_is_a_pair_in_step_again(phase):
    m = Machine(understudy(assemble_file(FW / "uart_tx.asm")))
    m.run(500, stop_when_idle=False)
    m.host_ctx_stop(3)
    m.run(6, stop_when_idle=False)
    assert m.outputs() == (m.outputs()[0], 0)
    while m.now % 4 != phase:                                  # whichever slot the command lands in
        m.run(1, stop_when_idle=False)
    m.host_ctx_start(3)
    m.run(8, stop_when_idle=False)
    m.host_irq_clear(2)
    before = None
    for _ in range(3000):
        lead = [m.dbg_read(0, s) for s in range(14)]
        m.run(1, stop_when_idle=False)
        assert before is None or [m.dbg_read(1, s) for s in range(14)] == lead
        before = lead
    assert m.dbg_read(0, 28) == 0b0110


EEPROM = (FW / "i2c_eeprom.asm").read_text(encoding="utf-8")
SCRIPT = [("write", 0x50, 0x10 + i, [i, 255 - i]) if i % 2 == 0 else ("read", 0x50, 0x0F + i, 2) for i in range(14)]


def update(seed, seamless=True):
    """A 24C02 replaced by another build (every answer a tick later) while a controller uses it."""
    r = random.Random(seed)
    new = assemble(EEPROM.replace(".equ LAT, 8", ".equ LAT, 9"), base_dir=FW)
    ctl = I2cController(2, 3, SCRIPT, mode="fast")
    board = Board(ctl)
    m = Machine(understudy(assemble(EEPROM, base_dir=FW), page=1), board=board)
    m.run(r.randrange(2000, 12000), stop_when_idle=False)
    if seamless:
        m.host_ctx_stop(2)
        m.run(2, stop_when_idle=False)
        for a, w in enumerate(new.words):
            m.imem_write(a, w, 1)
        m.host_ctx_start(2)
        m.run(r.randrange(24000, 45000), stop_when_idle=False)
        m.host_ctx_stop(1)
    else:
        m.host_ctx_stop(3)
        m.run(200, stop_when_idle=False)
        m.host_ctx_start(3)
    m.run(118000 - m.now, stop_when_idle=False)
    res = ctl.results
    return (not board.errors() and len(res) == len(SCRIPT) and all(all(x["acks"]) for x in res)
            and all(x["data"] == [i - 1, 256 - i] for i, x in enumerate(res) if i % 2))


def test_a_running_device_is_replaced_without_its_controller_noticing():
    assert all(update(seed) for seed in range(3))
    assert not update(100, seamless=False)                     # control: stop and restart


def test_the_driver_alone_writes_the_tape():
    src = ".entry 0, a\n.own 0, 0\na: MOVI r0, 7\n MOVI r1, 9\nb: STT r1, r0, 0\n ADDI r1, 1\n JMP b\n"
    m = Machine(understudy(assemble(src)))
    m.run(200, stop_when_idle=False)
    writes = [(t, w) for t, a, w in m.tape_log]
    assert [w for _, w in writes] == list(range(9, 9 + len(writes)))
    for victim in (1, 2, 1):                                   # and none is lost or made twice at a switch
        m.host_ctx_stop(victim)
        m.run(41, stop_when_idle=False)
        if victim == 1:
            break
    writes = [w for _, a, w in m.tape_log]
    assert writes[0] == 9 and all(b - a in (0, 1) for a, b in zip(writes, writes[1:]))


def test_a_pair_owns_the_line_unit_together():
    """9.1: both contexts' requests are one request to the unit, whose owner is the pair; no difference is flagged."""
    m = Machine(understudy(assemble_file(FW / "spi_tx.asm")))
    m.run(400, stop_when_idle=False)
    assert m.live[:2] == [True, True] and not m.ff.valid and m.lu.owner == 0 and m.differ == [False, False]


def test_a_request_of_one_context_alone_sets_the_flag():
    """... and what only one of the two asks of the unit is a difference, though no pin shows it."""
    text = (FW / "spi_tx.asm").read_text()
    a, b = (understudy(assemble(t), 1) for t in (text, text.replace("LINE", "NOP ;", 1)))
    a.words[256:512] = b.words[256:512]                              # (the understudy's page)
    m = Machine(a)
    m.run(60, stop_when_idle=False)
    assert m.differ[0]


def test_the_image_round_trips_and_refuses_two_contexts():
    v = understudy(assemble_file(FW / "ws2812.asm"), page=2)
    assert Image.from_json(v.to_json()).ctx_under == [False, True] and v.ctx_page == [0, 0, 0, 2]
    with pytest.raises(ValueError, match="one context"):
        understudy(assemble_file(FW / "combo_uart_i2c.asm"))


class Chip:
    """A 4.0 chip behind the host protocol: the frames the host sends, on the simulator."""

    def __init__(self, image, board=None):
        self.m = Machine(image, board=board)
        self.word, self.page, self.frames = 0, 0, []

    def __call__(self, tx):
        m, c = self.m, tx[0]
        self.frames.append(bytes(tx))
        m.run(8 * len(tx) * 25, stop_when_idle=False)              # SCK at 1 MHz, the chip at 25
        out = bytearray(len(tx))
        out[0] = 0x80 | 0xC
        if c == 0x30:
            out[-4:] = m.dbg_read(tx[1] >> 4 & 3, (tx[1] >> 2 & 0x10) | tx[1] & 0xF).to_bytes(4, "big")
        elif c == 0x22:
            m.host_ctx_stop(tx[1])
        elif c == 0x23:
            m.host_ctx_start(tx[1])
        elif c == 0x24:
            self.page = tx[1]
        elif c == 0x25:
            m.host_ctx_swap(tx[1] >> 4 & 1, tx[1] & 15, bool(tx[1] & 32))
        elif c == 0x50:
            m.host_irq_clear(tx[1])
        elif c == 0x10:
            for i in range((len(tx) - 2) // 4):
                m.imem_write(tx[1] + i, int.from_bytes(tx[2 + 4 * i:6 + 4 * i], "big"), self.page)
        m.run(4, stop_when_idle=False)
        return bytes(out)


def test_the_host_replaces_a_running_eeprom_step_by_step():
    from eschost import Host
    from eschost.live import plan_update, with_understudy
    old = with_understudy(assemble(EEPROM, base_dir=FW), 1)
    new = with_understudy(assemble(EEPROM.replace(".equ LAT, 8", ".equ LAT, 9"), base_dir=FW), 1)
    script = [("write", 0x50, 0x10 + i, [i, 255 - i]) if i % 2 == 0 else ("read", 0x50, 0x0F + i, 2) for i in range(60)]
    ctl = I2cController(2, 3, script, mode="fast")
    board = Board(ctl)
    chip = Chip(old, board)
    host = Host(chip)
    for _ in range(2):                                              # the understudy, then the old lead
        s = host.pair_state(0)
        assert len(s["live"]) == 2 or _ == 1
        ctx = 1 - s["driver"]
        host.reload(ctx, plan_update(old, new, ctx), paged=True)
        chip.m.run(30000, stop_when_idle=False)
        host.pair_watch(0)
        if _ == 0:
            assert host.pair_switch(0) == ctx
    chip.m.run(30000, stop_when_idle=False)
    assert host.pair_state(0) == {"driver": 1, "live": [0, 1], "differ": False, "swapping": False}
    assert chip.m.imem[:len(old.words) // 4] == chip.m.imem[256:512] == list(new.words[:256])
    chip.m.run(500000 - chip.m.now, stop_when_idle=False)
    assert not board.errors() and len(ctl.results) == 60 and all(all(r["acks"]) for r in ctl.results)


def test_an_update_leaves_the_page_of_the_running_copy_alone():
    """The new image holds the new program in both pages, as docs/32 builds it; the plan had written both."""
    from eschost import Host
    from eschost.live import plan_update, with_understudy
    released = (FW.parent / "scripts/repair/i2c_eeprom_342.asm").read_text(encoding="utf-8")
    old, new = (with_understudy(assemble(s, base_dir=FW), 1) for s in (released, EEPROM))
    script = [("write", 0x50, i & 0xF8, [i, 255 - i]) if i % 2 else ("read", 0x50, i & 0xF8, 2) for i in range(20)]
    ctl = I2cController(2, 3, script, mode="fast")
    chip = Chip(old, Board(ctl))
    host = Host(chip)
    runs = plan_update(old, new, 1)
    assert {a >> 8 for a, _ in runs} == {1}
    host.reload(1, runs, paged=True)
    chip.m.run(300000 - chip.m.now, stop_when_idle=False)
    assert host.pair_state(0)["driver"] == 0 and list(chip.m.imem[:256]) == list(old.words[:256])
    assert len(ctl.results) == 20 and all(all(r["acks"]) for r in ctl.results)


def test_what_an_update_refuses():
    from eschost.live import plan_update, with_understudy
    ee = assemble(EEPROM, base_dir=FW)
    with pytest.raises(ValueError, match="shared unit"):
        with_understudy(assemble(".entry 0, m\n.own 0, 0\nm: CAPT r0\n HALT\n"), 1)
    with pytest.raises(ValueError, match="share a page"):
        plan_update(understudy(ee), understudy(ee), 1)
    with pytest.raises(ValueError, match="not in a pair"):
        plan_update(ee, ee, 0)


def test_both_copies_are_certified_as_the_program_is():
    from escert import certify
    for name in ("i2c_eeprom.asm", "ws2812.asm", "spi_target.asm", "uart_tx.asm", "spi_tx.asm", "can_tx_lu.asm", "eth_tx.asm"):
        image = assemble_file(FW / name)
        alone, pair = certify(image), certify(understudy(image))
        assert [c.status for c in pair] == ["CHECKED"] * 2
        assert {c.min_lead for c in pair} == {alone[0].min_lead}


def test_an_older_chip_is_refused():
    from eschost.protocol import check_under, plan_write_cfg
    v = understudy(assemble_file(FW / "ws2812.asm"))
    with pytest.raises(OSError, match="needs 12"):
        check_under(v, {"version": 11})
    assert plan_write_cfg(0, 0, 0, 0, 0, 0, 0, 0, 0b0101, v.ctx_under_mask)[0][-1] == 0b100101


# the lead's CONFIG is invalid (all-zero words); the understudy runs another program, of stores
CONFIG_FAULT = (".entry 0, k\n.entry 1, u\n.own 0, 0\n.tape 0xE0, 0x300000F0\n.tape 0xF0, 0\n.tape 0xF1, 0\n"
                ".tape 0xF2, 0\nk: LDT r0, r3, 0xE0\n LINE r0\nw: JMP w\nu:\n"
                + "".join(f" STT r2, r3, {n}\n" for n in range(12)) + " HALT\n")


def test_a_store_at_the_edge_where_the_lead_is_stopped_is_written():
    """9.1: an STT of the context that drives after its commit edge is written. The host stops the lead at E_16, so
    from that edge on it is the understudy: its first three stores are muted, the fourth is not."""
    image = assemble(CONFIG_FAULT.replace(" LINE r0", " NOP"))
    image.ctx_under = [True, False]
    m = Machine(image)
    m.tape[:12] = [0xAAAA5555] * 12
    m.run(16, stop_when_idle=False)
    m.host_ctx_stop(1)
    m.run(64, stop_when_idle=False)
    assert not m.ff.valid and m.driver == [1, 0]
    assert [n for n in range(12) if m.tape[n] == 0] == list(range(3, 12))


def test_a_configuration_that_is_refused_ends_the_pair():
    """9.1, 6.6: the unit is the pair's, so a CONFIG it refuses faults both: at E_17, a tick after a context alone."""
    image = assemble(CONFIG_FAULT)
    image.ctx_under = [True, False]
    m = Machine(image)
    m.run(80, stop_when_idle=False)
    assert (m.ff.valid, m.ff.ctx, m.ff.cause, m.ff.subcode, m.ff.tick) == (True, 0, 3, 6, 17)
    assert m.live[:2] == [False, False] and [c.state for c in m.ctx[:2]] == [3, 3]


def test_a_pair_restarted_together_keeps_every_store():
    """9.1: a pair that restarts together after its understudy drove and halted is driven by its lead again, so no
    store is lost whichever context the host then stops, at whichever tick."""
    image = understudy(assemble(".entry 0, m\n.own 0, 0\nm: RDTIME r2\n" + "".join(f" STT r2, r3, {n}\n" for n in range(8))
                                + " HALT\n"))
    for who in (1, 2):
        for at in range(1, 50):
            m = Machine(image)
            m.run(12, stop_when_idle=False)
            m.host_ctx_stop(1)
            m.run(108, stop_when_idle=False)
            assert m.driver == [1, 0] and m.live[1]
            m.host_ctx_start(3)
            m.run(at + 4, stop_when_idle=False)
            m.host_ctx_stop(who)
            m.run(100, stop_when_idle=False)
            assert min(m.tape[:8]) >= 120, (who, at, m.tape[:8])


# A word on the tape counts the pulses on pin 0, and the next words log them; the understudy is another build, `late`
# instructions slower, so its load of the count comes after the lead's store
def counter(late: int) -> Image:
    def prog(name, nops):
        return (f"{name}: ADDT 0xFFFFFF\n{name}w: WAITP 1, 1\n" + " NOP\n" * nops
                + f" LDT r1, r3, 0\n ADDI r1, 1\n STT r1, r3, 0\n STT r1, r1, 0x40\n WAITP 1, 0\n JMP {name}w\n")
    image = assemble(".entry 0, k\n.entry 1, u\n.own 1, 0\n" + prog("k", 0) + prog("u", late))
    image.ctx_under = [True, False]
    return image


def pulses(t, o=0, oe=0):
    return int(t >= 100 and t % 400 < 100)                         # a pulse every 400 ticks


@pytest.mark.parametrize("late", [0, 1, 9, 30])
def test_a_swap_counts_every_pulse_once(late):
    """9.1 Swap: a read, an addition and a write back of one word are never split between the two contexts, however far
    apart they run and whenever the host asks."""
    image, done = counter(late), 0
    for at in range(300, 700, 7):
        m = Machine(image, board=pulses)
        m.run(at, stop_when_idle=False)
        m.host_ctx_swap(0, 2)                                       # 64 quiet ticks
        m.run(2000 - at, stop_when_idle=False)
        assert m.tape[0] == 4 and m.tape[0x41:0x46] == [1, 2, 3, 4, 0], (at, m.tape[0], m.tape[0x41:0x46])
        assert m.driver == [1, 0] and m.live[:2] == [True, True]
        done += 1
    assert done > 50


def test_stopping_the_driver_can_count_twice():
    """... which is what `Host.pair_switch`, a stop at any tick, does not promise."""
    counts = set()
    for at in range(400, 480, 2):
        m = Machine(counter(9), board=pulses)
        m.run(at, stop_when_idle=False)
        m.host_ctx_stop(1)
        m.run(2000 - at, stop_when_idle=False)
        counts.add(m.tape[0])
    assert counts == {4, 5}


def test_a_swap_waits_and_can_be_taken_back():
    """The window: 2^(n + 4) ticks, on that grid, in which neither context completes an instruction."""
    from eschost.protocol import parse_pair, swap_n
    assert [swap_n(q) for q in (1, 16, 17, 500, 524288)] == [0, 0, 1, 5, 15]
    with pytest.raises(ValueError):
        swap_n(524289)
    m = Machine(counter(0), board=pulses)
    m.run(300, stop_when_idle=False)
    m.host_ctx_swap(0, 5)                                           # 512 ticks: longer than the pulses are apart
    m.run(3000, stop_when_idle=False)
    assert parse_pair(m.dbg_read(0, 28), 0) == {"driver": 0, "live": [0, 1], "differ": False, "swapping": True}
    m.host_ctx_swap(0, 0, cancel=True)
    m.run(3000, stop_when_idle=False)
    assert parse_pair(m.dbg_read(0, 28), 0) == {"driver": 0, "live": [0, 1], "differ": False, "swapping": False}
    m.host_ctx_swap(0, 0)
    m.host_ctx_stop(2)                                              # the understudy ends at the same edge
    m.run(500, stop_when_idle=False)
    assert parse_pair(m.dbg_read(0, 28), 0) == {"driver": 0, "live": [0], "differ": False, "swapping": False}


def test_the_host_replaces_an_eeprom_and_no_write_is_lost():
    """The two new copies come in one after the other by `reload` and `pair_swap`, under writes without a pause;
    the lead drives at the end, both copies are live, and the tape holds every byte."""
    from eschost import Host
    from eschost.live import plan_update, with_understudy
    old = with_understudy(assemble(EEPROM, base_dir=FW), 1)
    new = with_understudy(assemble(EEPROM.replace(".equ LAT, 8", ".equ LAT, 9"), base_dir=FW), 1)
    script = [("write", 0x50, 0x10 + i, [i + 1]) for i in range(100)]
    ctl = I2cController(2, 3, script, mode="fast")
    chip = Chip(old, Board(ctl))
    host = Host(chip)
    for ctx in (1, 0):
        host.reload(ctx, plan_update(old, new, ctx), paged=True)
        chip.m.run(12000, stop_when_idle=False)
        host.pair_watch(0)
        chip.m.run(6000, stop_when_idle=False)
        s = host.pair_state(0)
        # LAT 9 answers a tick later than LAT 8: the two differ until both are new
        assert s == {"driver": 1 - ctx, "live": [0, 1], "differ": ctx == 1, "swapping": False}
        assert host.pair_swap(0, 32) == ctx
    chip.m.run(260000 - chip.m.now, stop_when_idle=False)
    assert len(ctl.results) == 100 and all(all(r["acks"]) for r in ctl.results)
    ref = Machine(assemble(EEPROM, base_dir=FW), board=Board(I2cController(2, 3, script, mode="fast")))
    ref.run(260000, stop_when_idle=False)
    assert chip.m.tape == ref.tape and sum(1 for w in ref.tape if w) >= 25


def lost_stores(source, driver, alone):
    """An EEPROM pair takes two bytes, its driver stopped at one of 28 ticks around each store, a run for each stop. How
    often the memory did not get both. `alone`: ticks into a slot at which the other copy had joined by itself."""
    image = assemble(source, base_dir=FW)

    def run(stop=None):
        m = Machine(understudy(image), board=Board(I2cController(2, 3, [("write", 0x50, 0x10, [1, 201])], mode="fast",
                                                                 start_at=600), record=False), record=False)
        m.driver[0] = driver
        if alone is not None:
            m.host_ctx_stop(2 >> driver)
            m.run(40 + alone, stop_when_idle=False)
            m.host_ctx_start(2 >> driver)
        stores = []
        while m.now < 3700:
            was = m.tape[0x10:0x12]
            if m.now == stop:
                m.host_ctx_stop(1 << driver)
            m.run(1, stop_when_idle=False)
            stores += [m.now] * (m.tape[0x10:0x12] != was)
        return stores, m.tape[0x10:0x12] == [1, 201]

    stores, whole = run()
    assert whole and len(stores) == 2
    return sum(not run(at + k)[1] for at in stores for k in range(-14, 14))


@pytest.mark.parametrize("driver", [0, 1])
@pytest.mark.parametrize("alone", [None, 2])
def test_a_stop_at_any_tick_costs_the_eeprom_no_store(driver, alone):
    """docs/32, "A store at the takeover". Both copies store each byte twice, further apart than the copies can be."""
    assert EEPROM.count("STT   r0, r3, 0") == 2
    assert not lost_stores(EEPROM, driver, alone)


def test_one_store_can_be_lost_at_a_takeover():
    """With the single store of version 4.0: never while the lead copy of a pair in step drives, and at one tick for each
    store while the understudy does (9.1)."""
    once = re.sub(r"    STT   r0, r3, 0  .*\n", "", EEPROM)
    assert once.count("STT   r0, r3, 0") == 1
    assert lost_stores(once, 0, None) == 0 and lost_stores(once, 1, None) > 0


def test_the_pages_update(tmp_path, monkeypatch):
    """The two code blocks of docs/32-UNDERSTUDY.md under "Using it", run as printed: `i2c_eeprom` replaced under a
    controller's writes. This chip model has no `load`, so the image is put into it instead."""
    import eschost
    page = (FW.parent / "docs" / "32-UNDERSTUDY.md").read_text(encoding="utf-8").split("\n## Using it\n")[1]
    load, update = re.findall(r"```python\n(.*?)```", page, re.S)[:2]
    (tmp_path / "mine").mkdir()
    first = "    MOVI  r3, 0 "                                      # one word more: every later one moves, the bus sees the same
    assert EEPROM.count(first) == 1
    (tmp_path / "mine" / "i2c_eeprom_v2.asm").write_text(EEPROM.replace(first, "    NOP\n" + first), encoding="utf-8")
    shutil.copytree(FW, tmp_path / "firmware")
    monkeypatch.chdir(tmp_path)
    # bursts of ten writes with a pause after each, as a real controller leaves; the swap waits for one
    bursts = [I2cController(2, 3, [("write", 0x50, 0x10 + 10 * b + i, [10 * b + i + 1]) for i in range(10)],
                            mode="fast", start_at=200 + 40000 * b) for b in range(10)]

    class Host(eschost.Host):
        def load(self, image):
            self.xfer.__init__(image, Board(*bursts))

        def start(self):
            pass

    monkeypatch.setattr(eschost, "Host", Host)
    chip = Chip(understudy(assemble(EEPROM, base_dir=FW)))
    names = {"xfer": chip, "follow": lambda: chip.m.run(6000, stop_when_idle=False)}
    exec(load, names)
    exec(update, names)
    assert names["idle"] == 1 and names["host"].pair_state(0)["driver"] == 1
    assert sum(b.done for b in bursts) in range(1, 9)               # with traffic before the swap and after it
    chip.m.run(410000 - chip.m.now, stop_when_idle=False)
    results = [r for b in bursts for r in b.results]
    assert all(b.errors() == [] for b in bursts) and len(results) == 100 and all(all(r["acks"]) for r in results)


def test_a_swap_that_finds_no_quiet_is_taken_back():
    from eschost import Host
    chip = Chip(understudy(assemble(".entry 0, m\n.own 0, 0\nm: STT r2, r3, 0\n JMP m\n")))
    with pytest.raises(OSError, match="never quiet"):
        Host(chip).pair_swap(0, 16, tries=5)
    assert chip.m.driver == [0, 0] and chip.m.swap == [None, None]


@pytest.mark.parametrize("pair", [0, 1])
def test_a_swap_of_two_that_should_do_the_same_is_sent_only_in_step(pair):
    """`driver` named: the read right before CTX_SWAP decides. Without it, two programs that differ swap as before."""
    from eschost import Host
    from eschost.live import with_understudy
    from eschost.protocol import CTX_SWAP, READ_DBG, NotInStep
    lead = 2 * pair
    src = f".entry {lead}, m\n.own 0, {lead}\nm: ADDT 100\n EMIT 1, 1, 1\nw: RXREADY\n JMP w\n"
    one, other = assemble(src), assemble(src.replace("100", "140"))
    frames = []

    def host(image, ticks=400):
        chip = Chip(image)
        chip.m.run(ticks, stop_when_idle=False)
        frames.clear()
        return chip, Host(lambda tx: frames.append(bytes(tx)) or chip(tx))
    asked = lambda: [f for f in frames if f[0] == CTX_SWAP]
    chip, h = host(understudy(one))
    with pytest.raises(NotInStep):
        h.pair_swap(pair, 16, driver=lead + 1)       # the other one drives
    assert not asked() and h.pair_swap(pair, 16, driver=lead) == lead + 1 and len(asked()) == 1
    chip, h = host(with_understudy(one, 1, other))
    with pytest.raises(NotInStep, match="'differ': True"):
        h.pair_swap(pair, 16, driver=lead)
    assert not asked() and frames[-1][0] == READ_DBG and chip.m.driver[pair] == 0
    assert h.pair_swap(pair, 16) == lead + 1 and len(asked()) == 1       # as asked for, without the check
    chip, h = host(understudy(one))
    chip.m.host_ctx_stop(2 << lead)
    chip.m.run(4, stop_when_idle=False)
    with pytest.raises(NotInStep):
        h.pair_swap(pair, 16, driver=lead)
    assert not asked()
    chip, h = host(understudy(one))
    h.ctx_swap(pair, 15)                             # one already waits
    with pytest.raises(NotInStep, match="'swapping': True"):
        h.pair_swap(pair, 16, driver=lead)
    assert len(asked()) == 1


def test_a_checked_swap_is_taken_back_and_its_result_read():
    """The check in front changes nothing behind it: no quiet moment, and a swap that was asked for and did not come."""
    from eschost import Host
    from eschost.protocol import CTX_SWAP
    busy = ".entry 0, m\n.own 0, 0\nm: STT r2, r3, 0\n JMP m\n"
    chip = Chip(understudy(assemble(busy)))
    with pytest.raises(OSError, match="never quiet"):
        Host(chip).pair_swap(0, 16, tries=5, driver=0)
    assert chip.m.driver == [0, 0] and chip.m.swap == [None, None]
    chip = Chip(understudy(assemble(busy)))
    lost = lambda tx: bytes(len(tx)) if tx[0] == CTX_SWAP else chip(tx)
    with pytest.raises(OSError, match="did not swap"):
        Host(lost).pair_swap(0, 16, tries=5, driver=0)
    assert chip.m.driver == [0, 0]


def test_a_loop_that_only_asks_for_work_is_quiet():
    """9.1 Swap: the window counts what acts outside the two contexts. A loop that polls its mailbox acts on nothing,
    so such a pair swaps at once."""
    from eschost import Host
    chip = Chip(understudy(assemble(".entry 0, m\n.own 0, 0\nm: RXREADY\n JZ m\n POP r0\n JMP m\n")))
    assert Host(chip).pair_swap(0, 16, tries=5) == 1 and chip.m.driver == [1, 0]


def test_two_builds_in_one_pair_are_certified_apart():
    """9.1: each copy is certified as its own program, and a word that the other build stores is no constant to it."""
    from escert import analyse
    src = (FW / "spi_tx.asm").read_text()
    a = understudy(assemble(src), 1)
    assert [analyse(a, k).status for k in (0, 1)] == ["CHECKED"] * 2
    block = min(a.tape_used)                                       # the first word of its configuration
    store = understudy(assemble(f".entry 0, m\n.own 0, 0\nm: MOVI r0, {block}\n STT r1, r0, 0\n HALT\n"), 1)
    a.words[256:512] = store.words[256:512]
    a.entry_pcs = [a.entry_pcs[0], store.entry_pcs[1], *a.entry_pcs[2:]]
    assert analyse(a, 0).status != "CHECKED"


def test_the_understudy_can_run_another_program():
    """9.1 with two programs: each context fetches its own, from its own entry, and the flag compares their pins."""
    from escert import analyse
    from eschost.live import with_understudy
    a = assemble(".entry 0, m\n.own 0, 0\n.tape 3, 7\nm: ADDT 100\n EMIT 1, 1, 1\n ADDT 40\n EMIT 1, 0, 1\n WAITT\n HALT\n")
    late = "    NOP\n.entry 0, m\n.own 0, 0\n.tape 4, 9\nm: ADDT 60\n ADDT 40\n EMIT 1, 1, 1\n ADDT {}\n EMIT 1, 0, 1\n WAITT\n HALT\n"
    for gap, differ in ((40, False), (41, True)):
        b = assemble(late.format(gap))
        im = with_understudy(a, 1, b)
        assert im.entry_pcs[:2] == [a.entry_pcs[0], b.entry_pcs[0]] and im.entry_pcs[0] != im.entry_pcs[1]
        assert (im.words[:256], im.words[256:512]) == (a.words, b.words)
        assert im.tape[3:5] == [7, 9] and im.tape_used == [3, 4]
        assert [analyse(im, k).status for k in (0, 1)] == ["CHECKED"] * 2
        m = Machine(im)
        m.run(400, stop_when_idle=False)
        assert m.differ[0] is differ and not m.ff.valid


@pytest.mark.parametrize("src, why", [
    (".entry 1, m\n.own 0, 1\nm: HALT\n", "context 0 alone"),
    (".entry 0, m\n.own 1, 0\nm: HALT\n", "pin_owned"),
    (".entry 0, m\n.own 0, 0\n.od 0\nm: HALT\n", "pin_od"),
    (".entry 0, m\n.own 0, 0\n.tape 3, 8\nm: HALT\n", "tape word 3"),
    (".entry 0, m\n.own 0, 0\nm: GETC r0\n HALT\n", "GETC"),
])
def test_two_programs_that_cannot_be_a_pair_are_refused(src, why):
    from eschost.live import with_understudy
    a = assemble(".entry 0, m\n.own 0, 0\n.tape 3, 7\nm: HALT\n")
    with pytest.raises(ValueError, match=why):
        with_understudy(a, 1, assemble(src))
    with pytest.raises(ValueError, match="page of its own"):
        understudy(a, None, a)


@pytest.mark.parametrize("wrap", [False, True])
def test_every_tick_of_a_transfer_can_be_the_drivers_last(wrap):
    """scripts/takeovers.py on `spi_tx`. The lead copy can stop at any tick. A stop of the understudy costs a store at the
    store's own tick and nothing else (9.1). Without an understudy the peer sees nearly every stop while bits go out."""
    sys.path.insert(0, str(REPO / "scripts"))
    import takeovers as T
    first, last = (1200, 1800) if wrap else (0, 3000)
    lead, under = (T.sweep(("spi_tx", d, first, last, True, wrap)) for d in (0, 1))
    assert lead["stops"] == under["stops"] == last - first and not lead["bad"]
    assert under["bad"] == under["a_store"] > 0
    assert T.sweep(("spi_tx", 0, 1200, 1600, False, wrap))["bad"] > 300


def test_the_stops_on_record_lose_a_store_each():
    """scripts/takeovers/seen.json, which docs/32 counts: each of its stops loses one store, and three programs' are as it says."""
    sys.path.insert(0, str(REPO / "scripts"))
    import takeovers as T
    seen = json.loads(T.SEEN.read_text(encoding="utf-8"))
    ends = [s[5] for x in seen["sweep"].values() for s in x["stops"]]
    assert [ends.count(e) for e in T.ENDS] == [708, 124, 1513] and len(seen["sweep"]) == 38
    assert all(s[1] == "store" for rows in seen.values() for x in rows.values() for s in x["stops"])
    assert not T.again(T.SEEN, ["spi_tx", "can_tx_lu", "servo"], False, 2, None)


def test_a_first_difference_that_is_not_a_missed_store_is_told_apart():
    """Something else goes wrong at the takeover: in the copy that is left, on a pin, or in another word of the tape."""
    sys.path.insert(0, str(REPO / "scripts"))
    import takeovers as T
    job = ("spi_tx", 1, 1200, 1300, True, False)

    def register(c):
        c.ctx[0].r[5] ^= 1

    def enable(c):
        c.oe ^= 1

    def another_word(c):
        c.tape[200] ^= 1
    for change, says in ((register, "ctx.r"), (enable, "pins or host"), (another_word, "tape")):
        r = T.sweep(job, change=change)
        assert r["bad"] == r["stops"] == 100 and r["a_store"] == 0, change
        assert all(says in str(w) for w in r["bad_at"]), (change, r["bad_at"][:3])
    assert T.sweep(job)["bad"] == T.sweep(job)["a_store"]
