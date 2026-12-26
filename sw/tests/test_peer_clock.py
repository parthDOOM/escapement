"""4.0: a transmit clocked by the other device (docs/11-SEMANTICS.md 6.6, `txs`), on the simulator."""

from __future__ import annotations

import pytest

from escasm import assemble
from escert import certify
from esciss import Machine

WORD = 0xA5C3F096
SRC = """.entry 0, main
.own 1, 0
.tape 0xF0, 1 | (0 << 3) | (1 << 20), 16 | (8 << 20), 1 << 25, 1 << 11, (1 << 26) | ({fall} << 23)
.tape 0, 0xA5C3F096
main: MOVI r0, 0xF0
 MOVHI r0, 0x3000
 LINE r0
 ADDT 0xFFFF
 GETL r1
 RDTIME r2
 ADDI r2, 40
 SETT r2
 MOVI r0, 0x2000
 SEND r0
 ADDT 0xFFFFFF
 GETL r1
 PUSH r1
end: JMP end
"""


def reply(high, low, phase=0, fall=0, bits=32, src=SRC):
    """The bits a controller samples just before each of its launching edges, the first bit before any clock."""
    seen, start = [], 300 + phase

    def board(t, out, oe):
        u = t - start
        n, r = divmod(u + low, high + low)
        if u >= -low and r == low - 1 and n < bits:
            seen.append(out >> 1 & 1 if oe >> 1 & 1 else None)
        level = int(u >= 0 and u % (high + low) < high and u // (high + low) < bits)
        return level ^ fall

    m = Machine(assemble(src.format(fall=fall)), board=board)
    m.run(start + (bits + 3) * (high + low) + 200, stop_when_idle=False)
    return seen, m


@pytest.mark.parametrize("fall", [0, 1])
@pytest.mark.parametrize("high, low", [(2, 3), (3, 2), (4, 4), (7, 25), (100, 3)])
def test_a_prepared_answer_follows_the_controllers_clock(high, low, fall):
    want = [WORD >> (31 - i) & 1 for i in range(32)]
    for phase in range(4):
        seen, m = reply(high, low, phase, fall)
        assert seen == want and not m.ff.valid
        assert m.host_tx_pop(0) >> 28 == 4                          # the SEND ended, cause OK


def test_a_clock_faster_than_the_answer_is_wrong():
    """Control: the pin moves four ticks after the edge, so a period of 4 gives the bit before."""
    assert reply(2, 2)[0] != [WORD >> (31 - i) & 1 for i in range(32)]


def test_without_the_bit_the_transmit_keeps_its_own_time():
    seen, _ = reply(4, 4, src=SRC.replace("(1 << 26) | ", ""))
    assert seen != [WORD >> (31 - i) & 1 for i in range(32)]


def test_a_stopped_clock_holds_the_packet_and_a_timeout_gets_out():
    src = SRC.replace(" ADDT 0xFFFFFF\n GETL r1\n", " ADDT 3000\n GETL r1\n JZ end\n MOVI r0, 0\n LINE r0\n")
    seen, m = reply(8, 8, bits=5, src=src)
    m.run(4000, stop_when_idle=False)
    assert seen == [1, 0, 1, 0, 0] and not m.ff.valid
    assert m.outputs()[1] >> 1 & 1 == 0 and m.host_tx_pop(0) >> 31 == 1      # OFF released the pin


def test_it_certifies():
    for fall in (0, 1):
        assert [c.status for c in certify(assemble(SRC.format(fall=fall)))] == ["CHECKED"]
