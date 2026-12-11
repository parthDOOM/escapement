"""SPI NOR flash programmer (firmware/spi_flash.asm) against a W25Q80DV model written from
its datasheet (escmodels/spiflash.py), at 25 MHz with SCK at 500 kHz. The model's tPP and
tSE are shortened (0.3 ms, 3 ms) to keep the runs short; the firmware polls BUSY either way."""

from __future__ import annotations

from pathlib import Path

import pytest

from escasm import assemble
from escmodels import Board, HostScript
from escmodels.spi import SpiController
from escmodels.spiflash import SIZE, SpiFlashW25
from esciss import Machine

FW = Path(__file__).resolve().parents[2] / "firmware"
KHZ = 25000
MS = KHZ


def run(pushes, ms, equ="", flash_cls=SpiFlashW25, mem=None, **flash):
    im = assemble(f'.equ spi_flash.CLK_KHZ, {KHZ}\n{equ}.include "spi_flash.asm"\n', base_dir=FW)
    fl = flash_cls(4, 5, 6, 7, 1e6 / KHZ, **{"t_pp_ms": 0.3, "t_se_ms": 3.0, **flash})
    fl.mem.update(mem or {})
    host = HostScript(pushes, drain=[0], poll=2500)
    board = Board(fl, host)
    m = Machine(im, board=board)
    host.machine = m
    m.run(int(ms * MS), stop_when_idle=False)
    return m, fl, host, board


def test_jedec_id_and_status():
    m, fl, host, board = run([(100, 0, 1 << 28), (2000, 0, 5 << 28)], 1)
    assert host.received[0] == [0xEF4014, 0]
    assert not fl.violations and not board.errors() and not m.ff.valid


DATA = [(0x01020304 * (k + 1)) & 0xFFFFFFFF for k in range(16)]


def test_erase_program_and_read_back():
    """Sector Erase over old data (0x5A from 0x1000 to 0x1FFF, and 0x2000 beyond the
    sector), Page Program of 64 bytes, Read Data of them: the flash holds them in address
    order, they come back, and only the sector was erased."""
    pushes = [(100, 0, 4 << 28 | 0x001000)]
    t = 5 * MS
    pushes += [(t, 0, 3 << 28 | 0x001010), (t + 10, 0, 16)]
    pushes += [(t + 1000 + 5000 * k, 0, w) for k, w in enumerate(DATA)]      # 200 us apart
    t = 10 * MS
    pushes += [(t, 0, 2 << 28 | 0x001010), (t + 10, 0, 16)]
    old = {a: 0x5A for a in range(0x1000, 0x2001)}
    m, fl, host, board = run(pushes, 13, mem=old)
    assert host.received[0][:2] == [0, 0], host.received[0][:2]
    got = bytes(fl.read(0x1010 + k) for k in range(64))
    assert got == b"".join(w.to_bytes(4, "big") for w in DATA)
    assert all(fl.read(a) == 0xFF for a in range(0x1000, 0x1010))          # erased, not programmed
    assert all(fl.read(a) == 0xFF for a in range(0x1050, 0x2000)) and fl.read(0x2000) == 0x5A
    assert host.received[0][2:] == DATA
    assert [c for c, _ in fl.instructions if c != 0x05] == [0x06, 0x20, 0x06, 0x02, 0x03]
    assert (0x20, 32) in fl.instructions and (0x02, 32 + 64 * 8) in fl.instructions
    assert not fl.violations, fl.violations
    assert not board.errors() and not m.ff.valid


class _Protected(SpiFlashW25):
    """A flash whose Write Enable does nothing (as with /WP and SRP set, say)."""

    def _end(self, t):
        if self._code == 0x06:
            return
        super()._end(t)


def test_write_enable_refused():
    """WEL stays 0: status 1, no Page Program sent, the data words taken; the next command
    runs."""
    pushes = [(100, 0, 3 << 28 | 0x000100), (110, 0, 2)]
    pushes += [(3000, 0, 0x11111111), (8000, 0, 0x22222222), (13000, 0, 1 << 28)]
    m, fl, host, board = run(pushes, 1, flash_cls=_Protected)
    assert host.received[0] == [1, 0xEF4014]
    assert 0x02 not in [c for c, _ in fl.instructions]


def test_busy_too_long_is_reported():
    pushes = [(100, 0, 3 << 28 | 0x000200), (110, 0, 1), (3000, 0, 0xCAFEF00D)]
    m, fl, host, board = run(pushes, 3, equ=".equ spi_flash.POLLS, 20\n", t_pp_ms=50)
    assert host.received[0] == [2]


def test_next_program_is_refused_while_timed_out_program_is_still_busy():
    pushes = [(100, 0, 0x30000100), (110, 0, 1), (120, 0, 0x12345678),
              (33750, 0, 0x30000200), (33760, 0, 1), (33770, 0, 0xA5C33C5A),
              (90000, 0, 0x10000000)]
    m, fl, host, board = run(pushes, 4.4, equ=".equ spi_flash.POLLS, 12\n", t_pp_ms=2)
    assert host.received[0] == [2, 2, 0xEF4014]
    assert [c for c, _ in fl.instructions if c != 0x05] == [0x06, 0x02, 0x9F]
    assert fl.read(0x100) == 0x12 and fl.read(0x200) == 0xFF
    assert not fl.violations and not board.errors() and not m.ff.valid


def flash_bus(frames, *, tick_ns=10, half=2, busy_until=None, mem=None, mode=0):
    fl = SpiFlashW25(0, 1, 2, 3, tick_ns, mode=mode)
    fl.mem.update(mem or {})
    if busy_until is not None:
        fl.wel = True
        fl.busy_until = fl._wel_off = busy_until
    master = SpiController(0, 1, 2, 3, [(f, None) for f in frames], mode=mode,
                           t_high=half, t_low=half, t_css=6, t_csh=6, t_idle=60,
                           t_su=0, t_ho=0)
    board = Board(fl, master, record=False)
    for tick in range(240 + sum(16 * len(f) * 20 + 70 for f in frames)):
        board(tick, 0, 0)
        if master.done:
            break
    assert master.done and not master.violations
    return fl, master.rx


@pytest.mark.parametrize("opcode", [0x03, 0x05])
def test_read_opcode_uses_its_own_clock_limit(opcode):
    # Clock the opcode at 62.5 MHz and the rest at 31.25 MHz. The 03h limit applies
    # even to edges before the model has decoded the opcode.
    fl, _ = flash_bus([bytes([opcode]) + bytes(6)], tick_ns=1,
                      half=lambda bit: 8 if bit < 8 else 16)
    if opcode == 0x03:
        assert any("SCK_period" in v for v in fl.violations)
    else:
        assert not fl.violations


def test_continuous_status_updates_and_an_opcode_received_busy_stays_ignored():
    fl, rx = flash_bus([b"\x05\x00\x00\x00"], busy_until=156)
    assert rx[0][1:] == [3, 0, 0] and not fl.violations
    fl, _ = flash_bus([b"\x06"], busy_until=137)
    assert not fl.wel and any("06h while BUSY" in v for v in fl.violations)


def test_read_stream_wraps_past_the_array_end_and_continues():
    want = [i % 251 for i in range(515)]
    start = SIZE - 2
    mem = {(start + i) % SIZE: value for i, value in enumerate(want)}
    fl, rx = flash_bus([b"\x03" + start.to_bytes(3, "big") + bytes(len(want))], mem=mem, mode=3)
    assert not fl.violations
    assert rx[0][4:] == want


def test_extra_program_bytes_replace_page_buffer_entries():
    data = b"\x00" + b"\xFF" * 255 + b"\xA5"
    fl, _ = flash_bus([b"\x06", b"\x02\x00\x00\x00" + data], mem={0: 0xF0})
    assert not fl.violations
    assert fl.read(0) == 0xA0 and fl.read(1) == 0xFF


@pytest.mark.parametrize(("frames", "message"), [
    ([b"\x02\x00\x00\x00\xA5"], "Page Program with WEL 0"),
    ([b"\x06", b"\x02\x00\x00\x00"], "Page Program ended after 32 bits"),
    ([b"\x20\x00\x00\x00"], "Sector Erase with WEL 0"),
    ([b"\x06", b"\x20\x00\x00"], "Sector Erase ended after 24 bits"),
])
def test_flash_refuses_protected_and_truncated_instructions(frames, message):
    flash, _ = flash_bus(frames, mem={0: 0xAA})
    assert flash.mem == {0: 0xAA}
    assert len(flash.violations) == 1 and message in flash.violations[0]


def test_cross_part_flash_replay_still_checks_deselect_spacing():
    flash = SpiFlashW25(0, 1, 2, 3, tick_ns=10, check_timing=False)
    for tick, cs in [(0, 8), (10, 0), (20, 8), (25, 0), (35, 8), (39, 0)]:
        flash.step(tick, cs)
    assert flash.violations == ["t=39: /CS high 40 ns (tSHSL 50)"]


def test_certificate_matches_telemetry():
    from escert import certify
    im = assemble(f'.equ spi_flash.CLK_KHZ, {KHZ}\n.include "spi_flash.asm"\n', base_dir=FW)
    assert [(c.status, c.min_lead) for c in certify(im)] == [("CHECKED", 28)]
