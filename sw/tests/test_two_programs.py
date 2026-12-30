"""Two independently written programs as one pair (firmware/pairs): each against the page they share, both side by side with the
difference flag as the judge, and programs that break the page, which must raise it."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from escasm import assemble
from escert import analyse
from eschost.live import with_understudy
from esciss import Machine
from escmodels import Board, UartRx

PAIRS = Path(__file__).resolve().parents[2] / "firmware" / "pairs"
SRC = {k: (PAIRS / f"uart_slots_{k}.asm").read_text(encoding="utf-8") for k in "ab"}
CLOCKS = {10000: 4096, 25000: 4096, 45000: 4096, 45001: 8192, 50000: 8192}


def build(src, khz=25000, ctx=0):
    return assemble(f".equ CLK_KHZ, {khz}\n.equ CTX, {ctx}\n" + src)


def bit(khz):
    return (khz * 1000 + 57600) // 115200


@pytest.mark.parametrize("ctx", range(4))
@pytest.mark.parametrize("name", "ab")
def test_every_build_is_certified(name, ctx):
    for khz in (*CLOCKS, 12345, 33333, 40000):
        assert analyse(build(SRC[name], khz, ctx), ctx).status == "CHECKED", khz


@pytest.mark.parametrize("khz", CLOCKS)
@pytest.mark.parametrize("name", "ab")
def test_each_program_alone_moves_the_pin_on_the_ticks_of_the_page(name, khz):
    slot, b, ctx = CLOCKS[khz], bit(khz), {"a": 0, "b": 3}[name]
    m = Machine(build(SRC[name], khz, ctx))
    m.run(2 * slot + 200, stop_when_idle=False)
    m.host_rx_push(ctx, 0xFFFFFF00 | 0xAC)                                     # the upper bits are ignored
    m.run(2 * slot, stop_when_idle=False)
    v = [(p["uio_out"] & 1 if p["uio_oe"] & 1 else None) for p in m.pins]
    first = next(t for t, x in enumerate(v) if x is not None)
    assert first in (slot, 2 * slot) and v[first:3 * slot + 128] == [1] * (3 * slot + 128 - first)
    frame = [0, *(0xAC >> i & 1 for i in range(8)), 1]
    assert v[3 * slot + 128:3 * slot + 128 + 10 * b] == [x for x in frame for _ in range(b)]
    assert set(v[3 * slot + 128 + 10 * b:]) == {1} and not m.ff.valid


def pair(lead, under, seed, khz=25000, words=6, act=None):
    """Random words, half of them within a few ticks of the tick at which a slot decides; act(machine, tick) as the host.
    (machine, receiver, bytes sent, the first tick at which the flag was up)."""
    r, slot = random.Random(seed), CLOCKS[khz]
    rx = UartRx(0, bit(khz))
    m = Machine(with_understudy(build(lead, khz), 1, build(under, khz)), board=Board(rx), record=False)
    at, todo = 2 * slot + 300, []
    for _ in range(words):
        at = (at // slot + r.randint(1, 2)) * slot + r.randint(-12, 16) if r.random() < .5 else at + r.randint(400, slot)
        todo.append((at, r.getrandbits(32)))
    sent, flag = [], None
    while m.now < at + 4 * slot:
        near = todo and todo[0][0] - m.now < 8
        m.run(1 if near else 8, stop_when_idle=False)
        if m.now <= 2 * slot + 64:
            m.differ[0] = False                                                # the host clears it once both have begun
        elif m.differ[0] and flag is None:
            flag = m.now
        if act:
            act(m)
        if todo and m.now >= todo[0][0] and len(m.front(0).rx) < 2:
            m.host_rx_push(0, todo[0][1])
            sent.append(todo.pop(0)[1] & 255)
    return m, rx, sent, flag


@pytest.mark.parametrize("khz", [25000, 50000])
@pytest.mark.parametrize("lead, under", ["ab", "ba"])
def test_the_two_agree_on_every_tick(lead, under, khz):
    for seed in range(3):
        m, rx, sent, flag = pair(SRC[lead], SRC[under], seed, khz)
        assert rx.bytes == sent and len(sent) == 6 and flag is None, (seed, flag)
        assert not rx.violations and not m.ff.valid


BREAKS = {
    "a bit one tick long": ("ADDT  BIT\n    DJNZ", "ADDT  BIT + 1\n    DJNZ"),
    "the start bit one tick late": ("ADDT  127\n    EMIT", "ADDT  128\n    EMIT"),
    "most significant bit first": ("EMITX P_TX, LSB, P_TX", "EMITX P_TX, MSB, P_TX"),
    "the grid three ticks late": ("SLOT + 4 - PHASE - 1 ", "SLOT + 4 - CTX - 1 "),     # as program A had it until B ran beside it
}


@pytest.mark.parametrize("what", BREAKS)
def test_a_program_that_breaks_the_page_raises_the_flag(what):
    old, new = BREAKS[what]
    assert SRC["a"].count(old) == 1
    bad = SRC["a"].replace(old, new)
    assert pair(bad, bad, 1)[3] is None                                        # a copy of itself does not notice
    for lead, under in ((bad, SRC["b"]), (SRC["b"], bad)):
        assert pair(lead, under, 1)[3] is not None


# before the start bit it goes through the byte's ones, 16 ticks each: with six ones or more the start bit is late, and the chip stops it
SLOW = SRC["a"].replace("    ADDT  127\n", "    MOV   r1, r0\n    SHL   r1, 24\n    MOVI  r2, 1\nones:\n    MOV   r3, r1\n"
                        "    SUB   r3, r2\n    AND   r1, r3\n    JNZ   ones\n    ADDT  127\n")


def test_a_program_that_stops_on_some_bytes_loses_none_beside_the_other():
    assert SLOW != SRC["a"] and analyse(build(SLOW), 0).status != "CHECKED"
    m, rx, sent, _ = pair(SLOW, SRC["b"], 10, words=8)
    assert any(bin(b).count("1") >= 6 for b in sent) and m.ff.valid and m.driver[0] == 1
    assert rx.bytes == sent
    alone = pair(SLOW, SRC["b"], 10, words=8, act=lambda m: m.host_ctx_stop(2) if m.live[1] and m.now > 8300 else None)
    assert alone[1].bytes != sent[:len(alone[1].bytes)] or len(alone[1].bytes) < len(sent)     # to compare: the second one switched off
