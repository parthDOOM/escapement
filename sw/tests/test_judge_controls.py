"""Negative controls for bus models, driven through their digital pins."""

import pytest

from escmodels.board import Board, Device, SplitBoard
from escmodels.can import CanBus, encode_frame
from escmodels.cec import CecDevice
from escmodels.dali import DaliController
from escmodels.dshot import DshotEsc
from escmodels.i2c_ctrl import I2cController, STRETCH_LIMIT
from escmodels.jtag import JtagTap
from escmodels.lin import LinReceiver, checksum, pid
from escmodels.max7219 import Max7219Chain
from escmodels.mbus import MbusMaster
from escmodels.modbus import ModbusClient, adu
from escmodels.morse import MorseListener
from escmodels.nrf24 import Nrf24Ptx
from escmodels.onewire import OneWireDevice, OneWireMaster
from escmodels.pwm_audio import PwmAudioReceiver, schedule
from escmodels.qi import QiTransmitter
from escmodels.sent import SentReceiver, sent_crc
from escmodels.spdif import SpdifRx, encode_frames
from escmodels.spi import SpiController, SpiTarget
from escmodels.stepper import StepDirDriver, ramp_errors
from escmodels.swd import SwdTarget
from escmodels.wiegand import WiegandReceiver
from escmodels.ws2801 import Ws2801Chain
from escmodels.ws2812 import Ws2812Decoder


class ClockedPins:
    """Clock, data, active-low chip select or LOAD, and an optional CE."""

    def __init__(self, model):
        self.model = model
        self.t = 0
        self.levels = 0b01000
        model.step(0, self.levels)

    def change(self, mask, level, after):
        self.t += after
        self.levels = (self.levels & ~mask) | (mask if level else 0)
        self.model.step(self.t, self.levels)

    def shift(self, value, count, *, high=5, setup=4, low=1):
        for bit in range(count - 1, -1, -1):
            self.change(2, (value >> bit) & 1, low)
            self.change(1, 1, setup)
            self.change(1, 0, high)

    def transaction(self, data, *, idle=5, tail_bits=0):
        self.change(8, 0, idle)
        for byte in data:
            self.shift(byte, 8)
        self.shift(0, tail_bits)
        self.change(8, 1, 5)


@pytest.mark.parametrize(("fault", "message"), [
    ("select-short", "Tcwh 50"),
    ("clock-partial-byte", "CSN rose after 1 bits"),
    ("empty-payload", "W_TX_PAYLOAD of 0 bytes"),
    ("oversized-payload", "W_TX_PAYLOAD of 33 bytes"),
    ("fifo-full", "into a full TX FIFO"),
    ("unsupported-opcode", "command 61h not modelled"),
])
def test_nrf24_rejects_bad_spi_commands(fault, message):
    radio = Nrf24Ptx(0, 1, 2, 3, 4, 5, 10)
    pins = ClockedPins(radio)
    pins.transaction([0xFF])
    assert not radio.violations
    if fault == "select-short":
        pins.transaction([0xFF], idle=4)
    elif fault == "clock-partial-byte":
        pins.transaction([0xFF], tail_bits=1)
    elif fault == "empty-payload":
        pins.transaction([0xA0])
    elif fault == "oversized-payload":
        pins.transaction([0xA0] + [0] * 33)
    elif fault == "fifo-full":
        for value in range(4):
            pins.transaction([0xA0, value])
        assert radio.fifo == [b"\x00", b"\x01", b"\x02"]
    else:
        pins.transaction([0x61])
    assert len(radio.violations) == 1 and message in radio.violations[0]


@pytest.mark.parametrize(("fault", "message"), [
    ("select-after-ce", "Tpece2csn 4"),
    ("short-ce", "Thce 10"),
    ("power-up", "before Tpd2stby"),
    ("write-while-sending", "while transmitting"),
    ("uncleared-max-rt", "CE with MAX_RT set"),
])
def test_nrf24_checks_command_and_transmit_timing(fault, message):
    radio = Nrf24Ptx(0, 1, 2, 3, 4, 5, 10, acks=[False])
    pins = ClockedPins(radio)
    pins.transaction([0x20, 0x0A])  # PWR_UP; PTX
    pins.transaction([0x24, 0x00])  # no automatic retries
    pins.transaction([0xA0, 0x2A])
    pins.change(16, 1, 100_000 if fault == "power-up" else 150_000)
    if fault == "select-after-ce":
        pins.transaction([0xFF], idle=100)
        pins.change(16, 0, 1000)
    else:
        pins.change(16, 0, 900 if fault == "short-ce" else 1000)
        if fault == "write-while-sending":
            pins.transaction([0x25, 1])
        elif fault == "uncleared-max-rt":
            pins.change(16, 1, 100_000)
            pins.change(16, 0, 1000)
            assert len(radio.sent) == 1
    assert len(radio.violations) == 1 and message in radio.violations[0]


@pytest.mark.parametrize(("fault", "wanted"), [
    ("short-high", ("CLK high",)),
    ("short-period", ("CLK low", "tCP")),
    ("setup", ("DIN set up",)),
    ("load-width", ("LOAD high",)),
    ("load-to-clock", ("LOAD rise to CLK rise",)),
    ("incomplete-word", ("LOAD after 15 clocks",)),
    ("unsupported-register", ("register Dh",)),
])
def test_max7219_judge_distinguishes_bad_load_and_clock_timing(fault, wanted):
    chain = Max7219Chain(0, 1, 3, 10)
    pins = ClockedPins(chain)
    pins.transaction([0x01, 0x42])
    assert chain.regs[0]["digits"][0] == 0x42 and not chain.violations
    pins.change(8, 0, 3 if fault == "load-width" else 5)
    if fault == "load-to-clock":
        # A separate complete LOAD followed immediately by a clock rise.
        pins.change(8, 1, 5)
        pins.change(1, 1, 4)
    else:
        word = 0x0D42 if fault == "unsupported-register" else 0x0142
        remaining = 15
        if fault == "short-period":
            pins.shift(0, 1, high=5)
            pins.shift(0, 1, setup=3)
            remaining -= 1
        else:
            pins.shift(int(fault == "setup"), 1, high=4 if fault == "short-high" else 5,
                       setup=2 if fault == "setup" else 4)
        pins.shift(word, remaining - (fault == "incomplete-word"),
                   low=2 if fault == "short-high" else 1)
        pins.change(8, 1, 5)
    assert len(chain.violations) == len(wanted)
    assert all(any(message in v for v in chain.violations) for message in wanted)


def qi_bits(packet, preamble=12):
    bits = [1] * preamble
    for byte in packet:
        data = [(byte >> i) & 1 for i in range(8)]
        bits.extend([0, *data, 1 - sum(data) % 2, 1])
    return bits


def qi_wave(model, start, intervals, level=0):
    at = start
    level ^= 1
    model.step(at, level)
    for interval in intervals:
        at += interval
        level ^= 1
        model.step(at, level)
    return level


def qi_intervals(bits):
    return [width for bit in bits for width in ([250, 250] if bit else [500])]


@pytest.mark.parametrize(("fault", "message"), [
    ("skewed-halves", "ONE halves"),
    ("incomplete-one", "after a half"),
    ("bad-width", "bad interval 350"),
    ("fast-clock", "bit 450.0 us"),
    ("bad-preamble", "preamble 10 bits"),
    ("start-bit", "start bit"),
    ("parity", "parity of"),
    ("stop-bit", "stop bit"),
    ("extra-bit", "bits left over"),
    ("truncated", "no bytes"),
    ("unknown-header", "not in table 17"),
    ("short-packet", "bytes, want"),
    ("checksum", "checksum"),
])
def test_qi_judge_reports_malformed_modulation(fault, message):
    model = QiTransmitter(0, 1, 1000, power=((0, None),), ignore_ept=True)
    bits = qi_bits([0x01, 0x22, 0x23])
    if fault == "start-bit":
        bits[12 + 11] = 1
    elif fault == "parity":
        bits[12 + 9] ^= 1
    elif fault == "stop-bit":
        bits[12 + 10] = 0
    elif fault == "extra-bit":
        bits.append(0)
    elif fault == "truncated":
        bits = bits[:15]
    elif fault == "unknown-header":
        bits = qi_bits([0xCC, 0, 0xCC])
    elif fault == "short-packet":
        bits = qi_bits([0x01, 0x01])
    elif fault == "checksum":
        bits = qi_bits([0x01, 0x22, 0x22])
    elif fault == "bad-preamble":
        bits = qi_bits([0x01, 0x22, 0x23], preamble=10)
    intervals = qi_intervals(bits)
    if fault == "skewed-halves":
        intervals[:2] = [235, 265]
    elif fault == "incomplete-one":
        intervals[1] = 500
    elif fault == "bad-width":
        intervals[0] = 350
    elif fault == "fast-clock":
        intervals[24] = 450  # first start bit
    qi_wave(model, 25_000, intervals)
    model.finish()
    assert len(model.packets) == 1
    assert not model.packets[0]["ok"]
    assert any(message in e for e in model.packets[0]["errors"])


@pytest.mark.parametrize(("fault", "message"), [
    ("no-power", "sent with no Power Signal"),
    ("early-wake", "tWake 19-64"),
    ("wrong-first-packet", "want SIG or EPT"),
    ("wrong-transfer-packet", "in the power transfer phase"),
    ("first-packet-after-cfg", "after CFG is RP8, want CE"),
    ("ce-gap", "after a CE"),
    ("silent-gap", "tSilent 6"),
    ("start-gap", "tStart 11.5-19"),
    ("first-ce-late", "after CFG (tInterval"),
    ("ce-late", "after the last (at most 350)"),
    ("rp-late", "after the last (at most 4050)"),
])
def test_qi_judge_checks_power_phase_order_and_packet_gaps(fault, message):
    sig, ident, cfg, ce, rp = ([1, 0, 1], [0x71] + [0] * 7 + [0x71],
                               [0x51] + [0] * 5 + [0x51], [3, 0, 3], [4, 0, 4])
    first = {"wrong-first-packet": ident}.get(fault, sig)
    packets = [
        (first, 18_000 if fault == "early-wake" else 25_000),
        (ident, 5_000 if fault == "silent-gap" else 10_000 if fault == "start-gap" else 15_000),
        (cfg, 15_000),
        (rp if fault == "first-packet-after-cfg" else ce,
         351_000 if fault == "first-ce-late" else 30_000),
        (sig if fault == "wrong-transfer-packet" else ce,
         20_000 if fault == "ce-gap" else 351_000 if fault == "ce-late" else 35_000),
        (rp, 50_000),
        (rp, 4_051_000 if fault == "rp-late" else 500_000),
    ]
    power_on = 26_000 if fault == "no-power" else 0
    model = QiTransmitter(0, 1, 1000, power=((power_on, None),), ignore_ept=True)
    end = level = 0
    for packet, gap in packets:
        start = end + gap
        intervals = qi_intervals(qi_bits(packet))
        level = qi_wave(model, start, intervals, level)
        end = start + sum(intervals)
    model.finish()
    assert all(p["ok"] for p in model.packets)
    assert any(message in e for e in model.violations)


def test_qi_hunt_checks_the_mean_bit_period():
    model = QiTransmitter(0, 1, 1000, power=((0, None),), ignore_ept=True, hunt=True)
    bits = qi_bits([1, 0, 1])
    qi_wave(model, 25_000, [d * 9 // 10 for d in qi_intervals(bits)])
    model.finish()
    assert len(model.packets) == 1
    assert any("mean bit 450.0 us" in v for v in model.violations)


@pytest.mark.parametrize(("fault", "message"), [
    ("period", "bit period"),
    ("high", "high time"),
    ("short-frame", "frame of 15 bits"),
])
def test_dshot_judge_checks_symbol_and_frame_lengths(fault, message):
    esc = DshotEsc(0, tick_ns=1)
    esc.step(0, 0)
    period = 1667
    count = 15 if fault == "short-frame" else 16
    for bit in range(count):
        at = 100 + bit * period + (250 if fault == "period" and bit == 1 else 0)
        esc.step(at, 1)
        esc.step(at + (900 if fault == "high" and bit == 1 else 625), 0)
    esc.flush()
    assert any(message in violation for violation in esc.violations)


def drive_edges(model, edges):
    for tick, levels in edges:
        model.step(tick, levels)


@pytest.mark.parametrize(("edges", "message"), [
    ([(0, 3), (50, 0)], "both lines low"),
    ([(0, 3), (50, 2), (69, 3)], "pulse width 19.0"),
    ([(0, 3), (50, 2), (100, 3), (249, 1)], "pulse interval 199"),
])
def test_wiegand_judge_reports_invalid_pulses(edges, message):
    rx = WiegandReceiver(0, 1, 1000)
    drive_edges(rx, edges)
    assert len(rx.violations) == 1 and message in rx.violations[0]


@pytest.mark.parametrize(("edges", "message"), [
    ([(0, 0), (81, 2), (100, 3)], "DIR set up 190 ns"),
    ([(0, 0), (100, 1), (119, 3)], "DIR changed 190 ns after STEP rose"),
    ([(0, 0), (100, 1), (199, 0)], "STEP high 990 ns"),
    ([(0, 0), (100, 1), (200, 0), (299, 1)], "STEP low 990 ns"),
])
def test_stepper_judge_reports_violated_pulse_limits(edges, message):
    driver = StepDirDriver(0, 1, 10)
    drive_edges(driver, edges)
    assert len(driver.violations) == 1 and message in driver.violations[0]


def test_stepper_ramp_judge_catches_an_acceleration_error():
    intervals = [676, 414.214, 317.837, 267.949]
    assert not ramp_errors(intervals, 2_000_000)
    intervals[2] = 340
    assert ramp_errors(intervals, 2_000_000) == [
        "ramp interval 2: 340.00 us, constant acceleration gives 317.84 us"
    ]


@pytest.mark.parametrize(("high", "low", "count", "message"), [
    (500, 800, 24, "high time 500 ns"),
    (300, 500, 24, "outside T0L"),
    (300, 800, 23, "frame of 23 bits"),
    (300, 800, 24, None),
])
def test_ws2812_judge_checks_pulse_width_and_rgb_word_alignment(high, low, count, message):
    decoder = Ws2812Decoder(0, tick_ns=1)
    decoder.step(0, 0)
    for bit in range(count):
        t = 10 + bit * (high + low)
        decoder.step(t, 1)
        decoder.step(t + high, 0)
    decoder.step(t + high + 280_000, 0)
    decoder.finish()
    if message:
        assert any(message in v for v in decoder.violations)
    else:
        assert decoder.frames == [[0]] and not decoder.violations


@pytest.mark.parametrize(("setup_late", "bits", "message"), [
    (True, 24, "SDI changed at a rising edge of CKI"),
    (False, 23, "latched after 23 bits"),
    (False, 24, None),
])
def test_ws2801_judge_checks_data_setup_and_complete_colours(setup_late, bits, message):
    chain = Ws2801Chain(0, 1, 1, 100)
    chain.step(0, 0)
    if not setup_late:
        chain.step(5, 2)
    for bit in range(bits):
        t = 10 + 10 * bit
        chain.step(t, 3)
        chain.step(t + 5, 2)
    chain.step(t + 5005, 2)
    if message:
        assert len(chain.violations) == 1 and message in chain.violations[0]
    else:
        assert chain.latches == [[0xFFFFFF]] and not chain.violations


@pytest.mark.parametrize(("changed", "want"), [(1, []), (2, ["t=2: TMS/TDI changed at the rising TCK edge"])])
def test_jtag_target_requires_setup_before_a_rising_clock(changed, want):
    tap = JtagTap(0, 1, 2, 3)
    tap.step(0, 2)
    if changed == 1:
        tap.step(1, 0)
    tap.step(2, 1)
    assert tap.violations == want


def test_morse_listener_reports_a_key_down_that_is_neither_dot_nor_dash():
    ear = MorseListener(0, 1000, dot_ms=1)
    drive_edges(ear, [(0, 0), (100, 1), (1300, 0)])
    assert ear.text() == "E"
    assert ear.violations == ["0.1 ms: key-down of 1.200 dots"]


@pytest.mark.parametrize(("edges", "message"), [
    ([(0, 8), (20, 9), (40, 1)], "at CS fall"),
    ([(0, 8), (20, 0), (40, 1), (60, 9)], "at CS rise"),
    ([(0, 8), (20, 0), (40, 3)], "MOSI changed on the sampling edge"),
])
def test_spi_target_checks_chip_select_polarity_and_mosi_setup(edges, message):
    target = SpiTarget(0, 1, 2, 3, mode=0, partial=True)      # (these frames are a bit long)
    drive_edges(target, edges)
    assert len(target.violations) == 1 and message in target.violations[0]


def test_spi_controller_reports_a_script_that_never_ran():
    master = SpiController(0, 1, 2, 3, [(b"\x01", None)])
    master.step(0, 0)
    assert master.errors() == ["SPI controller: script not finished (0 frames started)"]


def test_split_bank_fixture_reports_a_device_pulling_against_a_high_output():
    class PullLow(Device):
        def step(self, _tick, _levels):
            return 1, 0

    board = SplitBoard(PullLow(), outputs=1)
    board(0, 0)
    board(1, 1)
    assert board.contention == [(1, 1)]


@pytest.mark.parametrize(("edges", "message"), [
    ([(0, 2), (2000, 2), (3000, 2), (3011, 2)], "no reply to request 0"),
    ([(0, 2), (2000, 0)], "server drives DI low with DE low at t=2000"),
])
def test_modbus_client_reports_missing_reply_and_low_di_without_enable(edges, message):
    client = ModbusClient(0, 1, 2, 10, [(adu(1, b"\x03\x00\x00\x00\x01"), True)],
                          timeout=10)
    drive_edges(client, edges)
    assert client.violations == [message]


@pytest.mark.parametrize(("index", "message"), [
    (-10, "CRC delimiter not recessive"),
    (-8, "ACK delimiter not recessive"),
    (-1, "end of frame not recessive"),
    (None, None),
])
def test_can_judge_requires_recessive_delimiters_and_eof(index, message):
    judge = CanBus(0, 1, bit_ticks=20, ack=False)
    bits = encode_frame(0x123, b"\x96")
    if index is not None:
        bits[index] = 0
    for tick, level in enumerate([1] * 12 * 20 + [b for b in bits + [1] * 4 for _ in range(20)]):
        judge.step(tick, level)
    if message:
        assert any(message in v for v in judge.violations)
    else:
        assert len(judge.frames) == 1 and not judge.violations


@pytest.mark.parametrize(("fault", "message"), [
    ("short-low", "low for 3.00 units"),
    ("fractional-interval", "interval of 12.50 units"),
    ("out-of-range-nibble", "nibble pulse of 28 units"),
    ("out-of-range-pause", "pause of 769 units"),
    (None, None),
])
def test_sent_judge_checks_the_intervals_after_calibration(fault, message):
    receiver = SentReceiver(0, tick_ns=10, pause=True)
    unit = 300
    nibbles = [0] * 7 + [sent_crc([0] * 6)]
    intervals = [56 * unit, *((12 + n) * unit for n in nibbles), 20 * unit]
    if fault == "fractional-interval":
        intervals[1] += unit // 2
    elif fault == "out-of-range-nibble":
        intervals[1] = 28 * unit
    elif fault == "out-of-range-pause":
        intervals[-1] = 769 * unit
    receiver.step(0, 1)
    at = 10
    for i, interval in enumerate(intervals):
        receiver.step(at, 0)
        receiver.step(at + (3 if i == 1 and fault == "short-low" else 5) * unit, 1)
        at += interval
    receiver.step(at, 0)
    if message:
        assert any(message in v for v in receiver.violations)
    else:
        assert len(receiver.frames) == 1 and receiver.frames[0]["crc_ok"] and not receiver.violations


class LowPulse(Device):
    def __init__(self, start, end):
        self.start, self.end = start, end

    def step(self, tick, _levels):
        return int(self.start <= tick < self.end), 0


@pytest.mark.parametrize(("width", "message"), [
    (417, "not a Manchester start bit and 8 bits"),
    (20_000, "backward frame does not end high"),
])
def test_dali_judge_requires_a_complete_backward_frame(width, message):
    controller = DaliController(0, [(1000, 0x0191)], tick_ns=1000)
    board = Board(controller, LowPulse(22_000, 22_000 + width), record=False)
    for tick in range(40_000):
        board(tick, 0, 0)
    assert any(message in v for v in controller.violations)


@pytest.mark.parametrize(("delay", "width", "message"), [
    (10, 120, "tPDHIGH 15-60 us"),
    (30, 50, "tPDLOW 60-240 us"),
    (30, 120, None),
])
def test_onewire_master_judge_checks_both_presence_timings(delay, width, message):
    def reset_only(master):
        yield from master.reset()

    master = OneWireMaster(0, 1000, reset_only, start_us=100)
    start = 100 + master.T["H"] + delay
    board = Board(master, LowPulse(start, start + width), record=False)
    for tick in range(1200):
        board(tick, 0, 0)
    if message:
        assert len(master.violations) == 1 and message in master.violations[0]
    else:
        assert not master.violations


def test_onewire_device_judge_reports_a_low_between_write_windows():
    device = OneWireDevice(0, bytes(8), 1000)
    drive_edges(device, [(0, 1), (100, 0), (130, 1)])
    assert len(device.violations) == 1 and "low pulse 30.0 us" in device.violations[0]


@pytest.mark.parametrize(("fault", "message"), [
    ("late-edge", "ticks off the schedule"),
    ("out-of-range-duty", "high for 264 ticks"),
    ("inconsistent-duty", "one sample's periods carry"),
    (None, None),
])
def test_pwm_audio_judge_checks_the_carrier_and_repeated_sample(fault, message):
    receiver = PwmAudioReceiver(0)
    _, pa, pb, remainder = schedule()
    receiver.step(0, 0)
    tick = 10
    for index in range(8):
        if index == 3 and fault == "late-edge":
            tick += 1
        width = 8 + 80
        if index == 2:
            width = {"out-of-range-duty": 264, "inconsistent-duty": 89}.get(fault, width)
        receiver.step(tick, 1)
        receiver.step(tick + width, 0)
        tick += (pa if index % 2 == 0 else pb) + (remainder if index == 7 else 0)
    if message:
        assert any(message in v for v in receiver.violations)
    else:
        assert receiver.samples == [80] and not receiver.violations


@pytest.mark.parametrize(("wave", "message"), [
    ([(1000, 0), (4700, 1), (5200, 0)], "start bit 4200 us"),
    ([(1000, 0), (5000, 1), (5500, 0)], "start bit low 4000 us"),
    ([(1000, 0), (4700, 1), (5500, 0), (6400, 1)], "bit low 900 us"),
    ([(1000, 0), (4700, 1), (5500, 0), (6100, 1), (8251, 0)], "bit period 2751 us"),
    ([(1000, 0), (4700, 1), (5500, 0), (6100, 1), (7500, 0), (11500, 1)],
     "error notification low 4000 us"),
])
def test_cec_judge_checks_start_data_and_error_notification_timing(wave, message):
    node = CecDevice(0, 5, tick_ns=1000, notify_errors=False)
    edges = iter(wave)
    pending = next(edges, None)
    level = 1
    for tick in range(wave[-1][0] + 1):
        if pending and pending[0] == tick:
            level = pending[1]
            pending = next(edges, None)
        node.step(tick, level)
    assert any(message in v for v in node.violations)


def test_i2c_controller_reports_unfinished_script():
    controller = I2cController(0, 1, [("probe", 0x50)])
    controller.step(0, 3)
    assert controller.errors() == ["I2C controller script not finished (0 ops done)"]


def test_i2c_controller_reports_a_clock_that_stays_low():
    controller = I2cController(0, 1, [("probe", 0x50)], mode="fast", start_at=0)
    controller.step(0, 3)  # the clock wedges after the bus has started
    for tick in range(1, 300):
        controller.step(tick, 2)
    controller.step(STRETCH_LIMIT + 300, 2)
    assert any(f"SCL held low > {STRETCH_LIMIT} ticks" in v for v in controller.violations)


def test_i2c_controller_reports_data_changing_during_the_ack_high_phase():
    controller = I2cController(0, 1, [("probe", 0x50)], mode="fast", start_at=0)
    previous_clock = 1
    clocks = 0
    change_at = None
    clock = data = 1
    for tick in range(1200):
        if clock and not previous_clock:
            clocks += 1
            if clocks == 9:  # the address ACK clock
                change_at = tick + 5
        previous_clock = clock
        if tick == change_at:
            data = 0
        elif change_at and not clock:      # let go in the next low: this is the one fault
            data = 1
        low, _ = controller.step(tick, clock | (data << 1))
        clock = int(not (low & 1))
    assert controller.violations == [f"t={change_at}: target changed SDA while SCL high"]


@pytest.mark.parametrize(("fault", "message"), [
    ("parity", "PID parity"),
    ("checksum", "checksum"),
    ("short-start", "start bit"),
    (None, None),
])
def test_lin_judge_reports_start_pid_and_checksum_errors(fault, message):
    receiver = LinReceiver(0, tick_ns=1000, baud=20_000)
    header = pid(0x12) ^ (0x40 if fault == "parity" else 0)
    data = [0x55, header, 0xA5, checksum([0xA5], header) ^ (fault == "checksum")]
    levels = [1] * 50 + [0] * 650 + [1] * 50
    for i, byte in enumerate(data):
        start = [0] * 50 if i or fault != "short-start" else [0] * 20 + [1] * 30
        levels.extend(start + [(byte >> bit) & 1 for bit in range(8) for _ in range(50)] + [1] * 50)
    for tick, level in enumerate(levels):
        receiver.step(tick, level)
    receiver.finish()
    if message:
        assert any(message in v for v in receiver.violations)
    else:
        assert len(receiver.frames) == 1 and not receiver.violations


def test_swd_target_ignores_a_header_with_bad_parity():
    target = SwdTarget(0, 1, swj=False)
    bits = [1] * 52 + [0, 0]
    bits.extend([1, 0, 1, 0, 0, 0, 0, 1])  # DPIDR read with parity flipped
    for i, bit in enumerate(bits):
        target.step(2 * i, bit << 1)
        target.step(2 * i + 1, (bit << 1) | 1)
    assert target.line_resets == 1
    assert len(target.protocol_errors) == 1 and not target.log


def test_mbus_master_reports_telegrams_left_in_the_script():
    request = bytes.fromhex("10 40 00 40 16")
    master = MbusMaster(telegrams=[request, request])
    master.step(0, 3)
    assert master.finish() == ["t=0: run ended with 2 telegram(s) of the script not sent"]


@pytest.mark.parametrize("max_messages", [1, 20])
def test_spdif_judge_reports_missing_slot_transitions_and_counts_excess_errors(max_messages):
    frames = [dict(a=0x123456, b=0x789ABC, v=(0, 0), u=(0, 0), c=(0, 0), block_start=False)
              for _ in range(8)]
    frames[0]["block_start"] = True
    states = encode_frames(frames)
    for frame in (2, 4, 6):
        slot = 128 * frame + 8 + 2 * 10
        states[slot] = states[slot - 1]
    receiver = SpdifRx(tick_ns=1e9 / (128 * 48000 * 8), max_messages=max_messages)
    levels = [1 - states[0]] * 37 + [s for s in states for _ in range(8)]
    for tick, level in enumerate(levels):
        receiver.step(tick, level)
    receiver.finish()
    errors = receiver.errors()
    if max_messages == 1:
        assert len(receiver.violations) == 1
        assert any("more violations not listed" in v for v in errors)
    else:
        assert any("no transition at the start of time slot(s)" in v for v in errors)
        assert not any("more violations not listed" in v for v in errors)
