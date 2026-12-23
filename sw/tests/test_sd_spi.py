"""SD card host in SPI mode (firmware/sd_spi.asm) against the card model of
escmodels/sdcard.py: the start-up sequence with the CRC7 the chip computes for every
command, the OCR, blocks read into the tape with the chip's CRC-16 check, and the failures
it reports. At 25 MHz (escert proves the program from 14 MHz up at 400 kHz SCK)."""

from __future__ import annotations

from pathlib import Path

import pytest

from escasm import AsmError, assemble
from escmodels import Board, HostScript
from escmodels.sdcard import OCR_READY, SdCardSpi, block_bytes
from esciss import Machine

FW = Path(__file__).resolve().parents[2] / "firmware"
KHZ = 25000


def run(blocks=(), ticks=None, extra="", *, khz=KHZ, source=None, record=False,
        first_request=1_000_000, **card):
    if source is None:
        im = assemble(f'.equ sd_spi.CLK_KHZ, {khz}\n{extra}.include "sd_spi.asm"\n', base_dir=FW)
    else:
        im = assemble(f".equ CLK_KHZ, {khz}\n" + source)
    sd = SdCardSpi(4, 5, 6, 7, tick_ns=1e6 / khz, **card)
    pushes = [(first_request + k * 700_000, 0, a) for k, a in enumerate(blocks)]
    host = HostScript(pushes, drain=[0], poll=2500)
    board = Board(sd, host, record=record)
    m = Machine(im, board=board, record=False)
    host.machine = m
    m.run(ticks or first_request + 700_000 * max(1, len(blocks)), stop_when_idle=False)
    return m, sd, host, board


def tape_block(m):
    return b"".join(m.tape[0x40 + k].to_bytes(4, "little") for k in range(128))


def test_start_up_and_two_blocks():
    m, sd, host, board = run(blocks=[0x1234, 7])
    assert not sd.violations, sd.violations
    assert [i for i, _ in sd.commands] == [0, 8, 59] + [55, 41] * 4 + [58, 17, 17]
    assert sd.commands[1:3] == [(8, 0x1AA), (59, 1)]
    assert sd.commands[4] == (41, 0x40000000) and sd.crc_on
    r = host.received[0]
    assert r[0] == 4 << 16 and r[1] == OCR_READY        # good, after 4 ACMD41s; the OCR
    assert r[2:] == [0, 0], r                            # both blocks good
    assert tape_block(m) == block_bytes(7)               # the last block in the tape
    assert not board.errors() and not m.ff.valid


def test_crc16_error_is_reported():
    m, sd, host, board = run(blocks=[3], bad_crc=True)
    r = host.received[0]
    assert r[2] & 0xFF == 7, [hex(x) for x in r]


def test_card_that_stays_idle():
    """The card never leaves the idle state within TRIES attempts: code 3, then a halt."""
    m, sd, host, board = run(extra=".equ sd_spi.TRIES, 5\n", busy=100, ticks=800_000)
    r = host.received[0]
    assert r == [0x01 << 8 | 3], [hex(x) for x in r]
    assert sd.acmd41s == 5


def test_a_clock_above_400_khz_before_the_card_is_ready_is_reported():
    """The same start-up with SCK at 600 kHz: the card model reports it (the host must stay at
    or below 400 kHz until ACMD41 says the card is ready, SD Physical Layer 4.3 and 4.4)."""
    with pytest.raises(AsmError, match="exceeds 400 kHz"):
        assemble('.equ sd_spi.SCK_KHZ, 600\n.include "sd_spi.asm"\n', base_dir=FW)
    source = (FW / "sd_spi.asm").read_text(encoding="utf-8").replace(
        ".assert CLK_KHZ <= 800 * H", ".assert CLK_KHZ <= 1200 * H").replace(
        ".default SCK_KHZ, 400", ".default SCK_KHZ, 600")
    m, sd, host, board = run(source=source, busy=0, ticks=100_000, record=False)
    assert any("SCK period" in v for v in sd.violations), sd.violations


@pytest.mark.parametrize("fill, ok", [(0, True), (8, True), (9, False)])
def test_r1_after_up_to_eight_idle_bytes(fill, ok):
    m, sd, host, _ = run(ncr=fill, busy=0, ticks=150_000, record=False)
    assert not m.ff.valid and not sd.violations
    assert host.received[0] == ([1 << 16, OCR_READY] if ok else [0xFF01])


def test_one_block_can_arrive_after_the_old_2000_byte_timeout():
    m, sd, host, _ = run(blocks=[17], khz=14000, first_request=80_000, ticks=1_850_000,
                         nac=3000, busy=0, record=False)
    assert not m.ff.valid and not sd.violations
    assert host.received[0] == [1 << 16, OCR_READY, 0]
    assert tape_block(m) == block_bytes(17)


@pytest.mark.parametrize("khz", [14000, 25000, 50000])
def test_timeout_defaults_cover_the_specification_with_no_card_delay(khz):
    im = assemble(f'.equ sd_spi.CLK_KHZ, {khz}\n.include "sd_spi.asm"\n', base_dir=FW)
    h, tries, read_polls = (im.symbols[f"sd_spi.{key}"] for key in ("H", "TRIES", "READ_POLLS"))
    assert (tries - 1) * 18 * 16 * h > 1000 * khz
    assert read_polls * 16 * h > 100 * khz


def test_certificate_matches_telemetry():
    from escert import certify
    im = assemble(f'.equ sd_spi.CLK_KHZ, {KHZ}\n.include "sd_spi.asm"\n', base_dir=FW)
    certs = certify(im)
    assert [(c.status, c.min_lead) for c in certs] == [("CHECKED", 21)]
    with pytest.raises(Exception, match="18 ticks and up"):
        assemble('.equ sd_spi.CLK_KHZ, 12000\n.include "sd_spi.asm"\n', base_dir=FW)
    m, *_ = run(blocks=[1])
    assert m.ctx[0].min_lead >= certs[0].min_lead
