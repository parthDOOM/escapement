"""Pallet, the link of firmware/pallet: its two ends against the page of rules, each alone and both on one wire. The same on the RTL
of two complete chips, at length, is test/pallet/run.py."""

import random
from pathlib import Path

import pytest

from escasm import assemble_file, paged, understudy
from escert import certify
from esciss import Machine

FW = Path(__file__).resolve().parents[2] / "firmware" / "pallet"
BEAT, FRAME = 750, 256


def image(name: str):
    return assemble_file(FW / f"{name}.asm")


def frame(word: int, spoil: int = 0) -> list[int]:
    """The levels of a frame, one a tick, from pallet.md."""
    bits = [w >> i & 1 for w in (0x55, 0xD5) for i in range(8)] + [word >> i & 1 for i in range(32)]
    crc = 0xFFFF
    for b in bits[16:]:
        crc = (crc << 1 & 0xFFFF) ^ (0x1021 if (crc >> 15) ^ b else 0)
    bits += [(crc ^ spoil) >> i & 1 for i in reversed(range(16))]
    return [level for b in bits for level in (1 - b, 1 - b, b, b)]


class End:
    """One program on the simulator, a board that plays `wire` (tick: level) to it, and what it drives."""
    def __init__(self, im, wire=None):
        self.wire, self.sent, self.pins = wire or {}, {}, []
        self.m = Machine(im, board=self.board, record=False)

    def board(self, t, out, oe):
        if oe & 1:
            self.sent[t] = out & 1
        if not self.pins or self.pins[-1][1:] != (out & oe & 0xFE, oe & 0xFE):
            self.pins.append((t, out & oe & 0xFE, oe & 0xFE))
        return 0xFE | (out & 1 if oe & 1 else self.wire.get(t, 1))

    def frames(self) -> list[tuple[int, list[int]]]:
        starts = [t for t in self.sent if t - 1 not in self.sent]
        return [(t, [self.sent[t + i] for i in range(FRAME)]) for t in starts if t + FRAME - 1 in self.sent]


def test_every_program_is_certified_alone_and_with_its_second_copy():
    for name in ("controller", "node", "law", "motor"):
        assert [c.status for c in certify(image(name))] == ["CHECKED"], name
    for im in (paged({0: understudy(image("controller")), 1: understudy(image("law"))}), paged({0: understudy(image("node")), 1: image("motor")})):
        certs = certify(im)
        assert all(c.status == "CHECKED" and "MAY DROP" not in str(c) for c in certs), [str(c) for c in certs]


def test_the_controller_keeps_its_beat_through_noise():
    r = random.Random(1)
    e = End(image("controller"), {t: r.getrandbits(1) for t in range(3000, 9000)})
    e.m.tape[0] = 0x1234ABCD
    e.m.run(12000, stop_when_idle=False)
    f = e.frames()
    assert len(f) >= 13 and not e.m.ff.valid
    assert {b[0] - a[0] for a, b in zip(f, f[1:])} == {BEAT}
    assert all(x[1] == frame(0x1234ABCD) for x in f)


@pytest.mark.parametrize("second", [False, True])
def test_the_far_end_answers_on_time_and_lets_go_in_a_silence(second):
    """Good, damaged, good, a silence of five beats, good again."""
    beats, wire = {0: (0xA2000001, 0), 1: (0x5C000002, 4), 2: (0x5C000003, 0), 8: (0xFE000004, 0)}, {}
    for k, (word, spoil) in beats.items():
        wire |= {1000 + k * BEAT + i: v for i, v in enumerate(frame(word, spoil))}
    im = image("node")
    e = End(understudy(im) if second else im, wire)
    e.m.tape[0] = 0x00C0FFEE
    e.m.run(1000 + 10 * BEAT, stop_when_idle=False)
    ends = [1000 + k * BEAT + FRAME for k in (0, 2, 8)]                 # of the commands that count
    f = e.frames()
    assert not e.m.ff.valid and e.m.tape[0x14] == 3 and e.m.tape[0x15] == 1
    assert [x[1] for x in f] == [frame(0x00C0FFEE)] * 3
    assert all(108 <= t - end <= 111 for (t, _), end in zip(f, ends)), [t - end for (t, _), end in zip(f, ends)]      # 2.19 us +- 30 ns
    set_at = [p for p in e.pins if p[2]]
    assert [p[1] for p in set_at] == [0xA2, 0x5C, 0xFE] and all(88 <= p[0] - end <= 91 for p, end in zip(set_at, ends))
    gone = next(p[0] for p in e.pins if p[0] > ends[1] + 100 and not p[2])
    assert 3000 <= gone - ends[1] <= 3050                               # 60 us, and up to 1 us


def test_a_damaged_frame_does_not_hold_the_pins():
    wire = {}
    for k in range(9):
        wire |= {1000 + k * BEAT + i: v for i, v in enumerate(frame(0xAA000000 + k, 0 if k < 2 else 1))}
    e = End(image("node"), wire)
    e.m.run(1000 + 9 * BEAT, stop_when_idle=False)
    end = 1000 + BEAT + FRAME
    assert e.m.tape[0x14] == 2 and e.m.tape[0x15] >= 6 and len(e.frames()) == 2
    assert [3000 <= p[0] - end <= 3050 for p in e.pins if p[0] > end + 200 and not p[2]] == [True]


def test_two_chips_on_one_wire_and_a_stop_in_each():
    """The regulator turns the motor over the wire; the copies that drive stop in the middle. Tick for tick the far end sees the same."""
    def play(stops):
        ims = (paged({0: understudy(image("controller")), 1: understudy(image("law"))}), paged({0: understudy(image("node")), 1: image("motor")}))
        a, b = (End(im) for im in ims)
        level = [1, 1]
        speeds, seen = [], 0
        for e, k in ((a, 0), (b, 1)):
            def board(t, out, oe, e=e, k=k):
                level[k] = out & 1 if oe & 1 else 1
                return e.board(t, out, oe) & (0xFE | level[1 - k])
            e.m.board = board
        a.m.host_rx_push(2, 30000)
        for t in range(16 * BEAT):
            a.m.run(1, stop_when_idle=False)
            b.m.run(1, stop_when_idle=False)
            for e, ctx in stops.get(t, ()):
                (a, b)[e].m.host_ctx_stop(1 << ctx)
            if a.m.tape[0x11] != seen:
                seen = a.m.tape[0x11]
                speeds.append(a.m.tape[0x10] & 0xFFFF)
        assert not a.m.ff.valid and not b.m.ff.valid
        return speeds, b.pins
    calm = play({})
    assert calm[0][-1] > 3000 and len(calm[0]) >= 13
    t = 9 * BEAT
    assert play({t: [(0, 0)], t + 400: [(1, 0)], t + 900: [(0, 2)]}) == calm


def law_alone(ref: int, speed: int, total: int, beats: int = 3):
    """The regulator without a link: (its integral, the last word it sends) after some beats with the same speed."""
    m = Machine(image("law"), record=False)
    m.tape[0x18], m.tape[0x10], m.tape[0x19] = ref, speed, total & 0xFFFFFFFF
    m.run(100, stop_when_idle=False)
    for k in range(beats):
        m.tape[0x11] = m.now
        m.run(BEAT + 300, stop_when_idle=False)
    return m.tape[0x19], m.tape[0]


def test_the_regulators_sum_stays_when_the_drive_is_at_a_limit():
    top = 1 << 24
    assert law_alone(60000, 0, top) == (top, 0xFFFF | 3 << 16 | 1 << 25 | 63 << 26)           # held high: the sum stays
    low = -(1 << 23)
    assert law_alone(0, 60000, low) == (low & 0xFFFFFFFF, 3 << 16 | 1 << 25)                  # held low
    assert law_alone(1000, 900, 6400)[0] == 6700                                             # between: 100 a beat
    assert law_alone(1000, 900, 6400)[1] & 0xFFFF == 200 + (6700 >> 6)


def test_both_copies_of_the_regulator_reach_their_wait_in_time():
    """Else they do not start a beat's work on the same tick, and a stop can count a step twice or not at all."""
    a, law = image("controller"), image("law")
    wait = next(i for i, w in enumerate(law.words) if w >> 24 == 0x23)
    m = Machine(paged({0: understudy(a), 1: understudy(law)}), board=lambda t, o, e: 0xFF)
    r = random.Random(3)
    for k in range(12):                                                  # a copy that starts again polls in a phase of its own
        m.run(r.randrange(900, 1700), stop_when_idle=False)
        m.host_ctx_stop(4 << k % 2)
        m.run(r.randrange(1, 60), stop_when_idle=False)
        m.host_ctx_start(4 << k % 2)
    m.run(3000, stop_when_idle=False)
    beat, start = m.tape[0x13] % BEAT, law.symbols["START"]
    there = [(c["t"] - beat) % BEAT for c in m.commits if c["ctx"] >= 2 and c["pc"] == wait - 1 and c["outcome"] == "C"]
    assert len(there) > 30 and all(x + 4 <= start - 10 for x in there), (min(there), max(there), start)
