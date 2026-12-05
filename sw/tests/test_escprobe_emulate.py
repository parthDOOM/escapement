"""escprobe.emulate: the part the probe measured, as a chip program, measured again.

The window comes from the bench's own console (the SSD1306 at 50 MHz, kept in
fpga/tangprimer25k/results/2026-12-05-probe). The emulator built from it runs on a second
simulated chip on the probe's bus, and the probe run against it must find what it found on
the part: SCL high 10 ticks and data setup 2, both sharp, and SCL low and data hold at the
shortest the probe sends. The controls: a window moved by some ticks moves every answer by
as many, and with no rules the emulator refuses nothing, so the refusals come from the
monitor's rules and not from the way it reads the bus. The chip's own Fast-mode controller
(i2c_ctrl at 50 MHz) is served as by the part, and refused by a window it does not keep.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from escasm import assemble
from escert import certify
from escmodels import Board
from escmodels.board import Device
from esciss import Machine
from escprobe import emulate, i2c, search
from escprobe.sim import ChipDevice, SimProbe

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "fpga" / "tangprimer25k" / "results" / "2026-12-05-probe"
CONSOLE_50 = BENCH / "probe-ssd1306-20261205-223214.log"
CONSOLE_25 = BENCH / "probe-ssd1306-20261205-222411.log"
ADDR, WRONG, PINS = 0x3C, 0x55, 0x0C


@pytest.fixture(scope="module")
def window():
    return emulate.window_from_console(CONSOLE_50)


def test_the_window_is_read_from_the_bench(window):
    assert window == {"f_chip": 50_000_000, "source": CONSOLE_50.name,
                      "low": None, "high": 10, "setup": 2, "hold": None}
    w25 = emulate.window_from_console(CONSOLE_25)          # before f_chip was printed
    assert (w25["f_chip"], w25["low"], w25["high"], w25["setup"], w25["hold"]) == (25_000_000, None, 5, None, None)


def test_a_console_with_a_bad_result_is_refused(tmp_path):
    lines = CONSOLE_50.read_text(encoding="utf-8-sig").splitlines()
    for i, x in enumerate(lines):
        if x.startswith(emulate.OBS) and '"result"' in x:
            o = json.loads(x[len(emulate.OBS):])
            o["result"]["control_acks"] = [3]
            lines[i] = emulate.OBS + json.dumps(o)
            break
    bad = tmp_path / "console.log"
    bad.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match="no clean measurement"):
        emulate.window_from_console(bad)


def test_the_emulator_is_certified(window):
    certs = certify(emulate.image(window))
    assert [c.status for c in certs] == ["CHECKED"], [str(c) for c in certs]


def probed(window, mode):
    p = SimProbe(mode, ChipDevice(emulate.image(window), PINS))
    trial = search.AddressedTrial(p.ack, ADDR, WRONG)
    res = search.threshold(trial, 0, (1 << i2c.BITS) - 1, repeats=1)
    assert not p.errors() and not trial.control_acks, (p.errors(), trial.control_acks)
    th = res["threshold"]
    return (None if th is None else i2c.phase_ticks(mode, th)), (res["reason"] or "sharp")


@pytest.mark.parametrize("mode,want", [("low", (2, "accepts lo")), ("high", (10, "sharp")),
                                       ("setup", (2, "sharp")), ("hold", (1, "accepts lo"))])
def test_the_probe_finds_on_the_emulator_what_it_found_on_the_part(window, mode, want):
    assert probed(window, mode) == want


@pytest.mark.parametrize("mode,ticks", [("low", 7), ("high", 13), ("setup", 5), ("hold", 4)])
def test_a_moved_window_moves_the_answer(window, mode, ticks):
    assert probed(dict(window, **{mode: ticks}), mode) == (ticks, "sharp")


@pytest.mark.parametrize("mode,floor", [("high", 1), ("setup", 1)])
def test_without_rules_nothing_is_refused(window, mode, floor):
    assert probed(dict(window, high=None, setup=None), mode) == (floor, "accepts lo")


class Rec(Device):
    def __init__(self):
        self.h = []

    def step(self, t, bus):
        self.h.append(bus)
        return 0, 0


@pytest.mark.parametrize("mode,v", [(m, (1 << i2c.BITS) - 1) for m in i2c.MODES] + [("high", 29)])
def test_the_acknowledgement_follows_the_eighth_fall_within_fast_mode(window, mode, v):
    """tVD;ACK <= 0.9 us: 45 ticks at 50 MHz, with the phases long and with Fast mode's
    shortest high phase (0.6 us: v 29, 30 ticks), where the rise's record is read late."""
    rec = Rec()
    p = SimProbe(mode, ChipDevice(emulate.image(window), PINS), rec)
    n0 = len(rec.h)
    assert p.ack(ADDR, v)
    h = rec.h[n0:]
    scl = [(b >> 2) & 1 for b in h]
    sda = [(b >> 3) & 1 for b in h]
    st = next(i for i in range(1, len(h)) if scl[i] and scl[i - 1] and sda[i - 1] and not sda[i])
    falls = [i for i in range(st + 1, len(h)) if scl[i - 1] and not scl[i]]
    ack = next(i for i in range(falls[8] + 1, len(h)) if sda[i - 1] and not sda[i])
    assert ack - falls[8] <= 45, ack - falls[8]


CTRL = assemble('.equ i2c_ctrl.CLK_KHZ, 50000\n.include "i2c_ctrl.asm"\n', base_dir=ROOT / "firmware")


def ctrl_write(window, addr7):
    """i2c_ctrl writes the address, a register and a data byte: its ACK bits (0 = ACK)."""
    emu = ChipDevice(emulate.image(window), PINS)
    m = Machine(CTRL, board=Board(emu, record=False), record=False)
    m.run(200, stop_when_idle=False)
    m.host_rx_push(0, (addr7 << 24) | (0x40 << 16) | (0xA5 << 8) | 1)
    for _ in range(400):
        m.run(100, stop_when_idle=False)
        r = m.host_tx_pop(0)
        if r is not None:
            assert not emu.errors() and not m.ff.valid
            return (r >> 8) & 0xFF
    raise AssertionError("i2c_ctrl gave no result")


def test_the_firmware_controller_is_served_as_by_the_part(window):
    assert ctrl_write(window, ADDR) == 0b000             # address, register, data: all ACK
    assert ctrl_write(window, 0x3D) == 0b111             # another address: none
    assert ctrl_write(dict(window, high=60), ADDR) == 0b111   # i2c_ctrl's high is 58 ticks
    assert ctrl_write(dict(window, high=58), ADDR) == 0b000
