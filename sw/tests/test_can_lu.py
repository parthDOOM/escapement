"""firmware/can_tx_lu.asm: CAN 2.0A at 1 Mbit/s on the line unit (v1.6), against the CAN
bus model of escmodels (it destuffs, checks the CRC-15 and acknowledges), at 40 MHz."""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from escasm import assemble
from escmodels import Board, CanBus, CanNode, encode_frame
from escmodels.board import Device
from esciss import Machine

FW = Path(__file__).resolve().parents[2] / "firmware"
KHZ, BIT = 40000, 40                          # 1 Mbit/s: 40 ticks a bit
FRAMES = [(0x123, 2, 0xDEAD0000, 0), (0x7FF, 8, 0x01234567, 0x89ABCDEF), (0x000, 0, 0, 0),
          (0x555, 5, 0xCAFEF00D, 0x5A000000)]


class Competitor(Device):
    """Another node: pulls the bus dominant during [t0, t1) (it wins arbitration there)."""

    def __init__(self, rx: int, t0: int, t1: int):
        self.rx, self.t0, self.t1 = rx, t0, t1

    def step(self, t, bus):
        return ((1 << self.rx) if self.t0 <= t < self.t1 else 0), 0


def run(frames, ack=True, extra=()):
    bus = CanBus(0, 1, BIT, ack=ack)
    m = Machine(assemble(f'.equ can_tx_lu.CLK_KHZ, {KHZ}\n.include "can_tx_lu.asm"\n',
                         base_dir=FW), board=Board(bus, *extra))
    out = []
    m.run(15 * BIT, stop_when_idle=False)       # the bus idle (11 recessive bits) first
    for ident, dlc, d03, d47 in frames:
        for w in ((ident << 16) | dlc, d03, d47):
            while len(m.ctx[0].rx) >= 2:
                m.run(50, stop_when_idle=False)
            m.host_rx_push(0, w)
            m.run(1, stop_when_idle=False)
        while not m.ctx[0].tx:
            m.run(100, stop_when_idle=False)
        out.append(m.host_tx_pop(0))
        m.run(20 * BIT, stop_when_idle=False)
    return m, bus, out


def want(ident, dlc, d03, d47):
    data = (d03.to_bytes(4, "big") + d47.to_bytes(4, "big"))[:min(dlc, 8)]
    return ident, dlc, list(data)


def test_frames_at_1_mbit_are_received_and_acknowledged():
    m, bus, acks = run(FRAMES)
    got = [(f["id"], f["dlc"], f["data"]) for f in bus.frames]
    assert got == [want(*f) for f in FRAMES] and not bus.violations, bus.violations
    assert all(f["crc_ok"] for f in bus.frames)
    assert acks == [1] * len(FRAMES) and not m.ff.valid


def test_no_acknowledgement_is_reported():
    m, bus, acks = run(FRAMES[:2], ack=False)
    assert acks == [0, 0] and len(bus.frames) == 2


def test_lost_arbitration_sends_the_frame_again_after_11_recessive_bits():
    """A node holding the bus dominant during one bit of the identifier wins arbitration:
    the line unit's monitor stops the frame there, and the firmware sends it again once
    the bus has been recessive for 11 bit times."""
    m0, _, _ = run(FRAMES[:1])
    # where the first frame starts with no competitor: the first TXD edge after CONFIG
    lv = [p["uio_out"] & 1 for p in m0.pins]
    t_sof = next(t for t in range(1, len(lv)) if lv[t] == 0 and lv[t - 1] == 1)
    t_bit = t_sof + 3 * BIT + BIT // 2                              # inside identifier bit 2
    comp = Competitor(1, t_bit - BIT // 2, t_bit + BIT // 2)
    m, bus, acks = run(FRAMES[:1], extra=(comp,))
    lv = [p["uio_out"] & 1 for p in m.pins]
    sofs = [t for t in range(1, len(lv)) if lv[t] == 0 and lv[t - 1] == 1]
    assert len(sofs) >= 2 and sofs[1] - t_sof >= 11 * BIT             # sent again, after idle
    assert [(f["id"], f["dlc"], f["data"]) for f in bus.frames if f["crc_ok"]][-1] == want(*FRAMES[0])
    assert acks == [1] and not m.ff.valid
    # the cut first frame may leave the bus model a complaint; the frame sent again none
    resent = [v for v in bus.violations if int(v.split(":")[0][2:]) >= sofs[1]]
    assert not resent, bus.violations


@pytest.mark.parametrize("bit,ack", [(0, True), (1, True), (2, True), (5, True), (8, True), (2, False), (8, False)])
def test_a_frame_that_a_node_rejects_is_sent_again(bit, ack):
    """A node signals an error: six dominant bits that begin with the ACK slot (after a fault in the CRC delimiter) or up to the
    last bit of the end of frame, whether another node acknowledged or not. The frame goes again, and the host hears of it once."""
    lv = [p["uio_out"] & 1 for p in run(FRAMES[:1])[0].pins]
    sof = next(t for t in range(1, len(lv)) if lv[t] == 0 and lv[t - 1] == 1)
    slot = sof + (len(encode_frame(0x123, b"\xde\xad")) - 9) * BIT         # (after the ACK slot: its delimiter, seven bits)
    m, bus, acks = run(FRAMES[:1], ack, extra=(Competitor(1, slot + bit * BIT, slot + (bit + 6) * BIT),))
    lv = [p["uio_out"] & 1 for p in m.pins]
    again = next(t for t in range(slot, len(lv)) if lv[t] == 0 and lv[t - 1] == 1)
    assert again - (slot + (bit + 6) * BIT) in range(11 * BIT, 11 * BIT + 8)
    assert [(f["id"], f["dlc"], f["data"]) for f in bus.frames if f["crc_ok"]][-1] == want(*FRAMES[0])
    assert acks == [int(ack)] and not m.ff.valid


@pytest.mark.parametrize("late", [(0, 0), (2, 3)])          # the transceivers' delay, 0 and 200 ns
@pytest.mark.parametrize("kbps,gap", [(1000, 0), (1000, 37), (1000, 1500), (500, 0), (500, 1500), (250, 0)])
def test_shares_the_bus_with_another_sender(kbps, gap, late):
    """Another node sends as often as the bus allows, or with pauses, while the chip sends too: no frame of either is
    disturbed, none is lost, repeated or out of order, and the identifiers decide when both start in one bit."""
    r, n, bit = random.Random(kbps + gap), 5, 25000 // kbps
    data = lambda: bytes(r.randrange(256) for _ in range(r.randrange(9)))
    theirs, ours = ([(r.randrange(0x7FF), data(), False) for _ in range(n)] for _ in range(2))
    node = CanNode(0, 1, bit, theirs, gap=gap, late=late)
    m = Machine(assemble(f'.equ can_tx_lu.KBPS, {kbps}\n.include "can_tx_lu.asm"\n', base_dir=FW), board=Board(node))
    m.run(15 * bit, stop_when_idle=False)
    words = [w for i, d, _ in ours for w in (i << 16 | len(d), *(int.from_bytes(d.ljust(8, b"\0")[k:k + 4], "big") for k in (0, 4)))]
    acks = []
    for _ in range(2 * n * 150 * bit // 20):
        if words and len(m.ctx[0].rx) < 2:
            m.host_rx_push(0, words.pop(0))
        m.run(20, stop_when_idle=False)
        if m.ctx[0].tx:
            acks.append(m.host_tx_pop(0))
        if len(acks) == n and not node.todo:
            break
    m.run(12 * bit, stop_when_idle=False)
    assert not node.violations and not node.bit_errors and not m.ff.valid, node.violations
    assert [(f["id"], bytes(f["data"])) for f in node.frames] == [(i, d) for i, d, _ in ours] and acks == [1] * n
    assert [(f["id"], bytes(f["data"])) for f in node.sent] == [(i, d) for i, d, _ in theirs]


class Others(Device):
    """Several nodes on the chip's bus: each sees the chip and the other nodes, a tick late."""

    def __init__(self, *nodes):
        self.nodes = nodes

    def step(self, t, bus):
        pulls = [n.pulls for n in self.nodes]
        for k, n in enumerate(self.nodes):
            n.step(t, bus & ~1 if any(pulls[:k] + pulls[k + 1:]) else bus)
        return (0 if bus & 1 and not any(n.pulls for n in self.nodes) else 2), 0


@pytest.mark.parametrize("kbps", [1000, 500])
def test_shares_the_bus_with_two_other_senders(kbps):
    """Three senders with random identifiers, each with its next frame waiting: every frame of each arrives at both other
    nodes, once and in order. On the bench this is canshare (fpga/esp32)."""
    r, n, bit = random.Random(kbps), 6, 25000 // kbps
    data = lambda: bytes(r.randrange(256) for _ in range(r.randrange(9)))
    low, ours, high = ([(3 * r.randrange(0x2A0) + k, data(), False) for _ in range(n)] for k in range(3))
    a, b = CanNode(0, 1, bit, low), CanNode(0, 1, bit, high)
    m = Machine(assemble(f'.equ can_tx_lu.KBPS, {kbps}\n.include "can_tx_lu.asm"\n', base_dir=FW), board=Board(Others(a, b)))
    m.run(15 * bit, stop_when_idle=False)
    words = [w for i, d, _ in ours for w in (i << 16 | len(d), *(int.from_bytes(d.ljust(8, b"\0")[k:k + 4], "big") for k in (0, 4)))]
    acks = []
    for _ in range(4 * n * 150 * bit // 20):
        if words and len(m.ctx[0].rx) < 2:
            m.host_rx_push(0, words.pop(0))
        m.run(20, stop_when_idle=False)
        if m.ctx[0].tx:
            acks.append(m.host_tx_pop(0))
        if len(acks) == n and not a.todo and not b.todo:
            break
    m.run(12 * bit, stop_when_idle=False)
    assert not a.violations + b.violations and not a.bit_errors + b.bit_errors and not m.ff.valid
    assert acks == [1] * n and a.lost and b.lost                                       # they did contend
    of = lambda frames, k: [(f["id"], bytes(f["data"])) for f in frames if f["id"] % 3 == k]
    want = [[(i, d) for i, d, _ in x] for x in (low, ours, high)]
    assert [of(a.sent, 0), of(a.frames, 1), of(a.frames, 2)] == want == [of(b.frames, 0), of(b.frames, 1), of(b.sent, 2)]


@pytest.mark.parametrize("chip,other", [(0x123, 0x0F3), (0x0F3, 0x123), (0x400, 0x3FF), (0x3FF, 0x400)])
def test_the_lower_identifier_goes_first(chip, other):
    """Both wait for the end of one frame and start in the same bit: the lower identifier's frame comes first and whole."""
    node = CanNode(0, 1, 25, [(0x050, bytes(8), False), (other, b"\x5a", False)])
    m = Machine(assemble('.include "can_tx_lu.asm"\n', base_dir=FW), board=Board(node))
    m.run(40 * 25, stop_when_idle=False)                     # inside the other node's first frame
    assert node._out is not None
    for w in (chip << 16 | 1, 0xA5000000, 0):
        while len(m.ctx[0].rx) >= 2:
            m.run(20, stop_when_idle=False)
        m.host_rx_push(0, w)
        m.run(1, stop_when_idle=False)
    first = None
    for _ in range(400):
        m.run(25, stop_when_idle=False)
        if first is None and (node.frames or len(node.sent) == 2):
            first = "chip" if node.frames else "other"
    assert first == ("chip" if chip < other else "other") and not node.violations
    assert node.both == (chip < other) and len(node.sent) == 2 and [f["id"] for f in node.frames] == [chip]
    assert m.host_tx_pop(0) == 1


def test_the_model_sees_a_sender_that_does_not_wait():
    """The control: the program without its wait, as it was, breaks into the other node's frame."""
    text = (FW / "can_tx_lu.asm").read_text(encoding="utf-8")
    assert text.count("    JZ    busy ") == 1
    node = CanNode(0, 1, 25, [(0x050, bytes(8), False)])
    m = Machine(assemble(text.replace("    JZ    busy ", "    NOP        ").replace("ADDT  IDLE - LAG - LOOK", "ADDT  64"), base_dir=FW), board=Board(node))
    m.run(40 * 25, stop_when_idle=False)
    for w in (0x123 << 16, 0, 0):
        while len(m.ctx[0].rx) >= 2:
            m.run(20, stop_when_idle=False)
        m.host_rx_push(0, w)
        m.run(1, stop_when_idle=False)
    m.run(200 * 25, stop_when_idle=False)
    assert node.violations
