"""Held-out round 2, pool 5: ISO 7816-3 smart card reader, T = 0, ATR. The cases the program is
judged by (heldout/round2/README.md). Each runs the program as the reader against the card model
(sw/escmodels/iso7816.py), with a host that does what the program leaves to it: it reads the
answer to reset's structure and checks its TCK, sends each command's header and follows the
card's procedure bytes (ETSI TS 102 221 7.2.2.3, table 7.1), and records each response.

The program's parameters are the sheet's: CTX, CTX_CLK, CLK_KHZ, CP, PIN_IO, PIN_CLK, PIN_RST,
RST_CLKS, TRIES, TAPE.
"""

from escmodels import Board
from escmodels.board import Device
from escmodels.host import Replay
from escmodels.iso7816 import ETU, Card

PROGRAM = "iso7816_reader.asm"
TAPE = 0xE0


def atr_length(atr):
    """How many characters the answer to reset has, from TS and T0 and the TDi chain (ISO/IEC
    7816-3; TS 102 221 6.3): None while it cannot yet be told."""
    if len(atr) < 2:
        return None
    i, y, k, tck = 1, atr[1] >> 4, atr[1] & 15, False
    while True:
        n = bin(y).count("1")
        if len(atr) < i + 1 + n:
            return None
        has_td = y & 8
        i += n
        if not has_td:
            break
        td = atr[i]
        if td & 15:
            tck = True
        y = td >> 4
    return i + 1 + k + (1 if tck else 0)


def with_tck(atr):
    """The answer with its check byte: T0 to the last byte XOR to 0."""
    x = 0
    for b in atr[1:]:
        x ^= b
    return atr + [x]


class T0Host(Replay, Device):
    """The reader's host. `script`: ("reset",) or ("apdu", header, data): data None for a
    command that reads (P3 bytes come back), else the bytes to send (P3 of them). It pops the
    program's mailbox as HostScript does (one word at each multiple of `poll`), pushes into
    room `gap` ticks apart, and keeps `log` for the RTL's twin."""

    REBUILD = True                             # answers come from what it reads (Replay.rebuild)

    def __init__(self, script, ctx=0, poll=500, gap=100):
        self.script, self.ctx, self.poll, self.gap = list(script), ctx, poll, gap
        self.drain, self.received = (ctx,), {ctx: []}
        self.log: list[tuple[int, int, int]] = []
        self.machine = None
        self.queue: list[int] = []
        self._next = 0
        self.atrs: list[list[int]] = []
        self.responses: list[tuple] = []      # (header, data from the card, SW1 SW2)
        self.notes: list[int] = []            # 0x1xx and 0x2xx words
        self._state = None
        self._seen = 0
        self._advance()

    def _advance(self):
        if not self.script:
            self._state = ("done",)
            return
        act = self.script.pop(0)
        if act[0] == "reset":
            self.queue.append(1 << 24)
            self._state = ("atr", [])
        else:
            _, hdr, data = act
            self._send(hdr)
            self._state = ("proc", list(hdr), data, [], 0, None)

    def _send(self, bs):
        self.queue += [2 << 24 | b for b in bs]

    def _byte(self, b):
        st = self._state
        if st[0] == "atr":
            st[1].append(b)
            n = atr_length(st[1])
            if n is not None and len(st[1]) == n:
                self.atrs.append(st[1])
                self._advance()
            return
        if st[0] != "proc":
            return
        _, hdr, data, got, sent, sw1 = st[:6]
        ins, p3 = hdr[1], hdr[4]
        n = p3 if data is not None else (p3 or 256)
        if sw1 is not None:                    # SW2
            if sw1 == 0x6C:                    # the right length: the header again
                hdr = hdr[:4] + [b]
                self._send(hdr)
                self._state = ("proc", hdr, data, [], 0, None)
                return
            self.responses.append((tuple(hdr), got, (sw1, b)))
            self._advance()
            return
        mode = st[6] if len(st) > 6 else None
        if mode in ("all", "one"):             # data from the card
            got.append(b)
            if mode == "one" or len(got) == n:
                self._state = ("proc", hdr, data, got, sent, None)
            return
        if b == 0x60:                          # NULL: wait
            return
        if b == ins or b == ins ^ 0xFF:        # ACK, or one byte
            one = b != ins
            if data is not None:
                k = 1 if one else n - sent
                self._send(data[sent:sent + k])
                self._state = ("proc", hdr, data, got, sent + k, None)
            else:
                self._state = ("proc", hdr, data, got, sent, None, "one" if one else "all")
            return
        if b >> 4 in (6, 9):                   # SW1
            self._state = ("proc", hdr, data, got, sent, b)

    def step(self, t, bus):
        m = self.machine
        if m is None:
            return 0, 0
        if t % self.poll == 0:
            v = m.host_tx_pop(self.ctx)
            if v is not None:
                self.received[self.ctx].append(v)
                if v >> 8:
                    self.notes.append(v)
                    if v >> 8 == 2:            # a byte given up: drop the command, reset the card
                        self.queue.clear()
                        self.script.insert(0, ("reset",))
                        self._advance()
                else:
                    self._byte(v)
        if self.queue and t >= self._next and len(m.ctx[self.ctx].rx) < 2:
            w = self.queue.pop(0)
            m.host_rx_push(self.ctx, w)
            self.log.append((t, self.ctx, w))
            self._next = t + self.gap
        return 0, 0


# The answer of TS 102 221's annex D, example 1 (a T = 0 UICC), its TCK worked out
ATR_UICC = with_tck([0x3B, 0x97, 0x95, 0x80, 0x1F, 0x42, 0x80, 0x31, 0xA0, 0x73, 0xBE, 0x21, 0x15])
ATR_MIN = [0x3B, 0x00]                        # T = 0 implied, no interface or historical bytes
MEM = bytes([0xA0 + i for i in range(32)])

READ4 = ("apdu", [0x00, 0xB0, 0x00, 0x00, 4], None)
UPD2 = ("apdu", [0x00, 0xD6, 0x00, 0x02, 2], [0x5A, 0xA5])
READ_BACK = ("apdu", [0x00, 0xB0, 0x00, 0x01, 3], None)


def _case(clk_khz, cp, script, atr, want, ctx=0, pins=(0, 1, 2), tape=None, **card):
    """`want`: (answers to reset, [(data, SW1 SW2)], notes); `tape`: (errors signalled,
    characters sent again), checked on the ISS run."""
    def factory():
        c = Card(pins[0], pins[1], pins[2], 1e6 / clk_khz, atr, mem=MEM, **card)
        host = T0Host(script, ctx)

        def check(board, h):
            errs = []
            atrs, resp, notes = want
            if h.atrs != atrs:
                errs.append(f"answers to reset {[bytes(a).hex() for a in h.atrs]}, want {[bytes(a).hex() for a in atrs]}")
            got = [(bytes(d).hex(), bytes(sw).hex()) for _, d, sw in h.responses]
            exp = [(bytes(d).hex(), bytes(sw).hex()) for d, sw in resp]
            if got != exp:
                errs.append(f"responses {got}, want {exp}")
            if h.notes != notes:
                errs.append(f"host words {[hex(x) for x in h.notes]}, want {[hex(x) for x in notes]}")
            if h.script or h._state[0] != "done":
                errs.append(f"the host's script did not finish: {h._state[0]}, {len(h.script)} left")
            if tape is not None and h.machine is not None:
                tp = (h.machine.tape[TAPE + 1], h.machine.tape[TAPE + 2])
                if tp != tape:
                    errs.append(f"tape: {tp[0]} error signals, {tp[1]} sent again; want {tape}")
            return errs + board.errors()
        return Board(c, host, pullups=1 << pins[0]), host, check
    return factory


def ticks(cp, chars, extra_etu=0, atr_delay=1000, resets=1):
    """A run long enough for `chars` characters of 14 etu (12, and room for turns), each
    reset's 500 + atr_delay cycles, and `extra_etu` more."""
    return int(cp * (resets * (600 + atr_delay) + ETU * (14 * chars + extra_etu + 30)))


BASIC = [("reset",), READ4, UPD2, READ_BACK]
WANT_BASIC = ([ATR_UICC], [(MEM[:4], (0x90, 0)), (b"", (0x90, 0)), (bytes([MEM[1], 0x5A, 0xA5]), (0x90, 0))], [])

CASES = {
    # the defaults (25 MHz, CLK 1.25 MHz): TS 102 221's T = 0 answer, then read, write and
    # read back
    "iso7816_basic": ({}, ticks(20, 14 + 12 + 10 + 11), _case(25000, 20, BASIC, ATR_UICC, WANT_BASIC,
                                                            tape=(0, 0))),
    # the inverse convention ('3F'): the same commands
    "iso7816_inverse": ({}, ticks(20, 2 + 12 + 10 + 11), _case(25000, 20, BASIC, [0x3F, 0x00],
                        ([[0x3F, 0x00]], WANT_BASIC[1], []), inverse=True, tape=(0, 0))),
    # the card sends T0 and a data byte with the parity wrong: the reader refuses each (the
    # error signal), the card sends it again, and the host sees neither twice
    "iso7816_card_parity": ({}, ticks(20, 2 + 12 + 4), _case(25000, 20, [("reset",), READ4], ATR_MIN,
                            ([ATR_MIN], WANT_BASIC[1][:1], []), bad={1, 3}, tape=(2, 0))),
    # the card refuses the reader's INS and a data byte once each: the reader sends them again
    "iso7816_card_refuses": ({}, ticks(20, 2 + 14 + 12), _case(25000, 20, [("reset",), UPD2, READ_BACK],
                             ATR_MIN, ([ATR_MIN], WANT_BASIC[1][1:], []), nack={1, 6}, tape=(0, 2))),
    # the card refuses the reader's INS five times: the reader gives up, says so and drops the
    # rest of the header; the host resets the card (a warm reset), which answers again, and
    # reads
    "iso7816_give_up": ({}, ticks(20, 2 + 6 + 2 + 12, extra_etu=5 * 14, resets=2),
                        _case(25000, 20, [("reset",), READ4, READ4], ATR_MIN,
                              ([ATR_MIN, ATR_MIN], WANT_BASIC[1][:1], [0x200 | 0xB0]),
                              nack={1}, nack_times=5, tape=(0, 5))),
    # procedure bytes: two NULLs before each answer, UPDATE byte by byte (INS's complement
    # before each), and READ with the wrong length corrected by '6C'
    "iso7816_procedure": ({}, ticks(20, 2 + 16 + 14 + 16), _case(
        25000, 20, [("reset",), UPD2, ("apdu", [0x00, 0xB0, 0x00, 0x1E, 4], None)], ATR_MIN,
        ([ATR_MIN], [(b"", (0x90, 0)), (MEM[0x1E:0x20], (0x90, 0))], []),
        nulls=2, per_byte=True, exact=True)),
    # 50 MHz, CLK 2.5 MHz, contexts 2 and 3 on pins 5 to 7, a card that answers 40,000
    # cycles after the reset (the latest ISO/IEC 7816-3 allows)
    "iso7816_50mhz_ctx2": ({"CLK_KHZ": 50000, "CTX": 2, "CTX_CLK": 3, "PIN_IO": 5, "PIN_CLK": 6,
                            "PIN_RST": 7}, ticks(20, 2 + 12, atr_delay=40000),
                           _case(50000, 20, [("reset",), READ4], ATR_MIN, ([ATR_MIN], WANT_BASIC[1][:1], []),
                                 ctx=2, pins=(5, 6, 7), atr_delay=40000)),
    # 33.333 MHz, CLK 1.11 MHz (CP 30), a card that answers 400 cycles after the reset
    "iso7816_33mhz_cp30": ({"CLK_KHZ": 33333, "CP": 30}, ticks(30, 2 + 12, atr_delay=400),
                           _case(33333, 30, [("reset",), READ4], ATR_MIN, ([ATR_MIN], WANT_BASIC[1][:1], []),
                                 atr_delay=400)),
}
