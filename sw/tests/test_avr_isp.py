"""AVR in-system programmer (firmware/avr_isp.asm) against an ATmega328P model in serial
programming mode (escmodels/avr.py), at 25 MHz with SCK at 125 kHz."""

from __future__ import annotations

from pathlib import Path

import pytest

from escasm import AsmError, assemble
from escmodels import Board, HostScript
from escmodels.avr import AvrIspTarget
from esciss import Machine

FW = Path(__file__).resolve().parents[2] / "firmware"
KHZ = 25000
MS = KHZ


def run(pushes, ms, record=True, *, khz=KHZ, **target):
    im = assemble(f'.equ avr_isp.CLK_KHZ, {khz}\n.include "avr_isp.asm"\n', base_dir=FW)
    avr = AvrIspTarget(4, 5, 6, 7, 1e6 / khz, **target)
    host = HostScript(pushes, drain=[0], poll=2500)
    board = Board(avr, host, record=record)
    m = Machine(im, board=board, record=record)
    host.machine = m
    m.run(ms * khz, stop_when_idle=False)
    return m, avr, host, board


PAGE = [(0x1234 + 0x0101 * k) & 0xFFFF for k in range(64)]


def test_enter_signature_and_fuses():
    m, avr, host, board = run([(100, 0, 1 << 28), (60 * MS, 0, 2 << 28), (60 * MS + 10, 0, 0x50000000)], 75)
    status, sig, fuse = host.received[0]
    assert status == 0 and sig == 0x1E950F and fuse & 0xFF == 0x62, [hex(x) for x in host.received[0]]
    assert avr.enables == 1 and not avr.violations, avr.violations
    assert not board.errors() and not m.ff.valid


def test_program_and_read_back_a_page():
    pushes = [(100, 0, 1 << 28), (60 * MS, 0, 3 << 28 | 0x0040)]
    # a word every 1 ms: each takes two instructions (0.5 ms at 125 kHz), and the mailbox
    # holds two words (a host checks for room before it pushes)
    pushes += [(60 * MS + MS * (k + 1), 0, w) for k, w in enumerate(PAGE)]
    pushes += [(140 * MS, 0, 4 << 28 | 64 << 16 | 0x0040)]
    m, avr, host, board = run(pushes, 190, record=False)
    r = host.received[0]
    assert r[:3] == [0, 0x1E950F, 0], [hex(x) for x in r[:3]]
    assert [avr.flash.get(0x40 + k) for k in range(64)] == PAGE
    assert r[3:] == PAGE, [hex(x) for x in r[3:8]]
    assert not avr.violations, avr.violations[:3]


def test_out_of_sync_target_gets_a_reset_pulse():
    """A target 3 bits out of step: no echo, a RESET pulse, then in sync (datasheet step 3)."""
    m, avr, host, board = run([(100, 0, 1 << 28)], 60, desync=3)
    assert host.received[0][:2] == [0, 0x1E950F]
    assert avr.enables == 1                    # the first attempt was not even a frame


def test_busy_target_is_reported():
    """Exercise the full 2000-poll budget at a low controller clock."""
    khz = 4501
    pushes = [(100, 0, 1 << 28), (60 * khz, 0, 3 << 28 | 0x0040)]
    pushes += [(60 * khz + khz * (k + 1), 0, w) for k, w in enumerate(PAGE)]
    m, avr, host, board = run(pushes, 800, record=False, khz=khz, busy_ms=10_000)
    assert host.received[0][2] == 2, host.received[0]
    assert not avr.violations and not m.ff.valid


def test_enter_again_drives_reset_low_before_clocking():
    khz = 4501
    pushes = [(100, 0, 1 << 28), (23 * khz, 0, 5 << 28), (23 * khz + 10, 0, 1 << 28)]
    m, avr, host, board = run(pushes, 46, khz=khz)
    assert host.received[0] == [0, 0x1E950F, 0, 0x1E950F]
    assert avr.enables == 2 and not avr.violations and not m.ff.valid
    levels = board.history
    assert not any(v & 0x80 and v & 0x10 and not old & 0x10 for old, v in zip(levels, levels[1:]))


def _target(tick_ns=1000, f_cpu_khz=1000):
    avr = AvrIspTarget(0, 1, 2, 3, tick_ns, f_cpu_khz=f_cpu_khz)
    avr.step(0, 8)
    avr.step(1, 0)
    return avr


def _transfer(avr, tick, text, phase=4):
    reply = 0
    for byte in bytes.fromhex(text):
        for bit in range(7, -1, -1):
            data = ((byte >> bit) & 1) << 1
            avr.step(tick - phase + 1, data)
            low, _ = avr.step(tick, data | 1)
            reply = (reply << 1) | int(not (low & 4))
            avr.step(tick + phase, data)
            tick += 2 * phase
    return reply.to_bytes(4, "big")


@pytest.mark.parametrize("start,accepted", [(19992, False), (20001, True)])
def test_program_enable_wait_is_measured_at_the_first_edge(start, accepted):
    avr = _target()
    reply = _transfer(avr, start, "ac530000")
    assert avr.enabled is accepted and (reply[2] == 0x53) is accepted


@pytest.mark.parametrize("phase,accepted", [(150, False), (188, True)])
def test_fast_target_needs_three_cycles_per_sck_phase(phase, accepted):
    avr = _target(tick_ns=1, f_cpu_khz=16000)
    _transfer(avr, 20_001_000, "ac530000", phase=phase)
    assert any("SCK phase" in v for v in avr.violations) == (not accepted)


def test_program_enable_requires_a_full_reset_pulse():
    avr = _target()
    avr.step(100, 8)
    avr.step(101, 0)
    reply = _transfer(avr, 20101, "ac530000")
    assert not avr.enabled and reply[2] != 0x53
    assert any("RESET high" in v for v in avr.violations)


def test_avr_judge_requires_sck_low_when_reset_is_asserted():
    avr = AvrIspTarget(0, 1, 2, 3, tick_ns=1000)
    avr.step(0, 8)
    avr.step(100, 1)
    assert avr.violations == ["t=100: SCK high when RESET fell"]


def test_mosi_setup_and_hold_are_checked_at_the_sck_rise():
    avr = _target(tick_ns=10)
    avr.step(2_000_100, 3)  # MOSI changes on the SCK rise.
    avr.step(2_000_101, 1)  # MOSI changes again only 10 ns afterwards.
    assert any("MOSI setup" in v for v in avr.violations)
    assert any("MOSI hold" in v for v in avr.violations)


def test_page_buffer_rejects_out_of_order_loads_and_loads_during_busy():
    avr = _target()
    _transfer(avr, 20010, "ac530000")
    _transfer(avr, 20500, "480000ff")
    assert not avr.buffer and any("low byte first" in v for v in avr.violations)
    _transfer(avr, 21000, "40000012")
    _transfer(avr, 21500, "48000034")
    _transfer(avr, 22000, "4c000000")
    _transfer(avr, 22500, "400000ab")
    assert avr.flash[0] == 0x3412 and not avr.buffer
    assert any("while busy" in v for v in avr.violations)


def test_firmware_clock_limit_tracks_the_target_clock():
    with pytest.raises(AsmError, match="two target cycles"):
        assemble('.equ avr_isp.SCK_KHZ, 250\n.include "avr_isp.asm"\n', base_dir=FW)
    assemble('.equ avr_isp.TARGET_KHZ, 16000\n.equ avr_isp.CLK_KHZ, 50000\n.equ avr_isp.SCK_KHZ, 1000\n'
             '.include "avr_isp.asm"\n', base_dir=FW)


def test_certificate_matches_telemetry():
    from escert import certify
    im = assemble(f'.equ avr_isp.CLK_KHZ, {KHZ}\n.include "avr_isp.asm"\n', base_dir=FW)
    certs = certify(im)
    assert [(c.status, c.min_lead) for c in certs] == [("CHECKED", 21)]
