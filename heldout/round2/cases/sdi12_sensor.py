"""Held-out round 2, pool 3: SDI-12 sensor. The cases the program is judged by
(heldout/round2/README.md). Each runs the program as the sensor against the data recorder model
(sw/escmodels/sdi12.py), with a host that answers the commands the program passes up, and
checks every exchange: what the recorder got back, if anything, and what the host was told.

The program's parameters are the sheet's: CTX, PIN, CLK_KHZ, ADDR, BRK_US, RESP_US, GAP_MS.
Most cases run at 4 MHz: SDI-12 is slow (a character is 8.33 ms), and a slow clock keeps the
runs short in ticks.
"""

from escmodels import Board
from escmodels.board import Device
from escmodels.host import Replay
from escmodels.sdi12 import Sdi12Recorder

PROGRAM = "sdi12_sensor.asm"


def decode(words):
    """The host's view of what the program passed up: the commands (kind 1: a length, then the
    characters four to a word) and the other words (notes), in order; a command still
    incomplete is left out."""
    cmds, notes, i = [], [], 0
    while i < len(words):
        v = words[i]
        if v >> 24 == 1:
            n = v & 0xFF
            body = words[i + 1:i + 1 + (n + 3) // 4]
            if len(body) < (n + 3) // 4:
                break
            chars = [(w >> s) & 0xFF for w in body for s in (24, 16, 8, 0)]
            cmds.append("".join(map(chr, chars[:n])))
            i += 1 + len(body)
        else:
            notes.append(v)
            i += 1
    return cmds, notes


class SdiHost(Replay, Device):
    """The sensor's host: pops the program's mailbox as HostScript does (one word at each tick
    that is a multiple of `poll`, so the RTL run can repeat it), answers each command passed up
    with the body `answers` gives for it (kind 2, its length, then the body packed four bytes a
    word; a command with no entry gets no answer), and pushes `pushes` [(tick, word)] when they
    are due. Pushes go only into room (the mailbox holds two words), `gap` ticks apart; `log`
    keeps them for the RTL's twin (escmodels.host.Replay)."""

    def __init__(self, ctx=0, answers=None, pushes=(), poll=400, gap=40):
        self.ctx, self.answers, self.poll, self.gap = ctx, dict(answers or {}), poll, gap
        self.drain, self.received = (ctx,), {ctx: []}
        self.pending = sorted(pushes)
        self.queue: list[int] = []
        self.log: list[tuple[int, int, int]] = []
        self.machine = None
        self._answered = 0
        self._next = 0

    @property
    def commands(self):
        return decode(self.received[self.ctx])[0]

    @property
    def notes(self):
        return decode(self.received[self.ctx])[1]

    def step(self, t, bus):
        m = self.machine
        if m is None:
            return 0, 0
        if t % self.poll == 0:
            v = m.host_tx_pop(self.ctx)
            if v is not None:
                self.received[self.ctx].append(v)
                for cmd in self.commands[self._answered:]:
                    self._answered += 1
                    if self.answers.get(cmd) is not None:
                        self.queue += pack(self.answers[cmd])
        while self.pending and self.pending[0][0] <= t:
            self.queue.append(self.pending.pop(0)[1])
        if self.queue and t >= self._next and len(m.ctx[self.ctx].rx) < 2:
            w = self.queue.pop(0)
            m.host_rx_push(self.ctx, w)
            self.log.append((t, self.ctx, w))
            self._next = t + self.gap
        return 0, 0


def pack(text):
    """An answer as the host pushes it: kind 2 and the length, then four bytes a word."""
    body = text.encode()
    words = [2 << 24 | len(body)]
    for i in range(0, len(body), 4):
        w = 0
        for k in range(4):
            w = w << 8 | (body[i + k] if i + k < len(body) else 0)
        words.append(w)
    return words


def _case(clk_khz, script, want, answers=None, pushes=(), unsolicited=(), host_sees=None,
          notes=None, ctx=0, pin=0):
    """`want`: [(command, response or None)] in the order sent; `host_sees`: the commands the
    host must have been passed (None: not checked); `notes`: the host words it must get."""
    def factory():
        rec = Sdi12Recorder(pin, 1e6 / clk_khz, script)
        host = SdiHost(ctx, answers, pushes)

        def check(board, h):
            errs = []
            got = [(c, r) for c, r, _ in rec.exchanges]
            if got != list(want):
                errs.append(f"exchanges {got}, want {list(want)}")
            if list(rec.unsolicited) != list(unsolicited):
                errs.append(f"unsolicited {rec.unsolicited}, want {list(unsolicited)}")
            if host_sees is not None and h.commands != list(host_sees):
                errs.append(f"the host was passed {h.commands}, want {list(host_sees)}")
            if notes is not None and h.notes != list(notes):
                errs.append(f"the host was told {[hex(x) for x in h.notes]}, want {[hex(x) for x in notes]}")
            return errs + rec.errors() + board.errors()
        return Board(rec, host), host, check
    return factory


def ms_ticks(clk_khz, ms):
    return int(clk_khz * ms)


WAKE = [("break", 12), ("mark", 8.33)]
# after a command, time for the answer: the window (15.4 ms) and a short response's characters
R3 = 15.4 + 3 * 8.4                           # a 3-character response
ANS = {"0I!": "14ESCAPE  SDI12 001", "0M!": "0011", "0D0!": "+3.14-2"}

CASES = {
    # the basic commands after a break: a!, I (the host's), M then D0 (the host's), ?!
    "sdi12_basic_4mhz": ({"CLK_KHZ": 4000}, ms_ticks(4000, 640), _case(4000, WAKE + [
        ("cmd", "0!"), ("wait", R3 + 2),
        ("cmd", "0I!"), ("wait", 15.4 + 22 * 8.4 + 2),
        ("cmd", "0M!"), ("wait", 15.4 + 7 * 8.4 + 2),
        ("cmd", "0D0!"), ("wait", 15.4 + 10 * 8.4 + 2),
        ("cmd", "?!"), ("wait", R3 + 2)],
        [("0!", "0\r\n"), ("0I!", "014ESCAPE  SDI12 001\r\n"), ("0M!", "00011\r\n"),
         ("0D0!", "0+3.14-2\r\n"), ("?!", "0\r\n")], ANS, host_sees=["0I!", "0M!", "0D0!"])),
    # the recorder at its slowest: a 100 ms break, 50 ms of marking, 1.66 ms between
    # characters, the line held 7.5 ms after the command, 0.5% slow; then its fastest: the
    # next break 7.9 ms after the response's last stop bit (a sensor that has not let go of
    # the line fights it), 12 ms, 8.33 ms of marking, no gaps, 0.5% fast
    "sdi12_slow_fast_4mhz": ({"CLK_KHZ": 4000}, ms_ticks(4000, 380), _case(4000, [
        ("break", 100), ("mark", 50),
        ("cmd", "0D0!", {"gap_ms": 1.66, "hold_ms": 7.5, "ppm": 5000}), ("wait", 9.1 - 7.5 + 10 * 8.334 + 7.9),
        ("break", 12), ("mark", 8.33), ("cmd", "0!", {"ppm": -5000}), ("wait", R3 + 2)],
        [("0D0!", "0+3.14-2\r\n"), ("0!", "0\r\n")], ANS)),
    # 6 ms of spacing is not a break (7.0: under 6.5 ms never is): the sensor stays asleep and
    # does not answer; a real break wakes it
    "sdi12_short_break_4mhz": ({"CLK_KHZ": 4000}, ms_ticks(4000, 200), _case(4000, [
        ("break", 6), ("mark", 10), ("cmd", "0!"), ("wait", R3 + 2)] + WAKE + [("cmd", "0!"), ("wait", R3 + 2)],
        [("0!", None), ("0!", "0\r\n")])),
    # another sensor's address sends it to standby: no answer to it, nor to its own address
    # until the next break (7.0)
    "sdi12_other_address_4mhz": ({"CLK_KHZ": 4000}, ms_ticks(4000, 200), _case(4000, WAKE + [
        ("cmd", "1!"), ("wait", 20), ("cmd", "0!"), ("wait", R3 + 2)] + WAKE + [("cmd", "0!"), ("wait", R3 + 2)],
        [("1!", None), ("0!", None), ("0!", "0\r\n")])),
    # a parity error: no answer; the recorder's retry 16.67 ms later, with no break, is
    # answered (7.2)
    "sdi12_retry_4mhz": ({"CLK_KHZ": 4000}, ms_ticks(4000, 130), _case(4000, WAKE + [
        ("cmd", "0!", {"bad": 1}), ("wait", 16.67), ("cmd", "0!"), ("wait", R3 + 2)],
        [("0!", None), ("0!", "0\r\n")])),
    # awake for 87 ms of marking (a command then needs no break), asleep by 100.4 ms (7.0)
    "sdi12_sleep_4mhz": ({"CLK_KHZ": 4000}, ms_ticks(4000, 420), _case(4000, WAKE + [
        ("cmd", "0!"), ("wait", 9.1 + 3 * 8.334 + 87),
        ("cmd", "0!"), ("wait", 9.1 + 3 * 8.334 + 101), ("cmd", "0!"), ("wait", R3 + 2)],
        [("0!", "0\r\n"), ("0!", "0\r\n"), ("0!", None)])),
    # change address: 0A3! -> 3, then 3! is answered and 0! is not (4.4.4); the host is told
    "sdi12_change_address_4mhz": ({"CLK_KHZ": 4000}, ms_ticks(4000, 230), _case(4000, WAKE + [
        ("cmd", "0A3!"), ("wait", R3 + 2), ("cmd", "3!"), ("wait", R3 + 2), ("cmd", "0!"), ("wait", 20)],
        [("0A3!", "3\r\n"), ("3!", "3\r\n"), ("0!", None)], notes=[2 << 24 | 0x33])),
    # M with 2 s to wait: the host sends the service request when the data is ready, and
    # the recorder's D0 that follows needs no break (4.4.6, 7.1); a command the host does not
    # know gets no answer
    "sdi12_service_request_4mhz": ({"CLK_KHZ": 4000}, ms_ticks(4000, 420), _case(4000, WAKE + [
        ("cmd", "0M!"), ("wait", 15.4 + 7 * 8.4 + 30),
        ("wait", 30), ("cmd", "0D0!"), ("wait", 15.4 + 10 * 8.4 + 2), ("cmd", "0X!"), ("wait", 20)],
        [("0M!", "00021\r\n"), ("0D0!", "0+3.14-2\r\n"), ("0X!", None)],
        {"0M!": "0021", "0D0!": "+3.14-2"}, pushes=[(ms_ticks(4000, 128), 3 << 24)],
        unsolicited=["0\r\n"], host_sees=["0M!", "0D0!", "0X!"])),
    # the defaults (25 MHz, context 0, pin 0, address 0), so the planted bugs run on it too
    "sdi12_defaults_25mhz": ({}, ms_ticks(25000, 100), _case(25000, WAKE + [
        ("cmd", "0!"), ("wait", R3 + 2)], [("0!", "0\r\n")])),
    # at 25 MHz, on another context and pin, address 5
    "sdi12_25mhz_ctx1": ({"CLK_KHZ": 25000, "CTX": 1, "PIN": 4, "ADDR": 0x35}, ms_ticks(25000, 100), _case(25000, WAKE + [
        ("cmd", "5!"), ("wait", R3 + 2)], [("5!", "5\r\n")], ctx=1, pin=4)),
}
