"""Firmware on the ISS against bus models: protocol results AND waveform timing.

The same board models are reused by the RTL co-simulation, so each firmware check
runs on both independent implementations.
"""

from pathlib import Path

import pytest

from escasm import assemble, assemble_file
from escmodels import (Board, Device, HostScript, I2cTarget, OneWireDevice, SpiTarget, UartRx, UartTx,
                       Ws2812Decoder, crc8_maxim)

FW = Path(__file__).resolve().parents[2] / "firmware"
TICK_NS = 40.0  # 25 MHz


def run(fw, board, ticks, script=None):
    """Run for exactly `ticks` cycles (never stop early: receivers need the tail)."""
    from esciss import Machine
    m = Machine(assemble_file(FW / fw), board=board)
    if script is not None:
        script.machine = m
    m.run(ticks, stop_when_idle=False)
    return m


def scl_periods(board, pin):
    lv = board.level(pin)
    falls = [t for t in range(1, len(lv)) if lv[t - 1] == 1 and lv[t] == 0]
    return [b - a for a, b in zip(falls, falls[1:])]


def test_uart_tx_115200():
    rx = UartRx(0, 25e6 / 115200)
    board = Board(rx)
    m = run("uart_tx.asm", board, 30000)
    assert rx.bytes == [0x55, 0x4B, 0x21, 0x0A]
    assert not board.errors()
    assert m.dbg_read(0, 7) >> 2 & 3 == 2          # HALTED
    assert m.dbg_read(0, 14) >> 31 == 0             # no fault


@pytest.mark.parametrize("khz, baud", [(2247, 115200), (2359, 115200), (3300, 115200),
                                       (5702, 115200), (427, 9600), (22809, 460800),
                                       (45619, 921600)])
def test_uart_tx_rate_is_inside_v14_where_it_builds(khz, baud):
    """ITU-T V.14 3: a sender within +1% to -2.5% (the basic range). The bit is the nearest
    tick unless that is over 1% fast, then one tick longer: at 2359, 5702, 427 (9600 baud),
    22809 (460800) and 45619 kHz (921600) the nearest was 1.0 to 1.1% fast, and the tick
    more is inside; 2247 kHz is the escert floor at 115200 (20 ticks, -2.47%). The receiver
    model holds every character to the range."""
    from escasm import assemble
    from esciss import Machine
    image = assemble(f".equ uart_tx.CLK_KHZ, {khz}\n.equ uart_tx.BAUD, {baud}\n"
                     f'.include "uart_tx.asm"\n', base_dir=FW)
    rx = UartRx(0, khz * 1000 / baud, table="basic")
    board = Board(rx)
    m = Machine(image, board=board)
    m.run(int(16 + 50 * khz * 1000 / baud), stop_when_idle=False)
    assert rx.bytes == [0x55, 0x4B, 0x21, 0x0A] and not board.errors(), board.errors()
    assert len(rx.rates) == 4 and not m.ff.valid


@pytest.mark.parametrize("khz, baud", [(2330, 115200), (3144, 115200), (195, 9600),
                                       (12579, 460800)])
def test_uart_tx_clock_with_no_bit_inside_v14_is_refused(khz, baud):
    """20 ticks would be over 1% fast and 21 over 2.5% slow (and the like): the asserts
    refuse the build."""
    from escasm import AsmError, assemble
    with pytest.raises(AsmError, match="V.14"):
        assemble(f".equ uart_tx.CLK_KHZ, {khz}\n.equ uart_tx.BAUD, {baud}\n"
                 f'.include "uart_tx.asm"\n', base_dir=FW)


def i2c_cmd(addr7, reg, data=0, write=False, read=False):
    return (addr7 << 24) | (reg << 16) | (data << 8) | (1 if write else 0) | (2 if read else 0)


@pytest.mark.parametrize("stretch", [0, 37, 400])
def test_i2c_fast_mode_write_then_read(stretch):
    target = I2cTarget(scl=2, sda=3, addr7=0x42, regs={5: 0x00, 6: 0x5C}, mode="fast",
                       tick_ns=TICK_NS, stretch_ticks=stretch)
    gap = 3500 + 40 * stretch
    script = HostScript([(50, 0, i2c_cmd(0x42, 5, 0xA5, write=True)),
                         (50 + gap, 0, i2c_cmd(0x42, 5, read=True)),
                         (50 + 2 * gap, 0, i2c_cmd(0x42, 6, read=True))], drain=[0], poll=500)
    board = Board(target, script)
    m = run("i2c_ctrl.asm", board, 50 + 3 * gap + 1000, script)
    results = script.received[0]
    assert results == [0x0000, 0x00A5, 0x005C], [hex(r) if r is not None else r for r in results]
    assert target.regs[5] == 0xA5
    assert not board.errors(), board.errors()
    periods = scl_periods(board, 2)
    assert min(periods) * TICK_NS >= 2500, f"fSCL above 400 kHz: min period {min(periods)} ticks"
    if stretch == 0:
        # typical bit period close to the 400 kHz ceiling: 72 ticks (347 kHz) since v1.6,
        # which watches for SCL's rise only once its release is due (certified at any clock)
        typical = sorted(periods)[len(periods) // 2]
        assert typical <= 72, typical
    assert m.dbg_read(0, 14) >> 31 == 0


def i2c_standard_image(i2c_khz=100):
    from escasm import assemble
    return assemble(f'.equ i2c_ctrl.I2C_KHZ, {i2c_khz}\n.include "i2c_ctrl.asm"\n', base_dir=FW)


def i2c_standard_run(image, stretch=0):
    from esciss import Machine
    target = I2cTarget(scl=2, sda=3, addr7=0x42, regs={5: 0x00, 6: 0x5C}, mode="standard",
                       tick_ns=TICK_NS, stretch_ticks=stretch)
    gap = 14000 + 40 * stretch
    script = HostScript([(50, 0, i2c_cmd(0x42, 5, 0xA5, write=True)),
                         (50 + gap, 0, i2c_cmd(0x42, 5, read=True)),
                         (50 + 2 * gap, 0, i2c_cmd(0x42, 6, read=True))], drain=[0], poll=500)
    board = Board(target, script)
    m = Machine(image, board=board)
    script.machine = m
    m.run(50 + 3 * gap + 2000, stop_when_idle=False)
    return m, board, target, script


@pytest.mark.parametrize("stretch", [0, 400])
def test_i2c_standard_mode_write_then_read(stretch):
    """I2C_KHZ 100: the same controller with UM10204's Standard-mode limits, judged by the
    target model's Standard-mode checker (tLOW >= 4.7 us, tHIGH >= 4.0 us, tSU;STA >= 4.7 us,
    tHD;STA and tSU;STO >= 4.0 us, tBUF >= 4.7 us, tSU;DAT >= 250 ns, fSCL <= 100 kHz)."""
    m, board, target, script = i2c_standard_run(i2c_standard_image(), stretch)
    results = script.received[0]
    assert results == [0x0000, 0x00A5, 0x005C], [hex(r) if r is not None else r for r in results]
    assert target.regs[5] == 0xA5
    assert not board.errors(), board.errors()
    assert min(scl_periods(board, 2)) * TICK_NS >= 10000
    assert m.dbg_read(0, 14) >> 31 == 0


def test_i2c_fast_mode_fails_the_standard_mode_checker():
    """The control: the default (Fast-mode) image, judged by the Standard-mode checker, must
    be caught, so the test above is a check of the Standard-mode timing."""
    _, board, _, _ = i2c_standard_run(i2c_standard_image(400))
    assert board.errors()


def test_i2c_address_nack():
    target = I2cTarget(scl=2, sda=3, addr7=0x42, mode="fast", tick_ns=TICK_NS)
    script = HostScript([(50, 0, i2c_cmd(0x17, 1, 0x99, write=True))], drain=[0], poll=500)
    board = Board(target, script)
    run("i2c_ctrl.asm", board, 4000, script)
    res = script.received[0][0]
    # address byte NACKed; the controller still clocks out the remaining bytes (no ACK
    # from anyone), so all three ACK bits read as NACK.
    assert res == 0x0700, hex(res)
    assert not board.errors()


@pytest.mark.parametrize("mode", [0, 1, 2, 3])
def test_spi_modes(mode):
    target = SpiTarget(sck=4, mosi=5, miso=6, cs=7, mode=mode, reply=b"\x3C\xC3\x81")
    script = HostScript([(20, 2, mode)] + [(100 + 10 * i, 2, w) for i, w in
                                            enumerate([0x1A5, 0x05A])] +
                        [(2000, 2, 0x0F0)], drain=[2], poll=300)
    board = Board(target, script)
    run("spi_ctrl.asm", board, 6000, script)
    got = script.received[2]
    assert target.frames == [[0xA5, 0x5A], [0xF0]], target.frames
    assert got == [0x3C, 0xC3, 0x81], got
    assert not board.errors(), board.errors()


@pytest.mark.parametrize("gap_bits,baud_err", [(1.0, 0.0), (0.0, 0.0), (0.0, +0.02), (0.0, -0.02)])
def test_uart_rx_115200(gap_bits, baud_err):
    """Back-to-back frames and a +/-2 % peer baud mismatch, all 256 byte values."""
    data = bytes(range(256))
    tpb = 25e6 / 115200 * (1 + baud_err)
    tx = UartTx(1, tpb, data, start=500, gap_bits=gap_bits)
    board = Board(tx)
    script = HostScript([], drain=[1], poll=1400)
    board.devices.append(script)
    run("uart_rx.asm", board, tx.end + 4000, script)
    got = script.received[1]
    assert got == list(data), f"{len(got)} bytes; first diff at " \
        f"{next((i for i, (a, b) in enumerate(zip(got, data)) if a != b), None)}"


def _uart_rx_gaps(baud, khz, gaps, rate=0.0, stop=1.0, wake_bits=None):
    """uart_rx at khz against UartTx with each gap between bytes (in bit times) and four
    start phases, the sender `rate` fast (a fraction; negative: slow) with a stop element
    of `stop` elements; returns the (gap, start) pairs that were misread or faulted. With
    `wake_bits`, the idle wait times out that many bits after a stop bit (0.67 s
    otherwise), so the longer gaps also cross the timeout path."""
    from escasm import assemble
    from esciss import Machine
    wake = "" if wake_bits is None else \
        f".equ uart_rx.WAKE, {wake_bits * ((khz * 1000 + baud // 2) // baud)}\n"
    image = assemble(f".equ uart_rx.CLK_KHZ, {khz}\n.equ uart_rx.BAUD, {baud}\n{wake}"
                     f'.include "uart_rx.asm"\n', base_dir=FW)
    data = bytes([0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x7E, 0x81] * 2)
    tpb = khz * 1000 / baud / (1 + rate)
    bad = []
    for gap in gaps:
        for start in (500, 501, 502, 503):
            tx = UartTx(1, tpb, data, start=start, gap_bits=gap, stop_bits=stop)
            script = HostScript([], drain=[1], poll=97)
            board = Board(tx, script)
            m = Machine(image, board=board)
            script.machine = m
            m.run(tx.end + 20 * round(tpb) + 2000, stop_when_idle=False)
            if script.received[1] != list(data) or m.ff.valid:
                bad.append((gap, start))
    return bad


# Receivers that anchor their sampling on the RDTIME after a WAITP (docs/14 idiom 16):
# (module, its parameters, context, pin, start level, ticks per bit, first edge, bits from
# one start edge to the next back to back, bits at the start level for a 0x00 byte (start,
# data, even parity), its constant, and the one before 27 December, which left out that a SAMPLE
# reads the pin two ticks before its deadline)
NEW, OLD = "(3 * BIT - 19) // 2", "(3 * BIT - 23) // 2"
ANCHORED = {
    "uart_rx 217": ("uart_rx", "", 1, 1, 0, 217, 1000, 10, 9, "FIRST - 8", "FIRST - 10"),
    "uart_rx 30": ("uart_rx", ".equ uart_rx.CLK_KHZ, 3456\n", 1, 1, 0, 30, 1000, 10, 9,
                   "FIRST - 8", "FIRST - 10"),
    "sbus_rx 250": ("sbus_rx", "", 0, 0, 1, 250, 20000, 12, 10, NEW, OLD),
    "sbus_rx 40": ("sbus_rx", ".equ sbus_rx.BAUD, 625000\n", 0, 0, 1, 40, 20000, 12, 10, NEW, OLD),
    "modbus_rtu 1302": ("modbus_rtu", "", 0, 1, 0, 1302, 120000, 11, 10, NEW, OLD),
    "modbus_rtu 100": ("modbus_rtu", ".equ modbus_rtu.BAUD, 250000\n", 0, 1, 0, 100, 120000, 11,
                       10, NEW, OLD),
    "modbus_full 1302": ("modbus_full", "", 0, 1, 0, 1302, 120000, 11, 10, NEW, OLD),
}


def _anchor_errors(case, old=False):
    """For a start edge at each of 8 consecutive ticks (every phase of the slot, twice), and
    for a second byte back to back after it: the tick at which the first SAMPLE reads the pin
    (its deadline, tmr after the SETT, less the synchroniser's 2) minus the ideal centre of
    data bit 0 (edge + 1.5 bits). The bytes are 0x00 (start, data and even parity at the
    start level). With `old`, the module's earlier constant."""
    from escasm import assemble
    from esciss import Machine
    mod, params, ctx, pin, lvl, bit, e0, nxt, act, new_c, old_c = ANCHORED[case]
    src = (FW / f"{mod}.asm").read_text()
    assert src.count(new_c) >= 1
    if old:
        src = src.replace(new_c, old_c)
    image = assemble(params.replace(f"{mod}.", "") + src, base_dir=FW)

    class Frames(Device):
        def __init__(self, starts):
            self.starts = starts

        def step(self, t, bus):
            active = any(s <= t < s + act * bit for s in self.starts)
            return (1 << pin, 0) if active != bool(lvl) else (0, 0)    # (1 << pin): low

    errs = []
    for e in range(e0, e0 + 8):
        m = Machine(image, board=Board(Frames([e, e + nxt * bit])))
        m.run(e + (nxt + 3) * bit, stop_when_idle=False)
        for edge in (e, e + nxt * bit):
            tmr = next(c["post"]["tmr"] for c in m.commits if c["ctx"] == ctx and c["t"] > edge
                       and edge + 1.25 * bit <= c["post"]["tmr"] <= edge + 1.75 * bit)
            errs.append(tmr - 2 - (edge + 1.5 * bit))
    return errs


@pytest.mark.parametrize("case", sorted(ANCHORED))
def test_receivers_sample_at_the_bit_centre(case):
    """The anchor error is the slot's quantisation only, centred: -1.5..+1.5 ticks for an odd
    number of ticks per bit, -2..+1 for an even one; first byte and back to back. The
    constants before these put the deadline there and so read the pin 2 ticks early (this test
    then looked at the deadline too). The negative control puts them back."""
    errs = _anchor_errors(case)
    worst = 1.5 if ANCHORED[case][5] % 2 else 2.0
    assert max(abs(x) for x in errs) <= worst and abs(sum(errs) / len(errs)) <= 0.5, errs
    old = _anchor_errors(case, old=True)
    assert max(abs(x) for x in old) > worst and sum(old) / len(old) <= -2, old


def test_uart_rx_every_gap_from_54_ticks_per_bit():
    """Every gap between bytes, back to back to 4 idle bits, at 54.3 ticks per bit (460800
    baud at 25 MHz). An earlier firmware pushed each byte before watching the line again
    and lost back-to-back bytes here (a real STM32 showed it, test_real_devices.py)."""
    assert _uart_rx_gaps(460800, 25000, [g / 4 for g in range(17)]) == []


# ITU-T V.14 (03/93): the basic range, +1% to -2.5% (sec. 3), the stop element up to 12.5%
# short at the fast end (sec. 7.2), characters with any gap between them (sec. 4)
V14_BASIC = {"fast, stop 12.5% short": (0.01, 0.875), "slow": (-0.025, 1.0),
             "nominal": (0.0, 1.0)}


@pytest.mark.parametrize("khz", [3399, 3512])
@pytest.mark.parametrize("corner", sorted(V14_BASIC))
def test_uart_rx_reads_every_gap_in_v14_basic_range_at_its_floor(corner, khz):
    """30 ticks per bit (the .assert floor) at both of its worst clocks, the ideal bit 29.51
    and 30.49 ticks: every gap from back to back to 4 idle bits, the idle wait's timeout cut
    to 3 bits so the longer gaps cross it. The earlier firmware, floor 28, lost bytes 2 to
    2.8 idle bits apart even from an exact sender, and at 54 ticks per bit still lost some
    from a fast one (a start edge in the 16 ticks between a push and the next WAITP). At 29
    ticks (3,284 kHz) this program loses a fast sender's bytes back to back (below)."""
    rate, stop = V14_BASIC[corner]
    assert _uart_rx_gaps(115200, khz, [g / 4 for g in range(17)], rate, stop, 3) == []


def test_uart_rx_one_tick_under_its_floor_loses_bytes():
    """The negative control of the floor: at 29 ticks per bit, the ideal bit 28.51, a sender
    1% fast with its stop 12.5% short loses bytes sent back to back. The assert is lowered
    to build it."""
    from escasm import assemble
    from esciss import Machine
    text = (FW / "uart_rx.asm").read_text()
    assert ".assert BIT >= 30," in text
    image = assemble(".equ CLK_KHZ, 3284\n" + text.replace(".assert BIT >= 30,", ".assert BIT >= 29,")
                     .replace(".default CLK_KHZ, 25000", ""), base_dir=FW)
    data = bytes([0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x7E, 0x81] * 2)
    tx = UartTx(1, 3284000 / 115200 / 1.01, data, start=500, gap_bits=0, stop_bits=0.875)
    script = HostScript([], drain=[1], poll=97)
    m = Machine(image, board=Board(tx, script))
    script.machine = m
    m.run(tx.end + 3000, stop_when_idle=False)
    assert script.received[1] != list(data)


def test_uart_rx_reads_v14_extended_range_from_71_ticks_per_bit():
    """V.14's extended range (+2.3%, the stop 25% short) at 71 ticks per bit, the receiver's
    own bit 0.49 tick long (the ideal 70.51), every gap. At 69 (the ideal 69.49) it loses
    bytes sent back to back: the next start edge, 0.155 bits after the stop's sample, is
    seen a few ticks late, and that byte's short stop has ended by its own sample. That is
    the limit its header states."""
    assert _uart_rx_gaps(115200, 8123, [g / 4 for g in range(17)], 0.023, 0.75, 3) == []
    assert _uart_rx_gaps(115200, 8005, [0], 0.023, 0.75) != []


def test_ws2812_chain():
    dec = Ws2812Decoder(0, TICK_NS)
    script = HostScript([(30, 3, 0x102030), (40, 3, 0x010203), (2000, 3, 6)], drain=[3], poll=97)
    board = Board(dec, script)
    m = run("ws2812.asm", board, 16000, script)          # the frame, then a 300 us latch
    dec.finish()
    expect = [(0x102030 + i * 0x010203) & 0xFFFFFF for i in range(6)]
    assert dec.frames == [expect], (dec.frames, expect)
    assert script.received[3] == [1]
    assert not board.errors(), board.errors()
    assert m.dbg_read(3, 14) >> 31 == 0, "no admission fault: firmware kept up"


def test_onewire_read_rom():
    rom = bytes([0x28, 0xAA, 0x01, 0x02, 0x03, 0x04, 0x05])
    rom += bytes([crc8_maxim(rom)])
    dev = OneWireDevice(1, rom, TICK_NS)
    cmds = [(30, 3, 0x80000033)] + [(40000 + 20000 * i, 3, 0xFF) for i in range(8)]
    script = HostScript(cmds, drain=[3], poll=500)
    board = Board(dev, script)
    run("onewire.asm", board, 220000, script)
    got = script.received[3]
    assert got[0] == 0x100 | 0xFF or got[0] >> 8 == 1, hex(got[0])   # presence seen
    data = bytes(v & 0xFF for v in got[1:9])
    assert dev.written[0] == 0x33
    assert data == rom and crc8_maxim(data[:7]) == data[7], data.hex()
    assert not board.errors(), board.errors()


def test_concurrent_uart_tx_rx_and_i2c():
    """V1 must-ship: UART TX + UART RX + I2C controller simultaneously, one image."""
    tx_dec = UartRx(0, 25e6 / 115200)                    # decodes our TX
    peer = UartTx(1, 25e6 / 115200, b"hello", start=700, gap_bits=0.0)  # feeds our RX
    i2c = I2cTarget(2, 3, 0x42, {9: 0x77}, mode="fast", tick_ns=TICK_NS, stretch_ticks=50)
    script = HostScript([(100, 0, i2c_cmd(0x42, 9, 0x33, write=True)),
                         (4500, 0, i2c_cmd(0x42, 9, read=True))], drain=[0, 1], poll=700)
    board = Board(tx_dec, peer, i2c, script)
    m = run("combo_uart_i2c.asm", board, 13000, script)
    assert tx_dec.bytes == [0x55, 0x4B, 0x21, 0x0A]
    assert script.received[1] == list(b"hello")
    assert script.received[0] == [0x0000, 0x0033] and i2c.regs[9] == 0x33
    assert not board.errors(), board.errors()
    assert m.dbg_read(0, 14) >> 31 == 0


TWO_BANKS_IDCODE = 0x4BA00477


def two_banks_world(mode=3):
    """combo_two_banks.asm's surroundings: PS/2 host and JTAG TAP on bank A, SPI target
    and UART receiver on bank B, and one host script for all four mailboxes."""
    from escmodels import JtagTap, Ps2Host, SplitBoard
    ps2 = Ps2Host(0, 1)
    tap = JtagTap(4, 5, 6, 7, idcode=TWO_BANKS_IDCODE)
    script = HostScript([(20, 2, mode), (100, 2, 0x1A5), (110, 2, 0x05A), (30, 0, 0x1C),
                         (40, 1, 0), (2000, 2, 0x0F0), (9000, 0, 0x5A), (9100, 1, 0)],
                        drain=[0, 1, 2], poll=300)
    spi = SpiTarget(sck=0, mosi=1, miso=2, cs=3, mode=mode, reply=b"\x3C\xC3\x81")
    uart = UartRx(4, 25e6 / 115200)
    board_a = Board(ps2, tap, script)
    board_b = SplitBoard(spi, uart, outputs=0b11011)          # MISO (B2) is the input
    return board_a, board_b, script, ps2, spi, uart


@pytest.mark.parametrize("mode", [0, 3])
def test_two_banks_four_protocols_at_once(mode):
    """v1.2: PS/2 and JTAG on bank A while SPI and UART run on bank B, eleven signals,
    each checked by its own independent model; nobody's timing moves (fixed slots)."""
    from esciss import Machine
    board_a, board_b, script, ps2, spi, uart = two_banks_world(mode)
    m = Machine(assemble_file(FW / "combo_two_banks.asm"), board=board_a, board_b=board_b)
    script.machine = m
    m.run(60_000, stop_when_idle=False)
    assert ps2.bytes == [0x1C, 0x5A], ps2.bytes
    assert script.received[0] == [1, 1]
    assert script.received[1] == [TWO_BANKS_IDCODE] * 2
    assert spi.frames == [[0xA5, 0x5A], [0xF0]], spi.frames
    assert script.received[2] == [0x3C, 0xC3, 0x81]
    assert uart.bytes == [0x55, 0x4B, 0x21, 0x0A]
    assert not board_a.errors() and not board_b.errors(), board_a.errors() + board_b.errors()
    assert not m.ff.valid
    # bank B carried SPI and UART while bank A carried PS/2 and JTAG, in the same run
    assert any(p["ob"] != 0x1F for p in m.pins[:2000])
    assert any(p["uio_oe"] & 0x03 for p in m.pins[:5000])
    # MISO (B2) is an input: its output side stays released (high) throughout
    assert all(p["ob"] & 0b00100 for p in m.pins)


# --------------------------------------------------------------------------- v1.1 tape


EEPROM_SCRIPT = [("write", 0x50, 0x10, [0xDE, 0xAD, 0xBE, 0xEF]),   # page write
                 ("read", 0x50, 0x10, 4),                          # random read (Sr)
                 ("probe", 0x51),                                  # foreign address
                 ("cur", 0x50, 2),                                 # current-address read
                 ("write", 0x50, 0x1E, [1, 2, 3]),                 # page roll-over
                 ("read", 0x50, 0x18, 1)]


@pytest.mark.parametrize("mode,ticks", [("standard", 330_000), ("fast", 110_000)])
def test_i2c_eeprom_emulator(mode, ticks):
    """A 24C02 in firmware, its memory in the tape, against a scripted controller that
    checks the target's timing (no SDA change with SCL high, tSU;DAT)."""
    from escmodels import I2cController
    from esciss import Machine
    image = assemble_file(FW / "i2c_eeprom.asm")
    for a in range(256):
        image.tape[a] = (a * 7 + 3) & 0xFF                 # preloaded contents
    ctl = I2cController(2, 3, EEPROM_SCRIPT, mode=mode)
    board = Board(ctl)
    m = Machine(image, board=board)
    m.run(ticks, stop_when_idle=False)
    assert not board.errors(), board.errors()
    r = ctl.results
    assert [x["acks"] for x in r] == [[True] * 6, [True] * 3, [False], [True], [True] * 5, [True] * 3]
    assert r[1]["data"] == [0xDE, 0xAD, 0xBE, 0xEF]
    assert r[3]["data"] == [(0x14 * 7 + 3) & 0xFF, (0x15 * 7 + 3) & 0xFF]   # pointer moved on
    assert m.tape[0x1E:0x20] == [1, 2] and m.tape[0x18] == 3 and r[5]["data"] == [3]
    assert not m.ff.valid and m.ctx[0].min_lead == 2     # every edge admitted, lead 2


class RestlessPins(Device):
    """Pins the program does not use, each driven the other way at random moments."""

    def __init__(self, pins, seed, every):
        import random
        self.pins, self.every, self.rng = pins, every, random.Random(seed)
        self.next, self.v = {p: self.rng.randrange(every) for p in pins}, dict.fromkeys(pins, 0)

    def step(self, t, bus):
        low = high = 0
        for p in self.pins:
            if t >= self.next[p]:
                self.v[p] ^= 1
                self.next[p] = t + 1 + self.rng.randrange(self.every)
            if self.v[p]:
                high |= 1 << p
            else:
                low |= 1 << p
        return low, high


@pytest.mark.parametrize("every", [4, 40, 400])
@pytest.mark.parametrize("seed", range(4))
def test_i2c_eeprom_ignores_the_other_pins(seed, every):
    """On 26 December an ESP32 read and wrote the EEPROM while pins 0 and 1 floated: 205 of
    8,250 transfers failed. The wait for SCL to fall compared all eight pins, and took a second
    sample when another one had moved; an SCL that fell between the two was lost."""
    from escmodels import I2cController
    from esciss import Machine
    image = assemble_file(FW / "i2c_eeprom.asm")
    ctl = I2cController(2, 3, EEPROM_SCRIPT, mode="fast")
    board = Board(ctl, RestlessPins([0, 1, 4, 5, 6, 7], seed, every))
    m = Machine(image, board=board)
    m.run(110_000, stop_when_idle=False)
    assert not board.errors(), board.errors()
    r = ctl.results
    assert [x["acks"] for x in r] == [[True] * 6, [True] * 3, [False], [True], [True] * 5, [True] * 3]
    assert r[1]["data"] == [0xDE, 0xAD, 0xBE, 0xEF] and r[5]["data"] == [3]
    assert m.tape[0x1E:0x20] == [1, 2] and not m.ff.valid


CAN_FRAMES = [(0x123, 2, 0xDEAD0000, 0), (0x7FF, 8, 0x01020304, 0x05060708),
              (0x000, 0, 0, 0), (0x555, 8, 0xFFFFFFFF, 0x00000000)]


def test_can_tx_frames_decoded_by_independent_receiver():
    """CAN 2.0A at 250 kbit/s in firmware: CRC-15 and stuffing on-chip; a receiver model
    destuffs, checks the CRC and ACKs; the chip samples its ACK slot."""
    from escmodels import CanBus
    from esciss import Machine
    bus = CanBus(0, 1, 100)
    board = Board(bus)
    m = Machine(assemble_file(FW / "can_tx.asm"), board=board)
    acks = []
    for ident, dlc, w1, w2 in CAN_FRAMES:
        m.run(200, stop_when_idle=False)
        for w in ((ident << 16) | dlc, w1, w2):
            m.host_rx_push(0, w)
            m.run(50, stop_when_idle=False)
        m.run(40_000, stop_when_idle=False)
        acks.append(m.host_tx_pop(0))
        m.run(1, stop_when_idle=False)
    assert not board.errors(), board.errors()
    assert acks == [1, 1, 1, 1]
    got = [(f["id"], f["dlc"], f["data"], f["crc_ok"]) for f in bus.frames]
    want = [(i, d, list(((w1 << 32 | w2) >> (8 * (7 - k))) & 0xFF for k in range(d)), True)
            for i, d, w1, w2 in CAN_FRAMES]
    assert got == want


@pytest.mark.parametrize("khz", [8750, 10875, 12376, 24999, 33333])
def test_can_tx_bit_rate_is_nominal_at_any_clock(khz):
    """Each bit ends at the nearest tick to its place on the nominal grid, so the rate is
    250 kbit/s at any clock: measured from TXD by the bus model (bit lengths fractional,
    e.g. 43.5 ticks at 10.875 MHz), within 0.05% on every frame. 8.75 MHz is the lowest
    clock escert certifies. (can_tx once rounded every bit alike: 44-tick bits at 10.875 MHz,
    1.14% slow, most of the 1.58% Bosch CAN 2.0 part B 9 allows a node, crystal included.)"""
    from escasm import assemble
    from escmodels import CanBus
    from esciss import Machine
    bus = CanBus(0, 1, khz / 250)
    board = Board(bus)
    m = Machine(assemble(f'.equ can_tx.CLK_KHZ, {khz}\n.include "can_tx.asm"\n', base_dir=FW),
                board=board)
    acks = []
    for ident, dlc, w1, w2 in CAN_FRAMES:
        m.run(200, stop_when_idle=False)
        for w in ((ident << 16) | dlc, w1, w2):
            m.host_rx_push(0, w)
            m.run(50, stop_when_idle=False)
        m.run(40_000 * khz // 25000 + 20_000, stop_when_idle=False)
        acks.append(m.host_tx_pop(0))
        m.run(1, stop_when_idle=False)
    assert not board.errors(), board.errors()
    assert acks == [1, 1, 1, 1] and [f["crc_ok"] for f in bus.frames] == [True] * 4
    assert max(abs(f["rate_err"]) for f in bus.frames) < 0.0005, [f["rate_err"] for f in bus.frames]
    assert bus.frames[3]["raw_bits"] > 19 + 64 + 15 + 13      # stuff bits were inserted
    assert not m.ff.valid and m.ctx[0].min_lead == 3


def test_ps2_device_back_to_back_scancodes():
    """PS/2 keyboard side: the chip generates the clock and odd parity; scancodes pushed
    back to back must all arrive (the pre-fix firmware faulted ADMIT on the second)."""
    from escmodels import Ps2Host
    from esciss import Machine
    host = Ps2Host(4, 5)
    board = Board(host)
    m = Machine(assemble_file(FW / "ps2_device.asm"), board=board)
    for code in (0x1C, 0xF0):
        m.host_rx_push(1, code)
        m.run(20, stop_when_idle=False)
    m.run(50_000, stop_when_idle=False)
    acks = [m.host_tx_pop(1)]
    m.run(1, stop_when_idle=False)
    acks.append(m.host_tx_pop(1))
    for code in (0x1C, 0x5A, 0x00, 0xFF):
        m.host_rx_push(1, code)
        m.run(26_000, stop_when_idle=False)
        acks.append(m.host_tx_pop(1))                  # drain the ack, as a host would
        m.run(1, stop_when_idle=False)
    assert acks == [1] * 6
    assert host.bytes == [0x1C, 0xF0, 0x1C, 0x5A, 0x00, 0xFF], host.bytes
    assert not board.errors(), board.errors()
    assert not m.ff.valid


PS2_CONTEND = "    JZ    contend\n"                      # the check after each clock
PS2_RTS = "    GETP  r1                     ; DATA high too: low is a request to send\n"


def ps2_device_run(src=None, codes=(0x1C, 0xF0, 0x1C), **kw):
    """ps2_device (or a variant source) sending `codes` to a host model built with kw;
    returns the host, the acks and the board's errors."""
    from escmodels import Ps2Host
    from esciss import Machine
    from escasm import assemble
    host = Ps2Host(4, 5, **kw)
    board = Board(host)
    src = src if src is not None else (FW / "ps2_device.asm").read_text()
    m = Machine(assemble(src, base_dir=FW), board=board)
    for c in codes:
        m.host_rx_push(1, c)
        m.run(20, stop_when_idle=False)
    acks = []
    for _ in range(200):
        m.run(1000, stop_when_idle=False)
        while (a := m.host_tx_pop(1)) is not None:
            m.run(1, stop_when_idle=False)
            acks.append(a)
    return host, acks, board.errors() + ([str(m.ff)] if m.ff.valid else [])


@pytest.mark.parametrize("n", range(10))
def test_ps2_device_stops_and_resends_when_the_host_cuts_a_byte(n):
    """IBM: "The system can terminate transmission anytime during the first 10 clock
    cycles" (84F9735, System Receiving Data, step 3), and the keyboard then lets both lines
    go (Keyboards 101/102-key, Data Output: line contention). A host pulls CLK low 10 us
    after clock n of the second byte: ps2_device sees CLK low at its next check, stops and
    sends the byte again whole. Without the check it kept clocking under the host's pull
    and the byte was lost or garbled."""
    host, acks, errs = ps2_device_run(terminate=[(1, n)])
    assert host.bytes == [0x1C, 0xF0, 0x1C] and host.contentions == 1, host.bytes
    assert acks == [1] * 3 and not errs, errs
    src = (FW / "ps2_device.asm").read_text()
    assert src.count(PS2_CONTEND) == 1
    host, acks, errs = ps2_device_run(src.replace(PS2_CONTEND, ""), terminate=[(1, n)])
    assert host.bytes != [0x1C, 0xF0, 0x1C] or errs


@pytest.mark.parametrize("give_up_ms", [1.0, 3.0])
def test_ps2_device_waits_out_a_request_to_send(give_up_ms):
    """A host asks to send (CLK low 100 us, then DATA low, CLK let go). ps2_device takes no
    commands, and a keyboard sends only when CLK and DATA are both high (Keyboards 101/
    102-key, Data Output): it waits until the host gives up and lets DATA go, then sends.
    Without the DATA check it clocked its byte over the host's start bit."""
    host, acks, errs = ps2_device_run(rts=[(200.0, give_up_ms * 1000)])
    assert host.bytes == [0x1C, 0xF0, 0x1C] and host.requests == 1 and not errs, errs
    src = (FW / "ps2_device.asm").read_text()
    i = src.index(PS2_RTS)
    old = src[:i] + src[src.index("    ADDT  40\n", i):]                 # no DATA check
    host, acks, errs = ps2_device_run(old, rts=[(200.0, give_up_ms * 1000)])
    assert any("request to send" in e for e in errs), errs


def test_jtag_idcode_back_to_back():
    """JTAG controller: TAP reset, Shift-DR, IDCODE read, back to Run-Test/Idle; two
    requests back to back (the pre-fix firmware re-anchored under queued events)."""
    from escmodels import JtagTap
    from esciss import Machine
    tap = JtagTap(4, 5, 6, 7, idcode=0x4BA00477)
    board = Board(tap)
    m = Machine(assemble_file(FW / "jtag_idcode.asm"), board=board)
    m.host_rx_push(2, 0)
    m.run(10, stop_when_idle=False)
    m.host_rx_push(2, 0)
    got = []
    for _ in range(2):
        m.run(6000, stop_when_idle=False)
        got.append(m.host_tx_pop(2))
        m.run(1, stop_when_idle=False)
    assert got == [0x4BA00477, 0x4BA00477] and tap.state == "RTI"
    assert not board.errors() and not m.ff.valid


def test_jtag_resets_from_every_tap_state_at_the_half_period_floor():
    from escmodels.jtag import BYPASS, JtagTap, NEXT
    from escert import certify
    from esciss import Machine

    src = (FW / "jtag_idcode.asm").read_text()
    im = assemble(".equ CLK_KHZ, 17500\n" + src, base_dir=FW)
    assert [c.status for c in certify(im)] == ["CHECKED"]
    for state in NEXT:
        tap = JtagTap(4, 5, 6, 7, idcode=0x96A53C81)
        tap.state, tap.ir = state, BYPASS
        board = Board(tap)
        m = Machine(im, board=board)
        m.host_rx_push(2, 0)
        m.run(2500, stop_when_idle=False)
        assert m.host_tx_pop(2) == tap.idcode and tap.state == "RTI", state
        assert tap.states[4] == "TLR" and len(tap.states) == 43, tap.states
        assert not board.errors() and not m.ff.valid, state


def test_jtag_rejects_the_uncertifiable_clock():
    from escasm import AsmError

    src = (FW / "jtag_idcode.asm").read_text()
    with pytest.raises(AsmError, match="at least 28 ticks"):
        assemble(".equ CLK_KHZ, 16250\n" + src, base_dir=FW)


# --------------------------------------------------------------------------- SWD

SWD = 2                                    # context of swd_idcode.asm
SWD_CONNECT_DPIDR = 0x80000004             # connect, then DP read of DPIDR (A = 0x0)
SWD_DPIDR, SWD_CTRLSTAT, SWD_RDBUFF = 0x04, 0x0C, 0x1C     # DP reads: RnW, A[2:3]
SWD_ABORT, SWD_SELECT = 0x00, 0x10                          # DP writes
SWD_AP_RD_C = 0x1E                         # AP read, A = 0xC (IDR with APBANKSEL 0xF)


def swd_session(target, commands, source=None, per_cmd=60_000):
    """Run swd_idcode.asm against `target`, one command at a time: each command is a
    tuple of host words (the command, and the write data for a write). Returns the
    (status, data) replies, the board and the machine. `target` may be a list of targets
    on the same pins (a multi-drop bus)."""
    from escasm import assemble
    from esciss import Machine
    board = Board(*target) if isinstance(target, list) else Board(target)
    image = assemble(source, base_dir=FW) if source else assemble_file(FW / "swd_idcode.asm")
    m = Machine(image, board=board)
    replies = []
    for words in commands:
        for w in words:
            m.host_rx_push(SWD, w)
            m.run(1, stop_when_idle=False)
        got = []
        for _ in range(per_cmd // 50):
            m.run(50, stop_when_idle=False)
            v = m.host_tx_pop(SWD)
            m.run(1, stop_when_idle=False)
            if v is not None:
                got.append(v)
            if len(got) == 2:
                break
        replies.append(tuple(got))
    return replies, board, m


def swclk_phases(board, pin=4):
    """(shortest high, shortest low) SWCLK phase in ticks, after the first edge."""
    lv = board.level(pin)
    edges = [t for t in range(1, len(lv)) if lv[t] != lv[t - 1]]
    hi = [b - a for a, b in zip(edges, edges[1:]) if lv[a] == 1]
    lo = [b - a for a, b in zip(edges, edges[1:]) if lv[a] == 0]
    return min(hi), min(lo)


@pytest.mark.parametrize("dpidr", [0x2BA01477, 0x0BB11477, 0x0BC12477, 0x6BA02477])
def test_swd_connect_and_read_dpidr(dpidr):
    """Line reset, JTAG-to-SWD (0xE79E), line reset, idle, DP read of DPIDR, on an SWJ-DP
    that powers up in JTAG; then a plain second read. Waveform: SWCLK phases >= H."""
    from escmodels import SwdTarget
    tgt = SwdTarget(4, 5, dpidr=dpidr)
    replies, board, m = swd_session(tgt, [(SWD_CONNECT_DPIDR,), (SWD_DPIDR,)])
    assert replies == [(1, dpidr), (1, dpidr)], [tuple(map(hex, r)) for r in replies]
    assert tgt.switches == 1 and tgt.line_resets == 1 and tgt.mode == "swd"
    assert [(r["apndp"], r["rnw"], r["a"], r["ack"]) for r in tgt.log] == [(0, 1, 0, 1)] * 2
    assert not board.errors(), board.errors()
    assert swclk_phases(board) >= (16, 16)
    assert not m.ff.valid and m.ctx[SWD].min_lead >= 3            # escert: >= 3


SWD_TAIL = "    ADDT  H\n    LDLC  8\nidle_bit:\n"


@pytest.mark.parametrize("idle, bad", [(8, False), (2, True)])
def test_swd_host_clocks_eight_idle_cycles_after_a_transaction(idle, bad):
    """ADIv5.2 (IHI 0031G) B4.1.1: after a transaction the host starts the next, keeps
    clocking idle cycles, or clocks at least 8 before it stops SWCLK. swd_idcode ends each
    one with a turnaround and 8 idle cycles; with its tail cut to 2 the model reports it."""
    from escmodels import SwdTarget
    src = (FW / "swd_idcode.asm").read_text()
    assert src.count(SWD_TAIL) == 1
    src = src.replace(SWD_TAIL, SWD_TAIL.replace("LDLC  8", f"LDLC  {idle}"))
    tgt = SwdTarget(4, 5)
    replies, board, m = swd_session(tgt, [(SWD_CONNECT_DPIDR,), (SWD_DPIDR,)], source=src)
    assert replies == [(1, 0x2BA01477)] * 2
    assert any("idle cycles after its last transaction" in e for e in board.errors()) == bad


def test_swd_ap_read_through_select_with_waits():
    """Writes (ABORT, SELECT), a WAITed access retried until OK, a posted AP read and
    RDBUFF: reads the AP's IDR."""
    from escmodels import SwdTarget
    tgt = SwdTarget(4, 5, waits=3, ap_regs={(0, 0xFC): 0x24770011})
    replies, board, m = swd_session(tgt, [
        (SWD_CONNECT_DPIDR,), (SWD_ABORT, 0x1E), (SWD_ABORT, 0x10),
        (SWD_SELECT, 0x000000F0), (SWD_AP_RD_C,), (SWD_RDBUFF,)])
    assert replies == [(1, 0x2BA01477), (1, 0), (1, 0), (0x301, 0), (1, 0), (1, 0x24770011)], \
        [tuple(map(hex, r)) for r in replies]
    assert tgt.writes == [(0, 0x0, 0x1E), (0, 0x0, 0x10), (0, 0x8, 0xF0)]
    assert [r["ack"] for r in tgt.log] == [1, 1, 1, 2, 2, 2, 1, 1, 1]
    assert not any(r.get("wdata_parity_error") for r in tgt.log)
    assert not board.errors(), board.errors()
    assert not m.ff.valid


def test_swd_wait_gives_up_after_wait_max():
    from escmodels import SwdTarget
    tgt = SwdTarget(4, 5, waits=1000)
    replies, board, m = swd_session(tgt, [(SWD_CONNECT_DPIDR,), (SWD_RDBUFF,)], per_cmd=120_000)
    assert replies == [(1, 0x2BA01477), ((64 << 8) | 2, 0)]
    assert [r["ack"] for r in tgt.log].count(2) == 64
    assert not board.errors(), board.errors()


def test_swd_fault_reported_and_cleared_by_abort():
    """A sticky STICKYERR makes the target FAULT (DPIDR and CTRL/STAT still answer OK);
    an ABORT write with STKERRCLR clears it."""
    from escmodels import SwdTarget
    tgt = SwdTarget(4, 5, sticky=1 << 5)
    replies, board, m = swd_session(tgt, [
        (SWD_CONNECT_DPIDR,), (SWD_RDBUFF,), (SWD_CTRLSTAT,), (SWD_ABORT, 1 << 2),
        (SWD_RDBUFF,), (SWD_CTRLSTAT,)])
    assert replies[:2] == [(1, 0x2BA01477), (4, 0)]
    assert replies[2][0] == 1 and replies[2][1] & (1 << 5)
    assert replies[3:5] == [(1, 0), (1, 0)]
    assert replies[5][0] == 1 and not replies[5][1] & (1 << 5)
    assert not board.errors(), board.errors()


def test_swd_read_parity_error_reported():
    from escmodels import SwdTarget
    tgt = SwdTarget(4, 5, bad_parity=1)
    replies, board, m = swd_session(tgt, [(SWD_CONNECT_DPIDR,), (SWD_DPIDR,)])
    assert replies == [(1 | 8, 0x2BA01477), (1, 0x2BA01477)]
    assert not board.errors(), board.errors()


def test_swd_no_response_backs_off_then_connects():
    """Without the switch sequence an SWJ-DP stays in JTAG and never answers: the line
    reads 0b111 (pull-up), the host stays off the line for a data phase, line resets,
    and reports; a connect then works."""
    from escmodels import SwdTarget
    tgt = SwdTarget(4, 5)
    replies, board, m = swd_session(tgt, [(SWD_DPIDR,), (SWD_CONNECT_DPIDR,)])
    assert replies == [(0x10 | 7, 0), (1, 0x2BA01477)]
    assert not board.errors(), board.errors()


def test_swd_back_to_back_commands():
    from escmodels import SwdTarget
    from esciss import Machine
    tgt = SwdTarget(4, 5)
    board = Board(tgt)
    m = Machine(assemble_file(FW / "swd_idcode.asm"), board=board)
    m.host_rx_push(SWD, SWD_CONNECT_DPIDR)
    m.run(1, stop_when_idle=False)
    m.host_rx_push(SWD, SWD_DPIDR)
    got = []
    for _ in range(400):
        m.run(50, stop_when_idle=False)
        v = m.host_tx_pop(SWD)
        m.run(1, stop_when_idle=False)
        if v is not None:
            got.append(v)
    assert got == [1, 0x2BA01477] * 2
    assert not board.errors() and not m.ff.valid


def test_swd_fastest_clock_h14():
    """H = 14 (SWCLK 893 kHz), the fastest certified setting."""
    from escasm import assemble
    from escert import certify
    from escmodels import SwdTarget
    src = ".equ H, 14\n" + (FW / "swd_idcode.asm").read_text()   # .default never overrides
    assert certify(assemble(src, base_dir=FW))[0].status == "CHECKED"
    tgt = SwdTarget(4, 5, dpidr=0x0BC12477)
    replies, board, m = swd_session(tgt, [(SWD_CONNECT_DPIDR,)], source=src)
    assert replies == [(1, 0x0BC12477)] and not board.errors()
    assert swclk_phases(board) == (14, 14)


SWD_WAKE_TARGETSEL = 0x40000018            # wake from dormant, then a TARGETSEL write
SWD_CONNECT_TARGETSEL = 0x80000018         # JTAG-to-SWD and line reset, then TARGETSEL
RP2040 = {"core 0": 0x01002927, "core 1": 0x11002927, "rescue": 0xF1002927}


def rp2040_bus():
    """RP2040's three SW-DPs (multi-drop, SWD protocol version 2) on the same two wires, all
    dormant at the start and all with DPIDR 0x0BC12477. Each has its own AP IDR value (AP
    0, IDR at 0xFC), so an AP read shows which one answered."""
    from escmodels import SwdTarget
    return {name: SwdTarget(4, 5, dpidr=0x0BC12477, swj=False, dormant=True, targetsel=ts,
                            ap_regs={(0, 0xFC): 0x04770031 + (k << 24)})
            for k, (name, ts) in enumerate(RP2040.items())}


def ap_idr(tgts):
    """Commands: SELECT APBANKSEL 0xF, AP read of IDR (posted), RDBUFF."""
    return [(SWD_SELECT, 0xF0), (SWD_AP_RD_C,), (SWD_RDBUFF,)]


def test_swd_wakes_and_selects_each_rp2040_dp():
    """SWD protocol version 2 (ADIv5.2 B5.3, B4.3.4): the wake from dormant, a line reset and
    a TARGETSEL write select one DP of the three; only it answers the DPIDR read and the AP
    read. Then a line reset and another TARGETSEL move to the next DP."""
    tgts = rp2040_bus()
    cmds = [(SWD_WAKE_TARGETSEL, RP2040["core 0"]), (SWD_DPIDR,)] + ap_idr(tgts)
    for name in ("core 1", "rescue"):
        cmds += [(SWD_CONNECT_TARGETSEL, RP2040[name]), (SWD_DPIDR,)] + ap_idr(tgts)
    replies, board, m = swd_session(list(tgts.values()), cmds)
    assert not board.errors(), board.errors()
    assert not m.ff.valid
    for k, name in enumerate(RP2040):
        sel, dpidr, _, _, idr = replies[5 * k:5 * k + 5]
        assert sel == (0, 0) and dpidr == (1, 0x0BC12477), (name, replies)
        assert idr == (1, 0x04770031 + (k << 24)), (name, [tuple(map(hex, r)) for r in replies])
    assert all(t.wakes == 1 for t in tgts.values())
    for name, t in tgts.items():               # every DP saw all three TARGETSELs
        assert [(v, s) for _, v, s in t.targetsels] == [(ts, ts == RP2040[name])
                                                       for ts in RP2040.values()]


def test_swd_rp2040_controls():
    """Without the wake the dormant DPs ignore the line: no ACK. A TARGETSEL that names no
    DP leaves all three off the line: no ACK either."""
    replies, board, _ = swd_session(list(rp2040_bus().values()), [(SWD_CONNECT_DPIDR,)])
    assert replies[0][0] & 7 == 7 and replies[0][1] == 0, replies
    tgts = rp2040_bus()
    replies, board, _ = swd_session(list(tgts.values()),
                                    [(SWD_WAKE_TARGETSEL, 0x21002927), (SWD_DPIDR,)])
    assert replies[0] == (0, 0) and replies[1][0] & 7 == 7, replies
    assert replies[1][0] & 0x10                # the firmware's line reset after no ACK
    assert all([(v, s) for _, v, s in t.targetsels] == [(0x21002927, False)]
               for t in tgts.values())


def test_swd_target_model_flags_contention():
    """Negative check of the model: a host that drives SWDIO high through the turnaround
    instead of releasing it fights the target's ACK."""
    from escmodels import SwdTarget
    src = (FW / "swd_idcode.asm").read_text()
    assert src.count("EMIT  DIO, 0, 0 ") == 1
    src = src.replace("EMIT  DIO, 0, 0 ", "EMIT  DIO, DIO, DIO ")
    tgt = SwdTarget(4, 5)
    replies, board, m = swd_session(tgt, [(SWD_CONNECT_DPIDR,)], source=src)
    assert any("contention" in e for e in board.errors()), board.errors()


# --------------------------------------------------------------------------- NEC infrared


def nec_image(clk_khz=None):
    """nec_tx.asm, optionally at another core clock (all its timings derive from it)."""
    from escasm import assemble
    if clk_khz is None:
        return assemble_file(FW / "nec_tx.asm")
    return assemble(f".equ nec_tx.CLK_KHZ, {clk_khz}\n" + '.include "nec_tx.asm"\n', base_dir=FW)


def nec_run(image, words, ticks, board, chunk=10_000, at=None):
    """Feed host words to context 0 as its RX mailbox has room (or at the ticks in `at`),
    collect its acks. Observation records are dropped per chunk: a 108 ms slot is
    2.7 million ticks."""
    from esciss import Machine
    m = Machine(image, board=board)
    queue, acks, pushed = list(words), [], []
    while m.now < ticks:
        while queue and len(m.ctx[0].rx) < 2 and (at is None or at[len(pushed)] <= m.now):
            pushed.append(m.now)
            m.host_rx_push(0, queue.pop(0))
            m.run(1, stop_when_idle=False)
        m.run(chunk, stop_when_idle=False)
        v = m.host_tx_pop(0)
        if v is not None:
            acks.append(v)
        m.run(1, stop_when_idle=False)
        m.pins.clear()
        m.commits.clear()
        board.history.clear()
    return m, acks, pushed


def test_nec_tx_full_length_frame_and_repeat():
    """The real timebase (25 MHz): carrier frequency and duty, every burst position to
    the tick, and a repeat code exactly one 108 ms slot after the frame."""
    from escmodels import NecReceiver
    rx = NecReceiver(0, TICK_NS)
    board = Board(rx)
    m, acks, _ = nec_run(nec_image(), [0xC35A, 1 << 31], 3_050_000, board, chunk=100_000)
    assert rx.frames() == [(0x5A, 0xC3), "R"], rx.events
    assert not board.errors(), board.errors()
    assert set(rx.carrier_periods) == {658}                    # 37.99 kHz
    assert abs(25e6 / 658 - 38_000) / 38_000 < 0.001
    assert {round(d, 4) for d in rx.duties} == {round(219 / 658, 4)}   # 1/3 duty
    assert rx.pulses == [342] + [22] * 33 + [342, 22]
    starts = [s for s, _ in rx.marks]
    assert starts[1] - starts[0] == 337_500                     # 9 ms + 4.5 ms, exact
    raw = rx.events[0]["raw"]
    for i in range(32):                                         # 1.125 / 2.25 ms, exact
        assert starts[i + 2] - starts[i + 1] == (56_250 if raw >> i & 1 else 28_125)
    assert 0 <= starts[34] - starts[0] - 2_700_000 <= 3          # one 108 ms slot
    assert starts[35] - starts[34] == 281_250                   # 9 ms + 2.25 ms
    assert acks == [1, 1]
    assert not m.ff.valid and m.ctx[0].min_lead >= 9


NEC_WORDS = [0x0000, 0xFFFF, 1 << 31, 1 << 31, 0x8001, 1 << 30,
             0x1234 | (0x5A << 16) | (0xA5 << 24), 0x5AA5]
NEC_EXPECT = [(0x00, 0x00), (0xFF, 0xFF), "R", "R", (0x01, 0x80), (0x1234, 0x5A), (0xA5, 0x5A)]


def test_nec_tx_values_back_to_back():
    """All-zeros and all-ones address and command, repeat codes, an extended (16-bit
    address) raw frame, queued back to back: each starts exactly one slot after the
    previous one. Run at a 2.5 MHz timebase (the model's tick is 400 ns) to keep the
    seven 108 ms slots fast; the firmware is the same, only its constants differ."""
    from escert import certify
    from escmodels import NecReceiver
    image = nec_image(2500)
    rx = NecReceiver(0, tick_ns=400.0)
    board = Board(rx)
    m, acks, _ = nec_run(image, NEC_WORDS, 6 * 270_000 + 175_000, board)
    assert rx.frames() == NEC_EXPECT, rx.events
    assert [e["ext"] for e in rx.events if e["kind"] == "frame"] == [False] * 3 + [True, False]
    assert not board.errors(), board.errors()
    leaders = [e["t"] for e in rx.events]
    assert all(0 <= b - a - 270_000 <= 3 for a, b in zip(leaders, leaders[1:])), leaders
    assert acks == [1] * 7 and not m.ff.valid
    c = certify(image)[0]
    assert c.status == "CHECKED" and m.ctx[0].min_lead >= c.min_lead, str(c)


def test_nec_tx_late_host_starts_at_once():
    """A command that arrives after its slot has passed is sent at once, not aligned to
    a slot grid; the first one too."""
    from escmodels import NecReceiver
    rx = NecReceiver(0, tick_ns=400.0)
    board = Board(rx)
    m, acks, pushed = nec_run(nec_image(2500), [0x2010, 0x4030], 900_000, board,
                              at=[1_000, 600_000])
    assert rx.frames() == [(0x10, 0x20), (0x30, 0x40)] and not board.errors()
    assert all(0 < e["t"] - p < 500 for e, p in zip(rx.events, pushed)), (rx.events, pushed)


def nec_rx_run(items, ticks, clk_khz=2500, scale=1.0, bias_us=0.0):
    """nec_rx.asm against a remote-control model driving a TSOP-style (active low) line."""
    from escasm import assemble
    from escmodels import NecSource
    from esciss import Machine
    tick_ns = 1e6 / clk_khz
    src = NecSource(1, items, tick_ns=tick_ns, scale=scale, mark_bias_us=bias_us)
    board = Board(src)
    image = assemble(f".equ nec_rx.CLK_KHZ, {clk_khz}\n" + '.include "nec_rx.asm"\n', base_dir=FW)
    m = Machine(image, board=board)
    got = []
    while m.now < ticks:
        m.run(20_000, stop_when_idle=False)
        v = m.host_tx_pop(1)
        if v is not None:
            got.append(v)
        m.run(1, stop_when_idle=False)
        m.pins.clear()
        m.commits.clear()
        board.history.clear()
    assert not m.ff.valid and not board.errors()
    return got


def nec_report(addr, cmd, ext=False):
    return (cmd << 16) | addr | (1 << 24 if ext else 0)


def test_nec_rx_full_length():
    """The receiver at 25 MHz: a frame, then a repeat code one 108 ms slot later."""
    from escmodels import nec_raw
    got = nec_rx_run([(1000, nec_raw(0x5A, 0xC3)), (1000 + 2_700_000, None)], 3_050_000,
                     clk_khz=25000)
    assert got == [nec_report(0x5A, 0xC3), 1 << 31], [hex(v) for v in got]


NEC_RX_ITEMS = [(0x00, 0x00), (0xFF, 0xFF), None, (0x1234, 0x5A), (0xA5, 0x5A)]


@pytest.mark.parametrize("scale,bias_us", [(1.0, 0.0), (0.9, 0.0), (1.1, 0.0),
                                           (1.0, 150.0), (1.0, -150.0)])
def test_nec_rx_tolerances(scale, bias_us):
    """All-zeros and all-ones values, a repeat code and an extended address, from a
    remote whose clock is 10% fast or slow, or through a receiver module that
    lengthens or shortens every burst by 150 us (2.5 MHz timebase)."""
    from escmodels import nec_raw
    slot = 200_000                                       # 80 ms at 2.5 MHz
    items, want = [], []
    for i, v in enumerate(NEC_RX_ITEMS):
        if v is None:
            items.append((1000 + i * slot, None))
            want.append(1 << 31)
        elif v[0] > 0xFF:                                # extended: 16-bit address
            items.append((1000 + i * slot, v[0] | v[1] << 16 | (~v[1] & 0xFF) << 24))
            want.append(nec_report(*v, ext=True))
        else:
            items.append((1000 + i * slot, nec_raw(*v)))
            want.append(nec_report(*v))
    got = nec_rx_run(items, 1000 + len(items) * slot, scale=scale, bias_us=bias_us)
    assert got == want, [hex(v) for v in got]


def test_nec_rx_drops_bad_frames_and_recovers():
    """A command without its inverse, and a frame 20% too slow (leader 10.8 ms), are
    dropped; the frames after each are received."""
    from escasm import assemble
    from escmodels import NecSource, nec_raw
    from esciss import Machine
    bad_inv = nec_raw(0x10, 0x20) ^ (1 << 30)
    fast = NecSource(1, [(1000, bad_inv), (200_000, nec_raw(0x11, 0x22)),
                         (650_000, nec_raw(0x33, 0x44))], tick_ns=400.0)
    slow = NecSource(1, [(400_000, nec_raw(0x55, 0x66))], tick_ns=400.0, scale=1.2)
    board = Board(fast, slow)
    image = assemble('.equ nec_rx.CLK_KHZ, 2500\n.include "nec_rx.asm"\n', base_dir=FW)
    m = Machine(image, board=board)
    got = []
    while m.now < 850_000:
        m.run(20_000, stop_when_idle=False)
        v = m.host_tx_pop(1)
        if v is not None:
            got.append(v)
        m.run(1, stop_when_idle=False)
        m.pins.clear()
        m.commits.clear()
    assert got == [nec_report(0x11, 0x22), nec_report(0x33, 0x44)], [hex(v) for v in got]
    assert not m.ff.valid


def test_nec_loopback_tx_carrier_through_tsop_into_rx():
    """Both programs in one image: context 0 sends with the carrier on pin 0, a
    receiver-module model demodulates it onto pin 1, context 1 decodes it."""
    from escasm import assemble
    from escmodels import NecReceiver, Tsop
    from esciss import Machine
    image = assemble(".equ nec_tx.CLK_KHZ, 2500\n.equ nec_rx.CLK_KHZ, 2500\n"
                     '.include "nec_tx.asm"\n.include "nec_rx.asm"\n', base_dir=FW)
    rx = NecReceiver(0, tick_ns=400.0)
    board = Board(rx, Tsop(0, 1, tick_ns=400.0))
    words = [0x0000, 0xFFFF, 1 << 31, 1 << 30, 0x1234 | (0x5A << 16) | (0xA5 << 24), 0x5AA5]
    m = Machine(image, board=board)
    queue, got = list(words), []
    while m.now < 4 * 270_000 + 175_000:
        while queue and len(m.ctx[0].rx) < 2:
            m.host_rx_push(0, queue.pop(0))
            m.run(1, stop_when_idle=False)
        m.run(10_000, stop_when_idle=False)
        m.host_tx_pop(0)                                 # TX acks
        v = m.host_tx_pop(1)                             # decoded by the receiver
        if v is not None:
            got.append(v)
        m.run(1, stop_when_idle=False)
        m.pins.clear()
        m.commits.clear()
        board.history.clear()
    assert rx.frames() == [(0, 0), (0xFF, 0xFF), "R", (0x1234, 0x5A), (0xA5, 0x5A)]
    want = [nec_report(0, 0), nec_report(0xFF, 0xFF), 1 << 31,
            nec_report(0x1234, 0x5A, ext=True), nec_report(0xA5, 0x5A)]
    assert got == want, [hex(v) for v in got]
    assert not board.errors() and not m.ff.valid


# --------------------------------------------------------------------------- SPI target

SPIT_MEM = [(a * 7 + 3) & 0xFF for a in range(256)]
SPIT_RELEASE = 100               # MISO must be released this soon after CS_n rises (4 us)
# At the rated limits: SCK period 60 ticks (416 kHz), CS_n high 4 us, CS_n setup 1 us.
SPIT_FAST = dict(t_high=30, t_low=30, t_css=25, t_idle=100)
SPIT_FRAMES = [
    ([0x02, 0x10, 0xDE, 0xAD, 0xBE, 0xEF], None),                     # WRITE
    ([0x03, 0x10, 0, 0, 0, 0], [None, None, 0xDE, 0xAD, 0xBE, 0xEF]),  # READ it back
    ([0x03, 0xFE, 0, 0, 0], [None, None, SPIT_MEM[0xFE], SPIT_MEM[0xFF], SPIT_MEM[0]]),  # wrap
    ([0x9F, 0x00, 0x00], [0xFF, 0xFF, 0xFF]),                          # unknown: MISO released
    ([0x02, 0x20, 0x11, 0x22], None, 28),                              # WRITE cut mid-byte
    ([0x03, 0x20, 0, 0], [None, None, 0x11, SPIT_MEM[0x21]]),          # ... 0x22 was dropped
    ([0x03, 0x11, 0, 0], [None, None, 0xAD, 0xBE], 20),                # READ cut mid-byte
    ([0x03, 0x12], None),                                              # READ, no data bytes
    ([0x03, 0x13, 0], [None, None, 0xEF]),
]


def spit_image(mode):
    """spi_target built for SPI `mode`: modes 0 and 3 are the default build, 1 and 2 the
    falling-edge build (MODE 1 or 2, `.if FALL`)."""
    from escasm import assemble
    return assemble(f'.equ spi_target.MODE, {mode}\n.include "spi_target.asm"\n', base_dir=FW)


def spit_run(frames, mode, build=None, **timing):
    """spi_target.asm (memory preloaded) against the SPI controller model, to completion.
    `build`: the SPI mode the firmware is built for (default: the default build)."""
    from escmodels.spi import SpiController
    from esciss import Machine
    image = assemble_file(FW / "spi_target.asm") if build is None else spit_image(build)
    image.tape[:] = SPIT_MEM
    ctl = SpiController(4, 5, 6, 7, frames, mode=mode, **timing)
    board = Board(ctl)
    m = Machine(image, board=board)
    while not ctl.done and len(m.pins) < 500_000:
        m.run(2000, stop_when_idle=False)
    m.run(200, stop_when_idle=False)
    return m, ctl, board


def spit_miso_errors(m, ctl):
    """MISO (pin 6) may be driven only inside a READ frame, after its address byte, and
    must be released within SPIT_RELEASE ticks of CS_n rising."""
    oe = [(p["uio_oe"] >> 6) & 1 for p in m.pins]
    allowed = [False] * len(oe)
    for (data, *_), fall, rise in zip(ctl.frames, ctl.cs_fall, ctl.cs_rise):
        if data[0] == 0x03:
            for t in range(fall, min(rise + SPIT_RELEASE, len(oe))):
                allowed[t] = True
    bad = [t for t in range(len(oe)) if oe[t] and not allowed[t]]
    return [f"MISO driven at t={bad[0]} ({len(bad)} ticks)"] if bad else []


@pytest.mark.parametrize("mode", [0, 3])
def test_spi_target_memory(mode):
    """25xx-style memory in firmware at the rated SCK limit: WRITE, READ back, address
    wrap, an ignored command, frames cut mid-byte, all back to back with the minimum CS_n
    high time. The controller model checks MISO setup/hold at every sampling edge."""
    m, ctl, board = spit_run(SPIT_FRAMES, mode, **SPIT_FAST)
    assert not board.errors(), board.errors()
    assert not spit_miso_errors(m, ctl), spit_miso_errors(m, ctl)
    assert m.tape[0x10:0x14] == [0xDE, 0xAD, 0xBE, 0xEF]
    assert m.tape[0x20:0x22] == [0x11, SPIT_MEM[0x21]]
    assert ctl.rx[1][2:] == [0xDE, 0xAD, 0xBE, 0xEF]
    assert not m.ff.valid and m.ctx[2].min_lead == 1      # every edge admitted, lead 1


def test_spi_target_certificate_matches_telemetry():
    """escert proves lead >= 1 for every input; the simulated chip's telemetry agrees."""
    from escert import certify
    certs = certify(assemble_file(FW / "spi_target.asm"))
    assert [(c.ctx, c.status, c.min_lead) for c in certs] == [(2, "CHECKED", 1)]
    m, _, _ = spit_run(SPIT_FRAMES, 3, **SPIT_FAST)
    assert m.ctx[2].min_lead >= certs[0].min_lead


@pytest.mark.parametrize("mode", [0, 3])
@pytest.mark.parametrize("high,low", [(30, 30), (12, 48), (36, 24)])
def test_spi_target_rated_period_every_phase(mode, high, low):
    """SCK period 60 ticks with the shortest high (12) and low (24) phases, at every
    alignment of the controller's edges with the 4-tick slots and the 12-tick poll. MISO
    is held to what the source's header states: set up period - 51 ticks before each
    rising edge and unchanged for 35 after it (its next bit comes 36 or more after)."""
    for phase in range(12):
        m, ctl, board = spit_run(SPIT_FRAMES[:4], mode, t_high=high, t_low=low, t_css=25,
                                 t_idle=100, start_at=100 + phase, t_su=high + low - 51,
                                 t_ho=35)
        assert not board.errors(), (phase, board.errors())
        assert not m.ff.valid


@pytest.mark.parametrize("high,low", [(29, 29), (11, 49), (37, 23)])
def test_spi_target_limits_are_tight(high, low):
    """Just below the limits (period 58, high 11, low 23) some alignment fails: the
    rated numbers are the machine's real bound, not a margin."""
    fails = 0
    for mode in (0, 3):
        for phase in range(12):
            _, _, board = spit_run(SPIT_FRAMES[:2], mode, t_high=high, t_low=low, t_css=25,
                                   t_idle=100, start_at=100 + phase)
            fails += bool(board.errors())
    assert fails > 0


@pytest.mark.parametrize("mode", [0, 3])
def test_spi_target_cs_rises_at_every_bit(mode):
    """CS_n rises after every possible bit count of a READ and a WRITE frame: complete
    WRITE bytes are stored, a cut byte is not, and the next frame is answered correctly."""
    for cmd in (0x02, 0x03):
        for cut in range(1, 33):
            frames = [([cmd, 0x40, 0x5A, 0xA5], None, cut),
                      ([0x03, 0x40, 0, 0], [None, None, None, None])]
            m, ctl, board = spit_run(frames, mode, **SPIT_FAST)
            stored = [0x5A, 0xA5] if cmd == 0x02 else []
            want = [stored[i] if cut >= 24 + 8 * i and i < len(stored) else SPIT_MEM[0x40 + i]
                    for i in range(2)]
            assert m.tape[0x40:0x42] == want, (cmd, cut, m.tape[0x40:0x42])
            assert ctl.rx[1][2:] == want, (cmd, cut, ctl.rx[1])
            assert not board.errors() and not spit_miso_errors(m, ctl), (cmd, cut, board.errors())


# Modes 1 and 2 (3.4): sampling on the falling edge, so each poll tests SCK and CS_n apart
# (the chip has no complement of SCK); measured limits: SCK high >= 32 ticks, low >= 24,
# period >= 76 (3.04 us, 328 kHz at 25 MHz).
SPIT_FALL = dict(t_high=38, t_low=38, t_css=25, t_idle=100)


def test_spi_target_falling_edge_build_keeps_the_default_image():
    """MODE 0 and 3 build the default image word for word; 1 and 2 the falling-edge one."""
    default = assemble_file(FW / "spi_target.asm").words
    assert spit_image(0).words == default and spit_image(3).words == default
    assert spit_image(1).words == spit_image(2).words != default


@pytest.mark.parametrize("mode", [1, 2])
def test_spi_target_memory_modes_1_and_2(mode):
    m, ctl, board = spit_run(SPIT_FRAMES, mode, build=mode, **SPIT_FALL)
    assert not board.errors(), board.errors()
    assert not spit_miso_errors(m, ctl), spit_miso_errors(m, ctl)
    assert m.tape[0x10:0x14] == [0xDE, 0xAD, 0xBE, 0xEF]
    assert m.tape[0x20:0x22] == [0x11, SPIT_MEM[0x21]]
    assert ctl.rx[1][2:] == [0xDE, 0xAD, 0xBE, 0xEF]
    assert not m.ff.valid and m.ctx[2].min_lead == 1


def test_spi_target_falling_edge_build_certifies():
    from escert import certify
    assert [(c.ctx, c.status, c.min_lead) for c in certify(spit_image(1))] == [(2, "CHECKED", 1)]


@pytest.mark.parametrize("mode", [1, 2])
@pytest.mark.parametrize("high,low", [(38, 38), (32, 44), (52, 24)])
def test_spi_target_modes_1_and_2_rated_period_every_phase(mode, high, low):
    """SCK period 76 ticks with the shortest high (32) and low (24) phases, at every
    alignment of the controller's edges with the 4-tick slots and the 20-tick wait loops."""
    for phase in range(20):
        m, ctl, board = spit_run(SPIT_FRAMES[:4], mode, build=mode, t_high=high, t_low=low,
                                 t_css=25, t_idle=100, start_at=100 + phase)
        assert not board.errors(), (phase, board.errors())
        assert not m.ff.valid


@pytest.mark.parametrize("high,low", [(31, 45), (53, 23), (32, 43), (38, 37)])
def test_spi_target_modes_1_and_2_limits_are_tight(high, low):
    """One tick below each limit (a high of 31, a low of 23, a period of 75) some alignment fails.
    The read is six bytes long: a short one passes at some alignments down to a period of 73."""
    fails = 0
    read = ([0x03, 0x2F] + [0] * 6, [None, None] + SPIT_MEM[0x2F:0x35])
    for mode in (1, 2):
        for phase in range(20):
            _, _, board = spit_run([SPIT_FRAMES[0], read], mode, build=mode, t_high=high, t_low=low,
                                   t_css=25, t_idle=100, start_at=100 + phase)
            fails += bool(board.errors())
    assert fails > 0


@pytest.mark.parametrize("mode", [1, 2])
def test_spi_target_modes_1_and_2_cs_rises_at_every_bit(mode):
    for cmd in (0x02, 0x03):
        for cut in range(1, 33):
            frames = [([cmd, 0x40, 0x5A, 0xA5], None, cut),
                      ([0x03, 0x40, 0, 0], [None, None, None, None])]
            m, ctl, board = spit_run(frames, mode, build=mode, **SPIT_FALL)
            stored = [0x5A, 0xA5] if cmd == 0x02 else []
            want = [stored[i] if cut >= 24 + 8 * i and i < len(stored) else SPIT_MEM[0x40 + i]
                    for i in range(2)]
            assert m.tape[0x40:0x42] == want, (cmd, cut, m.tape[0x40:0x42])
            assert ctl.rx[1][2:] == want, (cmd, cut, ctl.rx[1])
            assert not board.errors() and not spit_miso_errors(m, ctl), (cmd, cut, board.errors())


def test_spi_target_the_default_build_fails_modes_1_and_2():
    """The control: the default (rising-edge) build on a mode 1 bus reads the wrong edge."""
    m, ctl, board = spit_run(SPIT_FRAMES[:2], 1, **SPIT_FALL)
    assert board.errors() or m.tape[0x10:0x14] != [0xDE, 0xAD, 0xBE, 0xEF]


def test_spi_target_irregular_clock():
    """An irregular controller: random phase lengths (high >= 12, low >= 48, so every
    period is >= 60 in either mode), long pauses mid-byte and gaps between bytes. SPI is
    static, so nothing may time out."""
    import random
    rng = random.Random(7)
    hi = [rng.choice([12, 20, 33, 90, 400]) for _ in range(97)]
    lo = [rng.choice([48, 75, 200, 1500]) for _ in range(89)]
    frames = [([0x02, 0x80] + list(range(1, 9)), None),
              ([0x03, 0x80, 0, 0, 0, 0, 0, 0, 0, 0], [None, None] + list(range(1, 9)))]
    for mode in (0, 3):
        m, ctl, board = spit_run(frames, mode, t_high=hi, t_low=lo, byte_gap=777, t_css=25,
                                 t_idle=100)
        assert not board.errors() and not spit_miso_errors(m, ctl), board.errors()
        assert m.tape[0x80:0x88] == list(range(1, 9)) and not m.ff.valid


# ---------------------------------------------------------------- Westminster Quarters

WM_BELLS = {"GS4": 415.30, "FS4": 369.99, "E4": 329.63, "B3": 246.94, "E3": 164.81}
WM_PERIODS = {"GS4": 208, "FS4": 185, "E4": 165, "B3": 123, "E3": 412}
WM_TUNE = ("E4 GS4 FS4 B3 | E4 FS4 GS4 E4 | GS4 E4 FS4 B3 | B3 FS4 GS4 E4 | E3").split()


def westminster_notes(clk_khz):
    """Play westminster.asm on the ISS at clk_khz; return its notes as (start tick,
    periods, half periods, end tick) from the B0 edges, and the machine."""
    from escasm import assemble
    from esciss import Machine

    class Quiet(Machine):                     # millions of ticks: keep no traces
        def _record_commit(self, cm, t):
            pass

    class Edges(list):
        def append(self, rec):
            pass

    edges = []

    def board_b(t, ob):
        b0 = ob & 1
        if not edges or edges[-1][1] != b0:
            edges.append((t, b0))
        return 0

    m = Quiet(assemble(f".equ westminster.CLK_KHZ, {clk_khz}\n"
                       '.include "westminster.asm"\n', base_dir=FW), board_b=board_b)
    m.pins = Edges()
    m.run(16 * clk_khz * 1000, stop_when_idle=True)
    falls = [t for t, v in edges if v == 0]
    rises = [t for t, v in edges if v == 1]
    notes, cur = [], None
    gap = 10 * clk_khz * 1000 // 400          # far longer than any half period
    for f, r in zip(falls, rises[1:]):        # rises[0] is B0 driven high at start
        if cur is None or f - cur[3] > gap:
            if cur is not None:
                notes.append(cur)
            cur = [f, 0, set(), r]
        else:
            cur[2].add(f - cur[3])            # high half period
        cur[1] += 1
        cur[2].add(r - f)                     # low half period
        cur[3] = r
    notes.append(cur)
    return notes, m


def test_westminster_chimes_the_hour():
    """The hour chime of Big Ben, at a hundredth of real time (250 kHz): 17 notes in the
    order of changes 2, 3, 4 and 5 and the hour bell, each at its exact pitch and
    length, 0.15 s apart, with 0.8 s between changes; then the program halts."""
    clk = 250
    notes, m = westminster_notes(clk)
    tune = [n for n in WM_TUNE if n != "|"]
    assert len(notes) == len(tune)
    half = []
    for (start, periods, halves, end), bell in zip(notes, tune):
        assert periods == WM_PERIODS[bell]
        assert len(halves) == 1, (bell, halves)   # a constant half period
        half.append(halves.pop())
        f = clk * 1000 / (2 * half[-1])
        assert abs(f - WM_BELLS[bell]) / WM_BELLS[bell] < 0.002, (bell, f)
    # silence: the last (high) half period of a note, then GAP, and REST after a change
    for i in range(1, len(notes)):
        want = half[i - 1] + clk * 150 + (clk * 650 if i % 4 == 0 else 0)
        assert notes[i][0] - notes[i - 1][3] == want, i
    assert m.ctx[0].state == 2 and not m.ff.valid       # HALTED, no fault


def test_seven_seg_animation():
    """The demo board display animation on bank B: f, g, e, d, dp, each lit alone for
    exactly one frame, repeating, with every other bank B segment dark. At 25 kHz a
    frame is 4000 ticks."""
    from escasm import assemble
    from esciss import Machine
    src = '.equ seven_seg.CLK_KHZ, 25\n.include "seven_seg.asm"\n'
    m = Machine(assemble(src, base_dir=FW))
    m.run(60_000, stop_when_idle=False)
    changes, prev = [], None
    for p in m.pins:
        if p["ob"] != prev:
            changes.append((p["t"], p["ob"]))
            prev = p["ob"]
    assert changes[0] == (0, 0x1F)                     # released: all high until the first frame
    frames = changes[1:]
    want = [0x04, 0x08, 0x02, 0x01, 0x10]              # f, g, e, d, dp
    assert [ob for _, ob in frames] == (want * 3)[:len(frames)] and len(frames) >= 14
    assert all(b[0] - a[0] == 4000 for a, b in zip(frames, frames[1:]))
    assert not m.ff.valid


# --------------------------------------------------------------------------- DShot600

def dshot_run(pushes, ticks, src='.include "dshot_tx.asm"\n', tick_ns=40.0, bidir=False):
    """dshot_tx on four ESC models; `pushes` = [(tick, word)] for the FEED context,
    each pushed at its tick or when the mailbox next has room."""
    from escasm import assemble
    from esciss import Machine
    from escmodels import DshotEsc
    escs = [DshotEsc(i, tick_ns=tick_ns, bidir=bidir) for i in range(4)]
    board = Board(*escs)
    m = Machine(assemble(src, base_dir=FW), board=board)
    for at, w in sorted(pushes):
        m.run(max(0, at - m.now), stop_when_idle=False)
        while len(m.ctx[1].rx) >= 2:                  # the host waits for mailbox room
            m.run(1, stop_when_idle=False)
        m.host_rx_push(1, w)
        m.run(1, stop_when_idle=False)
    m.run(ticks - m.now, stop_when_idle=False)
    for e in escs:
        e.flush()
    return m, board, escs


def dshot_check_timing(board, escs, frame, tri, t0h, t1h):
    """Every frame starts exactly `frame` ticks after the last; bit k starts exactly
    ceil(k * tri / 3) ticks into it; every pulse is high exactly t0h or t1h ticks."""
    for e in escs:
        starts = [f[3] for f in e.frames]
        assert {b - a for a, b in zip(starts, starts[1:])} == {frame}
        assert all([s - st[0] for s in st] == [-(-k * tri // 3) for k in range(16)] for st in e.bit_starts)
        lv = [x ^ e.bidir for x in board.level(e.pin)]
        for st in e.bit_starts:
            for s in st:                                  # (a model sees cycle t - 1)
                width = next(i for i in range(s, len(lv)) if not lv[i]) - (s - 1)
                assert width in (t0h, t1h), (e.pin, s, width)


def test_dshot_four_escs_exact_frames():
    """Four ESC models decode DShot600 from the first frame: disarmed (0) until the host
    arms them, then each motor's own value and telemetry bit, CRCs correct; 600 kbit/s
    exactly (42, 42, 41 ticks per bit), 8 kHz frames to the tick."""
    vals = [(1000, 0), (1500, 1), (2047, 0), (47, 1)]
    words = [(5000, (1 << 14) | (48 << 1))]
    words += [(26000 + 40 * i, (i << 12) | (v << 1) | tl) for i, (v, tl) in enumerate(vals)]
    m, board, escs = dshot_run(words, 50_000)
    assert not board.errors(), board.errors()
    dshot_check_timing(board, escs, 3125, 125, 16, 31)
    for e, want in zip(escs, vals):
        seq = [f[:2] for f in e.frames]
        assert seq[0] == (0, 0) and seq[-1] == want
        assert set(seq) == {(0, 0), (48, 0), want}
        assert e.frames[0][3] < 100                   # frames from the start of the run
    assert not m.ff.valid and m.ctx[0].min_lead == 8


def test_dshot_burst_of_four_lands_in_one_frame():
    """Four values pushed back to back reach all four motors in the same frame, and an
    update never moves a frame: the period stays exactly 3125 ticks through it."""
    words = [(9000 + 3 * i, (i << 12) | ((100 + i) << 1)) for i in range(4)]
    m, board, escs = dshot_run(words, 30_000)
    assert not board.errors(), board.errors()
    first = {next(k for k, f in enumerate(e.frames) if f[0] == 100 + e.pin) for e in escs}
    assert len(first) == 1
    dshot_check_timing(board, escs, 3125, 125, 16, 31)


def test_dshot_bidirectional_inverted_and_released():
    """Bidirectional DShot: line inverted, CRC inverted, and released between frames
    (the pull-up holds it high) so that an ESC can answer; driven during each frame."""
    src = '.equ dshot_tx.BIDIR, 1\n.include "dshot_tx.asm"\n'
    m, board, escs = dshot_run([(4000, (1 << 14) | (777 << 1) | 1)], 20_000, src=src, bidir=True)
    assert not board.errors(), board.errors()
    assert all(e.frames[-1][:3] == (777, 1, True) for e in escs)
    dshot_check_timing(board, escs, 3125, 125, 16, 31)
    s = escs[0].frames[-1][3]
    oe = [p["uio_oe"] & 0xF for p in m.pins]
    assert set(oe[s - 1:s + 655]) == {0xF} and set(oe[s + 655:s + 3123]) == {0}


def test_dshot_at_24_mhz():
    """Every timing derives from CLK_KHZ: at 24 MHz a bit is exactly 40 ticks, high
    times 15 and 30 ticks."""
    src = '.equ dshot_tx.CLK_KHZ, 24000\n.include "dshot_tx.asm"\n'
    m, board, escs = dshot_run([(3000, (1 << 14) | (1234 << 1))], 15_000, src=src, tick_ns=1e6 / 24000)
    assert not board.errors(), board.errors()
    assert all(e.frames[-1][:3] == (1234, 0, True) for e in escs)
    dshot_check_timing(board, escs, 3000, 120, 15, 30)


# --------------------------------------------------------------------------- SENT

def sent_run(pushes, ticks, frame_ut=0, clk_khz=25000):
    """sent_tx with the receiver model; `pushes` = [(tick, word)] for the FEED context."""
    from escasm import assemble
    from esciss import Machine
    from escmodels import SentReceiver
    src = f'.equ sent_tx.FRAME_UT, {frame_ut}\n.equ sent_tx.CLK_KHZ, {clk_khz}\n.include "sent_tx.asm"\n'
    rx = SentReceiver(0, tick_ns=1e6 / clk_khz, pause=bool(frame_ut))
    board = Board(rx)
    m = Machine(assemble(src, base_dir=FW), board=board)
    for at, w in sorted(pushes):
        m.run(max(0, at - m.now), stop_when_idle=False)
        while len(m.ctx[1].rx) >= 2:
            m.run(1, stop_when_idle=False)
        m.host_rx_push(1, w)
        m.run(1, stop_when_idle=False)
    m.run(ticks - m.now, stop_when_idle=False)
    return m, board, rx


def sent_crc_poly(nibbles):
    """The CRC by polynomial long division, independent of the table: seed 0101, the
    data nibbles and one zero nibble, modulo x^4 + x^3 + x^2 + 1."""
    v = 5
    for n in list(nibbles) + [0]:
        v = (v << 4) | n
    for bit in range(v.bit_length() - 1, 3, -1):
        if v >> bit & 1:
            v ^= 0b11101 << (bit - 4)
    return v


def sent_edges(board, ut):
    """(falling edge ticks, low times) on pin 0, in ticks."""
    lv = board.level(0)
    falls = [t for t in range(1, len(lv)) if lv[t - 1] and not lv[t]]
    lows = [next(t for t in range(f, len(lv)) if lv[t]) - f for f in falls[:-1]]
    return falls, lows


def word_nibbles(w):
    return (w >> 24) & 0xF, [(w >> (20 - 4 * i)) & 0xF for i in range(6)]


def test_sent_frames_exact_and_back_to_back():
    """Frames follow each other with no gap; every pulse is low exactly 5 units and every
    interval between falling edges a whole number of 75-tick units; the CRC matches the
    polynomial division."""
    words = [0x0000000, 0x3ABCDEF, 0xF123456, 0x5FFFFFF]
    m, board, rx = sent_run([(20000 + 40000 * i, w) for i, w in enumerate(words)], 200_000)
    assert not board.errors(), board.errors()
    falls, lows = sent_edges(board, 75)
    assert set(lows) == {375}
    assert all((b - a) % 75 == 0 for a, b in zip(falls, falls[1:]))
    seen = []
    for f in rx.frames:
        assert f["unit"] == 75 and f["pause"] is None
        w = (f["status"], f["data"])
        if not seen or seen[-1] != w:
            seen.append(w)
    assert seen == [word_nibbles(w) for w in words]
    for st, d in seen:
        f = next(x for x in rx.frames if x["data"] == d)
        assert f["crc_ok"]
    assert [sent_crc_poly(word_nibbles(w)[1]) for w in words] == \
        [__import__("escmodels").sent_crc(word_nibbles(w)[1]) for w in words]
    syncs = [f["sync"] for f in rx.frames]
    for f, nxt in zip(rx.frames, syncs[1:]):           # no gap: the next sync follows
        assert nxt - f["sync"] == 75 * (56 + 8 * 12 + f["status"] + sum(f["data"])
                                        + sent_crc_poly(f["data"]))
    assert not m.ff.valid


@pytest.mark.parametrize("frame_ut", [200, 283, 921, 1000, 1100])
def test_sent_frame_length_outside_j2716_is_refused(frame_ut):
    """FRAME_UT 284 to 920 keeps the pause pulse inside J2716's 12 to 768 units for every
    frame; outside it (and not 0) the assembler refuses the build (3.4.1)."""
    from escasm import AsmError, assemble
    with pytest.raises(AsmError, match="FRAME_UT is 0"):
        assemble(f'.equ sent_tx.FRAME_UT, {frame_ut}\n.include "sent_tx.asm"\n', base_dir=FW)


def test_sent_pause_pulse_constant_frames():
    """With FRAME_UT = 300 a pause pulse makes every frame exactly 300 units (22,500
    ticks), whatever the nibbles, from all zeros to all fifteens."""
    words = [0x0000000, 0xFFFFFFF, 0x0F0F0F0, 0x7123ABC]
    m, board, rx = sent_run([(10000 + 25000 * i, w) for i, w in enumerate(words)], 140_000, frame_ut=300)
    assert not board.errors(), board.errors()
    syncs = [f["sync"] for f in rx.frames]
    assert {b - a for a, b in zip(syncs, syncs[1:])} == {22500}
    got = []
    for f in rx.frames:
        if not got or got[-1] != (f["status"], f["data"]):
            got.append((f["status"], f["data"]))
        assert 56 + 8 * 12 + f["status"] + sum(f["data"]) + sent_crc_poly(f["data"]) + f["pause"] == 300
    assert got == [word_nibbles(w) for w in words]


def test_sent_new_values_never_mix_frames():
    """Words arriving at random moments: every frame carries exactly one of them, in
    order, with its own CRC, and the line never pauses."""
    import random
    rng = random.Random(7)
    words = [rng.getrandbits(28) for _ in range(12)]
    m, board, rx = sent_run([(5000 + 9000 * i + rng.randrange(3000), w) for i, w in enumerate(words)], 130_000)
    assert not board.errors(), board.errors()
    allowed = [word_nibbles(0)] + [word_nibbles(w) for w in words]
    pos = 0
    for f in rx.frames:
        w = (f["status"], f["data"])
        while allowed[pos] != w:
            pos += 1                                   # a word may be overtaken by the next
        assert f["crc_ok"]
    falls, _ = sent_edges(board, 75)
    assert max(b - a for a, b in zip(falls, falls[1:])) <= 56 * 75


def test_sent_at_24_mhz():
    """At 24 MHz a unit is exactly 72 ticks."""
    m, board, rx = sent_run([(3000, 0x2468ACE)], 40_000, clk_khz=24000)
    assert not board.errors(), board.errors()
    assert rx.frames[-1]["unit"] == 72 and (rx.frames[-1]["status"], rx.frames[-1]["data"]) == word_nibbles(0x2468ACE)


# --------------------------------------------------------------------------- CAN receive

def can_rx_run(frames, period=100.0, gap_bits=3, t0=2000, src='.include "can_rx.asm"\n', tail=3000):
    """can_rx against other nodes playing `frames` [(levels)] back to back on RXD (pin
    1), `gap_bits` recessive bits apart after each end of frame; the host drains the TX
    mailbox as words come. Returns (machine, words)."""
    from escasm import assemble
    from esciss import Machine
    from escmodels import CanSource
    plays, t = [], t0
    for lv in frames:
        plays.append((int(t), lv))
        t += (len(lv) + gap_bits) * period
    m = Machine(assemble(src, base_dir=FW), board=Board(CanSource(1, plays, period)))
    words = []
    while m.now < t + tail:
        m.run(40, stop_when_idle=False)
        v = m.host_tx_pop(1)
        m.run(1, stop_when_idle=False)
        if v is not None:
            words.append(v)
    return m, words


def can_rx_parse(words):
    """The host's view: [(ext, rtr, id, dlc, data)] and the number of CRC errors."""
    out, errs, i = [], 0, 0
    while i < len(words):
        w0 = words[i]
        if w0 == 0x20000000:
            errs, i = errs + 1, i + 1
            continue
        ext, rtr, ident, dlc = w0 >> 31, (w0 >> 30) & 1, w0 & 0x1FFFFFFF, words[i + 1]
        n = 0 if rtr else min(dlc, 8)
        data = b"".join(words[i + 2 + k].to_bytes(4, "big") for k in range((n + 3) // 4))
        assert data[n:] == bytes(len(data) - n)        # bytes past the DLC are cleared
        out.append((bool(ext), rtr, ident, dlc, data[:n]))
        i += 2 + (n + 3) // 4
    return out, errs


CAN_RX_FRAMES = [(0x123, b"\x11\x22", 0, False, None), (0x1ABCDE12, bytes(range(1, 9)), 0, True, None),
                 (0x7FF, b"", 1, False, 3), (0x555, bytes(8), 0, False, None), (0x0, b"\xff", 0, True, None),
                 (0x3FFFF, b"", 1, True, 8), (0x000, b"", 0, False, None), (0x2A5, b"\x80\x7f\x01\xfe", 0, False, None)]


def can_rx_want(ident, data, rtr, ext, dlc):
    return (ext, rtr, ident, len(data) if dlc is None else dlc, b"" if rtr else data)


def test_can_rx_standard_extended_and_remote_frames():
    """Standard and extended identifiers, data and remote frames, DLC 0 to 8, back to
    back with three bits of intermission: every frame reaches the host intact."""
    from escmodels import encode_frame
    lv = [encode_frame(i, d, rtr=r, ext=e, dlc=n) for i, d, r, e, n in CAN_RX_FRAMES]
    m, words = can_rx_run(lv)
    got, errs = can_rx_parse(words)
    assert errs == 0 and got == [can_rx_want(*f) for f in CAN_RX_FRAMES]
    assert not m.ff.valid


@pytest.mark.parametrize("period", [99.5, 100.0, 100.5])
def test_can_rx_random_frames_back_to_back_offset_clock(period):
    """40 random frames back to back from nodes running 0.5% slow or fast: the line
    unit's resync on every falling edge keeps the sample point; nothing is missed."""
    import random
    from escmodels import encode_frame
    rng = random.Random(int(period * 10))
    fr = []
    for _ in range(40):
        ext, rtr = rng.random() < 0.5, int(rng.random() < 0.15)
        n = rng.randrange(9)
        fr.append((rng.getrandbits(29 if ext else 11), bytes(rng.getrandbits(8) for _ in range(n)), rtr, ext,
                   rng.randrange(16) if rtr else None))
    m, words = can_rx_run([encode_frame(i, d, rtr=r, ext=e, dlc=n) for i, d, r, e, n in fr], period=period)
    got, errs = can_rx_parse(words)
    assert errs == 0 and got == [can_rx_want(*f) for f in fr]


def test_can_rx_bad_crc_error_frame_and_dlc_over_8():
    """A frame with a bad CRC is reported as one error word; a frame cut short by an
    error flag (six dominant bits) is dropped; DLC 9-15 carries 8 bytes and is reported
    as sent; the receiver goes on with the next frame each time."""
    from escmodels import encode_frame, frame_bits
    from escmodels.can import stuff_can
    good = encode_frame(0x321, b"\x01\x02\x03")
    bad = encode_frame(0x321, b"\x01\x02\x03", bad_crc=True)
    cut = stuff_can(frame_bits(0x456, b"\xaa" * 6))[:40] + [0] * 6 + [1] * 8   # error flag + delimiter
    over = encode_frame(0x100, bytes(range(8)), dlc=12)
    m, words = can_rx_run([good, bad, good, cut, over, good])
    got, errs = can_rx_parse(words)
    g = (False, 0, 0x321, 3, b"\x01\x02\x03")
    assert errs == 1 and got == [g, g, (False, 0, 0x100, 12, bytes(range(8))), g]


@pytest.mark.parametrize("kbps", [500, 1000])
@pytest.mark.parametrize("rate", [-0.0158, 0.0, 0.0158])
def test_can_rx_at_three_bits_of_intermission_up_to_1_mbit(kbps, rate):
    """Bosch CAN 2.0 part B 3.2.5: a pending frame starts in the first bit after the three
    bits of intermission, and part B 9 allows senders 1.58% off. At 500 kbit/s (50-tick
    bits) and 1 Mbit/s (25) every frame is read back to back at three bits from senders
    that far fast or slow. (can_rx once ran a CRC job before re-arming: it needed 5 idle
    bits at 500 kbit/s and 11 at 1 Mbit/s; it now checks the CRC from the register the
    reception left, after re-arming.)"""
    from escmodels import encode_frame
    lv = [encode_frame(i, d, rtr=r, ext=e, dlc=n) for i, d, r, e, n in CAN_RX_FRAMES] * 2
    src = f'.equ can_rx.KBPS, {kbps}\n.include "can_rx.asm"\n'
    nom = 25000 / kbps
    m, words = can_rx_run(lv, period=nom / (1 + rate), gap_bits=3, src=src, tail=int(40 * nom))
    got, errs = can_rx_parse(words)
    assert errs == 0 and got == [can_rx_want(*f) for f in CAN_RX_FRAMES] * 2
    assert not m.ff.valid


@pytest.mark.parametrize("rate", [-0.0158, 0.0158])
def test_can_rx_at_its_floor_of_12_ticks_a_bit(rate):
    """12 ticks a bit (3 MHz at 250 kbit/s) is the least can_rx assembles for: frames back to
    back at three bits of intermission from senders 1.58% off are all read. Measured: 11
    reads them too and 10 loses one from the fast sender; the assert keeps a tick of margin
    and refuses 11."""
    from escasm import AsmError, assemble
    from escmodels import encode_frame
    lv = [encode_frame(i, d, rtr=r, ext=e, dlc=n) for i, d, r, e, n in CAN_RX_FRAMES] * 2
    src = '.equ can_rx.CLK_KHZ, {}\n.include "can_rx.asm"\n'
    m, words = can_rx_run(lv, period=12 / (1 + rate), gap_bits=3, src=src.format(3000), tail=480)
    got, errs = can_rx_parse(words)
    assert errs == 0 and got == [can_rx_want(*f) for f in CAN_RX_FRAMES] * 2
    with pytest.raises(AsmError, match="12 ticks a bit"):
        assemble(src.format(2750), base_dir=FW)


# --------------------------------------------------------------------------- HDMI-CEC

# At a tenth of the clock (2.5 MHz, 400 ns ticks): every CEC timing derives from CLK_KHZ,
# and a CEC frame is tens of milliseconds.
CEC_SRC = '.equ cec.CLK_KHZ, 2500\n.include "cec.asm"\n'
MS_T = 2500


def cec_run(devices, host_words, ticks, src=CEC_SRC, chunk=200):
    """cec.asm on pin 0 with CEC device models; host words go to context 0 as its RX
    mailbox has room; returns (machine, board, words pushed by the chip)."""
    from escasm import assemble
    from esciss import Machine
    board = Board(*devices)
    m = Machine(assemble(src, base_dir=FW), board=board)
    q, out = list(host_words), []
    while m.now < ticks:
        if q and len(m.ctx[0].rx) < 2:
            m.host_rx_push(0, q.pop(0))
        m.run(chunk, stop_when_idle=False)
        v = m.host_tx_pop(0)
        m.run(1, stop_when_idle=False)
        if v is not None:
            out.append(v)
        m.pins.clear()
        m.commits.clear()
        board.history.clear()
    return m, board, out


def cec_dev(la, **kw):
    from escmodels import CecDevice
    return CecDevice(0, la, tick_ns=400.0, **kw)


def cec_frame(*data):
    return [len(data)] + list(data)


def cec_blocks(words):
    """The chip's words: received frames [(bytes, ACK bits)] and send results."""
    frames, res = [], []
    for w in words:
        if w >> 30 == 1:
            res.append(w & 3)
            continue
        if w & 0x400:
            frames.append(([], []))
        frames[-1][0].append((w >> 2) & 0xFF)
        frames[-1][1].append(w & 1)
    return frames, res


def test_cec_follower_acknowledges_its_address():
    """A TV model (logical address 0) sends Give Physical Address to the chip (4): the
    chip acknowledges both blocks; a broadcast (Standby) is never driven; a frame to
    address 5, which nobody holds, is refused after its header, and retried once. The
    chip reports every block it saw."""
    tv = cec_dev(0, send=[(20 * MS_T, [0x04, 0x83]), (21 * MS_T, [0x0F, 0x36]), (22 * MS_T, [0x05, 0x8F])],
                 retries=1)
    m, board, out = cec_run([tv], [], 250 * MS_T)
    assert not board.errors(), board.errors()
    assert [r for r, _ in tv.results] == ["ack", "ack", "nack"]
    frames, res = cec_blocks(out)
    assert frames == [([0x04, 0x83], [0, 0]), ([0x0F, 0x36], [1, 1]), ([0x05], [1]), ([0x05], [1])]
    assert res == [] and not m.ff.valid


def test_cec_initiator_frames_timed_and_acknowledged():
    """The chip sends Report Physical Address (a broadcast) and CEC Version to the TV:
    the TV model decodes both with every bit inside the receive windows and
    acknowledges the direct one; the chip reports both as sent. HDMI 1.3 CEC Table 4: the
    present initiator's next frame waits at least 7 and under 10 bit periods from the
    start of its previous frame's final bit. (The chip once took the second frame from
    the host only after those 7 and then waited 5 more: 13.)"""
    tv = cec_dev(0)
    words = cec_frame(0x4F, 0x84, 0x10, 0x00, 0x04) + cec_frame(0x40, 0x9E, 0x05)
    m, board, out = cec_run([tv], words, 320 * MS_T)
    assert not board.errors(), board.errors()
    assert [f["bytes"] for f in tv.frames] == [[0x4F, 0x84, 0x10, 0x00, 0x04], [0x40, 0x9E, 0x05]]
    assert tv.frames[0]["acks"] == [1] * 5 and tv.frames[1]["acks"] == [0, 0, 0]
    assert cec_blocks(out) == ([], [0, 0])
    free = tv.frames[1]["start"] - tv.frames[0]["start"] - (4.5 + 49 * 2.4) * MS_T
    assert 7 * 2.4 * MS_T <= free < 10 * 2.4 * MS_T, free / (2.4 * MS_T)


def test_cec_not_acknowledged_retries_then_gives_up():
    """A frame to an absent device (8): the header is refused, the chip stops, retries
    4 times after 3 free bit periods each, then reports it not acknowledged."""
    tv = cec_dev(0)
    m, board, out = cec_run([tv], cec_frame(0x48, 0x8F), 200 * MS_T)
    assert not board.errors(), board.errors()
    assert [f["bytes"] for f in tv.frames] == [[0x48]] * 5
    starts = [f["start"] for f in tv.frames]
    assert all(b - a <= (4.5 + 10 * 2.4 + 4 * 2.4) * MS_T for a, b in zip(starts, starts[1:]))
    assert cec_blocks(out) == ([], [1])


def test_cec_arbitration_lost_then_retried():
    """The TV starts a frame within a few ticks of the chip: the TV's initiator address
    0 wins over the chip's 4 at the second bit; the chip lets go at once, receives the
    rest of the TV's frame as a follower would not (it is not decoding), waits for a
    free bus and sends its own frame, which the TV acknowledges."""
    probe = cec_dev(0)
    cec_run([probe], cec_frame(0x40, 0x9E, 0x05), 100 * MS_T)
    t0 = probe.frames[0]["start"]                      # when the chip starts, undisturbed
    tv = cec_dev(0, send=[(0, [0x05, 0x8F])], force_start=t0 + 3, retries=0)
    m, board, out = cec_run([tv], cec_frame(0x40, 0x9E, 0x05), 300 * MS_T)
    assert tv.results[0][0] == "nack"                  # 5 is absent; but the TV won the bus
    assert [f["bytes"] for f in tv.frames][-1] == [0x40, 0x9E, 0x05] and tv.frames[-1]["acks"] == [0, 0, 0]
    assert cec_blocks(out)[1] == [0]
    assert tv.frames[-1]["start"] > tv.results[0][1]   # the chip's frame came after the TV's
    assert not board.errors() and not m.ff.valid, board.errors()   # a lost arbitration, no error


def test_cec_host_sets_logical_address():
    """After the host sets logical address 5, frames to 5 are acknowledged, not to 4."""
    tv = cec_dev(0, send=[(30 * MS_T, [0x05, 0x8F]), (31 * MS_T, [0x04, 0x8F])], retries=0)
    m, board, out = cec_run([tv], [0x80000005], 200 * MS_T)
    assert not board.errors(), board.errors()
    assert [r for r, _ in tv.results] == ["ack", "nack"]
    assert not m.ff.valid                   # (a faulted chip leaves 4's frame unacknowledged too)


class CecEdges(Device):
    """The CEC line's falling and rising edges, for measuring what the models do not."""

    def __init__(self, pin=0):
        self.pin, self.prev, self.falls, self.rises = pin, 1, [], []

    def step(self, t, bus):
        v = (bus >> self.pin) & 1
        if v != self.prev:
            (self.rises if v else self.falls).append(t)
            self.prev = v
        return 0, 0


class CecGlitcher(Device):
    """An initiator whose `short`-th bit (a 1) is followed by a falling edge `period` ms
    after its own: a line error (HDMI 1.3 CEC 7.4). It sends `data` from tick `at`, then
    one more bit, and stops."""

    def __init__(self, pin, data, at, short, period):
        self.pin, self.low = pin, []
        t = at
        self.low.append((t, t + 3.7 * MS_T))
        t += 4.5 * MS_T
        bits = []
        for i, b in enumerate(data):
            bits += [(b >> (7 - k)) & 1 for k in range(8)] + [int(i == len(data) - 1), 1]
        for k, b in enumerate(bits):
            self.low.append((t, t + (0.6 if b else 1.5) * MS_T))
            if k == short:
                self.edge = round(t + period * MS_T)
                self.low.append((self.edge, self.edge + 0.6 * MS_T))
                break
            t += 2.4 * MS_T
        self.low = [(round(a), round(b)) for a, b in self.low]

    def step(self, t, bus):
        return ((1 << self.pin) if any(a <= t < b for a, b in self.low) else 0), 0


def test_cec_loser_of_arbitration_receives_and_acknowledges_the_winner():
    """HDMI 1.3 CEC 9: an initiator that loses arbitration "shall stop transmitting and
    become a follower". The TV (0) starts a frame to the chip (4) within a few ticks of the
    chip's own: the TV wins at the second bit, the chip receives the TV's frame from there,
    acknowledges it and reports it, then sends its own after a free bus. (The chip once
    stopped without receiving: the TV's frame went unacknowledged.)"""
    probe = cec_dev(0)
    cec_run([probe], cec_frame(0x40, 0x9E, 0x05), 100 * MS_T)
    t0 = probe.frames[0]["start"]
    tv = cec_dev(0, send=[(0, [0x04, 0x83])], force_start=t0 + 3, retries=0)
    m, board, out = cec_run([tv], cec_frame(0x40, 0x9E, 0x05), 300 * MS_T)
    assert not board.errors(), board.errors()
    assert tv.results[0][0] == "ack"
    assert [(f["bytes"], f["acks"]) for f in tv.frames] == [([0x04, 0x83], [0, 0]), ([0x40, 0x9E, 0x05], [0, 0, 0])]
    assert cec_blocks(out) == ([([0x04, 0x83], [0, 0])], [0]) and not m.ff.valid


@pytest.mark.parametrize("short, period", [(5, 1.5), (9, 1.8)])
def test_cec_follower_notifies_a_line_error(short, period):
    """HDMI 1.3 CEC 7.4: a period between falling edges under the minimum bit period is a
    line error, which a follower notifies by holding the line low 1.4 to 1.6 nominal bit
    periods (3.36 to 3.84 ms). An initiator ends a 1 bit (a data bit, then the ACK bit) with
    a falling edge 1.5 or 1.8 ms after its own: the chip holds the line low 3.36-3.84 ms from
    it. (The chip once dropped the frame without a word.)"""
    g = CecGlitcher(0, [0x04, 0x83], 20 * MS_T, short, period)
    e = CecEdges()
    m, board, out = cec_run([g, e], [], 60 * MS_T)
    rise = next(r for r in e.rises if r > g.edge)
    assert 3.36 * MS_T <= rise - g.edge <= 3.84 * MS_T, (rise - g.edge) / MS_T
    assert not m.ff.valid


def test_cec_initiator_retries_after_a_follower_notifies_an_error():
    """HDMI 1.3 CEC 7.1 and 7.4: past the initiator address, a 0 sampled while sending a 1
    is no lost arbitration but a failed frame, retransmitted after the short signal free
    time (3 to 5 bit periods, counted from the notification's end). A third device pulls
    the line low for 0.1 ms in a 1 bit of the chip's frame to the TV, 0.7 ms after the
    bit's fall; the TV notifies the line error (3.6 ms low), the chip stops, retries, and
    the TV acknowledges the retry and checks its free time. The TV's only complaint is the
    glitch itself. (The chip once took it for lost arbitration and waited as a new
    initiator, 5 bit periods and more.)"""

    class Glitch(Device):                # 0.1 ms low, 0.7 ms into the 15th bit (a 1)
        def __init__(self):
            self.prev, self.k, self.win = 1, 0, None

        def step(self, t, bus):
            v = bus & 1
            if self.prev == 1 and v == 0:
                self.k += 1
                if self.k == 15 and self.win is None:
                    self.win = (t + round(0.7 * MS_T), t + round(0.8 * MS_T))
            self.prev = v
            return (1 if self.win and self.win[0] <= t < self.win[1] else 0), 0

    tv = cec_dev(0)
    m, board, out = cec_run([tv, Glitch()], cec_frame(0x40, 0x9E, 0x05), 200 * MS_T)
    assert len(board.errors()) == 1 and "bit period 700 us" in board.errors()[0], board.errors()
    assert [f["bytes"] for f in tv.frames] == [[0x40], [0x40, 0x9E, 0x05]] and tv.notifications
    assert tv.frames[1]["acks"] == [0, 0, 0]
    assert cec_blocks(out) == ([], [0]) and not m.ff.valid


def test_cec_new_initiator_waits_5_to_7_bit_periods():
    """HDMI 1.3 CEC Table 4: a new initiator waits at least 5 and under 7 bit periods from
    the start of the previous frame's final bit. The TV sends the chip a frame while the
    host's frame for the TV waits in the mailbox: the chip sends it 5 to 7 bit periods after
    the TV's final bit. (The chip once took a frame from the host only once the bus had been
    free 5 bit periods, then waited 5 more: 10.7.)"""
    e = CecEdges()
    tv = cec_dev(0, send=[(10 * MS_T, [0x04, 0x83, 0x11, 0x22])])
    m, board, out = cec_run([tv, e], cec_frame(0x40, 0x9E, 0x05), 300 * MS_T)
    assert not board.errors(), board.errors()
    assert [f["bytes"] for f in tv.frames] == [[0x04, 0x83, 0x11, 0x22], [0x40, 0x9E, 0x05]]
    final = max(f for f in e.falls if f < tv.frames[1]["start"])
    free = (tv.frames[1]["start"] - final) / (2.4 * MS_T)
    assert 5 <= free < 7, free


# --------------------------------------------------------------------------- DALI

def dali_run(frames, ticks, scale=1.0, host=(), src='.equ dali.CLK_KHZ, 2500\n.include "dali.asm"\n',
             tick_ns=400.0, halves_us=None, extra=()):
    """dali.asm (control gear, short address 0) with a controller model, at a tenth of
    the clock (2.5 MHz, 400 ns ticks; every timing derives from CLK_KHZ); returns the
    machine, board, controller and the words the chip pushed. `halves_us` sets each half
    bit the controller sends; `extra` devices share the bus."""
    from escasm import assemble
    from esciss import Machine
    from escmodels import DaliController
    ctl = DaliController(0, frames, tick_ns=tick_ns, scale=scale, halves_us=halves_us)
    board = Board(ctl, *extra)
    m = Machine(assemble(src, base_dir=FW), board=board)
    q, out = list(host), []
    while m.now < ticks:
        if q and len(m.ctx[0].rx) < 2:
            m.host_rx_push(0, q.pop(0))
        m.run(2000, stop_when_idle=False)
        v = m.host_tx_pop(0)
        m.run(1, stop_when_idle=False)
        if v is not None:
            out.append(v)
        m.pins.clear()
        m.commits.clear()
        board.history.clear()
    return m, board, ctl, out


DALI_MS = 2_500
# (forward frame, the answer expected). Short address 0: 0x00 direct arc power, 0x01
# commands; 0x03 is short address 1, 0x81 group 0, 0xFF broadcast commands.
DALI_SCRIPT = [(0x0191, 0xFF),       # QUERY CONTROL GEAR PRESENT
               (0x0105, None),       # RECALL MAX LEVEL
               (0x01A0, 0xFE),       # QUERY ACTUAL LEVEL
               (0x0190, 0x04),       # QUERY STATUS: lamp on
               (0x0080, None),       # direct arc power 0x80
               (0x01A0, 0x80),
               (0x00FF, None),       # direct arc power 255: no change
               (0x01A0, 0x80),
               (0xFF00, None),       # broadcast OFF
               (0x01A0, 0x00),
               (0x0190, 0x00),       # lamp off
               (0x0391, None),       # short address 1
               (0x8191, None),       # group 0
               (0xFF05, None),       # broadcast RECALL MAX LEVEL
               (0x01A0, 0xFE)]


def dali_frames(script, t0=5 * DALI_MS, every=40 * DALI_MS):
    return [(t0 + i * every, f) for i, (f, _) in enumerate(script)]


@pytest.mark.parametrize("scale", [1.0, 0.9, 1.1])
def test_dali_gear_levels_and_queries(scale):
    """A controller (bit timing exact, 10% fast or slow) talks to short address 0:
    QUERY CONTROL GEAR PRESENT, RECALL MAX, QUERY ACTUAL LEVEL, QUERY STATUS, direct arc
    power 0x80 and 0xFF (no change), broadcast OFF, then frames for another address, a
    group and broadcast RECALL MAX. Every query to the gear is answered 7.5 ms after the
    forward frame with the right byte, on the half-bit grid; every frame is reported.
    (At a tenth of the clock: 2.5 MHz.)"""
    script = DALI_SCRIPT
    m, board, ctl, out = dali_run(dali_frames(script), (5 + 40 * len(script)) * DALI_MS, scale=scale)
    assert not board.errors(), board.errors()
    assert [a[0] if a else None for a in ctl.answers] == [want for _, want in script]
    # 7.5 ms after the forward frame's last edge as the gear saw it; the model also
    # checks every answer against the 5.5-10.5 ms window and the transmitter bit timing
    assert all(abs(a[1] - 7.5) < (0.01 if scale == 1.0 else 0.06) for a in ctl.answers if a)
    assert [w & 0xFFFF for w in out] == [f for f, _ in script]
    addressed = [bool(w & 0x10000) for w in out]
    assert addressed == [True] * 11 + [False, False, True, True]
    assert [bool(w & 0x20000) for w in out] == [want is not None for _, want in script]
    assert not m.ff.valid


def test_dali_short_address_from_host():
    """The host moves the gear to short address 5: queries to 5 are answered, to 0 not."""
    script = [(0x0BA0, 0x00), (0x01A0, None)]      # QUERY ACTUAL LEVEL to 5, then to 0
    m, board, ctl, out = dali_run(dali_frames(script, t0=10 * DALI_MS), 100 * DALI_MS, host=[0x80000005])
    assert not board.errors(), board.errors()
    assert [a[0] if a else None for a in ctl.answers] == [0x00, None]


DALI_CORNERS = {"333.3": lambda f, h: 333.4, "500": lambda f, h: 500.0,
                "alternate": lambda f, h: (333.4, 500.0)[(f + h) % 2]}


@pytest.mark.parametrize("corner", ["333.3", "500", "alternate", "random"])
def test_dali_gear_follows_the_receivers_whole_bit_timing(corner):
    """IEC 62386-101 ed. 2.0's receiver bit timing (Tables 18 and 19, as Renesas R01AN4653
    reproduces them): a half bit 333.3 to 500 us, a double half bit 666.7 to 1000 us. A
    controller sends the script's queries and commands with every half bit at 333.3 us, at
    500, alternating, or each drawn at random from the range: every frame is taken and
    every query answered as at nominal timing."""
    import random
    rnd = random.Random(7)
    pick = DALI_CORNERS.get(corner, lambda f, h: rnd.uniform(333.4, 500.0))
    script = DALI_SCRIPT[:8]
    m, board, ctl, out = dali_run(dali_frames(script), (5 + 40 * len(script)) * DALI_MS, halves_us=pick)
    assert not board.errors(), board.errors()
    assert [a[0] if a else None for a in ctl.answers] == [want for _, want in script]
    assert [w & 0xFFFF for w in out] == [f for f, _ in script]


@pytest.mark.parametrize("frame, after, taken", [(0x01A0, 1.2, False), (0x01A0, 1.38, False), (0x01A0, 2.45, True),
                                                 (0x0191, 1.38, False), (0x0191, 2.45, True)])
def test_dali_gear_takes_a_frame_only_after_its_stop_condition(frame, after, taken):
    """A falling edge `after` ms after a 16-bit frame's last edge (a 0.2 ms low): under
    1.4 ms it is a bit timing violation (or more bits), and the frame is not taken; from
    2.4 ms the stop condition has passed and it is (ed. 2.0 Tables 18 and 19). 0x01A0 ends
    in a 0, its last edge the bit's end; 0x0191 in a 1, its mid-bit edge."""
    from escmodels.board import Device
    te = 1e6 / 2400 * DALI_MS / 1000
    t0 = 5 * DALI_MS
    last = t0 + (33 if frame & 1 else 34) * te
    low = (round(last + after * DALI_MS), round(last + (after + 0.2) * DALI_MS))

    class Edge(Device):
        def step(self, t, bus):
            return (1 if low[0] <= t < low[1] else 0), 0

    m, board, ctl, out = dali_run([(t0, frame)], 45 * DALI_MS, extra=[Edge()])
    assert out == ([frame | 0x30000] if taken else [])     # [17:16]: addressed, answered
