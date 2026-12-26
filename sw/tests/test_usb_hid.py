"""firmware/usb_hid.asm on the ISS against an independent USB host (escmodels.usb).

The host is a reactive board model: it drives packets, checks every device packet (EOP,
stuffing, CRC, turnaround), and flags the device driving the bus when it was not asked
to. Every test runs to completion with no host error and no fault, and every reply the
device sends leaves exactly TURN ticks after the end of the host's packet.
"""

from __future__ import annotations

import os
import sys
import random
from pathlib import Path

import pytest

from escasm import assemble_file
from esciss import Machine
from escmodels import usb
from escmodels.usb import (SE0, UsbError, UsbHost, bus_reset, control, handshake, in_txn,
                           listen, out_txn, send, setup_bytes, setup_txn, token)

# USB_HID_ASM: another source to test (the planted-bug campaign uses it)
FW = Path(os.environ.get("USB_HID_ASM")
          or Path(__file__).resolve().parents[2] / "firmware" / "usb_hid.asm")
PAIR = bool(os.environ.get("USB_PAIR"))      # the whole suite with an understudy: every edge a tick later
TURN = 99 + PAIR              # host EOP SE0->J to the device's first K: 6.19 bit times (USB: 2 to 6.5)
ADDR = 5

# HID 1.11 appendix B.1: the boot keyboard report descriptor
BOOT_KEYBOARD = bytes.fromhex(
    "05010906a101050719e029e7150025017501950881029501750881019505750105081901290591"
    "02950175039101950675081500256505071900296581" "00c0")


@pytest.fixture(scope="module")
def image():
    from escasm import understudy
    im = assemble_file(str(FW))
    return understudy(im) if PAIR else im


class Run:
    """Run `script(host, run)` against the firmware. `reports` (8 bytes each) are pushed
    into context 1's mailbox as it has room, two words per report."""

    def __init__(self, image, script, *, rate=None, gap=2, eop_ticks=None, reports=(),
                 limit=4_000_000, record=True):
        self.host = UsbHost(rate=rate, gap=gap, eop_ticks=eop_ticks)
        self.m = Machine(image, board=self.host, record=record)
        self.words = [int.from_bytes(r[i:i + 4], "little") for r in reports for i in (0, 4)]
        self.out: dict = {}
        self.host.start(lambda h: script(h, self))
        while not self.host.done and self.m.now < limit and not self.m.ff.valid:
            while self.words and len(self.m.ctx[self.m.driver[0]].rx) < 2:
                self.m.host_rx_push(0, self.words.pop(0))
                self.m.run(1, stop_when_idle=False)
            self.m.run(256, stop_when_idle=False)

    def check(self):
        assert self.m.ff.valid == 0, self.m.final_state()["first_fault"]
        assert self.host.done, f"script unfinished at tick {self.m.now}"
        assert self.host.errors == [], self.host.errors[:5]
        assert self.host.replies, "the device never answered"
        tas = sorted({r.turnaround for r in self.host.replies})
        assert tas == [TURN], tas
        return self


def run(image, script, **kw) -> Run:
    return Run(image, script, **kw).check()


def test_full_speed_host_accepts_64_byte_data_packet():
    host = UsbHost(period=4, full_speed=True, max_data_bytes=64)
    payload = b"\xff" * 64  # also exercises bit stuffing throughout the payload

    def poll(h):
        return (yield from in_txn(h, 0, 0, ack=False))

    host.start(poll)
    token_symbols = usb.line(token("IN", 0, 0))
    reply_symbols = usb.line(usb.data_packet("DATA1", payload))
    sop = 2 * host.p + (len(token_symbols) - 1) * host.p + 20
    eop = sop + len(reply_symbols) * host.p
    levels = {usb.J: 1, usb.K: 2, usb.SE0: 0}
    for tick in range(eop + 1):
        if sop <= tick < eop:
            host(tick, levels[reply_symbols[(tick - sop) // host.p]], 3)
        else:
            host(tick, 0, 0)

    assert not host.errors
    assert host.result.packet.body[:-2] == payload
    assert host.result.turnaround == 20


# ----------------------------------------------------------------------------- host scripts


def get_desc(kind: int, index: int = 0, lang: int = 0, length: int = 255) -> bytes:
    return setup_bytes(0x80, 6, (kind << 8) | index, lang, length)


def keep_alive(h: UsbHost):
    """A low-speed keep-alive: an EOP (SE0 for two bit times, then J), after the gap."""
    yield ("idle", 2 * h.p)
    yield ("send", [SE0, SE0, usb.J])


def pulse(h: UsbHost, state: str, ticks: int, after: int):
    """`ticks` of `state`, then `after` ticks of idle bus. Callers leave the gap first."""
    for u in range(ticks):
        h.drive[h._t + 1 + u] = state
    yield ("idle", ticks + after)


def corrupt(bits: list[int], i: int) -> list[int]:
    out = list(bits)
    out[i] ^= 1
    return out


def enumerate_device(h: UsbHost, out: dict, addr: int = ADDR, reset: int = 1000,
                     recovery: int = 3000):
    """What Linux does for a low-speed HID keyboard, with short resets by default."""
    yield from bus_reset(h, reset)
    out["dev64"] = yield from control(h, 0, get_desc(1, length=64))
    yield from bus_reset(h, reset)
    out["setaddr"] = yield from control(h, 0, setup_bytes(0, 5, addr, 0, 0))
    yield ("idle", recovery)
    out["dev"] = yield from control(h, addr, get_desc(1, length=18))
    out["cfg9"] = yield from control(h, addr, get_desc(2, length=9))
    total = out["cfg9"][2] | (out["cfg9"][3] << 8)
    out["cfg"] = yield from control(h, addr, get_desc(2, length=total))
    out["str0"] = yield from control(h, addr, get_desc(3, 0))
    out["str2"] = yield from control(h, addr, get_desc(3, 2, 0x0409))
    out["qual"] = yield from control(h, addr, get_desc(6, length=10))
    out["setcfg"] = yield from control(h, addr, setup_bytes(0, 9, 1, 0, 0))
    out["setidle"] = yield from control(h, addr, setup_bytes(0x21, 0x0A, 0, 0, 0))
    out["report"] = yield from control(h, addr, setup_bytes(0x81, 6, 0x2200, 0, 63 + 64))
    out["leds"] = yield from control(h, addr, setup_bytes(0x21, 9, 0x0200, 0, 1), out=b"\x01")


def check_descriptors(out: dict) -> None:
    dev = out["dev"]
    assert out["dev64"] == dev and len(dev) == 18 and dev[:2] == bytes((18, 1))
    assert int.from_bytes(dev[2:4], "little") == 0x0110                # USB 1.1
    assert dev[4:8] == bytes((0, 0, 0, 8))                             # class per interface; EP0 8
    assert int.from_bytes(dev[8:10], "little") == 0x1209                # pid.codes test VID:PID
    assert int.from_bytes(dev[10:12], "little") == 0x0001
    assert dev[14:18] == bytes((0, 2, 0, 1))                           # product string 2, 1 config
    cfg = out["cfg"]
    assert out["cfg9"] == cfg[:9] and len(cfg) == cfg[2] | (cfg[3] << 8) == 34
    assert cfg[4:6] == bytes((1, 1))                                   # 1 interface, value 1
    descs, i = [], 0
    while i < len(cfg):
        descs.append(cfg[i:i + cfg[i]])
        i += cfg[i]
    assert i == len(cfg) and [d[1] for d in descs] == [2, 4, 0x21, 5]
    iface, hid, ep = descs[1], descs[2], descs[3]
    assert iface[4:8] == bytes((1, 3, 1, 1))                          # 1 endpoint, HID boot keyboard
    assert int.from_bytes(hid[2:4], "little") == 0x0111 and hid[6] == 0x22
    assert int.from_bytes(hid[7:9], "little") == len(out["report"])
    assert ep[2:7] == bytes((0x81, 3, 8, 0, 10))                       # IN 1, interrupt, 8 B, 10 ms
    assert out["report"] == BOOT_KEYBOARD
    assert out["str0"] == bytes((4, 3, 0x09, 0x04))
    s = out["str2"]
    assert s[0] == len(s) and s[1] == 3 and s[2:].decode("utf-16-le") == "Escapement"
    assert out["qual"] == "STALL"
    assert out["setaddr"] == out["setcfg"] == out["setidle"] == out["leds"] == b""


# ----------------------------------------------------------------------------- enumeration


def test_enumerates_with_exact_descriptors(image):
    def script(h, r):
        yield from enumerate_device(h, r.out)
    check_descriptors(run(image, script).out)


@pytest.mark.parametrize("rate", [16 * 0.985, 16 * 1.015, 16 * 0.95, 16 * 1.05])
def test_host_clock_offset(image, rate):
    """Stress beyond the host's ±500 ppm. The reply still counts from the actual EOP."""
    def script(h, r):
        yield from enumerate_device(h, r.out)
    check_descriptors(run(image, script, rate=rate).out)


@pytest.mark.parametrize("seed", range(4))
def test_random_host_gaps(image, seed):
    """Gaps of 2 to 24 bit times, including ACKs later than the host response limit."""
    rng = random.Random(seed)

    def script(h, r):
        yield from enumerate_device(h, r.out)
    check_descriptors(run(image, script, gap=lambda: rng.choice((2, 2, 2, 3, 5, 8, 24))).out)


@pytest.mark.parametrize("rate", [16 / 1.0005, 16, 16 / 0.9995])
@pytest.mark.parametrize("eop_ticks", [17, 30, 36])
def test_minimum_gap_with_low_speed_eop_corners(image, rate, eop_ticks):
    """USB 2.0 7.1.11, 7.1.13.2.1 and 7.1.18.1, at a 24 MHz tick."""
    def script(h, r):
        yield from bus_reset(h, 1000)
        return (yield from control(h, 0, get_desc(1, length=18)))

    observed = run(image, script, rate=rate, eop_ticks=eop_ticks)
    assert observed.host.result[0:2] == bytes((18, 1))


@pytest.mark.parametrize("extra, tail, reply", [([0] * 8, usb.J, None), ([0], usb.J, None),
                                              ([usb.K], usb.K, None), ([1], usb.J, "NAK")])
def test_in_token_ends_after_crc_or_one_dribbled_bit(image, extra, tail, reply):
    def script(h, r):
        yield from bus_reset(h, 1000)
        yield ("send", usb.line(token("IN", 0, 0) + [x for x in extra if x != usb.K])[:-1] + [x for x in extra if x == usb.K] + [tail])
        answer = yield from listen(h)
        r.out["answer"] = answer.packet.name if answer else None
        r.out["dev"] = yield from control(h, 0, get_desc(1, length=18))

    observed = run(image, script)
    assert observed.out["answer"] == reply
    assert len(observed.out["dev"]) == 18


@pytest.mark.parametrize("extra, after", [([0], "DATA1"), ([0] * 8, "DATA1"),
                                          ([1], "DATA0")])
def test_ack_ends_after_pid_or_one_dribbled_bit(image, extra, after):
    def script(h, r):
        yield from bus_reset(h, 1000)
        yield from setup_txn(h, 0, get_desc(1, length=18))
        first = yield from in_txn(h, 0, 0, ack=False)
        yield from send(h, handshake("ACK") + extra, "ACK extended at EOP")
        second = yield from in_txn(h, 0, 0, ack=False)
        return first.packet.name, second.packet.name

    assert run(image, script).host.result == ("DATA1", after)


def test_keep_alives_between_every_transaction(image):
    def script(h, r):
        yield from keep_alive(h)
        yield from bus_reset(h, 1000)
        yield from keep_alive(h)
        yield from control(h, 0, setup_bytes(0, 5, ADDR, 0, 0))
        for _ in range(3):
            yield from keep_alive(h)
        yield ("idle", 3000)
        for kind, n in ((1, 18), (2, 34), (3, 4)):
            yield from keep_alive(h)
            r.out[kind] = yield from control(h, ADDR, get_desc(kind, length=n))
            yield from keep_alive(h)
    out = run(image, script).out
    assert len(out[1]) == 18 and len(out[2]) == 34 and out[3] == bytes((4, 3, 9, 4))


# ----------------------------------------------------------------------------- requests


def addressed(script):
    """Reset, SET_ADDRESS, then `script`."""
    def full(h, r):
        yield from bus_reset(h, 1000)
        yield from control(h, 0, setup_bytes(0, 5, ADDR, 0, 0))
        yield ("idle", 3000)
        yield from script(h, r)
    return full


@pytest.mark.parametrize("wlength", [1, 7, 8, 9, 16, 17, 18, 19, 64, 255, 0xFFFF])
def test_device_descriptor_any_wlength(image, wlength):
    def script(h, r):
        r.out["d"] = yield from control(h, ADDR, get_desc(1, length=wlength))
    d = run(image, addressed(script)).out["d"]
    assert len(d) == min(18, wlength) and d == bytes.fromhex(
        "120110010000000809120100040100020001")[:len(d)]


@pytest.mark.parametrize("wlength", [9, 33, 34, 35, 256])
def test_configuration_descriptor_any_wlength(image, wlength):
    def script(h, r):
        r.out["c"] = yield from control(h, ADDR, get_desc(2, length=wlength))
    assert len(run(image, addressed(script)).out["c"]) == min(34, wlength)


def test_no_descriptor_is_a_multiple_of_eight_bytes(image):
    """A reply shorter than wLength ends with a short packet; one of 8k bytes would need a
    zero-length packet after it, which the firmware does not send."""
    for kind, idx, lang in ((1, 0, 0), (2, 0, 0), (3, 0, 0), (3, 2, 0x0409)):
        def script(h, r, kind=kind, idx=idx, lang=lang):
            r.out["x"] = yield from control(h, ADDR, get_desc(kind, idx, lang))
        assert len(run(image, addressed(script)).out["x"]) % 8 != 0
    rd = len(BOOT_KEYBOARD)
    assert rd % 8 != 0


def test_get_with_zero_wlength_has_only_a_status_stage(image):
    def script(h, r):
        r.out["d"] = yield from control(h, ADDR, get_desc(1, length=0))
        r.out["after"] = yield from control(h, ADDR, get_desc(1, length=18))
    out = run(image, addressed(script)).out
    assert out["d"] == b"" and len(out["after"]) == 18


@pytest.mark.parametrize("setup,reply", [
    (setup_bytes(0x80, 0, 0, 0, 2), b"\0\0"),             # GET_STATUS device
    (setup_bytes(0x81, 0, 0, 0, 2), b"\0\0"),             # interface
    (setup_bytes(0x82, 0, 0, 0x81, 2), b"\0\0"),          # endpoint
    (setup_bytes(0x80, 8, 0, 0, 1), b"\x01"),             # GET_CONFIGURATION
    (setup_bytes(0x80, 6, 0x0301, 0, 255), "STALL"),      # no string 1
    (setup_bytes(0x80, 6, 0x0303, 0x0409, 255), "STALL"),
    (setup_bytes(0x80, 6, 0x0600, 0, 10), "STALL"),       # device qualifier: not high speed
    (setup_bytes(0x80, 6, 0x0700, 0, 9), "STALL"),        # other speed configuration
    (setup_bytes(0xA1, 1, 0x0100, 0, 8), "STALL"),        # GET_REPORT
    (setup_bytes(0x00, 3, 1, 0, 0), b""),                 # SET_FEATURE: accepted
    (setup_bytes(0x21, 0x0B, 0, 0, 0), b""),              # SET_PROTOCOL (boot)
])
def test_standard_and_class_requests(image, setup, reply):
    def script(h, r):
        r.out["x"] = yield from control(h, ADDR, setup)
        r.out["then"] = yield from control(h, ADDR, get_desc(3, 0))     # a STALL clears
    out = run(image, addressed(script)).out
    assert out["x"] == reply and out["then"] == bytes((4, 3, 9, 4))


# ----------------------------------------------------------------------------- errors on the wire


def test_corrupt_setup_data_gets_no_handshake(image):
    good = get_desc(1, length=18)

    def script(h, r):
        for bad in (usb.data_packet("DATA0", good)[:-1] + [1 - usb.data_packet("DATA0", good)[-1]],
                    usb.data_packet("DATA0", good[:7]), usb.data_packet("DATA0", good + b"\0"),
                    corrupt(usb.data_packet("DATA0", good), 30)):
            yield from send(h, token("SETUP", ADDR, 0), "SETUP")
            yield from send(h, bad, "DATA0*")
            r.out.setdefault("replies", []).append((yield from listen(h)))
        r.out["d"] = yield from control(h, ADDR, good)
    out = run(image, addressed(script)).out
    assert out["replies"] == [None] * 4 and len(out["d"]) == 18


def test_corrupt_out_data_gets_no_handshake(image):
    """A status stage or an LED report with a bad CRC stays unacknowledged for retry."""
    def script(h, r):
        replies = []
        yield from setup_txn(h, ADDR, get_desc(3, 0))
        p = yield from in_txn(h, ADDR, 0)
        assert p.packet.name == "DATA1"
        for bits in (corrupt(usb.data_packet("DATA1", b""), 20),
                     corrupt(usb.data_packet("DATA1", b""), 31)):
            yield from send(h, token("OUT", ADDR, 0), "OUT")
            yield from send(h, bits, "DATA1*")
            replies.append((yield from listen(h)))
        st = yield from out_txn(h, ADDR, 0, b"", "DATA1")
        replies.append(st.packet.name)
        yield from setup_txn(h, ADDR, setup_bytes(0x21, 9, 0x0200, 0, 1))
        yield from send(h, token("OUT", ADDR, 0), "OUT")
        yield from send(h, corrupt(usb.data_packet("DATA1", b"\x02"), 18), "DATA1*")
        replies.append((yield from listen(h)))
        st = yield from out_txn(h, ADDR, 0, b"\x02", "DATA1")
        replies.append(st.packet.name)
        r.out["replies"] = replies
        r.out["zlp"] = yield from in_txn(h, ADDR, 0)
    out = run(image, addressed(script)).out
    assert out["replies"] == [None, None, "ACK", None, "ACK"]
    assert out["zlp"].packet.name == "DATA1" and out["zlp"].packet.body == b"\0\0"


@pytest.mark.parametrize("is_setup", [True, False])
def test_data_pid_and_dribble_at_eop(image, is_setup):
    """A bad PID spoils a good CRC. A stretched last bit preserves the packet (7.1.9.1)."""
    def script(h, r):
        yield from bus_reset(h, 1000)
        kind = "SETUP" if is_setup else "OUT"
        payload = get_desc(1, length=18) if is_setup else b""
        good = usb.data_packet("DATA0" if is_setup else "DATA1", payload)
        bad = usb.data_packet("DATA1", payload) if is_setup else corrupt(good, 15)
        yield from send(h, token(kind, 0, 0), kind)
        yield from send(h, bad, "bad DATA PID")
        rejected = yield from listen(h)
        yield from send(h, token(kind, 0, 0), kind)
        wave = usb.line(good)
        yield ("idle", h.p - 1)
        yield ("send", wave[:-3] + [wave[-4]] + wave[-3:])
        accepted = yield from listen(h)
        return rejected, accepted.packet.name if accepted else None

    assert run(image, script).host.result == (None, "ACK")


def test_corrupt_and_foreign_tokens_get_no_answer(image):
    def script(h, r):
        for bits in (corrupt(token("IN", ADDR, 0), 20),            # bad CRC-5
                     corrupt(token("IN", ADDR, 0), 13),            # bad PID check
                     token("IN", ADDR + 1, 0), token("IN", 0, 0),  # other devices
                     token("IN", ADDR, 2), token("OUT", ADDR, 1),  # endpoints we do not have
                     token("SETUP", ADDR, 1), token("SOF", 0x23, 0xB),
                     handshake("ACK"), handshake("NAK")):
            yield from send(h, bits, "x")
            r.out.setdefault("replies", []).append((yield from listen(h)))
        r.out["d"] = yield from control(h, ADDR, get_desc(1, length=18))
    out = run(image, addressed(script)).out
    assert out["replies"] == [None] * 10 and len(out["d"]) == 18


def test_lost_host_ack_in_a_data_stage(image):
    """The host's ACK is corrupted: the device sends the packet again with the same PID; the
    host, which has the data, discards the copy and acknowledges it (USB 2.0 8.6.4)."""
    def script(h, r):
        r_ = yield from setup_txn(h, ADDR, get_desc(1, length=18))
        assert r_.packet.name == "ACK"
        first = yield from in_txn(h, ADDR, 0, ack=False)
        yield from send(h, corrupt(handshake("ACK"), 12), "ACK*")
        again = None
        for _ in range(4):
            again = yield from in_txn(h, ADDR, 0)
            if again is not None:
                break
        assert (first.packet.name, again.packet.name) == ("DATA1", "DATA1")
        assert first.packet.body == again.packet.body
        nxt = yield from in_txn(h, ADDR, 0)
        assert nxt.packet.name == "DATA0"
        r.out["d"] = first.packet.body[:-2] + nxt.packet.body[:-2]
        last = yield from in_txn(h, ADDR, 0)
        r.out["d"] += last.packet.body[:-2]
        st = yield from out_txn(h, ADDR, 0, b"", "DATA1")
        assert st.packet.name == "ACK"
    assert len(run(image, addressed(script)).out["d"]) == 18


def test_unacknowledged_data_is_sent_again(image):
    """The host saw a bad packet and sends no ACK at all: the same packet comes again."""
    def script(h, r):
        yield from setup_txn(h, ADDR, get_desc(2, length=34))
        seen = []
        while len(seen) < 9:
            p = yield from in_txn(h, ADDR, 0, ack=len(seen) % 2 == 1)
            if p is not None and p.packet.name != "NAK":
                seen.append((p.packet.name, p.packet.body))
        assert [n for n, _ in seen] == ["DATA1", "DATA1", "DATA0", "DATA0", "DATA1", "DATA1",
                                        "DATA0", "DATA0", "DATA1"]
        assert all(seen[i] == seen[i + 1] for i in (0, 2, 4, 6))
        r.out["c"] = b"".join(b[:-2] for _, b in seen[1::2]) + seen[8][1][:-2]
        yield from out_txn(h, ADDR, 0, b"", "DATA1")
    assert len(run(image, addressed(script)).out["c"]) == 34


def test_set_address_waits_for_its_status_stage_ack(image):
    """The new address applies only once the status stage completes (9.4.6): with the
    host's ACK lost, the device stays at address 0 and answers the repeated IN."""
    def script(h, r):
        yield from bus_reset(h, 1000)
        yield from setup_txn(h, 0, setup_bytes(0, 5, ADDR, 0, 0))
        z = yield from in_txn(h, 0, 0, ack=False)
        assert z.packet.name == "DATA1" and z.packet.body == b"\0\0"
        yield ("idle", 400)
        z = yield from in_txn(h, 0, 0)
        assert z.packet.name == "DATA1"
        yield ("idle", 3000)
        old = yield from in_txn(h, 0, 0)
        r.out["old"] = old
        r.out["d"] = yield from control(h, ADDR, get_desc(1, length=18))
    out = run(image, script).out
    assert out["old"] is None and len(out["d"]) == 18


@pytest.mark.parametrize("wlength,packets", [(16, 2), (18, 3), (8, 1), (0, 0)])
def test_an_in_after_the_data_stage_is_naked(image, wlength, packets):
    """Once the data stage has sent wLength bytes (a short packet, or exactly wLength), the
    device NAKs until the next SETUP: no stray zero-length packet, no STALL."""
    def script(h, r):
        yield from setup_txn(h, ADDR, get_desc(1, length=wlength))
        got = []
        for i in range(packets):
            p = yield from in_txn(h, ADDR, 0)
            got.append((p.packet.name, len(p.packet.body) - 2))
        extra = []
        for _ in range(2 if wlength else 0):
            p = yield from in_txn(h, ADDR, 0)
            extra.append(p.packet.name)
        r.out["got"], r.out["extra"] = got, extra
        yield from (out_txn(h, ADDR, 0, b"", "DATA1") if wlength else in_txn(h, ADDR, 0))
        r.out["after"] = yield from in_txn(h, ADDR, 0)
    out = run(image, addressed(script)).out
    sizes = [min(8, wlength - 8 * i) for i in range(packets)]
    assert out["got"] == [(("DATA1", "DATA0")[i % 2], n) for i, n in enumerate(sizes)]
    assert out["extra"] == ["NAK"] * len(out["extra"]) and out["after"].packet.name == "NAK"


def test_set_configuration_with_no_report_staged(image):
    """Report 0 goes as DATA0; with nothing staged, SET_CONFIGURATION must still make the
    next report go as DATA0."""
    reports = [bytes((1, 0, 4, 0, 0, 0, 0, 0)), bytes((2, 0, 5, 0, 0, 0, 0, 0))]
    got: list[bytes] = []
    rng = random.Random(3)

    def script(h, r):
        yield from enumerate_device(h, r.out)
        yield from poll_reports(h, 1, rng, got)
        yield ("idle", 1000)
        yield from control(h, ADDR, setup_bytes(0, 9, 1, 0, 0))
        r.words += [int.from_bytes(reports[1][i:i + 4], "little") for i in (0, 4)]
        yield from poll_reports(h, 2, rng, got)              # a fresh poll: wants DATA0
    run(image, script, reports=reports[:1])
    assert got == reports


def test_a_new_setup_abandons_a_data_stage(image):
    def script(h, r):
        yield from setup_txn(h, ADDR, get_desc(2, length=34))
        p = yield from in_txn(h, ADDR, 0)
        assert p.packet.name == "DATA1"
        r.out["d"] = yield from control(h, ADDR, get_desc(1, length=18))
    assert len(run(image, addressed(script)).out["d"]) == 18


def test_status_stage_before_the_data_ends(image):
    """Windows asks for 64 bytes of the device descriptor, reads one packet, ends the
    transfer with the status stage, and resets."""
    def script(h, r):
        yield from bus_reset(h, 1000)
        yield from setup_txn(h, 0, get_desc(1, length=64))
        p = yield from in_txn(h, 0, 0)
        st = yield from out_txn(h, 0, 0, b"", "DATA1")
        r.out["first"], r.out["st"] = p.packet.body[:-2], st.packet.name
        yield from enumerate_device(h, r.out)
    out = run(image, script).out
    assert out["st"] == "ACK" and out["first"] == out["dev"][:8]
    check_descriptors(out)


# ----------------------------------------------------------------------------- bus reset


@pytest.mark.parametrize("where", ["after_setup", "mid_data", "before_status",
                                   "after_address", "configured"])
def test_bus_reset_anywhere_returns_to_address_zero(image, where):
    def script(h, r):
        yield from bus_reset(h, 1000)
        if where == "after_setup":
            yield from setup_txn(h, 0, get_desc(1, length=18))
        elif where == "mid_data":
            yield from setup_txn(h, 0, get_desc(1, length=18))
            yield from in_txn(h, 0, 0)
        elif where == "before_status":
            yield from setup_txn(h, 0, setup_bytes(0, 5, 9, 0, 0))   # SET_ADDRESS 9, no status
        else:
            yield from control(h, 0, setup_bytes(0, 5, 9, 0, 0))
            yield ("idle", 3000)
            if where == "configured":
                yield from control(h, 9, setup_bytes(0, 9, 1, 0, 0))
        yield ("idle", 200)
        yield from bus_reset(h, 1000)
        r.out["old"] = yield from in_txn(h, 9, 0)
        yield from enumerate_device(h, r.out)
    out = run(image, script).out
    assert out["old"] is None
    check_descriptors(out)


@pytest.mark.parametrize("ticks, kept", [(60, True), (61, False)])
def test_reset_detection_straddles_two_and_a_half_microseconds(image, ticks, kept):
    def script(h, r):
        yield from bus_reset(h, 1000)
        yield from control(h, 0, setup_bytes(0, 5, ADDR, 0, 0))
        yield ("idle", 3000)
        yield from bus_reset(h, ticks)
        yield ("idle", 1000)
        at_old = yield from in_txn(h, ADDR, 0)
        at_zero = yield from in_txn(h, 0, 0)
        return at_old is not None, at_zero is not None

    assert run(image, script).host.result == (kept, not kept)


def test_full_timing_enumeration(image):
    """Hub resets and recovery of 10 ms (7.1.7.5), 2 ms SET_ADDRESS recovery (9.2.6.3),
    keep-alives every millisecond while idle (7.1.7.6), and the report polled every 10 ms."""
    ms = 24_000

    def idle_ms(h, n):
        start = h._t
        for i in range(1, n + 1):
            yield from keep_alive(h)
            yield ("idle", start + i * ms - h._t)

    def script(h, r):
        yield from idle_ms(h, 2)
        yield from bus_reset(h, 10 * ms)
        yield from idle_ms(h, 10)
        r.out["dev64"] = yield from control(h, 0, get_desc(1, length=64))
        yield from bus_reset(h, 10 * ms)
        yield from idle_ms(h, 10)
        r.out["setaddr"] = yield from control(h, 0, setup_bytes(0, 5, ADDR, 0, 0))
        yield from idle_ms(h, 2)
        rest = {}
        yield from enumerate_tail(h, rest)
        r.out.update(rest)
        reps = []
        for _ in range(4):
            yield from idle_ms(h, 10)
            p = yield from in_txn(h, ADDR, 1)
            reps.append(p.packet.name if p else None)
        r.out["ep1"] = reps

    out = run(image, script, reports=[bytes((2, 0, 0x0B, 0, 0, 0, 0, 0)), bytes(8)],
              limit=2_500_000, record=False).out
    check_descriptors(out)
    assert out["ep1"] == ["DATA0", "DATA1", "NAK", "NAK"]


def enumerate_tail(h, out, addr=ADDR):
    out["dev"] = yield from control(h, addr, get_desc(1, length=18))
    out["cfg9"] = yield from control(h, addr, get_desc(2, length=9))
    out["cfg"] = yield from control(h, addr, get_desc(2, length=34))
    out["str0"] = yield from control(h, addr, get_desc(3, 0))
    out["str2"] = yield from control(h, addr, get_desc(3, 2, 0x0409))
    out["qual"] = yield from control(h, addr, get_desc(6, length=10))
    out["setcfg"] = yield from control(h, addr, setup_bytes(0, 9, 1, 0, 0))
    out["setidle"] = yield from control(h, addr, setup_bytes(0x21, 0x0A, 0, 0, 0))
    out["report"] = yield from control(h, addr, setup_bytes(0x81, 6, 0x2200, 0, 63 + 64))
    out["leds"] = yield from control(h, addr, setup_bytes(0x21, 9, 0x0200, 0, 1), out=b"\x01")


# ----------------------------------------------------------------------------- key reports


def poll_reports(h, n, rng, got, lose=0.0, corrupt_ack=0.0):
    """Poll endpoint 1 until n reports have arrived, as a host does: a report with the
    expected DATA PID is new, one with the other PID is a repeat (discarded, ACKed)."""
    want = "DATA0"
    while len(got) < n:
        roll = rng.random()
        p = yield from in_txn(h, ADDR, 1, ack=roll >= lose + corrupt_ack)
        if p is None:
            continue
        if p.packet.name == "NAK":
            yield ("idle", rng.randrange(50, 1500))
            continue
        assert p.packet.name in ("DATA0", "DATA1") and len(p.packet.body) == 10
        if roll < lose:
            continue                                     # the host saw an error: not taken
        if roll < lose + corrupt_ack:
            yield from send(h, corrupt(handshake("ACK"), 12), "ACK*")
        if p.packet.name == want:
            got.append(p.packet.body[:-2])
            want = "DATA1" if want == "DATA0" else "DATA0"


@pytest.mark.parametrize("seed", range(3))
def test_long_report_sequence_with_lost_handshakes(image, seed):
    rng = random.Random(100 + seed)
    reports = [bytes((rng.randrange(256), 0, *(rng.randrange(256) for _ in range(6))))
               for _ in range(40)]
    got: list[bytes] = []

    def script(h, r):
        yield from enumerate_device(h, r.out)
        yield from poll_reports(h, len(reports), rng, got, lose=0.15, corrupt_ack=0.15)
        p = yield from in_txn(h, ADDR, 1)
        if p.packet.name != "NAK":                    # the last ACK was lost: one repeat
            assert p.packet.body[:-2] == got[-1] and p.packet.name == ("DATA0", "DATA1")[
                len(got) % 2 == 0]
            p = yield from in_txn(h, ADDR, 1)
        for _ in range(3):
            assert p.packet.name == "NAK"
            p = yield from in_txn(h, ADDR, 1)
    run(image, script, reports=reports)
    assert got == reports


def test_reset_with_a_report_staged_restarts_at_data0(image):
    """Report 0 goes out as DATA0, so report 1 is staged as DATA1. A bus reset restarts
    the endpoint: report 1 must then go out as DATA0, or the host would drop it."""
    reports = [bytes((i, 0, 4 + i, 0, 0, 0, 0, 0)) for i in range(4)]
    got: list[bytes] = []
    rng = random.Random(1)

    def script(h, r):
        yield from enumerate_device(h, r.out)
        yield from poll_reports(h, 1, rng, got)            # report 0 as DATA0
        yield ("idle", 500)                                 # report 1 staged as DATA1
        yield from bus_reset(h, 1000)
        yield from enumerate_device(h, r.out)
        yield from poll_reports(h, 4, rng, got)             # DATA0 again first
    run(image, script, reports=reports)
    assert got == reports


@pytest.mark.parametrize("restart", [setup_bytes(0, 9, 1, 0, 0),          # SET_CONFIGURATION
                                     setup_bytes(0x02, 1, 0, 0x81, 0)])    # CLEAR_FEATURE(HALT)
def test_endpoint_1_restarts_at_data0(image, restart):
    """USB 2.0 9.4.5: both requests reset the endpoint's data toggle."""
    reports = [bytes((i, 0, 4 + i, 0, 0, 0, 0, 0)) for i in range(3)]
    got: list[bytes] = []
    rng = random.Random(2)

    def script(h, r):
        yield from enumerate_device(h, r.out)
        yield from poll_reports(h, 1, rng, got)
        yield ("idle", 500)
        yield from control(h, ADDR, restart)
        yield from poll_reports(h, 3, rng, got)
    run(image, script, reports=reports)
    assert got == reports


# ----------------------------------------------------------------------------- noise


@pytest.mark.parametrize("seed", range(3))
def test_glitches_between_transactions_do_no_harm(image, seed):
    """Short K and SE0 pulses on an idle bus (shorter than a reset): never a fault, never
    an answer, and the next transaction works. The host leaves 40 bit times after each."""
    rng = random.Random(seed)

    def noise(h):
        yield ("idle", 2 * h.p)
        for _ in range(rng.randrange(1, 4)):
            yield from pulse(h, rng.choice((usb.K, SE0)), rng.randrange(1, 50),
                             rng.randrange(1, 40))
        yield ("idle", 40 * h.p)

    def script(h, r):
        yield from bus_reset(h, 1000)
        yield from noise(h)
        yield from control(h, 0, setup_bytes(0, 5, ADDR, 0, 0))
        yield ("idle", 3000)
        for kind, n in ((1, 18), (2, 34), (3, 4), (2, 9)):
            yield from noise(h)
            r.out[(kind, n)] = yield from control(h, ADDR, get_desc(kind, length=n))
    out = run(image, script).out
    assert [len(v) for v in out.values()] == [18, 34, 4, 9]


def fuzz_packet(rng: random.Random) -> list[int]:
    """A packet a confused or hostile host might send: mostly ones the device answers."""
    k = rng.randrange(8)
    if k < 3:
        return token("IN", 0, rng.choice((0, 0, 1)))
    if k == 3:
        return token(rng.choice(("SETUP", "OUT")), 0, 0)
    if k == 4:
        return usb.data_packet(rng.choice(("DATA0", "DATA1")),
                               rng.choice((get_desc(1, length=18), get_desc(2, length=34),
                                           setup_bytes(0, 5, 0, 0, 0), b"\x01")))
    if k == 5:
        return handshake(rng.choice(("ACK", "NAK")))
    return corrupt(token("IN", 0, 0), rng.randrange(8, 32))


@pytest.mark.parametrize("seed", range(4))
def test_hostile_traffic_never_faults_the_device(image, seed):
    """Packets at random moments, gaps down to zero, over the device's own replies and its
    busy stretches. The device must never fault (a reply that would miss its slot is
    dropped, v1.4), and once the bus is sane again it must enumerate normally, with no reply
    dropped from then on."""
    rng = random.Random(1000 + seed)

    def script(h, r):
        yield from bus_reset(h, 1000)
        for _ in range(60):
            yield ("idle", rng.randrange(1, 40 * h.p))
            yield ("send", usb.line(fuzz_packet(rng)))
        yield ("idle", 6000)
        h.errors.clear()
        h.replies.clear()
        r.out["sane_from"] = r.m.now
        yield from enumerate_device(h, r.out)

    rr = Run(image, script, limit=3_000_000)
    drops = [c["t"] for c in rr.m.commits                # SENDs dropped (late: Z = 0)
             if c["insn"] >> 24 == 0x2D and c["outcome"] == "C" and c["post"]["z"] == 0]
    rr.check()
    check_descriptors(rr.out)
    assert all(t < rr.out["sane_from"] for t in drops), (drops, rr.out["sane_from"])


def test_host_errors_are_reported(image):
    """The harness itself: a host that expects a reply that never comes raises."""
    def script(h, r):
        yield from control(h, 7, get_desc(1, length=18))
    with pytest.raises(UsbError):
        Run(image, addressed(script))


# HID Usage Tables 1.5, section 10, written out again here for the decoder: the reports
# escapement_demo.key_reports builds must type the text back on a US layout.
US_KEYS = {**{0x04 + i: c for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")},
           **{0x1E + i: c for i, c in enumerate("1234567890")},
           0x28: "\n", 0x2C: " ", 0x2D: "-", 0x2E: "=", 0x33: ";", 0x36: ",", 0x37: ".",
           0x38: "/"}
US_SHIFT = {"1": "!", "9": "(", "0": ")", "-": "_", "=": "+", ";": ":", ",": "<", ".": ">",
            "/": "?"}


def typed(reports: list[bytes]) -> str:
    """What a host types from a report sequence: a key counts when it goes down."""
    out, down = [], set()
    for r in reports:
        keys = {k for k in r[2:] if k}
        for k in keys - down:
            c = US_KEYS[k]
            if r[0] & 0x22:                               # either shift
                c = US_SHIFT.get(c, c.upper())
            out.append(c)
        down = keys
    return "".join(out)


def test_the_demo_types_text_through_the_keyboard(image):
    """escapement_demo.prove() types its result through this firmware: the reports reach
    a USB host and type the text back, repeated characters included."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sw" / "rp2350"))
    import escapement_demo
    text = "Esc uart_tx: 0x09af, min lead 0:9 (cert 9), ok>\n"
    reports = escapement_demo.key_reports(text)
    got: list[bytes] = []

    def script(h, r):
        yield from enumerate_device(h, r.out)
        yield from poll_reports(h, len(reports), random.Random(7), got)
    run(image, script, reports=reports, limit=12_000_000)
    assert got == reports and typed(got) == text


def test_type_text_waits_for_mailbox_room():
    """type_text pushes each report as two little-endian words, only into a mailbox with
    room (STATUS rx_full), as the board's firmware context drains it."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sw" / "rp2350"))
    import escapement_demo

    class Host:
        def __init__(self):
            self.box, self.pushed = [], []

        def status(self):
            if len(self.box) == 2:
                self.pushed.append(self.box.pop(0))       # the firmware takes one word
                return {"rx_full": 0b10}
            return {"rx_full": 0}

        def mbx_push(self, ctx, w):
            assert ctx == 0 and len(self.box) < 2
            self.box.append(w)

    class Io:
        def sleep_ms(self, n):
            pass

    class B:
        host, io = Host(), Io()

    b = B()
    escapement_demo.type_text(b, "Ab")
    words = b.host.pushed + b.host.box
    assert words == [0x00040002, 0, 0, 0, 0x00050000, 0, 0, 0]
