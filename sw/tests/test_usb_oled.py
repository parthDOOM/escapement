"""A USB keyboard and an SSD1306 display at once, each with an understudy (docs/11 9.1): firmware/usb_hid.asm on the line unit in
contexts 0 and 1, firmware/i2c_burst.asm in contexts 2 and 3, at 24 MHz. The host stops either driver in the middle, and neither
the USB host nor the display sees it."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

import test_usb_hid as T
from escasm import assemble, assemble_file, paged, understudy
from escert import certify
from escmodels.board import Board
from escmodels.ssd1306 import Ssd1306
from escmodels.usb import UsbHost, in_txn
from esciss import Machine
from test_i2c_burst import HORIZONTAL, as_bytes, stream

FW = Path(__file__).resolve().parents[2] / "firmware"
STW = 0x50                       # the display program's tape word, clear of the keyboard's
ROWS = 5                         # of the display's eight


def both() -> object:
    equ = "".join(f".equ i2c_burst.{k}, {v}\n" for k, v in (("CLK_KHZ", 24000), ("CTX", 2), ("STW", STW)))
    display = assemble(equ + '.include "i2c_burst.asm"\n', base_dir=FW)
    return paged({0: understudy(assemble_file(FW / "usb_hid.asm")), 1: understudy(display)})


def test_all_four_contexts_are_certified():
    certs = certify(both())
    assert [c.status for c in certs] == ["CHECKED"] * 4 and all(c.replies_on_time for c in certs), certs


@pytest.mark.parametrize("seed,pair,at", [(1, None, None), (2, 0, 300_001), (3, 1, 250_003)])
def test_a_driver_stops_and_neither_device_notices(seed, pair, at):
    rng = random.Random(seed)
    reports = [bytes([rng.choice([0, 2]), 0, rng.randrange(4, 0x66)] + [0] * 5) for _ in range(12)]
    picture = [rng.getrandbits(32) for _ in range(32 * ROWS)]
    words = HORIZONTAL + [w for r in range(ROWS) for w in [stream(32)] + picture[32 * r:32 * r + 32]]
    results = len(HORIZONTAL) + ROWS

    def script(h):
        out, got = {}, []
        yield from T.enumerate_device(h, out)
        while len(got) < len(reports):
            yield from T.keep_alive(h)
            r = yield from in_txn(h, T.ADDR, 1)
            if r.packet.name != "NAK":
                got.append(bytes(r.packet.body[:-2]))
            yield ("idle", 6000)
        return got

    host, oled = UsbHost(), Ssd1306(2, 3)
    board = Board(oled, record=False)
    m = Machine(both(), board=lambda t, o, e: host(t, o, e) & board(t, o, e), record=False)
    host.start(script)
    keys, res = [int.from_bytes(r[i:i + 4], "little") for r in reports for i in (0, 4)], []
    while (not host.done or len(res) < results) and m.now < 1_000_000:
        if at is not None and m.now >= at:
            m.host_ctx_stop(1 << (2 * pair + m.driver[pair]))
            at = None
        if keys and len(m.ctx[m.driver[0]].rx) < 2:
            m.host_rx_push(0, keys.pop(0))
        if words and len(m.ctx[2 + m.driver[1]].rx) < 2:
            m.host_rx_push(2, words.pop(0))
        if m.ctx[2 + m.driver[1]].tx:
            res.append(m.host_tx_pop(2))
        m.run(128 if at is None else max(1, min(128, at - m.now)), stop_when_idle=False)
    assert not m.ff.valid and not host.errors and not board.errors()
    assert m.live.count(False) == (pair is not None) and m.differ == [False, False]
    assert host.result == reports and {r.turnaround for r in host.replies} == {100}
    ram, _ = oled.state()
    assert [b for r in ram[:ROWS] for b in r] == as_bytes(picture) and not any(r >> 31 for r in res)
