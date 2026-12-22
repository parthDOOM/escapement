"""Find the states a certificate needs: an abstract interpretation with the kernel's step.

Untrusted. It joins states at merge points and, after WIDEN visits to one PC, widens any
bound that still moves. Whatever it produces, escproof.kernel decides.
"""

from __future__ import annotations

from esciss.decode import decode

from .kernel import WINDOW, Rejected, State, entry_state, step

WIDEN = 48
LIMIT = 200_000


def _hull(a, b):
    if a is None or b is None:
        return None
    return (min(a[0], b[0]), max(a[1], b[1]))


def join(a: State, b: State) -> State:
    n = max(len(a.events), len(b.events))
    pad = lambda ev: [None] * (n - len(ev)) + list(ev)
    events = []
    for x, y in zip(pad(a.events), pad(b.events)):
        if x is None or y is None:
            k, lo, hi, rel = x or y
            events.append((k, -1, hi, rel))
        else:
            events.append((x[0] | y[0], min(x[1], y[1]), max(x[2], y[2]), x[3] if x[3] == y[3] else None))
    return State(a.lr | b.lr, _hull(a.lead, b.lead), tuple(_hull(x, y) for x, y in zip(a.regs, b.regs)), events,
                 a.zrx and b.zrx, a.rxne and b.rxne)


# Widening with thresholds: a bound that still moves jumps to the next rung of a fixed ladder
# instead of becoming unknown, so a lower bound of 1 (a deadline ahead of the commit) or a
# window-sized upper bound survives a late join. Each bound can jump only finitely often.
DOWN = [1, 0, -3, -4] + [-(1 << k) for k in range(3, 31)] + [-WINDOW]
UP = [1 << k for k in range(0, 31)]


def _down(x):
    return next(t for t in DOWN if t <= x)


def _up(x):
    return next((t for t in UP if t >= x), None)


def _widen_iv(o, n):
    if o is None or n is None:
        return None
    lo = n[0] if n[0] >= o[0] else _down(n[0])
    hi = n[1] if n[1] <= o[1] else _up(n[1])
    return None if hi is None or hi >= WINDOW else (lo, hi)


def widen(old: State, new: State) -> State:
    olds = [None] * (len(new.events) - len(old.events)) + list(old.events)
    events = []
    for (k, lo, hi, rel), o in zip(new.events, olds):
        if o is None or hi > o[2]:
            hi = _up(hi) or (1 << 30)
        events.append((k, -1 if o is None or lo < o[1] else lo, hi, rel))
    return State(new.lr, _widen_iv(old.lead, new.lead), tuple(_widen_iv(o, n) for o, n in zip(old.regs, new.regs)),
                 events, new.zrx, new.rxne)


def produce(k, words, entry, owned) -> dict:
    """pc -> State covering every reachable state, or raise Rejected with the obligation."""
    states = {entry: entry_state(k)}
    visits = {}
    work = [entry]
    rounds = 0
    while work:
        rounds += 1
        if rounds > LIMIT:
            raise Rejected("the producer did not reach a fixed point")
        pc = work.pop()
        inst = decode(words[pc])
        if inst is None:
            raise Rejected(f"PC {pc}: illegal instruction")
        for succ, nxt in step(pc, inst, states[pc], owned):
            old = states.get(succ)
            if old is None:
                states[succ] = nxt
            else:
                merged = join(old, nxt)
                if merged.to_json() == old.to_json():
                    continue
                visits[succ] = visits.get(succ, 0) + 1
                states[succ] = widen(old, merged) if visits[succ] > WIDEN else merged
            work.append(succ)
    return states
