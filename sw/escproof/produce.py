"""Find the states a certificate needs: an abstract interpretation with the kernel's step.

Untrusted. It joins states at merge points and, after WIDEN visits to one PC, widens any
bound that still moves. Whatever it produces, escproof.kernel decides.
"""

from __future__ import annotations

from esciss.decode import decode

from .kernel import Rejected, State, entry_state, step

WIDEN = 12
LIMIT = 50_000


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
    return State(a.lr | b.lr, _hull(a.lead, b.lead), tuple(_hull(x, y) for x, y in zip(a.regs, b.regs)), events)


def widen(old: State, new: State) -> State:
    moved = lambda o, n: None if o != n else n
    events = [(k, -1, hi if (o is not None and hi == o[2]) else 1 << 29, rel)
              for (k, lo, hi, rel), o in zip(new.events, [None] * (len(new.events) - len(old.events)) + list(old.events))]
    return State(new.lr, moved(old.lead, new.lead), tuple(moved(o, n) for o, n in zip(old.regs, new.regs)), events)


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
