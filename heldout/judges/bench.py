"""What every judge of heldout/judges shares: a recorder at the pins, scripted parties, and the verdict.

A judge reads three things and nothing else: the levels on the pins, which of them the device under test was driving,
and the words that passed between it and its host. The device is the chip in the simulator, the chip's Verilog, or a
reference written in Python (`Reference`), which stands in for the chip when a judge is itself tested."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [p for p in (str(REPO / "sw"),) if p not in sys.path]

from escmodels.board import Board, Device  # noqa: E402
from escmodels.host import Replay  # noqa: E402

LOW, HIGH, FREE = 0, 1, 2          # what the device under test does to a pin
NEVER = 1 << 62


class Scope(Board):
    """The board, with every change of a level and of the device's drive written down."""

    def __init__(self, *devices, pullups=0xFF, wire=None):
        super().__init__(*devices, pullups=pullups, record=False)
        self.levels = [[(-1, pullups >> p & 1)] for p in range(8)]     # pin -> [(tick, level)]
        self.drives = [[(-1, FREE)] for _ in range(8)]                 # pin -> [(tick, LOW/HIGH/FREE)]
        self._io = (0, 0)
        self.wire = wire                                               # (t, level) -> level: a planted fault
        self.skew = 0                                                  # what `later` added to the chip's counter

    def __call__(self, t, out, oe):
        t -= self.skew
        before = self.bus
        level = super().__call__(t, out, oe)
        if t < 0:
            return level
        if self.wire is not None:
            level = self.bus = self.wire(t, level)
        if level != before:
            for p in range(8):
                if (level ^ before) >> p & 1:
                    self.levels[p].append((t, level >> p & 1))
        if (out, oe) != self._io:
            self._io = (out, oe)
            for p in range(8):
                now = (out >> p & 1) if oe >> p & 1 else FREE
                if now != self.drives[p][-1][1]:
                    self.drives[p].append((t, now))
        return level


class Party(Device):
    """Someone on the wire. `script` is a generator that yields (mask, deadline): it goes on when a pin of the mask has
    changed or the deadline has come. It reads `self.t` and `self.bus`, and pulls pins with `self.low` and `self.high`."""

    def __init__(self, ns_per_tick):
        self.ns = ns_per_tick
        self.low = self.high = 0
        self.t, self.bus = -1, 0xFF
        self._gen, self._mask, self._until = None, 0, 0
        self.said: list[str] = []

    def ticks(self, us):
        return max(1, round(us * 1000 / self.ns))

    def errors(self):
        return []                      # a judge reads the pins, not the party's opinion

    def wait(self, us):
        yield 0, self.t + self.ticks(us)

    def level(self, pin):
        return self.bus >> pin & 1

    def until(self, pin, level, us=None):
        """Wait for a level. True when it came, False when `us` went by first."""
        end = NEVER if us is None else self.t + self.ticks(us)
        while self.level(pin) != level:
            if self.t >= end:
                return False
            yield 1 << pin, end
        return True

    def pull(self, pin, level):
        """0 pulls low, 1 drives high, FREE lets go."""
        b = 1 << pin
        self.low = self.low | b if level == LOW else self.low & ~b
        self.high = self.high | b if level == HIGH else self.high & ~b

    def step(self, t, bus):
        if self._gen is None:
            self.t, self.bus = t, bus
            self._gen = self.script()
            self._advance()
        elif (bus ^ self.bus) & self._mask or t >= self._until:
            self.t, self.bus = t, bus
            self._advance()
        return self.low, self.high

    def _advance(self):
        try:
            self._mask, self._until = next(self._gen)
            if self._until <= self.t:
                self._until = self.t + 1
        except StopIteration:
            self._mask, self._until = 0, NEVER

    def script(self):
        return
        yield


class Host(Replay, Device):
    """The host of one context. `script(self)` is a generator that yields to let time pass. It takes a word from the
    program every `poll` ticks and pushes only when there is room, as a real host that reads STATUS does."""

    def __init__(self, script, ctx=0, poll=400):
        self.ctx, self.poll, self.drain = ctx, poll, (ctx,)
        self.received = {ctx: []}
        self.log: list[tuple[int, int, int]] = []
        self.pops: list[int] = []
        self.pushes: list = []
        self.machine, self._gen, self._script, self.done = None, None, script, False
        self.taken = 0
        self.t = 0
        self.repeats = False           # see `follow`
        self.later = 0                 # set by a script: move the chip's counter on (see `later`)

    @property
    def tape(self):
        return self.machine.tape

    def follow(self, iss_host):
        """For the host beside the Verilog: it repeats the simulator's pushes, and its script does not run. The tape
        is the simulator's, which the co-simulation compares with the Verilog's."""
        super().follow(iss_host)
        self.done, self.pops, self.machine, self.repeats = iss_host.done, iss_host.pops, iss_host.machine, True

    # for the script
    def push(self, word):
        while len(self.machine.ctx[self.ctx].rx) >= 2:
            yield
        self.machine.host_rx_push(self.ctx, word)
        self.log.append((self.t, self.ctx, word))
        yield                          # one push at a time

    def reply(self, ticks=NEVER):
        end = self.t + ticks
        while len(self.words) <= self.taken:
            if self.t >= end:
                return None
            yield
        self.taken += 1
        return self.words[self.taken - 1]

    def ask(self, word, ticks=NEVER):
        yield from self.push(word)
        return (yield from self.reply(ticks))

    def pause(self, ticks):
        end = self.t + ticks
        while self.t < end:
            yield

    @property
    def words(self):
        return self.received[self.ctx]

    @property
    def asked(self):
        return [w for _, _, w in self.log]

    # the bench's side
    def step(self, t, bus):
        if self.machine is None or self.repeats or t % self.poll:
            return 0, 0
        self.t = t
        w = self.machine.host_tx_pop(self.ctx)
        if w is not None:
            self.words.append(w)
            self.pops.append(t)
        if self._gen is None:
            self._gen = self._script(self)
        if not self.done:
            try:
                next(self._gen)
            except StopIteration:
                self.done = True
        return 0, 0


class Reference(Party):
    """Stands in for the chip: mailboxes of two words, and pins it drives itself."""

    class _Ctx:
        def __init__(self):
            self.rx, self.tx = [], []

    def __init__(self, ns_per_tick, ctx=0):
        super().__init__(ns_per_tick)
        self.ctx = {ctx: self._Ctx()}
        self.me = self.ctx[ctx]
        self.out = self.oe = 0

    def host_rx_push(self, k, w):
        if len(self.ctx[k].rx) < 2:
            self.ctx[k].rx.append(w)

    def host_tx_pop(self, k):
        return self.ctx[k].tx.pop(0) if self.ctx[k].tx else None

    def drive(self, pin, state):
        b = 1 << pin
        self.oe = self.oe & ~b if state == FREE else self.oe | b
        self.out = self.out | b if state == HIGH else self.out & ~b

    def take(self, us=None):
        end = NEVER if us is None else self.t + self.ticks(us)
        while not self.me.rx:
            if self.t >= end:
                return None
            yield 0, self.t + 4
        return self.me.rx.pop(0)

    def tell(self, word):
        while len(self.me.tx) >= 2:
            yield 0, self.t + 4
        self.me.tx.append(word)

    def run(self, scope, ticks):
        bus = scope.pullups
        for t in range(ticks):
            self.step(t, bus)
            bus = scope(t, self.out, self.oe)
        return self


class Verdict:
    """PASS, FAIL with the rules broken, or INCOMPLETE: a run that shows too little is never a pass."""

    def __init__(self):
        self.findings: list[tuple[str, int, str]] = []
        self.missing: list[str] = []
        self.counts: dict[str, int] = {}

    def broke(self, rule, t, text):
        self.findings.append((rule, t, text))

    def lacks(self, text):
        self.missing.append(text)

    def count(self, what, n=1):
        self.counts[what] = self.counts.get(what, 0) + n

    @property
    def status(self):
        return "FAIL" if self.findings else "INCOMPLETE" if self.missing else "PASS"

    @property
    def rules(self):
        return sorted({r for r, _, _ in self.findings})

    def lines(self):
        return [f"{r}: t={t}: {x}" for r, t, x in self.findings] + [f"incomplete: {x}" for x in self.missing]


def edges(scope, *pins):
    """[(tick, pin, level)] of these pins in order of time."""
    return sorted((t, p, v) for p in pins for t, v in scope.levels[p][1:])


def at(changes, t):
    """The value at tick t of a list of changes [(tick, value)]."""
    lo, hi = 0, len(changes)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if changes[mid][0] <= t else (lo, mid)
    return changes[lo][1]


def image(program: str, equ: dict, source: str | None = None):
    """The program from firmware/, or from `source`, assembled with today's assembler."""
    from escasm import assemble
    text = source if source is not None else (REPO / "firmware" / program).read_text(encoding="utf-8")
    return assemble("".join(f".equ {k}, {v}\n" for k, v in equ.items()) + text, base_dir=REPO / "firmware", name=program)


def simulate(img, scope, host, ticks, step=1000, junk=0):
    """Run the chip in the simulator for `ticks`. Tape words the image does not load hold a pattern, xored with `junk`:
    the SRAM powers up undefined."""
    from esciss import Machine
    m = Machine(img, board=scope, record=False)
    for i in set(range(256)) - set(img.tape_used):
        m.tape[i] = (0xA5A50000 | i * 0x0101) ^ junk
    if host is not None:
        host.machine = m
    done = 0
    while done < ticks:
        n = min(step, ticks - done)
        m.run(n, stop_when_idle=False)
        done += n
        if host is not None and host.later:
            later(m, scope, *host.later)
            host.later = 0
    return m


def later(m, scope, by, running):
    """Injected state, simulator only: the chip's 32-bit counter moves on by `by` ticks, as if that time had gone by with
    nothing happening on the wire. The contexts in `running` keep their schedule, the others stay behind as a waiting
    program does. The world outside does not see the jump."""
    assert by % 4 == 0
    m.now += by
    scope.skew += by
    for k, x in enumerate(m.ctx):
        for f in x.inflight:
            f.commit_tick += by
        if k in running:
            x.tmr = x.tmr + by & 0xFFFFFFFF
            for e in x.fifo:
                e.deadline = e.deadline + by & 0xFFFFFFFF
        else:
            assert not x.fifo, f"context {k} still had events to come"
            x.passed = True            # its deadline went by in that time, and the chip remembers that
