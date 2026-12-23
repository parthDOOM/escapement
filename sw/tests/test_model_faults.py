"""One bad waveform for each check a bus model makes on the last event of a run, on a line left
driven, or at the exact edge of a limit. A scripted partner takes the chip's place; the same
partner without the fault is clean, so what is caught is the fault.

The other checks have theirs in test_models.py, test_round2_models.py (each round 2 model's
selftest) and the model's own test files."""

import pytest

from escmodels.board import Board, Device

US = 25                                    # ticks a microsecond at 40 ns


class Wave(Device):
    """{pin: [(tick, level)]}: level 0 pulls low, 1 drives high on a pin in `push` and lets go
    elsewhere, None lets go."""

    def __init__(self, waves, push=()):
        self.waves = {p: sorted(w, key=lambda e: e[0]) for p, w in waves.items()}
        self.at = dict.fromkeys(waves, 0)
        self.level = dict.fromkeys(waves)
        self.push = set(push)

    def step(self, t, bus):
        low = high = 0
        for p, w in self.waves.items():
            while self.at[p] < len(w) and w[self.at[p]][0] <= t:
                self.level[p] = w[self.at[p]][1]
                self.at[p] += 1
            if self.level[p] == 0:
                low |= 1 << p
            elif self.level[p] == 1 and p in self.push:
                high |= 1 << p
        return low, high


def play(ticks, *devices, pullups=0xFF):
    b = Board(*devices, pullups=pullups)
    for t in range(round(ticks)):
        b(t, 0, 0)
    return b


def judge(errors, want):
    """No errors for None; else exactly the fault planted."""
    if want is None:
        assert errors == []
    else:
        assert errors and all(want in e for e in errors), errors


# ------------------------------------------------------------------ board
def test_errors_and_at_end_reach_the_board():
    class Plain(Device):
        def __init__(self):
            self.violations = ["seen"]

        def at_end(self, t, bus):
            return [f"open at {t}, pins {bus:02x}"]

    assert Board(Plain()).errors() == ["seen"]              # not run: nothing is overdue
    assert play(10, Plain()).errors() == ["seen", "open at 9, pins ff"]


# ------------------------------------------------------------------ round 2's models
@pytest.mark.parametrize("off, want", [(0, None), (2, "the driver off"), (None, "the driver still on")])
def test_iolink_one_octet_answer_and_its_driver(off, want):
    from escmodels.iolink import IolMaster, ck6, frame_bits, message
    td = 1e9 / 38400 / 40
    m = IolMaster(0, 1, 2, 40.0, 2, [("wurq",), ("gap", 600e3), ("msg", 2, message(0x21, 0, [0x17]))])
    t = m.msgs[0]["end"] + 4 * td
    tx = [(0, 1)] + [(round(t + k * td), b) for k, b in enumerate(frame_bits(0x40 | ck6(0x52 ^ 0x40)))]
    en = [(0, 0), (round(t - td / 2), 1)] + ([] if off is None else [(round(t + (11 + off) * td), 0)])
    b = play(m.length + 20000, m, Wave({1: tx, 2: en}, push=(1, 2)))
    m.finish()
    assert m.answers == [[0x40 | ck6(0x52 ^ 0x40)]]
    judge(b.errors(), want)


def test_iolink_driver_released_early_after_one_octet():
    from escmodels.iolink import IolMaster, ck6, frame_bits, message
    td = 1e9 / 38400 / 40
    m = IolMaster(0, 1, 2, 40.0, 2, [("wurq",), ("gap", 600e3), ("msg", 2, message(0x21, 0, [0x17]))])
    t = m.msgs[0]["end"] + 4 * td
    tx = [(0, 1)] + [(round(t + k * td), b) for k, b in enumerate(frame_bits(0x40 | ck6(0x52 ^ 0x40)))]
    en = [(0, 0), (round(t - td / 2), 1), (round(t + 10.5 * td), 0)]     # half the stop bit
    judge(play(m.length, m, Wave({1: tx, 2: en}, push=(1, 2))).errors(), "the driver off -0.50 bit times")


@pytest.mark.parametrize("who", ["absent", "sdn"])
@pytest.mark.parametrize("off, want", [(0.2, None), (100, "the driver off"), (None, "the driver still on")])
def test_profibus_driver_after_any_telegram(who, off, want):
    from escmodels.profibus import DpStation, char_bits, telegram
    tb = 1e9 / 9600 / 1000
    frame = telegram({"absent": [9, 2, 0x49], "sdn": [0xFF, 0x82, 0x44, 58, 62, 8, 0]}[who])
    t = 40 * tb
    tx = [(0, 1)] + [(round(t + (11 * i + k) * tb), x) for i, o in enumerate(frame) for k, x in enumerate(char_bits(o))]
    end = t + 11 * len(frame) * tb
    de = [(0, 0), (round(t - tb), 1)] + ([] if off is None else [(round(end + off * tb), 0)])
    st = DpStation(0, 1, 2, 1000.0, 9600, 5, lambda o: None)
    b = play(end + 300 * tb, st, Wave({1: tx, 2: de}, push=(1, 2)))
    assert len(st.requests) == 1
    judge(b.errors(), want)


@pytest.mark.parametrize("gap, want", [(201, None), (60, "after a request with no response")])
def test_profibus_slot_time_after_an_absent_station(gap, want):
    from escmodels.profibus import DpStation, char_bits, telegram
    tb = 1e9 / 9600 / 1000
    tx, de, t = [(0, 1)], [(0, 0)], 40 * tb
    for octets in ([9, 2, 0x49], [5, 2, 0x49]):
        frame = telegram(octets)
        de += [(round(t - tb), 1), (round(t + 11 * len(frame) * tb), 0)]
        for o in frame:
            tx += [(round(t + k * tb), x) for k, x in enumerate(char_bits(o))]
            t += 11 * tb
        t += gap * tb
    st = DpStation(0, 1, 2, 1000.0, 9600, 5, lambda o: None)
    b = play(t, st, Wave({1: tx, 2: de}, push=(1, 2)))
    assert len(st.requests) == 2
    judge(b.errors(), want)


@pytest.mark.parametrize("on, want", [(False, None), (True, "still on")])
def test_rcmm_light_left_on(on, want):
    from escmodels.rcmm import PERIOD_NS, RcmmReceiver, waveform
    level = waveform([(0x9A5, 12)], PERIOD_NS / 100)

    class Led(Device):
        def step(self, t, bus):
            lit = level[t] if t < len(level) else on
            return (0, 1) if lit else (1, 0)
    rx = RcmmReceiver(0, 100.0)
    b = play(len(level) + 20000, rx, Led(), pullups=0)
    assert rx.messages[0] == (0x9A5, 12)
    assert b.errors() == [] if want is None else any(want in e for e in b.errors())


def joybus(pull=None, delay_us=6.0):
    from escmodels.joybus import JoybusDevice
    t, line = 50, []
    for _ in range(8):
        line += [(t, 0), (t + 3 * US, None)]
        t += 4 * US
    line += [(t, 0), (t + US, None)]
    start = t + 3 * US + round(delay_us * US)              # the answer's first falling edge
    if pull:
        line += [(start + round(pull[0] * US), 0)] + ([(start + round(pull[1] * US), None)] if pull[1] else [])
    b = play(start + 3000, JoybusDevice(0, 40.0, replies={(0,): [0x05, 0, 2]}, delay_us=delay_us), Wave({0: line}))
    falls = [i for i in range(1, len(b.history)) if b.history[i - 1] & 1 and not b.history[i] & 1]
    return b.errors(), falls[9] - start


def test_joybus_answer_as_soon_as_asked():
    for delay in (0.5, 2.0, 6.0):
        errors, late = joybus(delay_us=delay)
        assert errors == [] and abs(late) <= 1, (delay, errors, late)


@pytest.mark.parametrize("pull, want", [((3.3, 3.8), "during the answer"), ((1.2, 7.0), "during the answer")])
def test_joybus_console_pull_under_the_devices_low(pull, want):
    errors, _ = joybus(pull)
    assert any(want in e for e in errors), errors


def test_joybus_line_left_low():
    errors, _ = joybus((100.0, None))
    assert any("the console has held the line low" in e for e in errors), errors


@pytest.mark.parametrize("gap, want", [(53, None), (10, "bit times of bus idle")])
def test_knx_idle_time_of_a_telegram_that_loses(gap, want):
    from escmodels.knx import BIT_NS, KnxBus, char_bits, check_field, telegram
    bt = BIT_NS / 1000
    g = telegram(0xBC, 0x1101, 0x0A01, 0xE0, [0, 0x81])
    g += [check_field(g)]
    rival = telegram(0xB0, 0x1102, 0x0A02, 0xE0, [0, 0x80])
    end = 1000 + ((len(g) - 1) * 13 + 26 + 9) * bt + 35            # the acknowledgement's last pulse
    tx = [(0, 0)]                                                  # (TX is pin 0, RX pin 1)
    for start, upto in ((1000, None), (end + gap * bt + 2, 4)):   # the second stops where it loses
        for i, x in enumerate([q for c in g for q in char_bits(c)][:upto]):
            if not x:
                tx += [(round(start + i * bt), 1), (round(start + i * bt) + 35, 0)]
    bus = KnxBus(0, 1, 1000.0, rival=(1, rival), rx_delay_ns=0)
    b = play(end + (gap + 400) * bt, bus, Wave({0: tx}, push=(0,)), pullups=0xFE)
    assert [whole for _, whole in bus.attempts] == [True, False]
    judge(b.errors(), want)


def test_knx_transmitter_left_on():
    from escmodels.knx import KnxBus
    b = play(3000, KnxBus(0, 1, 1000.0, rx_delay_ns=0), Wave({0: [(0, 0), (1000, 1)]}, push=(0,)), pullups=0xFE)
    assert any("still on" in e for e in b.errors())


@pytest.mark.parametrize("window, want", [(None, None), ((3.05, 3.45), "while the card sent a 1"),
                                          ((10.2, 10.9), "no error signal")])
def test_iso7816_reader_pulls_io_briefly(window, want):
    from escmodels.iso7816 import ETU, Card
    P = 8

    class Reader(Device):
        def step(self, t, bus):
            clk, rst, sent = t % P < P // 2, t >= 500 * P, card._tx
            k = (card._now(t) - sent["start"]) / ETU if sent else -1
            low = window and card._ncard == 1 and window[0] <= k < window[1]
            return (0 if clk else 2) | (0 if rst else 4) | bool(low), (2 if clk else 0) | (4 if rst else 0)
    card = Card(0, 1, 2, 40.0, [0x3B, 0xFF])                       # 'FF': every data bit a 1
    b = play((1500 + 30 * ETU) * P, card, Reader(), pullups=1)
    assert card.atrs == [[0x3B, 0xFF]]
    judge(b.errors(), want)


def smbus_quick(rw, low_us=6.0, dev_kw=None, hold_scl=False, tick_ns=40.0):
    from escmodels.smbus import SmbusDevice
    n = lambda us: round(us * 1000 / tick_ns)
    dev = SmbusDevice(0, 1, 0x0B, tick_ns, {}, {}, **(dev_kw or {}))
    t = n(80)
    sda, scl = [(t, 0)], []
    t += n(5)
    for i in range(10):                                            # 8 bits, the ACK, the STOP's low
        scl += [(t, 0)] + ([] if hold_scl and i == 9 else [(t + n(low_us), 1)])
        bit = (0x16 | rw) >> (7 - i) & 1 if i < 8 else 1 if i == 8 else 0
        sda.append((t + n(0.6), bit))
        t += n(low_us) + n(6)
    sda.append((t, None))
    return dev, play(t + n(12_000 if hold_scl else 100), dev, Wave({0: scl, 1: sda}))


@pytest.mark.parametrize("rw", [0, 1])
def test_smbus_quick_command_ends(rw):
    dev, b = smbus_quick(rw, dev_kw={"quick_read": True})
    assert dev.log == [("quick", rw)] and b.errors() == []


def test_smbus_minimum_gets_no_tick():
    """At 250 ns ticks 4.5 us low is a tick under tLOW's 4.7, 4.75 the first length that is not."""
    assert smbus_quick(0, low_us=4.75, tick_ns=250.0)[1].errors() == []
    judge(smbus_quick(0, low_us=4.5, tick_ns=250.0)[1].errors(), "tLOW 4.50 us")


def test_smbus_clock_left_low():
    judge(smbus_quick(0, hold_scl=True)[1].errors(), "the controller has held SCL low")


# ------------------------------------------------------------------ the older models
@pytest.mark.parametrize("low_us, want", [(1500, None), (1900, "the last ACK low 1901 us"),
                                          (3000, "the last ACK low"), (8000, "the last ACK low"),
                                          (30000, "the line held low")])
def test_cec_last_ack(low_us, want):
    from escmodels.cec import CecDevice

    class Follower(Device):                                        # ACKs the one block with `low_us`
        prev, falls, t = 1, 0, 0

        def step(self, t, bus):
            if self.prev and not bus & 1:
                self.falls, self.t = self.falls + 1, t
            self.prev = bus & 1
            return int(self.falls == 11 and t < self.t + low_us), 0
    d = CecDevice(0, 0, tick_ns=1000.0, send=[(100, [0x04])], retries=0)
    b = play(60000, d, Follower())
    assert [r[0] for r in d.results] == ["ack"]
    judge(b.errors(), want)


@pytest.mark.parametrize("on, off, want", [(None, 0, None), (3000, 0, "driver on during the client's request"),
                                           (None, 1_250_000, "past t3.5"), (None, None, "driver still on")])
def test_modbus_servers_driver(on, off, want):
    from escmodels.modbus import ModbusClient, adu, char_bits
    tpb, req, rep = 100, adu(1, b"\x03\x00\x00\x00\x01"), adu(1, b"\x03\x02\x12\x34")
    t = t0 = 2000 + len(req) * 11 * tpb + 45000
    di = [(0, 1)]
    for c in rep:
        di += [(t + k * tpb, x) for k, x in enumerate(char_bits(c, "E"))]
        t += 11 * tpb
    de = [(0, 0), (on or t0 - tpb, 1)] + ([] if off is None else [(t + off, 0)])
    m = ModbusClient(0, 1, 2, tpb, [(req, True)])
    errors = play(t + (off or 0) + 50000, m, Wave({1: di, 2: de}, push=(1, 2))).errors()
    judge(errors, want)


@pytest.mark.parametrize("lows, want", [([(30, 150)], None), ([(30, 150), (250, 330)], "low again")])
def test_onewire_one_presence_pulse(lows, want):
    from escmodels.onewire import OneWireMaster

    def program(m):
        m.results.append((yield from m.reset()))
    r0 = (100 + 480) * US
    dq = [e for a, z in lows for e in ((r0 + a * US, 0), (r0 + z * US, None))]
    m = OneWireMaster(0, 40.0, program)
    b = play(r0 + 600 * US, m, Wave({0: dq}))
    assert m.results == [True]
    judge(b.errors(), want)


@pytest.mark.parametrize("dq, want", [([(100, 0), (100 + 500 * US, None)], None), ([(100, 0)], "the line held low")])
def test_onewire_line_left_low(dq, want):
    from escmodels.onewire import OneWireDevice
    judge(play(60000, OneWireDevice(0, bytes(8)), Wave({0: dq})).errors(), want)


@pytest.mark.parametrize("stuck, want", [(False, None), (True, "still holds SDA low")])
def test_i2c_controller_sees_a_bus_not_given_back(stuck, want):
    from escmodels.i2c_ctrl import I2cController

    class Target(Device):                                          # ACKs every byte
        prev, n, low = 3, -1, False

        def step(self, t, bus):
            scl, sda, was, self.prev = bus & 1, bus >> 1 & 1, self.prev, bus & 3
            if scl and was & 1 and was >> 1 != sda:
                self.n = -1 if sda else 0
            elif was & 1 and not scl and self.n >= 0:
                self.n += 1
                if self.n == 9:
                    self.low = True
                elif self.n == 10:
                    self.n, self.low = 1, stuck
            return 2 * self.low, 0
    c = I2cController(0, 1, [("probe", 0x50)])
    b = play(12000, c, Target())
    assert c.results and c.results[0]["acks"] == [True]
    judge(b.errors(), want)


@pytest.mark.parametrize("fault, want", [(None, None), ("forward", "during the forward frame"),
                                         ("after", "outside a backward frame")])
def test_dali_gear_pulls_the_bus_out_of_turn(fault, want):
    from escmodels.dali import TE_US, DaliController, manchester
    end = 1000 + round(34 * TE_US)
    back = manchester([1, 0, 1, 0, 0, 1, 0, 1])
    line = [(end + 7000 + round(k * TE_US), h) for k, h in enumerate(back)]
    line.append((end + 7000 + round(18 * TE_US), None))
    if fault == "forward":                                         # in a high half of the frame
        line += [(1000 + round(TE_US) + 50, 0), (1000 + round(TE_US) + 300, None)]
    elif fault == "after":
        line += [(end + 22000, 0)]
    d = DaliController(0, [(1000, 0xFF55)], tick_ns=1000.0)
    b = play(60000, d, Wave({0: line}))
    assert d.answers[0][0] == 0xA5
    judge(b.errors(), want)


@pytest.mark.parametrize("clocks, end, want", [(8, True, None), (11, True, "after 3 bits of a byte"),
                                               (8, False, "CS_n still low")])
def test_spi_target_frame_ends(clocks, end, want):
    from escmodels.spi import SpiTarget
    t, sck = 100, [(0, 0)]
    for _ in range(clocks):
        sck += [(t + 20, 1), (t + 40, 0)]
        t += 40
    cs = [(0, 1), (100, 0)] + ([(t + 40, 1)] if end else [])
    judge(play(t + 4000, SpiTarget(0, 1, 2, 3, 0), Wave({0: sck, 1: [(0, 1)], 3: cs}, push=(0, 1, 3))).errors(), want)


@pytest.mark.parametrize("pulse, want", [(False, None), (True, "between characters")])
def test_uart_short_low_between_characters(pulse, want):
    from escmodels.uart import UartRx, UartTx
    tx = UartTx(0, 217, b"AB", start=500, gap_bits=5)
    mid = 500 + 217 * 12

    class Line(Device):                                            # (the sender alone drives the line)
        def step(self, t, bus):
            return (1, 0) if pulse and mid <= t < mid + 25 else tx.step(t, bus)
    rx = UartRx(0, 217)
    b = play(tx.end + 500, Line(), rx)
    assert rx.bytes == list(b"AB")
    judge(b.errors(), want)


@pytest.mark.parametrize("sent, want", [((0x40, 0, 0, 0, 0, 0x95), None), ((0x40, 0, 0, 0), "after 4 of a command's 6 bytes")])
def test_sdcard_command_cut_off(sent, want):
    from escmodels.sdcard import SdCardSpi
    t, sck, mosi, cs = 100, [(0, 0)], [(0, 1)], [(0, 1)]
    for _ in range(80):
        sck += [(t + 40, 1), (t + 80, 0)]
        t += 80
    cs.append((t + 10, 0))
    t += 20
    for byte in sent:
        for k in range(8):
            mosi.append((t, byte >> (7 - k) & 1))
            sck += [(t + 40, 1), (t + 80, 0)]
            t += 80
    cs.append((t + 10, 1))
    judge(play(t + 200, SdCardSpi(0, 1, 2, 3, tick_ns=40.0), Wave({0: sck, 1: mosi, 3: cs}, push=(0, 1, 3))).errors(), want)


@pytest.mark.parametrize("fault, want", [(None, None), ("on", "still on"), ("cut", "a frame cut off")])
def test_nec_light_left_on_or_frame_cut(fault, want):
    from escmodels.nec import NecReceiver, NecSource, nec_raw
    src = NecSource(0, [(1000, nec_raw(4, 8))], modulated=True)
    end = round(src.end)
    if fault == "cut":
        src.marks = src.marks[:12]

    class Led(Device):
        def step(self, t, bus):
            return (0, 1) if fault == "on" and t >= end + 30000 else src.step(t, bus)
    judge(play(end + 300_000, Led(), NecReceiver(0), pullups=0).errors(), want)


def sirc(extra):
    """A Sony frame, then `extra`: bursts in us (each after 2 ms), or "on"."""
    period, w, t = 625, [(0, 0)], 1000

    def burst(us):
        nonlocal t
        for k in range(us * US // period):
            w.extend([(t + k * period, 1), (t + k * period + 200, 0)])
        t += us * US
    burst(2400)
    for bit in (1, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0):
        t += 600 * US
        burst(1200 if bit else 600)
    for us in extra if extra != "on" else ():
        t += 2000 * US
        burst(us)
    if extra == "on":
        w.append((t + 50000, 1))
    from escmodels.ir import SircReceiver
    rx = SircReceiver(0, 40.0)
    b = play(t + 300_000, rx, Wave({0: w}, push=(0,)), pullups=0)
    rx.finish()
    assert len(rx.frames()) == 1
    return b.errors()


@pytest.mark.parametrize("extra, want", [((), None), ((5000,), "in no frame"), ("on", "still on")])
def test_infrared_light_outside_a_frame(extra, want):
    judge(sirc(extra), want)


def test_infrared_frame_under_way_is_not_stray():
    from escmodels.ir import SircReceiver
    rx = SircReceiver(0, 40.0)
    w = [e for k in range(96) for e in ((1000 + k * 625, 1), (1200 + k * 625, 0))]
    assert play(1000 + 96 * 625 + 5000 * US, rx, Wave({0: w}, push=(0,)), pullups=0).errors() == []


def test_ev1527_and_dcc_left_where_they_must_not_be():
    from escmodels.ir import DccDecoder, Ev1527Receiver
    code = [(0, 0), (1000, 1), (1350, 0), (12200, 1), (12550, 0), (13600, 1)]
    for tail, want in (([(14650, 0)], None), ([], "still high")):
        judge(play(40000, Ev1527Receiver(0, 1000.0), Wave({0: code + tail}, push=(0,)), pullups=0).errors(), want)
    ones = [(1000 + 58 * k, k & 1) for k in range(40)]
    for ticks, want in ((8000, None), (30000, "no edge for")):
        judge(play(ticks, DccDecoder(0, 1000.0), Wave({0: ones}, push=(0,)), pullups=0).errors(), want)


@pytest.mark.parametrize("end, want", [(50, None), (None, "DATA0 still low")])
def test_wiegand_last_pulse(end, want):
    from escmodels.wiegand import WiegandReceiver
    d0 = [(1000, 0), (1050, None), (2000, 0)] + ([(2000 + end, None)] if end else [])
    judge(play(5000, WiegandReceiver(0, 1, 1000.0), Wave({0: d0})).errors(), want)


@pytest.mark.parametrize("stick, want", [(False, None), (True, "still on")])
def test_dshot_last_pulse(stick, want):
    from escmodels.dshot import DshotEsc, dshot_crc
    v, bit = 1046 << 1, 1e6 / 600 / 40
    word = v << 4 | dshot_crc(v)
    w = [(0, 0)]
    for i in range(16):
        w += [(round(500 + i * bit), 1), (round(500 + i * bit + bit * (.75 if word >> (15 - i) & 1 else .375)), 0)]
    if stick:
        w.append((3000, 1))
    d = DshotEsc(0)
    b = play(6000, d, Wave({0: w}, push=(0,)), pullups=0)
    assert [f[0] for f in d.frames] == [1046]
    judge(b.errors(), want)


@pytest.mark.parametrize("stuck, want", [(False, None), (True, "the host has held the line low")])
def test_swim_line_left_low(stuck, want):
    from escmodels.swim import SwimTarget
    us, t = 8, 100
    w = [(t, 0), (t + 16 * us, None)]
    t += 16 * us
    for half in (500,) * 4 + (250,) * 4:
        w += [(t + half * us, 0), (t + 2 * half * us, None)]
        t += 2 * half * us
    if stuck:
        w.append((t + 800 * us, 0))
    s = SwimTarget(0, 125.0)
    b = play(t + 4000 * us, s, Wave({0: w}))
    assert s.entered_at is not None
    judge(b.errors(), want)


@pytest.mark.parametrize("high, low, late, want", [(3, 3, False, None), (2, 3, False, None), (1, 6, False, "SCK high 20 ns"),
                                                   (6, 1, False, "SCK low 20 ns"), (2, 2, False, "SCK period 80 ns"),
                                                   (3, 3, True, "MOSI changed as SCK rose")])
def test_nrf24_clock(high, low, late, want):
    """At 20 ns ticks: 40 ns is the shortest phase, 100 ns the shortest period."""
    from escmodels.nrf24 import Nrf24Ptx
    t, sck, mosi = 100, [(0, 0)], [(0, 1)]
    for i in range(8):
        t += low
        if i == 7:
            mosi.append((t if late else t - 1, 0))
        sck += [(t, 1), (t + high, 0)]
        t += high
    csn = [(0, 1), (100, 0), (t + 1, 1)]
    r = Nrf24Ptx(0, 1, 2, 3, 4, 5, 20.0)
    b = play(t + 200, r, Wave({0: sck, 1: mosi, 3: csn, 4: [(0, 0)]}, push=(0, 1, 3, 4)))
    assert len(r.commands) == 1
    errors = [e for e in b.errors() if "not modelled" not in e]
    judge(errors, want)
