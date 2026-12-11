"""The measured controller against the paired I²C target from the FPGA bench."""

from itertools import pairwise

import pytest
from escasm import AsmError, assemble
from esciss import Machine
from escprobe import controller, emulate

BENCH = controller.FIRMWARE.parent / "fpga/tangprimer25k/results/2026-12-05-probe"
CONSOLE = BENCH / "probe-ssd1306-20261205-223214.log"
WINDOW = emulate.window_from_console(CONSOLE)


def test_derive_from_the_recorded_measurement():
    assert controller.timing(WINDOW) == {
        "CLK_KHZ": 50000, "I2C_KHZ": 0, "T_LOW_M": 20,
        "T_HI_M": 13, "T_DAT_M": 12, "T_PER_M": 0,
    }
    _, certs = controller.checked_image(controller.source(WINDOW))
    assert [c.ctx for c in certs] == [0]
    assert controller.timing(dict(WINDOW, high=22), fast_mode=False)["T_HI_M"] == 24


@pytest.mark.parametrize(("param", "valid", "invalid", "message"), [
    ("T_LOW_M", 20, 19, "at least 20 low ticks"),
    ("T_DAT_M", 12, 11, "at least 12 ticks for SDA"),
    ("T_HI_M", 13, 12, "at least 13 ticks"),
    ("T_PER_M", 40, 41, "does not meet the requested period"),
])
def test_measured_guards(param, valid, invalid, message):
    source = controller.source(WINDOW)
    token = f".equ i2c_ctrl.{param}, "
    source = "".join(line for line in source.splitlines(keepends=True) if not line.startswith(token))
    controller.checked_image(f"{token}{valid}\n" + source)
    with pytest.raises(AsmError, match=message):
        assemble(f"{token}{invalid}\n" + source, base_dir=controller.FIRMWARE)


def run_limit(delay, release, rise_advance=0, command=controller.LIMIT_COMMAND, start=200):
    asm = controller.limit_source(WINDOW, delay, release, rise_advance)
    image, certs = controller.checked_image(asm)
    trace = []

    def wires(tick, out, oe):
        driven_low = oe & ~out & 0xFF
        wire_low = driven_low
        for pair in (0x44, 0x88):
            if driven_low & pair:
                wire_low |= pair
        bus = 0xFF ^ wire_low
        trace.append((tick, bus, driven_low))
        return bus

    machine = Machine(image, board=wires, record=False)
    machine.run(start, stop_when_idle=False)
    machine.host_rx_push(0, command)
    reply, target = None, []
    for _ in range(90):
        machine.run(1000, stop_when_idle=False)
        word = machine.host_tx_pop(0)
        if word is not None:
            reply = word
        word = machine.host_tx_pop(1)
        if word is not None:
            target.append(word)
        if reply is not None or machine.ctx[0].irq_pending:
            break
    machine.run(200, stop_when_idle=False)
    assert not machine.ff.valid
    assert all(c.min_lead <= machine.ctx[c.ctx].min_lead < 0xFFFF for c in certs)
    return machine, reply, target, trace


def delays(trace):
    """Look at both resolved pin edges and the target's own drive enables."""
    fall, start, target_edge = 0, None, None
    lags, holds, setups = [], [], []
    for (_, previous_bus, previous_low), (tick, bus, low) in pairwise(trace):
        if previous_bus & 4 and not bus & 4:
            fall = tick
        if (previous_low ^ low) & 128 and fall:
            lags.append(tick - fall)
            if low & 64:
                target_edge = tick
        if previous_low & 64 and not low & 64 and target_edge is not None:
            setups.append(tick - target_edge)
            target_edge = None
        if low & 0x44 == 0x40:
            if start is None:
                start = tick
        elif start is not None:
            holds.append(tick - start)
            start = None
    return lags, holds, setups


@pytest.mark.parametrize("start", [200, 202])
def test_ack_and_read_data_at_the_unstretched_limit(start):
    machine, reply, target, trace = run_limit(36, 0, start=start)
    assert (reply, target, machine.ctx[0].irq_code) == (0xA5, [0x405A, 1], 0)
    lags, holds, _ = delays(trace)
    assert len(lags) == 14 and 43 <= max(lags) <= 45 and not holds


@pytest.mark.parametrize(("delay", "release", "minimum_max"), [
    (*controller.LIMIT_CASES["stretch"][:2], 4980),
    (5043, 5065, 4994),
])
def test_data_setup_when_stretching_close_to_timeout(delay, release, minimum_max):
    machine, reply, target, trace = run_limit(delay, release)
    assert (reply, target, machine.ctx[0].irq_code) == (0xA5, [0x405A, 1], 0)
    _, holds, setups = delays(trace)
    assert len(holds) == 12 and minimum_max <= max(holds) < 5000
    assert len(setups) == 10 and min(setups) == 22


def test_stretch_past_timeout_releases_the_controller_pins():
    machine, reply, target, trace = run_limit(*controller.LIMIT_CASES["timeout"])
    assert (reply, target, machine.ctx[0].irq_code) == (None, [], 0xEE)
    assert machine.ctx[0].irq_pending
    assert trace[-1][2] & 0x0C == 0


def test_limit_target_refuses_another_address():
    _, reply, target, trace = run_limit(*controller.LIMIT_CASES["late-data"], command=0x43405A03)
    assert reply == 0xFFF and target == [] and not any(low & 0xC0 for _, _, low in trace)
