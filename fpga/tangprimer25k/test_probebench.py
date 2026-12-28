"""probebench.py through the bare Pico on the simulated chip, with simulated targets on the
bus (escprobe.target.WindowTarget) in place of the PIO target and the SSD1306.

    PYTHONPATH=../../sw python -m pytest -q test_probebench.py

The ground truth must be found at the threshold set and moved by the difference; the
display's four windows must each be found; a target that answers any address must fail
the run; and the laptop's judge must agree with a good console and catch a changed one.
At a 50 MHz chip clock (20 ns a tick) the same settings must give twice the ticks, and a
console that misstates the clock must fail the judge. The chip probing its own emulator
must find every rule, and fail without the wire from uio[7] to SDA or at the wrong clock;
and the outside witness's judge must read the wire right on recordings made on the ISS,
its two controls failing. The measured controller's witness must read a synthetic register
transfer as drawn and refuse each control: a short SCL high or low, late or barely set-up
target data, a flipped bit, a wrong FPGA result and a transfer it cannot decode.
"""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "sw"))
sys.path.insert(0, str(HERE.parents[1] / "sw" / "tests"))
sys.path.insert(0, str(HERE.parents[1] / "sw" / "rp2350"))

import escprobe.search  # noqa: E402
sys.modules.setdefault("probesearch", escprobe.search)          # deployed under that name
import barepico  # noqa: E402
import probe_bundles  # noqa: E402
import probebench  # noqa: E402
from demoboard_mock import MockBoard, SimChip  # noqa: E402
from escprobe.target import WindowTarget  # noqa: E402
from escprobe.sim import Jumper  # noqa: E402
from test_barepico import GpioMachine  # noqa: E402


@pytest.fixture(scope="module")
def bundles(tmp_path_factory):
    d = tmp_path_factory.mktemp("probe")
    probe_bundles.main(d)
    return d


def bench(d, device, devices=(), f_chip=probebench.F_CHIP, **kw):
    chip = SimChip()
    chip.devices.extend(devices)
    board = MockBoard(chip, op_ns=1000)
    sys_hz = probebench.SYS_FOR[f_chip]
    io = barepico.open_io(machine=GpioMachine(board, sys_hz=sys_hz), time_mod=board.time_mod, sys_hz=sys_hz)
    tick_ns = 1_000_000_000 // f_chip
    lines = []

    class SimTarget:                     # probetarget.Target's interface, on the simulated bus
        def __init__(self, low_ns):
            self.t = WindowTarget(2, 3, probebench.ADDR["pio"], min_low=-(-low_ns // tick_ns))

        def start(self):
            chip.devices.append(self.t)

        def close(self):
            chip.devices.remove(self.t)
    res = probebench.run(device, d=str(d), io=io, out=lines.append, repeats=1, target=SimTarget, f_chip=f_chip, **kw)
    log = Path(d) / f"console-{device}.log"
    log.write_text("\n".join(lines) + "\n")
    return res, "\n".join(x for x in lines if not x.startswith(probebench.OBS)), log


def test_the_ground_truth_is_found_and_moves(bundles, capsys):
    res, log, console = bench(bundles, "pio")
    assert log.endswith("probe: PASS"), log
    assert [r["ticks"] for r in res] == [30, 15], log          # 1200 and 600 ns at 40 ns a tick
    assert "the thresholds differ by 15 ticks, set 15 ticks apart" in log
    assert probe_bundles.judge(console) == 0, capsys.readouterr().out


@pytest.mark.parametrize("device, address", [("ssd1306", 0x3C), ("eeprom", 0x50)])
def test_a_devices_windows_are_found(bundles, device, address):
    part = WindowTarget(2, 3, address, min_low=21, min_high=11, min_setup=4, min_hold=3)
    res, log, _ = bench(bundles, device, [part])
    assert log.endswith("probe: PASS"), log
    assert {r["mode"]: r["ticks"] for r in res} == {"low": 21, "high": 11, "setup": 4, "hold": 3}, log


def test_a_target_answering_any_address_fails_the_run(bundles):
    loose = WindowTarget(2, 3, 0x3C, min_low=21, any_address=True)
    res, log, _ = bench(bundles, "ssd1306", [loose], modes=("low",))
    assert "control address was acknowledged" in log and "probe: FAIL" in log, log


def test_no_display_on_the_bus_fails_both_judges(bundles, capsys):
    """Nothing answers at 0x3C: every search "rejects hi", no threshold is found, and that is
    no pass, on the Pico or on the laptop."""
    res, said, log = bench(bundles, "ssd1306")
    assert [r["ticks"] for r in res] == [None] * 4
    assert "probe: FAIL" in said and "low: no threshold" in said, said
    assert probe_bundles.judge(log) == 1
    assert "no threshold" in capsys.readouterr().out


def test_the_judge_catches_a_changed_trial(bundles, tmp_path, capsys):
    _, _, console = bench(bundles, "pio")
    lines = console.read_text().splitlines()
    res = [json.loads(x[len(probebench.OBS):])["result"] for x in lines
           if x.startswith(probebench.OBS) and '"result"' in x]
    th = res[0]["threshold_v"]
    for i, x in enumerate(lines):                # an accepted trial above the threshold, now refused
        if x.startswith(probebench.OBS) and '"result"' not in x:
            o = json.loads(x[len(probebench.OBS):])
            if o["addr"] == 0x0C and o["v"] >= th and o["ack"]:
                o["ack"] = False
                lines[i] = probebench.OBS + json.dumps(o)
                break
    bad = tmp_path / "console.log"
    bad.write_text("\n".join(lines) + "\n")
    assert probe_bundles.judge(bad) == 1
    assert "were not always accepted" in capsys.readouterr().out


def test_at_50_mhz_the_ticks_double_and_the_judge_reads_the_clock(bundles, tmp_path, capsys):
    res, log, console = bench(bundles, "pio", f_chip=50_000_000)
    assert log.endswith("probe: PASS"), log
    assert [r["ticks"] for r in res] == [60, 30] and [r["ns"] for r in res] == [1200, 600], log
    assert "the thresholds differ by 30 ticks, set 30 ticks apart" in log
    assert probe_bundles.judge(console) == 0, capsys.readouterr().out
    capsys.readouterr()
    bad = tmp_path / "console.log"              # the same trials, said to be at 25 MHz
    bad.write_text(console.read_text().replace('"f_chip": 50000000', '"f_chip": 25000000'))
    assert probe_bundles.judge(bad) == 1
    assert "30 ticks apart, set 15" in capsys.readouterr().out


def test_the_emulator_on_the_same_chip_is_found_as_the_part_was(bundles, capsys):
    """One chip probing its own emulator of the display (0x3D), through the wire from uio[7]
    to SDA: on the simulated bench no pad slows an edge, so every threshold is the rule."""
    res, log, console = bench(bundles, "emu", [Jumper(7, 3)], f_chip=50_000_000)
    assert log.endswith("probe: PASS"), log
    got = {(r["mode"], r["rule"]): (r["ticks"], r["reason"] or "sharp") for r in res}
    assert got == {("low", None): (2, "accepts lo"), ("hold", None): (1, "accepts lo"),
                   ("high", 10): (10, "sharp"), ("high", 20): (20, "sharp"),
                   ("setup", 2): (2, "sharp"), ("setup", 12): (12, "sharp")}, log
    assert "rules 10 and 20 -> thresholds 10 and 20, 10 apart, set 10; the bench adds 0" in log
    assert probe_bundles.judge(console) == 0, capsys.readouterr().out


def test_without_the_wire_the_emulator_run_fails(bundles):
    res, log, _ = bench(bundles, "emu", [], f_chip=50_000_000)
    assert "probe: FAIL" in log and "found no threshold" in log, log


def test_the_emulator_refuses_the_wrong_clock(bundles):
    res, log, _ = bench(bundles, "emu", [Jumper(7, 3)])
    assert "the window was measured at 50000000 Hz" in log and "probe: FAIL" in log, log


def iss_capture(rule, v):
    """One trial of the emulator run as the analyser would record it, made on the ISS: one
    sample a tick (50 MS/s at 50 MHz), SCL and SDA."""
    from escprobe import emulate
    from escprobe.sim import SimProbe
    from escmodels.board import Device

    class Rec(Device):
        def __init__(self):
            self.h = []

        def step(self, t, bus):
            self.h.append(bus)
            return 0, 0
    w = emulate.window_from_console(probe_bundles.EMU_CONSOLE)
    rec = Rec()
    p = SimProbe("high", Jumper(7, 3), rec, image=emulate.with_probe("high", dict(w, high=rule), 0x3D))
    n0 = len(rec.h)
    ack = p.ack(0x3D, v)
    h = rec.h[n0:]
    return {"SCL": [(b >> 2) & 1 for b in h], "SDA": [(b >> 3) & 1 for b in h]}, ack


def test_the_witness_reads_the_wire_and_its_controls_fail():
    import probewitness as pw
    cap, ack = iss_capture(10, 9)                # high 10 ticks: the threshold
    w = pw.judge(cap, 50_000_000)
    assert ack and (w["byte"], w["ack"]) == (0x7A, True), w
    assert w["highs"] == [200.0] * 8, w
    assert 1000 <= w["lag_ns"] <= 1200, w       # 54 ticks here: the rise's record read late (emulate.py)
    below, ack_b = iss_capture(10, 8)
    wb = pw.judge(below, 50_000_000)
    assert not ack_b and (wb["byte"], wb["ack"]) == (0x7A, False) and wb["highs"] == [180.0] * 8, wb
    assert pw.judge(pw.held_high(cap), 50_000_000)["ack"] is False
    assert pw.judge(pw.flipped_bit(cap), 50_000_000)["byte"] != 0x7A


def measured_capture(low=98, high=42, ctrl_lag=15, tgt_lag=25, flip=None):
    """A measured-I2C register transfer as the analyser records it, in samples (20 ns at
    50 MS/s): START, 84 40 5A with the target's ACKs, repeated START, 85 with its ACK, A5
    from the target, the controller's NACK, STOP. The controller changes SDA ctrl_lag
    samples after SCL falls; on the target's bits it releases SDA then and the target sets
    its level tgt_lag samples after the fall. flip=(byte, bit) inverts one data bit."""
    scl, sda = [1] * 50, [1] * 50

    def hold(n, s, d):
        scl.extend([s] * n)
        sda.extend([d] * n)

    def low_phase(v, target):
        d = sda[-1]
        for i in range(low):
            if i == ctrl_lag:
                d = 1 if target else v
            if target and i == tgt_lag:
                d = v
            scl.append(0)
            sda.append(d)

    def clock(v, target):
        low_phase(v, target)
        hold(high, 1, v)

    hold(30, 1, 0)                                         # START
    segments = (([0x84, 0x40, 0x5A], (False, True)), ([0x85, 0xA5], None))
    for n, (data, _) in enumerate(segments):
        for k, byte in enumerate(data):
            target_byte = n == 1 and k == 1
            if flip and flip[0] == (3 * n + k if n == 0 else 3 + k):
                byte ^= 1 << (7 - flip[1])
            for b in range(8):
                clock((byte >> (7 - b)) & 1, target_byte)
            clock(1 if target_byte else 0, not target_byte)   # ACK by the target, or the NACK
        if n == 0:
            low_phase(1, False)                            # repeated START: SDA up, SCL up,
            hold(high // 2, 1, 1)                          # then SDA falls while SCL is high
            hold(high // 2, 1, 0)
    low_phase(0, False)                                    # STOP: SDA low, SCL up, SDA up
    hold(high // 2, 1, 0)
    hold(50, 1, 1)
    return {"SCL": scl, "SDA": sda}


def test_the_measured_witness_judges_the_wire_and_its_controls_fail():
    import probewitness as pw
    rate, reply = 50_000_000, {"reply": 0xA5, "target": [0x405A, 1], "irq": 0, "fault": 0}
    wire = pw.measured_transfer(measured_capture(), rate)
    assert wire == {"bytes_and_ack_bits": [[0x84, 0], [0x40, 0], [0x5A, 0], [0x85, 0], [0xA5, 1]],
                    "min_phase_ns": {"high": 840, "low": 1960, "period": 2800},
                    "max_target_lag_ns": 500, "min_target_setup_ns": 1460, "sample_ns": 20.0}, wire
    for case in ("late-data", "stretch"):
        assert pw.measured_violations(case, wire, reply) == []
    # controls: each must be refused
    short = pw.measured_transfer(measured_capture(high=29), rate)          # 580 ns high
    assert "late-data: SCL high does not establish the 600 ns minimum" in pw.measured_violations("late-data", short, reply)
    edge = pw.measured_transfer(measured_capture(high=30), rate)           # read as exactly 600 ns:
    assert edge["min_phase_ns"]["high"] == 600                             # one sample short of proof
    assert "late-data: SCL high does not establish the 600 ns minimum" in pw.measured_violations("late-data", edge, reply)
    quick = pw.measured_transfer(measured_capture(low=64), rate)           # 1,280 ns low
    assert any("SCL low" in v for v in pw.measured_violations("late-data", quick, reply))
    late = pw.measured_transfer(measured_capture(tgt_lag=45), rate)        # 900 ns, one sample short of proof
    assert late["max_target_lag_ns"] == 900
    assert "late-data: target lag does not establish the 900 ns maximum" in pw.measured_violations("late-data", late, reply)
    assert pw.measured_violations("stretch", late, reply) == []           # a stretch's lag is not judged
    setup = pw.measured_transfer(measured_capture(tgt_lag=93), rate)       # data 100 ns before the rise
    assert any("setup" in v for v in pw.measured_violations("stretch", setup, reply))
    flipped = pw.measured_transfer(measured_capture(flip=(4, 3)), rate)    # a bit of A5 on the wire
    assert "late-data: unexpected bytes or ACK bits on the wire" in pw.measured_violations("late-data", flipped, reply)
    assert pw.measured_violations("late-data", wire, dict(reply, reply=0x5A)) == ["late-data: unexpected FPGA result"]
    with pytest.raises(ValueError):                                        # no repeated START
        cap = measured_capture()
        pw.measured_transfer({"SCL": cap["SCL"], "SDA": [1] * len(cap["SDA"])}, rate)
