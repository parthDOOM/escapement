"""Self-tests for the bus models (so a model bug cannot hide a firmware bug)."""

import pytest

from escmodels import Board, I2cController, I2cTarget, UartRx, UartTx


class _Drive:
    """A device that drives `low` and `high` (pin masks) in every cycle."""

    def __init__(self, low=0, high=0):
        self.low, self.high = low, high

    def step(self, t, bus):
        return self.low, self.high

    def errors(self):
        return []


@pytest.mark.parametrize("devices, oe, out, want", [
    ([_Drive(low=1)], 1, 1, 1),            # the chip high, a device low
    ([_Drive(high=1)], 1, 0, 1),           # the chip low, a push-pull device high
    ([_Drive(low=1), _Drive(high=1)], 0, 0, 1),   # two devices fighting, chip released
    ([_Drive(high=2)], 1, 0, 0),           # different pins: none
    ([_Drive(low=1)], 1, 0, 0),            # both low: none
    ([_Drive(high=1)], 0, 0, 0),           # chip released, the device sets the level
])
def test_board_reports_every_contention(devices, oe, out, want):
    """Two drivers fighting on a pin are a short on a real board, whichever drives high: the
    chip against a device, either way round, or one device against another. (The board
    reported only the chip high against a device low.)"""
    board = Board(*devices)
    board(0, out, oe)
    assert [m for _, m in board.contention] == ([want] if want else [])


def test_split_board_reports_a_device_driving_an_output_pin_high():
    from escmodels import SplitBoard
    board = SplitBoard(_Drive(high=1), outputs=1)
    board(0, 0)                            # bank B pin 0 is an output, driven low
    assert [m for _, m in board.contention] == [1]
    board = SplitBoard(_Drive(high=1), outputs=0)
    board(0, 0)                            # an input: the device sets it
    assert board.contention == []


def test_uart_tx_model_into_rx_model():
    tx = UartTx(0, 217.0, b"\x00\xFF\x55\xA5", start=50)
    rx = UartRx(0, 217.0)
    # tx drives pin 0 from the device side; rx observes the bus
    board = Board(tx, rx)
    for t in range(tx.end + 500):
        board(t, 0, 0)
    assert rx.bytes == [0x00, 0xFF, 0x55, 0xA5] and not board.errors()


@pytest.mark.parametrize("kw, table, want", [
    ({}, "basic", None),
    ({"tpb": 217 / 1.012}, "basic", "outside +1.0%"),                 # 1.2% fast
    ({"tpb": 217 / 1.012}, "extended", None),                         # inside +2.3%
    ({"tpb": 217 / 1.03}, "extended", "outside +2.3%"),
    ({"tpb": 217 / 0.97}, "basic", "rate -"),                         # 3% slow
    ({"tpb": 217 / 0.98}, "basic", None),
    ({"stop_bits": 0.75, "gap_bits": 0}, "basic", "stop element"),     # 54 ticks short
    ({"shift": (4, 5)}, "basic", "edge"),                              # one edge 5 ticks late
    ({"tpb": 217 / 1.05}, None, None),                                 # no table: no checks
])
def test_uart_receiver_holds_the_sender_to_v14(kw, table, want):
    """ITU-T V.14: the sender's rate within +1%/-2.5% (basic) or +2.3%/-2.5% (extended),
    elements of one length, a stop element of at least one element. Each case breaks one
    limit and the receiver reports it (and still reads every byte)."""
    kw = dict(kw)
    shift = kw.pop("shift", None)
    tx = UartTx(0, kw.pop("tpb", 217.0), b"\x00\xFF\x55\xA5", start=50, **kw)
    if shift:
        i, dt = shift
        tx.edges[10 * 2 + i] = (tx.edges[10 * 2 + i][0] + dt, tx.edges[10 * 2 + i][1])
    rx = UartRx(0, 217.0, table=table)
    board = Board(tx, rx)
    for t in range(tx.end + 500):
        board(t, 0, 0)
    assert rx.bytes == [0x00, 0xFF, 0x55, 0xA5] and not rx.framing_errors
    if want is None:
        assert not board.errors(), board.errors()
    else:
        assert any(want in e for e in board.errors()), board.errors()


class BitBangI2C:
    """Ideal open-drain controller waveform generator for model testing."""

    def __init__(self, half_low=40, half_high=24, data_at=10):
        self.lo, self.hi, self.at = half_low, half_high, data_at
        self.events = []   # (t, scl, sda)
        self.t = 100
        self.scl = self.sda = 1

    def _set(self, scl=None, sda=None, dt=0):
        self.t += dt
        if scl is not None:
            self.scl = scl
        if sda is not None:
            self.sda = sda
        self.events.append((self.t, self.scl, self.sda))

    def start(self):
        self._set(sda=0, dt=0)
        self._set(scl=0, dt=20)

    def bit(self, b):
        self._set(sda=b, dt=self.at)
        self._set(scl=1, dt=self.lo - self.at)
        self._set(scl=0, dt=self.hi)

    def byte(self, v):
        for i in range(7, -1, -1):
            self.bit((v >> i) & 1)
        self.bit(1)   # release for ACK

    def stop(self):
        self._set(sda=0, dt=10)
        self._set(scl=1, dt=self.lo - 10)
        self._set(sda=1, dt=20)


def drive(board, wave, until):
    i = 0
    scl = sda = 1
    for t in range(until):
        while i < len(wave.events) and wave.events[i][0] <= t:
            _, scl, sda = wave.events[i]
            i += 1
        oe = ((not scl) << 2) | ((not sda) << 3)
        board(t, 0, oe)


def test_i2c_target_register_write():
    target = I2cTarget(2, 3, 0x42, mode="fast")
    w = BitBangI2C()
    w.start(); w.byte(0x84); w.byte(0x07); w.byte(0x3C); w.stop()
    board = Board(target)
    drive(board, w, w.t + 200)
    assert target.regs[7] == 0x3C
    assert not board.errors(), board.errors()


def test_i2c_target_flags_fast_mode_violation():
    target = I2cTarget(2, 3, 0x42, mode="fast")
    w = BitBangI2C(half_low=20, half_high=10)    # 0.8 us low, 0.4 us high: too fast
    w.start(); w.byte(0x84); w.stop()
    board = Board(target)
    drive(board, w, w.t + 200)
    errs = board.errors()
    assert any("tLOW" in e for e in errs) and any("tHIGH" in e for e in errs)


def test_i2c_target_flags_a_clock_over_400_khz():
    """tLOW 1.32 us and tHIGH 0.64 us each meet Fast-mode, but the clock is 510 kHz
    (UM10204 rev. 7.0, Table 11: fSCL <= 400 kHz)."""
    target = I2cTarget(2, 3, 0x42, mode="fast")
    w = BitBangI2C(half_low=33, half_high=16)
    w.start(); w.byte(0x84); w.byte(0x07); w.stop()
    board = Board(target)
    drive(board, w, w.t + 200)
    errs = board.errors()
    assert any("fSCL" in e for e in errs), errs
    assert not any("tLOW" in e or "tHIGH" in e for e in errs), errs


def test_i2c_target_judges_a_late_controller_bit_by_note_3():
    """A controller bit 1.44 us into a 1.6 us low: set up 160 ns, past tSU;DAT (100 ns)
    but short of tSU;DAT + tr(max) = 400 ns, which at the shortest low is tVD;DAT 0.9 us.
    The same bit 1.6 us into a 3.2 us low the controller lengthened is fine (note [3])."""
    late = I2cTarget(2, 3, 0x42, mode="fast")
    w = BitBangI2C(half_low=40, data_at=36)
    w.start(); w.byte(0x84); w.byte(0x07); w.stop()
    board = Board(late)
    drive(board, w, w.t + 200)
    errs = board.errors()
    assert any("tVD;DAT" in e for e in errs) and not any("tSU;DAT " in e for e in errs), errs

    long_low = I2cTarget(2, 3, 0x42, mode="fast")
    w = BitBangI2C(half_low=80, data_at=40)
    w.start(); w.byte(0x84); w.byte(0x07); w.stop()
    board = Board(long_low)
    drive(board, w, w.t + 200)
    assert not board.errors(), board.errors()


class _ReadTarget:
    """A target that answers one current-address read with 0xAA at address 0x50,
    putting each data bit on SDA `delay` ticks after SCL falls; with `stretch` (ticks), it
    holds SCL low from the fall until that long after the bit."""

    def __init__(self, delay, stretch=None):
        self.delay, self.stretch = delay, stretch
        self.falls, self.pscl, self.psda = None, 1, 1
        self.sda_lo, self.at, self.next_lo, self.scl_until = False, None, False, -1

    def step(self, t, bus):
        scl, sda = (bus >> 2) & 1, (bus >> 3) & 1
        if scl and self.pscl and self.psda and not sda:
            self.falls = 0                                  # START
        if self.falls is not None and self.pscl and not scl:
            self.falls += 1
            k = self.falls                                  # fall 1 comes before bit 1
            if k == 9:
                self.sda_lo = True                          # ACK the address
            elif 10 <= k <= 17:
                self.at, self.next_lo = t + self.delay, not (0xAA >> (17 - k)) & 1
                if self.stretch is not None:
                    self.scl_until = t + self.delay + self.stretch
            elif k == 18:
                self.sda_lo = False                         # the controller's NACK
        if self.at is not None and t >= self.at:
            self.sda_lo, self.at = self.next_lo, None
        self.pscl, self.psda = scl, sda
        return ((1 << 3) if self.sda_lo else 0) | ((1 << 2) if t < self.scl_until else 0), 0

    def errors(self):
        return []


@pytest.mark.parametrize("delay,stretch,late", [(15, None, False), (30, None, True),
                                                (30, 12, False), (30, 5, True)])
def test_i2c_controller_judges_the_targets_data_valid_time(delay, stretch, late):
    """Fast-mode tVD;DAT is 0.9 us (22.5 ticks): with the controller letting SCL go at the
    shortest low, 1.3 us, a target bit 1.2 us after SCL falls is reported when the target
    leaves SCL alone, and 0.6 us is fine. A target that holds SCL low must let it go
    tr(max) + tSU;DAT = 400 ns after its bit (Table 11, note [4]): 480 ns is fine, 200 ns
    is reported."""
    ctl = I2cController(2, 3, [("cur", 0x50, 1)], mode="fast")
    board = Board(ctl, _ReadTarget(delay, stretch))
    for t in range(4000):
        board(t, 0, 0)
    assert ctl.done and ctl.results[0]["data"] == [0xAA], ctl.results
    errs = [e for e in ctl.violations if "tVD;DAT" in e]
    assert bool(errs) == late, ctl.violations


def _onewire_master_wave(device, segments, tick_ns=250.0):
    """Drive DQ (pin 1) from the chip's side through (us, level) segments; return the
    device's violations."""
    board, t = Board(device), 0
    for us, level in segments:
        for _ in range(round(us * 1000 / tick_ns)):
            board(t, 0, 0 if level else 1 << 1)
            t += 1
    return device.violations


def test_onewire_device_model_checks_the_masters_side_of_the_table():
    """DS18B20 19-7487 Rev 6, AC characteristics: a master at AN126's timing passes; one
    that waits 300 us after a reset (tRSTH >= 480), writes a 0 with 40 us of low (neither
    tLOW1 1-15 nor tLOW0 60-120) and starts a slot 46 us after the last (tSLOT >= 60,
    tREC >= 1) is reported for each."""
    from escmodels import OneWireDevice
    good = [(100, 1), (500, 0), (500, 1), (6, 0), (64, 1), (60, 0), (10, 1), (6, 0), (64, 1)]
    assert _onewire_master_wave(OneWireDevice(1, bytes(8), 250.0), good) == []
    bad = [(100, 1), (500, 0), (300, 1), (6, 0), (64, 1), (40, 0), (30, 1), (6, 0), (40, 1),
           (6, 0), (64, 1)]
    v = " | ".join(_onewire_master_wave(OneWireDevice(1, bytes(8), 250.0), bad))
    assert "tRSTH" in v and "neither" in v and "tSLOT" in v, v


class _OneWireDevice:
    """Answers a reset with presence (30 us after the release, 120 us), then pulls DQ low
    for `zero_us` after the fall of the first slot (a read: its 0) and `write_us` after
    the second (a write 1, where a device must leave the line alone)."""

    def __init__(self, zero_us, write_us, tick_ns=250.0):
        self.us = 1000 / tick_ns
        self.zero, self.write = zero_us, write_us
        self.prev, self.t_fall, self.slots, self.low_until = 1, None, -1, -1

    def step(self, t, bus):
        lv = (bus >> 1) & 1
        if not lv and self.prev and t >= self.low_until:
            self.t_fall = t
            if self.slots >= 0:
                self.slots += 1
                us = self.zero if self.slots == 1 else self.write if self.slots == 2 else 0
                self.low_until = t + round(us * self.us)
        if lv and not self.prev and self.t_fall is not None and t >= self.low_until:
            if t - self.t_fall >= 480 * self.us:          # a reset: presence
                self.low_until = t + round(150 * self.us)
                self.pres_from, self.slots = t + round(30 * self.us), 0
            self.t_fall = None
        self.prev = lv
        pres = self.slots == 0 and getattr(self, "pres_from", 1 << 60) <= t < self.low_until
        low = pres or (self.slots > 0 and t < self.low_until)
        return (1 << 1 if low else 0), 0

    def errors(self):
        return []


@pytest.mark.parametrize("zero_us,write_us,want", [(30, 0, None), (8, 0, "tRDV"),
                                                   (30, 20, "outside a read slot")])
def test_onewire_master_model_checks_the_devices_side_of_the_table(zero_us, write_us, want):
    """A device's 0 must stay on the line tRDV = 15 us from the slot's start, and it may
    not pull the line low in a write slot (DS18B20 19-7487 Rev 6)."""
    from escmodels import OneWireMaster

    def prog(mm):
        mm.results.append((yield from mm.reset()))
        mm.results.append((yield from mm.read_bit()))
        yield from mm.write_bit(1)
    mst = OneWireMaster(1, 250.0, prog)
    board = Board(mst, _OneWireDevice(zero_us, write_us))
    for t in range(8000):
        board(t, 0, 0)
    assert mst.done and mst.results[0] is True
    v = " | ".join(mst.violations)
    assert (want in v) if want else v == "", v


def _nec_drive(*devices, ticks):
    board = Board(*devices)
    for t in range(ticks):
        board(t, 0, 0)
    return board


def test_nec_source_model_into_receiver_model():
    """Remote model (carrier) -> receiver model, and through the TSOP model; the
    receiver flags an inaccurate transmitter, rejects one outside the decoder windows,
    a missing command inverse and a slot violation (400 ns ticks)."""
    from escmodels import NecReceiver, NecSource, Tsop, nec_raw
    slot = 270_000
    items = [(100, nec_raw(0x00, 0xFF)), (100 + slot, None), (100 + 2 * slot, 0xA55A1234)]
    rx = NecReceiver(0, tick_ns=400.0)
    env = NecReceiver(1, tick_ns=400.0, modulated=False, active_low=True)
    board = _nec_drive(NecSource(0, items, tick_ns=400.0, modulated=True), Tsop(0, 1, 400.0),
                       rx, env, ticks=3 * slot)
    assert rx.frames() == [(0x00, 0xFF), "R", (0x1234, 0x5A)] and not rx.violations
    assert env.frames() == rx.frames() and not env.violations
    assert [e.get("ext") for e in rx.events] == [False, None, True]
    assert not board.errors()

    off = NecReceiver(0, tick_ns=400.0)                 # 3% slow: decodes, but flagged
    _nec_drive(NecSource(0, items[:1], tick_ns=400.0, modulated=True, scale=1.03), off,
               ticks=200_000)
    assert off.frames() == [(0x00, 0xFF)] and any("nominal" in v for v in off.violations)

    far = NecReceiver(0, tick_ns=400.0)                 # 20% slow: leader outside 9 +/- 1.125 ms
    _nec_drive(NecSource(0, items[:1], tick_ns=400.0, modulated=True, scale=1.2), far,
               ticks=230_000)
    assert far.frames() == [] and far.violations

    bad = NecReceiver(0, tick_ns=400.0)                 # no inverse; second frame too soon
    _nec_drive(NecSource(0, [(100, nec_raw(1, 2) ^ (1 << 24)), (200_000, nec_raw(1, 2))],
                         tick_ns=400.0, modulated=True), bad, ticks=380_000)
    assert [e["ok"] for e in bad.events] == [False, True]
    assert any("inverse" in v for v in bad.violations) and any("slot" in v for v in bad.violations)
def _run_board(board, dev, limit=200_000):
    t = 0
    while not dev.done and t < limit:
        board(t, 0, 0)
        t += 1
    for _ in range(50):
        board(t, 0, 0)
        t += 1


def test_spi_controller_model_against_spi_target_model():
    """The SPI controller model and the (separately written) SPI target model agree in
    all four modes: bytes both ways, and no timing complaint from either side."""
    from escmodels import SpiTarget
    from escmodels.spi import SpiController
    for mode in range(4):
        tgt = SpiTarget(4, 5, 6, 7, mode=mode, reply=b"\x3C\xC3\x81")
        ctl = SpiController(4, 5, 6, 7, [([0xA5, 0x5A], [0x3C, 0xC3]), ([0xF0], [0x81])],
                            mode=mode, t_high=20, t_low=20, t_ho=0)
        board = Board(tgt, ctl)
        _run_board(board, ctl)
        assert tgt.frames == [[0xA5, 0x5A], [0xF0]], (mode, tgt.frames)
        assert ctl.rx == [[0x3C, 0xC3], [0x81]], (mode, ctl.rx)
        assert not board.errors(), (mode, board.errors())
    ctl = SpiController(4, 5, 6, 7, [([0x00], [0x55])], t_ho=0)   # a wrong expectation
    board = Board(SpiTarget(4, 5, 6, 7, mode=0, reply=b"\x3C"), ctl)
    _run_board(board, ctl)
    assert any("MISO 0x3c (8 bits), expected 0x55" in e for e in board.errors())


class _SpiWave:
    """A mode-0 SPI controller as a list of pin changes (SCK pin 4, MOSI 5, CS_n 7): two
    frames of 0xA5, each bit's rising edge `half` ticks after the falling one, MOSI moving
    to the next bit `hd` ticks after each rising edge, CS_n falling `css` ticks before the
    first edge and rising `csh` after the last, high `csd` ticks between the frames; with
    `pulse` = (cld, cle), one SCK pulse between the frames, cld ticks after CS_n rises and
    ending cle ticks before it falls."""

    def __init__(self, half=12, css=12, csh=24, csd=40, hd=12, pulse=None):
        bits = [(0xA5 >> (7 - k)) & 1 for k in range(8)]
        sck, mosi, cs, t = [(0, 0)], [(0, 1)], [(0, 1)], 20     # (tick, level) per pin
        for f in range(2):
            cs.append((t, 0))
            mosi.append((t, bits[0]))                    # bit 0 set up as CS_n falls
            r = t + css
            for k in range(8):
                sck += [(r, 1), (r + half, 0)]
                if k < 7:
                    mosi.append((r + hd, bits[k + 1]))
                r += 2 * half
            t = r - half + csh
            cs.append((t, 1))
            if f == 0 and pulse is not None:
                sck += [(t + pulse[0], 1), (t + csd - pulse[1], 0)]
            t += csd
        self.pins = [sorted(sck), sorted(mosi), sorted(cs)]
        self.done, self.end = False, t + 50

    def step(self, t, bus):
        sck, mosi, cs = ([v for u, v in p if u <= t][-1] for p in self.pins)
        self.done = t >= self.end
        hi = (sck << 4) | (mosi << 5) | (cs << 7)
        return 0xB0 & ~hi, hi

    def errors(self):
        return []


@pytest.mark.parametrize("wave, part, tick_ns, want", [
    ({}, "25xx020A", 10.0, None),
    ({"half": 9}, "25xx020A", 10.0, "tHI"),              # 90 ns high and low
    ({"css": 9}, "25xx020A", 10.0, "tCSS"),
    ({"csh": 19}, "25xx020A", 10.0, "tCSH"),
    ({"csd": 4}, "25xx020A", 10.0, "tCSD"),
    ({"hd": 3}, "25xx020A", 10.0, "tHD"),                # MOSI moves 30 ns after the edge
    ({"hd": 23}, "25xx020A", 10.0, "tSU"),               # ... and is set up 10 ns before the next
    ({"pulse": (10, 10)}, "25xx020A", 10.0, None),
    ({"pulse": (4, 10)}, "25xx020A", 10.0, "tCLD"),
    ({"pulse": (10, 4)}, "25xx020A", 10.0, "tCLE"),
    ({"half": 5, "hd": 5, "css": 5, "csh": 5, "csd": 50}, "W25Q80DV", 1.0, None),
    ({"half": 4, "hd": 4, "css": 5, "csh": 5, "csd": 50}, "W25Q80DV", 1.0, "SCK_period"),
])
def test_spi_target_model_holds_the_controller_to_the_parts_ac_table(wave, part, tick_ns, want):
    """Each limit of the part's AC table (25AA020A/25LC020A DS20001833H Table 1-2 at
    2.5-4.5 V; W25Q80DV Revision H 9.6), broken alone by a controller that is otherwise
    legal, is reported by name; the legal controller reads both bytes with no report (8 ns
    periods break only the W25Q80DV's 104 MHz: its 4 ns high and low are met)."""
    from escmodels import SpiTarget
    tgt = SpiTarget(4, 5, 6, 7, mode=0, tick_ns=tick_ns, part=part)
    ctl = _SpiWave(**wave)
    board = Board(tgt, ctl)
    _run_board(board, ctl)
    assert tgt.frames == [[0xA5], [0xA5]], tgt.frames
    names = {v.split(", under ")[1].split()[0] for v in tgt.violations if ", under " in v}
    also = {"tHI": {"tLO", "SCK_period"}}.get(want, set())     # a 180 ns period too
    assert names == (set() if want is None else {want} | also), tgt.violations


class _WsWave:
    """A WS2812 driver on pin 0 as (high_ns, low_ns) pairs at 10 ns ticks: 0xA50F3C as 0s of
    (320, 950) and 1s of (640, 640), the last bit's low being the latch, `latch_ns`; `edit`
    replaces pairs by bit index; `again` sends the frame a second time after the latch."""

    def __init__(self, edit=None, latch_ns=300_000, again=False):
        bits = [(0xA50F3C >> (23 - k)) & 1 for k in range(24)]
        pairs = [(640, 640) if b else (320, 950) for b in bits]
        for k, v in (edit or {}).items():
            pairs[k] = v
        pairs[-1] = (pairs[-1][0], latch_ns)
        if again:
            pairs += [(640, 640) if b else (320, 950) for b in bits]
            pairs[-1] = (pairs[-1][0], 300_000)
        self.edges, t = [], 100
        for h, lo in pairs:
            self.edges += [(t, 1), (t + h // 10, 0)]
            t += (h + lo) // 10
        self.done, self.end = False, t

    def step(self, t, bus):
        lvl = [v for u, v in self.edges if u <= t]
        self.done = t >= self.end
        return (0, 1) if lvl and lvl[-1] else (1, 0)

    def errors(self):
        return []


@pytest.mark.parametrize("wave, table, frames, want", [
    ({}, "V5", [[0xA50F3C]], None),
    ({"edit": {3: (400, 870)}}, "V5", [], "neither T0H"),            # T0H 400 > 380
    ({"edit": {0: (640, 550)}}, "V5", [[0xA50F3C]], "outside T1L"),  # T1L 550 < 580
    ({"edit": {1: (320, 1050)}}, "V5", [[0xA50F3C]], "outside T0L"),  # T0L 1050 > 1000
    ({"edit": {4: (320, 50_000)}}, "V5", [[0xA50F3C]], "short of RES"),  # 50 us: neither
    ({"latch_ns": 200_000}, "V5", [], None),                          # never latched
    ({"latch_ns": 200_000, "again": True}, "V5", [[0xA50F3C, 0xA50F3C]], "short of RES"),
    ({}, "2013", [], "neither T0H"),                                  # 640 ns: under 2013's 650
])
def test_ws2812_decoder_holds_the_driver_to_the_table(wave, table, frames, want):
    """Each code's high and low against WorldSemi's current WS2812B table (V5 to V6: T0H
    220-380 ns, T1H, T0L and T1L 580-1000 ns, RES > 280 us) or the 2013 one: a high outside
    both windows, a low outside its code's window and short of RES, and a frame whose line
    was low for less than RES (it never latches, or runs into the next frame) are caught;
    a 320 / 640 ns driver that passes the current table fails the 2013 one."""
    from escmodels import Ws2812Decoder
    dec = Ws2812Decoder(0, tick_ns=10.0, table=table)
    drv = _WsWave(**wave)
    board = Board(dec, drv)
    _run_board(board, drv)
    dec.finish()
    assert [f for f in dec.frames if f] == frames, dec.frames     # a dropped bit empties it
    if want is None:
        assert not dec.violations, dec.violations
    else:
        assert any(want in v for v in dec.violations), dec.violations


class _DmxWave:
    """A DMX512 transmitter on pin 0 at 0.1 us ticks: two packets, each a break, a mark
    after break, `slots` slots of 0x5A and a mark before the next break, in microseconds;
    `bit` is the bit time, `low_stop` drives slot 1's second stop bit low (then high)."""

    def __init__(self, brk=100.0, mab=12.0, bit=4.0, slots=3, mbb=1000.0, low_stop=False):
        runs = [(1, 50.0)]                                   # (level, us)
        for _ in range(2):
            runs += [(0, brk), (1, mab)]
            for s in range(slots):
                bits = [0] + [(0x5A >> k) & 1 for k in range(8)] + [1, 1]
                if low_stop and s == 1:
                    bits[10] = 0
                runs += [(b, bit) for b in bits]
                if low_stop and s == 1:
                    runs.append((1, 8.0))
            runs.append((1, mbb))
        self.edges, t = [], 0
        for v, us in runs:
            self.edges.append((t, v))
            t += round(us * 10)
        self.done, self.end = False, t

    def step(self, t, bus):
        while len(self.edges) > 1 and self.edges[1][0] <= t:
            self.edges.pop(0)
        self.done = t >= self.end
        return (0, 1) if self.edges[0][1] else (1, 0)

    def errors(self):
        return []


@pytest.mark.parametrize("wave, table, want", [
    ({}, "tx", None),
    ({"brk": 90}, "tx", "break 90.00 us, under 92"),
    ({"brk": 90}, "rx", None),                                 # a receiver must take 88 us
    ({"mab": 11}, "tx", "mark after break 11.00 us, under 12"),
    ({"bit": 3.8}, "tx", "bit time"),
    ({"mbb": 700}, "tx", "break to break"),                    # 954 us between breaks
    ({"low_stop": True}, "tx", "framing error"),
    ({"slots": 514, "mbb": 20}, "tx", "more than 513"),
])
def test_dmx_receiver_holds_the_transmitter_to_e111(wave, table, want):
    """ANSI E1.11-2024 Table 6 (a transmitter's output) and Table 7 (what a receiver
    takes): each limit broken alone is reported, citing its table, and a legal stream is
    decoded with no report. A framing error discards that slot and every later one of the
    packet (clause 9.1)."""
    from escmodels import DmxRx
    rx = DmxRx(0, clock_hz=10e6, table=table)
    tx = _DmxWave(**wave)
    board = Board(rx, tx)
    _run_board(board, tx, limit=2_000_000)
    if want is None:
        assert not rx.violations, rx.violations
        assert rx.packets and rx.packets[0]["slots"] == [0x5A] * 3
    else:
        assert any(want in v for v in rx.violations), rx.violations
    if wave.get("low_stop"):
        assert rx.packets[0]["slots"] == [0x5A], rx.packets[0]["slots"]   # slots 1, 2 dropped


def test_dmx_receiver_break_must_end_within_a_second():
    """E1.11-2024 Table 7 gives a receiver's BREAK a maximum, under 1 s (new since 2008);
    Table 6 gives a transmitter's none. At 10 us ticks, a 1.1 s low then a mark."""
    from escmodels import DmxRx

    class Long:
        done = False

        def step(self, t, bus):
            self.done = t > 120_000
            return (1, 0) if 10 <= t < 110_010 else (0, 1)

        def errors(self):
            return []

    for table, caught in (("rx", True), ("tx", False)):
        rx, tx = DmxRx(0, clock_hz=1e5, table=table), Long()
        _run_board(Board(rx, tx), tx, limit=200_000)
        assert any("not under 1 s" in v for v in rx.violations) == caught, (table, rx.violations)


def test_spi_controller_model_flags_miso_timing():
    """A target whose MISO moves around the sampling edges is flagged."""
    from escmodels import Device
    from escmodels.spi import SpiController

    class Jitter(Device):
        def step(self, t, bus):
            return (1 << 6, 0) if (t // 7) % 2 else (0, 1 << 6)

    ctl = SpiController(4, 5, 6, 7, [([0x00, 0x00], None)], t_high=32, t_low=32)
    board = Board(Jitter(), ctl)
    _run_board(board, ctl)
    assert any("MISO not held" in e for e in board.errors())


@pytest.mark.parametrize("ident, data, rtr, ext", [
    (0x123, b"\x11\x22\x33", 0, False), (0x123, b"\x00" * 4, 1, False),
    (0x1ABCDE01, b"\xA5\x5A", 0, True), (0x1ABCDE01, b"\x00" * 3, 1, True)])
def test_can_receiver_reads_data_and_remote_frames_both_formats(ident, data, rtr, ext):
    """CanBus decodes what encode_frame sends: a remote frame has a DLC and no data field
    (it once read the DLC as a data length), and an extended frame's identifier, RTR and
    DLC sit after the 18-bit extension (it once read every extended frame as remote)."""
    from escmodels import CanBus
    from escmodels.can import encode_frame
    bit = 20
    bus = CanBus(0, 1, bit)
    levels = [1] * 12 + encode_frame(ident, data, ack=False, rtr=rtr, ext=ext) + [1] * 3
    for t in range(len(levels) * bit):
        bus.step(t, levels[t // bit] << 0)
    assert not bus.violations, bus.violations
    [f] = bus.frames
    assert (f["id"], f["rtr"], f["ide"], f["dlc"]) == (ident, rtr, int(ext), len(data))
    assert f["data"] == ([] if rtr else list(data)) and f["crc_ok"] and f["ack_seen"]


CAN_PAIR = [(0x5A3, b"\x00\xFF\x81\x7E\x01\x80\x55\xAA", False), (0x1ABCDE01, b"\xC3\x3C", True)]


def _can_send(bus, period, gap, lead=12):
    """Drives the bus model's TXD with CAN_PAIR: `lead` idle bits, the first frame (through
    its end of frame), `gap` recessive bits, the second; bits of `period` ticks."""
    from escmodels.can import encode_frame
    (i0, d0, e0), (i1, d1, e1) = CAN_PAIR
    levels = ([1] * lead + encode_frame(i0, d0, ack=False, ext=e0) + [1] * gap
              + encode_frame(i1, d1, ack=False, ext=e1) + [1] * 4)
    for t in range(int(len(levels) * period)):
        bus.step(t, levels[int(t / period)])
    return [(f["id"], bytes(f["data"])) for f in bus.frames if f["crc_ok"]]


@pytest.mark.parametrize("gap", [0, 1, 2, 3, 6])
def test_can_receiver_takes_a_frame_after_three_bits_of_intermission(gap):
    """Bosch CAN 2.0 part B 3.2.5: three recessive bits of intermission follow a frame; a
    pending frame starts in the first bit after them, and a dominant bit sampled in the
    third is a start of frame. One in the first or second is an overload condition (3.2.4):
    a sender that starts a frame there is reported. (The model once waited 11 recessive
    bits after every frame, so it would not read a frame sent at three; 11 is for bus
    integration only.) A 43.5-tick bit: the model samples fractional bits too."""
    from escmodels import CanBus
    bus = CanBus(0, 1, 43.5)
    got = _can_send(bus, 43.5, gap)
    if gap >= 2:
        assert not bus.violations, bus.violations
        assert got == [(i, d) for i, d, _ in CAN_PAIR]
    else:
        assert any(f"bit {gap + 1} of intermission" in v for v in bus.violations), bus.violations


@pytest.mark.parametrize("rate", [-0.015, 0.015])
def test_can_receiver_resynchronises_to_a_sender_inside_the_tolerance(rate):
    """A sender 1.5% fast or slow, inside the 1.587% the default timing allows (Bosch's SLIO
    bit, 1 + 1 + 4 + 4 quanta, jump width 4; Hartwich and Bassemir's two conditions): both
    frames read at three bits of intermission, and the rate measured within 0.05%. Over the
    first frame's 120-odd bits the drift is nearly two bits, so only resynchronisation reads
    it: with resynchronisation switched off (the control) the frames are lost."""
    from escmodels import CanBus
    bus = CanBus(0, 1, 50, rate_tol=0.016)
    assert _can_send(bus, 50 / (1 + rate), 3) == [(i, d) for i, d, _ in CAN_PAIR]
    assert not bus.violations, bus.violations
    assert all(abs(f["rate_err"] - rate) < 0.0005 for f in bus.frames)
    ctl = CanBus(0, 1, 50, rate_tol=0.016)
    ctl._resync = lambda t: None
    assert _can_send(ctl, 50 / (1 + rate), 3) != [(i, d) for i, d, _ in CAN_PAIR]


@pytest.mark.parametrize("rate", [-0.025, 0.025])
def test_can_receiver_reports_a_sender_off_by_more_than_its_timing_allows(rate):
    """A sender 2.5% off is beyond the 1.587% the default timing allows: reported, whether or
    not its frames happen to decode."""
    from escmodels import CanBus
    bus = CanBus(0, 1, 50)
    _can_send(bus, 50 / (1 + rate), 3)
    assert any("bit rate" in v for v in bus.violations), bus.violations


def test_can_tolerance_is_hartwich_and_bassemirs():
    """Their section 4: Prop_Seg 1 and Phase_Seg1 = Phase_Seg2 = SJW = 4 gives the largest
    tolerance, 1.58% (4 / 252, condition I); with SJW 1 condition II rules (1 / 200)."""
    from escmodels.can import can_tolerance
    assert can_tolerance(1, 4, 4, 4) == 4 / 252 and 0.0158 < 4 / 252 < 0.0159
    assert can_tolerance(1, 4, 4, 1) == 1 / 200


LIN_BIT = 1e9 / 19200 / 100           # 520.83 ticks: 19,200 baud at a 0.1 us tick


def _lin_frame(ident=0x2C, data=(0x12, 0x34, 0x56), brk=13.0, delim=1.0, spaces=(),
               hscale=1.0, rscale=1.0):
    """LinReceiver's verdict on one frame on a synthetic bus at 19,200 baud (0.1 us ticks):
    `brk` and `delim` in nominal bits (rounded up to whole ticks, as a transmitter would),
    `spaces[i]` recessive bits before the i-th byte after the sync byte (0: before the
    identifier; 1: the response space), and the header's and the response's bit times
    scaled by `hscale` and `rscale`."""
    import math
    from escmodels import LinReceiver
    from escmodels.lin import checksum, pid
    p = pid(ident)
    segs = [(1, 5 * LIN_BIT), (0, math.ceil(brk * LIN_BIT)), (1, math.ceil(delim * LIN_BIT))]
    body = [p] + list(data) + [checksum(data, p)]
    for i, byte in enumerate([0x55] + body):
        b = LIN_BIT * (hscale if i < 2 else rscale)
        if i:
            segs.append((1, (spaces[i - 1] if i - 1 < len(spaces) else 0) * LIN_BIT))
        segs += [(v, b) for v in [0] + [(byte >> k) & 1 for k in range(8)] + [1]]
    segs.append((1, 20 * LIN_BIT))
    rx = LinReceiver(0, tick_ns=100)
    t, edge = 0, 0.0
    for v, d in segs:
        edge += d
        while t < edge:
            rx.step(t, v)
            t += 1
    rx.finish()
    return rx


def test_lin_receiver_reads_a_frame_with_long_spaces_inside_the_maximum():
    """LIN 2.2A 2.3.2: spaces may be any length that keeps the header within 1.4 x 34 bits
    and the response within 1.4 x 10 (N + 1). A 10-bit space before the identifier (header
    44 bits of 47.6) and 5-bit spaces in a three-byte response (55 of 56) are inside both:
    the frame is read, nothing reported. (The model once ended a frame at 4 bit times of
    quiet.)"""
    rx = _lin_frame(spaces=(10, 5, 5, 5, 0))
    assert not rx.violations, rx.violations
    assert [(f["id"], f["data"]) for f in rx.frames] == [(0x2C, [0x12, 0x34, 0x56])]


@pytest.mark.parametrize("kw, what", [
    ({"spaces": (14,)}, "header"), ({"spaces": (0, 6, 5, 5, 1)}, "response"),
    ({"brk": 12.9}, "break"), ({"delim": 0.95}, "delimiter"),
    ({"hscale": 1 / 0.993}, "commander's bit rate"), ({"rscale": 1 / 1.007}, "response bit rate")])
def test_lin_receiver_reports_each_limit_of_lin_2_2a(kw, what):
    """Each limit broken once: a header over 1.4 x 34 bits, a response over 1.4 x 40, a
    break short of 13 nominal bits and a delimiter short of one (2.3.1.1), and a commander,
    then a publisher, 0.7% off nominal (6.3: 0.5% for a commander)."""
    rx = _lin_frame(**kw)
    assert any(what in v for v in rx.violations), rx.violations


def test_lin_receiver_allows_a_responder_its_1_5_percent():
    """6.3: a responder that does not synchronise may be 1.5% off nominal (FTOL_RES_SLAVE):
    with response_tol set for it, a response 1.4% fast passes and one 1.7% fast does not."""
    from escmodels import LinReceiver
    for rate, bad in ((0.014, False), (0.017, True)):
        rx = _lin_frame(rscale=1 / (1 + rate))
        rx2 = LinReceiver(0, tick_ns=100, response_tol=0.015)
        rx2.levels = rx.levels
        rx2.finish()
        assert any("response bit rate" in v for v in rx2.violations) == bad, rx2.violations


CEC_MS = 2500                         # ticks per ms at 400 ns


def _cec_bus(devices, ms):
    from escmodels import Board
    board = Board(*devices, record=False)
    for t in range(int(ms * CEC_MS)):
        board(t, 0, 0)
    return board


@pytest.mark.parametrize("gap, bad", [(3.0, True), (5.5, False)])
def test_cec_model_checks_a_new_initiators_signal_free_time(gap, bad):
    """HDMI 1.3 CEC Table 4: a new initiator waits at least 5 bit periods from the start of
    the previous frame's final bit. Device 2 starts its frame 3 bit periods after device
    1's (reported by an observer) or 5.5 (not)."""
    from escmodels import CecDevice
    a = CecDevice(0, 1, tick_ns=400.0, send=[(0, [0x10, 0x8F])])
    tv = CecDevice(0, 0, tick_ns=400.0)
    start = 12 * CEC_MS + 1                              # a: after 5 free bit periods
    final = start + round((4.5 + 19 * 2.4) * CEC_MS)
    b = CecDevice(0, 2, tick_ns=400.0, send=[(0, [0x20, 0x8F])],
                  force_start=final + round(gap * 2.4 * CEC_MS))
    obs = CecDevice(0, 5, tick_ns=400.0)
    _cec_bus([a, tv, b, obs], 140)
    assert [f["bytes"] for f in obs.frames] == [[0x10, 0x8F], [0x20, 0x8F]], obs.frames
    assert any("for a new initiator" in v for v in obs.violations) == bad, obs.violations


@pytest.mark.parametrize("retries, bad", [(6, True), (5, False)])
def test_cec_model_reports_more_than_five_retransmissions(retries, bad):
    """HDMI 1.3 CEC 7.1: a frame may be retransmitted up to 5 times. An initiator that keeps
    sending a frame nobody acknowledges 6 times more is reported; 5 is not."""
    from escmodels import CecDevice
    a = CecDevice(0, 1, tick_ns=400.0, send=[(0, [0x18])], retries=retries)
    obs = CecDevice(0, 5, tick_ns=400.0)
    _cec_bus([a, obs], 40 * (retries + 2))
    assert len(obs.frames) == retries + 1
    assert any("more than 5 times" in v for v in obs.violations) == bad, obs.violations
    assert not any("signal free time" in v for v in obs.violations), obs.violations


def test_cec_model_tells_lost_arbitration_from_an_error():
    """HDMI 1.3 CEC 9 and 7.1: a 0 sampled for a 1 in the initiator address is lost
    arbitration; later it is an error, retried after the short free time. Device 4 loses to
    the TV (0) at its second bit; device 1, sending to the TV, meets a 3.6 ms low (another
    follower's error notification) in its second block."""
    from escmodels import CecDevice
    from escmodels.board import Device

    class Notify(Device):                 # low 3.6 ms from 0.7 ms into the 15th bit (a 1)
        def __init__(self):
            self.prev, self.k, self.win = 1, 0, None

        def step(self, t, bus):
            v = bus & 1
            if self.prev == 1 and v == 0:
                self.k += 1
                if self.k == 15 and self.win is None:
                    self.win = (t + round(0.7 * CEC_MS), t + round(4.3 * CEC_MS))
            self.prev = v
            return (1 if self.win and self.win[0] <= t < self.win[1] else 0), 0

    tv = CecDevice(0, 0, tick_ns=400.0, send=[(0, [0x05, 0x8F])], retries=0)
    four = CecDevice(0, 4, tick_ns=400.0, send=[(0, [0x40, 0x8F])], retries=0)
    _cec_bus([tv, four], 120)
    assert four.results[0][0] == "lost" and tv.results[0][0] == "nack"
    one = CecDevice(0, 1, tick_ns=400.0, send=[(0, [0x10, 0x9E, 0x05])])
    tv2 = CecDevice(0, 0, tick_ns=400.0, notify_errors=False)
    _cec_bus([one, tv2, Notify()], 250)
    assert one.results == [("ack", one.results[0][1])] and tv2.notifications
    assert [f["bytes"] for f in tv2.frames] == [[0x10], [0x10, 0x9E, 0x05]]


@pytest.mark.parametrize("notify", [True, False])
def test_cec_model_notifies_a_line_error_or_reports_none_did(notify):
    """HDMI 1.3 CEC 7.4: a follower that sees a period between falling edges under 2.05 ms
    notifies it with a 3.36-3.84 ms low. With notification on, the model does (3.6 ms);
    with every follower's notification off, the model reports that none was given."""
    from escmodels import CecDevice
    from escmodels.board import Device

    class Glitcher(Device):               # start bit, then 1 bits; the 3rd followed at 1.5 ms
        def __init__(self):
            t, self.low = 10 * CEC_MS, []
            self.low.append((t, t + round(3.7 * CEC_MS)))
            t += round(4.5 * CEC_MS)
            for k in range(3):
                self.low.append((t, t + round(0.6 * CEC_MS)))
                t += round(2.4 * CEC_MS) if k < 2 else round(1.5 * CEC_MS)
            self.low.append((t, t + round(0.6 * CEC_MS)))
            self.edge = t

        def step(self, t, bus):
            return (1 if any(a <= t < b for a, b in self.low) else 0), 0

    g = Glitcher()
    rx = CecDevice(0, 5, tick_ns=400.0, notify_errors=notify)
    lows = []

    class Watch(Device):
        def __init__(self):
            self.prev, self.fall = 1, None

        def step(self, t, bus):
            v = bus & 1
            if v != self.prev:
                if v == 0:
                    self.fall = t
                else:
                    lows.append((self.fall, t))
            self.prev = v
            return 0, 0

    _cec_bus([g, rx, Watch()], 40)
    low = next(b - a for a, b in lows if 0 <= a - g.edge <= 1) / CEC_MS   # the bus lags a tick
    if notify:
        assert 3.36 <= low <= 3.84 and rx.notifications and not any("no follower" in v for v in rx.violations)
    else:
        assert low < 1 and any("no follower notified" in v for v in rx.violations), rx.violations


DALI_MS = 2500                        # ticks per ms at 400 ns


def _dali_answer(frame, settle_ms, half_us=416.67, double_us=None, byte=0x55):
    """A controller model sends `frame` at 1 ms; a stand-in control gear answers `byte`
    `settle_ms` after the frame's last edge, its half bits `half_us` long and its double
    half bits `double_us` (2 x half_us). Returns the controller."""
    from escmodels import DaliController
    from escmodels.board import Device
    from escmodels.dali import manchester
    te = 1e6 / 2400 * DALI_MS / 1000
    t0 = DALI_MS
    last = t0 + (33 if frame & 1 else 34) * te           # a 1 ends on its mid-bit edge
    halves = manchester([(byte >> (7 - i)) & 1 for i in range(8)])
    runs = []
    for v in halves:
        if runs and runs[-1][0] == v:
            runs[-1][1] += 1
        else:
            runs.append([v, 1])
    lows, t = [], last + settle_ms * DALI_MS
    for v, n in runs:
        w = (half_us if n == 1 else (double_us or 2 * half_us)) * DALI_MS / 1000
        if v == 0:
            lows.append((round(t), round(t + w)))
        t += w

    class Gear(Device):
        def step(self, t, bus):
            return (1 if any(a <= t < b for a, b in lows) else 0), 0

    ctl = DaliController(0, [(t0, frame)], tick_ns=400.0)
    _cec_bus([ctl, Gear()], 40)
    return ctl


@pytest.mark.parametrize("half, double, bad", [(416.67, None, False), (370.0, None, False), (463.0, None, False),
                                               (470.0, None, True), (360.0, None, True),
                                               (416.67, 940.0, True), (416.67, 730.0, True)])
def test_dali_model_holds_a_backward_frame_to_the_transmitter_bit_timing(half, double, bad):
    """IEC 62386-101 ed. 2.1's single-master transmitter bit timing, as Renesas R01AN5396
    reproduces it: half bit 366.7 to 466.7 us, double half bit 733.3 to 933.3 us. A gear
    11% slow or fast is inside and decoded (the old model's grid of 0.1 Te from the start
    reported it); one with a half bit or a double half bit outside is reported."""
    ctl = _dali_answer(0x0191, 7.5, half, double)
    assert ctl.answers[0][0] == 0x55
    assert any("backward frame interval" in v for v in ctl.violations) == bad, ctl.violations


@pytest.mark.parametrize("frame, settle, bad", [(0x0191, 10.4, False), (0x0191, 10.7, True), (0x01A0, 10.7, True),
                                                (0x0191, 5.6, False), (0x01A0, 5.4, True)])
def test_dali_model_counts_the_settling_time_from_the_last_edge(frame, settle, bad):
    """The backward frame starts 5.5 to 10.5 ms "from the start of stop condition
    measurement", the forward frame's last edge: for a frame ending in a 1 its mid-bit
    edge, half a bit before the frame's end (the old model counted from the end, so an
    answer 10.7 ms after 0x0191's last edge passed)."""
    ctl = _dali_answer(frame, settle)
    assert abs(ctl.answers[0][1] - settle) < 0.01
    assert any("settling time" in v for v in ctl.violations) == bad, ctl.violations


def _ps2_frames(t1s, us=25):
    """A PS/2 device's frames on CLK (bit 0) and DATA (bit 1), as (tick, bus) changes:
    one frame of 0x1C per entry of t1s, the start bit's T1 (DATA fall to the first CLK
    fall) in us as given, every other bit T1 = 20, CLK low and high 40 us, 200 us apart."""
    out, t, clk, data = [(0, 3)], 1000, 1, 1
    for t1 in t1s:
        bits = [0] + [(0x1C >> i) & 1 for i in range(8)] + [0, 1]     # 0x1C: odd as it is
        for i, b in enumerate(bits):
            data = b
            out.append((t, clk | data << 1))
            t += (t1 if i == 0 else 20) * us
            clk = 0
            out.append((t, clk | data << 1))
            t += 40 * us
            clk = 1
            out.append((t, clk | data << 1))
            t += 20 * us
        t += 200 * us
    return out


@pytest.mark.parametrize("t1s, bad", [((20, 20), False), ((25, 25), False), ((30, 20), True),
                                      ((20, 30), True), ((4, 20), True)])
def test_ps2_host_model_holds_the_start_bit_to_t1(t1s, bad):
    """IBM 84F9735 Figure 8 draws T1, 5 to 25 us, from the start bit's DATA fall to the
    first CLK fall as from every other bit's change. The model checked the start bit's
    maximum only after a previous frame's clock; now the first frame's too."""
    from escmodels import Ps2Host
    h = Ps2Host(0, 1)
    for t, v in _ps2_frames(t1s):
        h.step(t, v)
    assert h.bytes == [0x1C, 0x1C]
    assert any("DATA to CLK fall" in v or "before the falling edge" in v
               for v in h.violations) == bad, h.violations


def _usb_device_wave(bits, *, period=16, eop=32, tail=16, end="J", gap=75,
                     early_edge=0, skew=0, raw=False, drive_after_j=False, exchange=None):
    from escmodels import usb

    def raw_exchange(h):
        yield "send", usb.line(usb.token("IN", 0, 0))
        return (yield from usb.listen(h))

    h = usb.UsbHost()
    h.start(exchange or raw_exchange)
    for t in range(3500):
        h(t, 0, 0)
        if h._listen is not None:
            break
    assert h._listen is not None
    start = h._host_eop_j + gap
    symbols = usb.nrzi(bits if raw else usb.stuff(bits))
    edges = [start + round(i * period) for i in range(len(symbols) + 1)]
    edges[3] += early_edge
    edges[-1] += skew
    pins = {usb.K: 1, usb.J: 2, usb.SE0: 0, "1": 3}
    waveform = {t: pins[s] for s, a, b in zip(symbols, edges, edges[1:]) for t in range(a, b)}
    j = edges[-1] + eop
    waveform.update(dict.fromkeys(range(edges[-1], j), 0))
    waveform.update(dict.fromkeys(range(j, j + tail), pins[end]))
    if drive_after_j:
        waveform[j + tail] = pins[usb.K]
    for t in range(h._t + 1, max(j + tail + 10, start + 114 * h.p + 1)):
        h(t, waveform.get(t, 0), 3 if t in waveform else 0)
    return h


@pytest.mark.parametrize("kw, error", [
    ({"eop": 29}, "SE0 lasted"), ({"eop": 30}, ""), ({"eop": 36}, ""),
    ({"eop": 37}, "SE0 lasted"), ({"end": "K"}, "return to J"),
    ({"tail": 0}, "before driving EOP J"), ({"tail": 15}, "drove J for"),
    ({"tail": 17}, "drove J for"), ({"drive_after_j": True}, "kept driving after EOP J"),
    ({"gap": 31}, "turnaround"),
    ({"gap": 32}, ""), ({"gap": 104}, ""), ({"gap": 105}, "turnaround"),
    ({"period": 17}, "rate or differential jitter"), ({"early_edge": 2}, "differential jitter"),
    ({"skew": -2}, "differential-to-SE0 skew"), ({"skew": 3}, "differential-to-SE0 skew"),
    ({"eop": 0}, "did not end"),
])
def test_usb_host_checks_function_pin_timing(kw, error):
    from escmodels import usb

    h = _usb_device_wave(usb.handshake("NAK"), **kw)
    if error:
        assert any(error in m for m in h.errors), h.errors
    else:
        assert h.errors == [] and h.result.packet.name == "NAK"


@pytest.mark.parametrize("kind, error", [
    ("short sync", "sync"), ("long ACK", "handshake is not 8 bits"), ("bad PID", "invalid device PID"),
    ("bad CRC", "invalid length or CRC"), ("missing stuff", "missing final stuff bit"),
])
def test_usb_host_checks_source_packet_framing(kind, error):
    from escmodels import usb

    ack = usb.handshake("ACK")
    if kind == "short sync":
        bits = ack[2:]
    elif kind == "long ACK":
        bits = ack + [0] * 8
    elif kind == "bad PID":
        bits = ack[:-1] + [0]
    elif kind == "bad CRC":
        data = usb.data_packet("DATA1", b"test")
        bits = data[:-1] + [1 - data[-1]]
    else:
        bits = usb.stuff(usb.handshake("NAK") + [0] + [1] * 6)[:-1]
    h = _usb_device_wave(bits, raw=kind == "missing stuff")
    assert any(error in m for m in h.errors), h.errors


@pytest.mark.parametrize("transaction", ["in", "setup", "out"])
def test_usb_transaction_discards_malformed_reply(transaction):
    from escmodels import usb

    def exchange(h):
        if transaction == "in":
            return (yield from usb.in_txn(h, 0, 0))
        if transaction == "setup":
            return (yield from usb.setup_txn(h, 0, bytes(8)))
        return (yield from usb.out_txn(h, 0, 0, b"", "DATA1"))

    if transaction == "in":
        bits = usb.data_packet("DATA1", b"test")
        bits[-1] ^= 1
        expected = "DATA1"
    else:
        bits = usb.handshake("ACK") + [0] * 8
        expected = "ACK"
    h = _usb_device_wave(bits, exchange=exchange)
    assert h.done and h.result is None
    assert len(h.replies) == 1 and h.replies[0].packet.name == expected
    assert h.replies[0].packet.error and h.errors
    assert not any(source == "host" and name == "ACK" for _, source, name in h.log)


def test_usb_host_gaps_and_timeout_start_at_the_se0_to_j_edge():
    from escmodels import usb

    def exchange(h):
        yield from usb.send(h, usb.token("SETUP", 0, 0), "SETUP")
        yield from usb.send(h, usb.data_packet("DATA0", bytes(8)), "DATA0")
        assert (yield from usb.listen(h)) is None
        return h._t

    h = usb.UsbHost()
    h.start(exchange)
    for t in range(3500):
        h(t, 0, 0)
        if h.done:
            break
    edges = [i for i, (a, b) in enumerate(zip(h.states, h.states[1:]), 1)
             if a == usb.SE0 and b == usb.J]
    assert len(edges) == 2
    assert h.log[1][0] - edges[0] == 32
    assert h.result - edges[-1] == 288


def test_usb_host_listens_after_a_malformed_request_with_no_eop_j():
    from escmodels import usb

    def exchange(h):
        packet = usb.line(usb.token("IN", 0, 0))
        yield "send", packet
        yield "send", packet[:-1] + [usb.K]
        start = h._t
        assert (yield from usb.listen(h)) is None
        return h._t - start

    h = usb.UsbHost()
    h.start(exchange)
    for t in range(2000):
        h(t, 0, 0)
        if h.done:
            break
    assert h.done and h.result == 18 * h.p


class _SdPins:
    def __init__(self, **options):
        from escmodels.sdcard import SdCardSpi

        self.card = SdCardSpi(0, 1, 2, 3, tick_ns=40, **options)
        self.tick, self.cs = 0, 1

    def _step(self, sck, mosi):
        low, _ = self.card.step(self.tick, sck | (mosi << 1) | (self.cs << 3))
        return int(not (low & 4))

    def select(self, selected):
        self.cs = int(not selected)
        self._step(0, 1)
        self.tick += 100

    def bits(self, bits, period=63):
        out = []
        for bit in bits:
            self._step(0, bit)
            self.tick += period // 2
            out.append(self._step(1, bit))
            self.tick += period - period // 2
            self._step(0, bit)
        return out

    def xfer(self, data, period=63):
        out = self.bits(((b >> k) & 1 for b in data for k in range(7, -1, -1)), period)
        return bytes(sum(out[i + k] << (7 - k) for k in range(8)) for i in range(0, len(out), 8))

    def command(self, idx, arg=0, *, bad_crc=False, extra=0, deselect=True):
        from escmodels.sdcard import crc7

        frame = bytes([0x40 | idx]) + arg.to_bytes(4, "big")
        crc = (crc7(frame) << 1 | 1) ^ (2 if bad_crc else 0)
        self.select(True)
        self.xfer(frame + bytes([crc]))
        if deselect:
            answer = self.xfer(b"\xff" * (self.card.ncr + 1 + extra))
            self.select(False)
            return answer[self.card.ncr:]


@pytest.mark.parametrize("clocks, rejected", [(73, True), (74, False)])
def test_sd_card_requires_the_startup_clocks_before_cmd0(clocks, rejected):
    pins = _SdPins(ncr=0)
    pins.bits([1] * clocks)
    assert pins.command(0) == b"\x01"
    assert any("startup clocks" in e for e in pins.card.errors()) == rejected


def test_sd_card_boot_judge_requires_cmd0_before_other_commands():
    pins = _SdPins(ncr=0)
    pins.bits([1] * 74)
    assert pins.command(8, 0x1AA) == b"\xFF"
    assert pins.card.errors() == ["CMD8 before CMD0"]


@pytest.mark.parametrize("coincident", [False, True])
def test_sd_card_judge_checks_mosi_setup_at_the_sampling_edge(coincident):
    pins = _SdPins()
    pins.select(True)
    if not coincident:
        pins.card.step(pins.tick - 1, 0)
    pins.card.step(pins.tick, 1)
    assert any("MOSI changed at the sampling edge" in e for e in pins.card.errors()) == coincident


def test_sd_crc_mode_changes_with_cmd59_and_cmd8_always_checks():
    pins = _SdPins(ncr=0)
    pins.bits([1] * 74)
    assert pins.command(0) == b"\x01"
    assert pins.command(8, 0x1AA, bad_crc=True) == b"\x09"
    assert pins.command(55, bad_crc=True) == b"\x01"
    assert pins.command(59, 1) == b"\x01"
    assert pins.command(55, bad_crc=True) == b"\x09"
    assert pins.command(59, 0) == b"\x01"
    assert pins.command(55, bad_crc=True) == b"\x01"
    assert [e.split()[0] for e in pins.card.errors()] == ["CMD8", "CMD55"]


@pytest.mark.parametrize("when, rejected", [("during R1", True), ("after R1", False)])
def test_sd_initialization_clock_ceiling_covers_the_ready_response(when, rejected):
    pins = _SdPins(ncr=2, busy=0)
    pins.bits([1] * 74)
    assert pins.command(0) == b"\x01"
    assert pins.command(8, 0x1AA, extra=4) == b"\x01\x00\x00\x01\xaa"
    assert pins.command(55) == b"\x01"
    pins.command(41, 0x40000000, deselect=False)
    if when == "during R1":
        assert pins.xfer(b"\xff" * 3, period=62) == b"\xff\xff\x00"
    else:
        assert pins.xfer(b"\xff" * 3) == b"\xff\xff\x00"
        pins.xfer(b"\xff", period=62)
    assert any("SCK period" in e for e in pins.card.errors()) == rejected


def test_sd_keeps_the_first_hcs_setting_until_reset():
    pins = _SdPins(ncr=0, busy=0)
    pins.bits([1] * 74)
    for first, expected in ((0, b"\x01"), (0x40000000, b"\x00")):
        assert pins.command(0) == b"\x01"
        assert pins.command(8, 0x1AA, extra=4)[0] == 1
        assert pins.command(55) == b"\x01"
        assert pins.command(41, first) == expected
        assert pins.command(55)[0] == expected[0]
        assert pins.command(41, first ^ 0x40000000) == expected
    assert not pins.card.errors()


def test_sd_deselect_discards_partial_commands_and_unread_data():
    pins = _SdPins(busy=0, ncr=0, nac=1)
    pins.bits([1] * 74)
    pins.select(True)
    pins.xfer(b"\x40\x00")
    pins.select(False)
    assert pins.command(0) == b"\x01"
    assert pins.command(8, 0x1AA, extra=4)[0] == 1
    assert pins.command(55) == b"\x01"
    assert pins.command(41, 0x40000000) == b"\x00"
    pins.command(17, 3, deselect=False)
    assert pins.xfer(b"\xff") == b"\x00"
    pins.select(False)
    assert pins.command(17, 4, extra=2) == b"\x00\xff\xfe"
    assert pins.card.commands[-2:] == [(17, 3), (17, 4)]


@pytest.mark.parametrize("has_reply", [False, True])
@pytest.mark.parametrize("gap, rejected", [(3.975, True), (4.0, False)])
def test_1553_controller_gap_starts_at_the_last_parity_crossing(has_reply, gap, rejected):
    from escmodels.mil1553 import Bc1553, _drive, _rt_wave

    end = 55.5 if has_reply else 29.5
    command = [("cmd", 0x2C61)]
    messages = [{"at_us": 10, "words": command},
                {"at_us": end + gap - 1.5, "words": command}]
    model = Bc1553(messages=messages, check_bc_gap=True)
    reply = _rt_wave([("cmd", 0x2800)], 36_000) if has_reply else []
    _drive(model, reply, 3600)
    assert any("intermessage gap" in e for e in model.errors()) == rejected, model.errors()


@pytest.mark.parametrize("status, expected", [(0x2800, ""), (0x3000, "status address"),
                                             (0x2840, "reserved status bits")])
def test_1553_status_uses_its_own_address_and_zero_reserved_bits(status, expected):
    from escmodels.mil1553 import Bc1553, _drive, _rt_wave

    model = Bc1553(messages=[{"at_us": 10, "words": [("cmd", 0x2C61)]}], rt_address=5)
    _drive(model, _rt_wave([("cmd", status)], 36_000), 3000)
    assert model.responses[0]["status_ok"] == (not expected)
    assert bool(model.errors()) == bool(expected)
    if expected:
        assert expected in model.errors()[0]


@pytest.mark.parametrize("timeout, attributed", [(14, False), (16, True)])
def test_1553_no_response_time_is_a_controller_setting(timeout, attributed):
    from escmodels.mil1553 import Bc1553, _drive, _rt_wave

    model = Bc1553(messages=[{"at_us": 10, "words": [("cmd", 0x2C61)]}], no_response_us=timeout)
    _drive(model, _rt_wave([("cmd", 0x2800)], 43_000), 3000)   # 15 us to status sync
    assert (model.responses[0] is not None) == attributed
    assert model.errors()                                  # the RT is late in both cases


def _usbpd_frames(*, tick_ns=10, ui=334, after_preamble=None, midpoint=0, early=50,
                  hold=100, gap=None, omit_tail=False, fault=None):
    from escmodels.usbpd import UsbPdSink

    # SOP, GoodCRC 0x07a1, CRC 0x68a10af4 and EOP, from the 4b5b table.
    symbols = [24, 24, 24, 17, 9, 22, 15, 30, 10, 29, 22, 30, 9, 22, 18, 14, 13]
    if fault in ("symbol", "crc"):
        symbols[8] = 0 if fault == "symbol" else 11
    bits = [0, 1] * 32 + [(s >> i) & 1 for s in symbols for i in range(5)]
    if fault == "preamble":
        bits[12] = 1
    sink = UsbPdSink(0, tick_ns)
    start = 3000
    for _ in range(1 if gap is None else 2):
        on = start - early
        t = len(sink.levels)
        while t < start:
            sink.step(t, int(fault == "start-high" and t == on), driven=t >= on)
            t += 1
        level = 1
        for i, bit in enumerate(bits):
            period = after_preamble if after_preamble is not None and i >= 64 else ui
            half = period // 2 + (midpoint if i == 67 else 0)
            level ^= 1
            for width, state in ((half, level), (period - half, level ^ bit)):
                for _ in range(width):
                    sink.step(t, state, driven=t >= on)
                    t += 1
            level ^= bit
        end = t
        for _ in range(hold):
            sink.step(t, level if omit_tail else 0, driven=True)
            t += 1
        sink.step(t, 0, driven=fault == "still-driven")
        if gap is not None:
            start = end + gap
    sink.finish()
    return sink


@pytest.mark.parametrize(("fault", "message"), [
    ("start-high", "preamble must start low"),
    ("still-driven", "CC driver still enabled at end of capture"),
    ("preamble", "preamble of 64 bits"),
    ("symbol", "symbol 0"),
    ("crc", "CRC "),
])
def test_usbpd_judge_reports_corrupted_messages(fault, message):
    sink = _usbpd_frames(fault=fault)
    assert any(message in v for v in sink.violations)


@pytest.mark.parametrize("rate, expected", [
    (269.9, "bit rate"), (270, ""), (330, ""), (330.1, "bit rate"),
])
def test_usbpd_bit_rate_window(rate, expected):
    sink = _usbpd_frames(tick_ns=1e6 / (400 * rate), ui=400, early=0, hold=200)
    assert len(sink.messages) == 1 and sink.messages[0]["crc_ok"]
    assert bool(sink.violations) == bool(expected), sink.violations
    if expected:
        assert expected in sink.violations[0]


@pytest.mark.parametrize("kw, expected", [
    ({"after_preamble": 401}, ""),
    ({"after_preamble": 399}, "bit rate drift"),
    ({"midpoint": 6}, ""),
    ({"midpoint": 7}, "BMC midpoint"),
])
def test_usbpd_bit_rate_drift_and_midpoint(kw, expected):
    sink = _usbpd_frames(tick_ns=8.25, ui=400, hold=130, **kw)
    assert len(sink.messages) == 1 and sink.messages[0]["crc_ok"]
    assert bool(sink.violations) == bool(expected), sink.violations
    if expected:
        assert expected in sink.violations[0]


@pytest.mark.parametrize("kw, expected", [
    ({"early": 100}, ""),
    ({"early": 101}, "driver enabled more than 1 us"),
    ({"early": -100}, ""),
    ({"early": -101}, "driver enabled more than 1 us"),
    ({"hold": 99}, "driver held low less than 1 us"),
    ({"hold": 100}, ""),
    ({"hold": 2300}, ""),
    ({"hold": 2301}, "driver released more than 23 us"),
    ({"gap": 2499}, "inter-frame gap below 25 us"),
    ({"gap": 2500}, ""),
    ({"omit_tail": True}, "no EOP with a trailing edge"),
])
def test_usbpd_drive_and_idle_limits(kw, expected):
    sink = _usbpd_frames(**kw)
    assert len(sink.messages) == (2 if "gap" in kw else 1)
    assert all(m["crc_ok"] for m in sink.messages)
    assert bool(sink.violations) == bool(expected), sink.violations
    if expected:
        assert expected in sink.violations[0]


def _eth_burst(m, start, wave):
    for i, state in enumerate(wave):
        m.step(start + i, state)
    m.step(start + len(wave), 3)


def _eth_wave(frame, *, fcs=True, tail=12):
    from escmodels.eth import wire_bits

    cells = ((1, 1, 2, 2), (2, 2, 1, 1))
    return [level for bit in wire_bits(frame, fcs) for level in cells[bit]] + [1] * tail


@pytest.mark.parametrize("ticks, bad", [(319_999, True), (320_000, False),
                                        (960_000, False), (960_001, True)])
def test_ethernet_link_pulse_silence_bounds(ticks, bad):
    from escmodels.eth import EthTxMonitor

    m = EthTxMonitor()
    _eth_burst(m, 20, [1] * 4)
    _eth_burst(m, 24 + ticks, [1] * 4)
    assert len(m.link_pulses) == 2 and bool(m.errors()) == bad


@pytest.mark.parametrize("ticks, bad", [(383, True), (384, False)])
def test_ethernet_gap_is_measured_from_the_end_of_fcs(ticks, bad):
    from escmodels.eth import EthTxMonitor

    m = EthTxMonitor(tick_ns=25 / 1.0001)   # count bits even at the fastest legal rate
    frame = bytes(range(60))
    wave = _eth_wave(frame)
    _eth_burst(m, 100, wave)
    _eth_burst(m, 100 + len(wave) - 12 + ticks, wave)
    assert m.frames == [frame, frame]
    assert bool(m.errors()) == bad, m.errors()


def test_ethernet_monitor_reports_a_burst_that_never_releases():
    from escmodels.eth import EthTxMonitor

    m = EthTxMonitor()
    frame = bytes(range(60))
    wave = _eth_wave(frame)
    _eth_burst(m, 100, wave)
    assert m.frames == [frame] and m.errors() == []
    start = 100 + len(wave) + 640_000
    for t in range(start, start + 20):
        m.step(t, 1)
    assert any("unfinished transmit burst" in error for error in m.errors())


@pytest.mark.parametrize("ppm", [-101, -100, 100, 101])
def test_ethernet_monitor_clock_limit_is_a_bit_rate(ppm):
    from escmodels.eth import EthTxMonitor

    tick_ns = 25 / (1 + ppm / 1_000_000)
    if abs(ppm) > 100:
        with pytest.raises(ValueError, match="10BASE-T half-bit"):
            EthTxMonitor(tick_ns=tick_ns)
    else:
        assert EthTxMonitor(tick_ns=tick_ns).half == 2


@pytest.mark.parametrize("case, want", [
    ("short pulse", "link pulse width"), ("missing pulse", "idle exceeded"),
    ("short idle", "TP_IDL"), ("late release", "TP_IDL"),
    ("runt", "64-byte minimum"), ("bad FCS", "bad frame check sequence"),
    ("bad SFD", "bad preamble or SFD"), ("fractional cells", "partial octet"),
])
def test_ethernet_monitor_checks_the_whole_burst(case, want):
    from escmodels.eth import EthTxMonitor

    m = EthTxMonitor()
    if case == "short pulse":
        _eth_burst(m, 100, [1, 1])
    elif case == "missing pulse":
        _eth_burst(m, 100, [1] * 4)
        m.step(104 + 960_001, 3)
    else:
        frame = bytes(range(60))
        wave = _eth_wave(frame)
        if case == "short idle":
            wave = _eth_wave(frame, tail=6)
        elif case == "late release":
            wave = _eth_wave(frame, tail=24)
        elif case == "runt":
            wave = _eth_wave(frame[:14])
        elif case == "bad FCS":
            wave = _eth_wave(frame + bytes(4), fcs=False)
        elif case == "bad SFD":
            wave[252:256] = [1, 1, 2, 2]
        else:
            wave[7] = wave[5]
        _eth_burst(m, 100, wave)
    assert any(want in err for err in m.errors()), m.errors()


def _swim_entry(target, first_fast_high=250):
    """Drive the entry edges in microseconds on a 20 ns model grid."""
    target.step(0, 1)
    t = 50
    target.step(t, 0)
    t += 16 * 50
    target.step(t, 1)
    for high, low in [(500, 500)] * 4 + [(first_fast_high, 250)] + [(250, 250)] * 3:
        t += high * 50
        target.step(t, 0)
        t += low * 50
        target.step(t, 1)


@pytest.mark.parametrize("first_fast_high, active", [(250, True), (500, False)])
def test_swim_model_checks_the_first_fast_half(first_fast_high, active):
    from escmodels.swim import SwimTarget

    target = SwimTarget(0, tick_ns=20)
    _swim_entry(target, first_fast_high)
    assert (target.entered_at is not None) == active


@pytest.mark.parametrize("idle_ns, spacing_ns, want", [
    (300, 2760, []),
    (280, 2760, ["post-sync idle"]),
    (300, 2600, ["host bit interval"]),
])
def test_swim_model_checks_sync_idle_and_bit_spacing(idle_ns, spacing_ns, want):
    from escmodels.swim import SwimTarget

    target = SwimTarget(0, tick_ns=20)
    _swim_entry(target)
    start, end = target._drive[-1]
    target.step(start + 1, 0)
    target.step(end + 1, 1)
    first = end + 1 + idle_ns // 20
    target.step(first, 0)
    target.step(first + 125, 1)
    second = first + spacing_ns // 20
    target.step(second, 0)
    target.step(second + 13, 1)
    assert len(target.violations) == len(want)
    assert all(needle in message for needle, message in zip(want, target.violations))


@pytest.mark.parametrize("period, bad", [(30, False), (26, True)])
def test_biss_model_checks_the_configured_minimum_period(period, bad):
    from escmodels.biss import BissSlave, _Master

    slave = BissSlave(dlen=8, tma_min_ns=1200)
    master = _Master(slave)
    master.frame(period // 2, period // 2, 8, 6)
    assert bool(slave.errors()) == bad
    assert all("No. 1" in message for message in slave.errors())


@pytest.mark.parametrize("busy_ns, want_ns", [(8000, 40000), (12000, 44000)])
def test_biss_model_bounds_combined_processing_and_start_delay(busy_ns, want_ns):
    from escmodels.biss import BissSlave, _Master

    slave = BissSlave(dlen=8, busy_ns=busy_ns, busy_clocks=8)
    master = _Master(slave)
    master.frame(50, 50, 8, 6)
    assert slave.frames[0]["tbusy_ns"] == want_ns
    assert bool(slave.errors()) == (want_ns > 40000)
    assert all("Nos. 10a/10b" in message for message in slave.errors())


def test_jtag_capture_shift_and_release_follow_tck_edges():
    from escmodels.jtag import JtagTap

    tap = JtagTap(0, 1, 2, 3)
    tap.state = "SDR"
    tap.step(0, 0)
    tap.step(1, 1)                          # enter Capture-DR
    assert tap.state == "CDR" and tap.sr == 0
    assert tap.step(2, 0) == (0, 0)
    assert tap.step(3, 1) == (0, 0)         # capture and enter Shift-DR
    assert tap.sr == tap.idcode
    assert tap.step(4, 0) == (0, 8)         # drive IDCODE bit 0 high
    assert tap.step(5, 1) == (0, 8)         # shift but retain the sampled output
    assert tap.step(6, 0) == (0, 8)         # drive IDCODE bit 1 high
    assert tap.step(7, 1) == (0, 8)
    assert tap.step(8, 2) == (0, 8)         # drive IDCODE bit 2 high and set TMS
    assert tap.step(9, 3) == (0, 8)         # exit Shift-DR
    assert tap.step(10, 2) == (0, 0)        # release on falling TCK
    assert tap.step(11, 3) == (0, 0)        # enter Update-DR
    assert not tap.dr_out
    tap.step(12, 0)
    assert tap.dr_out == [tap.idcode >> 3]


def test_jtag_bypass_selects_on_falling_tck_and_captures_zero():
    from escmodels.jtag import BYPASS, IDCODE, JtagTap

    tap = JtagTap(0, 1, 2, 3)
    tap.state, tap.sr = "SIR", BYPASS
    tap.step(0, 0)
    tap.step(1, 1)
    assert tap.state == "CIR" and tap.sr == BYPASS
    tap.step(2, 4)
    tap.step(3, 5)
    assert tap.state == "SHIR" and tap.sr == 1
    for bit in range(4):                    # shift in 1111, then enter Exit1-IR
        inputs = 6 if bit == 3 else 4
        tap.step(4 + 2 * bit, inputs)
        tap.step(5 + 2 * bit, inputs | 1)
    tap.step(12, 2)
    tap.step(13, 3)
    assert tap.state == "UIR" and tap.ir == IDCODE
    tap.step(14, 0)
    assert tap.ir == BYPASS
    tap.step(15, 1)                         # Run-Test/Idle
    tap.step(16, 2)
    tap.step(17, 3)                         # Select-DR
    tap.step(18, 0)
    tap.step(19, 1)                         # Capture-DR
    tap.step(20, 4)
    tap.step(21, 5)                         # capture zero and enter Shift-DR
    assert tap.step(22, 4) == (8, 0)
    assert tap.step(23, 5) == (8, 0)        # shift in a one
    assert tap.step(24, 4) == (0, 8)


def _dcf77_minute(bits, width_bias=0, spacing=1000):
    from escmodels.dcf77 import Dcf77Receiver

    rx = Dcf77Receiver(0, 1e6)             # one tick per ms
    rx.levels = [1]
    for bit in bits:
        width = 100 + 100 * bit + width_bias
        rx.levels.extend([0] * width + [1] * (spacing - width))
    rx.levels.extend([1] * spacing + [0] * 100 + [1])  # no mark at 59, then next minute
    rx.finish()
    return rx


@pytest.mark.parametrize("width_bias,spacing,violation", [
    (1, 1000, None),
    (20, 1000, "mark of"),
    (0, 1005, "seconds 1005.0 ms apart"),
])
def test_dcf77_digital_judge_checks_ptb_mark_lengths_and_cadence(width_bias, spacing, violation):
    from escmodels.dcf77 import encode

    bits = encode(42, 16, 23, 6, 5, 26)
    rx = _dcf77_minute(bits, width_bias, spacing)
    if violation is None:
        assert not rx.violations and rx.minutes[0]["minute"] == 42
    else:
        assert not rx.minutes and any(violation in message for message in rx.violations)


@pytest.mark.parametrize("start,invalid,violation", [
    (17, [1, 1], "CET/CEST"),
    (21, [0, 1, 0, 1, 0, 0, 0, 0], "minute BCD"),   # A as a units digit; P1 even
    (29, [0, 0, 1, 0, 0, 1, 0], "hour BCD"),      # 24: valid digits, invalid hour, P2 even
])
def test_dcf77_rejects_parity_valid_bad_fields(start, invalid, violation):
    from escmodels.dcf77 import encode

    bits = encode(42, 16, 23, 6, 5, 26)
    bits[start:start + len(invalid)] = invalid
    rx = _dcf77_minute(bits)
    assert not rx.minutes and any(violation in message for message in rx.violations)


@pytest.mark.parametrize("ticks", [150, 250])
def test_dcf77_checks_an_initial_partial_mark_for_overrun(ticks):
    from escmodels.dcf77 import Dcf77Receiver

    rx = Dcf77Receiver(0, 1e6)
    rx.levels = [0] * ticks
    rx.finish()
    assert bool(rx.violations) == (ticks > 200)


def test_dht22_power_up_and_read_interval_use_first_edges():
    from escmodels.dht22 import Dht22, _run

    sensor = Dht22(tick_ns=1000, startup_s=0.002)
    _run(sensor, 8000, low=[(1500, 2500)])
    assert not sensor.reads[0]["answered"]
    assert any("startup" in error for error in sensor.errors())

    sensor = Dht22(tick_ns=1000, startup_s=0, min_interval_s=0.010)
    _run(sensor, 19000, low=[(2000, 3000), (11750, 13750)])
    assert any("apart" in error for error in sensor.errors())


@pytest.mark.parametrize("last_high,valid", [(1, False), (13, True)])
def test_eeprom93_checks_final_clk_and_di_timing_on_deselect(last_high, valid):
    from escmodels import Board, Eeprom93

    sensor = Eeprom93(tick_ns=20)
    board = Board(sensor)
    bits = [1, 0, 0, 1, 1, 0, 0, 0, 1]  # EWEN with a 1 in the last don't-care position.
    levels = [0] * 40
    for i, bit in enumerate(bits):
        selected = 1 | (bit << 2)
        high = last_high if i == len(bits) - 1 else 25
        levels.extend([selected] * 25 + [selected | 2] * high)
    levels.extend([0] * 40)  # Drop CS, CLK and DI together.
    for tick, level in enumerate(levels):
        board(tick, level, 7)
    if valid:
        assert not sensor.errors()
    else:
        assert any("A2 TCKH" in error for error in sensor.errors())
        assert any("A8 TDIH" in error for error in sensor.errors())


HELDOUT_MODELS = ["biss", "dht22", "eeprom93", "mbus", "mil1553", "ps2kbd", "snes", "spdif"]


@pytest.mark.parametrize("name", HELDOUT_MODELS)
def test_heldout_model_selftest(name, capsys):
    """Each held-out round's model carries a self-test written with it, from its
    specification alone (scripted traffic, legal and illegal, against what the model must
    report). Until 3.4.1 no test or workflow ran them."""
    import importlib
    model = importlib.import_module(f"escmodels.{name}")
    assert model._selftest() is True, capsys.readouterr().out[-2000:]


def test_every_model_selftest_is_run():
    """A model given a self-test later is run by the test above, not left out of it."""
    from pathlib import Path
    pkg = Path(__file__).resolve().parents[1] / "escmodels"
    have = sorted(f.stem for f in pkg.glob("*.py") if "\ndef _selftest(" in f.read_text(encoding="utf-8"))
    assert have == sorted(HELDOUT_MODELS), have
