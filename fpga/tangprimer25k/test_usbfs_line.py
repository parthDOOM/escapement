"""The full-speed keyboard that types lines on the bench (usb_fs_line.asm; README.md, USB
keyboard, Full speed), against the USB host model of sw/escmodels/usb.py.

  1. the 96 model cases of the 20 December probe, unchanged, with the image's default limit of
     two reports: Windows' enumeration at addresses 1 and 28, four slot phases and three
     inter-packet gaps, with and without the LED request and a lost ACK; then three NAKs from
     the idle endpoint and one key pressed and released;
  2. 128 line cases: two lines (50 and 112 reports) typed through the mailbox, one word per
     report, at both addresses, two phases and two gaps, with and without a lost ACK mid-line
     and the LED request, and with a host that polls an empty mailbox between reports. The
     reports the host receives must type the line exactly with alternating DATA0/DATA1, a lost
     ACK must give the same report again, and the device must halt with every report
     acknowledged and no fault;
  3. escert CHECKED;
  4. with an understudy: a quarter of the first cases, a line typed through a stop at a random
     tick after every report, the stopped copy started again each time, and the control in
     which nothing takes over;
  5. every reply 21 or 23 ticks after the host's packet, 22 or 24 with an understudy (USB allows
     2 to 6.5 bit times, 26 ticks);
  6. tokens for the keyboard's endpoint with each of the 255 other PID bytes, which must stay
     unanswered.

The host model enumerates as Windows does on the bench; the descriptors are usb_hid's, with
endpoint zero's packet size at 64 bytes for full speed.
"""
import copy
import itertools
import random
import re
from pathlib import Path

import pytest

from escasm import assemble
from escert import certify
from esciss import Machine
from escmodels import usb

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SOURCE = HERE / "usb_fs_line.asm"
LIMIT = 0x50                     # tape word REPORT_LIMIT: the reports to send before the halt
ACKED = 0x0C                     # tape word REPORTS_ACKED
LINES = ["escapement fs hid 123456\n", "the quick brown fox jumps over the lazy dog 0123456789.\n"]


def _descriptor(label):
    text = (REPO / "firmware" / "usb_hid.asm").read_text(encoding="utf-8")
    line = re.search(r"^\.tapeb " + label + r", (.+)$", text, re.MULTILINE)[1]
    return bytes(int(v, 0) for v in line.split(","))


def _device():
    d = bytearray(_descriptor("DEV"))
    d[7] = 64                    # bMaxPacketSize0 at full speed
    return bytes(d)


DESC = {
    "device": _device(),
    "config": _descriptor("CONF"),
    "language": _descriptor("STR0"),
    "product": _descriptor("STR2"),
    "report": _descriptor("REP"),
}
DOWN = usb.keyboard_reports("x")[0]
UP = bytes(8)


def image(limit=None):
    im = assemble(SOURCE.read_text(encoding="utf-8"), base_dir=HERE, name=SOURCE.name)
    if limit is not None:
        im.tape[LIMIT] = limit
    return im


def pair(im):
    """The image with an understudy: contexts 0 and 1 run it from the same two pages, each with its partner's slots
    (escasm.understudy takes one-page programs only)."""
    v = copy.copy(im)
    v.entry_pcs = [im.entry_pcs[0]] * 2 + [0, 0]
    v.ctx_enable, v.ctx_pair, v.ctx_span = ([True, True, False, False] for _ in range(3))
    v.ctx_page = [im.ctx_page[0]] * 2 + [im.ctx_page[2]] * 2
    v.ctx_under = [True, False]
    return v


def turnarounds(h):
    return {r.turnaround for r in h.replies}


def control_read(h, addr, req):
    r = yield from usb.setup_txn(h, addr, req)
    if r is None or r.packet.name != "ACK":
        return ("bad SETUP", r.packet.name if r else None)
    r = yield from usb.in_txn(h, addr, 0)
    if r is None or r.packet.name not in {"DATA1", "STALL"}:
        return ("bad IN", r.packet.name if r else None)
    if r.packet.name == "STALL":
        return ("STALL",)
    data = r.packet.body[:-2]
    r = yield from usb.out_txn(h, addr, 0, b"", "DATA1")
    if r is None or r.packet.name != "ACK":
        return ("bad OUT status", data.hex(), r.packet.name if r else None)
    return data


def control_write(h, addr, req):
    r = yield from usb.setup_txn(h, addr, req)
    if r is None or r.packet.name != "ACK":
        return ("bad SETUP", r.packet.name if r else None)
    r = yield from usb.in_txn(h, addr, 0)
    if r is None or r.packet.name != "DATA1":
        return ("bad IN status", r.packet.name if r else None)
    return r.packet.body[:-2]


def simulate(im, phase, gap, addr, report_test, send_led, budget=40_000):
    """Enumerate as Windows does, optionally send the LED request, then run report_test."""
    h = usb.UsbHost(period=4, full_speed=True, gap=gap, max_data_bytes=64)
    request = usb.setup_bytes
    out = {}

    def flow(_):
        yield ("idle", 180 + phase)
        steps = [
            ("initial device", control_read, 0, request(0x80, 6, 0x100, 0, 64), DESC["device"]),
            ("set address", control_write, 0, request(0, 5, addr, 0, 0), b""),
            ("device", control_read, addr, request(0x80, 6, 0x100, 0, 18), DESC["device"]),
            ("config header", control_read, addr, request(0x80, 6, 0x200, 0, 9), DESC["config"][:9]),
            ("config", control_read, addr, request(0x80, 6, 0x200, 0, 34), DESC["config"]),
            ("language", control_read, addr, request(0x80, 6, 0x300, 0, 255), DESC["language"]),
            ("product", control_read, addr, request(0x80, 6, 0x302, 0x0409, 255), DESC["product"]),
            ("set config", control_write, addr, request(0x00, 9, 1, 0, 0), b""),
            ("idle", control_write, addr, request(0x21, 0x0A, 0, 0, 0), b""),
            ("report", control_read, addr, request(0x81, 6, 0x2200, 0, 255), DESC["report"]),
        ]
        for name, call, target, req, expected in steps:
            actual = yield from call(h, target, req)
            if actual != expected:
                out["failed"] = (name, actual, expected.hex(), h.log[-7:])
                return
            if name == "initial device":
                yield from usb.bus_reset(h, 600)
            yield ("idle", 500)
        if send_led:
            req = request(0x21, 9, 0x0200, 0, 1)
            for _ in range(3):
                r = yield from usb.setup_txn(h, addr, req)
                if r and r.packet.name == "ACK":
                    break
                yield ("idle", 160)
            else:
                out["led_failed"] = ("SETUP", h.log[-8:])
                return
            r = yield from usb.out_txn(h, addr, 0, bytes([addr & 31]), "DATA1")
            if not r or r.packet.name != "ACK":
                out["led_failed"] = ("OUT DATA1", h.log[-6:])
                return
            r = yield from usb.in_txn(h, addr, 0)
            if not r or r.packet.name != "DATA1" or r.packet.body != b"\0\0":
                out["led_failed"] = ("IN status", h.log[-6:])
                return
            yield ("idle", 300)
        yield from report_test(h, m, out, addr)

    h.start(flow)
    m = Machine(im, board=h)
    m.run(budget, stop_when_idle=False)
    return h, m, out


def late_string(h, addr, out):
    # Windows can fetch the product string after the interrupt endpoint is already active.
    req = usb.setup_bytes(0x80, 6, 0x0302, 0x0409, 255)
    for _ in range(3):
        reply = yield from control_read(h, addr, req)
        if reply == DESC["product"]:
            return True
        yield ("idle", 160)
    out["late_string_failed"] = (reply, h.log[-8:])
    return False


def idle_naks(h, addr, out):
    got = []
    for _ in range(3):
        r = yield from usb.in_txn(h, addr, 1)
        got.append(r.packet.name if r else None)
        yield ("idle", 200)
    if got != ["NAK"] * 3:
        out["nak_failed"] = (got, h.log[-8:])
        return False
    return True


def press_release(h, m, out, addr, lost):
    """The 20 December scenario: one X pressed and released, pushed as two words a report."""
    if not (yield from late_string(h, addr, out)):
        return
    yield ("idle", 300)
    if not (yield from idle_naks(h, addr, out)):
        return
    for i in (0, 4):
        m.host_rx_push(0, int.from_bytes(DOWN[i:i + 4], "little"))
        yield ("idle", 5)
    yield from usb.send(h, usb.token("SOF", 3, 0), "SOF")
    yield ("idle", 350)
    attempts = [("DATA0", DOWN, True), ("DATA1", UP, True)]
    if lost:
        attempts.insert(0, ("DATA0", DOWN, False))
    for toggle, data, ack in attempts:
        r = yield from usb.in_txn(h, addr, 1, ack=ack)
        if r is None or r.packet.name != toggle or r.packet.body[:-2] != data:
            out["report_failed"] = (toggle, data.hex(), r.packet.name if r else None, h.log[-5:])
            return
        if not ack:
            yield ("idle", 850)
        else:
            if toggle == "DATA0":
                for _ in range(2):
                    m.host_rx_push(0, 0)
                    yield ("idle", 5)
            yield ("idle", 100)
    out["reports"] = True


def type_line(h, m, out, addr, reports, lost_at, slow):
    """A whole line through the mailbox, one word a report, as the bench pushes it."""
    if not (yield from idle_naks(h, addr, out)):
        return
    toggle, received = "DATA0", []
    for k, rep in enumerate(reports):
        assert not any(rep[4:])
        if slow and k:                    # the pusher falls behind: the host polls an empty mailbox
            for _ in range(2):
                r = yield from usb.in_txn(h, addr, 1)
                if r is None or r.packet.name != "NAK":
                    out["report_failed"] = (k, "expected NAK while the mailbox is empty",
                                            r.packet.name if r else None, h.log[-5:])
                    return
                yield ("idle", 200)
        m.host_rx_push(0, int.from_bytes(rep[0:4], "little"))
        yield ("idle", 5)
        if k == 0:
            yield from usb.send(h, usb.token("SOF", 3, 0), "SOF")
            yield ("idle", 350)
        lose, tries = k == lost_at, 0
        while True:
            tries += 1
            if tries > 40:
                out["report_failed"] = (k, "too many polls", h.log[-6:])
                return
            r = yield from usb.in_txn(h, addr, 1, ack=not lose)
            if r is None:
                out["report_failed"] = (k, None, h.log[-6:])
                return
            if r.packet.name == "NAK":
                yield ("idle", 200)
                continue
            if r.packet.name != toggle or r.packet.body[:-2] != rep:
                out["report_failed"] = (k, toggle, rep.hex(), r.packet.name, r.packet.body.hex(), h.log[-5:])
                return
            if lose:                      # the device must send this report again, same toggle
                lose = False
                out["resent"] = k
                yield ("idle", 850)
                continue
            break
        received.append(rep)
        toggle = "DATA1" if toggle == "DATA0" else "DATA0"
        yield ("idle", 100)
    yield ("idle", 400)
    out["typed"] = usb.keyboard_text(received)
    out["reports"] = True


def test_image_defaults_and_certificate():
    im = image()
    assert im.tape[LIMIT] == 2
    assert not any(im.words[512:]), "the bench loads two pages"
    for v, copies in ((im, 1), (pair(im), 2)):
        certs = certify(v)
        assert len(certs) == copies and all(c.status == "CHECKED" for c in certs), [str(c) for c in certs]


PRESS = list(itertools.product((1, 28), range(4), (2, 4.25, 12), (False, True), (False, True)))


@pytest.mark.parametrize("addr,phase,gap,lost,led", PRESS)
def test_press_release(addr, phase, gap, lost, led):
    host, machine, out = simulate(image(), phase, gap, addr,
                                  lambda h, m, out, a: press_release(h, m, out, a, lost), send_led=led)
    assert out.get("reports"), out
    assert not host.errors and not machine.ff.valid
    assert machine.tape[ACKED] == 2
    assert turnarounds(host) == {21, 23}


@pytest.mark.parametrize("addr,phase,gap,lost,led", PRESS[1::4])
def test_press_release_with_an_understudy(addr, phase, gap, lost, led):
    host, machine, out = simulate(pair(image()), phase, gap, addr,
                                  lambda h, m, out, a: press_release(h, m, out, a, lost), send_led=led)
    assert out.get("reports"), out
    assert not host.errors and not machine.ff.valid
    assert machine.tape[ACKED] == 2 and not machine.differ[0]
    assert turnarounds(host) == {22, 24}


def type_through_stops(h, m, out, addr, reports, rng, alone):
    """Each report is pushed, and the copy that drives is stopped 2 to 900 ticks later, at any point up to the end of
    the report's transfer. The stopped copy then starts again and must be in step within a few polls."""
    observe, plan = h._observe, {"at": None}

    def stop(t, st, chip, both):
        observe(t, st, chip, both)
        if plan["at"] is not None and t >= plan["at"]:
            plan["at"], plan["copy"] = None, 0 if alone else m.driver[0]
            m.host_ctx_stop(1 << plan["copy"])
            out["stops"] += 1
            out["inside"] += chip or bool(h.drive)
    h._observe = stop

    def poll():
        r = yield from usb.in_txn(h, addr, 1)
        yield ("idle", 200 + rng.randrange(8))
        return r

    out.update(stops=0, inside=0)
    if not (yield from idle_naks(h, addr, out)):
        return
    toggle, received = "DATA0", []
    for k, rep in enumerate(reports):
        m.host_rx_push(0, int.from_bytes(rep[:4], "little"))
        plan["at"] = h._t + rng.randrange(2, 900)
        yield ("idle", rng.randrange(1, 300))
        for _ in range(12):
            r = yield from poll()
            if r is not None and r.packet.name != "NAK":
                break
        else:
            out["silent"] = k
            return
        if r.packet.name != toggle or r.packet.body[:-2] != rep:
            out["report_failed"] = (k, toggle, rep.hex(), r.packet.name, r.packet.body.hex())
            return
        received.append(rep)
        toggle = "DATA1" if toggle == "DATA0" else "DATA0"
        while plan["at"] is not None:
            yield ("idle", 50)
        if k == len(reports) - 1:                         # after the last report the program ends
            break
        m.host_ctx_start(1 << plan["copy"])
        for _ in range(2):
            yield from poll()
        m.host_irq_clear(2)
        yield ("idle", 5)
        for _ in range(2):
            yield from poll()
        if m.differ[0]:
            out["not in step"] = k
            return
    out["typed"] = usb.keyboard_text(received)


@pytest.mark.parametrize("seed", range(6))
def test_types_through_takeovers(seed):
    rng, reports = random.Random(seed), usb.keyboard_reports("takeover %d\n" % seed)
    host, machine, out = simulate(pair(image(len(reports))), rng.randrange(4), rng.choice((2, 4.25, 12)), 1,
                                  lambda h, m, out, a: type_through_stops(h, m, out, a, reports, rng, False),
                                  send_led=True, budget=130_000)
    assert out.get("typed") == "takeover %d\n" % seed, out
    assert out["stops"] == len(reports) and out["inside"] and not host.errors and not machine.ff.valid
    assert machine.tape[ACKED] == len(reports)


def test_a_stop_without_an_understudy_ends_the_keyboard():
    rng, reports = random.Random(1), usb.keyboard_reports("ab\n")
    _, machine, out = simulate(image(len(reports)), 0, 2, 1,
                               lambda h, m, out, a: type_through_stops(h, m, out, a, reports, rng, True), send_led=True)
    assert "typed" not in out and out["stops"] == 1, out


def other_pids():
    """The IN token for address 1, endpoint 1 with every other PID byte. The line unit's CRC starts after the PID, so
    all of them give the receive status of the IN token. SETUP is the last: it takes the keyboard out of the reports."""
    token = sum(b << i for i, b in enumerate(usb.token("IN", 1, 1)[8:]))
    setup = usb.PID["IN"] ^ usb.PID["SETUP"]
    return [token ^ err for err in range(1, 256) if err != setup] + [token ^ setup]


@pytest.mark.parametrize("understudy", [False, True])
def test_only_an_in_token_is_answered(understudy):
    im = image(2)
    seen = {"answered": 0, "silent": 0}

    def test(h, m, out, addr):
        if not (yield from idle_naks(h, addr, out)):
            return
        tokens = other_pids()
        for k, w in enumerate(tokens):
            yield ("idle", 200 + k % 4)
            if w == tokens[-1]:
                r = yield from usb.in_txn(h, addr, 1)
                out["after"] = r.packet.name if r else None
                yield ("idle", 200)
            yield from usb.send(h, usb.SYNC_BITS + [w >> i & 1 for i in range(24)], "BAD")
            r = yield from usb.listen(h)
            seen["silent" if r is None else "answered"] += 1

    host, machine, out = simulate(pair(im) if understudy else im, 0, 2, 1, test, send_led=True, budget=180_000)
    assert seen == {"answered": 0, "silent": 255}
    assert out["after"] == "NAK" and not host.errors and not machine.ff.valid


LINE_CASES = list(itertools.product(range(len(LINES)), (1, 28), (0, 3), (2, 12), (None, 7), (True, False),
                                    (False, True)))


@pytest.mark.parametrize("line,addr,phase,gap,lost_at,led,slow", LINE_CASES)
def test_type_line(line, addr, phase, gap, lost_at, led, slow):
    text = LINES[line]
    reports = usb.keyboard_reports(text)
    budget = 40_000 + (12_000 if slow else 4_000) * len(reports)
    host, machine, out = simulate(image(len(reports)), phase, gap, addr,
                                  lambda h, m, out, a: type_line(h, m, out, a, reports, lost_at, slow),
                                  send_led=led, budget=budget)
    assert out.get("reports"), {k: v for k, v in out.items() if k != "typed"}
    assert out["typed"] == text
    assert not host.errors and not machine.ff.valid
    assert machine.tape[ACKED] == len(reports)
    assert lost_at is None or out.get("resent") == lost_at
    assert turnarounds(host) == {21, 23}


def test_case_counts():
    assert len(PRESS) == 96 and len(LINE_CASES) == 128
