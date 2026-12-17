"""The site's playground: assemble a firmware, run it on the ISS against bus models.

The same module runs in two places. In the browser (Pyodide, in a web worker) it runs
whatever the visitor typed. At build time, site/tools/runs.py calls it with the stock
firmware to produce the waveforms the page shows before Python has loaded. Nothing
here models the chip: the assembler, the simulator, the certificate checker and the
bus models are the ones in sw/, unchanged; this file only wires them together and
turns the results into plain lists for the page.
"""
from __future__ import annotations

import json
from pathlib import Path

import escasm.asm as _asm
from escasm import AsmError, assemble, load_isa
from escasm.disasm import disassemble
from escert import certify
from esciss import Machine
from esciss.machine import DRIVE, FAULTED, M32
from escmodels import (Board, CanBus, CanSource, DshotEsc, HostScript, I2cTarget, JtagTap,
                       OneWireDevice, Ps2Host, SentReceiver, SpiTarget, SplitBoard, SwdTarget,
                       UartRx, UartTx, Ws2812Decoder, crc8_maxim, encode_frame)
from escmodels import usb

TICK_NS = 40.0
TPB = 25e6 / 115200                     # UART ticks per bit at 115,200 baud
MAX_TICKS = 400_000                     # the browser's budget for one run
FW = Path(__file__).resolve().parents[2] / "firmware"


def set_firmware_dir(path: str) -> None:
    global FW
    FW = Path(path)


# --------------------------------------------------------------------------- scenarios
#
# A scenario is the world around the chip: bus models on the pins, a host feeding the
# mailboxes, how long to run, and how to say in one line what the models observed.
# Parameters are what a visitor may change without touching the firmware.

class ParamError(ValueError):
    """A parameter the visitor typed that the scenario cannot use."""


def _hexbytes(s: str, what: str, limit: int = 32) -> list[int]:
    out = []
    for tok in str(s).replace(",", " ").split():
        try:
            v = int(tok, 16)
        except ValueError:
            raise ParamError(f"{what}: '{tok}' is not a hex byte") from None
        if not 0 <= v <= 0xFF:
            raise ParamError(f"{what}: {tok} does not fit in a byte")
        out.append(v)
    if len(out) > limit:
        raise ParamError(f"{what}: at most {limit} bytes")
    return out


def _hex(s, what: str, bits: int) -> int:
    try:
        v = int(str(s).strip() or "x", 16)
    except ValueError:
        raise ParamError(f"{what}: '{s}' is not a hex number") from None
    if not 0 <= v < (1 << bits):
        raise ParamError(f"{what}: {s} does not fit in {bits} bits")
    return v


def _int(s, what: str, lo: int, hi: int) -> int:
    try:
        v = int(str(s).strip())
    except ValueError:
        raise ParamError(f"{what}: '{s}' is not a whole number") from None
    if not lo <= v <= hi:
        raise ParamError(f"{what}: between {lo} and {hi}")
    return v


def _text(b) -> str:
    return " ".join("%02X" % x for x in b) or "nothing"


class World:
    """What a scenario sets up: boards, host and a run plan."""

    def __init__(self, board=None, board_b=None, script=None, ticks=10_000, *, tick_ns=TICK_NS):
        self.board = board or Board()
        self.board_b = board_b
        self.script = script
        self.ticks = ticks
        self.tick_ns = tick_ns
        self.steps = None               # optional callable(machine) for scripted hosts
        self.result = lambda m: ""


def sc_uart_tx(p):
    rx = UartRx(0, TPB)
    w = World(Board(rx), ticks=40_000)
    w.result = lambda m: "Receiver model decoded %s%s" % (
        _text(rx.bytes), " (%s)" % repr(bytes(rx.bytes).decode("latin-1")) if rx.bytes else "")
    return w


def sc_uart_rx(p):
    data = str(p.get("text", "Hi!")).encode("latin-1", "replace")
    if not 1 <= len(data) <= 24:
        raise ParamError("Peer sends: 1 to 24 characters")
    err = _int(p.get("baud_err", 0), "Peer baud error", -2, 2) / 100.0
    tx = UartTx(1, TPB * (1 + err), data, start=500, gap_bits=0.0)
    script = HostScript([], drain=[1], poll=1400)
    board = Board(tx, script)
    w = World(board, script=script, ticks=min(MAX_TICKS, tx.end + 4000))
    w.result = lambda m: "The chip pushed %s to the host (sent: %s)" % (
        _text([v & 0x1FF for v in script.received[1]]), _text(data))
    return w


def sc_i2c(p):
    addr = _hex(p.get("addr", "42"), "Address", 7)
    target = _hex(p.get("target", "42"), "Target address", 7)
    reg = _hex(p.get("reg", "05"), "Register", 8)
    data = _hex(p.get("data", "A5"), "Data", 8)
    read = p.get("op", "write") == "read"
    dev = I2cTarget(scl=2, sda=3, addr7=target, regs={reg: 0x00, 6: 0x5C}, mode="fast",
                    tick_ns=TICK_NS, stretch_ticks=37)
    cmd = (addr << 24) | (reg << 16) | (data << 8) | (2 if read else 1)
    script = HostScript([(50, 0, cmd)], drain=[0], poll=500)
    w = World(Board(dev, script), script=script, ticks=4500)

    def result(m):
        got = script.received[0]
        if not got:
            return "No reply yet"
        r = got[0]
        acks = "ACK" if not (r >> 8) & 0xFF else "NACK in 0b{:b}".format((r >> 8) & 0xFF)
        if read:
            return "Controller read 0x%02X from register 0x%02X (%s)" % (r & 0xFF, reg, acks)
        return "Target register 0x%02X now holds 0x%02X (%s)" % (reg, dev.regs.get(reg, 0), acks)
    w.result = result
    return w


def sc_spi(p):
    mode = _int(p.get("mode", 0), "Mode", 0, 3)
    tx = _hexbytes(p.get("bytes", "A5 5A"), "Send", 8)
    reply = _hexbytes(p.get("reply", "3C C3 81"), "Target answers", 8) or [0]
    if not tx:
        raise ParamError("Send: at least one byte")
    dev = SpiTarget(sck=4, mosi=5, miso=6, cs=7, mode=mode, reply=bytes(reply))
    pushes = [(20, 2, ((mode >> 1) << 1) | (mode & 1))]
    for i, b in enumerate(tx):
        pushes.append((100 + 10 * i, 2, b | (0x100 if i < len(tx) - 1 else 0)))
    script = HostScript(pushes, drain=[2], poll=300)
    w = World(Board(dev, script), script=script, ticks=900 + 500 * len(tx))
    w.result = lambda m: "Target model received %s and answered %s" % (
        _text(dev.frames[0] if dev.frames else []), _text(script.received[2]))
    return w


def sc_ws2812(p):
    start = _hex(p.get("start", "102030"), "First colour", 24)
    step = _hex(p.get("step", "010203"), "Step", 24)
    count = _int(p.get("count", 6), "LEDs", 1, 16)
    dec = Ws2812Decoder(0, TICK_NS)
    script = HostScript([(30, 3, start), (40, 3, step), (2000, 3, count)], drain=[3], poll=97)
    w = World(Board(dec, script), script=script, ticks=4000 + 800 * count + 8000)   # + the 300 us latch

    def result(m):
        dec.finish()
        leds = dec.frames[0] if dec.frames else []
        return "Decoder model: %d LED%s, %s" % (len(leds), "" if len(leds) == 1 else "s",
                                                " ".join("%06X" % c for c in leds))
    w.result = result
    w.leds = lambda: (dec.frames[0] if dec.frames else [])
    return w


def sc_onewire(p):
    rom = bytes([0x28, 0xAA, 0x01, 0x02, 0x03, 0x04, 0x05])
    rom += bytes([crc8_maxim(rom)])
    dev = OneWireDevice(1, rom, TICK_NS)
    script = HostScript([(30, 3, 0x80000033)], drain=[3], poll=500)
    w = World(Board(dev, script), script=script, ticks=50_000)
    w.result = lambda m: ("Device model answered the reset with a presence pulse and "
                          "received command 0x%02X" % dev.written[0]) if dev.written else \
        "Device model saw no command"
    return w


def sc_can(p):
    ident = _hex(p.get("id", "123"), "Identifier", 11)
    data = _hexbytes(p.get("data", "DE AD"), "Data", 8)
    bus = CanBus(0, 1, 100)
    w = World(Board(bus), ticks=0)
    word0 = (ident << 16) | len(data)
    d = data + [0] * (8 - len(data))
    word1 = (d[0] << 24) | (d[1] << 16) | (d[2] << 8) | d[3]
    word2 = (d[4] << 24) | (d[5] << 16) | (d[6] << 8) | d[7]

    def steps(m):
        m.run(200, stop_when_idle=False)
        for v in (word0, word1, word2):
            m.host_rx_push(0, v)
            m.run(50, stop_when_idle=False)
        # composing the frame takes the firmware a while (CRC and stuffing, bit by bit),
        # so run until the receiver has it, then a little longer for the ACK and EOF
        while not bus.frames and m.now < 90_000:
            m.run(2000, stop_when_idle=False)
        m.run(2000, stop_when_idle=False)
    w.steps = steps

    def result(m):
        if not bus.frames:
            return "Receiver model saw no frame"
        f = bus.frames[0]
        data = (" " + _text(f["data"])) if f["dlc"] else ""
        return "Receiver model: ID 0x%03X, %d data byte%s%s, CRC %s" % (
            f["id"], f["dlc"], "" if f["dlc"] == 1 else "s", data, "good" if f["crc_ok"] else "bad")
    w.result = result
    return w


def sc_jtag(p):
    idcode = _hex(p.get("idcode", "4BA00477"), "Target IDCODE", 32)
    tap = JtagTap(4, 5, 6, 7, idcode=idcode)
    w = World(Board(tap), ticks=0)
    got = []

    def steps(m):
        m.host_rx_push(2, 0)
        m.run(6000, stop_when_idle=False)
        got.append(m.host_tx_pop(2))
        m.run(1, stop_when_idle=False)
    w.steps = steps
    w.result = lambda m: ("The chip returned no IDCODE to the host" if got[0] is None else
                          "TAP model returned IDCODE 0x%08X; TAP state %s" % (got[0], tap.state))
    return w


def sc_swd(p):
    dpidr = _hex(p.get("dpidr", "2BA01477"), "Target DPIDR", 32)
    tgt = SwdTarget(4, 5, dpidr=dpidr)
    w = World(Board(tgt), ticks=0)
    got = []

    def steps(m):
        m.host_rx_push(2, 0x80000004)            # connect, then read DPIDR
        m.run(1, stop_when_idle=False)
        for _ in range(1200):
            m.run(50, stop_when_idle=False)
            v = m.host_tx_pop(2)
            m.run(1, stop_when_idle=False)
            if v is not None:
                got.append(v)
            if len(got) == 2:
                break
    w.steps = steps

    def result(m):
        if len(got) < 2:
            return "No reply from the target model"
        return "Target model: %s, ACK %s, DPIDR 0x%08X" % (
            "switched to SWD" if tgt.mode == "swd" else "still in JTAG",
            "OK" if got[0] == 1 else got[0], got[1])
    w.result = result
    return w


def sc_ps2(p):
    codes = _hexbytes(p.get("codes", "1C F0 1C"), "Scancodes", 6)
    if not codes:
        raise ParamError("Scancodes: at least one")
    host = Ps2Host(4, 5)
    w = World(Board(host), ticks=0)

    def steps(m):
        for c in codes:
            m.host_rx_push(1, c)
            m.run(26_000, stop_when_idle=False)
            m.host_tx_pop(1)
            m.run(1, stop_when_idle=False)
    w.steps = steps
    w.result = lambda m: "Host model received %s, parity %s" % (
        _text(host.bytes), "good" if not host.errors() else "errors")
    return w


def sc_combo(p):
    ps2 = Ps2Host(0, 1)
    tap = JtagTap(4, 5, 6, 7, idcode=0x4BA00477)
    script = HostScript([(20, 2, 3), (100, 2, 0x1A5), (110, 2, 0x05A), (30, 0, 0x1C),
                         (40, 1, 0)], drain=[0, 1, 2], poll=300)
    spi_t = SpiTarget(sck=0, mosi=1, miso=2, cs=3, mode=3, reply=b"\x3C\xC3\x81")
    uart = UartRx(4, TPB)
    w = World(Board(ps2, tap, script), SplitBoard(spi_t, uart, outputs=0b11011),
              script=script, ticks=40_000)
    w.result = lambda m: "PS/2 host got %s; JTAG IDCODE %s; SPI target got %s; UART receiver got %s" % (
        _text(ps2.bytes), "0x%08X" % script.received[1][0] if script.received[1] else "none",
        _text([b for f in spi_t.frames for b in f]), _text(uart.bytes))
    return w


def sc_dshot(p):
    vals = []
    for k in range(4):
        vals.append(_int(p.get("m%d" % k, (1000, 1200, 1400, 1600)[k]), "Motor %d" % (k + 1), 0, 2047))
    escs = [DshotEsc(k, tick_ns=TICK_NS) for k in range(4)]
    script = HostScript([(200 + 30 * k, 1, (k << 12) | (v << 1)) for k, v in enumerate(vals)])
    w = World(Board(*escs, script), script=script, ticks=9_300)        # ends between frames

    def result(m):
        for e in escs:
            e.flush()
        if not any(e.frames for e in escs):
            return "The ESC models decoded no frames"
        got = ["%d" % e.frames[-1][0] if e.frames else "nothing" for e in escs]
        return "ESC models decoded throttle %s (frames every 125 us, CRC %s)" % (
            ", ".join(got), "good" if all(f[2] for e in escs for f in e.frames) else "BAD")
    w.result = result
    return w


def sc_sent(p):
    status = _hex(p.get("status", "3"), "Status", 4)
    data = _hex(p.get("data", "ABCDEF"), "Data nibbles", 24)
    rx = SentReceiver(0, tick_ns=TICK_NS)
    script = HostScript([(100, 1, (status << 24) | data)])
    w = World(Board(rx, script), script=script, ticks=42_000)

    def result(m):
        fr = [f for f in rx.frames if (f["status"], f["data"]) != (0, [0] * 6)]
        if not fr:
            return "Receiver model saw no frame with the value"
        f = fr[-1]
        return "Receiver model: status %X, data %s, CRC %s; unit time %.1f ticks (3 us)" % (
            f["status"], "".join("%X" % n for n in f["data"]), "good" if f["crc_ok"] else "bad", f["unit"])
    w.result = result
    return w


def sc_can_rx(p):
    ident = _hex(p.get("id", "1ABCDE12"), "Identifier", 29)
    ext = p.get("format", "extended") == "extended"
    if not ext and ident >= 1 << 11:
        raise ParamError("Identifier: a standard identifier has 11 bits")
    data = bytes(_hexbytes(p.get("data", "01 02 03"), "Data", 8))
    frames = [encode_frame(0x123, bytes((0x42,))), encode_frame(ident, data, ext=ext)]
    plays, t0 = [], 300
    for lv in frames:
        plays.append((t0, lv))
        t0 += (len(lv) + 3) * 100
    script = HostScript([], drain=[1], poll=500)
    w = World(Board(CanSource(1, plays, 100), script), script=script, ticks=t0 + 3000)

    def result(m):
        ws = script.received[1]
        out, i = [], 0
        while i + 1 < len(ws):
            n = 0 if ws[i] >> 30 & 1 else min(ws[i + 1], 8)
            kind = "ext" if ws[i] >> 31 else "std"
            out.append("%s 0x%X [%d]" % (kind, ws[i] & 0x1FFFFFFF, ws[i + 1]))
            i += 2 + (n + 3) // 4
        return "Pushed to the host: " + ("; ".join(out) or "nothing")
    w.result = result
    return w


class UsbPins:
    """The USB host model as a board: records the bus per cycle for the plot."""

    def __init__(self, host):
        self.host, self.history = host, []

    def __call__(self, t, uio_out, uio_oe):
        v = self.host(t, uio_out, uio_oe)
        if t >= 0:
            self.history.append(v)
        return v

    def errors(self):
        return list(self.host.errors[:5])


def sc_usb(p):
    text = str(p.get("text", "Hi!"))
    if not 1 <= len(text) <= 12:
        raise ParamError("Type: 1 to 12 characters")
    bad = sorted({c for c in text if c not in usb.KEYS})
    if bad:
        raise ParamError("Type: letters, digits, space and - = . , / ! ? : ; only (not %s)"
                         % " ".join(repr(c) for c in bad))
    reports = usb.keyboard_reports(text)
    words = [int.from_bytes(r[i:i + 4], "little") for r in reports for i in (0, 4)]
    out = {"keys": []}

    def script(h):
        yield from usb.bus_reset(h, 1000)
        out["dev"] = yield from usb.control(h, 0, usb.setup_bytes(0x80, 6, 0x0100, 0, 18))
        out["addr"] = yield from usb.control(h, 0, usb.setup_bytes(0, 5, 3, 0, 0))
        yield ("idle", 2000)
        out["name"] = yield from usb.control(h, 3, usb.setup_bytes(0x80, 6, 0x0302, 0x0409, 255))
        out["cfg"] = yield from usb.control(h, 3, usb.setup_bytes(0, 9, 1, 0, 0))
        polls = 0
        while len(out["keys"]) < len(reports) and polls < 3 * len(reports) + 8:
            yield ("idle", 1200)                    # the host's interrupt schedule, endpoint 1
            r = yield from usb.in_txn(h, 3, 1)
            polls += 1
            if r is not None and r.packet.name in ("DATA0", "DATA1"):
                out["keys"].append(bytes(r.packet.body[:-2]))

    host = usb.UsbHost()
    host.start(script)
    w = World(UsbPins(host), ticks=0, tick_ns=1000 / 24)

    def steps(m):
        while not host.done and m.now < MAX_TICKS and not m.ff.valid:
            while words and len(m.ctx[1].rx) < 2:      # context 1 stages one report at a time
                m.host_rx_push(1, words.pop(0))
                m.run(1, stop_when_idle=False)
            m.run(256, stop_when_idle=False)
        m.run(64, stop_when_idle=False)
    w.steps = steps

    def result(m):
        dev = out.get("dev")
        if not isinstance(dev, (bytes, bytearray)) or len(dev) < 12:
            return "The host model got no device descriptor"
        if out.get("addr") != b"" or out.get("cfg") != b"":
            return "The host model received the device descriptor but enumeration did not complete"
        name = out.get("name")
        name = bytes(name[2:]).decode("utf-16-le", "replace") if isinstance(name, (bytes, bytearray)) else "?"
        turns = sorted({r.turnaround for r in host.replies})
        return ("Host model enumerated %04X:%04X \"%s\" at address 3 and received the keys %r. "
                "Every reply left %s ticks after the end of the host's packet." % (
                    int.from_bytes(dev[8:10], "little"), int.from_bytes(dev[10:12], "little"), name,
                    usb.keyboard_text(out["keys"]), " / ".join(map(str, turns))))
    w.result = result
    return w


def _star_boards(touch_rule=True):
    """Boards with two stars in every row, column and region of the puzzle chip's grid
    (escmodels.starchip.REGIONS), none touching if `touch_rule`, one at a time: the search
    of test/puzzle/unique_board.py, which proves the solution the only one that touches none.
    The site carries no copy of the solution; it is found here from the rules."""
    from escmodels.starchip import N, REGIONS
    pairs = [(a, b) for a in range(N) for b in range(a + 1, N) if not touch_rule or b - a >= 2]
    rows, col, reg = [], [0] * N, [0] * N
    later = [[0] * N for _ in range(N + 1)]
    for r in range(N - 1, -1, -1):
        for g in range(N):
            later[r][g] = later[r + 1][g] + min(2, sum(REGIONS[r][q] == g for q in range(N)))

    def go(r):
        if r == N:
            if all(c == 2 for c in col) and all(g == 2 for g in reg):
                b = [0] * (N * N)
                for rr, (q1, q2) in enumerate(rows):
                    b[rr * N + q1] = b[rr * N + q2] = 1
                yield b
            return
        prev = rows[-1] if rows else ()
        for q1, q2 in pairs:
            if col[q1] == 2 or col[q2] == 2:
                continue
            if touch_rule and any(abs(q - p) <= 1 for q in (q1, q2) for p in prev):
                continue
            g1, g2 = REGIONS[r][q1], REGIONS[r][q2]
            col[q1] += 1
            col[q2] += 1
            reg[g1] += 1
            reg[g2] += 1
            if all(2 - c <= N - r - 1 for c in col) and reg[g1] <= 2 and reg[g2] <= 2 and \
                    all(2 - reg[g] <= later[r + 1][g] for g in range(N)):
                rows.append((q1, q2))
                yield from go(r + 1)
                rows.pop()
            col[q1] -= 1
            col[q2] -= 1
            reg[g1] -= 1
            reg[g2] -= 1
    return go(0)


PUZZLE_BOARDS = ["the solution", "two stars touch", "one star moved", "no star", "every cell a star"]


def _puzzle_board(which):
    from escmodels.starchip import CELLS, verdict
    if which == "no star":
        return [0] * CELLS
    if which == "every cell a star":
        return [1] * CELLS
    sol = next(_star_boards())
    if which == "the solution":
        return sol
    if which == "two stars touch":
        # two of the solution's stars trade columns: every row and column still holds two;
        # the first such swap that also keeps the regions right makes two stars touch
        others = {verdict(sol)[1], verdict([0] * CELLS)[1], verdict([1] * CELLS)[1],
                  verdict([1] + [0] * (CELLS - 1))[1]}
        stars = [k for k, c in enumerate(sol) if c]
        for i, a in enumerate(stars):
            for b in stars[i + 1:]:
                (ra, ca), (rb, cb) = divmod(a, 11), divmod(b, 11)
                if ra == rb or ca == cb:
                    continue
                x = sol[:]
                x[a] = x[b] = 0
                x[ra * 11 + cb] = x[rb * 11 + ca] = 1
                if verdict(x)[1] not in others:
                    return x
    if which == "one star moved":
        first = sol.index(1)
        for k in range(first + 1, CELLS):       # the first star, moved right along its row
            b = sol[:]
            b[first], b[k] = 0, 1
            if not sol[k] and not verdict(b)[0]:
                return b
    raise ParamError("Board: one of " + ", ".join(PUZZLE_BOARDS))


PUZZLE_CLOCK = (142, 10)     # period and high phase, ticks (test_site_puzzle.py: the firmware's)


def sc_puzzle(p):
    from escmodels.starchip import StarChipDriver
    which = p.get("board", PUZZLE_BOARDS[0])
    if which not in PUZZLE_BOARDS:
        raise ParamError("Board: one of " + ", ".join(PUZZLE_BOARDS))
    cells = _puzzle_board(which)
    # framed as the tests and the bench frame every board (test/puzzle/stimuli.py, frame):
    # three edges in reset, one idle edge, the 121 cells, then the reply's 16 edges and one
    # more, at the rated clock (PUZZLE_CLOCK: the firmware's CLK_PERIOD and CLK_HIGH)
    seq = [(0, 0, 0)] * 3 + [(1, 0, 0)] + [(1, 1, b) for b in cells] + [(1, 0, 0)] * 17
    drv = StarChipDriver(seq, *PUZZLE_CLOCK, start=300)
    w = World(Board(drv.probe, pullups=0), SplitBoard(drv, outputs=0x10, pullups=0),
              ticks=drv.end())

    def result(m):
        got, want = drv.observed(), drv.expected()
        text = "".join(chr(o) if 32 <= o < 127 else "\\x%02X" % o for o, _ in got if o)
        succ = any(s for _, s in got)
        same = "the reference model shows the same at every one of the %d edges" % len(want) \
            if got == want else "it DIFFERS from the reference model before edge %d" % next(
                k + 1 for k, (g, x) in enumerate(zip(got, want)) if g != x)
        return "%d stars sent; the chip answered \"%s\" with success %s; %s" % (
            sum(cells), text or "nothing", "high" if succ else "low", same)
    w.result = result
    return w


def sc_blank(p):
    w = World(Board(), SplitBoard(outputs=0b11111), ticks=_int(p.get("ticks", 4000), "Run for", 100, MAX_TICKS))
    w.result = lambda m: "No device models on the pins"
    return w


def _sig(name, pin, bank="A"):
    return {"name": name, "pin": pin, "bank": bank}


SCENARIOS = [
    {"id": "uart", "title": "UART transmit", "firmware": "uart_tx.asm", "fn": sc_uart_tx,
     "signals": [_sig("TX", 0)], "params": [],
     "blurb": "115,200 baud, 8N1. One bit is 217 ticks: 8,680 ns, the closest whole-tick "
              "value to 8,681 ns. The bytes are in the MOVI and MOVHI lines; change them "
              "and run again."},
    {"id": "uart_rx", "title": "UART receive", "firmware": "uart_rx.asm", "fn": sc_uart_rx,
     "signals": [_sig("RX", 1)],
     "params": [{"key": "text", "label": "Peer sends", "type": "text", "default": "Hi!"},
                {"key": "baud_err", "label": "Peer baud error %", "type": "select",
                 "default": "0", "options": ["-2", "-1", "0", "1", "2"]}],
     "blurb": "A UART model sends text; the chip finds each start edge with WAITP and "
              "samples every bit at its centre with SAMPLE, at an exact tick."},
    {"id": "i2c", "title": "I2C controller", "firmware": "i2c_ctrl.asm", "fn": sc_i2c,
     "signals": [_sig("SCL", 2), _sig("SDA", 3)],
     "params": [{"key": "op", "label": "Operation", "type": "select", "default": "write",
                 "options": ["write", "read"]},
                {"key": "addr", "label": "Address (hex)", "type": "hex", "default": "42"},
                {"key": "reg", "label": "Register (hex)", "type": "hex", "default": "05"},
                {"key": "data", "label": "Data (hex)", "type": "hex", "default": "A5"},
                {"key": "target", "label": "Target answers at (hex)", "type": "hex",
                 "default": "42"}],
     "blurb": "Fast mode, about 390 kHz, open-drain: the chip only ever pulls low. The target "
              "stretches SCL after each byte and the controller waits for it. Give the "
              "target another address to see a NACK."},
    {"id": "spi", "title": "SPI controller", "firmware": "spi_ctrl.asm", "fn": sc_spi,
     "signals": [_sig("CS", 7), _sig("SCK", 4), _sig("MOSI", 5), _sig("MISO", 6)],
     "params": [{"key": "mode", "label": "Mode", "type": "select", "default": "0",
                 "options": ["0", "1", "2", "3"]},
                {"key": "bytes", "label": "Send (hex)", "type": "text", "default": "A5 5A"},
                {"key": "reply", "label": "Target answers (hex)", "type": "text",
                 "default": "3C C3 81"}],
     "blurb": "Any of the four SPI modes, chosen at run time by the host's first word. "
              "MISO comes from the target model."},
    {"id": "ws2812", "title": "WS2812 LED chain", "firmware": "ws2812.asm", "fn": sc_ws2812,
     "signals": [_sig("DIN", 0)],
     "params": [{"key": "start", "label": "First colour GRB (hex)", "type": "hex",
                 "default": "102030"},
                {"key": "step", "label": "Step per LED (hex)", "type": "hex",
                 "default": "010203"},
                {"key": "count", "label": "LEDs", "type": "int", "default": "6"}],
     "blurb": "Each bit is 1.24 us: a 0 is a short high pulse, a 1 a long one. The "
              "firmware computes every colour and streams the chain without a gap."},
    {"id": "onewire", "title": "1-Wire", "firmware": "onewire.asm", "fn": sc_onewire,
     "signals": [_sig("DQ", 1)], "params": [],
     "blurb": "Reset pulse, the device's presence pulse, then the Read ROM command, all "
              "on one open-drain wire."},
    {"id": "can", "title": "CAN 2.0A", "firmware": "can_tx.asm", "fn": sc_can,
     "signals": [_sig("TX", 0), _sig("RX", 1)],
     "params": [{"key": "id", "label": "Identifier (hex)", "type": "hex", "default": "123"},
                {"key": "data", "label": "Data (hex, up to 8)", "type": "text",
                 "default": "DE AD"}],
     "blurb": "250 kbit/s. The firmware computes CRC-15 and inserts stuff bits; the "
              "receiver model pulls the ACK slot low and the chip samples it."},
    {"id": "jtag", "title": "JTAG IDCODE", "firmware": "jtag_idcode.asm", "fn": sc_jtag,
     "signals": [_sig("TCK", 4), _sig("TMS", 5), _sig("TDI", 6), _sig("TDO", 7)],
     "params": [{"key": "idcode", "label": "Target IDCODE (hex)", "type": "hex",
                 "default": "4BA00477"}],
     "blurb": "TAP reset, walk to Shift-DR, shift out the 32-bit IDCODE, return to "
              "Run-Test/Idle."},
    {"id": "swd", "title": "ARM SWD", "firmware": "swd_idcode.asm", "fn": sc_swd,
     "signals": [_sig("SWCLK", 4), _sig("SWDIO", 5)],
     "params": [{"key": "dpidr", "label": "Target DPIDR (hex)", "type": "hex",
                 "default": "2BA01477"}],
     "blurb": "Line reset, the JTAG-to-SWD switch sequence, another line reset, then a "
              "debug-port read with turnaround, ACK and parity."},
    {"id": "ps2", "title": "PS/2 keyboard", "firmware": "ps2_device.asm", "fn": sc_ps2,
     "signals": [_sig("CLK", 4), _sig("DATA", 5)],
     "params": [{"key": "codes", "label": "Scancodes (hex)", "type": "text",
                 "default": "1C F0 1C"}],
     "blurb": "The keyboard side: the chip generates the clock, the reverse of the usual "
              "host-clocked buses, and computes odd parity."},
    {"id": "combo", "title": "Four protocols at once", "firmware": "combo_two_banks.asm",
     "fn": sc_combo,
     "signals": [_sig("PS/2 CLK", 0), _sig("PS/2 DATA", 1), _sig("JTAG TCK", 4),
                 _sig("JTAG TMS", 5), _sig("JTAG TDI", 6), _sig("JTAG TDO", 7), _sig("SPI SCK", 0, "B"),
                 _sig("SPI MOSI", 1, "B"), _sig("SPI CS", 3, "B"), _sig("UART TX", 4, "B")],
     "params": [],
     "blurb": "PS/2 and JTAG on bank A, SPI and UART on bank B, one context each. Every "
              "context has its own fixed issue slot, so none can move another's edges."},
    {"id": "dshot", "title": "DShot600, four motors", "firmware": "dshot_tx.asm", "fn": sc_dshot,
     "signals": [_sig("M1", 0), _sig("M2", 1), _sig("M3", 2), _sig("M4", 3)],
     "params": [{"key": "m%d" % k, "label": "Motor %d throttle" % (k + 1), "type": "int",
                 "default": str((1000, 1200, 1400, 1600)[k])} for k in range(4)],
     "blurb": "The digital throttle of drone ESCs, to four motors at once from one context: "
              "each pulse is 16 or 31 ticks high, each bit exactly 42, 42 or 41 ticks, so the "
              "bit rate is exactly 600 kbit/s. A second context takes the throttle values."},
    {"id": "sent", "title": "SENT sensor", "firmware": "sent_tx.asm", "fn": sc_sent,
     "signals": [_sig("SENT", 0)],
     "params": [{"key": "status", "label": "Status (hex)", "type": "hex", "default": "3"},
                {"key": "data", "label": "Six data nibbles (hex)", "type": "hex", "default": "ABCDEF"}],
     "blurb": "SAE J2716, the automotive sensor line: each nibble is the time between two "
              "falling edges, 12 to 27 units of 3 us. Frames follow each other without a gap; "
              "the CRC-4 is computed during the sync pulse."},
    {"id": "can_rx", "title": "CAN receiver (v1.4)", "firmware": "can_rx.asm", "fn": sc_can_rx,
     "signals": [_sig("RX", 1)],
     "params": [{"key": "id", "label": "Identifier (hex)", "type": "hex", "default": "1ABCDE12"},
                {"key": "format", "label": "Format", "type": "select", "default": "extended",
                 "options": ["extended", "standard"]},
                {"key": "data", "label": "Data (hex, up to 8)", "type": "text", "default": "01 02 03"}],
     "blurb": "Another node sends two frames back to back at 250 kbit/s. The line unit "
              "recovers the clock, removes stuff bits and checks CRC-15; the firmware reads "
              "the DLC, re-arms and pushes each frame to the host."},
    {"id": "usb", "title": "USB keyboard (v1.4)", "firmware": "usb_hid.asm", "fn": sc_usb,
     "signals": [_sig("D+", 0), _sig("D−", 1)],
     "params": [{"key": "text", "label": "Type", "type": "text", "default": "Hi!"}],
     "blurb": "Low-speed USB, on version 1.4's line unit: the host model resets the bus, reads "
              "the descriptors, gives the chip an address (the chip computes its own token "
              "CRC-5) and polls the keyboard. A tick is 41.7 ns here: USB runs the chip at "
              "24 MHz, 16 ticks per bit. The same firmware enumerates on a real Linux kernel."},
    {"id": "puzzle", "title": "The puzzle chip (v3.4)", "firmware": "puzzle_chip.asm",
     "fn": sc_puzzle,
     "signals": [_sig("clk", 0, "B"), _sig("rst_n", 1, "B"), _sig("enable", 2, "B"),
                 _sig("I", 3, "B"), _sig("success", 4, "B")] +
                [_sig("O%d" % k, k) for k in range(7, -1, -1)],
     "params": [{"key": "board", "label": "Board", "type": "select", "default": PUZZLE_BOARDS[0],
                 "options": PUZZLE_BOARDS}],
     "blurb": "Firmware 91 behaves as the chip of Jane Street's 2026 reverse-engineering "
              "puzzle, a Star Battle judge known only from its layout. A tester model sends "
              "an 11 x 11 board one cell per clock at the rated 176 kHz, and the chip answers "
              "with 16 bytes on O, one per clock. Two contexts share the work: the checker "
              "on bank B, and a mirror that copies the reply byte onto bank A every 10 ticks, both paired. "
              "The boards are found from the rules by a search, not stored."},
    {"id": "blank", "title": "Your own program", "firmware": None, "fn": sc_blank,
     "signals": [], "params": [{"key": "ticks", "label": "Run for (ticks)", "type": "int",
                                "default": "4000"}],
     "blurb": "No device models: every pin the program owns is plotted. Start from the "
              "square wave and see what the queue does when you break the rules."},
]
BY_ID = {s["id"]: s for s in SCENARIOS}

BLANK = """; A square wave on pin 0, one edge every DELAY ticks (40 ns each), from context 0.
; The loop is five instructions, and a context commits one every 4 ticks, so one
; period costs the program 20 ticks. Things to try:
;   DELAY 9:   the deadlines fall behind the program; the context faults ADMIT/PAST.
;   DELAY 400: the program runs ahead; EMIT waits (W) while the 4-entry queue is full.

.equ DELAY, 10
.entry 0, start
.own   0, 0

start:
    ADDT  20              ; first deadline: tick 20, after the first EMIT commits
    LDLC  20
loop:
    EMIT  1, 1, 1         ; pin 0 high at tmr
    ADDT  DELAY
    EMIT  1, 0, 1         ; pin 0 low at tmr
    ADDT  DELAY
    DJNZ  loop
    HALT
"""


def scenarios() -> str:
    return json.dumps([{k: v for k, v in s.items() if k != "fn"} for s in SCENARIOS])


def source_of(sid: str) -> str:
    s = BY_ID[sid]
    return BLANK if s["firmware"] is None else (FW / s["firmware"]).read_text(encoding="utf-8")


# --------------------------------------------------------------------------- the run

class PlayMachine(Machine):
    """The ISS with queue changes and event retirement recorded for playback."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.queue_changes = [[[0, 0]] for _ in self.ctx]
        self._queued_events = [{} for _ in self.ctx]
        self.fault_edges = []

    def _fault(self, k, cause, subcode, pc, tm, new_oe, record=True):
        self.fault_edges.append((k, self.now))
        return super()._fault(k, cause, subcode, pc, tm, new_oe, record)

    def _cycle(self):
        tick = self.now
        stop_all, stop_mask = self._stop_pending, self._ctx_stop
        line_owner, line_mask = self.lu.owner, self.lu.claimed
        heads = [x.fifo[0] if x.fifo else None for x in self.ctx]
        idle = super()._cycle()
        for k, (head, x, changes, pending) in enumerate(
            zip(heads, self.ctx, self.queue_changes, self._queued_events)
        ):
            depth = len(x.fifo)
            if depth != changes[-1][1]:
                changes.append([self.now, depth])
            if stop_all or (stop_mask | self._restarted) >> k & 1 or x.state == FAULTED:
                pending.clear()
            elif head is not None and head.deadline == (tick & M32):
                # A due head retires unless this edge stopped, restarted or faulted the context.
                row = pending.pop(head.deadline)
                row[9] = True
                if head.kind == DRIVE:
                    row[10] = head.mask & ~(line_mask if k == line_owner else 0)
        return idle

    def _record_commit(self, cm, t):
        super()._record_commit(cm, t)
        rec = self.commits[-1]
        if cm.outcome == "F":
            rec["cause"], rec["subcode"] = cm.cause, cm.subcode
        if cm.outcome == "C" and cm.append is not None:
            e = cm.append
            row = [e.kind, e.deadline, e.mask, e.value, e.oe, e.level, e.window, cm.lead,
                   e.pin, False, 0]
            rec["ev"] = row
            self._queued_events[cm.k][e.deadline] = row


def _assemble(source: str, name: str):
    """Assemble, and map each program word back to the line of `name` it came from."""
    seen = []
    real = _asm._expand

    def recording(*a, **k):
        for item in real(*a, **k):
            seen.append(item)
            yield item
    _asm._expand = recording
    try:
        image = assemble(source, base_dir=FW, name=name)
    finally:
        _asm._expand = real
    where = []
    for ns, w, raw, text in seen:
        while True:
            m = _asm._LABEL.match(text)
            if not m:
                break
            text = text[m.end():].strip()
        if text and not text.startswith("."):
            where.append(w)
    lines = {}
    for entry, w in zip(image.listing, where):
        pc = int(entry.split()[0])
        file, _, n = w.rpartition(":")
        lines[pc] = [file, int(n)]
    return image, lines


def _changes(hist, pin, t1):
    out, prev = [], None
    for t in range(min(t1, len(hist))):
        v = (hist[t] >> pin) & 1
        if v != prev:
            out.append([t, v])
            prev = v
    return out


def _cause_names():
    isa = load_isa()
    causes = {v: k for k, v in isa.fault_causes.items()}
    subs = {v: k for k, v in isa.admit_subcodes.items()}
    return causes, subs


LAST = {}


def run(source: str, sid: str, params_json: str = "{}", *, trace: dict | None = None) -> str:
    """Play an image and keep its commit trace for the caller's register inspector."""
    s = BY_ID[sid]
    params = json.loads(params_json or "{}")
    name = s["firmware"] or "main.asm"
    try:
        image, lines = _assemble(source, name)
    except AsmError as e:
        msg = str(e)
        line = None
        head = msg.split(":")
        if len(head) >= 3 and head[0] == name and head[1].strip().isdigit():
            line = int(head[1])
        return json.dumps({"ok": False, "error": msg, "line": line})

    certs = []
    try:
        for c in certify(image):
            certs.append({"ctx": c.ctx, "status": c.status, "events": c.events,
                          "min_lead": None if c.min_lead == float("inf") else int(c.min_lead),
                          "findings": [[f.pc, f.kind, f.note] for f in c.findings[:6]]})
    except Exception as e:                       # the run is still worth showing
        certs.append({"ctx": -1, "status": "ERROR", "note": str(e)})

    try:
        w = s["fn"](params)
    except ParamError as e:
        return json.dumps({"ok": False, "error": str(e), "line": None})
    m = PlayMachine(image, board=w.board, **({"board_b": w.board_b} if w.board_b else {}))
    if w.script is not None:
        w.script.machine = m
    try:
        if w.steps:
            w.steps(m)
        else:
            m.run(min(w.ticks, MAX_TICKS), stop_when_idle=False)
        result = w.result(m)
    except Exception as e:                       # a model or host step gave up
        return json.dumps({"ok": False, "line": None,
                           "error": f"The run stopped: {type(e).__name__}: {e}"})

    span = len(w.board.history)
    sigs = []
    for g in s["signals"]:
        hist = w.board.history if g["bank"] == "A" else (w.board_b.history if w.board_b else [])
        sigs.append({"name": g["name"], "pin": ("uio%d" if g["bank"] == "A" else "B%d") % g["pin"],
                     "w": _changes(hist, g["pin"], span)})
    named = {x["pin"] for x in sigs}
    for p in range(13):                          # every owned pin the scenario did not name
        if not image.pin_owned[p]:
            continue
        label = "uio%d" % p if p < 8 else "B%d" % (p - 8)
        if label in named:
            continue
        if p < 8:
            hist, bit = w.board.history, p
        elif w.board_b is not None:
            hist, bit = w.board_b.history, p - 8
        else:
            continue
        sigs.append({"name": "ctx%d" % image.pin_owner[p], "pin": label,
                     "w": _changes(hist, bit, span)})

    causes, subs = _cause_names()
    commits = []
    for c in m.commits:
        row = [c["t"], c["ctx"], c["pc"], c["outcome"]]
        if "ev" in c:
            row.append(c["ev"])
        elif "cause" in c:
            row.append([causes.get(c["cause"], c["cause"]), subs.get(c["subcode"], "")])
        commits.append(row)
    fin = m.final_state()
    ff = fin["first_fault"]
    fault = None
    if ff["valid"]:
        fault = {"ctx": ff["ctx"], "pc": ff["pc"], "tick": ff["tick"],
                 "cause": causes.get(ff["cause"], ff["cause"]),
                 "subcode": subs.get(ff["subcode"], "") if causes.get(ff["cause"]) == "ADMIT" else "",
                 "line": lines.get(ff["pc"])}
    ctxs = []
    for k, x in enumerate(fin["contexts"]):
        if not image.ctx_enable[k]:
            continue
        n = {o: 0 for o in "CWF"}
        for c in m.commits:
            if c["ctx"] == k:
                n[c["outcome"]] += 1
        ctxs.append({"ctx": k, "state": x["state"], "pc": x["pc"], "min_lead": x["min_lead"],
                     "max_occ": x["max_occupancy"], "wait_full": x["wait_full"],
                     "C": n["C"], "W": n["W"], "F": n["F"],
                     "bank": "B" if image.ctx_bank[k] else "A"})
    listing = []
    for entry in image.listing:
        pc, word, *_ = entry.split(None, 2)
        pc = int(pc)
        listing.append([pc, word, disassemble(int(word, 16)), lines.get(pc)])

    history = LAST if trace is None else trace
    history.clear()
    history.update(m=m, lines=lines)
    out = {"ok": True, "scenario": sid, "name": name, "result": result, "span": span, "tick_ns": w.tick_ns,
           "signals": sigs, "commits": commits, "queues": m.queue_changes, "certs": certs, "fault": fault,
           "contexts": ctxs, "digest": "%08X" % fin["digest"], "words": image.used_words,
           "listing": listing, "errors": w.board.errors()[:5]}
    if hasattr(w, "leds"):
        out["leds"] = w.leds()
    return json.dumps(out, separators=(",", ":"))


def regs_at(i: int) -> str:
    """Registers after commit number i of the last run."""
    m = LAST.get("m")
    if m is None or not 0 <= i < len(m.commits):
        return "null"
    c = m.commits[i]
    return json.dumps({"t": c["t"], "ctx": c["ctx"], "pc": c["pc"], "insn": "%08X" % c["insn"],
                       "text": disassemble(c["insn"]), "outcome": c["outcome"],
                       "post": c["post"]})


def encode(line: str) -> str:
    """One instruction, assembled on its own (for the instruction explorer)."""
    line = line.strip()
    if len(line.splitlines()) != 1:
        return json.dumps({"ok": False, "error": "Enter one instruction"})
    try:
        image = assemble(line + "\n", name="line")
    except AsmError as e:
        return json.dumps({"ok": False, "error": str(e).replace("line:1: ", "")})
    if not image.listing:
        return json.dumps({"ok": False, "error": "not an instruction"})
    return json.dumps({"ok": True, "word": image.listing[0].split()[1]})
