"""Held-out round 2, pool 8: SMBus host with PEC (CRC-8). The cases the program is judged by
(heldout/round2/README.md). Each runs the program as the host against SMBus device models
(sw/escmodels/smbus.py), with a host-side driver that composes each SMBus protocol from the
program's operations (START, write, read with ACK or NACK, write PEC, read and check PEC,
STOP) and checks every result, and the devices' own record of what they were told.

The program's parameters are the sheet's: CTX, CLK_KHZ, PIN_SCL, PIN_SDA, LATE_MS.
"""

from escmodels import Board
from escmodels.board import Device
from escmodels.host import Replay
from escmodels.smbus import SmbusDevice

PROGRAM = "smbus_host.asm"
START, WR, RD_ACK, RD_NACK, WPEC, RPEC, STOP = 1, 2, 3, 4, 5, 6, 7


def protocol(call):
    """The operations of one SMBus protocol (6.5), as a generator: it yields operation words and
    is sent each reply; it returns the result."""
    kind, a = call[0], call[1]
    pec = call[-1] is True
    out = {"call": kind}

    def ok(r):
        return not (r >> 8) & 1

    def end(res):
        out.update(res)
        return out

    w, r = a << 1, a << 1 | 1
    if kind == "quick":
        rep = yield START << 8 | w
        yield ("stop",)
        return end({"ack": ok(rep)})
    if kind == "receive":
        rep = yield START << 8 | r
        if not ok(rep):
            yield ("stop",)
            return end({"nack": "address"})
        b = (yield (RD_ACK if pec else RD_NACK) << 8 | 0xFF) & 0xFF
        res = {"data": [b]}
        if pec:
            res["pec_ok"] = not ((yield RPEC << 8) >> 9) & 1
        yield ("stop",)
        return end(res)
    rep = yield START << 8 | w
    if not ok(rep):
        yield ("stop",)
        return end({"nack": "address"})
    if kind == "send":
        if not ok((yield WR << 8 | call[2])):
            yield ("stop",)
            return end({"nack": "data"})
        if pec and not ok((yield WPEC << 8)):
            yield ("stop",)
            return end({"nack": "pec"})
        yield ("stop",)
        return end({"done": True})
    cmd = call[2]
    if not ok((yield WR << 8 | cmd)):
        yield ("stop",)
        return end({"nack": "command"})
    if kind in ("write_byte", "write_word", "block_write", "call"):
        data = call[3]
        if kind == "write_word" or kind == "call":
            data = [data & 0xFF, data >> 8]
        elif kind == "write_byte":
            data = [data]
        else:
            data = [len(data)] + list(data)
        for b in data:
            if not ok((yield WR << 8 | b)):
                yield ("stop",)
                return end({"nack": "data"})
        if kind != "call":
            if pec and not ok((yield WPEC << 8)):
                yield ("stop",)
                return end({"nack": "pec"})
            yield ("stop",)
            return end({"done": True})
    # the read part, after a repeated START
    if not ok((yield START << 8 | r)):
        yield ("stop",)
        return end({"nack": "read address"})
    n = {"read_byte": 1, "read_word": 2, "call": 2}.get(kind)
    got = []
    if n is None:                             # Block Read: the count first
        cnt = (yield RD_ACK << 8 | 0xFF) & 0xFF
        got.append(cnt)
        n = cnt
        for i in range(n):
            last = i == n - 1 and not pec
            got.append((yield (RD_NACK if last else RD_ACK) << 8 | 0xFF) & 0xFF)
    else:
        for i in range(n):
            last = i == n - 1 and not pec
            got.append((yield (RD_NACK if last else RD_ACK) << 8 | 0xFF) & 0xFF)
    res = {"data": got}
    if pec:
        res["pec_ok"] = not ((yield RPEC << 8) >> 9) & 1
    yield ("stop",)
    return end(res)


class SmbusDriver(Replay, Device):
    """The host side: runs `calls` one after another, an operation at a time (the next once the
    reply to the last is in), pops the mailbox as HostScript does and keeps `log` for the RTL's
    twin. `results` lists each call's result; `words` every word the program sent."""

    REBUILD = True                             # results come from what it reads (Replay.rebuild)

    def __init__(self, calls, ctx=0, poll=500, gap=100, pause=None):
        self.calls, self.ctx, self.poll, self.gap = list(calls), ctx, poll, gap
        self.pause = pause                     # (call index, op index, ticks): the host late once
        self.drain, self.received = (ctx,), {ctx: []}
        self.log: list[tuple[int, int, int]] = []
        self.machine = None
        self.results: list[dict] = []
        self.queue: list[int] = []
        self._next = 0
        self._gen = None
        self._ops = 0
        self._new()

    def _new(self):
        self._gen = None
        if self.calls:
            self._gen = protocol(self.calls.pop(0))
            self._ops = 0
            self._feed(None)

    def _feed(self, reply):
        try:
            op = self._gen.send(reply) if reply is not None else next(self._gen)
            while op == ("stop",):
                self.queue.append(STOP << 8)
                op = self._gen.send(None)
            self.queue.append(op)
            self._ops += 1
            if self.pause and self.pause[0] == len(self.results) and self.pause[1] == self._ops:
                self._next += self.pause[2]
                self.pause = None
        except StopIteration as stop:
            self.results.append(stop.value)
            self._new()

    def step(self, t, bus):
        m = self.machine
        if m is None:
            return 0, 0
        if t % self.poll == 0:
            v = m.host_tx_pop(self.ctx)
            if v is not None:
                self.received[self.ctx].append(v)
                if v & 0xC00:                  # a timeout, or the host was late: this call ends
                    if self._gen is not None:
                        self.results.append({"call": "aborted", "word": v})
                        self.queue.clear()
                        self._new()
                elif self._gen is not None:
                    self._feed(v)
        if self.queue and t >= self._next and len(m.ctx[self.ctx].rx) < 2:
            w = self.queue.pop(0)
            m.host_rx_push(self.ctx, w)
            self.log.append((t, self.ctx, w))
            self._next = t + self.gap
        return 0, 0


CMDS = {0x01: "byte", 0x02: "word", 0x10: "block", 0x20: "call", 0x30: "byte"}
REGS = {0x01: 0x3C, 0x02: 0xBEEF, 0x10: bytes([1, 2, 3, 4, 5]), 0x30: 0x81}


def _case(clk_khz, calls, want, writes=None, devs=None, pins=(0, 1), ctx=0, pause=None):
    """`want`: the driver's results; `writes`: {address: what that device acted on}; `devs`:
    (address, options) of each device on the bus."""
    devs = devs or [(0x0B, {})]

    def factory():
        models = [SmbusDevice(pins[0], pins[1], a, 1e6 / clk_khz, CMDS, REGS, **o) for a, o in devs]
        h = SmbusDriver(calls, ctx, pause=pause)

        def check(board, hh):
            errs = []
            if hh.results != want:
                errs.append(f"results {hh.results}, want {want}")
            for d in models:
                w = (writes or {}).get(d.addr7, [])
                if d.writes != w:
                    errs.append(f"device 0x{d.addr7:02X} acted on {d.writes}, want {w}")
            return errs + board.errors()
        return Board(*models, h), h, check
    return factory


A = 0x0B                                       # a Smart Battery's address
ALL = [("quick", A, False), ("send", A, 0x42, True), ("receive", A, True),
       ("write_byte", A, 0x01, 0x99, True), ("read_byte", A, 0x01, True),
       ("write_word", A, 0x02, 0x1234, True), ("read_word", A, 0x02, True),
       ("block_write", A, 0x10, [9, 8, 7], True), ("block_read", A, 0x10, True),
       ("call", A, 0x20, 0x0FFF, True), ("read_byte", A, 0x30, False)]
ALL_WANT = [{"call": "quick", "ack": True}, {"call": "send", "done": True},
            {"call": "receive", "data": [0x5A], "pec_ok": True},
            {"call": "write_byte", "done": True}, {"call": "read_byte", "data": [0x99], "pec_ok": True},
            {"call": "write_word", "done": True}, {"call": "read_word", "data": [0x34, 0x12], "pec_ok": True},
            {"call": "block_write", "done": True},
            {"call": "block_read", "data": [3, 9, 8, 7], "pec_ok": True},
            {"call": "call", "data": [0x00, 0x10], "pec_ok": True},
            {"call": "read_byte", "data": [0x81]}]
ALL_WRITES = {A: [(None, 0x42), (0x01, 0x99), (0x02, 0x1234), (0x10, bytes([9, 8, 7]))]}


def ticks(calls, us_per_byte=110, clk_khz=25000):
    """Room for 9 operations a call, each a byte of 9 clocks and the host's turn."""
    n = 9 * len(list(calls))
    return int(n * us_per_byte * clk_khz / 1000) + 20_000


CASES = {
    # the defaults (25 MHz): every SMBus protocol, all but Quick Command and one Read Byte
    # with PEC
    "smbus_all": ({}, ticks(ALL, 140), _case(25000, ALL, ALL_WANT, ALL_WRITES)),
    # a device that stretches SCL 30 us after every byte; another device on the bus, and an
    # address nobody answers (NACK: the host stops)
    "smbus_stretch_two": ({}, ticks(range(6), 200), _case(25000, [
        ("write_word", 0x0C, 0x02, 0xA5A5, True), ("read_word", 0x0C, 0x02, True),
        ("read_byte", A, 0x30, True), ("read_byte", 0x55, 0x01, True)],
        [{"call": "write_word", "done": True}, {"call": "read_word", "data": [0xA5, 0xA5], "pec_ok": True},
         {"call": "read_byte", "data": [0x81], "pec_ok": True}, {"call": "read_byte", "nack": "address"}],
        {0x0C: [(0x02, 0xA5A5)]}, devs=[(A, {}), (0x0C, {"stretch_us": 30})])),
    # a device whose PEC is wrong once: the program says so; read again, right; then a write
    # with PEC, which the device checks and acts on
    "smbus_bad_pec": ({}, ticks(range(4), 140), _case(25000, [
        ("read_word", A, 0x02, True), ("read_word", A, 0x02, True), ("write_byte", A, 0x30, 0x7E, True)],
        [{"call": "read_word", "data": [0xEF, 0xBE], "pec_ok": False},
         {"call": "read_word", "data": [0xEF, 0xBE], "pec_ok": True}, {"call": "write_byte", "done": True}],
        {A: [(0x30, 0x7E)]}, devs=[(A, {"bad_pec": True})])),
    # a device that holds SCL low 30 ms after its fourth byte: the host times out at 25 ms,
    # says so, ends the message once SCL is let go, and the next call goes through
    "smbus_timeout": ({}, int(40e-3 * 25e6) + ticks(range(4), 140), _case(25000, [
        ("write_word", A, 0x02, 0x1111, True), ("read_byte", A, 0x01, True)],
        [{"call": "aborted", "word": 0x400}, {"call": "read_byte", "data": [0x3C], "pec_ok": True}],
        {}, devs=[(A, {"hold_ms": 30, "hold_at": 3})])),
    # the host pauses 8 ms inside a message: the program ends it (a STOP) after 5 ms, says so,
    # and the next call goes through
    "smbus_host_late": ({}, int(12e-3 * 25e6) + ticks(range(4), 140), _case(25000, [
        ("write_word", A, 0x02, 0x2222, True), ("read_byte", A, 0x01, True)],
        [{"call": "aborted", "word": 0x800}, {"call": "read_byte", "data": [0x3C], "pec_ok": True}],
        {}, pause=(0, 3, int(8e-3 * 25e6)))),
    # 4 MHz and 50 MHz; context 2 on pins 6 and 7 at 50 MHz
    "smbus_4mhz": ({"CLK_KHZ": 4000}, ticks(ALL[3:7], 150, 4000), _case(4000, ALL[3:7], ALL_WANT[3:7],
                   {A: [(0x01, 0x99), (0x02, 0x1234)]})),
    "smbus_50mhz_ctx2": ({"CLK_KHZ": 50000, "CTX": 2, "PIN_SCL": 6, "PIN_SDA": 7},
                         ticks(ALL[7:10], 140, 50000), _case(50000, ALL[7:10], ALL_WANT[7:10],
                                                             {A: [(0x10, bytes([9, 8, 7]))]}, pins=(6, 7), ctx=2)),
}


def _judges():
    """sigrok's i2c decoder reads the first case's run: every address and data byte, read or
    written, with its ACK or NACK, in order (the PEC bytes among them)."""
    from judges import Judge, text
    from escmodels.smbus import pec8 as p8
    seq = []                                  # worked out from the calls, not the device's log
    regs = dict(REGS)
    for call in ALL:
        kind, a = call[0], call[1]
        pec = call[-1] is True
        msg = []
        if kind == "quick":
            seq.append(("S",)); seq.append(("aw", a)); seq.append(("P",))
            continue
        if kind == "receive":
            seq += [("S",), ("ar", a)]
            msg = [a << 1 | 1, 0x5A]
            seq.append(("r", 0x5A))
            if pec:
                seq.append(("r", p8(msg)))
            seq.append(("P",))
            continue
        msg = [a << 1]
        seq += [("S",), ("aw", a)]
        if kind == "send":
            msg.append(call[2]); seq.append(("w", call[2]))
            if pec:
                seq.append(("w", p8(msg)))
            seq.append(("P",))
            continue
        cmd = call[2]
        msg.append(cmd); seq.append(("w", cmd))
        if kind in ("write_byte", "write_word", "block_write", "call"):
            d = call[3]
            data = [d] if kind == "write_byte" else [d & 0xFF, d >> 8] if kind in ("write_word", "call") else [len(d)] + list(d)
            for b in data:
                msg.append(b); seq.append(("w", b))
            if kind == "write_byte":
                regs[cmd] = d
            elif kind == "write_word":
                regs[cmd] = d
            elif kind == "block_write":
                regs[cmd] = bytes(d)
            if kind != "call":
                if pec:
                    seq.append(("w", p8(msg)))
                seq.append(("P",))
                continue
        seq += [("Sr",), ("ar", a)]
        msg.append(a << 1 | 1)
        v = regs.get(cmd)
        if kind == "read_byte":
            data = [v & 0xFF]
        elif kind == "read_word":
            data = [v & 0xFF, v >> 8]
        elif kind == "block_read":
            data = [len(v)] + list(v)
        else:
            r = call[3] + 1
            data = [r & 0xFF, r >> 8]
        for b in data:
            msg.append(b); seq.append(("r", b))
        if pec:
            seq.append(("r", p8(msg)))
        seq.append(("P",))

    def ok(lines):
        got = [x for x in text(lines) if x.startswith(("Address", "Data", "Start", "Stop"))]
        exp = []
        for s in seq:
            if s[0] == "S":
                exp.append("Start")
            elif s[0] == "Sr":
                exp.append("Start repeat")
            elif s[0] == "P":
                exp.append("Stop")
            elif s[0] == "aw":
                exp.append(f"Address write: {s[1]:02X}")
            elif s[0] == "ar":
                exp.append(f"Address read: {s[1]:02X}")
            elif s[0] == "w":
                exp.append(f"Data write: {s[1]:02X}")
            else:
                exp.append(f"Data read: {s[1]:02X}")
        return got == exp
    return [Judge("smbus_all", ["i2c:scl=scl:sda=sda"], {"scl": 0, "sda": 1}, ok, "sda",
                  ann="i2c=start:repeat-start:stop:address-read:address-write:data-read:data-write",
                  note="sigrok i2c: every START, address, data byte (the PEC among them) and STOP")]


def __getattr__(name):
    if name == "JUDGES":
        return _judges()
    raise AttributeError(name)
