"""The 10BASE-T receiver on the ISS at 50 MHz.

EthSource sends frames with relative clock offsets of 100 or 200 ppm in either
direction and moves each edge by up to 10 ns. The tests compare the captures byte
for byte and check the FCS verdict against zlib. A single-edge control shows the
effect of the falling-edge sample on jitter tolerance.
"""

from __future__ import annotations

import random
import zlib
from pathlib import Path

import pytest
from escasm import AsmError, assemble
from escmodels import Board, EthSource, HostScript, wire_bits
from esciss import Machine

FW = Path(__file__).resolve().parents[2] / "firmware"
RXP = 2
BIT_HT = 10                                    # 100 ns at 50 MHz, in half ticks


def image(both: int = 1):
    return assemble(f".equ eth_rx.BOTH, {both}\n" + '.include "eth_rx.asm"\n',
                    base_dir=FW, name="eth_rx.asm")


def frames(seed: int = 1) -> list[bytes]:
    rng = random.Random(seed)
    def body(n):
        return (bytes.fromhex("ffffffffffff 020000000001 0800")
                + bytes(rng.randrange(256) for _ in range(n - 14)))
    return [body(60), body(300), body(880)]


def receive(plays, both=1, ppm=0.0, jitter=0.0, seed=1, gap=4000):
    """Runs eth_rx against `plays` (a list of wire bit lists), one after another with
    `gap` ticks between; returns the host's receptions as (header, bytes)."""
    sched, t = [], 2000
    for bits in plays:
        sched.append((t, bits))
        t += len(bits) * BIT_HT // 2 + gap
    src = EthSource(RXP, sched, BIT_HT, ppm=ppm, jitter=jitter, seed=seed)
    host = HostScript([], drain=[0], poll=4)
    m = Machine(image(both), board=Board(src, host), half=src.half)
    host.machine = m
    m.run(t + 8000, stop_when_idle=False)          # (and the host drains the last frame)
    words, out = host.received[0], []
    while words:
        h = words.pop(0)
        n = ((h & 0x3FFF) + 31) // 32
        data = b"".join(w.to_bytes(4, "little") for w in words[:n])
        del words[:n]
        out.append((h, data[:(h & 0x3FFF) // 8]))
    return out


def good(h):
    return h >> 31 == 1


# 802.3 lets each station be 100 ppm off, so two stations can be 200 ppm apart: the chip on a
# demo board whose clock runs high (Tiny Tapeout measured one at +92 ppm) receiving from a
# link partner that runs low. The decoder resynchronises at every cell boundary, so the
# offset only walks the edges through the tick, as 100 ppm does.
@pytest.mark.parametrize("ppm", [100.0, -100.0, 200.0, -200.0])
def test_eth_rx_frames_with_offset_and_jitter(ppm):
    fs = frames()
    bad = bytearray(fs[1])
    bad[40] ^= 0x10                              # one bit flipped after the FCS was made
    plays = [wire_bits(f) for f in fs]
    plays.insert(2, wire_bits(fs[1])[:64] + wire_bits(bytes(bad), fcs=False)[64:]
                 + wire_bits(fs[1])[-32:])       # the frame with the original FCS
    got = receive(plays, ppm=ppm, jitter=1.0)
    assert len(got) == 4
    for (h, data), f in zip([got[0], got[1], got[3]], fs):
        assert good(h) and (h >> 28) & 7 == 0, hex(h)
        assert (h & 0x3FFF) == 8 * (len(f) + 4)
        assert data == f + zlib.crc32(f).to_bytes(4, "little")
    h, data = got[2]
    assert not good(h) and (h & 0x3FFF) == 8 * 304 and data[:300] == bytes(bad)


def test_eth_rx_a_frame_over_the_buffer_is_cut_and_flagged():
    big = frames()[2] + bytes(range(100))        # 980 bytes: more than the 896-byte buffer
    (h, data), = receive([wire_bits(big)])
    assert (h >> 28) & 7 == 4 and not good(h)    # FULL
    assert (h & 0x3FFF) == 8 * 896 and data == big[:896]


def test_eth_rx_one_sample_a_tick_is_not_enough_for_the_jitter():
    plays = [wire_bits(f) for f in frames(2)]
    # a transmitter's clock is never locked to the chip's: the offset walks each edge
    # through every phase of the tick, the worst one included
    clean = receive(plays, both=0, ppm=100.0)
    assert [good(h) for h, _ in clean] == [True] * 3          # no jitter: it decodes
    jittered = receive(plays, both=0, ppm=100.0, jitter=1.0, seed=3)
    assert sum(good(h) for h, _ in jittered) < 3               # boundaries past the mask
    assert [good(h) for h, _ in receive(plays, both=1, ppm=100.0, jitter=1.0, seed=3)] == [True] * 3


def test_the_cosim_case_needs_the_falling_edge_sample():
    """test/cosim/fw_cases.py case_eth_rx's frames and seed: they decode with the half-tick
    sample and not without it (the falling-edge sample taken equal to the rising one, as a
    core that ignored pin_h would see), so the whole-chip case checks pin_h, not just the
    decoder."""
    head = bytes.fromhex("ffffffffffff 020000000001 0800")
    fa, fl = head + bytes(range(46)), head + bytes((i * 37) & 0xFF for i in range(386))
    sched, t = [], 1500
    for f in (fa, fl):
        bits = wire_bits(f)
        sched.append((t, bits))
        t += len(bits) * 5 + 2500
    verdicts = []
    for blind in (False, True):
        src = EthSource(RXP, sched, BIT_HT, ppm=100.0, jitter=1.0, seed=7)
        host = HostScript([], drain=[0], poll=4)
        m = Machine(image(1), board=Board(src, host),
                    half=(lambda t, b, c: c) if blind else src.half)
        host.machine = m
        m.run(t + 3000, stop_when_idle=False)
        w, v = list(host.received[0]), []
        while w:
            h = w.pop(0)
            del w[:((h & 0x3FFF) + 31) // 32]
            v.append(h >> 31)
        verdicts.append(v)
    assert verdicts == [[1, 1], [1, 0]]


@pytest.mark.parametrize("skipped", [0, 5, 7])
def test_eth_rx_keeps_lock_after_preamble_loss_at_the_minimum_gap(skipped):
    """Loss of initial preamble bits (14.2.1.1–2) leaves the SFD intact."""
    frame = frames()[0]
    bits = wire_bits(frame)
    # A 96-bit MAC gap starts when the first FCS ends, before its TP_IDL releases.
    got = receive([bits[skipped:], bits[skipped:]], jitter=1, gap=480)
    expected = frame + zlib.crc32(frame).to_bytes(4, "little")
    assert len(got) == 2 and all(good(h) and data == expected for h, data in got)


@pytest.mark.parametrize("khz, both", [(10000, 1), (20000, 1), (30000, 1), (40000, 2)])
def test_eth_rx_refuses_unrated_sampling(khz, both):
    with pytest.raises(AsmError, match="rated|BOTH selects"):
        assemble(f".equ eth_rx.CLK_KHZ, {khz}\n.equ eth_rx.BOTH, {both}\n"
                 '.include "eth_rx.asm"\n', base_dir=FW)


@pytest.mark.parametrize("khz, both, ns, over", [(50000, 1, 10.0, 11.5), (50000, 0, 5.0, 10.0), (40000, 1, 6.2, 9.0)])
def test_eth_rx_takes_every_edge_moved_by_its_mask(khz, both, ns, over):
    """docs/19-LINE-UNIT.md, Receiving: how far any edge may be from its place, and frames lost beyond it."""
    half = 5e5 / khz                                           # half a tick in ns
    body, bits = frames()[0], wire_bits(frames()[0])
    img = assemble(f".equ eth_rx.BOTH, {both}\n.equ eth_rx.CLK_KHZ, {khz}\n.include \"eth_rx.asm\"\n",
                   base_dir=FW, name="eth_rx.asm")

    def count(moved):
        ht, n = 100 / half, 0
        for ppm in (-200, 37, 200):
            sched = [(2000 + k * int(len(bits) * ht / 2 + 4000), bits) for k in range(3)]
            src = EthSource(RXP, sched, ht, ppm=ppm, jitter=moved / half, seed=ppm)
            host = HostScript([], drain=[0], poll=4)
            m = Machine(img, board=Board(src, host), half=src.half)
            host.machine = m
            m.run(sched[-1][0] + int(len(bits) * ht / 2) + 8000, stop_when_idle=False)
            words = host.received[0]
            while words:
                h, k = words[0], 1 + ((words[0] & 0x3FFF) + 31) // 32
                n += h >> 31 and b"".join(w.to_bytes(4, "little") for w in words[1:k])[:60] == body
                del words[:k]
        return n

    assert count(ns) == 9 and count(over) < 9
