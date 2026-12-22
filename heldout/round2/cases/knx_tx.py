"""Held-out round 2, pool 17: KNX TP1 sender. The cases the program is judged by
(heldout/round2/README.md). Each runs the program as a sender on a KNX TP1 bus model
(sw/escmodels/knx.py), with a host that gives it telegrams and drains the replies; the
devices on the bus answer each whole telegram as the case says, and a rival sender may start
with it. The cases check every attempt on the bus against the data link layer's rules for
repetitions, and every reply.

The program's parameters are the sheet's: CTX, CLK_KHZ, PIN_TX, PIN_RX, TAPE.
"""

from escmodels import Board, HostFeed
from escmodels.knx import KnxBus, check_field, repeated, telegram

PROGRAM = "knx_tx.asm"


def words(bs):
    return [b | (0x100 if i == len(bs) - 1 else 0) for i, b in enumerate(bs)]


def _expect(telegrams, acks):
    """The attempts and replies the data link layer's rules give: a telegram goes until IACK,
    or 3 repetitions after INACK, a malformed acknowledgement or none, or 3 after BUSY; a
    repetition has R 0. `telegrams` without check fields (None: one too long, refused)."""
    attempts, replies, k = [], [], 0
    for t in telegrams:
        if t is None:
            replies.append(0x1000)
            continue
        cur, nak, busy, n = t + [check_field(t)], 0, 0, 0
        while True:
            attempts.append((cur, True))
            n += 1
            kind = acks[k] if k < len(acks) else "ack"
            k += 1
            code = {"ack": 0xCC, "nak": 0x0C, "busy": 0xC0}.get(kind, 0)
            if kind == "ack":
                break
            if kind == "busy":
                if busy == 3:
                    break
                busy += 1
            else:
                if nak == 3:
                    break
                nak += 1
            cur = repeated(cur)
        replies.append(n << 8 | code)
    return attempts, replies


def _case(clk_khz, telegrams, acks=(), rival=None, rx_delay_ns=1000.0, ctx=0, pins=(0, 1),
          poll=500):
    want_att, want_rep = _expect(telegrams, list(acks))
    if rival is not None:                              # the first attempt is lost, then the same again
        want_att = [(None, False)] + want_att
        want_rep[0] += 0x100
    feed = []
    for t in telegrams:
        feed += words(t if t is not None else [0xBC] * 23)
    bit = (clk_khz * 1000 + 4800) // 9600
    # an attempt: 53 bit times of idle, its characters, the acknowledgement 26 bit times after
    # the last one starts; 100 more before a repetition after BUSY; the rival's telegram
    whole = [b for b, _ in want_att if b is not None]
    busy = list(acks)[:len(whole)].count("busy")
    bits = sum(13 * len(b) + 110 for b in whole) + 100 * busy + (110 + 13 * 9 if rival else 0)
    ticks = bits * bit + 5000

    def factory():
        bus = KnxBus(pins[0], pins[1], 1e6 / clk_khz, acks=acks, rival=rival,
                     rx_delay_ns=rx_delay_ns)
        host = HostFeed({ctx: list(feed)}, gap=200, drain=[ctx], poll=poll)

        def check(board, h):
            errs = []
            got = [(b if w else None, w) for b, w in bus.attempts]
            if got != want_att:
                errs.append(f"attempts {[(None if b is None else ' '.join(f'{x:02X}' for x in b), w) for b, w in got]}, "
                            f"want {[(None if b is None else ' '.join(f'{x:02X}' for x in b), w) for b, w in want_att]}")
            if h.received[ctx] != want_rep:
                errs.append(f"replies {[hex(x) for x in h.received[ctx]]}, want {[hex(x) for x in want_rep]}")
            return errs + board.errors()
        # TX pulled down: the transmitter off at reset
        return Board(bus, host, pullups=0xFF & ~(1 << pins[0])), host, check
    return ticks, factory


def _c(equ, *a, **kw):
    ticks, factory = _case(*a, **kw)
    return equ, ticks, factory


# Group telegrams from individual address 1.1.1: a switch (1 bit, low priority), a 2-octet
# value (system priority), and the longest standard telegram (alarm priority, 14 octets of
# data after the APCI: 22 characters and the check field).
SWITCH = telegram(0xBC, 0x1101, 0x0A03, 0xE0, [0x00, 0x81])
VALUE = telegram(0xB0, 0x1101, 0x0A04, 0xE0, [0x00, 0x80, 0x0C, 0x1A])
LONG = telegram(0xB8, 0x1101, 0x0A05, 0xE0, [0x00, 0x80] + list(b"KNX on chip!!!"))
RIVAL = telegram(0xB0, 0x1102, 0x0A06, 0xE0, [0x00, 0x80])   # system priority: wins on D2

# One case to a line: (parameters, ticks, factory).
CASES = {
    # the defaults: 25 MHz; a switch telegram, acknowledged
    "knx_ack_25mhz": _c({}, 25000, [SWITCH]),
    # repetitions at 4 MHz: INACK, none, a malformed CCh and IACK (four transmissions); then
    # BUSY four times (150 bit times before each repetition), given up after the third
    "knx_repeats_4mhz": _c({"CLK_KHZ": 4000}, 4000, [SWITCH, VALUE],
                           acks=["nak", "none", "bad", "ack", "busy", "busy", "busy", "busy"], poll=100),
    # INACK four times: given up after the third repetition
    "knx_nak_limit_4mhz": _c({"CLK_KHZ": 4000}, 4000, [VALUE], acks=["nak"] * 4, poll=100),
    # a rival with system priority starts in the same bit and wins in the control field's D2:
    # the program stops there and sends again once the bus is free; the receiver 5 us slow
    "knx_arbitration_4mhz": _c({"CLK_KHZ": 4000}, 4000, [SWITCH], rival=(0, RIVAL),
                               rx_delay_ns=5000.0, poll=100),
    # a telegram too long for the program (23 characters), refused; then the longest one
    "knx_long_4mhz": _c({"CLK_KHZ": 4000}, 4000, [None, LONG], poll=100),
    # 50 MHz, a value telegram
    "knx_value_50mhz": _c({"CLK_KHZ": 50000}, 50000, [VALUE]),
    # context 3 on pins 6 and 7 at 33.333 MHz, the receiver answering at once
    "knx_ctx3_33mhz": _c({"CLK_KHZ": 33333, "CTX": 3, "PIN_TX": 6, "PIN_RX": 7}, 33333, [SWITCH],
                         rx_delay_ns=0.0, ctx=3, pins=(6, 7)),
}
