"""Protocols as data (sw/escgen, protocols/*.yaml): each table generates firmware that
escert CHECKs, that matches the file in firmware/ (no drift), and that drives its bus
model correctly on the ISS: UART and MIDI bytes, DMX512 packets with E1.11 break and
mark-after-break times, WS2812 frames with datasheet pulse widths.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import escgen
from escasm import AsmError
from escmodels import Board, DmxRx, HostScript, UartRx, Ws2812Decoder
from esciss import Machine

ROOT = Path(__file__).resolve().parents[2]


def table(name):
    return escgen.load(ROOT / "protocols" / f"{name}.yaml")


def test_generated_firmware_is_up_to_date():
    from escgen.__main__ import main
    assert main(["--check-only"]) == 0


def test_a_late_table_is_refused():
    t = table("uart_tx_gen")
    t["constants"] = {"BIT": "3"}                 # 3 ticks per bit: no program keeps up
    t["asserts"] = []                             # (its rate asserts would refuse it first)
    with pytest.raises(escgen.TableError, match="not CHECKED"):
        escgen.build(t)


@pytest.mark.parametrize("path", sorted(escgen.TABLES.glob("*.yaml")), ids=lambda p: p.stem)
def test_every_tables_program_can_have_an_understudy(path):
    from escasm import assemble
    from escert import certify
    from eschost.live import with_understudy
    lone = assemble(f'.equ {path.stem}.CTX, 0\n.include "{path.stem}.asm"\n', base_dir=escgen.ROOT / "firmware")
    certs = certify(with_understudy(lone, page=1))
    assert [c.status for c in certs] == ["CHECKED"] * 2


@pytest.mark.parametrize("name", ["nec_tx_gen", "samsung_tx", "jvc_tx", "sirc_tx", "ev1527_tx"])
def test_every_generated_receiver_can_have_an_understudy(name):
    from escert import certify
    from eschost.live import with_understudy
    _, image = escgen.build_rx(table(name))
    assert [c.status for c in certify(with_understudy(image, page=1))] == ["CHECKED"] * 2


@pytest.mark.parametrize("name, n, ticks", [("ws2812_gen", 2, 60_000), ("ws2801_tx", 3, 80_000), ("dmx512_tx", 4, 700_000)])
def test_a_program_that_reads_the_tape_for_ever_can_be_swapped(name, n, ticks):
    """docs/18: a swap takes effect in the pause after a packet, and no pin changes by it."""
    from escasm import assemble
    from eschost.live import with_understudy
    from eschost.protocol import parse_pair
    image = with_understudy(assemble(f'.equ {name}.CTX, 0\n.include "{name}.asm"\n', base_dir=escgen.ROOT / "firmware"),
                            page=1)

    def run(swap):
        m = Machine(image)
        m.tape[:] = [8 + (k * 0x9E3779B1 & 0xFFFFFF) * (k > 0) for k in range(256)]
        m.run(ticks // 5, stop_when_idle=False)
        if swap:
            m.host_ctx_swap(0, n)
        m.run(ticks - ticks // 5, stop_when_idle=False)
        assert not m.ff.valid, m.ff
        return parse_pair(m.dbg_read(0, 28), 0), [(p["t"], p["uio_out"], p["uio_oe"]) for p in m.pins]
    (before, pins), (after, swapped) = run(False), run(True)
    assert (before["driver"], after["driver"], after["swapping"], after["differ"]) == (0, 1, False, False)
    assert pins == swapped


def test_midi_at_a_clock_that_meets_the_rate_and_not_the_loop():
    """docs/18's example: 3 ticks a bit at 94 kHz, inside MIDI's 1%, refused at the loop's EMITX."""
    with pytest.raises(escgen.TableError, match=r"POSSIBLE at pc 12: PAST lead in \[-6, -6\]"):
        escgen.build(table("midi_tx"), CLK_KHZ=94)


def test_bad_tables_are_rejected():
    t = table("uart_tx_gen")
    t["symbols"]["bit"] = [[{"TX": "data", "XX": 1}, "BIT"]]
    with pytest.raises(escgen.TableError):
        escgen.generate(t)


@pytest.mark.parametrize("name, baud", [("uart_tx_gen", 115200), ("midi_tx", 31250)])
def test_serial_bytes(name, baud):
    _, image = escgen.build(table(name))
    msg = [0x90, 0x3C, 0x7F, 0x80, 0x3C, 0x00, 0x55, 0xAA]
    frame = int(11 * 25e6 / baud)                 # the mailbox holds two words: one per frame
    host = HostScript([(100 + frame * i, 0, b) for i, b in enumerate(msg)])
    rx = UartRx(0, 25e6 / baud)
    m = Machine(image, board=Board(rx, host))
    host.machine = m
    m.run(frame * (len(msg) + 2), stop_when_idle=False)
    assert rx.bytes == msg and not rx.framing_errors
    assert not m.ff.valid


@pytest.mark.parametrize("khz", [217, 1515, 1516])
def test_midi_rate_is_inside_one_percent_where_it_builds(khz):
    """MIDI CA-033: 31.25 (+/- 1%) Kbaud. The bit is the nearest tick and the asserts refuse
    a clock where no whole number of ticks is inside 1%: 217 kHz (7 ticks, 31,000 baud) and
    1515 kHz (48 ticks, 31,562.5 baud, 1% exactly) build, and a receiver at the nominal rate
    reads every byte."""
    _, image = escgen.build(table("midi_tx"), CLK_KHZ=khz)
    bit = (khz * 1000 + 15625) // 31250
    assert abs(khz * 1000 / bit - 31250) <= 312.5
    msg = [0x90, 0x3C, 0x7F, 0x55, 0xAA]
    frame = 11 * bit
    host = HostScript([(100 + frame * i, 0, b) for i, b in enumerate(msg)])
    rx = UartRx(0, khz * 1000 / 31250)
    m = Machine(image, board=Board(rx, host))
    host.machine = m
    m.run(400 + frame * (len(msg) + 2), stop_when_idle=False)    # at 217 kHz the first start
    assert rx.bytes == msg and not rx.framing_errors and not m.ff.valid    # bit is a frame late


@pytest.mark.parametrize("khz", [221, 1484])
def test_midi_clock_with_no_bit_inside_one_percent_is_refused(khz):
    """221 kHz: 7 ticks is 31,571 baud (the bit rounded down made every clock fast, and the
    old table built here); 1484 kHz: 47 ticks is 31,574 baud, 48 is 30,917."""
    with pytest.raises(AsmError, match="31.25 kbaud"):
        escgen.build(table("midi_tx"), CLK_KHZ=khz)


@pytest.mark.parametrize("khz", [275, 291, 310, 4000])
def test_dcc_half_bits_are_inside_s91_at_low_clocks(khz):
    """NMRA S-9.1 (Jun 2026) Table 2.1, transmitted: a 1 half bit 55-61 us, a 0 half bit
    95-123 us. Measured from the pin, not by the decoder model (which takes the decoder's
    wider 52-64 us): with H1 rounded down, 291 kHz gave 16 ticks, 54.98 us."""
    _, image = escgen.build(table("dcc_tx"), CLK_KHZ=khz)
    board = Board(pullups=0)
    m = Machine(image, board=board)
    m.host_rx_push(0, 0x03 | 0x74 << 8 | (0x03 ^ 0x74) << 16)
    m.run(int(8 * khz), stop_when_idle=False)
    lv = board.level(0)
    edges = [k for k in range(1, len(lv)) if lv[k] != lv[k - 1]]
    halves = [(b - a) * 1000 / khz for a, b in zip(edges, edges[1:])]
    assert len(halves) >= 2 * (14 + 3 * 9 + 1) - 1
    bad = [h for h in halves if not (55 <= h <= 61 or 95 <= h <= 123)]
    assert not bad, bad[:4]
    assert not m.ff.valid


def test_an_assert_with_a_semicolon_is_refused():
    t = table("midi_tx")
    t["asserts"] = ["BIT > 0, a message; cut short by the assembler"]
    with pytest.raises(escgen.TableError, match="comment"):
        escgen.generate(t)


def test_dmx512_packets():
    """At CLK_KHZ 5000 (a bit is 20 ticks) so two whole packets fit a short run."""
    t = table("dmx512_tx")
    _, image = escgen.build(t, CLK_KHZ=5000)
    slots = [0] + [(7 * i + 1) & 0xFF for i in range(1, 512)]
    for w in range(128):
        image.tape[w] = sum(slots[4 * w + j] << (8 * j) for j in range(4))
    rx = DmxRx(0, clock_hz=5e6)
    m = Machine(image, board=Board(rx))
    m.run(250_000, stop_when_idle=False)
    assert len(rx.packets) >= 1 and not rx.violations, rx.violations
    p = rx.packets[0]
    assert p["slots"] == slots                    # start code 0, then 511 channels
    assert p["break_us"] >= 92 and p["mab_us"] >= 12
    assert not m.ff.valid


def test_ws2812_frames():
    _, image = escgen.build(table("ws2812_gen"))
    colours = [0x00FF00, 0xFF0000, 0x0000FF, 0x123456, 0xABCDEF]
    image.tape[0] = len(colours)
    for i, c in enumerate(colours):
        image.tape[1 + i] = c
    dec = Ws2812Decoder(0, reset_us=280)
    m = Machine(image, board=Board(dec))
    m.run(40_000, stop_when_idle=False)
    assert dec.frames[:2] == [colours, colours] and not dec.violations, dec.violations
    assert not m.ff.valid


@pytest.mark.parametrize("khz", [25000, 33000, 50000])
def test_ws2801_frames(khz):
    """v3: a WS2801 chain against the chain model: three latches of the five colours, every
    bit steady at its rising edge; a sixth LED on the chain gets nothing."""
    from escmodels.ws2801 import Ws2801Chain
    _, image = escgen.build(table("ws2801_tx"), CLK_KHZ=khz)
    colours = [0x00FF00, 0xFF0000, 0x0000FF, 0x123456, 0xABCDEF]
    image.tape[0] = len(colours)
    for i, c in enumerate(colours):
        image.tape[1 + i] = c
    chain = Ws2801Chain(0, 1, 6, tick_ns=1e6 / khz)
    m = Machine(image, board=Board(chain, pullups=0))
    m.run(khz * 3, stop_when_idle=False)              # 3 ms: three frames and their latches
    assert chain.latches[:3] == [colours] * 3 and not chain.violations, chain.violations
    assert not m.ff.valid


def test_carrier_on_an_idle_high_pin():
    """On an idle-high pin the carrier pulses go low and every burst ends high: the
    leader is 342 low pulses of C_HIGH ticks, and the pin is high between bursts."""
    t = table("nec_tx_gen")
    t["pins"]["IR"]["idle"] = 1
    for phases in t["symbols"].values():                   # the spaces are idle: now high
        for levels, _ in phases:
            levels.update({p: 1 for p, v in levels.items() if v == 0})
    t["source"] = {"kind": "constant", "words": [0x00FF00FF]}
    t["packet"] = {}
    _, image = escgen.build(t, CLK_KHZ=2500)                 # CHECKED, or TableError
    board = Board(pullups=0xFF)
    m = Machine(image, board=board)
    m.run(2500 * 70, stop_when_idle=False)                  # one 68 ms frame
    lv = board.level(0)
    lows, k = [], 0
    while k < len(lv):
        if lv[k] == 0:
            j = k
            while j < len(lv) and lv[j] == 0:
                j += 1
            lows.append((k, j - k))
            k = j
        else:
            k += 1
    period, high = (2500 * 10 + 190) // 380, ((2500 * 10 + 190) // 380 + 1) // 3
    assert all(n == high for _, n in lows)                  # every pulse low for C_HIGH
    assert [s for s, _ in lows[1:342]] == [lows[0][0] + i * period for i in range(1, 342)]
    assert len(lows) == 342 + 33 * 22 and lv[-1] == 1 and not m.ff.valid


def test_nec_frames_from_a_table():
    """Carrier bursts and pulse-distance bits from a table, at a 2.5 MHz timebase (the
    receiver model's tick is 400 ns): two frames decoded, 342 + 33 x 22 carrier pulses
    each, every burst at its nominal distance, 1/3 duty, one acknowledgement each."""
    from escmodels import NecReceiver
    _, image = escgen.build(table("nec_tx_gen"), CLK_KHZ=2500)
    frames = [(0x5A, 0xC3), (0x00, 0xFF)]
    raw = [a | ((a ^ 0xFF) << 8) | (c << 16) | ((c ^ 0xFF) << 24) for a, c in frames]
    host = HostScript([(100, 0, raw[0]), (200, 0, raw[1])], drain=[0], poll=1000)
    rx = NecReceiver(0, tick_ns=400.0)
    board = Board(rx, host)
    m = Machine(image, board=board)
    host.machine = m
    m.run(2 * (33_750 + 32 * 5_625 + 1_500 + 100_000) + 10_000, stop_when_idle=False)  # + 40 ms gaps
    assert rx.frames() == frames, rx.events
    assert not board.errors(), board.errors()
    assert rx.pulses == ([342] + [22] * 33) * 2
    starts = [s for s, _ in rx.marks]
    assert starts[1] - starts[0] == 2500 * 27 // 2              # leader to first bit, exact
    for i in range(32):
        bit = raw[0] >> i & 1
        assert starts[i + 2] - starts[i + 1] == (2500 * 9 // 4 if bit else 2500 * 9 // 8)
    assert host.received[0] == [1, 1] and not m.ff.valid


def test_the_pages_own_protocol(tmp_path):
    """docs/18's table for a remote nobody makes: the sizes the page gives, both ends certified, and words
    across one wire, from the transmitter's host to the receiver's (at 2.5 MHz, to be quick)."""
    import re
    from escasm import assemble_file
    doc = (ROOT / "docs" / "18-PROTOCOLS-AS-DATA.md").read_text(encoding="utf-8")
    section = doc.split("## A protocol of your own")[1].split("\n## ")[0]
    path = tmp_path / "blinds_tx.yaml"
    path.write_text(re.search(r"```yaml\n(.*?)```", section, re.S)[1], encoding="utf-8")
    for build, name in ((escgen.build, "blinds_tx"), (escgen.build_rx, "blinds_tx_rx")):
        text, image = build(escgen.load(path))
        assert f"{name}.asm ({sum(1 for w in image.words if w)} words, CHECKED)" in section
        (tmp_path / f"{name}.asm").write_text(text, encoding="utf-8")
    both = re.search(r"```asm\n(.*?)```", section, re.S)[1]
    (tmp_path / "both.asm").write_text(
        ".equ blinds_tx.CLK_KHZ, 2500\n.equ blinds_tx_rx.CLK_KHZ, 2500\n" + both, encoding="utf-8")
    m = Machine(assemble_file(tmp_path / "both.asm"), record=False,
                board=lambda t, out, oe: 0xFD | (out & oe & 1) << 1)
    for word in (0xA53C, 0x0001, 0xFFFF):
        m.host_rx_push(0, word)
        got = None
        for _ in range(80):
            m.run(2500, stop_when_idle=False)
            got = m.host_tx_pop(1)
            if got is not None:
                break
        assert got == word
    assert not m.ff.valid
