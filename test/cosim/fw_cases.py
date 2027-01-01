"""Firmware cases for the bus-model co-simulation (test_cosim.py) and the proof table
(proof_table.py): name -> (firmware, ticks, factory). A factory returns fresh bus models
(board, host script, check[, bank B board]); call it once per implementation.
"""

from __future__ import annotations

from pathlib import Path

from escmodels import (Board, CanBus, Device, DmxRx, HostScript, I2cController, I2cTarget,
                       JtagTap, OneWireDevice, Ps2Host, SpiTarget, SplitBoard, UartRx, UartTx,
                       Ws2812Decoder, crc8_maxim)
from escmodels.eth import EthTxMonitor
from escmodels.usb import SE0, J, UsbHost, bus_reset, control, in_txn, setup_bytes

ROM = bytes([0x28, 0xAA, 0x01, 0x02, 0x03, 0x04, 0x05])
ROM += bytes([crc8_maxim(ROM)])
UART_TPB = 25e6 / 115200


def i2c_cmd(addr7, reg, data=0, write=False, read=False):
    return (addr7 << 24) | (reg << 16) | (data << 8) | (1 if write else 0) | (2 if read else 0)


def case_uart_rx():
    tx = UartTx(1, UART_TPB, b"Esc\x00\xff", start=300, gap_bits=0.0)
    host = HostScript([], drain=[1], poll=1400)

    def check(board, h):
        ok = h.received[1] == list(b"Esc\x00\xff")
        return ([] if ok else [f"uart_rx got {h.received[1]}"]) + board.errors()
    return Board(tx, host), host, check


def case_i2c():
    tgt = I2cTarget(2, 3, 0x42, {5: 0}, mode="fast", stretch_ticks=37)
    host = HostScript([(50, 0, i2c_cmd(0x42, 5, 0xA5, write=True)),
                       (4000, 0, i2c_cmd(0x42, 5, read=True))], drain=[0], poll=500)

    def check(board, h):
        e = [] if h.received[0] == [0x0000, 0x00A5] else [f"i2c results {h.received[0]}"]
        return e + board.errors()
    return Board(tgt, host), host, check


def case_spi3():
    tgt = SpiTarget(4, 5, 6, 7, mode=3, reply=b"\x3C\xC3")
    host = HostScript([(20, 2, 3), (100, 2, 0x1A5), (110, 2, 0x05A)], drain=[2], poll=300)

    def check(board, h):
        ok = tgt.frames == [[0xA5, 0x5A]] and h.received[2] == [0x3C, 0xC3]
        return ([] if ok else [f"spi {tgt.frames} {h.received[2]}"]) + board.errors()
    return Board(tgt, host), host, check


def case_ws2812():
    dec = Ws2812Decoder(0)
    host = HostScript([(30, 3, 0x102030), (40, 3, 0x010203), (2000, 3, 4)], drain=[3], poll=97)

    def check(board, h):
        dec.finish()
        ok = dec.frames == [[0x102030, 0x112233, 0x122436, 0x132639]]
        return ([] if ok else [f"ws2812 {dec.frames}"]) + board.errors()
    return Board(dec, host), host, check


def case_onewire():
    dev = OneWireDevice(1, ROM)
    host = HostScript([(30, 3, 0x80000033), (40000, 3, 0xFF)], drain=[3], poll=500)

    def check(board, h):
        r = h.received[3]
        ok = dev.written[:1] == [0x33] and len(r) >= 2 and (r[0] >> 8) == 1 and (r[1] & 0xFF) == ROM[0]
        return ([] if ok else [f"1-wire {dev.written} {r}"]) + board.errors()
    return Board(dev, host), host, check


def case_combo():
    tx_dec = UartRx(0, UART_TPB)
    peer = UartTx(1, UART_TPB, b"hello", start=700, gap_bits=0.0)
    i2c = I2cTarget(2, 3, 0x42, {9: 0x77}, mode="fast", stretch_ticks=50)
    host = HostScript([(100, 0, i2c_cmd(0x42, 9, 0x33, write=True)),
                       (4500, 0, i2c_cmd(0x42, 9, read=True))], drain=[0, 1], poll=700)

    def check(board, h):
        e = []
        if tx_dec.bytes != [0x55, 0x4B, 0x21, 0x0A]:
            e.append(f"uart tx {tx_dec.bytes}")
        if h.received.get(1) != list(b"hello"):
            e.append(f"uart rx {h.received.get(1)}")
        if h.received.get(0) != [0x0000, 0x0033]:
            e.append(f"i2c {h.received.get(0)}")
        return e + board.errors()
    return Board(tx_dec, peer, i2c, host), host, check


EEPROM_SCRIPT = [("write", 0x50, 0x10, [0xDE, 0xAD, 0xBE, 0xEF]), ("read", 0x50, 0x10, 4),
                 ("probe", 0x51), ("cur", 0x50, 2), ("write", 0x50, 0x1E, [1, 2, 3]),
                 ("read", 0x50, 0x18, 1)]


def case_eeprom():
    """v1.1: 24C02 emulator, memory in the tape, Fast-mode controller with timing checks."""
    ctl = I2cController(2, 3, EEPROM_SCRIPT, mode="fast")

    def check(board, h):
        r = ctl.results
        ok = (len(r) == 6 and r[1]["data"] == [0xDE, 0xAD, 0xBE, 0xEF] and r[2]["acks"] == [False]
              and r[5]["data"] == [3])
        return ([] if ok else [f"eeprom {[(x['acks'], x['data']) for x in r]}"]) + board.errors()
    return Board(ctl), None, check


def case_can():
    """CAN 2.0A transmitter in firmware (CRC-15, stuffing) against a receiving node."""
    bus = CanBus(0, 1, 100)
    host = HostScript([(100, 0, (0x7FF << 16) | 8), (150, 0, 0x01020304), (200, 0, 0x05060708),
                       (40000, 0, (0x555 << 16) | 8), (40050, 0, 0xFFFFFFFF), (40100, 0, 0)],
                      drain=[0], poll=1000)

    def check(board, h):
        f = bus.frames
        ok = (len(f) == 2 and f[0]["id"] == 0x7FF and f[0]["data"] == [1, 2, 3, 4, 5, 6, 7, 8]
              and f[1]["id"] == 0x555 and all(x["crc_ok"] for x in f) and h.received[0] == [1, 1])
        return ([] if ok else [f"can {f} {h.received}"]) + board.errors()
    return Board(bus, host), host, check


def case_ps2():
    """PS/2 device in firmware (chip-generated clock, odd parity), scancodes back to back."""
    ps2 = Ps2Host(4, 5)
    host = HostScript([(50, 1, 0x1C), (70, 1, 0xF0)], drain=[1], poll=1000)

    def check(board, h):
        ok = ps2.bytes == [0x1C, 0xF0] and h.received[1] == [1, 1]
        return ([] if ok else [f"ps2 {ps2.bytes} {h.received}"]) + board.errors()
    return Board(ps2, host), host, check


def case_jtag():
    """JTAG controller reading an IDCODE, two requests back to back."""
    tap = JtagTap(4, 5, 6, 7, idcode=0x4BA00477)
    host = HostScript([(20, 2, 0), (40, 2, 0)], drain=[2], poll=500)

    def check(board, h):
        ok = h.received[2] == [0x4BA00477] * 2 and tap.state == "RTI"
        return ([] if ok else [f"jtag {h.received} {tap.state}"]) + board.errors()
    return Board(tap, host), host, check


def case_two_banks():
    """v1.2: PS/2 and JTAG on bank A while SPI and UART run on bank B, at once."""
    ps2 = Ps2Host(0, 1)
    tap = JtagTap(4, 5, 6, 7, idcode=0x4BA00477)
    spi = SpiTarget(sck=0, mosi=1, miso=2, cs=3, mode=3, reply=bytes((0x3C, 0xC3)))
    uart = UartRx(4, UART_TPB)
    host = HostScript([(20, 2, 3), (100, 2, 0x1A5), (110, 2, 0x05A), (30, 0, 0x1C), (40, 1, 0)],
                      drain=[0, 1, 2], poll=300)
    board_b = SplitBoard(spi, uart, outputs=0b11011)

    def check(board, h):
        ok = (ps2.bytes == [0x1C] and h.received[0] == [1] and h.received[1] == [0x4BA00477]
              and spi.frames == [[0xA5, 0x5A]] and h.received[2] == [0x3C, 0xC3]
              and uart.bytes == [0x55, 0x4B, 0x21, 0x0A])
        return (([] if ok else [f"two banks {ps2.bytes} {h.received} {spi.frames} {uart.bytes}"])
                + board.errors() + board_b.errors())
    return Board(ps2, tap, host), host, check, board_b


def case_swd():
    """SWD host: connect (JTAG-to-SWD) and DPIDR read, a SELECT write that is WAITed
    twice, a posted AP read and RDBUFF (the AP's IDR)."""
    from escmodels import SwdTarget
    tgt = SwdTarget(4, 5, dpidr=0x2BA01477, waits=2, ap_regs={(0, 0xFC): 0x24770011})
    host = HostScript([(20, 2, 0x80000004), (40, 2, 0x10), (50, 2, 0xF0),
                       (8000, 2, 0x1E), (8010, 2, 0x1C)], drain=[2], poll=300)

    def check(board, h):
        ok = (h.received[2] == [1, 0x2BA01477, 0x201, 0, 1, 0, 1, 0x24770011]
              and tgt.switches == 1 and tgt.writes == [(0, 0x8, 0xF0)])
        return ([] if ok else [f"swd {[hex(v) for v in h.received[2]]}"]) + board.errors()
    return Board(tgt, host), host, check
def case_nec_ir():
    """NEC IR: the transmitter's 38 kHz carrier through a receiver-module model into the
    receiver program, a frame and a repeat code one slot later, at a 2.5 MHz timebase
    (nec_ir_cosim.asm; the models' tick is 400 ns)."""
    from escmodels import NecReceiver, Tsop
    rx = NecReceiver(0, tick_ns=400.0)
    host = HostScript([(50, 0, 0x5AA5), (100, 0, 1 << 31)], drain=[0, 1], poll=500)

    def check(board, h):
        ok = (rx.frames() == [(0xA5, 0x5A), "R"] and h.received[0] == [1, 1]
              and h.received[1] == [0x5A00A5, 1 << 31])
        return ([] if ok else [f"nec {rx.events} {h.received}"]) + board.errors()
    return Board(rx, Tsop(0, 1, tick_ns=400.0), host), host, check


def eeprom_tape(image):
    for a in range(256):
        image.tape[a] = (a * 7 + 3) & 0xFF


def spi_target_case(mode, t_high=30, t_low=30):
    """SPI target (25xx-style memory in the tape) at its rated limit, 416 kHz SCK, against
    a controller model that checks MISO setup/hold: WRITE, READ back across a frame
    boundary, a READ and a WRITE cut mid-byte, frames back to back (CS_n high 4 us).
    (test/mutation/fw_mutants.py runs the falling-edge build, MODE 1, with 38 and 38: its
    rated 76-tick period.)"""
    from escmodels.spi import SpiController
    mem = [(a * 7 + 3) & 0xFF for a in range(256)]

    def factory():
        frames = [([0x02, 0x10, 0xDE, 0xAD], None),
                  ([0x03, 0x0F, 0, 0, 0, 0], [None, None, mem[0x0F], 0xDE, 0xAD, mem[0x12]]),
                  ([0x03, 0x10, 0, 0], [None, None, 0xDE, 0xAD], 21),
                  ([0x02, 0x11, 0x55, 0x66], None, 27),
                  ([0x03, 0x11, 0], [None, None, 0x55])]
        ctl = SpiController(4, 5, 6, 7, frames, mode=mode, t_high=t_high, t_low=t_low,
                            t_css=25, t_idle=100)

        def check(board, h):
            return ([] if ctl.done else ["spi_target: controller script not finished"]) + board.errors()
        return Board(ctl), None, check
    return factory


def puzzle_chip_case(board_bits, post):
    """The emulated puzzle chip (firmware/puzzle_chip.asm) at its rated clock: shortest
    period with the shortest high phase, a reset, then `board_bits` sent with no idle edge,
    then `post` idle edges. The chip's O (bank A) and success (B4) are read just before
    every rising edge and compared with the reference model (escmodels.starchip)."""
    from escasm import assemble_file
    from escmodels.starchip import StarChipDriver
    sym = assemble_file(Path(__file__).resolve().parents[2] / "firmware" / "puzzle_chip.asm").symbols
    seq = [(0, 0, 0)] * 2 + [(1, 1, b) for b in board_bits] + [(1, 0, 0)] * post

    def factory():
        drv = StarChipDriver(seq, sym["CLK_PERIOD"], sym["CLK_HIGH"], start=300)

        def check(board, h):
            got, want = drv.observed(), drv.expected()
            if len(got) != len(want):
                return [f"puzzle_chip: {len(got)} edges observed, {len(want)} expected"]
            bad = [k + 1 for k, (g, w) in enumerate(zip(got, want)) if g != w]
            return [f"puzzle_chip: differs from the model before edges {bad[:5]}"] if bad else []
        return Board(drv.probe, pullups=0), None, check, SplitBoard(drv, outputs=0x10, pullups=0)
    return factory, StarChipDriver(seq, sym["CLK_PERIOD"], sym["CLK_HIGH"], start=300).end()


def _puzzle_solution():
    """The puzzle's solution cells, from test/puzzle/solution_cells.txt (its one copy),
    read by test/puzzle/stimuli.py (loaded by path: test/puzzle stays off sys.path)."""
    import importlib.util
    path = Path(__file__).resolve().parents[1] / "puzzle" / "stimuli.py"
    spec = importlib.util.spec_from_file_location("puzzle_stimuli", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.solution()


PUZZLE_SOLUTION = _puzzle_solution()


def translated_chip_case(name, steps):
    """A chip translated from its Verilog (sw/escrtl, test/chips): the first `steps` words of its
    list at the shortest period it states, held to what the original did under Icarus."""
    import gzip
    import importlib.util
    import json
    from escasm import assemble_file
    from escmodels.rtlchip import Player, differences
    from escrtl import load
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("chip_stimuli", root / "test/chips/chip_stimuli.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    v = json.loads(gzip.decompress((root / f"test/chips/vectors/{name}.json.gz").read_bytes()))
    words, want = mod.LISTS[name](v["seed"], v["steps"])[:steps], v["outputs"][:steps]
    fw = f"chips/{name}.asm"
    image, chip = assemble_file(root / "firmware" / fw), load(root / "test/chips" / name)
    def factory():
        p = Player(chip, image, words)

        def check(board, h):
            bad = differences(p.seen, want)
            return [f"{name}: differs from the original at steps {[b[0] for b in bad[:5]]}"] if bad else []
        return p.bank_a, None, check, p.bank_b
    return fw, Player(chip, image, words).end(), factory


# name -> (firmware, ticks, factory() -> (board, host, check(board, host) -> list[str])
#          [, board_b] for programs on pin bank B)
def serial_case(baud, msg):
    """Generated UART-framed transmitters (escgen): one byte per host word."""
    def factory():
        rx = UartRx(0, 25e6 / baud)
        frame = int(11 * 25e6 / baud)
        host = HostScript([(100 + frame * i, 0, b) for i, b in enumerate(msg)])

        def check(board, h):
            return ([] if rx.bytes == list(msg) else [f"bytes {rx.bytes}"]) + board.errors()
        return Board(rx, host), host, check
    return factory


DMX_SLOTS = [0] + [(7 * i + 1) & 0xFF for i in range(1, 512)]
WS_COLOURS = [0x00FF00, 0xFF0000, 0x123456]


def dmx_tape(image):
    for w in range(128):
        image.tape[w] = sum(DMX_SLOTS[4 * w + j] << (8 * j) for j in range(4))


def ws_tape(image):
    image.tape[0] = len(WS_COLOURS)
    for i, c in enumerate(WS_COLOURS):
        image.tape[1 + i] = c


def case_gen_slow():
    """dmx512_tx at 5 MHz on bank A pin 0 and the display animation on bank B."""
    rx = DmxRx(0, clock_hz=5e6)
    seen = []

    def board_b(t, ob):
        if not seen or seen[-1][1] != ob:
            seen.append((t, ob))
        return 0

    def check(board, h):
        errs = list(rx.violations)
        if not rx.packets or rx.packets[0]["slots"] != DMX_SLOTS:
            errs.append(f"dmx packets {[len(p['slots']) for p in rx.packets]}")
        obs = [ob for _, ob in seen]          # from reset: released (and the RTL's t=-1)
        frames = obs[next(i for i, ob in enumerate(obs) if ob not in (0, 0x1F)):]
        if frames[:5] != [0x04, 0x08, 0x02, 0x01, 0x10]:
            errs.append(f"display frames {frames[:6]}")
        return errs + board.errors()
    return Board(rx), None, check, board_b


def case_ws2812_gen():
    dec = Ws2812Decoder(0, reset_us=280)

    def check(board, h):
        dec.finish()
        ok = dec.frames[:1] == [WS_COLOURS]
        return ([] if ok else [f"ws2812 {dec.frames}"]) + board.errors()
    return Board(dec), None, check


class UsbBoard:
    """v1.4: the USB keyboard's world, a reactive USB host (escmodels.usb) on the pins and a
    host that pushes key reports into context 1's mailbox."""

    def __init__(self, script, pushes):
        self.out: dict = {}
        self.usb = UsbHost()
        self.usb.start(lambda h: script(h, self.out))
        self.host = HostScript(pushes)

    def __call__(self, t, uio_out, uio_oe):
        self.host.step(t, None)
        return self.usb(t, uio_out, uio_oe)


def case_usb_hid():
    """firmware/usb_hid.asm (line unit, v1.4): reset, descriptors, SET_ADDRESS (the token
    CRC-5 from a CRC job), SET_CONFIGURATION, then key reports on endpoint 1."""
    def script(h, out):
        yield from bus_reset(h, 1000)
        out["dev"] = yield from control(h, 0, setup_bytes(0x80, 6, 0x0100, 0, 18))
        out["setaddr"] = yield from control(h, 0, setup_bytes(0, 5, 3, 0, 0))
        yield ("idle", 2000)
        out["cfg"] = yield from control(h, 3, setup_bytes(0x80, 6, 0x0200, 0, 34))
        out["setcfg"] = yield from control(h, 3, setup_bytes(0, 9, 1, 0, 0))
        out["reports"] = []
        for _ in range(4):
            yield ("idle", 2 * h.p)
            yield ("send", [SE0, SE0, J])
            yield ("idle", 3000)
            r = yield from in_txn(h, 3, 1)
            out["reports"].append((r.packet.name, r.packet.body[:-2].hex()) if r else None)

    reports = [bytes([0, 0, 4 + i, 0, 0, 0, 0, 0]) for i in range(2)]
    pushes = [(30000 + 10000 * j + i, 0, int.from_bytes(r[4 * i:4 * i + 4], "little"))
              for j, r in enumerate(reports) for i in range(2)]
    board = UsbBoard(script, pushes)

    def check(b, h):
        o, errs = b.out, list(b.usb.errors)
        if not b.usb.done:
            errs.append("usb script unfinished")
        elif (len(o["dev"]) != 18 or o["dev"][8:12] != bytes((0x09, 0x12, 0x01, 0x00))
              or len(o["cfg"]) != 34 or o["setaddr"] != b"" or o["setcfg"] != b""):
            errs.append(f"usb enumeration {o}")
        elif o["reports"] != [("DATA0", "0000040000000000"), ("DATA1", "0000050000000000"),
                              ("NAK", ""), ("NAK", "")]:
            errs.append(f"usb reports {o['reports']}")
        # every reply exactly at its certified tick (the host model checks USB's 2 to 6.5
        # bit times separately); pad_audit.py's pins add 2 ticks a round trip per tick of delay
        want = 99 + 2 * getattr(b, "pad_delay", 0)
        if any(r.turnaround != want for r in b.usb.replies):
            errs.append(f"turnarounds {sorted({r.turnaround for r in b.usb.replies})}")
        return errs
    return board, board.host, check


def case_nec_gen():
    """One generated NEC frame at 2.5 MHz into the receiver model, acknowledged."""
    from escmodels import NecReceiver
    rx = NecReceiver(0, tick_ns=400.0)
    raw = 0x5A | (0xA5 << 8) | (0xC3 << 16) | (0x3C << 24)
    host = HostScript([(100, 0, raw)], drain=[0], poll=997)

    def check(board, h):
        ok = rx.frames() == [(0x5A, 0xC3)] and h.received[0] == [1]
        return ([] if ok else [f"nec {rx.events} acks {h.received}"]) + board.errors()
    return Board(rx, host), host, check


def case_dshot():
    """DShot600 to four ESC models from one context; throttle values from the host in
    the other (all four, then motor 1 with telemetry), both in the same frame. The run
    ends between frames."""
    from escmodels import DshotEsc
    escs = [DshotEsc(i) for i in range(4)]
    host = HostScript([(2000, 1, (1 << 14) | (48 << 1)), (2004, 1, (1 << 12) | (1000 << 1) | 1)])

    def check(board, h):
        for e in escs:
            e.flush()
        got = [e.frames[-1][:3] if e.frames else None for e in escs]
        ok = got == [(48, 0, True), (1000, 1, True), (48, 0, True), (48, 0, True)]
        return ([] if ok else [f"dshot {got}"]) + board.errors()
    return Board(*escs, host), host, check


PWM_SAMPLES = [0x5A, 0, 255, 1, 254, 128, 0x33, 0xCC] + [(37 * i + 11) & 0xFF for i in range(24)]


def case_pwm_audio():
    """PWM audio: 32 samples (the extremes among them), four to a word, pushed one word every
    5,000 ticks (the program drains a word a sample, 2,268 ticks, so the mailbox never fills);
    the receiver decodes each sample from its eight periods and times every edge."""
    from escmodels.pwm_audio import PwmAudioReceiver
    rx = PwmAudioReceiver(6)
    s = PWM_SAMPLES
    words = [s[i] << 24 | s[i + 1] << 16 | s[i + 2] << 8 | s[i + 3] for i in range(0, len(s), 4)]
    host = HostScript([(3000 + 5000 * i, 1, w) for i, w in enumerate(words)])

    def check(board, h):
        got = rx.samples
        ok = s[0] in got and got[got.index(s[0]):got.index(s[0]) + len(s)] == s
        return ([] if ok else [f"pwm_audio {got[:12]}"]) + rx.errors() + board.errors()
    return Board(rx, host), host, check


def case_sent():
    """SENT sensor frames back to back; a new value from the host mid-run."""
    from escmodels import SentReceiver
    rx = SentReceiver(0)
    host = HostScript([(2000, 1, 0x3ABCDEF)])

    def check(board, h):
        got = [(f["status"], f["data"], f["crc_ok"]) for f in rx.frames]
        ok = (0, [0] * 6, True) in got and got[-1] == (3, [10, 11, 12, 13, 14, 15], True)
        return ([] if ok else [f"sent {got}"]) + board.errors()
    return Board(rx, host), host, check


def case_can_rx():
    """CAN receiver on the line unit: standard, extended and remote frames back to back
    from other nodes, CRC-15 checked from the line unit's CRC register."""
    from escmodels import CanSource, encode_frame
    frames = [encode_frame(0x123, bytes((0x11, 0x22))), encode_frame(0x1ABCDE12, bytes(range(1, 9)), ext=True),
              encode_frame(0x7FF, b"", rtr=1, dlc=3)]
    plays, t0 = [], 1000
    for lv in frames:
        plays.append((t0, lv))
        t0 += (len(lv) + 3) * 100
    host = HostScript([], drain=[1], poll=1000)

    def check(board, h):
        want = [0x123, 2, 0x11220000, 0x9ABCDE12, 8, 0x01020304, 0x05060708, 0x400007FF, 3]
        ok = h.received[1] == want
        return ([] if ok else [f"can_rx {[hex(w) for w in h.received[1]]}"]) + board.errors()
    return Board(CanSource(1, plays, 100), host), host, check


def case_cec():
    """HDMI-CEC at a 250 kHz timebase: the chip sends CEC Version to a TV model, which
    acknowledges it; then the TV sends Give Physical Address to the chip, which
    acknowledges it and reports both blocks."""
    from escmodels import CecDevice
    tv = CecDevice(0, 0, tick_ns=4000.0, send=[(7500, [0x04, 0x83])])
    host = HostScript([(100, 0, 3), (200, 0, 0x40), (4000, 0, 0x9E), (4100, 0, 0x05)], drain=[0], poll=500)

    def check(board, h):
        ok = ([f["bytes"] for f in tv.frames] == [[0x40, 0x9E, 0x05], [0x04, 0x83]]
              and tv.frames[0]["acks"] == [0, 0, 0] and [r for r, _ in tv.results] == ["ack"]
              and h.received[0] == [0x40000000, 0x400 | (0x04 << 2), (0x83 << 2) | 2])
        return ([] if ok else [f"cec {tv.frames} {tv.results} {h.received}"]) + board.errors()
    return Board(tv, host), host, check


def case_dali():
    """DALI control gear at a 250 kHz timebase: QUERY CONTROL GEAR PRESENT, direct arc
    power, QUERY ACTUAL LEVEL; the answers come 7.5 ms after each query's last edge."""
    from escmodels import DaliController
    ctl = DaliController(0, [(1000, 0x0191), (11000, 0x0042), (21000, 0x01A0)], tick_ns=4000.0)
    host = HostScript([], drain=[0], poll=500)

    def check(board, h):
        ans = [a[0] if a else None for a in ctl.answers]
        ok = ans == [0xFF, None, 0x42] and h.received[0] == [0x30191, 0x10042, 0x301A0]
        return ([] if ok else [f"dali {ctl.answers} {h.received}"]) + board.errors()
    return Board(ctl, host), host, check


def case_can_tx_lu():
    """v1.6: CAN at 1 Mbit/s on the line unit (25 ticks a bit at the default clock), two
    frames, acknowledged by the bus model."""
    bus = CanBus(0, 1, 25)
    host = HostScript([(600, 0, (0x123 << 16) | 2), (650, 0, 0xDEAD0000), (700, 0, 0),
                       (4000, 0, (0x7FF << 16) | 8), (4050, 0, 0x01234567), (4100, 0, 0x89ABCDEF)],
                      drain=[0], poll=500)

    def check(board, h):
        f = bus.frames
        ok = ([(x["id"], x["data"]) for x in f] == [(0x123, [0xDE, 0xAD]),
                                                     (0x7FF, [1, 0x23, 0x45, 0x67, 0x89, 0xAB, 0xCD, 0xEF])]
              and all(x["crc_ok"] for x in f) and h.received[0] == [1, 1])
        return ([] if ok else [f"can_tx_lu {f} {h.received}"]) + board.errors()
    return Board(bus, host), host, check


def case_spi_tx():
    """v1.6: write-only SPI through the line unit's clock pattern, 4 ticks a bit."""
    from escmodels import SpiTarget
    tgt = SpiTarget(4, 5, 6, 7, 0, part="W25Q80DV")          # line rate: a fast listener
    host = HostScript([(100, 0, 3), (110, 0, 0xA53C0F00), (1500, 0, 5), (1510, 0, 0x01020304),
                       (1520, 0, 0x05000000)], drain=[0], poll=300)

    def check(board, h):
        ok = (tgt.frames == [[0xA5, 0x3C, 0x0F], [1, 2, 3, 4, 5]] and not tgt.violations
              and h.received[0] == [1, 1])
        return ([] if ok else [f"spi_tx {tgt.frames} {tgt.violations} {h.received}"]) + board.errors()
    return Board(tgt, host), host, check


def case_eth_tx():
    """v1.6: a 10BASE-T link pulse, then a frame from the host: preamble, SFD, frame and
    its FCS (checked against zlib's CRC-32) from one SEND, at 2 ticks a Manchester cell."""
    rec = EthTxMonitor()
    frame = bytes(range(60))
    words = [int.from_bytes(frame[i:i + 4], "little") for i in range(0, 60, 4)]
    # RX polling and the link-pulse path add work between stores.
    host = HostScript([(300 + 60 * i, 0, w) for i, w in enumerate([60] + words)], drain=[0], poll=400)

    def check(board, h):
        ok = rec.frames == [frame] and len(rec.link_pulses) == 1 and len(h.received[0]) == 1
        return ([] if ok else [f"eth {rec.frames} {rec.link_pulses} {h.received}"]) + board.errors()
    return Board(rec, host), host, check


def case_eth_rx():
    """v3: 10BASE-T frames into eth_rx.asm at 50 MHz through the cell decoder and the
    both-edge pin sampler: a bit period 100 ppm long, each edge moved by up to 10 ns, so
    the falling-edge sample (pin_h) decides where many edges fall. Two good frames and one
    with a flipped bit; the host gets each byte for byte and the FCS verdicts. The 400-byte
    frame fails with one sample a tick (the pins at the falling edge taken as at the rising
    one): sw/tests/test_eth_rx.py checks that this waveform needs pin_h."""
    import zlib
    from escmodels import EthSource, wire_bits
    head = bytes.fromhex("ffffffffffff 020000000001 0800")
    fa, fb = head + bytes(range(46)), head + bytes((i * 37) & 0xFF for i in range(386))
    bad = bytearray(fa)
    bad[30] ^= 0x04
    plays = [wire_bits(fa), wire_bits(fb),
             wire_bits(fa)[:64] + wire_bits(bytes(bad), fcs=False)[64:] + wire_bits(fa)[-32:]]
    sched, t = [], 1500
    for bits in plays:
        sched.append((t, bits))
        t += len(bits) * 5 + 2500
    src = EthSource(2, sched, 10, ppm=100.0, jitter=1.0, seed=7)
    host = HostScript([], drain=[0], poll=4)

    def check(board, h):
        w, got = list(h.received[0]), []
        while w:
            hd = w.pop(0)
            n = ((hd & 0x3FFF) + 31) // 32
            got.append((hd >> 31, (hd & 0x3FFF) // 8,
                        b"".join(x.to_bytes(4, "little") for x in w[:n])[:(hd & 0x3FFF) // 8]))
            del w[:n]
        want = [(1, 64, fa + zlib.crc32(fa).to_bytes(4, "little")),
                (1, 404, fb + zlib.crc32(fb).to_bytes(4, "little")),
                (0, 64, bytes(bad) + zlib.crc32(fa).to_bytes(4, "little"))]
        return ([] if got == want else [f"eth_rx {[(g, n) for g, n, _ in got]}"]) + board.errors()
    board = Board(src, host)
    board.half = src.half              # the pins at the falling edge (Machine.half, pin_h)
    return board, host, check


def case_i2c_timing():
    """v3: the bus timing monitor through the whole chip. I2C writes between two other
    devices with planted faults (a short high phase, a short low phase that also makes the
    period short, a data change 5 ticks before the rise, a clock held low past the stuck
    limit) and pulses exactly at each limit; every report must be a violation of the
    waveform's own edges, with its rule, kind, interval and counts, at one latency."""
    from escmodels.i2c_wave import ANY, FALL, RISE, I2cWave
    rules = [(0, RISE, 0, FALL, 200, 0), (0, FALL, 0, RISE, 235, 5000),
             (1, ANY, 0, RISE, 12, 0), (0, RISE, 0, RISE, 500, 0)]
    plant = {5: {"high": 150}, 6: {"low": 350}, 8: {"high": 200}, 9: {"low": 300},
             11: {"high": 265}, 12: {"low": 235, "high": 300}, 14: {"low": 200},
             22: {"hold": 245}, 30: {"low": 6000}, 36: {"low": 5000}}
    wave = I2cWave(0, 1, 1000, [bytes([0xA0, 0x55, 0x0F]), bytes([0xA1, 0xC3])], plant=plant)
    host = HostScript([], drain=[0], poll=8)

    def check(board, h):
        by_tick: dict[int, list] = {}
        for k, r in enumerate(rules):
            for kind, t, ivl in wave.violations(*r):
                by_tick.setdefault(t, []).append((k, kind == "late", ivl))
        w = h.received[0]
        reps = [tuple(w[i:i + 3]) for i in range(0, len(w) - 2, 3)]
        got = [((rec >> 16) & 3, (rec >> 30) & 1 == 1, rec & 0xFFFF, counts)
               for rec, _, counts in reps]
        want = [(*min(vs), sum(1 << (8 * k) for k, _, _ in vs)) for _, vs in sorted(by_tick.items())]
        lat = {tick - t for (_, tick, _), t in zip(reps, sorted(by_tick))}
        ok = len(want) == 4 and got == want and len(w) == 3 * len(want) and len(lat) == 1
        return ([] if ok else [f"i2c_timing got {got} want {want} lat {lat}"]) + board.errors()
    return Board(wave, host), host, check


def case_spi_sniff(quiet=2000):
    """v3: the line unit's external-clock receiver as an SPI sniffer: a controller writes
    three frames in mode 1 (sampled on falling SCK edges) to a target the chip only listens
    to, the first opening with a 1 bit (the receive starts at once, no start bit); the host
    gets every frame bit for bit. With quiet = 4000 (FW_EQU
    spi_sniff_long) a frame can only end at the bit timer's saturation: 1.5 x 4000 > 4,093."""
    from escmodels.spi import SpiController
    frames = [bytes([0xC5, 0x01, 0xFF, 0x80]), bytes([0x3A]), bytes(range(0x10, 0x20))]
    ctl = SpiController(0, 1, 2, 3, [(f, None) for f in frames], mode=1, t_high=4, t_low=4,
                        t_css=24, t_idle=2 * quiet + 2000, start_at=400)
    host = HostScript([], drain=[0], poll=4)

    def check(board, h):
        w, got = list(h.received[0]), []
        while w:
            n = w.pop(0)
            k = (n + 31) // 32
            got.append((n, b"".join(x.to_bytes(4, "big") for x in w[:k])[:n // 8]))
            del w[:k]
        ok = got == [(8 * len(f), f) for f in frames]
        return ([] if ok else [f"spi_sniff {[(n, d.hex()) for n, d in got]}"]) + board.errors()
    return Board(ctl, host), host, check


def case_udp_tx():
    """v1.6: a UDP datagram, headers and IPv4 checksum built on chip, padded to 60 bytes."""
    import struct
    rec = EthTxMonitor()
    pay = b"escapement says hi"
    ip = bytearray(struct.pack("!BBHHHBBH4s4s", 0x45, 0, 28 + len(pay), 0, 0x4000, 64, 17, 0,
                               bytes([192, 168, 1, 100]), b"\xff" * 4))
    s_ = sum(struct.unpack("!10H", ip))
    s_ = (s_ & 0xFFFF) + (s_ >> 16)
    ip[10:12] = struct.pack("!H", ~s_ & 0xFFFF)
    frame = (b"\xff" * 6 + bytes.fromhex("020000000001") + b"\x08\x00" + bytes(ip)
             + struct.pack("!HHHH", 5000, 5000, 8 + len(pay), 0) + pay)
    padded = pay + b"\0" * (-len(pay) % 4)
    words = [len(pay)] + [int.from_bytes(padded[i:i + 4], "little") for i in range(0, len(padded), 4)]
    # (the store loop takes a word per ~40 ticks; the host model does not wait for room)
    host = HostScript([(300 + 100 * i, 0, w) for i, w in enumerate(words)], drain=[0], poll=400)

    def check(board, h):
        ok = rec.frames == [frame] and len(rec.link_pulses) == 1 and len(h.received[0]) == 1
        return ([] if ok else [f"udp {rec.frames} {rec.link_pulses} {h.received}"]) + board.errors()
    return Board(rec, host), host, check


class _Encoder(Device):
    """A quadrature encoder on pins 0 (A) and 1 (B): steps [(tick, +1 / -1)]."""

    def __init__(self, steps):
        self.steps, self.k, self.ph = steps, 0, 0

    def step(self, t, bus):
        while self.k < len(self.steps) and self.steps[self.k][0] <= t:
            self.ph = (self.ph + self.steps[self.k][1]) % 4
            self.k += 1
        g = [0, 1, 3, 2][self.ph]
        return (~g & 3, g)


def case_quadrature():
    """v1.6: 30 steps forward and 10 back from capture records; the host asks once."""
    steps = [(500 + 120 * k, 1 if k < 30 else -1) for k in range(40)]
    host = HostScript([(6000, 0, 0)], drain=[0], poll=200)

    def check(board, h):
        ok = h.received[0] == [20]
        return ([] if ok else [f"quadrature {h.received}"]) + board.errors()
    return Board(_Encoder(steps), host), host, check


def modbus_tape(image):
    for k in range(64):
        image.tape[k] = 0x1000 + k


def case_modbus():
    """v1.6: Modbus RTU server: Write Multiple Registers, a read across them, an
    exception; the write's notice to the host."""
    from escmodels.modbus import ModbusClient, adu
    reqs = [(adu(1, bytes([16, 0, 4, 0, 2, 4, 0xBE, 0xEF, 0x12, 0x34])), True),
            (adu(1, bytes([3, 0, 3, 0, 4])), True), (adu(1, bytes([5, 0, 0, 0xFF, 0])), True)]
    cl = ModbusClient(ro=1, di=0, de=2, ticks_per_bit=3e6 / 19200, requests=reqs,
                      start=7200, turn=600, tick_ns=1e6 / 3000)
    host = HostScript([], drain=[0], poll=500)

    def check(board, h):
        out = [bytes(r["bytes"]) for r in cl.replies]
        ok = (len(out) == 3 and out[1][:3] == bytes([1, 3, 8])
              and out[1][3:11] == bytes.fromhex("1003beef12341006") and out[2][:3] == bytes([1, 0x85, 1])
              and h.received[0] == [4 | 2 << 16])
        return ([] if ok else [f"modbus {[o.hex() for o in out]} {h.received}"]) + board.errors()
    return Board(cl, host), host, check


def case_sbus():
    """v1.6: S.BUS receiver: two frames, the second with the failsafe flag, decoded into
    the tape under the sequence count; a notice per frame."""
    from escmodels.sbus import SbusSource, encode
    ch = [[(37 * k + 172 * f) & 0x7FF for k in range(16)] for f in range(2)]
    src = SbusSource(0, 50, [(1000, encode(ch[0])), (35000, encode(ch[1], flags=0x08))])
    host = HostScript([], drain=[0], poll=300)

    def check(board, h):
        ok = h.received[0] == [1, 2 | 0x08 << 16]
        return ([] if ok else [f"sbus {h.received}"]) + board.errors()
    return Board(src, host, pullups=0), host, check


class _Square(Device):
    """A square wave on one pin from tick `start`: `period` ticks, high for `high`."""

    def __init__(self, pin, period, high, start):
        self.m, self.period, self.high, self.start = 1 << pin, period, high, start

    def step(self, t, bus):
        up = t >= self.start and (t - self.start) % self.period < self.high
        return (0, self.m) if up else (self.m, 0)


def case_freq_meter():
    """v1.6: reciprocal counting from capture timestamps, 8 periods a gate: exact."""
    host = HostScript([], drain=[0], poll=300)

    def check(board, h):
        r = [v & 0xFFFFFF for v in h.received[0]]
        ok = len(r) >= 6 and set(zip(r[::2], r[1::2])) == {(2000, 600)}
        return ([] if ok else [f"freq_meter {r}"]) + board.errors()
    return Board(_Square(3, 250, 75, 400), host), host, check


# v1.6 transmitters, each at a low clock (FW_EQU) so a frame fits a short run; the models
# time in real time from the same clock, and the co-simulation compares every tick.
def _ir_case(model, khz, code, want):
    def case():
        import escmodels
        rx = getattr(escmodels, model)(0, tick_ns=1e6 / khz)
        host = HostScript([(100, 0, code)], drain=[0], poll=500)

        def check(board, h):
            rx.finish()
            got = [want(f) for f in rx.frames()]
            return ([] if got == [code] else [f"{model} {got}"]) + board.errors()
        return Board(rx, host, pullups=0), host, check
    return case


SAMSUNG_CODE = 0x0707 | 0x02 << 16 | 0xFD << 24     # custom 0x0707, data 0x02 and its complement
PANASONIC_CODE = 0x100 | 0x3D << 12 | (0x10 ^ 0x3D) << 20   # address 0x100, command 0x3D, parity
                                                     # (sw/tests/test_ir.py: panasonic(0x100, 0x3D))
SHARP_A = 0x01 | 0x16 << 5 | 1 << 13                 # address 1, command 0x16, expansion 1, check 0
SHARP_WORD = SHARP_A | (0x01 | (~SHARP_A & 0x7FE0)) << 15   # and its partner, inverted


def case_sharp():
    """v3: a Sharp code: the frame, then 40 ms later its partner with command, expansion and
    check inverted, from one host word, at 2 MHz."""
    from escmodels import SharpReceiver
    rx = SharpReceiver(0, tick_ns=500)
    host = HostScript([(100, 0, SHARP_WORD)], drain=[0], poll=500)

    def check(board, h):
        rx.finish()
        return ([] if rx.pairs() == [(0x01, 0x16)] else [f"sharp {rx.frames()}"]) + board.errors()
    return Board(rx, host, pullups=0), host, check


def case_xy2():
    """v3: XY2-100 at 40 MHz: the default square, six frames on each axis, every clock
    period, edge and parity checked by the scanner model."""
    from escmodels.xy2 import Xy2Scanner
    sc = Xy2Scanner(0, 1, {"x": 2, "y": 3}, tick_ns=25)
    q = 0x4000

    def check(board, h):
        xs, ys = [v for v, _ in sc.frames["x"]], [v for v, _ in sc.frames["y"]]
        ok = (not sc.violations and xs[:6] == [-q, q, q, -q, -q, q] and ys[:6] == [-q, -q, q, q, -q, -q])
        return ([] if ok else [f"xy2 {xs} {ys} {sc.violations[:2]}"]) + board.errors()
    return Board(sc, pullups=0), None, check


J1850_OBD = bytes([0x68, 0x6A, 0xF1, 0x01, 0x00])   # OBD-II mode 1, PID 0; CRC 0x17


def case_j1850():
    """v3: an SAE J1850 VPW frame (an OBD-II request) at 4 MHz: every symbol's length, the
    SOF and the CRC-8 checked by the VPW receiver model."""
    from escmodels.j1850 import VpwReceiver
    rx = VpwReceiver(0, tick_ns=250)
    host = HostScript([(100 + 100 * k, 0, b | (0x100 if k == 4 else 0)) for k, b in enumerate(J1850_OBD)],
                      drain=[0], poll=500)

    def check(board, h):
        ok = (not rx.violations and [(d, c) for d, c, _ in rx.frames] == [(J1850_OBD, True)]
              and h.received[0] == [1])
        return ([] if ok else [f"j1850 {rx.frames} {rx.violations[:2]} {h.received}"]) + board.errors()
    return Board(rx, host, pullups=0), host, check


OREGON_WORD = 0x235 | 0x47 << 16             # 23.5 degC, 47 %: BCD, as a sensor's host gives it


def case_oregon():
    """v3: an Oregon Scientific v2.1 THGR122NX reading at 200 kHz: the message twice,
    every RF interval, the doubled bits, sync and checksum checked by the station model.
    Rolling code 0x3A (FW_EQU), not the default 0xBB, so that a decoder that read its two
    nibbles the other way round would report another sensor."""
    from escmodels.oregon import OregonV21Receiver
    rx = OregonV21Receiver(0, tick_ns=5000)
    host = HostScript([(100, 0, OREGON_WORD)], drain=[0], poll=500)

    def check(board, h):
        ok = not rx.violations and rx.readings() == [(1, 0x3A, False, 235, 47)] * 2 and h.received[0] == [1]
        return ([] if ok else [f"oregon {rx.readings()} {rx.violations[:2]} {h.received}"]) + board.errors()
    return Board(rx, host, pullups=0), host, check


def case_flexray():
    """v3: a FlexRay frame at 2.5 Mbit/s from 25 MHz: TSS, FSS, every BSS, FES, both CRCs
    and the header checked by the channel A receiver model."""
    from escmodels.flexray import FlexRayReceiver
    rx = FlexRayReceiver(0, tick_ns=40, bit_ns=400)
    host = HostScript([(100, 0, (0b00100 << 11 | 0x123) << 16 | 5), (1100, 0, 0x00010203),
                       (2100, 0, 0x04050607)], drain=[0], poll=200)

    def check(board, h):
        got = [(f["id"], f["cycle"], f["payload"], f["header_crc_ok"], f["frame_crc_ok"]) for f in rx.frames]
        ok = not rx.violations and got == [(0x123, 5, bytes(range(8)), True, True)] and h.received[0] == [1]
        return ([] if ok else [f"flexray {got} {rx.violations[:2]} {h.received}"]) + board.errors()
    return Board(rx, host, pullups=0xFF), host, check


def ws2801_tape(image):
    image.tape[0] = 2
    image.tape[1], image.tape[2] = 0x102030, 0xA5C30F


def case_ws2801():
    """v3: a WS2801 chain of two LEDs from the tape at 25 MHz, latched twice."""
    from escmodels.ws2801 import Ws2801Chain
    chain = Ws2801Chain(0, 1, 2, tick_ns=40)

    def check(board, h):
        ok = chain.latches[:2] == [[0x102030, 0xA5C30F]] * 2 and not chain.violations
        return ([] if ok else [f"ws2801 {chain.latches} {chain.violations[:2]}"]) + board.errors()
    return Board(chain, pullups=0), None, check


SWIM_UID = 0x4865
SWIM_MEM = {SWIM_UID + k: v for k, v in enumerate([0x00, 0x5A, 0x00, 0x3C])}


def case_swim():
    """v3: an STM8 SWIM host at 50 MHz against the UM0470 target model: the entry
    sequence, the synchronization frame, SWIM_CSR = 0xA0 by WOTF, then a 4-byte ROTF."""
    from escmodels.swim import SWIM_CSR, SwimTarget
    tgt = SwimTarget(0, tick_ns=20, mem=SWIM_MEM)
    host = HostScript([(100, 0, 3 << 24 | SWIM_UID)], drain=[0], poll=300)

    def check(board, h):
        ok = (not tgt.violations and tgt.mem[SWIM_CSR] == 0xA0
              and h.received[0] == [4, 0x00, 0x5A, 0x00, 0x3C])
        return ([] if ok else [f"swim {h.received} {tgt.violations[:2]}"]) + board.errors()
    return Board(tgt, host, pullups=0x01), host, check


def case_ev1527():
    """v1.6: a 24-bit EV1527 code through the OOK receiver model, at 2 MHz."""
    from escmodels import Ev1527Receiver
    rx = Ev1527Receiver(0, tick_ns=500)
    host = HostScript([(100, 0, 0xABCDE5)], drain=[0], poll=500)

    def check(board, h):
        return ([] if rx.codes()[:1] == [0xABCDE5] else [f"ev1527 {rx.codes()}"]) + board.errors()
    return Board(rx, host, pullups=0), host, check


def case_dcc():
    """v1.6: one DCC packet (address, instruction, check byte) to the decoder, at 4 MHz."""
    from escmodels import DccDecoder
    dec = DccDecoder(0, tick_ns=250)
    host = HostScript([(100, 0, 0x03 | 0x74 << 8 | (0x03 ^ 0x74) << 16)], drain=[0], poll=500)

    def check(board, h):
        got = dec.packets()
        ok = (got and got[0]["bytes"] == [0x03, 0x74, 0x77] and got[0]["check_ok"]
              and not dec.violations)
        return ([] if ok else [f"dcc {got} {dec.violations[:2]}"]) + board.errors()
    return Board(dec, host, pullups=0), host, check


def case_wiegand():
    """v1.6: one Wiegand-26 card (facility 0x12, card 0x3456) on D0/D1, at 1 MHz."""
    from escmodels import WiegandReceiver
    rx = WiegandReceiver(0, 1, tick_ns=1000)
    v = 0x12 << 16 | 0x3456
    word = (bin(v >> 12).count("1") & 1) << 25 | v << 1 | (1 - (bin(v & 0xFFF).count("1") & 1))
    host = HostScript([(100, 0, word)], drain=[0], poll=500)

    def check(board, h):
        rx.finish()
        got = [WiegandReceiver.card26(b) for b in rx.frames]
        ok = got == [(0x12, 0x3456)] and not rx.violations
        return ([] if ok else [f"wiegand {got} {rx.violations[:2]}"]) + board.errors()
    return Board(rx, host), host, check


def case_lin():
    """v1.6: one LIN frame (identifier 0x2C, two bytes, enhanced checksum) at 19200 baud,
    at 1 MHz, against the responder-side model."""
    from escmodels import LinReceiver
    rx = LinReceiver(0, tick_ns=1000)
    host = HostScript([(100, 0, 0x2C | 2 << 8), (104, 0, 0x3412), (2000, 0, 0)],
                      drain=[0], poll=500)

    def check(board, h):
        rx.finish()
        got = [(f["id"], f["data"]) for f in rx.frames]
        ok = got == [(0x2C, [0x12, 0x34])] and not rx.violations and h.received[0] == [1]
        return ([] if ok else [f"lin {got} {rx.violations[:2]} {h.received}"]) + board.errors()
    return Board(rx, host), host, check


def case_lin_resp():
    """The LIN responder at 4 MHz (208-tick bits; escert certifies it from 1.335 MHz): a
    commander's headers for a published ID (answered) and an unpublished one."""
    khz = 4000
    from escmodels import LinCommander, LinReceiver, lin_pid
    words = [1 << 30 | 0x10 << 0 | 2 << 8, 2 << 30 | 0 << 8 | 0x12, 2 << 30 | 1 << 8 | 0x34, 3 << 30]
    host_pushes = [(200 + k * khz * 5 // 4, 0, w) for k, w in enumerate(words)]
    start = 200 + 6 * khz * 5 // 4
    cmd = LinCommander(0, 1e6 / khz, [lin_pid(0x10), lin_pid(0x11)], start=start, slot_bits=90)
    rx = LinReceiver(0, tick_ns=1e6 / khz, response_tol=0.015,    # a responder: FTOL_RES_SLAVE
                     unanswered=[0x11])

    def check(board, h):
        rx.finish()
        got = [(f["id"], f["data"]) for f in rx.frames]
        ok = (got == [(0x10, [0x12, 0x34])] and rx.headers == [0x11]
              and h.received[0] == [lin_pid(0x10) | 0x100, lin_pid(0x11)])
        return ([] if ok else [f"lin_resp {got} {rx.violations[:2]} {h.received}"]) + board.errors()
    host = HostScript(host_pushes, drain=[0], poll=500)
    return Board(cmd, rx, host), host, check


def case_em4100():
    """The EM4100 tag at 4 MHz: one whole repetition of ID 0x0123456789 read back."""
    from escmodels.em4100 import Em4100Reader, words
    rd = Em4100Reader(0, 4000 * 32 / 125)
    w0, w1 = words(0x0123456789)
    host = HostScript([(100, 0, w0), (110, 0, w1)], drain=[0], poll=500)

    def check(board, h):
        ids = rd.ids()
        return ([] if ids and set(ids) == {0x0123456789} and not rd.bad_runs
                else [f"em4100 {ids} {rd.bad_runs[:2]}"]) + board.errors()
    return Board(rd, host), host, check


def case_wiegand_rx():
    """The Wiegand panel receiver at 4 MHz: one 26-bit frame at 200 us intervals."""
    khz = 4000
    from escmodels import WiegandSender
    bits = [0, 0, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 0, 1, 1, 1, 1]
    want = [26, 0, int("".join(map(str, bits)), 2)]
    snd = WiegandSender(0, 1, 1e6 / khz, [bits], interval_us=200, start=200)

    def check(board, h):
        return ([] if h.received[0] == want else [f"wiegand_rx {h.received[0]}"]) + board.errors()
    host = HostScript([], drain=[0], poll=500)
    return Board(snd, host), host, check


def case_usbpd():
    """USB PD at 25 MHz: a Source_Capabilities message and GoodCRC exercise both
    trailing-edge polarities on the CC output."""
    from escmodels.usbpd import UsbPdBoard, UsbPdSink
    sink = UsbPdSink(0, 40.0)
    hdr, pdo = 0x11A1, 100 << 10 | 300
    ack = 0x07A1
    host = HostScript([(100, 0, hdr), (150, 0, pdo), (250, 0, ack)], drain=[0], poll=500)

    def check(board, h):
        sink.finish()
        got = [(x["header"], x["data"], x["crc_ok"], x["eop"]) for x in sink.messages]
        expected = [(hdr, [pdo], True, True), (ack, [], True, True)]
        ok = got == expected and not sink.violations and h.received[0] == [1, 1]
        return ([] if ok else [f"usbpd {got} {sink.violations[:2]} {h.received}"]) + board.errors()
    return UsbPdBoard(sink, host), host, check


def case_dcf77():
    """DCF77 at a 10 kHz clock: one whole minute (23:59, 31 Dec '99), the parity bits and
    bits 0 and 20 set by the chip, and the minute marker that ends it."""
    from escmodels.dcf77 import Dcf77Receiver, encode
    bits = encode(minute=59, hour=23, day=31, weekday=7, month=12, year=99)
    bits[0], bits[20], bits[28], bits[35], bits[58] = 1, 0, bits[28] ^ 1, bits[35] ^ 1, bits[58] ^ 1
    v = sum(b << k for k, b in enumerate(bits))
    rx = Dcf77Receiver(0, 1e5)
    host = HostScript([(50, 0, v & 0xFFFFFFFF), (60, 0, v >> 32)], drain=[0], poll=5000)

    def check(board, h):
        rx.finish()
        want = [dict(minute=59, hour=23, day=31, weekday=7, month=12, year=99, cest=False)]
        return ([] if rx.minutes[:1] == want and not rx.violations
                else [f"dcf77 {rx.minutes} {rx.violations[:2]}"]) + board.errors()
    return Board(rx, host), host, check


def case_sd_spi():
    """SD initialization with CRC enabled, and a block read after maximum R1 latency."""
    from escmodels.sdcard import OCR_READY, SdCardSpi
    sd = SdCardSpi(4, 5, 6, 7, ncr=8, tick_ns=40.0)

    def check(board, h):
        r = h.received[0]
        ok = r[:3] == [4 << 16, OCR_READY, 0] and sd.crc_on and not sd.violations
        return ([] if ok else [f"sd_spi {[hex(x) for x in r]} {sd.violations[:2]}"]) + board.errors()
    host = HostScript([(1000, 0, 0x1234)], drain=[0], poll=2500)
    return Board(sd, host), host, check


def case_onewire_dev():
    """The 1-Wire device at 25 MHz: reset and presence, Read ROM, Search ROM (AN187)."""
    khz = 25000
    from escmodels import OneWireMaster, crc8_maxim
    rom = bytes([0x28, 1, 2, 3, 4, 5, 6])
    rom += bytes([crc8_maxim(rom)])

    def prog(mm):
        yield from mm.reset()
        yield from mm.write(0x33)
        mm.results.append((yield from mm.read_n(8)))
        mm.results.append((yield from mm.search()))
    mst = OneWireMaster(0, 1e6 / khz, prog)

    def check(board, h):
        ok = mst.done and mst.results == [rom, [int.from_bytes(rom, "little")]]
        return ([] if ok else [f"onewire_dev {mst.done} {mst.results}"]) + board.errors()
    host = HostScript([], drain=[0], poll=5000)
    return Board(mst, host), host, check


def case_avr_isp():
    """The AVR programmer at 25 MHz, SCK 125 kHz, against an ATmega328P in serial
    programming mode: 20 ms after RESET, Programming Enable with its echo, the signature,
    then a raw Read Fuse Low."""
    from escmodels.avr import AvrIspTarget
    avr = AvrIspTarget(4, 5, 6, 7, 40.0)

    def check(board, h):
        r = h.received[0]
        ok = r[:2] == [0, 0x1E950F] and len(r) == 3 and r[2] & 0xFF == 0x62
        ok = ok and avr.enables == 1 and not avr.violations
        return ([] if ok else [f"avr_isp {[hex(x) for x in r]} {avr.violations[:2]}"]) + board.errors()
    host = HostScript([(100, 0, 1 << 28), (575_000, 0, 2 << 28), (575_010, 0, 0x50000000)],
                      drain=[0], poll=2500)
    return Board(avr, host), host, check


def case_qi_rx():
    """The Qi receiver at 2 MHz: the Power Signal at 1 ms, SIG at tWake, ID, CFG and the
    first CE, every bit, parity, checksum and spacing checked by the transmitter model."""
    from escmodels.qi import QiTransmitter
    qtx = QiTransmitter(0, 1, 500.0, power=((1000, None),))

    def check(board, h):
        qtx.finish()
        got = [(p["name"], p["message"]) for p in qtx.packets]
        ok = (got == [("SIG", [0x80]), ("ID", [0x12, 0, 0, 0, 0, 0, 1]), ("CFG", [10, 0, 0, 0x12, 0]),
                      ("CE", [0xFB])] and not qtx.violations and h.received[0] == [1])
        return ([] if ok else [f"qi_rx {got} {qtx.violations[:2]} {h.received}"]) + board.errors()
    host = HostScript([(100, 0, 2 << 28 | 0xFB)], drain=[0], poll=2000)
    return Board(qtx, host, pullups=0), host, check


def case_spi_flash():
    """The flash programmer at 25 MHz, SCK 500 kHz, against a W25Q80DV model: the JEDEC ID,
    Sector Erase and Page Program with BUSY polled (tSE and tPP shortened), Read Data back."""
    from escmodels.spiflash import SpiFlashW25
    fl = SpiFlashW25(4, 5, 6, 7, 40.0, t_pp_ms=0.3, t_se_ms=1.0)
    fl.mem.update({a: 0x5A for a in range(0x1000, 0x1010)})

    def check(board, h):
        r = h.received[0]
        ok = r == [0xEF4014, 0, 0, 0x01020304, 0xFFFFFFFF] and not fl.violations
        return ([] if ok else [f"spi_flash {[hex(x) for x in r]} {fl.violations[:2]}"]) + board.errors()
    host = HostScript([(100, 0, 1 << 28), (2000, 0, 4 << 28 | 0x001000),
                       (40_000, 0, 3 << 28 | 0x001000), (40_010, 0, 1), (42_000, 0, 0x01020304),
                       (70_000, 0, 2 << 28 | 0x001000), (70_010, 0, 2)], drain=[0], poll=2500)
    return Board(fl, host), host, check


def case_max7219():
    """The MAX7219 driver at 25 MHz, CLK 500 kHz: set up a code B display, then a number
    divided into decimal digits on the chip, leading zeros blank."""
    from escmodels.max7219 import Max7219Chain
    ch = Max7219Chain(4, 5, 7, 40.0)

    def check(board, h):
        ok = ch.text() == "  904561" and not ch.violations
        return ([] if ok else [f"max7219 {ch.text()!r} {ch.violations[:2]}"]) + board.errors()
    host = HostScript([(100, 0, 1 << 28 | 1 << 11 | 7 << 8 | 8), (25_000, 0, 3 << 28 | 904561)],
                      drain=[0], poll=2500)
    return Board(ch, host), host, check


def case_stepper():
    """Stepper motion at 25 MHz: 20 steps at 500,000 steps/s^2 (AVR446 ramp computed on the
    chip, then played), STEP and DIR at A4988 timing, the stop ramp mirroring the start and
    every interval of the start within 3% of constant acceleration (c0 1,352 us is AVR446's
    for 500,000 steps/s^2) and equal to AVR446's recurrence."""
    from escmodels.stepper import StepDirDriver, avr446_errors, ramp_errors
    drv = StepDirDriver(0, 1, 40.0)

    def check(board, h):
        t = [s[0] for s in drv.steps]
        iv = [b - a for a, b in zip(t, t[1:])]
        ok = (drv.position == 20 and not drv.violations and h.received[0] == [20]
              and all(abs(iv[i] - iv[-1 - i]) < 0.01 for i in range(9)))
        return (([] if ok else [f"stepper {drv.position} {drv.violations[:2]} {h.received}"])
                + ramp_errors(iv, 500_000)[:3] + avr446_errors(iv, 1352, 100)[:3] + board.errors())
    host = HostScript([(100, 0, 1 << 28 | 1352), (200, 0, 2 << 28 | 100), (300, 0, 3 << 28 | 1 << 24 | 20)],
                      drain=[0], poll=2500)
    return Board(drv, host, pullups=0), host, check


def case_nrf24_tx():
    """The nRF24L01+ driver at 25 MHz: set up (Tpd2stby kept), then a packet lost once and
    retransmitted ARD later, acknowledged: TX_DS read and cleared."""
    from escmodels.nrf24 import Nrf24Ptx
    radio = Nrf24Ptx(4, 5, 6, 7, 3, 2, 40.0, acks=[False, True])

    def check(board, h):
        ok = (h.received[0] == [0x0E, 0x20] and [s["payload"] for s in radio.sent] == [b"cosim!!"] * 2
              and not radio.violations)
        return ([] if ok else [f"nrf24_tx {h.received} {radio.violations[:2]}"]) + board.errors()
    # (the mailbox holds two words: the second payload word goes after the set-up's 1.5 ms)
    host = HostScript([(100, 0, 1 << 28 | 0x06 << 16 | 0x13 << 8 | 2), (110, 0, 3 << 28 | 7),
                       (2000, 0, int.from_bytes(b"cosi", "big")), (60_000, 0, int.from_bytes(b"m!! ", "big"))],
                      drain=[0], poll=2500)
    return Board(radio, host), host, check


def case_morse():
    """The Morse keyer at 25 MHz: SOS with 1 ms dots, against a listener written from ITU-R
    M.1677-1 (every signal and gap to 1% of its length)."""
    from escmodels.morse import MorseListener
    ear = MorseListener(0, 40.0, 1)

    def check(board, h):
        ok = ear.text() == "SOS" and not ear.violations
        return ([] if ok else [f"morse {ear.text()!r} {ear.violations[:2]}"]) + board.errors()
    host = HostScript([(100, 0, 1 << 28 | 1), (110, 0, 2 << 28 | ord("S") << 16 | ord("O") << 8 | ord("S"))],
                      drain=[0], poll=2500)
    return Board(ear, host, pullups=0), host, check


def case_ws2812_lu():
    """v1.6: three LEDs from one line unit SEND, at 20 MHz, its floor (cells of 6.32 ticks)."""
    from escmodels import Ws2812Decoder
    dec = Ws2812Decoder(0, tick_ns=1e6 / 20000, reset_us=280)
    grb = [0x00FF00, 0x123456, 0xABCDEF]
    data = b"".join(c.to_bytes(3, "big") for c in grb) + b"\0\0\0"
    words = [int.from_bytes(data[i:i + 4], "big") for i in range(0, 9, 4)]
    host = HostScript([(100 + 200 * i, 0, w) for i, w in enumerate([3] + words)], drain=[0], poll=500)

    def check(board, h):
        dec.finish()
        ok = dec.frames == [grb] and not dec.violations and h.received[0] == [1]
        return ([] if ok else [f"ws2812_lu {dec.frames} {dec.violations[:2]} {h.received}"]) + board.errors()
    return Board(dec, host, pullups=0), host, check


class _Pins(Device):
    """Records the bank A levels every tick (an undriven pin reads low: pulled down)."""

    def __init__(self):
        self.lv = []

    def step(self, t, bus):
        self.lv.append(bus)
        return 0, 0

    def errors(self):
        return []


def case_servo():
    """v1.6: eight servo channels at 1.5 MHz; channel 3 set to 2000 us from the host takes
    effect in the second frame. Every pulse width is checked to the tick."""
    pins = _Pins()
    host = HostScript([(100, 0, 3 << 16 | (2000 - 500))])
    khz = 1500

    def check(board, h):
        lv, errs = pins.lv, []
        for ch in range(8):
            ups = [t for t in range(1, len(lv)) if (lv[t] >> ch) & 1 and not (lv[t - 1] >> ch) & 1]
            widths = []
            for u in ups:
                d = next((t for t in range(u, len(lv)) if not (lv[t] >> ch) & 1), None)
                if d is not None:
                    widths.append(d - u)
            want = [1500 * khz // 1000, (2000 if ch == 3 else 1500) * khz // 1000]
            if [abs(w - x) <= 2 for w, x in zip(widths, want)] != [True, True]:
                errs.append(f"servo ch{ch} widths {widths} want {want}")
        return errs + board.errors()
    return Board(pins, host, pullups=0), host, check


STREAM_WORDS = [0x0123ABCD, 0xFEDC5432, 0x80FF0177]


def case_i2c_stream():
    """The I2C bulk writer's stream mode at 25 MHz: a 12-column window on page 2, then a stream
    of three words the host sends while the chip runs, one every 3,000 ticks (the bus takes a
    word in about 2,250, so the mailbox never fills and SCL waits for each): exactly those 12
    bytes land, and they come from the mailbox (the tape holds nothing of them)."""
    from escmodels.ssd1306 import Ssd1306
    oled = Ssd1306(2, 3, 0x3C)

    def cmd(*b):
        return len(b) << 24 | sum(x << (16 - 8 * i) for i, x in enumerate(b))
    words = STREAM_WORDS
    pushes = [(100, 0, cmd(0x00, 0x20, 0x00)), (3100, 0, cmd(0x00, 0x21, 40)), (6100, 0, cmd(0x00, 51)),
              (9100, 0, cmd(0x00, 0x22, 2)), (12100, 0, cmd(0x00, 2)), (15100, 0, 3 << 30 | 0x40 << 16 | 3)]
    pushes += [(18100 + 3000 * i, 0, w) for i, w in enumerate(words)]
    host = HostScript(pushes, drain=[0], poll=1000)

    def check(board, h):
        ram = oled.state()[0]
        want = [(w >> s) & 0xFF for w in words for s in (24, 16, 8, 0)]
        ok = (h.received[0] == [3, 3, 2, 3, 2, 13] and ram[2][40:52] == want
              and sum(1 for p in ram for b in p if b) == sum(1 for b in want if b))
        return ([] if ok else [f"i2c_stream {h.received[0]} {ram[2][40:52]}"]) + board.errors()
    return Board(oled, host), host, check


def case_i2c_burst():
    """The I2C bulk writer at 25 MHz against the SSD1306 model (UM10204 Fast-mode checks):
    a 12-column window on page 2 set up by command words, then tape words 10 to 12 in one
    burst; exactly those 12 bytes land, and the host gets every ACK count."""
    from escmodels.ssd1306 import Ssd1306
    oled = Ssd1306(2, 3, 0x3C)

    def cmd(*b):
        return len(b) << 24 | sum(x << (16 - 8 * i) for i, x in enumerate(b))
    pushes = [(100, 0, cmd(0x00, 0x20, 0x00)), (3100, 0, cmd(0x00, 0x21, 40)), (6100, 0, cmd(0x00, 51)),
              (9100, 0, cmd(0x00, 0x22, 2)), (12100, 0, cmd(0x00, 2)), (15100, 0, 1 << 31 | 0x40 << 16 | 12 << 8 | 10)]
    host = HostScript(pushes, drain=[0], poll=1000)

    def check(board, h):
        ram = oled.state()[0]
        want = [(burst_word(a) >> s) & 0xFF for a in range(10, 13) for s in (24, 16, 8, 0)]
        ok = (h.received[0] == [3, 3, 2, 3, 2, 13] and ram[2][40:52] == want
              and sum(1 for p in ram for b in p if b) == sum(1 for b in want if b))
        return ([] if ok else [f"i2c_burst {h.received[0]} {ram[2][40:52]}"]) + board.errors()
    return Board(oled, host), host, check


def burst_word(a):
    """Tape word a of the burst case: every byte different from its neighbours."""
    return ((a * 0x9E3779B1) ^ (a << 7)) & 0xFFFFFFFF


def burst_tape(image):
    for a in range(256):
        image.tape[a] = burst_word(a)


# OLED Pong: four programs, one program page each (firmware/oled_pong.asm's header), with the
# step and screen times of sw/tests/test_oled_pong.py so a run is short.
OLED = {0: "oled_disp.asm", 1: "oled_pong.asm", 2: "oled_text.asm", 3: "oled_menu.asm"}
OLED_GAME = {p: OLED[p] for p in (0, 1, 2)}
OLED_FAST = {"TICK_US": 3000, "COUNT": 2, "SHOW": 4}
OLED_PRESS = 0b00010                    # bank B: the left player's up button, held


def _oled_models():
    """The picture model and the game model (sw/tests): written from the firmware headers'
    rules, never from the firmware."""
    import sys
    tests = str(Path(__file__).resolve().parents[2] / "sw" / "tests")
    if tests not in sys.path:
        sys.path.insert(0, tests)
    import oled_pong_model
    from pong_model import Pong
    return oled_pong_model, Pong


def _oled_symbols():
    from escasm import assemble
    fw = Path(__file__).resolve().parents[2] / "firmware"
    sym = {}
    for f in OLED.values():
        sym.update(assemble((fw / f).read_text(), base_dir=fw, name=f).symbols)
    return sym


def _oled_start():
    """A game in progress: the ball heading right, the right side about to miss."""
    _, Pong = _oled_models()
    g = Pong()
    g.bx, g.by, g.dx, g.dy, g.p, g.s, g.frame = 61, 40, 1, 2, [40, 2], [3, 5], 1
    return g


def _oled_display(picture=None):
    """An SSD1306 set up as the menu leaves it (vertical addressing), holding `picture`."""
    from escmodels.ssd1306 import Ssd1306
    oled = Ssd1306(2, 3, 0x3C)
    a = ("addr", 0x3C << 1, True)
    oled.transactions.append(["S", a] + [("w", b) for b in (0x00, 0x20, 0x01, 0x21, 0, 127, 0x22, 0, 7)] + ["P"])
    if picture is not None:
        data = [picture.ram[p][x] for x in range(128) for p in range(8)]
        oled.transactions.append(["S", a, ("w", 0x40)] + [("w", b) for b in data] + ["P"])
    return oled


def oled_game_tape(image):
    S, g = _oled_symbols(), _oled_start()
    image.tape[S["PHASE"]] = 1
    image.tape[S["S_SL"]], image.tape[S["S_SR"]] = 0xFF00 | g.s[0], 0xFF00 | g.s[1]
    t = [0] * 256
    g.load(t)
    for a in g.tape():
        image.tape[a] = t[a]


def case_oled_pong():
    """OLED Pong from reset, all four contexts on their own pages: the display engine sets up
    the panel and clears it, the menu draws the title through the text layer, and the game
    waits for its turn. Every byte on the display is the title's, and Fast-mode timing holds
    on every byte (the title takes about 2 M ticks in all; this run covers its first part)."""
    om, _ = _oled_models()
    title = om.title().ram
    oled = _oled_display()
    oled.transactions.clear()                         # from reset: the firmware sets it up
    host = HostScript([], drain=[0], poll=5000)

    def check(board, h):
        ram = oled.state()[0]
        drawn = sum(1 for p in range(8) for x in range(128) if title[p][x] and ram[p][x] == title[p][x])
        wrong = sum(1 for p in range(8) for x in range(128) if ram[p][x] != title[p][x] and ram[p][x])
        ok = drawn >= 40 and wrong == 0
        return ([] if ok else [f"oled_pong title bytes {drawn}, wrong {wrong}"]) + board.errors()
    return Board(oled, host), host, check, lambda t, ob: 0


def case_oled_game():
    """OLED Pong in play (engine, game and text): from a set position, the left paddle's up
    button held, the right paddle the chip's; after six steps or more the whole display RAM
    equals the court the game model draws for the same step."""
    om, _ = _oled_models()
    start = _oled_start()
    oled = _oled_display(om.court(start))
    host = HostScript([], drain=[0], poll=5000)

    def check(board, h):
        import copy
        ram = oled.state()[0]
        model, steps = copy.deepcopy(start), None
        for _ in range(20):
            model.step(OLED_PRESS)
            if model.frame >= start.frame + 5 and om.court(model).ram == ram:
                steps = model.frame - start.frame
        return ([] if steps else ["oled_game: the display is no court the model draws"]) + board.errors()
    return Board(oled, host), host, check, lambda t, ob: OLED_PRESS


def case_mil1553_rt():
    """Held-out round: MIL-STD-1553B remote terminal (address 5) at 50 MHz against the bus
    model (a BC, the bus and the RT's transceiver), which checks every crossing the RT
    sends to 25 ns and its 4 to 12 us response. The host loads two transmit words; a
    receive command with two data words, a transmit command, a parity error in a data
    word, then transmit status word (message error set). Commands at the minimum gap
    follow a broadcast and an incomplete receive."""
    from escmodels import Bc1553

    def cmd(rt, tr, sa, wc):
        return rt << 11 | tr << 10 | sa << 5 | (wc & 31)
    msgs = [{"at_us": 160, "words": [("cmd", cmd(5, 0, 3, 2)), ("data", 0x1234), ("data", 0xBEEF)]},
            {"at_us": 280, "words": [("cmd", cmd(5, 1, 3, 2))]},
            {"at_us": 380, "words": [("cmd", cmd(5, 0, 3, 2)), ("data", 1), ("data", 2)],
             "faults": {"parity": 2}},
            {"at_us": 480, "words": [("cmd", cmd(5, 1, 0, 2))]},
            {"at_us": 560, "words": [("cmd", cmd(31, 0, 7, 1)), ("data", 0xCAFE)]},
            {"at_us": 602, "words": [("cmd", cmd(5, 1, 0, 2))]},
            {"at_us": 675, "words": [("cmd", cmd(5, 0, 3, 1))]},
            {"at_us": 697, "words": [("cmd", cmd(5, 1, 0, 2))]}]
    bc = Bc1553(tick_ns=20.0, messages=msgs, check_bc_gap=True, rt_address=5)
    host = HostScript([(200, 1, 0x0100A55A), (3200, 1, 0x01010FF0)], drain=[1], poll=1400)

    def check(board, h):
        bc.finish()
        st = [None if r is None else (r["status"], r["data"], r["status_ok"]) for r in bc.responses]
        want = [(0x2800, [], True), (0x2800, [0xA55A, 0x0FF0], True), None,
                (0x2C00, [], True), None, (0x2810, [], True), None, (0x2C00, [], True)]
        got_host = h.received[1]
        want_host = [2 << 16 | cmd(5, 0, 3, 2), 0x1234, 0xBEEF, 1 << 16 | cmd(31, 0, 7, 1), 0xCAFE]
        return (([] if st == want else [f"mil1553 responses {st}"])
                + ([] if got_host == want_host else [f"mil1553 host {[hex(w) for w in got_host]}"])
                + bc.errors() + board.errors())
    return Board(bc, host), host, check


def case_spdif_tx():
    """Held-out round: S/PDIF / AES3 transmitter at CELL 8 (49.152 MHz for 48 kHz) against
    the receiver model, which checks biphase mark, the preambles, parity and every
    transition on the ideal clock. The host pushes one stereo word a frame; the frames
    before the first carry validity 1."""
    from escmodels import SpdifRx
    words = [((i * 977 - 30000) & 0xFFFF) << 16 | (0x8000 ^ (i * 4099)) & 0xFFFF for i in range(30)]
    rx = SpdifRx(0, tick_ns=1e9 / (128 * 48000 * 8), fs_hz=48000)
    host = HostScript([(2200 + 1024 * i, 0, w) for i, w in enumerate(words)], poll=1400)

    def check(board, h):
        rx.finish()
        got = [(f["a"], f["b"]) for f in rx.frames if f["v"] == (0, 0)]
        want = [((w >> 16) << 8, (w & 0xFFFF) << 8) for w in words]
        ok = len(got) >= 25 and got[0] in want and got == want[want.index(got[0]):][:len(got)]
        return (([] if ok and rx.locks == 1 else [f"spdif {len(got)} frames, locks {rx.locks}"])
                + rx.errors() + board.errors())
    return Board(rx, host), host, check


def case_microwire_93c46():
    """Held-out round: Microwire controller (25 MHz, 500 kHz CLK) and a 93LC46B (x16)
    model with a 40 us programming cycle: EWEN, two WRITEs (each polled until ready), two
    READs, ERASE, a READ of the erased word."""
    from escmodels import Eeprom93

    def c(op, addr=0, data=0):
        return op << 28 | addr << 16 | data
    cmds = [c(6), c(2, 5, 0x1234), c(2, 63, 0xBEEF), c(1, 5), c(1, 63), c(3, 5), c(1, 5)]
    ee = Eeprom93(tick_ns=40.0, org16=True, grade="LC", twc_us=40)
    host = HostScript([(100 + i * 4000, 0, w) for i, w in enumerate(cmds)], drain=[0], poll=1250)

    def check(board, h):
        ee.finish()
        want = [1, 1, 1, 0x1234, 0xBEEF, 1, 0xFFFF]
        return (([] if h.received[0] == want else [f"microwire {[hex(x) for x in h.received[0]]}"])
                + ee.errors() + board.errors())
    return Board(ee, host), host, check


def case_dht22():
    """Held-out round: DHT22 host at 4 MHz (MIN_MS 6 between reads) and the AM2302 sensor
    model at its slowest timings: two reads, the second below zero."""
    from escmodels import Dht22
    sensor = Dht22(0, tick_ns=250.0, humidity=[65.8, 50.0], temperature=[26.9, -10.1],
                   timing="max", startup_s=0.005, min_interval_s=0.005)
    host = HostScript([(100, 0, 1), (200, 0, 1)], drain=[0], poll=400)

    def check(board, h):
        sensor.finish()
        want = [0x0292010D, 500 << 16 | 0x8065]
        return (([] if h.received[0] == want else [f"dht22 {[hex(x) for x in h.received[0]]}"])
                + sensor.errors() + board.errors())
    return Board(sensor, host), host, check


def case_biss_c():
    """Held-out round: BiSS C master (25 MHz, MA 250 kHz, 26-bit data channel) and one
    slave model with a line delay of 1.3 us and a 10 us processing time: two frames, the
    second with a wrong CRC."""
    from escmodels import BissSlave
    slave = BissSlave(0, 1, tick_ns=40.0, dlen=26, data=[0x2ABCDE7, 0x0000155],
                      line_delay_ns=1300.0, busy_ns=10_000.0, faults={"crc": 2})
    host = HostScript([(2500, 0, 1), (14000, 0, 1)], drain=[0], poll=250)

    def check(board, h):
        slave.finish()
        r = h.received[0]
        # frame 1: CRC good, line delay 1 clock, its data; frame 2: the CRC wrong
        frames = [f["init"] for f in slave.frames]
        errors = slave.errors() + board.errors()
        if frames != [True, False, False] or r != [0x101, 0x2ABCDE7, 0x100, 0x0000155]:
            errors.insert(0, f"biss INIT flags {frames}, reply {[hex(x) for x in r]}")
        return errors
    return Board(slave, host), host, check


def case_ps2_host():
    """Held-out round: PS/2 host at 4 MHz and the keyboard model at random timing: two scan
    codes from the keyboard, then the host's Echo (EE) and the keyboard's answer."""
    from escmodels import Ps2Keyboard
    kbd = Ps2Keyboard(0, 1, tick_ns=250.0, send=[(100, 0x1C), (100, 0xF0)], timing="random",
                      seed=7, reply_us=200.0)
    host = HostScript([(12_000, 0, 0xEE)], drain=[0], poll=80)

    def check(board, h):
        kbd.finish()
        want = [0x1C, 0xF0, 0x80000000, 0xEE]
        return (([] if h.received[0] == want else [f"ps2 {[hex(x) for x in h.received[0]]}"])
                + kbd.errors() + board.errors())
    return Board(kbd, host), host, check


def case_snes_pad():
    """Held-out round: SNES controller reader (25 MHz, latch and half clock 1 us: FW_EQU) and
    the pad model at the 5 V maximum delays: two reads, B + Start, then L + R + A."""
    from escmodels import SnesPad
    pad = SnesPad(0, 1, 2, tick_ns=40.0, buttons=[0x9000, 0x0030 | 0x0080], timing="max")
    host = HostScript([(200, 0, 1), (2200, 0, 1)], drain=[0], poll=50)

    def check(board, h):
        pad.finish()
        want = [0x10000 | 0x9000, 0x10000 | 0x00B0]
        return (([] if h.received[0] == want else [f"snes {[hex(x) for x in h.received[0]]}"])
                + pad.errors() + board.errors())
    return Board(pad, host), host, check


def case_mbus_slave():
    """Held-out round: M-Bus slave at 4 MHz, 9600 baud, address 5 (FW_EQU), and the master
    model: SND_NKE (E5h), then REQ_UD2 answered with the default CI 72h response."""
    from escmodels import MbusMaster
    from escmodels.mbus import short_frame
    master = MbusMaster(0, 1, tick_ns=250.0, baud=9600, slave_address=5, start_ms=1.0,
                        telegrams=[short_frame(0x40, 5), short_frame(0x7B, 5)])
    host = HostScript([], drain=[0], poll=100)

    def check(board, h):
        master.finish()
        want = [0x01054000, 0x02057B00]
        replies = [x["reply"][:1] for x in master.exchanges]
        ok = h.received[0] == want and replies == [b"\xe5", b"\x68"]
        return (([] if ok else [f"mbus {[hex(x) for x in h.received[0]]} {replies}"])
                + master.errors() + board.errors())
    return Board(master, host), host, check


# the emulated puzzle chip (docs/26-PUZZLE-CHIP.md): the valid board, at the rated clock
_pz_factory, _pz_ticks = puzzle_chip_case(PUZZLE_SOLUTION, 17)
FIRMWARE_CASES = {
    # chips translated from their Verilog (test/chips); run_parallel.py reads the names from here
    "chip_hc595": translated_chip_case("hc595", 300),
    "chip_rc5": translated_chip_case("rc5", 200),
    "chip_spi_pwm": translated_chip_case("spi_pwm", 150),
    "chip_i2c_regs": translated_chip_case("i2c_regs", 330),
    "uart_rx": ("uart_rx.asm", 13500, case_uart_rx),
    "i2c_ctrl": ("i2c_ctrl.asm", 9000, case_i2c),
    "spi_mode3": ("spi_ctrl.asm", 2500, case_spi3),
    "ws2812": ("ws2812.asm", 13500, case_ws2812),   # the frame and its 300 us latch
    "onewire": ("onewire.asm", 60000, case_onewire),
    "combo_uart_i2c": ("combo_uart_i2c.asm", 13000, case_combo),
    "i2c_eeprom": ("i2c_eeprom.asm", 110000, case_eeprom),
    "can_tx": ("can_tx.asm", 80000, case_can),
    "ps2_device": ("ps2_device.asm", 55000, case_ps2),
    "jtag_idcode": ("jtag_idcode.asm", 9000, case_jtag),
    "swd_idcode": ("swd_idcode.asm", 17000, case_swd),
    "nec_ir": ("../test/cosim/nec_ir_cosim.asm", 304000, case_nec_ir),
    "spi_target": ("spi_target.asm", 11000, spi_target_case(0)),
    "spi_target_mode3": ("spi_target.asm", 11000, spi_target_case(3)),
    "combo_two_banks": ("combo_two_banks.asm", 30000, case_two_banks),
    # v1.3 protocols as data (escgen) and the demo board display
    "uart_tx_gen": ("uart_tx_gen.asm", 9000, serial_case(115200, b"Esc")),
    "midi_tx": ("midi_tx.asm", 30000, serial_case(31250, bytes((0x90, 0x3C, 0x7F)))),
    "ws2812_gen": ("ws2812_gen.asm", 9800, case_ws2812_gen),   # ends inside the latch, past RES
    "gen_slow": ("../test/cosim/gen_cosim.asm", 130000, case_gen_slow),
    "nec_tx_gen": ("nec_tx_gen.asm", 300000, case_nec_gen),
    # v1.4 line unit
    "usb_hid": ("usb_hid.asm", 70000, case_usb_hid),
    "can_rx": ("can_rx.asm", 36000, case_can_rx),
    # motor, sensor, consumer and lighting buses (firmware only)
    "dshot": ("dshot_tx.asm", 12500, case_dshot),
    "sent": ("sent_tx.asm", 36000, case_sent),
    "pwm_audio": ("pwm_audio.asm", 120_000, case_pwm_audio),
    "cec": ("cec.asm", 46000, case_cec),
    "dali": ("dali.asm", 33000, case_dali),
    # v1.6: the line unit's extended configuration
    "can_tx_lu": ("can_tx_lu.asm", 8000, case_can_tx_lu),
    "spi_tx": ("spi_tx.asm", 3000, case_spi_tx),
    "eth_tx": ("eth_tx.asm", 4500, case_eth_tx),
    "freq_meter": ("freq_meter.asm", 8000, case_freq_meter),
    "udp_tx": ("udp_tx.asm", 4500, case_udp_tx),
    "eth_rx": ("eth_rx.asm", 34000, case_eth_rx),          # v3: the both-edge receiver
    "i2c_timing": ("i2c_timing.asm", 30000, case_i2c_timing),   # v3: the timing monitor
    "spi_sniff": ("spi_sniff.asm", 20000, case_spi_sniff),      # v3: external-clock receive
    "spi_sniff_long": ("spi_sniff.asm", 32000, lambda: case_spi_sniff(quiet=4000)),  # el's cap
    "quadrature": ("quadrature.asm", 7000, case_quadrature),
    "modbus": ("modbus_rtu.asm", 150000, case_modbus),
    "sbus": ("sbus_rx.asm", 65000, case_sbus),
    "sirc_tx": ("sirc_tx.asm", 60000, _ir_case("SircReceiver", 2000, 0x15 | 0x01 << 7,
                                                lambda f: f["address"] << 7 | f["command"])),
    "rc5_tx": ("rc5_tx.asm", 60000, _ir_case("Rc5Receiver", 2000, 0b11 << 12 | 0x05 << 6 | 0x0C,
                                              lambda f: f["start"] << 12 | f["toggle"] << 11
                                              | f["address"] << 6 | f["command"])),
    # RC-6 at 8 MHz (escert proves rc6_tx at every clock from 1,242 kHz up)
    "rc6_tx": ("rc6_tx.asm", 215000, _ir_case("Rc6Receiver", 8000, 0b1000 | 1 << 4 | 0xA5 << 13 | 0x0C << 5,
                                               lambda f: 0b1000 | f["mode"] | f["toggle"] << 4
                                               | f["address"] << 13 | f["command"] << 5)),
    "jvc_tx": ("jvc_tx.asm", 85000, _ir_case("JvcReceiver", 2000, 0x59 | 0x35 << 8,
                                              lambda f: f["address"] | f["command"] << 8)),
    "samsung_tx": ("samsung_tx.asm", 140000, _ir_case("SamsungReceiver", 2000, SAMSUNG_CODE,
                                                      lambda f: f["raw"] if f["complement_ok"] else None)),
    # the host word is the frame's bits 20 to 47, behind Panasonic's vendor code and parity
    "panasonic_tx": ("panasonic_tx.asm", 200000, _ir_case("KaseikyoReceiver", 2000, PANASONIC_CODE,
                                                          lambda f: f["raw"] >> 20 if f["vendor"] == 0x2002
                                                          and f["vendor_parity_ok"] and f["parity_ok"] else None)),
    "sharp_tx": ("sharp_tx.asm", 175000, case_sharp),
    "xy2_100": ("xy2_100.asm", 19000, case_xy2),
    "j1850_vpw": ("j1850_vpw.asm", 24000, case_j1850),
    "oregon_tx": ("oregon_tx.asm", 85000, case_oregon),
    "flexray_tx": ("flexray_tx.asm", 10000, case_flexray),
    "ws2801_tx": ("ws2801_tx.asm", 36000, case_ws2801),
    "swim_host": ("swim_host.asm", 350000, case_swim),
    "ev1527_tx": ("ev1527_tx.asm", 90000, case_ev1527),
    "dcc_tx": ("dcc_tx.asm", 40000, case_dcc),
    "wiegand_tx": ("wiegand_tx.asm", 60000, case_wiegand),
    "lin_tx": ("lin_tx.asm", 8000, case_lin),
    "lin_resp": ("lin_resp.asm", 60000, case_lin_resp),
    "em4100_tag": ("em4100_tag.asm", 140000, case_em4100),
    "wiegand_rx": ("wiegand_rx.asm", 115000, case_wiegand_rx),
    "usbpd_tx": ("usbpd_tx.asm", 60000, case_usbpd),
    "dcf77_tx": ("dcf77_tx.asm", 625000, case_dcf77),
    "sd_spi": ("sd_spi.asm", 720_000, case_sd_spi),
    "onewire_dev": ("onewire_dev.asm", 640_000, case_onewire_dev),
    "avr_isp": ("avr_isp.asm", 612_000, case_avr_isp),
    "qi_rx": ("qi_rx.asm", 940_000, case_qi_rx),
    "spi_flash": ("spi_flash.asm", 85_000, case_spi_flash),
    "max7219": ("max7219.asm", 46_000, case_max7219),
    "stepper": ("stepper.asm", 380_000, case_stepper),
    "nrf24_tx": ("nrf24_tx.asm", 125_000, case_nrf24_tx),
    "morse": ("morse.asm", 760_000, case_morse),
    "ws2812_lu": ("ws2812_lu.asm", 10000, case_ws2812_lu),
    "servo": ("servo.asm", 75000, case_servo),
    "i2c_burst": ("i2c_burst.asm", 80_000, case_i2c_burst),
    "i2c_stream": ("i2c_burst.asm", 60_000, case_i2c_stream),
    "oled_pong": (OLED, 900_000, case_oled_pong),       # a page per context (escasm.paged)
    "oled_game": (OLED_GAME, 450_000, case_oled_game),
    "mil1553_rt": ("mil1553_rt.asm", 38_000, case_mil1553_rt),   # held-out round
    "spdif_tx": ("spdif_tx.asm", 36_000, case_spdif_tx),
    "microwire_93c46": ("microwire_93c46.asm", 32_000, case_microwire_93c46),
    "dht22": ("dht22.asm", 90_000, case_dht22),
    "biss_c": ("biss_c.asm", 26_000, case_biss_c),
    "ps2_host": ("ps2_host.asm", 24_000, case_ps2_host),
    "snes_pad": ("snes_pad.asm", 4_500, case_snes_pad),
    "mbus_slave": ("mbus_slave.asm", 200_000, case_mbus_slave),
    "puzzle_chip": ("puzzle_chip.asm", _pz_ticks, _pz_factory),
}
TAPE_PREP = {"i2c_eeprom": eeprom_tape, "ws2812_gen": ws_tape, "gen_slow": dmx_tape,
             "modbus": modbus_tape, "i2c_burst": burst_tape, "oled_game": oled_game_tape}
TAPE_PREP["spi_target"] = TAPE_PREP["spi_target_mode3"] = eeprom_tape
TAPE_PREP["ws2801_tx"] = ws2801_tape
# parameters a case sets on its firmware's .defaults (a short gate for the meter)
FW_EQU = {"dht22": {"CLK_KHZ": 4000, "MIN_MS": 6},
          "ps2_host": {"CLK_KHZ": 4000},
          "snes_pad": {"HALF_NS": 1000, "LATCH_NS": 1000},
          "mbus_slave": {"CLK_KHZ": 4000, "BAUD": 9600, "ADDR": 5},
          "freq_meter": {"N": 8, "PIN": 3}, "i2c_timing": {"TOUT_US": 100},
          "spi_sniff_long": {"QUIET": 4000},
          "sirc_tx": {"CLK_KHZ": 2000}, "rc5_tx": {"CLK_KHZ": 2000}, "rc6_tx": {"CLK_KHZ": 8000}, "jvc_tx": {"CLK_KHZ": 2000},
          "samsung_tx": {"CLK_KHZ": 2000}, "panasonic_tx": {"CLK_KHZ": 2000}, "sharp_tx": {"CLK_KHZ": 2000}, "j1850_vpw": {"CLK_KHZ": 4000},
          "oregon_tx": {"CLK_KHZ": 200, "RC": 0x3A},
          "ev1527_tx": {"CLK_KHZ": 2000}, "dcc_tx": {"CLK_KHZ": 4000},
          "wiegand_tx": {"CLK_KHZ": 1000}, "lin_tx": {"CLK_KHZ": 1000}, "lin_resp": {"CLK_KHZ": 4000}, "em4100_tag": {"CLK_KHZ": 4000}, "wiegand_rx": {"CLK_KHZ": 4000}, "dcf77_tx": {"CLK_KHZ": 10}, "qi_rx": {"CLK_KHZ": 2000},
          "ws2812_lu": {"CLK_KHZ": 20000}, "servo": {"CLK_KHZ": 1500},
          # slow timebases, so a frame takes thousands of ticks instead of millions (a CEC
          # frame of three bytes: about 19,000 at 250 kHz, 1.9 million at 25 MHz)
          "nec_tx_gen": {"CLK_KHZ": 2500}, "cec": {"CLK_KHZ": 250}, "dali": {"CLK_KHZ": 250},
          "modbus": {"CLK_KHZ": 3000}, "sbus": {"CLK_KHZ": 5000},
          "oled_pong": OLED_FAST, "oled_game": OLED_FAST}


def fw_image(name, fw, firmware_dir, src=None):
    """The image a case runs: its firmware, with FW_EQU parameters and TAPE_PREP applied.
    `fw` a dict {page: file} is a paged image (one program page per file); its FW_EQU
    names are the files' shared names, set in every file. `src`, for a single file, is a
    source to build in its place (test/mutation/fw_mutants.py: a mutant, built as the case
    builds the program)."""
    from escasm import assemble, assemble_file, paged
    if isinstance(fw, dict):
        equ = "".join(f".equ {k}, {v}\n" for k, v in FW_EQU.get(name, {}).items())
        d = Path(firmware_dir)
        image = paged({p: assemble(equ + (d / f).read_text(), base_dir=d, name=f) for p, f in fw.items()})
    elif src is not None:                   # the program's own .defaults are its own names
        equ = "".join(f".equ {k}, {v}\n" for k, v in FW_EQU.get(name, {}).items())
        image = assemble(equ + src, base_dir=firmware_dir, name=fw)
    elif name in FW_EQU:
        mod = fw.rsplit(".", 1)[0]
        equ = "".join(f".equ {mod}.{k}, {v}\n" for k, v in FW_EQU[name].items())
        image = assemble(equ + f'.include "{fw}"\n', base_dir=firmware_dir, name=fw)
    else:
        image = assemble_file(Path(firmware_dir) / fw)
    if name in TAPE_PREP:
        TAPE_PREP[name](image)
    return image


ROUND2_MODULES: list = []      # the cases files with a case registered (judges.py reads their JUDGES)
ROUND2_CASES: list[str] = []    # the round-2 case names registered, in order


def _round2_cases(root=Path(__file__).resolve().parents[2]):
    """Held-out round 2 (heldout/round2/README.md): a cases file there joins the cases once
    its program is in firmware/, with each case's parameters in FW_EQU. COSIM_CASES=main
    leaves every one out, and COSIM_SHARD keeps a share of them (case_scope.py)."""
    import importlib.util
    from case_scope import scope, shard
    if scope() == "main":
        return
    found = []
    for f in sorted((root / "heldout" / "round2" / "cases").glob("*.py")):
        spec = importlib.util.spec_from_file_location(f"heldout_round2_{f.stem}", f)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not (root / "firmware" / mod.PROGRAM).exists():
            continue
        for name, (equ, ticks, factory) in mod.CASES.items():
            if name in FIRMWARE_CASES or name in [c[1] for c in found]:
                raise ValueError(f"round 2 case {name} ({f.name}) is already a case")
            found.append((mod, name, equ, ticks, factory))
    keep = set(shard([c[1] for c in found]))
    for mod, name, equ, ticks, factory in found:
        if name not in keep:
            continue
        FIRMWARE_CASES[name] = (mod.PROGRAM, ticks, factory)
        if equ:
            FW_EQU[name] = dict(equ)
        ROUND2_CASES.append(name)
        if mod not in ROUND2_MODULES:
            ROUND2_MODULES.append(mod)


def _judge_cases(where="judges", root=Path(__file__).resolve().parents[2]):
    """COSIM_CASES=judges: the cases of heldout/judges alone (heldout/judges/rtl.py); round3: of heldout/round3/checkers."""
    import sys
    from case_scope import shard
    sys.path.insert(0, str(root / "heldout" / where))
    import rtl
    found = rtl.cases()
    FIRMWARE_CASES.clear()
    for name in shard(list(found)):
        program, equ, ticks, factory = found[name]
        FIRMWARE_CASES[name] = (program, ticks, factory)
        FW_EQU[name] = dict(equ)


from case_scope import scope as _scope  # noqa: E402
if _scope() == "judges":
    _judge_cases()
elif _scope() == "round3":
    _judge_cases("round3/checkers")
else:
    _round2_cases()
if _scope() == "round2":                # round 2's cases alone (CI's round-2 job)
    for _n in [n for n in FIRMWARE_CASES if n not in ROUND2_CASES]:
        del FIRMWARE_CASES[_n]
