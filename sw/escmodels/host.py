"""Host model for mailbox traffic: the same schedule drives the ISS (through its API)
and the RTL co-simulation (the harness reads `pushes`, `drain` and `poll`)."""

from __future__ import annotations

from .board import Device


class HostScript(Device):
    """Host model: pushes mailbox words at given ticks; optionally polls (drains) TX
    mailboxes every `poll` ticks, as an SPI host would (one MBX_POP at 1 MHz SCK
    takes ~1400 ticks, so poll >= 1400 is the realistic rate)."""

    def __init__(self, pushes, drain=(), poll=1400):
        self.pushes = sorted(pushes)   # (t, ctx, word)
        self.drain, self.poll = tuple(drain), poll
        self.received = {k: [] for k in self.drain}
        self.machine = None

    def step(self, t, bus):
        if self.machine is None:
            return 0, 0
        while self.pushes and self.pushes[0][0] <= t:
            _, ctx, word = self.pushes.pop(0)
            self.machine.host_rx_push(ctx, word)
        if self.drain and t % self.poll == 0:
            for k in self.drain:
                v = self.machine.host_tx_pop(k)
                if v is not None:
                    self.received[k].append(v)
        return 0, 0


class Replay:
    """For a host whose pushes depend on the run (flow control, answers to what it reads): it
    keeps `log`, every push as (tick, ctx, word). The RTL co-simulation cannot ask such a host
    during the run, so test/cosim/test_cosim.py runs the ISS first and then calls the RTL
    twin's `follow` with the ISS's host: the twin pushes the same words at the same ticks, as a
    HostScript, which is exact while the two runs agree, and the co-simulation checks that
    commit by commit. The host's drain must be HostScript's (one pop per context at each tick
    that is a multiple of `poll`), which the RTL run repeats."""

    def follow(self, iss_host):
        self.pushes = sorted(iss_host.log)
        # the twin's own record of its pushes is the schedule it replays (its step, which
        # records them on the ISS, does not run on the RTL), so a check of the pushes reads them
        self.log = list(self.pushes)
        if hasattr(self, "pushed"):
            self.pushed = [(t, k) for t, k, _ in self.pushes]

    def rebuild(self):
        """After the RTL run, for a host that derives results from what it reads (REBUILD set):
        the RTL run records the words the twin pops (`received`) but never runs its `step`, so
        results built in `step` would stay empty. This runs the twin's own `step` once more over
        those words, in order, on a stand-in machine whose pushes go nowhere, so the results come
        from the RTL's words. The host's state must depend on the words read, not on when."""
        words = {k: list(v) for k, v in self.received.items()}
        saved, fake = self.machine, _Pops(words)
        log = list(getattr(self, "log", []))  # the pushes made on the RTL, kept as they are
        self.received = {k: [] for k in words}
        self.machine = fake
        t = 0
        while fake.left():
            self.step(t, None)
            t += self.poll
        for _ in range(4):                    # let the last word's handling finish
            self.step(t, None)
            t += self.poll
        self.machine = saved
        self.log = log


class _Pops:
    """Replay.rebuild's stand-in machine: host_tx_pop gives back the words the RTL's host
    popped, in order; pushes go nowhere, and every RX mailbox has room."""

    class _Ctx:
        rx: tuple = ()

    def __init__(self, words: dict):
        self.words = {k: list(v) for k, v in words.items()}
        self.ctx = [self._Ctx() for _ in range(4)]

    def host_tx_pop(self, k):
        q = self.words.get(k)
        return q.pop(0) if q else None

    def host_rx_push(self, k, w):
        pass

    def left(self) -> int:
        return sum(len(v) for v in self.words.values())


class HostFeed(Replay, Device):
    """Host model with flow control, as a host that reads STATUS before it pushes: each context
    in `queues` ({ctx: [word, ...]}) gets its next word only while its RX mailbox has room, so
    no push is ever lost (a push into a full mailbox is dropped, sec. 7.5). `gap` is the ticks
    one push takes on the host link (an SPI MBX_PUSH), so pushes to all contexts together are
    at least that far apart; words can be added to `queues` while the run goes on. `pushed`
    records (tick, ctx) for every push, `drain` TX mailboxes are emptied as HostScript does."""

    def __init__(self, queues=None, gap: int = 1, drain=(), poll: int = 1400, start: int = 0):
        self.queues = {k: list(v) for k, v in (queues or {}).items()}
        self.gap, self.start, self.drain, self.poll = gap, start, tuple(drain), poll
        self.received = {k: [] for k in self.drain}
        self.pushed: list[tuple[int, int]] = []
        self.log: list[tuple[int, int, int]] = []
        self.machine = None
        self._next = start
        self._turn = 0

    def step(self, t, bus):
        m = self.machine
        if m is None:
            return 0, 0
        if t >= self._next:
            ks = sorted(self.queues)
            for i in range(len(ks)):              # round robin over contexts with work and room
                k = ks[(self._turn + i) % len(ks)]
                if self.queues[k] and len(m.ctx[k].rx) < 2:
                    w = self.queues[k].pop(0)
                    m.host_rx_push(k, w)
                    self.pushed.append((t, k))
                    self.log.append((t, k, w))
                    self._turn = (self._turn + i + 1) % len(ks)
                    self._next = t + self.gap
                    break
        if self.drain and t % self.poll == 0:
            for k in self.drain:
                v = m.host_tx_pop(k)
                if v is not None:
                    self.received[k].append(v)
        return 0, 0
