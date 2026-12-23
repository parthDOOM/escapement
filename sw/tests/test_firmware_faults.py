"""Firmware faults the bus-model cases did not show, each as the shortest run that shows it: a
host that stops, a pause of half the tick counter's range, the clock floor at the fast end of the
peer's tolerance, a count of 0, a line with nothing on it. Every test here failed on the version
of its program that had the fault.

The round 2 programs run on their own cases' models (heldout/round2/cases)."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("heldout/round2", "test/cosim")]

import fw_cases  # noqa: E402
import harness  # noqa: E402

from escasm import assemble_file  # noqa: E402
from esciss import Machine  # noqa: E402
from escmodels import Board, HostFeed, HostScript  # noqa: E402
from escmodels.board import Device  # noqa: E402
from escmodels.can import CanBus  # noqa: E402
from escmodels.dht22 import Dht22  # noqa: E402

CASES = {m.PROGRAM[:-4]: m for m in fw_cases.ROUND2_MODULES}
HALF = 1 << 31                             # the tick counter compares over half its range


def run(program, equ, ticks, factory, poke=None, start=None):
    """The program on its case's board: the machine, the board, the host and what the check found.
    `poke` sets tape words first; `start` moves the tick counter there once the program waits."""
    board, host, check = factory()[:3]
    board.record = False
    m = Machine(harness.build(program + ".asm", equ), board=board, record=False)
    if host is not None:
        host.machine = m
    for a, v in (poke or {}).items():
        m.tape[a] = v
    if start is not None:
        m.run(400, stop_when_idle=False)
        jump = (start - m.now) & ~3
        assert not m.ctx[0].fifo
        m.now += jump
        m.ctx[0].tmr = (m.ctx[0].tmr + jump) & 0xFFFFFFFF
        step = m.board
        m.board = lambda t, *a: step(t - jump, *a)
    m.run(int(ticks), stop_when_idle=False)
    return m, board, host, check(board, host) if check else board.errors()


# ---- a pause of more than half the tick counter's range (43 s at 50 MHz) ----

POP = 0x38


@pytest.mark.parametrize("program, flag", [
    ("midi_tx", False), ("uart_tx_gen", False), ("rcmm_tx", False), ("midi_tx", True),
    ("swd_idcode", True), ("usbpd_tx", True), ("tm1637", True), ("joybus_console", True),
    ("hd44780", True), ("smbus_host", True)])
def test_a_request_after_a_long_pause_is_sent_at_once(program, flag):
    """An old deadline more than 2^31 ticks back counts as one to come, so a WAITT on it after the
    POP held the next request for up to 2^31 ticks. Two things stop that, each tested alone: the
    program waits before its POP (`flag` False: as on chips up to version 3.4.1, which do not
    remember that a deadline has passed), or the chip remembers (docs/11, 7.3)."""
    img = harness.build(program + ".asm", {})
    ctx = img.ctx_enable.index(True)
    words = [0x00000123] if program == "rcmm_tx" else [0x00010110, 0x00000101]
    released = 0 if program == "hd44780" else 0xFF      # (a display that is not busy)
    seen, last = [], [None]

    def pins(t, out, oe, *bank_b):
        if last[0] not in (None, (out, oe)):
            seen.append(t)
        last[0] = (out, oe)
        return (out & oe) | (~oe & released)

    m = Machine(img, board=pins, record=False)

    def waits_for_the_host():
        c = m.ctx[ctx]
        return not c.rx and not c.fifo and img.words[c.pc] >> 24 == POP

    def request():
        """The edges of one request, and the ticks to its first."""
        n, t0 = len(seen), m.now
        for w in words:
            m.host_rx_push(ctx, w)
            m.run(1, stop_when_idle=False)
        for _ in range(2000):
            m.run(1000, stop_when_idle=False)
            while m.host_tx_pop(ctx) is not None:
                m.run(1, stop_when_idle=False)
            if waits_for_the_host():
                break
        assert waits_for_the_host()
        return len(seen) - n, seen[n] - t0

    m.run(3000, stop_when_idle=False)
    request()                              # (the first also sets a display up)
    first = request()
    m.run(50000, stop_when_idle=False)     # the last deadline passes while it waits
    m.now += HALF + 3000000
    if not flag:
        m.ctx[ctx].passed = False
    m.run(100, stop_when_idle=False)
    again = request()
    assert again[0] == first[0] > 0
    assert again[1] < 20000


def pause_at_pop(m, old, back):
    """At the program's next POP of a waiting word whose kept tick `old()` is over 100,000 ticks
    back, move that tick 2^31 further back: the word came that much later."""
    step, c, moved = m.board, m.ctx[0], []

    def board(t, *a):
        if not moved and c.rx and m.image.words[c.pc] >> 24 == POP and 100000 < m.now - old():
            back((old() - HALF) & 0xFFFFFFFF)
            moved.append(t)
        return step(t, *a)
    m.board = board
    return moved


def test_dht22_reads_again_after_a_long_pause():
    sensor = Dht22(0, tick_ns=250.0, humidity=[65.8, 50.0], temperature=[26.9, -10.1],
                   timing="max", startup_s=0.005, min_interval_s=0.005)
    host = HostScript([(100, 0, 1), (180000, 0, 1)], drain=[0], poll=400)
    m = host.machine = Machine(harness.build("dht22.asm", {"CLK_KHZ": 4000, "MIN_MS": 6}),
                               board=Board(sensor, host, record=False), record=False)
    moved = pause_at_pop(m, lambda: m.tape[0], lambda v: m.tape.__setitem__(0, v))
    m.run(240000, stop_when_idle=False)
    assert moved
    assert host.received[0] == [0x0292010D, 500 << 16 | 0x8065]


def test_iso7816_reader_sends_after_a_long_pause():
    program, ticks, factory = fw_cases.FIRMWARE_CASES["iso7816_card_parity"]
    board, host, check = factory()[:3]
    m = host.machine = Machine(harness.build(program, {}), board=board, record=False)
    c = m.ctx[0]
    moved = pause_at_pop(m, lambda: c.r[3], lambda v: c.r.__setitem__(3, v))
    host.poll = 200000                     # the command comes well after the answer to reset
    while not moved and m.now < 1000000:
        m.run(1000, stop_when_idle=False)
    host.poll = 500
    m.run(ticks, stop_when_idle=False)
    assert moved
    assert not check(board, host)


# ---- the clock floor, with a peer at the fast end of its tolerance ----

def test_midi_rx_at_its_floor_takes_a_long_stream_from_a_fast_sender():
    s, k = CASES["midi_rx"], 8000
    stream = [("bytes", [0xC0] + [i % 128 for i in range(60)], {"baud": 31250 * 1.01})]
    assert not run("midi_rx", {"CLK_KHZ": k}, s.ticks(k, stream), s._case(k, stream, poll=300))[3]


@pytest.mark.parametrize("scale, data", [(0.95, [0, 0, 0, 0]), (1.0, [0, 0, 0, 0]),
                                         (0.95, [0xFF, 0, 0x80, 1])])
def test_joybus_console_at_its_floor(scale, data):
    ticks, factory = CASES["joybus_console"]._case(20000, [((0x01,), 4)], {(0x01,): data}, scale=scale)
    assert not run("joybus_console", {"CLK_KHZ": 20000}, ticks, factory)[3]


def test_dmx512_rx_at_its_floor_after_a_full_universe():
    """513 slots, then the shortest mark after break: the next packet is taken too."""
    s, k = CASES["dmx512_rx"], 20000
    script = [("packet", 0, s.FULL), ("mark", 30),
              ("packet", 0, s.SHORT, {"brk": 88.0, "mab": 8.0})] + s.END
    assert not run("dmx512_rx", {"CLK_KHZ": k}, s.ticks(k, script), s._case(k, script))[3]


# ---- a host that is late or has stopped ----

def sdi(script, answers, ms, host=None):
    s = CASES["sdi12_sensor"]
    make = s._case(4000, s.WAKE + script, [], answers)

    def factory():
        b, h, _ = make()
        if host:
            new = host(0, answers)
            b.devices[b.devices.index(h)] = new
            h = new
        return b, h, None
    m, b, h, _ = run("sdi12_sensor", {"CLK_KHZ": 4000}, s.ms_ticks(4000, ms), factory)
    return m, b, [(c, r) for c, r, _ in b.devices[0].exchanges]


def test_sdi12_sensor_lets_the_bus_go_when_its_host_has_stopped():
    class Dead(CASES["sdi12_sensor"].SdiHost):
        def step(self, t, bus):
            return 0, 0

    ask = [("cmd", "0M!"), ("wait", 40)]
    alone = [("break", 12), ("mark", 8.33), ("cmd", "0!"), ("wait", 45)]
    m, b, exchanges = sdi(ask * 2 + [("wait", 60)] + alone, {}, 400, Dead)
    assert not b.contention
    assert exchanges[-1] == ("0!", "0\r\n")             # it still answers its address
    assert not m._pin_outputs()[1] & 1


def test_sdi12_sensor_drops_an_answer_to_an_earlier_command():
    s = CASES["sdi12_sensor"]

    class Late(s.SdiHost):
        def step(self, t, bus):                         # the first answer 45 ms late
            m = self.machine
            if m is None:
                return 0, 0
            if t % self.poll == 0:
                v = m.host_tx_pop(self.ctx)
                if v is not None:
                    self.received[self.ctx].append(v)
                    for c in self.commands[self._answered:]:
                        self._answered += 1
                        late = 45 * 4000 if self._answered == 1 else 0
                        self.pending += [(t + late, w) for w in s.pack(self.answers[c])]
            while self.pending and self.pending[0][0] <= t:
                self.queue.append(self.pending.pop(0)[1])
            if self.queue and t >= self._next and len(m.ctx[self.ctx].rx) < 2:
                w = self.queue.pop(0)
                m.host_rx_push(self.ctx, w)
                self._next = t + self.gap
            return 0, 0

    script = [("cmd", "0M!"), ("wait", 30), ("cmd", "0C!"), ("wait", 90)]
    _, _, exchanges = sdi(script, {"0M!": "0OLD", "0C!": "00122"}, 260, Late)
    answer = dict(exchanges)["0C!"]
    assert answer is None or "OLD" not in answer


@pytest.mark.parametrize("command", ["?M!", "?I!", "?XX0!"])
def test_sdi12_sensor_answers_the_wildcard_only_as_the_address_query(command):
    _, b, exchanges = sdi([("cmd", command), ("wait", 130)], {command: "0011"}, 200)
    assert b.devices[-1].commands == [] or command not in b.devices[-1].commands
    assert not dict(exchanges).get(command)


def test_dmx512_rx_reports_no_false_packet_after_a_host_pause():
    s = CASES["dmx512_rx"]
    slots = [(0 if i % 3 else 0xA0 + i % 16) for i in range(1, 65)]
    script = [("packet", 0, slots), ("mark", 100)] * 6 + s.END
    right = s.expect(script)[0][0]
    make = s._case(25000, script)

    class Pause(HostScript):
        def step(self, t, bus):
            return (0, 0) if 50000 <= t < self.back else super().step(t, bus)

    for ms in (13.6, 14):
        def factory(back=int(ms * 25000)):
            b, h, _ = make()
            p = Pause([], drain=[0], poll=1000)
            p.back = back
            b.devices[b.devices.index(h)] = p
            return b, p, None
        host = run("dmx512_rx", {}, s.ticks(25000, script), factory)[2]
        assert host.received[0] and set(host.received[0]) == {right}


class Hold(Device):
    """A target that holds SCL low for `ticks` after its nth fall."""

    def __init__(self, n, ticks):
        self.n, self.ticks, self.was, self.falls, self.until = n, ticks, 1, 0, 0

    def step(self, t, bus):
        if self.was and not bus & 1:
            self.falls += 1
            if self.falls == self.n:
                self.until = t + self.ticks
        self.was = bus & 1
        return (1 if t < self.until else 0), 0


@pytest.mark.parametrize("fall", [22, 24, 26])
def test_smbus_host_keeps_no_bit_of_a_byte_cut_by_a_timeout(fall):
    s = CASES["smbus_host"]
    make = s._case(25000, [("write_word", s.A, 0x02, 0xFFFF, True), ("read_byte", s.A, 0x01, True)], [])

    def factory():
        b, h, _ = make()
        b.devices.insert(0, Hold(fall, 30 * 25000))
        return b, h, None
    host = run("smbus_host", {}, 40 * 25000 + s.ticks(range(5), 140), factory)[2]
    assert host.results[-1]["data"] == [0x3C]
    words = host.received[0]
    assert all(w < 0x200 for w in words[words.index(0x400) + 1:])


def test_smbus_host_frees_sda_when_its_host_is_late_in_a_read():
    """The target is sending a 0 as the host goes quiet: the message that follows works."""
    s = CASES["smbus_host"]
    make = s._case(25000, [("block_read", s.A, 0x10, True), ("read_byte", s.A, 0x01, True)], [],
                   pause=(0, 5, 8 * 25000))
    host = run("smbus_host", {}, 14 * 25000 + s.ticks(range(6), 140), make)[2]
    assert host.results[-1].get("data") == [0x3C]


# ---- what the peer or the host may send ----

def test_midi_rx_drops_a_message_with_a_framing_error():
    s = CASES["midi_rx"]
    script = [("bytes", [0x90, 0x3C, 0x64, 0x3D, 0x65, 0x3E, 0x66, 0x3F, 0x67], {"bad": {4}}),
              ("bytes", [0x80, 0x3C, 0x40])]
    host = run("midi_rx", {}, s.ticks(25000, script), s._case(25000, script))[2]
    notes = {w & 0xFFFFFF for w in host.received[0]}
    assert not any(w & 0xFFFF in (0x3E66, 0x663E) for w in notes)      # never sent as a pair
    assert len(host.received[0]) == 3                   # the first note, the error, the note off


def test_iolink_device_returns_to_startup_for_a_master_that_starts_again():
    s = CASES["iolink_device"]
    script = s.Script(2)
    script.push_pd(0x5A, before=True)
    script.startup(tries=(2,))
    script.cycles(2, 3e6)
    n = len(script.want)
    script.gap(5e6)
    script.state = 0
    script.startup(tries=(2,))
    ticks, factory = s._case(25000, script)
    again = run("iolink_device", {}, ticks, factory)[1].devices[0].answers[n:]
    assert sum(a is not None for a in again) >= len(again) - 4


def test_iolink_device_says_no_process_data_before_the_host_gave_any():
    """The word that says the data is valid is loaded as 0: the SRAM powers up undefined."""
    img = harness.build("iolink_device.asm", {})
    assert 58 in img.tape_used and img.tape[58] == 0


def test_iolink_device_wakes_across_the_counter_wrap():
    s = CASES["iolink_device"]
    script = s.Script(2)
    script.push_pd(0x5A, before=True)
    script.wurq()
    for a in range(2, 7):
        script.msg(s.rd(a))
    ticks, factory = s._case(25000, script)
    for before in (1_000_000, 2_500_000):
        assert not run("iolink_device", {}, ticks, factory, start=(1 << 32) - before)[3]


def test_hdlc_sender_drops_the_rest_of_an_aborted_frame():
    s = CASES["hdlc"]
    w = s.words(bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66]))
    make = s._tx(25000, 64000, [], host=lambda: s.LateFeed(w[:2], w[2:], 60000), want=[], aborts=1, sent=0)
    assert not run("hdlc", {}, s.ticks(25000, 64000, 400), make)[3]


def test_hdlc_receiver_refuses_one_bit_over_whole_octets(monkeypatch):
    import escmodels.hdlc as model
    s = CASES["hdlc"]
    plain = model.frame_bits

    def one_more(p, wrong=False, cut=None, extra=0):
        if not extra:
            return plain(p, wrong, cut, 0)
        fcs = model.fcs16(p) ^ 0xFFFF
        return model.stuff(model.lsb_bits(p + bytes([fcs & 0xFF, fcs >> 8])) + [1])
    monkeypatch.setattr(model, "frame_bits", one_more)
    script = [("flags", 2), ("frame", s.F2, {"extra": 9}), ("flags", 2), ("frame", s.F1), ("flags", 2)]
    make = s._rx(25000, 390, script, [(4, None), (1, s.with_fcs(s.F1))], 32000, [s.F1])
    host = run("hdlc", {"BAUD": 32000}, s.ticks(25000, 64000, 400), make)[2]
    assert [f[0] for f in s.rx_frames(host.received[1])] == [4, 1]


def test_ssi_master_has_no_position_before_its_first_train():
    """The tape word it answers from is loaded as 0: the SRAM powers up undefined."""
    def factory():
        h = HostFeed({1: [0]}, gap=10, drain=[1], poll=100, start=1000)
        return Board(h), h, None
    assert 0 in harness.build("ssi_master.asm", {}).tape_used
    assert run("ssi_master", {}, 8000, factory)[2].received[1] == [0]


def test_profibus_master_refuses_a_retry_count_its_report_cannot_hold():
    harness.build("profibus_master.asm", {"MAX_RETRY": 14})
    with pytest.raises(Exception, match="MAX_RETRY"):
        harness.build("profibus_master.asm", {"MAX_RETRY": 15})


# ---- nothing on the other end ----

def quiet_line(program, words, ms, pullups):
    def factory():
        h = HostFeed({0: words}, gap=200, drain=[0], poll=100)
        return Board(h, pullups=pullups), h, None
    return run(program, {"CLK_KHZ": 4000}, 4000 * ms, factory)[2].received[0]


def test_knx_tx_gives_up_with_no_bus():
    s = CASES["knx_tx"]
    assert len(quiet_line("knx_tx", s.words(s.SWITCH), 400, 0xFE)) == 1


def test_hd44780_gives_up_on_a_display_that_stays_busy():
    assert 0x100 in quiet_line("hd44780", [0x28, 0x0C, 0x200], 100, 0xFB)


# ---- a count of 0, or one too large ----

class Host(Device):
    """Gives a context its words, each when the mailbox has room, and reads every reply."""

    def __init__(self, ctx, words):
        self.ctx, self.words, self.got, self.machine, self.next = ctx, list(words), [], None, 100

    def step(self, t, bus):
        if self.words and t >= self.next and len(self.machine.ctx[self.ctx].rx) < 2:
            self.machine.host_rx_push(self.ctx, self.words.pop(0))
            self.next = t + 50
        v = self.machine.host_tx_pop(self.ctx)
        if v is not None:
            self.got.append(v)
        return 0, 0


def play(program, ctx, words, ticks, *devices):
    host = Host(ctx, words)
    board = Board(*devices, host, record=False)
    m = host.machine = Machine(assemble_file(ROOT / "firmware" / program), board=board, record=False)
    m.run(ticks, stop_when_idle=False)
    return m, host.got


def test_ws2812_count_of_0_is_the_reply_alone():
    assert play("ws2812.asm", 3, [1, 0, 0], 60000)[1] == [1]


@pytest.mark.parametrize("program, one, none", [
    ("spi_flash.asm", [2 << 28, 1], [2 << 28, 0]),
    ("avr_isp.asm", [4 << 28 | 1 << 16], [4 << 28]),
])
def test_a_read_of_no_words_gives_none(program, one, none):
    assert len(play(program, 0, one, 200000)[1]) == 1
    assert play(program, 0, none, 200000)[1] == []


@pytest.mark.parametrize("count", [0, 20, 31])
def test_cec_sends_nothing_for_a_frame_of_a_wrong_length(count):
    """And its words stay inside the program's tape: 35 from TB."""
    img = assemble_file(ROOT / "firmware" / "cec.asm")
    host = Host(next(k for k in range(4) if img.ctx_enable[k]), [count] + [0xA0] * 40)          # (0xA0: another count of 0)
    drives = []

    def pins(t, out, oe, *bank_b):
        if oe & ~out & 0xFF:
            drives.append(t)
        return board(t, out, oe, *bank_b)
    board = Board(host, pullups=0xFF, record=False)
    m = host.machine = Machine(img, board=pins, record=False)
    base = img.symbols["TB"]
    outside = {a: m.tape[a] for a in range(256) if not base <= a < base + 35}
    m.run(1000000, stop_when_idle=False)   # (the bus counts as free after 7 bits, 16.8 ms)
    assert not drives
    assert {a: m.tape[a] for a in outside} == outside


@pytest.mark.parametrize("dlc", [9, 12, 15])
def test_can_tx_sends_eight_bytes_for_a_longer_dlc(dlc):
    bus = CanBus(0, 1, 100)
    _, got = play("can_tx.asm", 0, [(0x123 << 16) | dlc, 0x01020304, 0x05060708], 45000, bus)
    assert not bus.errors()
    frame, = bus.frames
    assert (frame["id"], frame["dlc"], len(frame["data"]), frame["crc_ok"]) == (0x123, dlc, 8, True)
