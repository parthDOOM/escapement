"""The trusted part of escproof: check an admission certificate against an exact image.

A certificate gives, for every reachable program counter of one context, one or more abstract
states at the instruction's first commit attempt, with every time an offset from that tick:

  lr      the possible return addresses
  lead    tmr - now as an interval, or null when unknown. The true difference, not a 32-bit
          one: the chip remembers that a timer has passed (section 7.3), so it can fall behind
          without end, and a lower end of -WINDOW stands for that or anything less. Writing
          tmr judges its new value as a 32-bit one again
  regs    for r0..r5, the register minus now as an interval when it holds a time, else null
  events  the FIFO entries, oldest first: their kinds, an interval for deadline - now, and
          deadline - tmr when that is exact (rel). A lower end of 0 or more says the entry is
          there. One with a lower end of -1 may be missing, with every older one: when rel is
          known, only because that deadline has passed; when rel is null, for any reason
  zrx     (optional) the previous instruction was RXREADY, so Z = 0 means a word is waiting
  rxne    (optional) the context's RX mailbox holds a word: only the context's own POP takes
          one out (the host only pushes, and a restart is a new entry), so it stays until then

Two paths that queued different numbers of entries need a state each: no one state covers both
exactly, and the checks below would take a wait of the one path for a wait of the other.

The kernel accepts when the entry state is covered, every successor of every listed
state is covered by one of the successor's listed states, and every event admission meets the
rules of docs/11-SEMANTICS.md section 6.2: the deadline is at least one tick after the
commit and less than 2^31 ahead (PAST), later than the newest pending entry (ORDER), the
FIFO has a free entry (no WAIT), and a DRIVE names only pins the context owns (OWNER).
That is the property escert certifies as CHECKED, for the instructions listed in
SUPPORTED, a context that does not span, and the configuration in the binding. A context's place
in the schedule comes with the image (section 3): the slot of its first fetch, and `gap`, the ticks
from a completed commit to the next one: 4, or 2 in a paired context, where only an LDT takes 4.

The kernel does not search: it applies `step()` once per listed state. The producer that
finds the states (escproof.produce) is not trusted.
"""

from __future__ import annotations

from esciss.decode import decode

INF = float("inf")
STRIDE = 4                      # a waiting instruction is tried again every 4 ticks, paired or not (section 7.3)
REGS = 6                        # general registers, r0 to r5 (section 2)
WINDOW = (1 << 31) - 1          # offsets beyond the modular window are unknown
EVENTS = {"EMIT": "DRIVE", "EMITR": "DRIVE", "EMITX": "DRIVE", "SAMPLE": "SAMPLE"}
WAITS = {"WAITT", "WAITP", "POP", "PUSH", "GETI"}
PLAIN = {"ADDI", "ADDT", "ADDTR", "SETT", "RDTIME", "MOV", "MOVI", "MOVHI", "OR", "AND", "XOR", "SHL", "SHR",
         "ADD", "SUB", "CMP", "CMPI", "TSTI", "GETP", "LDSH", "STSH", "LDLC", "IRQ", "NOP",
         "LDT", "STT",   # LDT and STT wait only in a line-unit cycle of their own context (section 7.6);
                         # a context in this subset never uses the line unit
         "RXREADY", "TXREADY"}   # one slot each, and they write only Z (section 7.5)
FLOW = {"JMP", "JZ", "JNZ", "JC", "JNC", "DJNZ", "CALL", "RET", "HALT"}
SUPPORTED = set(EVENTS) | WAITS | PLAIN | FLOW
READS_ONLY_RD = {"TSTI", "CMP", "CMPI"}         # every other instruction with an rd field writes it


class Rejected(ValueError):
    pass


def iv(lo, hi):
    """An interval; None when either end leaves the window (unknown)."""
    if lo == -INF or hi == INF or lo < -WINDOW or hi > WINDOW:
        return None
    return (int(lo), int(hi))


def shift(x, a, b):
    """x - delta for delta in [a, b]."""
    return None if x is None else iv(x[0] - b, x[1] - a)


def fall(lead, a, b):
    """The lead after delta in [a, b] ticks: it falls behind without wrapping."""
    return None if lead is None else (int(max(lead[0] - b, -WINDOW)), int(max(lead[1] - a, -WINDOW)))


def within(small, big):
    if big is None:
        return True
    return small is not None and big[0] <= small[0] and small[1] <= big[1]


class State:
    __slots__ = ("lr", "lead", "regs", "events", "zrx", "rxne")

    def __init__(self, lr=frozenset(), lead=None, regs=(None,) * REGS, events=(), zrx=False, rxne=False):
        self.lr, self.lead, self.regs, self.events = frozenset(lr), lead, tuple(regs), tuple(events)
        self.zrx, self.rxne = zrx, rxne

    def to_json(self):
        d = {"lr": sorted(self.lr), "lead": self.lead and list(self.lead),
             "regs": [r and list(r) for r in self.regs],
             "events": [[sorted(k), lo, hi, rel] for k, lo, hi, rel in self.events]}
        d.update({k: True for k in ("zrx", "rxne") if getattr(self, k)})
        return d

    @classmethod
    def from_json(cls, d):
        try:
            pair = lambda x: None if x is None else (int(x[0]), int(x[1]))
            events = tuple((frozenset(e[0]), int(e[1]), int(e[2]), None if e[3] is None else int(e[3]))
                           for e in d["events"])
            state = cls(frozenset(int(p) for p in d["lr"]), pair(d["lead"]), tuple(pair(r) for r in d["regs"]),
                        events, d.get("zrx", False), d.get("rxne", False))
        except (AttributeError, KeyError, TypeError, ValueError, IndexError, OverflowError) as error:
            raise Rejected(f"malformed state: {error}") from None
        if not isinstance(state.zrx, bool) or not isinstance(state.rxne, bool):
            raise Rejected("malformed state: zrx and rxne are true or false")
        if len(state.regs) != REGS or len(state.events) > 4:
            raise Rejected("malformed state: six registers and at most four events")
        for x in (state.lead, *state.regs):
            if x is not None and not (-WINDOW <= x[0] <= x[1] <= WINDOW):
                raise Rejected("malformed state: an empty or out-of-window interval")
        for kinds, lo, hi, rel in state.events:
            if (not kinds or not kinds <= {"DRIVE", "SAMPLE"} or not -1 <= lo <= hi <= WINDOW or hi < 0
                    or not (rel is None or -WINDOW <= rel <= 0)):
                raise Rejected("malformed state: bad event entry")
        return state


def passed(rel, lead) -> bool:
    """The deadline tmr + rel has passed for every lead in the interval."""
    return lead is not None and lead[1] + rel < 0


def covers(big: State, small: State) -> bool:
    if not small.lr <= big.lr or not within(small.lead, big.lead):
        return False
    if (big.zrx and not small.zrx) or (big.rxne and not small.rxne):
        return False
    if not all(within(s, b) for s, b in zip(small.regs, big.regs)):
        return False
    if len(small.events) > len(big.events):
        return False
    extra = len(big.events) - len(small.events)
    # The entries `small` does not have: `big` must allow each to be missing. One with an exact
    # deadline is missing only when that deadline has passed; a path that never queued it is not
    # covered, or a wait for a FIFO entry would be taken for certain where there is none.
    for _, lo, _, rel in big.events[:extra]:
        if lo != -1 or not (rel is None or passed(rel, small.lead)):
            return False
    for (sk, slo, shi, srel), (bk, blo, bhi, brel) in zip(small.events, big.events[extra:]):
        if not sk <= bk or slo < blo or shi > bhi or (brel is not None and srel != brel):
            return False
    return True


def advance(s: State, a, b, lead=False):
    """Time passes by delta in [a, b]: offsets fall, entries that have retired go."""
    events = []
    for kinds, lo, hi, rel in s.events:
        lo, hi = max(lo - b, -1) if b != INF else -1, hi - a
        if hi >= 0:
            events.append((kinds, int(lo), int(hi), rel))
    return State(s.lr, s.lead if lead else fall(s.lead, a, b), tuple(shift(r, a, b) for r in s.regs), events)


def refine(s: State) -> State:
    """Use deadline - tmr to tighten each entry's interval while the lead is known."""
    if s.lead is None:
        return s
    events = []
    for kinds, lo, hi, rel in s.events:
        if rel is not None:
            lo, hi = max(lo, s.lead[0] + rel, -1), min(hi, s.lead[1] + rel)
            if hi < 0:
                continue
        events.append((kinds, lo, hi, rel))
    return State(s.lr, s.lead, s.regs, events)


def later_by(rel, imm):
    """deadline - tmr after tmr moved on by imm; None once it leaves the window, where the 32-bit
    comparison the chip makes no longer orders the two."""
    return None if rel is None or rel - imm < -WINDOW else rel - imm


def ceil4(x):
    return -(-x // STRIDE) * STRIDE


def step(pc, inst, s: State, owned: int, gap=STRIDE):
    """Obligations at this instruction and its successors' states. Raises Rejected."""
    name, f = inst.name, inst.f
    if name not in SUPPORTED:
        raise Rejected(f"PC {pc}: {name} is outside the supported subset")
    zrx, rxne = s.zrx, s.rxne
    s = refine(s)
    # Wait: the attempt tick is now; the commit is delta in [a, b] later (a multiple of 4).
    lead_at_commit = s.lead
    if name in {"WAITT", "WAITP"} and s.lead is not None:
        lo, hi = s.lead
        parts = []
        if lo <= 0:
            parts.append((lo, min(hi, 0)))
        if hi >= 1:                                  # waits until reached: -3 .. 0 at the commit
            parts.append((-3, 0) if name == "WAITT" else (-3, hi))
        lead_at_commit = (min(p[0] for p in parts), max(p[1] for p in parts))
        a = 0 if lo <= 0 or name == "WAITP" else ceil4(lo)
        b = ceil4(hi) if hi > 0 else 0
        s = advance(s, a, b)
        s = refine(State(s.lr, lead_at_commit, s.regs, s.events))
    elif name == "WAITT":
        # Timer unknown: WAITT still commits only once the timer has passed.
        s = advance(s, 0, INF)
        s = refine(State(s.lr, (-WINDOW, 0), s.regs, s.events))
    elif name == "POP" and rxne:
        pass                         # a word is waiting: it commits at this attempt (section 7.5)
    elif name in {"WAITT", "WAITP", "POP", "PUSH"}:
        s = advance(s, 0, INF)
    elif name == "GETI":
        samples = [hi for kinds, _, hi, _ in s.events if "SAMPLE" in kinds]
        s = advance(s, 0, (max(samples) // STRIDE + 1) * STRIDE if samples else 0)
        # It commits only when no SAMPLE entry is present during its cycle. An entry that is a
        # DRIVE on another path is still there on that one, and simply missing on this.
        s = State(s.lr, s.lead, s.regs, [e if "SAMPLE" not in e[0] else (frozenset({"DRIVE"}), -1, e[2], None)
                                         for e in s.events if e[0] != {"SAMPLE"}])
    lead, regs, events = s.lead, list(s.regs), list(s.events)
    # Effects at the commit tick (offsets relative to it).
    if name in EVENTS:
        pending = [i for i, e in enumerate(events) if e[2] >= 1]     # after retirement at E_c
        if len(pending) >= 4:
            # A full FIFO makes the admission WAIT until its head retires (section 6.2 step 1).
            # If the head were still there and the FIFO not full, a later entry would have
            # retired before it, which deadline order forbids: either way the head is gone.
            head = pending[0]
            _, hlo, hhi, hrel = events[head]
            a, b = 0, ceil4(hhi)
            exact = None
            # With an entry of unknown rel that may be missing, the FIFO may not be full and there
            # may be no wait: [0, b] and the lead less 0 to b allow for that.
            room = any(events[i][1] <= 0 and events[i][3] is None for i in pending)
            if lead is not None and hrel is not None and not room:
                # The head's deadline is tmr + hrel, and tmr does not move while the admission
                # waits. A wait ends at the first attempt c' with the head retired: c' >= d and
                # c' - 4 < d, so tmr - c' is in [-hrel - 3, -hrel], and the wait c' - c lies in
                # [lead.lo + hrel, lead.hi + hrel + 3]. The head is still there exactly when
                # d - c = lead + hrel >= 1; when it has retired (lead <= -hrel) there is no wait
                # and the lead is unchanged.
                skip = hlo <= 0 and lead[0] + hrel <= 0
                wait = hhi >= 1 and lead[1] + hrel >= 1
                if not skip and not wait:
                    raise Rejected(f"PC {pc}: {name} has no consistent FIFO state")
                a = 0 if skip else max(0, lead[0] + hrel)
                b = max(a, min(b, lead[1] + hrel + 3)) if wait else 0
                parts = ([(lead[0], min(lead[1], -hrel))] if skip else []) + ([(-hrel - 3, -hrel)] if wait else [])
                exact = (min(p[0] for p in parts), max(p[1] for p in parts))
            # The head goes, and with it anything older; the rest have at least 0 more ticks.
            waited = advance(State(s.lr, lead, regs, events[head + 1:]), a, b)
            lead, regs = waited.lead, list(waited.regs)
            if exact is not None and lead is not None:
                lead = (max(lead[0], exact[0]), min(lead[1], exact[1]))
                if lead[0] > lead[1]:
                    raise Rejected(f"PC {pc}: {name} has no consistent lead after the FIFO wait")
            events = list(waited.events)
        pending = [e for e in events if e[2] >= 1]
        if lead is None or lead[0] < 1 or lead[1] >= WINDOW:
            raise Rejected(f"PC {pc}: {name} deadline is not provably ahead of the commit (lead {lead})")
        # The newest entry the chip holds may be any of these, since each may be missing.
        if not all(e[3] < 0 if e[3] is not None else lead[0] > e[2] for e in pending):
            raise Rejected(f"PC {pc}: {name} may not be later than the newest pending entry")
        if EVENTS[name] == "DRIVE" and f["mask"] & ~owned:
            raise Rejected(f"PC {pc}: {name} drives a pin the context does not own")
        if EVENTS[name] == "DRIVE" and not f["mask"]:
            raise Rejected(f"PC {pc}: {name} with an empty mask")
        events = [e for e in events if e[2] >= 0] + [(frozenset({EVENTS[name]}), lead[0], lead[1], 0)]
    elif name == "RDTIME":
        regs[f["rd"]] = (0, 0)
    elif name == "ADDI":
        r = regs[f["rd"]]
        regs[f["rd"]] = None if r is None else iv(r[0] + f["imm"], r[1] + f["imm"])
    elif name == "MOV":
        regs[f["rd"]] = regs[f["rs"]]
    elif name == "SETT":
        lead = regs[f["rs"]]
        events = [(k, lo, hi, None) for k, lo, hi, _ in events]
    elif name == "ADDT":
        # From "or anything less" the new value may be any 32-bit one, coming ones included.
        lead = None if lead is None or lead[0] == -WINDOW else iv(lead[0] + f["imm"], lead[1] + f["imm"])
        events = [(k, lo, hi, later_by(rel, f["imm"])) for k, lo, hi, rel in events]
    elif name == "ADDTR":
        lead = None
        events = [(k, lo, hi, None) for k, lo, hi, _ in events]
    elif "rd" in f and name not in READS_ONLY_RD:
        regs[f["rd"]] = None
    elif name == "LDT":
        regs[f["ra"]] = None
    if name == "CALL" and pc == 255:                 # its return address is outside the page
        raise Rejected(f"PC {pc}: PC_RANGE")
    gap = STRIDE if name == "LDT" else gap            # the one it does not fetch beyond (section 3)
    after = advance(State(s.lr, lead, regs, events), gap, gap)
    if name == "HALT":
        return []
    if name in {"JMP", "CALL"}:
        succ = [f["target"]]
    elif name in {"JZ", "JNZ", "JC", "JNC", "DJNZ"}:
        succ = [pc + 1, f["target"]]
    elif name == "RET":
        if not s.lr:
            raise Rejected(f"PC {pc}: RET with no known return address")
        succ = sorted(s.lr)
    else:
        succ = [pc + 1]
    lr = {pc + 1} if name == "CALL" else after.lr
    # The mailbox: a POP takes the word; right after RXREADY, the edge taken with Z = 0 (JZ's
    # fall-through, JNZ's jump) saw a word, which stays until this context pops it.
    keep = rxne and name != "POP"
    edges = [(p, keep or (zrx and i == (0 if name == "JZ" else 1) and name in {"JZ", "JNZ"}))
             for i, p in enumerate(succ)]
    return [(p, State(lr, after.lead, after.regs, after.events, name == "RXREADY", ne)) for p, ne in edges]


def entry_state(slot):
    """First commit attempt of a context after a start or restart: tmr is the frame's first tick, the first
    fetch is in `slot` and the attempt 3 ticks later; lr is 0 (docs/11-SEMANTICS.md sections 3 and 9)."""
    return State(lr={0}, lead=(-(slot + 3), -(slot + 3)))


def check(slot, gap, words, entry, owned, invariants: dict) -> int:
    """Accept or raise Rejected. words: the context's page; invariants: pc -> list of State."""
    if not any(covers(state, entry_state(slot)) for state in invariants.get(entry, ())):
        raise Rejected("the entry state is not covered")
    for pc, state in ((pc, state) for pc, states in invariants.items() for state in states):
        if not 0 <= pc < min(len(words), 256):
            raise Rejected(f"PC {pc} is outside the page")
        inst = decode(words[pc])
        if inst is None:
            raise Rejected(f"PC {pc}: illegal instruction")
        for succ, nxt in step(pc, inst, state, owned, gap):
            if succ > 255:
                raise Rejected(f"PC {pc}: PC_RANGE")
            if not invariants.get(succ):
                raise Rejected(f"PC {pc}: successor {succ} has no certified state")
            if not any(covers(state, nxt) for state in invariants[succ]):
                raise Rejected(f"PC {pc} -> {succ}: no certified state covers {nxt.to_json()}")
    return sum(map(len, invariants.values()))
