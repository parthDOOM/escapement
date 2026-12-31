"""escert: static timing certificates for Escapement firmware (D-11).

For each context, prove that no admission fault (ADMIT/MASK, OWNER, PAST, ORDER,
CONFIG) can occur for ANY input behaviour, and give a lower bound on the
hardware's own `min_lead` telemetry. The chip measures `min_lead`, so every certificate
is falsifiable on RTL, gates and silicon: a measurement below the bound is a checker bug.

Line unit. The zone also holds `lue`, the end tick of the unit's current or last job,
`lua`, the tick the receiver was last armed, and `ge`, the end tick the last GETL
returned. The unit is abstracted as idle, armed (a reception may be under way: its end is
an input), own (a job the program started: CONFIG ends at c + 9, or c + 17 with ext, CRC
at c + nb, a packet after its deadline) or unknown. Ownership is tracked too: a LINE, GETL
or SEND before the context's first CONFIG commits faults OWNER, and RECV, CRC and SEND do
until that CONFIG completes, or after an OFF until the next CONFIG does (the check comes
before the wait for the running job). A CONFIG faults at its completion (sec. 6.6 step 1)
if its configuration has tx_pins and drives a pin the context does not own (OWNER), or is
invalid (CONFIG); a block not read as constant is POSSIBLE (CONFIG), since an STT or a
receive may change it. SEND needs a configuration with tx_pins (a block not read as
constant may lack them), and an EMIT may not drive a pin the configuration claims. Both
are checked against the configuration in force at the commit: a CONFIG's takes over at its
completion, so until the zone proves that, the old and the new are both possible. GETL
completes in the first slot after the job's end, or at its timeout. SEND is an event that
is dropped (Z = 0) instead of faulting when late, so a late reply is never a fault; escert
reports reply timing separately:

    for every SEND, on paths where the line was quiet while the firmware was busy
    (the packet being answered ended after its GETL began waiting), the bound on
    deadline - ge (the reply time) and on the lead;
    for every GETL that waits on a reception, the most ticks from the arm to the
    start of the wait (W): a packet that ends more than W after the arm is answered
    on time.

Paths where a packet ended, or bits arrived, while the firmware was not waiting are
followed too (they may drop a reply, never fault), and are counted apart. To know which
LINE operation runs, a context that uses the line unit reads tape words that no STT can
write and no receive buffer covers as constants (the host must not write them during
the run).

Method: the firmware of one context is a timed automaton, analysed with ZONES
(difference-bound matrices, as in UPPAAL; Dill 1989, Bengtsson & Yi 2004). Contexts
cannot affect each other's timing (fixed barrel slots); pins, tape and mailbox data are
unknown inputs. Time points tracked in one DBM, all in ticks:

    now  the commit tick of the instruction about to execute
    tmr  the deadline register
    r0..r5 when they hold a time (RDTIME, ADDI/MOV/ADD of one; SUB of two -> constant)
    f0..f3 queued deadlines (the FIFO is a queue of these, oldest first)

Each committing instruction moves `now` by exactly 4, or by 2 in a paired context (4 after
an LDT, and a wait retries every 4; sec. 3, `analyse`). Wait-class instructions move it by
the semantics: WAITT to the first slot >= tmr; WAITP to a match (any time) or that slot;
POP/PUSH unboundedly; an event with a full FIFO to 0..3 ticks after the head's deadline;
GETI until its SAMPLEs have retired. Where an entry may or may not have retired, the
state is split on it. Branches on unknown flags take both directions; loop counters and
constant registers are tracked exactly, so counted loops are unrolled; uncounted loop
heads are widened, to landmark bounds (THRESHOLDS) rather than straight to infinity; a
head whose loop counter is known is widened only after more visits (a routine's counted
loop is entered again from each of its callers). A register that cannot affect timing or
control flow (never a time, never compared, never feeding a Z flag that a branch reads,
never copied into one that does; e.g. a tape address) is held as unknown, so a loop that
only advances such a register converges like any uncounted loop instead of being
unrolled. Admission checks are entailment queries on the zone:

    PAST   now - tmr <= -1 (and the lead stays below 2^31)
    ORDER  ftail - tmr <= -1

CHECKED means that no fault was found possible by an analysis built to over-approximate every
run. The analysis itself is tested, not proved: soundness bugs in it have been found by planted
bugs, by differential runs and by review, and each is fixed and kept as a test (docs/04, "The
checker is tested, not trusted", has the list). POSSIBLE means a fault could not be
excluded; certify(..., witness_trials=N) then searches the ISS for concrete inputs that
fault (REFUTED, with a reproducer) or reports NOT_PROVEN. The bound printed with CHECKED
is max over states of the zone's guaranteed lead, min over event sites.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field, replace
from typing import Optional

from escasm import Image, has_understudy, load_isa, owns, page_view
from escasm.isa import fields as isa_fields

ISA = load_isa()
INF = float("inf")
SLOT = 4
HALF = 1 << 31
WIDEN_AFTER = 4
WIDEN_AFTER_LINE = 32       # line unit contexts: reply bounds meet at loops entered from many
                            # sites, and joins there need more visits to settle exactly
WIDEN_AFTER_COUNTED = 8     # a loop head with the loop counter known: its passes have keys of
                            # their own, so a key comes back only from outside the loop (a
                            # routine called from several sites); widening there can wait
MAX_KEYS_PER_PC = 48         # exact keys at one pc; past this, register constants are dropped
MAX_KEYS_LC = 192            # keys with the loop counter kept; past this, it is dropped too
# widening landmarks; 2^20, 2^24 and 2^28 let a bound of a few frames (a FIFO-full wait
# holding a 22 ms frame loop) settle below the half range instead of jumping to 2^31 - 1,
# past the deadline horizon (more landmarks cost states: every power of two tripled xy2_100's).
# -1 is the bound every admission check tests (PAST, ORDER: x - tmr <= -1): a bound
# that settles between -16 and -1 widens to -1, not 0 (pwm_audio at 24.275-24.6 MHz, where
# the edge before a period's start is 12 to 15 ticks earlier; no shipped bound changed)
THRESHOLDS = tuple(sorted({-HALF, -65536, -1024, -256, -64, -16, -1, 0, 16, 64, 256, 1024, 65536,
                           HALF - 1} | {s * (1 << k) for k in (20, 24, 28) for s in (-1, 1)}))

NOW, TMR = 0, 1
NREG = ISA.registers
R = [2, 3, 4, 5, 14, 15]
F = [6, 7, 8, 9]
LUE, LUA, GE = 10, 11, 12     # line unit: job end, receiver armed, end returned by GETL
SCR = 13                      # scratch: the commit tick before a wait (see _align)
NV = 16
# The most ticks a packet can last from its deadline, whatever its configuration (sec. 6.6): 64
# prefix, 8 header, 8191 stream and 32 CRC bits, a stuff bit after each, 3 + 1 end-of-packet
# symbols, in symbols of 8 cells of 4096 ticks. About a quarter of the 2^31 ticks past which the
# chip would take an old timer for a coming one.
PACKET_MAX = (2 * (64 + 8 + 8191 + 32) + 4) * 8 * 4096
EVENTS = {"EMIT", "EMITR", "EMITX", "SAMPLE"}
LINE_OPS = {"LINE", "SEND", "GETL"}
# instructions whose immediate analyse() can take as a range (a band of clocks, band.py)
RANGE_OPS = ("ADDT", "ADDI", "MOVI", "MOVHI", "CMPI")

# --------------------------------------------------------------------------- DBM


class Zone:
    """d[i][j] = upper bound on x_i - x_j. Unconstrained = INF."""

    __slots__ = ("d",)

    def __init__(self, d=None):
        self.d = d if d is not None else [[0 if i == j else INF for j in range(NV)]
                                          for i in range(NV)]

    def copy(self) -> "Zone":
        return Zone([row[:] for row in self.d])

    def canon(self) -> bool:
        """Floyd-Warshall closure; False if empty (inconsistent)."""
        d = self.d
        for k in range(NV):
            dk = d[k]
            for i in range(NV):
                dik = d[i][k]
                if dik == INF:
                    continue
                di = d[i]
                for j in range(NV):
                    v = dik + dk[j]
                    if v < di[j]:
                        di[j] = v
        return all(d[i][i] >= 0 for i in range(NV))

    def constrain(self, i: int, j: int, c: float) -> bool:
        """Add x_i - x_j <= c and close incrementally; False if empty."""
        d = self.d
        if c >= d[i][j]:
            return True
        if c + d[j][i] < 0:
            return False
        d[i][j] = c
        for a in range(NV):
            dai = d[a][i]
            if dai == INF:
                continue
            for b in range(NV):
                v = dai + c + d[j][b]
                if v < d[a][b]:
                    d[a][b] = v
        return d[i][i] >= 0 and d[j][j] >= 0

    def free(self, x: int) -> None:
        for k in range(NV):
            if k != x:
                self.d[x][k] = INF
                self.d[k][x] = INF

    def assign(self, x: int, y: int, k: float) -> None:
        """x := y + k (y must not be x)."""
        self.free(x)
        d = self.d
        for z in range(NV):
            if z == x:
                continue
            d[x][z] = d[y][z] + k if d[y][z] < INF else INF
            d[z][x] = d[z][y] - k if d[z][y] < INF else INF
        d[x][y], d[y][x] = k, -k
        d[x][x] = 0

    def shift(self, x: int, k: float) -> None:
        """x := x + k."""
        d = self.d
        for z in range(NV):
            if z == x:
                continue
            if d[x][z] < INF:
                d[x][z] += k
            if d[z][x] < INF:
                d[z][x] -= k

    def shift_range(self, x: int, lo: float, hi: float) -> None:
        """x := x + k for some k in [lo, hi]: x - z grows by at most hi, z - x shrinks by
        at least lo."""
        d = self.d
        for z in range(NV):
            if z == x:
                continue
            if d[x][z] < INF:
                d[x][z] += hi
            if d[z][x] < INF:
                d[z][x] -= lo

    def diff(self, i: int, j: int) -> tuple[float, float]:
        """Bounds on x_i - x_j."""
        return -self.d[j][i], self.d[i][j]

    def join(self, o: "Zone") -> "Zone":
        return Zone([[max(a, b) for a, b in zip(r1, r2)] for r1, r2 in zip(self.d, o.d)])

    def widen(self, o: "Zone") -> "Zone":
        """Widening with thresholds: a bound that grew jumps to the next landmark, not
        straight to infinity. Iteration continues until the state is stable, so this is
        still sound; it lets e.g. a FIFO-full wait pin a lead that a loop would otherwise
        widen away."""
        def up(a, b):
            if b <= a:
                return a
            for t in THRESHOLDS:
                if t >= b:
                    return t
            return INF
        return Zone([[up(a, b) for a, b in zip(r1, r2)] for r1, r2 in zip(self.d, o.d)])

    def leq(self, o: "Zone") -> bool:
        return all(a <= b for r1, r2 in zip(self.d, o.d) for a, b in zip(r1, r2))

# --------------------------------------------------------------------------- state


@dataclass
class St:
    z: Zone
    reg: list                        # per register: ("time",) | ("const", lo, hi) | ("top",)
    fifo: list                       # [(slot, kind)] oldest first
    lc: Optional[int]
    zf: Optional[int]                # Z flag if known
    lr: frozenset
    lu: str = "idle"                 # line unit: idle | armed | own | top
    stale: bool = False              # the line was busy while the firmware was not waiting
    zrx: bool = False                # Z is RXREADY's (the RX mailbox is empty)
    rxne: bool = False               # the RX mailbox holds a word (POP will not wait)
    cf: int = 0                      # line unit: 0 not the owner, 1 the first CONFIG ends
                                     # at lue, 2 configured, 3 unconfigured by an OFF
    cl: tuple = (0, True, False)     # the configuration in force (sec. 6.6): (pins it may
                                     # claim, whether it may lack tx_pins, whether it may
                                     # refuse a RECV, which then ends at its own commit)
    cp: Optional[tuple] = None       # a CONFIG's, in force from its completion at lue
    lng: bool = False                # a long-receive configuration may be in force
    fast: bool = False               # A configuration with a fast receiver may be in force: a
                                     # receive may end within 3 ticks of a completed word, and
                                     # its last two words are written in two owner slots (v3.4)

    def copy(self) -> "St":
        return St(self.z.copy(), list(self.reg), list(self.fifo), self.lc, self.zf,
                  self.lr, self.lu, self.stale, self.zrx, self.rxne, self.cf,
                  self.cl, self.cp, self.lng, self.fast)

    def key(self, pc: int):
        consts = tuple(r if (r[0] == "const" and r[1] == r[2]) else (r[0],) for r in self.reg)
        return (pc, self.lc, self.zf, tuple(k for _, k in self.fifo), consts,
                self.lu, self.stale, self.zrx, self.rxne, self.cf, self.cl, self.cp, self.lng, self.fast)

    def coarse_key(self, pc: int):
        # without the loop counter, but with Z: three values at most, and a state whose Z
        # chose a branch (a GETL that saw a reception end, tmr its end) must not take the
        # other one
        return (pc, self.zf, tuple(k for _, k in self.fifo), self.lu, self.stale,
                self.cf, self.cl, self.cp, self.lng, self.fast)

    def free_slot(self) -> int:
        used = {s for s, _ in self.fifo}
        return next(s for s in F if s not in used)


def join_reg(a, b):
    if a == b:
        return a
    if a[0] == b[0] == "const":
        return ("const", min(a[1], b[1]), max(a[2], b[2]))
    if a[0] == b[0] == "time":
        return a
    return ("top",)


def join_st(a: St, b: St, widen: bool) -> St:
    # FIFOs are aligned by kind sequence (part of both keys); slots are renamed to match
    za, zb = a.z.copy(), b.z.copy()
    if [s for s, _ in a.fifo] != [s for s, _ in b.fifo]:
        zb = rename_fifo(b, [s for s, _ in a.fifo])
    z = za.widen(za.join(zb)) if widen else za.join(zb)
    reg = [join_reg(x, y) for x, y in zip(a.reg, b.reg)]
    for i, r in enumerate(reg):
        if r[0] != "time":
            z.free(R[i])
    return St(z, reg, list(a.fifo), a.lc if a.lc == b.lc else None,
              a.zf if a.zf == b.zf else None, a.lr | b.lr,
              a.lu if a.lu == b.lu else "top", a.stale or b.stale,
              a.zrx and b.zrx, a.rxne and b.rxne, a.cf,        # (cf, cl, cp are in both keys)
              _cl_join(a.cl, b.cl),
              None if a.cp is None and b.cp is None else
              _cl_join(a.cl if a.cp is None else a.cp, b.cl if b.cp is None else b.cp),
              a.lng or b.lng, a.fast or b.fast)


def _cl_join(a: tuple, b: tuple) -> tuple:
    return (a[0] | b[0], a[1] or b[1], a[2] or b[2])


def _refuses_recv(cfg) -> bool:
    """sec. 6.6, RECV: a configuration of more than one cell receives only with two cells and
    the cell decoder, or as the four-tick bit timer."""
    return cfg.cells > 1 and not (cfg.cells == 2 and cfg.rxs == 1) and not cfg.fast_rx


def _cl_settle(s: St, done: bool = False) -> tuple:
    """The line unit's configuration possibly in force at s's commit. A CONFIG's takes
    over at its completion E_lue (sec. 6.6: claimed during cycle t is the old one when it
    completes at E_t); `done` when the commit is known to follow it (a LINE or SEND waits
    while the unit is engaged, and a GETL with Z = 1 saw the job end). Settles s.cp into
    s.cl when the completion is proved, else returns both."""
    if s.cp is not None and (done or s.z.diff(LUE, NOW)[1] <= -1):
        s.cl, s.cp = s.cp, None
    return s.cl if s.cp is None else _cl_join(s.cl, s.cp)


def rename_fifo(s: St, slots: list) -> Zone:
    z = Zone([[INF] * NV for _ in range(NV)])
    perm = list(range(NV))
    for (src, _), dst in zip(s.fifo, slots):
        perm[dst] = src
    for i in range(NV):
        for j in range(NV):
            z.d[i][j] = s.z.d[perm[i]][perm[j]]
    return z

# --------------------------------------------------------------------------- results


@dataclass
class Finding:
    pc: int
    kind: str
    note: str = ""


@dataclass
class Cert:
    ctx: int
    status: str                      # CHECKED | POSSIBLE | REFUTED | NOT_PROVEN
    min_lead: float = INF
    events: int = 0
    states: int = 0
    findings: list = field(default_factory=list)
    notes: list = field(default_factory=list)   # warnings that do not affect the status
    witness: Optional[dict] = None
    sends: dict = field(default_factory=dict)   # pc -> SendSite
    getls: dict = field(default_factory=dict)   # pc -> W (arm to wait, quiet line), ticks
    old_waits: set = field(default_factory=set)  # pcs that may write tmr with a tick 2^31 ticks
                                     # old and more, which a wait then takes for a coming one

    def line_report(self) -> list[str]:
        out = []
        for pc in sorted(self.sends):
            x = self.sends[pc]
            if x.lead == INF:
                out.append(f"  SEND pc {pc}: only after the line was busy unwaited"
                           + (" (may be dropped)" if x.drop_stale else ""))
                continue
            turn = (_fmt(x.turn[0]) if x.turn[0] == x.turn[1]
                    else f"[{_fmt(x.turn[0])}, {_fmt(x.turn[1])}]")
            state = "MAY DROP on a quiet line" if x.drop else "on time"
            out.append(f"  SEND pc {pc}: deadline = ge + {turn}, lead >= {_fmt(x.lead)}: {state}"
                       + ("; may be dropped if the line was busy unwaited" if x.drop_stale else ""))
        for pc in sorted(self.getls):
            w = self.getls[pc]
            out.append(f"  GETL pc {pc}: waits within {_fmt(w)} ticks of the arm or its last timeout")
        return out

    @property
    def replies_on_time(self) -> bool:
        return all(not x.drop for x in self.sends.values())

    def __str__(self) -> str:
        head = f"ctx {self.ctx}: {self.status}"
        if self.status == "CHECKED":
            ml = int(self.min_lead) if self.min_lead < INF else "inf"
            text = f"{head}, min_lead >= {ml} ({self.events} event sites, {self.states} states)"
            return "\n".join([text] + self.line_report() + [f"  note: {n}" for n in self.notes])
        f = self.findings[0] if self.findings else None
        w = f" witness {self.witness}" if self.witness else ""
        return "\n".join([head + (f" at pc {f.pc}: {f.kind} {f.note}" if f else "") + w]
                         + [f"  note: {n}" for n in self.notes])


def _fmt(v: float) -> str:
    return str(int(v)) if abs(v) < INF else ("inf" if v > 0 else "-inf")


@dataclass
class SendSite:
    lead: float = INF                 # min lead over quiet-line paths
    turn: tuple = (INF, -INF)         # deadline - ge over quiet-line paths
    drop: bool = False                # a quiet-line path may drop the reply
    drop_stale: bool = False          # a path where the line was busy unwaited may

# --------------------------------------------------------------------------- analysis


def _decode(word: int, last: int = 255):
    """(name, fields), or (None, {}) for a word that faults ILLEGAL in a context whose last
    address is `last` (255, or 511 when it spans): sec. 7, a format B target's bit 8 is
    reserved unless the context spans (3.1). The default is the 256-word context, so a
    caller that does not pass its view's size only ever loses precision."""
    opc = ISA.by_op.get((word >> 24) & 0xFF)
    f = isa_fields(ISA, word)
    if f is None:
        return None, {}
    if opc.format == "B" and f["target"] > last:
        return None, {}
    return opc.name, f


_ZW = {"MOVI", "MOVHI", "MOV", "ADD", "SUB", "ADDI", "AND", "OR", "XOR", "SHL", "SHR",
       "CMP", "CMPI", "TSTI", "STSH", "GETP", "GETC", "GETI", "WAITP", "RXREADY",
       "TXREADY"}                                 # instructions that write Z (as modelled)


def _succ(words, pc, name, f, returns):
    if name == "JMP":
        return [f["target"]]
    if name in ("JZ", "JNZ", "JC", "JNC", "DJNZ"):
        return [f["target"], pc + 1]
    if name == "CALL":
        return [f["target"]]
    if name == "RET":
        return returns
    if name == "HALT" or name is None:
        return []
    return [pc + 1]


def _lr0(image: Image, ctx: int) -> list:
    """[0] if a RET can run with no CALL before it: lr is 0 at a start (sec. 9), so it goes to
    address 0. Else []: after a CALL, lr is a return address for good. `image`: a page view."""
    last = len(image.words) - 1
    seen, todo = set(), [image.entry_pcs[ctx]]
    while todo:
        pc = todo.pop()
        if pc in seen or not 0 <= pc <= last:
            continue
        seen.add(pc)
        name, f = _decode(image.words[pc], last)
        if name == "RET":
            return [0]
        if name != "CALL":
            todo += _succ(image.words, pc, name, f, [])
    return []


def timing_regs(image: Image, lr0=()) -> set:
    """Registers whose value can affect timing or control flow; escert tracks only these.
    Sound by construction: forgetting a register's value only loses precision."""
    words = image.words
    code = [_decode(w, len(words) - 1) if w else (None, {}) for w in words]
    returns = [pc + 1 for pc, (n, _) in enumerate(code) if n == "CALL"] + list(lr0)
    rel = set()
    for pc, (n, f) in enumerate(code):
        if n == "RDTIME":
            rel.add(f["rd"])
        elif n in ("SETT", "ADDTR", "LINE"):
            rel.add(f["rs"])
        elif n in ("CMP", "CMPI", "TSTI"):
            rel.add(f["rd"])
            if n == "CMP":
                rel.add(f["rs"])
    # a Z written from rd that some JZ/JNZ can read before Z is written again
    for pc, (n, f) in enumerate(code):
        if n not in _ZW or "rd" not in f:
            continue
        seen, stack, live = set(), list(_succ(words, pc, n, f, returns)), False
        while stack and not live:
            q = stack.pop()
            if q in seen or not 0 <= q < len(code):
                continue
            seen.add(q)
            qn, qf = code[q]
            if qn in ("JZ", "JNZ"):
                live = True
            elif qn not in _ZW:
                stack.extend(_succ(words, q, qn, qf, returns))
        if live:
            rel.add(f["rd"])
            if n in ("ADD", "SUB", "MOV"):
                rel.add(f["rs"])
    changed = True                                # values copied or added into them
    while changed:
        changed = False
        for n, f in code:
            if n in ("MOV", "ADD", "SUB") and f["rd"] in rel and f["rs"] not in rel:
                rel.add(f["rs"])
                changed = True
    return rel


def _retire_split(s: St, strict: bool = False) -> list[St]:
    """States at a commit with every queued entry either surely in Q (deadline >= now+1)
    or retired (deadline <= now). Entries are ordered, so the queued ones are a suffix.
    strict (for a GETI): an entry retiring at E_now is still in the FIFO
    during the commit cycle (sec. 7.3), so only deadline <= now - 1 has retired."""
    out = []
    n = len(s.fifo)
    for k in range(n + 1):                  # the first k entries have retired
        t = s.copy()
        ok = True
        for idx, (slot, _) in enumerate(t.fifo):
            if idx < k:
                ok = t.z.constrain(slot, NOW, -1 if strict else 0)   # f - now <= 0
            else:
                ok = t.z.constrain(NOW, slot, 0 if strict else -1)   # now - f <= -1
            if not ok:
                break
        if ok:
            for slot, _ in t.fifo[:k]:
                t.z.free(slot)
            t.fifo = t.fifo[k:]
            out.append(t)
    return out


def _advance(s: St, lo: float, hi: float) -> Optional[St]:
    """now += s for s in [lo, hi]: now' with now' - now in [lo, hi]."""
    z = s.z
    # x' = now + delta: express by shifting now then relaxing
    z.shift(NOW, lo)
    if hi > lo:
        span = hi - lo
        d = z.d
        for k in range(NV):
            if k != NOW:
                d[NOW][k] = d[NOW][k] + span if d[NOW][k] < INF else INF
    for i, r in enumerate(s.reg):
        if r[0] != "time":
            z.free(R[i])
    return s


def _near(s: St, ahead: float = HALF) -> list[St]:
    """States that cover s, at the first commit attempt after tmr was written, with tmr - now in
    (-2^31, 2^31], where the zone's order of the two is the chip's 32-bit one (reached, ahead:
    sec. 2). A tick further off, a register from before a long POP or a timer moved far ahead
    by ADDTs, is the same register value as one on the other side: a SETT of one 2^31 ticks old
    makes a WAITT wait, and one 2^31 ahead has passed. From that attempt on the difference is
    the true one however long a wait lasts: once passed, the timer stays so (sec. 7.3).
    `ahead`: the most ticks the far part can be ahead. After a small step from a timer that had
    passed it is that step: the chip keeps the timer passed (sec. 7.3), but for one that passed
    2^32 ticks ago or more, which its 32 bits show as just passed."""
    lo, hi = s.z.diff(TMR, NOW)
    if lo > -HALF and hi <= HALF:
        return [s]
    out = []
    t = s.copy()
    if t.z.constrain(TMR, NOW, HALF) and t.z.constrain(NOW, TMR, HALF - 1):
        out.append(t)
    t = s.copy()                                 # the rest: any tick in the window, and what the
    _any_time(t.z, ahead)                        # zone knew of it against the others is gone
    out.append(t)
    return out


def _any_time(z: Zone, ahead: float = HALF) -> None:
    """tmr := an unknown 32-bit value, held as the tick it names within 2^31 of now."""
    z.free(TMR)
    z.constrain(TMR, NOW, ahead)
    z.constrain(NOW, TMR, HALF - 1)


def _bound(lead: float) -> float:
    """The least lead, as a certificate gives it. A wait on the host has no end, and the tick kept
    over it is then an unknown one, held within 2^31 of now (_any_time): a lead near -2^31 or
    below says only that, so it is given as no bound."""
    return lead if lead > -(HALF >> 1) else -INF


def _signed(v: float) -> float:
    """A 32-bit constant added to a time: arithmetic is modulo 2^32, so 0xFFFFFFF0 is -16."""
    return v - (1 << 32) if HALF <= v <= 0xFFFFFFFF else v


def _writes(name: str, f: dict) -> Optional[int]:
    """The register an instruction writes, if any."""
    if name in ("CMP", "CMPI", "TSTI", "STT") or name is None:
        return None
    if name == "LDT":
        return f["ra"]
    return f.get("rd")


def _succ_pcs(image: Image, pc: int, ctx: int) -> list:
    """The successors of one instruction of context ctx's page (RET: every CALL's return
    address, and address 0 where one can come with no CALL before it)."""
    name, f = _decode(image.words[pc], len(image.words) - 1)
    if name is None or name == "HALT":
        return []
    if name == "RET":
        return _lr0(image, ctx) + [q + 1 for q, w in enumerate(image.words)
                                   if _decode(w, len(image.words) - 1)[0] == "CALL"]
    return [q for q in _succ(image.words, pc, name, f, []) if q is not None]


def _reach(image: Image, ctx: int, stop=None, starts=None) -> set:
    """Instructions reachable in the control-flow graph (every branch both ways, RET to
    every CALL's return address). With `stop(name, f)`, instructions after one that stops
    are not followed (the stopping instruction itself is reached). Within the
    context's own page, the only words it can fetch."""
    image = page_view(image, ctx)
    rets = {pc + 1 for pc, w in enumerate(image.words)
            if _decode(w, len(image.words) - 1)[0] == "CALL"} | set(_lr0(image, ctx))
    seen, todo = set(), ([image.entry_pcs[ctx]] if starts is None else list(starts))
    while todo:
        pc = todo.pop()
        if pc in seen or not 0 <= pc < len(image.words):
            continue
        seen.add(pc)
        name, f = _decode(image.words[pc], len(image.words) - 1)
        if name is None or name == "HALT" or (stop is not None and stop(name, f)):
            continue
        if name == "JMP":
            todo.append(f["target"])
        elif name in ("JZ", "JNZ", "JC", "JNC", "DJNZ"):
            todo += [f["target"], pc + 1]
        elif name == "CALL":
            todo.append(f["target"])
        elif name == "RET":
            todo += list(rets)
        else:
            todo.append(pc + 1)
    return seen


_PURE_WRITE = {"MOVI", "MOV", "LDT", "POP", "GETL", "GETI", "GETC", "GETP", "RDTIME",
               "STSH"}


def _reads(name: str, f: dict) -> set:
    """Registers an instruction reads."""
    r = {f[k] for k in ("rs", "rb") if k in f}
    if name == "STT":
        r.add(f["ra"])
    if "rd" in f and name not in _PURE_WRITE:
        r.add(f["rd"])
    return r


def _liveness(image: Image, ctx: int) -> dict:
    """Registers live on entry to each reachable instruction (read before written on
    some path). A dead register cannot affect anything, so the analysis forgets it."""
    image = page_view(image, ctx)
    reach = _reach(image, ctx)
    code = {pc: _decode(image.words[pc], len(image.words) - 1) for pc in reach}
    rets = [pc + 1 for pc, (n, _) in code.items() if n == "CALL"] + _lr0(image, ctx)
    succ = {pc: [q for q in _succ(image.words, pc, n, f, rets) if q in reach]
            for pc, (n, f) in code.items()}
    live = {pc: set() for pc in reach}
    changed = True
    while changed:
        changed = False
        for pc in sorted(reach, reverse=True):
            n, f = code[pc]
            out = set().union(*(live[q] for q in succ[pc])) if succ[pc] else set()
            w = _writes(n, f)
            new = _reads(n, f) | (out - ({w} if w is not None else set()))
            if new != live[pc]:
                live[pc] = new
                changed = True
    return live


def _loop_heads(image: Image, ctx: int) -> set:
    """Targets of back edges in a depth-first walk of the control-flow graph. Every
    cycle contains one, so widening only there still makes the analysis terminate,
    and joins elsewhere stay exact."""
    image = page_view(image, ctx)
    reach = _reach(image, ctx)
    code = {pc: _decode(image.words[pc], len(image.words) - 1) for pc in reach}
    rets = [pc + 1 for pc, (n, _) in code.items() if n == "CALL"] + _lr0(image, ctx)
    succ = {pc: [q for q in _succ(image.words, pc, n, f, rets) if q in reach]
            for pc, (n, f) in code.items()}
    heads, state = set(), {}
    stack = [(image.entry_pcs[ctx], iter(succ.get(image.entry_pcs[ctx], [])))]
    state[image.entry_pcs[ctx]] = 1                      # 1 on the stack, 2 done
    while stack:
        pc, it = stack[-1]
        q = next(it, None)
        if q is None:
            state[pc] = 2
            stack.pop()
        elif state.get(q) == 1:
            heads.add(q)
        elif q not in state:
            state[q] = 1
            stack.append((q, iter(succ[q])))
    return heads


def _uses_line(image: Image, ctx: int) -> bool:
    image = page_view(image, ctx)
    return any(_decode(image.words[pc], len(image.words) - 1)[0] in LINE_OPS for pc in _reach(image, ctx))


def _mon_sites(image: Image, ctx: int) -> tuple[list, list]:
    """The context's reachable MONs, and its reachable GETMs that read the bus monitor
    (sel 0 to 2; 3 and 4 read the line unit)."""
    image = page_view(image, ctx)
    mons, getms = [], []
    for pc in sorted(_reach(image, ctx)):
        name, f = _decode(image.words[pc], len(image.words) - 1)
        if name == "MON":
            mons.append(pc)
        elif name == "GETM" and f["imm"] <= 2:
            getms.append(pc)
    return mons, getms


def _fixed_regs(image: Image, ctx: int) -> set:
    """Registers no reachable instruction of the context writes: they hold 0 (sec. 9)."""
    image = page_view(image, ctx)
    written = {_writes(*_decode(image.words[pc], len(image.words) - 1)) for pc in _reach(image, ctx)}
    return {r for r in range(NREG) if r not in written}


# --------------------------------------------------------------------------- tape values
#
# A sound bound on what every tape word can hold during a run, so that a word read as a
# constant (a CONFIG block, a table) is one that no STT, receive or capture of any context can
# change. A value is a set of unsigned 32-bit numbers kept as at most VSETS disjoint intervals.
# r0..r5 and sh are tracked at every reachable instruction of every enabled context, with the
# loop counter exact up to LC_EXACT (counted loops unroll), Z when it is known (a branch on it
# takes one way), a subroutine apart per call site (the link register), and a compare's
# operands narrowed on the branch after it (C after CMP/CMPI is the unsigned borrow a < b, Z
# equality). Each tape word has one value for the whole run (flow-insensitive: a load sees any
# value the word ever holds); registers and tape are computed together to a fixpoint. Mailbox
# words, pins, the clock and status reads can be anything. The host does not write the tape
# during the run (escert's contract), so the image value is where each word starts. An address
# is (base + imm) mod 256. A receive covers its buffer (8n bits for a limit of n, 256n with a
# configuration that may be `long`, in whole words; an operand not known: every word), a
# capture unit any word.

M32_ = 0xFFFFFFFF
FULL = ((0, M32_),)
# the instructions that write Z, as the ISS has them (sec. 7.1, 7.8): STSH does not; GETM does
_ZW_ISS = {"ADD", "ADDI", "AND", "CMP", "CMPI", "GETC", "GETI", "GETL", "GETM", "GETP", "MOV",
           "MOVHI", "MOVI", "OR", "RXREADY", "SEND", "SHL", "SHR", "SUB", "TSTI", "TXREADY", "WAITP",
           "XOR"}
VSETS = 4                   # intervals kept per value
LC_EXACT = 64               # loop counts kept exact up to this (DJNZ loops unroll)
JOIN_LIMIT = 300            # past this many growing joins at one node, a value goes to FULL
TAPE_ROUNDS = 200           # rounds (all contexts) before giving up: nothing constant
TAPE_STEPS = 4_000_000      # instructions interpreted in all, before giving up (the same)
TAPE_USED = [0]             # (diagnostics) steps the last tape_values took
STT_SITES: dict = {}        # (diagnostics) (k, pc) -> (base, imm, words reached)


def _vnorm(iv) -> tuple:
    """Sorted, merged, at most VSETS intervals (the closest merged first)."""
    iv = sorted((max(0, a), min(M32_, b)) for a, b in iv if a <= b and a <= M32_ and b >= 0)
    out = []
    for a, b in iv:
        if out and a <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    while len(out) > VSETS:
        gaps = [(out[i + 1][0] - out[i][1], i) for i in range(len(out) - 1)]
        _, i = min(gaps)
        out[i:i + 2] = [(out[i][0], out[i + 1][1])]
    return tuple(out)


def _vc(c):
    return ((c, c),)


def _vj(a, b):
    return _vnorm(a + b)


def _vlo(v):
    return v[0][0]


def _vhi(v):
    return v[-1][1]


def _vone(v):
    return len(v) == 1 and v[0][0] == v[0][1]


def _vmap(v, fn):
    """Apply fn(lo, hi) -> (lo, hi) or None (None: the whole range) to every interval."""
    out = []
    for a, b in v:
        r = fn(a, b)
        if r is None:
            return FULL
        out.append(r)
    return _vnorm(out)


def _vadd(a, b):
    out = []
    for x in a:
        for y in b:
            if x[1] + y[1] > M32_:
                return FULL
            out.append((x[0] + y[0], x[1] + y[1]))
    return _vnorm(out)


def _vsub(a, b):
    out = []
    for x in a:
        for y in b:
            if x[0] - y[1] < 0:
                return FULL
            out.append((x[0] - y[1], x[1] - y[0]))
    return _vnorm(out)


def _vbits(a, b):
    """AND (lo 0, hi the smaller top), OR/XOR (0 .. all ones below the larger top)."""
    return lambda op: (((0, min(_vhi(a), _vhi(b))),) if op == "AND" else
                       ((0, (1 << max(_vhi(a), _vhi(b)).bit_length()) - 1),))


def _addrs(base, imm):
    out = set()
    for a, b in base:
        if b - a >= 255:
            return range(256)
        out |= {(v + imm) & 0xFF for v in range(a, b + 1)}
    return sorted(out)


def _vrefine(A, B, cond):
    """(A', B') narrowed by A cond B (lt, ge, eq, ne), or None if no pair satisfies it."""
    if cond == "lt":
        A = _vnorm([(a, min(b, _vhi(B) - 1)) for a, b in A])
        B = _vnorm([(max(a, _vlo(A) + 1), b) for a, b in B]) if A else ()
    elif cond == "ge":
        A = _vnorm([(max(a, _vlo(B)), b) for a, b in A])
        B = _vnorm([(a, min(b, _vhi(A))) for a, b in B]) if A else ()
    elif cond == "eq":
        both = _vnorm([(max(x[0], y[0]), min(x[1], y[1])) for x in A for y in B])
        A = B = both
    else:                                               # ne: a single value is cut out
        if _vone(B):
            c = B[0][0]
            A = _vnorm([p for a, b in A for p in ((a, min(b, c - 1)), (max(a, c + 1), b))])
        if _vone(A):
            c = A[0][0]
            B = _vnorm([p for a, b in B for p in ((a, min(b, c - 1)), (max(a, c + 1), b))])
    if not A or not B:
        return None
    return A, B


def _tape_key(image):
    return (tuple(image.words), tuple(image.tape), tuple(image.ctx_enable), tuple(image.entry_pcs),
            tuple(getattr(image, "ctx_page", ())), tuple(getattr(image, "ctx_pair", ())),
            tuple(getattr(image, "ctx_span", ())), getattr(image, "tape_unsure", frozenset()))


_TAPE_CACHE: dict = {}
TAPE_CACHE_MAX = 32         # images kept: one analysis asks for the same few many times, a clock
                            # sweep for a new one at each clock


def tape_values(image: Image) -> tuple:
    """(T, W): T[a] the values word a can hold during a run (intervals), W the words a store,
    a receive or a capture may write. Sound over-approximation (see the section comment).

    Relations: besides each value, a context's state holds difference bounds x - y <= c
    between r0..r5, sh and the tape words only that context writes, each by stores of one fixed
    address ("own words", read and written flow-sensitively in that context). A branch on a
    compare adds them (a != b with a <= b known gives a <= b - 1), and they narrow the values
    (a pointer that stops when it meets a bound kept in the tape stays below that bound).
    Which words are a context's own is assumed, then checked against every store, receive and
    capture of every context once the values are known; a word that fails is dropped and the
    whole computation runs again (each round only drops words, so it ends)."""
    key = _tape_key(image)
    if key in _TAPE_CACHE:
        return _TAPE_CACHE[key]
    views = [(k, page_view(image, k)) for k, en in enumerate(image.ctx_enable) if en]
    own = {k: set() for k, _ in views}
    budget = [TAPE_STEPS]                                  # shared by every round below
    T, W, sites, ok = _tape_round(image, views, own, budget)   # no own words: the candidates are the
    if ok:                                                 # words of one-address stores
        own = {k: {a for (kk, _pc, kind), ad in sites.items() if kk == k and kind == "stt1"
                   for a in ad} for k, _ in views}
    for _attempt in range(64):
        if not ok:
            break
        T, W, sites, ok = _tape_round(image, views, own, budget)
        if not ok:
            break
        # check the own words: no other store (another context, a store of more than one
        # address), receive or capture may write them
        bad = False
        for k, _ in views:
            mine = own[k] if own[k] is not None else set()
            for a in list(mine):
                for (kk, pc, kind), ad in sites.items():
                    if a in ad and not (kk == k and kind == "stt1"):
                        mine.discard(a)
                        bad = True
                        break
            own[k] = mine
        if not bad:
            break
    else:
        ok = False
    if not ok:                                             # (no fixpoint in the budget: nothing is
        T, W = [FULL] * 256, set(range(256))               # constant, sound and cheap)
    TAPE_USED[0] = TAPE_STEPS - budget[0]
    while len(_TAPE_CACHE) >= TAPE_CACHE_MAX:
        del _TAPE_CACHE[next(iter(_TAPE_CACHE))]
    _TAPE_CACHE[key] = (T, W)
    return T, W


def _tape_round(image, views, own, budget):
    """One computation of the tape values with the given own words (see tape_values).
    (T, W, sites, ok): sites (k, pc, kind) -> the words each store ("stt1": one fixed
    address; "stt"), receive or capture may write."""
    unsure = getattr(image, "tape_unsure", ())             # (after a live reload: any value)
    T = [FULL if a in unsure else _vc(image.tape[a] & M32_) for a in range(256)]
    W: set = set()
    sites: dict = {}
    tcount = [0] * 256
    longflag = [False]

    owner = {a: k for k, ws in own.items() for a in ws}

    def write(addrs, val, k=None, one=False):
        """A write of val into addrs by context k (one: a store of one fixed address). An own
        word takes only its owner's one-address stores: under the assumption tape_values
        checks afterwards, nothing else reaches it (the others are in `sites` for the check)."""
        changed = False
        for a in addrs:
            W.add(a)
            if a in owner and not (one and owner[a] == k):
                continue
            n = _vj(T[a], val)
            if n != T[a]:
                tcount[a] += 1
                T[a] = n if tcount[a] < 64 else FULL
                changed = True
        return changed

    def run_ctx(k, view):
        words = view.words
        last = len(words) - 1
        code = {}
        entry = view.entry_pcs[k]
        mine = sorted(own[k])
        tix = {a: NREG + 1 + i for i, a in enumerate(mine)}  # value index of an own word
        nv = NREG + 1 + len(mine)
        # an own word starts with any value it can hold (a context may be restarted)
        init_vals = (_vc(0),) * (NREG + 1) + tuple(T[a] for a in mine)
        init = (init_vals, None, frozenset({0}), 0, ())
        start = (entry, 0, 0, init[2])
        state = {start: init}
        joins: dict = {}
        work = [start]
        changed_tape = False

        def bound(vals, x, y):                      # x - y <= bound from the values alone
            return _vhi(vals[x]) - _vlo(vals[y])

        def dprune(vals, D):
            """D without the bounds the values alone imply (x - y <= c, c >= hi x - lo y): they
            narrow nothing, a join or a branch reads a missing one from the values (as tight),
            and a shift or a copy keeps an implied one implied. Copies into many own words made
            them nearly all of D (vga_pong: 99%, thousands per state)."""
            return tuple((p, c) for p, c in D if c < bound(vals, *p))

        def narrow(vals, D):
            """Values narrowed by the relations; None if they contradict."""
            vals = list(vals)
            for (x, y), c in D:
                hx = min(_vhi(vals[x]), _vhi(vals[y]) + c)
                ly = max(_vlo(vals[y]), _vlo(vals[x]) - c)
                vals[x] = _vnorm([(a, min(b, hx)) for a, b in vals[x]])
                vals[y] = _vnorm([(max(a, ly), b) for a, b in vals[y]])
                if not vals[x] or not vals[y]:
                    return None
            return vals

        def dset(D, x, y, c):
            """Add x - y <= c and close (as Zone.constrain): z - w <= (z - x) + c + (y - w)."""
            d = dict(D)
            if (x, y) in d and d[(x, y)] <= c:
                return D
            d[(x, y)] = c
            vs = {u for p in d for u in p}
            into = {z: d[(z, x)] for z in vs if (z, x) in d}
            into[x] = 0
            outof = {w: d[(y, w)] for w in vs if (y, w) in d}
            outof[y] = 0
            for z, e1 in into.items():
                for w, e2 in outof.items():
                    e = e1 + c + e2
                    if z == w:
                        if e < 0:
                            return None
                        continue
                    if (z, w) not in d or e < d[(z, w)]:
                        d[(z, w)] = e
            return tuple(sorted(d.items()))

        def dforget(D, x):
            return tuple((p, c) for p, c in D if x not in p)

        def dassign(D, x, y, c):
            """x := y + c (y != x)."""
            d = dforget(D, x)
            add = [((x, z), e + c) for (yy, z), e in d if yy == y] + \
                  [((z, x), e - c) for (z, yy), e in d if yy == y] + [((x, y), c), ((y, x), -c)]
            return tuple(sorted(dict(list(d) + add).items()))

        def dshift(D, x, lo, hi):
            """x := x + v, v in [lo, hi]."""
            out = []
            for (a, b), e in D:
                if a == x:
                    out.append(((a, b), e + hi))
                elif b == x:
                    out.append(((a, b), e - lo))
                else:
                    out.append(((a, b), e))
            return tuple(sorted(out))

        while work:
            budget[0] -= 1
            if budget[0] < 0:
                raise _TapeBudget()
            node = work.pop()
            pc, lc = node[0], node[1]
            if not 0 <= pc < len(words):
                continue
            vals0, fact, lr, zf, D = state[node]
            if pc not in code:
                code[pc] = _decode(words[pc], last)
            name, f = code[pc]
            if name is None or name == "HALT":
                continue
            v = list(vals0)

            def setv(i, val, Dn):
                v[i] = val if val else FULL
                return dforget(Dn, i)

            nf = None
            if name == "MOVI":
                D = setv(f["rd"], _vc(f["imm"]), D)
            elif name == "MOVHI":
                a = v[f["rd"]]
                D = setv(f["rd"], _vc((f["imm"] << 16) | (a[0][0] & 0xFFFF)) if _vone(a)
                         else ((f["imm"] << 16, (f["imm"] << 16) | 0xFFFF),), D)
            elif name == "MOV":
                if f["rd"] != f["rs"]:
                    v[f["rd"]] = v[f["rs"]]
                    D = dassign(D, f["rd"], f["rs"], 0)
            elif name in ("ADD", "ADDI"):
                rd = f["rd"]
                b = _vc(f["imm"]) if name == "ADDI" else v[f["rs"]]
                nvl = _vadd(v[rd], b)
                if nvl == FULL:                         # (it may wrap: relations go)
                    D = setv(rd, nvl, D)
                elif name == "ADD" and f["rs"] == rd:
                    D = setv(rd, nvl, D)
                else:
                    v[rd] = nvl
                    D = dshift(D, rd, _vlo(b), _vhi(b))
            elif name == "SUB":
                D = setv(f["rd"], _vsub(v[f["rd"]], v[f["rs"]]), D)
            elif name in ("AND", "OR", "XOR"):
                D = setv(f["rd"], _vbits(v[f["rd"]], v[f["rs"]])(name), D)
            elif name == "SHL":
                n = f["n"]
                D = setv(f["rd"], _vmap(v[f["rd"]], lambda a, b: (a << n, b << n) if (b << n) <= M32_ else None), D)
            elif name == "SHR":
                n = f["n"]
                D = setv(f["rd"], _vmap(v[f["rd"]], lambda a, b: (a >> n, b >> n)), D)
            elif name == "STSH":
                v[f["rd"]] = v[NREG]
                D = dassign(D, f["rd"], NREG, 0)
            elif name == "LDSH":
                v[NREG] = v[f["rs"]]
                D = dassign(D, NREG, f["rs"], 0)
            elif name == "EMITX":               # on COMPLETE, the only way on: sh shifts one
                D = setv(NREG, _vmap(v[NREG], (lambda a, b: (a << 1, b << 1) if (b << 1) <= M32_ else None)
                                  if f["dir"] else (lambda a, b: (a >> 1, b >> 1))), D)
            elif name in ("CMP", "CMPI"):
                nf = (f["rd"], ("i", f["imm"]) if name == "CMPI" else ("r", f["rs"]))
            elif name == "LDT":
                ad = _addrs(v[f["rb"]], f["imm"])
                if len(ad) == 1 and ad[0] in tix:      # (the address is taken before ra changes)
                    v[f["ra"]] = v[tix[ad[0]]]
                    D = dassign(D, f["ra"], tix[ad[0]], 0)
                else:
                    val = None
                    for a in ad:
                        x = v[tix[a]] if a in tix else T[a]
                        val = x if val is None else _vj(val, x)
                    D = setv(f["ra"], val, D)
            elif name == "STT":
                ad = _addrs(v[f["rb"]], f["imm"])
                one = len(ad) == 1 and _vone(v[f["rb"]])
                sites.setdefault((k, pc, "stt1" if one else "stt"), set()).update(ad)
                STT_SITES[(k, pc)] = (v[f["rb"]], f["imm"], len(ad))
                changed_tape |= write(ad, v[f["ra"]], k, one)
                if one and ad[0] in tix:
                    i = tix[ad[0]]
                    v[i] = v[f["ra"]]
                    D = dassign(D, i, f["ra"], 0)
            elif name == "LINE":
                op = v[f["rs"]]
                ops = {o for x0, x1 in op for o in range(x0 >> 28, (x1 >> 28) + 1)}
                if 3 in ops:
                    blocks = [op[0][0] & 0xFF] if _vone(op) else range(256)
                    for a in blocks:
                        w2, w4 = T[(a + 2) & 0xFF], T[(a + 4) & 0xFF]
                        ext = not (_vone(w2) and not (w2[0][0] >> 25) & 1)
                        lng = not (_vone(w4) and not (w4[0][0] >> 25) & 1)
                        if ext and lng and not longflag[0]:
                            longflag[0] = True
                            changed_tape = True
                if 1 in ops:
                    if _vone(op):
                        n = ((op[0][0] >> 8) & 0x1F) or 32
                        nw = min(256, -(-(256 if longflag[0] else 8) * n // 32))
                        buf = [((op[0][0] & 0xFF) + i) & 0xFF for i in range(nw)]
                    else:
                        buf = list(range(256))
                    sites.setdefault((k, pc, "recv"), set()).update(buf)
                    changed_tape |= write(buf, FULL)
            elif name == "CAPT":
                sites[(k, pc, "capt")] = set(range(256))
                changed_tape |= write(range(256), FULL)
            elif name in ("POP", "GETP", "GETI", "GETC", "GETM", "GETL", "RDTIME"):
                D = setv(f["rd"], FULL, D)
            elif name in ("JZ", "JNZ", "JC", "JNC", "JMP", "CALL", "RET", "DJNZ", "LDLC", "NOP"):
                nf = fact
            if name in _ZW_ISS:
                if name in ("CMP", "CMPI"):
                    a = vals0[f["rd"]]
                    b = _vc(f["imm"]) if name == "CMPI" else vals0[f["rs"]]
                    zf = (int(a[0][0] == b[0][0]) if _vone(a) and _vone(b) else
                          0 if not _vrefine(a, b, "eq") else None)
                elif name in ("MOVI", "MOVHI", "MOV", "ADD", "SUB", "ADDI", "AND", "OR", "XOR",
                              "SHL", "SHR") and "rd" in f:
                    x = v[f["rd"]]
                    zf = int(x[0][0] == 0) if _vone(x) else (0 if _vlo(x) > 0 else None)
                else:
                    zf = None
            succ = _succ(words, pc, name, f, sorted(lr))
            if name == "CALL":
                lr = frozenset({pc + 1})
            if name in ("JZ", "JNZ") and zf is not None and f["target"] != pc + 1:
                succ = [f["target"]] if zf == (name == "JZ") else [pc + 1]
            nlc = lc
            if name == "LDLC":
                nlc = f["imm"] if f["imm"] <= LC_EXACT else None
            elif name == "DJNZ" and lc is not None:
                nlc = (lc - 1) & 0xFFFF
                succ = [f["target"]] if nlc else [pc + 1]
            for q in succ:
                vv, DD = list(v), D
                if name in ("JZ", "JNZ", "JC", "JNC") and fact is not None and f["target"] != pc + 1:
                    cond = {"JZ": "eq", "JNZ": "ne", "JC": "lt", "JNC": "ge"}[name]
                    if q != f["target"]:
                        cond = {"eq": "ne", "ne": "eq", "lt": "ge", "ge": "lt"}[cond]
                    ia, (kb, b) = fact
                    got = _vrefine(vv[ia], vv[b] if kb == "r" else _vc(b), cond)
                    if got is None:
                        continue
                    vv[ia] = got[0]
                    if kb == "r" and b != ia:
                        vv[b] = got[1]
                        dab = dict(DD).get((ia, b), bound(vv, ia, b))
                        dba = dict(DD).get((b, ia), bound(vv, b, ia))
                        if cond == "eq":
                            DD = dset(DD, ia, b, 0)
                            DD = DD if DD is None else dset(DD, b, ia, 0)
                        elif cond == "lt":
                            DD = dset(DD, ia, b, -1)
                        elif cond == "ge":
                            DD = dset(DD, b, ia, 0)
                        else:                               # ne: <= becomes <
                            if dab <= 0:
                                DD = dset(DD, ia, b, -1)
                            if DD is not None and dba <= 0:
                                DD = dset(DD, b, ia, -1)
                        if DD is None:
                            continue
                        vv = narrow(vv, DD)
                        if vv is None:
                            continue
                if not 0 <= q < len(words):
                    continue
                ns = (tuple(vv), nf, lr, zf, dprune(vv, DD))
                qn = (q, nlc, zf, lr)
                old = state.get(qn)
                if old is None:
                    state[qn] = ns
                    work.append(qn)
                    continue
                ov, nvv = old[0], ns[0]
                jv = tuple(ov[i] if ov[i] == nvv[i] else _vj(ov[i], nvv[i])   # (values are kept
                           for i in range(nv))                          # normal: a join a = a)
                # relations: those both sides imply (a missing one from the values alone)
                od, ndd = dict(old[4]), dict(ns[4])
                jd = []
                for p in set(od) | set(ndd):
                    c = max(od[p] if p in od else bound(ov, *p), ndd[p] if p in ndd else bound(nvv, *p))
                    if c < bound(jv, *p):
                        jd.append((p, c))
                nj = (jv, old[1] if old[1] == ns[1] else None, old[2] | ns[2], old[3],
                      tuple(sorted(jd)))
                if nj != old:
                    cnt = joins.setdefault(qn, [0] * (nv + 1))  # widening, per value: one that
                    wv = list(jv)                               # grew more than JOIN_LIMIT times
                    for i in range(nv):                         # at this node is FULL
                        if jv[i] != ov[i]:
                            cnt[i] += 1
                            if cnt[i] > JOIN_LIMIT:
                                wv[i] = FULL
                    rel = nj[4]
                    if nj[4] != old[4]:
                        cnt[nv] += 1
                        if cnt[nv] > JOIN_LIMIT:                # relations still loosening: the
                            rel = tuple((p, c) for p, c in nj[4] if od.get(p) == c)   # stable ones
                    nj = (tuple(wv), nj[1], nj[2], nj[3], dprune(wv, rel))
                    if nj == old:
                        continue
                    state[qn] = nj
                    work.append(qn)
        return changed_tape

    try:
        for _ in range(TAPE_ROUNDS):
            changed = False
            for k, view in views:
                changed |= run_ctx(k, view)
            if not changed:
                return T, W, sites, True
    except _TapeBudget:
        pass
    return T, W, sites, False


class _TapeBudget(Exception):
    """tape_values ran out of steps (TAPE_STEPS)."""


def const_tape(image: Image) -> dict:
    """Tape words that keep one value for the whole run, by tape_values: every store,
    receive and capture of every context bounded. Empty if that cannot be shown.
    The host is assumed not to write the tape during the run."""
    if not image.tape_used:                     # no word set by .tape: none to report (avr_isp's
        TAPE_USED[0] = 0                        # tape values took the whole step budget for this)
        return {}
    T, _ = tape_values(image)
    return {a: T[a][0][0] for a in image.tape_used if _vone(T[a])}


def const_tape_before_stores(image: Image, ctx: int) -> tuple:
    """(words, pcs): the tape words that still hold their image value at the
    instructions `pcs` of context ctx, those reached from its entry before any STT whose
    address is not fixed: words set by .tape, never the target of a fixed STT, outside
    every receive buffer a constant RECV word names. Empty if a capture unit is used or
    another context has an STT whose address is not fixed (it runs from START too)."""
    written: set = set()
    for k, en in enumerate(image.ctx_enable):
        if not en:
            continue
        vk = page_view(image, k)                 # context k's page
        fixed = _fixed_regs(vk, k)
        for pc in _reach(vk, k):
            name, f = _decode(vk.words[pc], len(vk.words) - 1)
            if name == "CAPT" or (name == "STT" and f["rb"] not in fixed and k != ctx):
                return {}, set()
            if name == "STT" and f["rb"] in fixed:
                written.add(f["imm"])
    image = page_view(image, ctx)                # from here on, this context's own words
    fixed = _fixed_regs(image, ctx)
    pcs = _reach(image, ctx, stop=lambda n, f: n == "STT" and f["rb"] not in fixed)
    # only instructions that no path reaches after such an STT: one inside a loop
    # is reached before the first STT and again after it
    stt = [pc for pc in _reach(image, ctx)
           if (lambda d: d[0] == "STT" and d[1]["rb"] not in fixed)(
               _decode(image.words[pc], len(image.words) - 1))]
    pcs = pcs - _reach(image, ctx, starts=[q for pc in stt for q in _succ_pcs(image, pc, ctx)])
    written |= set(getattr(image, "tape_unsure", ()))
    cand = {a: image.tape[a] for a in image.tape_used if a not in written}
    for a, v in list(cand.items()):
        if (v >> 28) == 1:                       # a RECV command: its buffer may change
            nbytes = ((v >> 8) & 31) or 32
            for i in range((8 * nbytes + 31) // 32):
                written.add(((v & 0xFF) + i) & 0xFF)
    return {a: v for a, v in cand.items() if a not in written}, pcs


def _mark(t: St) -> St:
    t.z.assign(SCR, NOW, 0)
    return t


def _align(t: St) -> bool:
    """A context commits only in its own slots, 4 ticks apart, so the time a wait took is
    a multiple of 4: round its bounds inward. False if no multiple fits."""
    lo, hi = t.z.diff(NOW, SCR)
    ok = True
    if hi < INF:
        ok = t.z.constrain(NOW, SCR, (hi // SLOT) * SLOT)
    if ok and lo > -INF:
        ok = t.z.constrain(SCR, NOW, -(-(-lo // SLOT) * SLOT))
    t.z.free(SCR)
    return ok


def _lu_wait(s: St) -> list:
    """A LINE (not OFF) or SEND waits while the line unit is engaged. Returns the states
    at its commit (now = the commit tick)."""
    if s.lu == "idle":
        return [s.copy()]
    out = []
    if s.lu == "own":
        t = s.copy()
        if t.z.constrain(LUE, NOW, -1):          # ended before this cycle
            out.append(t)
        t = _mark(s.copy())
        if t.z.constrain(NOW, LUE, 0):           # still running: the first slot after it
            t.z.assign(NOW, LUE, 1)
            _advance(t, 0, 3)
            if _align(t):
                out.append(t)
        return out
    out.append(s.copy())                         # armed but not receiving: no wait
    t = s.copy()                                 # a reception under way: wait for its end
    _advance(t, 0, INF)
    if t.z.constrain(LUE, NOW, -1):
        if s.lu == "armed":
            t.stale = True
        out.append(t)
    return out


def _entry_wait(s: St) -> list:
    """A SEND waits while the entry of a SEND that an OFF cancelled is still queued (sec. 6.6),
    or it would start this packet. States at its commit, in which that entry has retired."""
    out = []
    for t in _retire_split(s):
        at = [slot for slot, kind in t.fifo if kind == "LINE"]
        if at:
            t = _mark(t)
            t.z.assign(NOW, at[-1], 1)
            _advance(t, 0, 3)
            if _align(t):
                out += _retire_split(t)
        else:
            out.append(t)
    return out


def _port_waits(lu: str, fast: bool = False) -> list:
    """(lo, hi, stale) waits of the owner's LDT/STT on line unit tape accesses other than a
    CONFIG's (analyse follows those exactly): a packet or CRC job reads one word at a time,
    and a reception writes one word per 32 bits received."""
    if lu == "idle":
        return [(0, 0, False)]
    if lu == "armed":
        return [(0, 0, False), (0, (2 * SLOT if fast else SLOT), True)]
    return [(0, 2 * SLOT, False)]


def _without_copies(image: Image, ctx: int) -> Image:
    """The image without the understudies, but ctx's pair's, that run their lead's program: what one stores its lead
    stores too (docs/11 9.1)."""
    for k in (0, 2):
        if ctx >> 1 != k >> 1 and has_understudy(image, k) and image.entry_pcs[k] == image.entry_pcs[k + 1] \
                and page_view(image, k).words == page_view(image, k + 1).words:
            image = replace(image, ctx_enable=[e and j != k + 1 for j, e in enumerate(image.ctx_enable)],
                            ctx_under=[u and p != k >> 1 for p, u in enumerate(image.ctx_under)],
                            pin_owner=[k if o >> 1 == k >> 1 else o for o in image.pin_owner])
    return image


def _alone_for(image: Image, ctx: int) -> Image:
    """The image in which context ctx of a pair with an understudy stands alone, in the place of the pair's lead. By
    docs/11 9.1 a context of such a pair does, one tick later for an understudy, what its program does there: both own
    the pair's pins and the line unit, whose cycles and ticks are the understudy's (formal/esc_under.sby). The other
    context may run another build: a tape word that it may write is then not constant."""
    k, other = ctx & 2, ctx ^ 1
    put = lambda v, x: [x if j == k else v[j] for j in range(4)]
    one = replace(image, ctx_enable=[e and j != k + 1 for j, e in enumerate(image.ctx_enable)],
                  entry_pcs=put(image.entry_pcs, image.entry_pcs[ctx]), ctx_page=put(image.ctx_page, image.ctx_page[ctx]),
                  pin_owner=[k if o >> 1 == k >> 1 else o for o in image.pin_owner],
                  ctx_under=[u and p != k >> 1 for p, u in enumerate(image.ctx_under)])
    if page_view(image, ctx).words != page_view(image, other).words or image.entry_pcs[ctx] != image.entry_pcs[other]:
        there = replace(one, ctx_enable=[j == k for j in range(4)], entry_pcs=put(image.entry_pcs, image.entry_pcs[other]),
                        ctx_page=put(image.ctx_page, image.ctx_page[other]))
        one = replace(one, tape_unsure=frozenset(one.tape_unsure) | tape_values(there)[1])
    return one


def analyse(image: Image, ctx: int, max_states: int = 60_000, keys_lc: Optional[int] = None,
            ranges: Optional[dict] = None) -> Cert:
    """`ranges` ({pc: (lo, hi)}, pcs of ctx's page view): the immediate of the ADDT, ADDI,
    MOVI, MOVHI or CMPI at pc may be any value in [lo, hi], each time it runs. One analysis
    then covers every image that differs from this one only in those immediates (a band of
    clocks, see band.py). Only ADDT ranges are taken in an image with a line unit context:
    the tape values (const_tape) it needs read the other immediates in every context, and
    they are not widened."""
    image = _without_copies(image, ctx)
    if has_understudy(image, ctx):
        cert = analyse(_alone_for(image, ctx), ctx & 2, max_states, keys_lc, ranges)
        cert.ctx = ctx
        return cert
    full = image                           # checks across contexts
    image = page_view(image, ctx)          # the words ctx fetches (256; 512 when it spans)
    words = image.words
    ranges = ranges or {}
    for pc, (lo, hi) in ranges.items():
        name, f = _decode(words[pc], len(words) - 1)
        if name not in RANGE_OPS or not lo <= f["imm"] <= hi:
            raise ValueError(f"range at pc {pc}: {name} {f.get('imm')} not in [{lo}, {hi}]")
        if name != "ADDT" and any(en and _uses_line(page_view(full, k), k)
                                  for k, en in enumerate(full.ctx_enable)):
            raise ValueError(f"{name} range at pc {pc} in an image with a line unit context")
    z0 = Zone()
    # Context k fetches first in run cycle k and commits at tick k + 3 (sec. 3), while
    # tmr starts at 0: the first instruction sees lead tmr - now = -(k + 3).
    # Pair mode: a paired context also has slot k ^ 2, so its first fetch is in cycle
    # min(k, k ^ 2); it then commits every 2 ticks, except that the instruction after an
    # LDT is not fetched early (4) and a wait retries every 4 (its early fetch of pc + 1 is
    # discarded), so only the step to the next instruction uses the 2-tick period; the
    # wait windows (WAITT tmr..tmr+3, ...) are as unpaired.
    paired = bool(getattr(image, "ctx_pair", [False] * 4)[ctx]) and not image.ctx_enable[ctx ^ 2]
    step = 2 if paired else SLOT
    first = (min(ctx, ctx ^ 2) if paired else ctx) + 3
    z0.d[TMR][NOW], z0.d[NOW][TMR] = -first, first
    tracked = timing_regs(image, _lr0(image, ctx))
    live_at = _liveness(image, ctx)
    heads = _loop_heads(image, ctx)
    lu_ctx = _uses_line(image, ctx)
    widen_after = WIDEN_AFTER_LINE if lu_ctx else WIDEN_AFTER
    if lu_ctx:
        z0.d[LUE][NOW], z0.d[NOW][LUE] = -first, first  # e = 0 until a job ends
        # tape walks over constant tables: their base registers matter
        tracked |= {_decode(image.words[pc], len(image.words) - 1)[1]["rb"] for pc in _reach(image, ctx)
                    if _decode(image.words[pc], len(image.words) - 1)[0] == "LDT"}
    fixed = _fixed_regs(image, ctx)
    consts = const_tape(full) if lu_ctx else {}
    early, early_pcs = const_tape_before_stores(full, ctx) if lu_ctx else ({}, set())
    lu_users = [k for k, en in enumerate(image.ctx_enable) if en and _uses_line(full, k)]
    init = St(z0, [("const", 0, 0) if i in tracked else ("top",) for i in range(NREG)], [], 0, 0,
              frozenset({0}))
    for i in range(NREG):
        init.z.free(R[i])
    cert = Cert(ctx, "CHECKED")
    if lu_ctx and len(lu_users) > 1:
        cert.findings.append(Finding(-1, "OWNER", f"contexts {lu_users} all use the line unit"))
    # The bus monitor's owner is the first context whose MON commits in a run (22-BUS-MONITOR):
    # another context's MON faults ADMIT/OWNER, and its GETM 0-2 read 0.
    mons, getms = _mon_sites(full, ctx)
    mon_users = [k for k, en in enumerate(image.ctx_enable) if en and _mon_sites(full, k)[0]]
    if mons and len(mon_users) > 1:
        cert.findings.append(Finding(mons[0], "OWNER", f"contexts {mon_users} all use the bus "
                                     "monitor: the first MON to commit owns it, the others fault"))
    if not mons:
        cert.notes += [f"GETM pc {pc} reads the bus monitor, which this context never owns "
                       "(it has no MON): it always reads 0" for pc in getms]
    seen: dict = {}
    visits: dict = {}
    keys_at: dict = {}
    work = [(image.entry_pcs[ctx], init)]
    visited_events: set = set()
    # the context's owned logical pins (bank B contexts see B0..B4 as pins 0..4)
    phys = [8 + j for j in range(5)] if image.ctx_bank[ctx] else list(range(8))
    owned = sum(1 << j for j, p in enumerate(phys)
                if owns(image, ctx, p))

    rx_bufs: dict = {}                    # tape word -> a RECV whose buffer covers it
    const_reads: set = set()              # tape words the analysis read as constants

    def flag(pc, kind, note=""):
        if not any(f.pc == pc and f.kind == kind for f in cert.findings):
            cert.findings.append(Finding(pc, kind, note))

    def config_faults(pc, a):
        """sec. 6.6 step 1: a CONFIG from block a faults its owner at its completion with
        ADMIT/OWNER if the configuration has tx_pins and d (or, with diff, n) is not a pin
        the context owns, or diff and d == n; otherwise with ADMIT/CONFIG if it is invalid.
        Words not read as constant are taken at their image value, as for tx_pins, and
        the certificate says so. Flags and returns True if the CONFIG faults."""
        from esciss.line import Cfg
        src = consts if consts else (early if pc in early_pcs else {})
        words = [src.get((a + i) & 0xFF) for i in range(3)]
        w2 = image.tape[(a + 2) & 0xFF] if words[2] is None else words[2]
        if (w2 >> 25) & 1:                               # ext: W3 and W4 too
            words += [src.get((a + i) & 0xFF) for i in (3, 4)]
        const_reads.update((a + i) & 0xFF for i, w in enumerate(words) if w is not None)
        known = None not in words
        c = Cfg(*[image.tape[(a + i) & 0xFF] if w is None else w for i, w in enumerate(words)])
        how = "" if known else " (its image value; the block is not read as constant)"
        if c.tx_pins and (not (owned >> c.d) & 1 or (c.diff and (not (owned >> c.n) & 1
                                                                 or c.d == c.n))):
            flag(pc, "OWNER", "the configuration at 0x%02x drives pins this context does "
                              "not own%s" % (a, how))
            return True
        if not c.valid():
            flag(pc, "CONFIG", "the configuration at 0x%02x is invalid (sec. 6.6)%s" % (a, how))
            return True
        if not known:
            flag(pc, "CONFIG", "the configuration at 0x%02x is not read as constant: an STT or a "
                               "receive may change it" % a)
        return False

    def lu_owned(pc, s, need_cfg):
        """sec. 7.7, 6.2: a LINE (not CONFIG), GETL or SEND before this context's first
        CONFIG commits faults ADMIT/OWNER, and so do RECV, CRC and SEND while the unit is
        unconfigured: checked at the commit, before any wait for a running job. Returns
        the state in which the check passes, or None."""
        if s.cf == 0:
            flag(pc, "OWNER", "the line unit before this context's CONFIG")
            return None
        if not need_cfg or s.cf == 2:
            return s
        if s.cf == 3:
            flag(pc, "OWNER", "the line unit unconfigured since an OFF")
            return None
        if s.copy().z.constrain(NOW, LUE, 0):           # the first CONFIG still running
            flag(pc, "OWNER", "the line unit before its first CONFIG completes")
        t = s.copy()
        if not t.z.constrain(LUE, NOW, -1):
            return None
        t.cf = 2
        return t

    def push(pc: int, s: St) -> None:
        if not 0 <= pc < len(words):
            flag(pc, "RANGE", "control leaves memory")
            return
        live = live_at.get(pc, range(NREG))
        for i in range(NREG):
            if i not in live and s.reg[i] != ("top",):
                s.reg[i] = ("top",)
                s.z.free(R[i])
        strict = _decode(words[pc], len(words) - 1)[0] == "GETI"
        for t in _retire_split(s, strict):
            key = t.key(pc)
            ks = keys_at.setdefault(pc, set())
            if key not in ks and len(ks) >= MAX_KEYS_PER_PC:
                # first forget register constants (a frame counter compared with a tape word
                # would make a key per frame), keeping the loop counter: forgetting it lets a
                # counted loop exit at any pass, and a frame of 20 bits becomes one of 1.
                # A constant that every key here already holds alike cannot multiply the
                # keys, so it is kept (a MOVI just before a LINE: its operand stays known)
                full = [k[4] for k in ks if len(k) == len(key)]
                alike = [bool(full) and all(c[i] == key[4][i] for c in full) for i in range(NREG)]
                t.reg = [r if r[0] == "time" or alike[i] else ("top",)
                         for i, r in enumerate(t.reg)]
                key = t.key(pc)
                if key not in ks and len(ks) >= (MAX_KEYS_LC if keys_lc is None else keys_lc):
                    key = t.coarse_key(pc)
                    t.lc = None
            ks.add(key)
            old = seen.get(key)
            if old is not None:
                tz = t.z if [a for a, _ in t.fifo] == [a for a, _ in old.fifo] \
                    else rename_fifo(t, [a for a, _ in old.fifo])
                if tz.leq(old.z) and all(join_reg(a, b) == b for a, b in zip(t.reg, old.reg)) \
                        and t.lr <= old.lr and old.rxne <= t.rxne and old.zrx <= t.zrx:
                    continue
                visits[key] = visits.get(key, 0) + 1
                after = widen_after if t.lc is None else max(widen_after, WIDEN_AFTER_COUNTED)
                t = join_st(old, t, widen=visits[key] > after and pc in heads)
                if not t.z.canon():
                    continue
            seen[key] = t
            work.append((pc, t))

    while work:
        cert.states += 1
        if cert.states > max_states:
            flag(-1, "UNBOUNDED", "state limit")
            break
        pc, st = work.pop()
        name, f = _decode(words[pc], len(words) - 1)
        if name is None:
            flag(pc, "ILLEGAL", "illegal word reachable")
            continue
        s = st.copy()
        nxt = pc + 1

        def setreg(i, v):
            s.reg[i] = v if i in tracked else ("top",)
            if s.reg[i][0] != "time":
                s.z.free(R[i])

        def setz_const(v):
            s.zf = int(v == 0) if v is not None else None

        def go(s2: St, to: int, wlo: float = 0, whi: float = 0) -> None:
            t = s2.copy()
            d = SLOT if name == "LDT" else step
            _advance(t, wlo + d, whi + d)
            if name in ("SETT", "ADDT", "ADDTR"):
                # (a GETL's e has passed, however old it is, and the chip knows it: sec. 7.3)
                ahead = HALF
                if name != "SETT" and st.z.diff(TMR, NOW)[1] <= 0:
                    add = ("const", *ranges.get(pc, (f["imm"], f["imm"]))) if name == "ADDT" else st.reg[f["rs"]]
                    if add[0] == "const" and 0 <= add[1] and add[2] < HALF >> 1:
                        ahead = add[2]                   # (sec. 7.3: a small step from a passed timer)
                if ahead == HALF and t.z.diff(TMR, NOW)[0] <= -HALF:
                    cert.old_waits.add(pc)
                for u in _near(t, ahead):
                    push(to, u)
            else:
                push(to, t)

        # whether Z holds RXREADY's answer (anything else that writes Z ends it: every
        # instruction the ISS has write Z, GETM included, and those modelled as writing it)
        if name == "RXREADY":
            s.zrx = True
        elif name in _ZW or name in _ZW_ISS:
            s.zrx = False

        # ------------------------------------------------------------- data
        if name == "MOVI" and pc in ranges:                # a range (band.py)
            lo, hi = ranges[pc]
            setreg(f["rd"], ("const", lo, hi))
            s.zf = 0 if lo > 0 else None
        elif name == "MOVI":
            setreg(f["rd"], ("const", f["imm"], f["imm"]))
            setz_const(f["imm"])
        elif name == "MOVHI":                              # rd = imm << 16 | rd[15:0]
            lo, hi = ranges.get(pc, (f["imm"], f["imm"]))  # (a range: band.py)
            r = s.reg[f["rd"]]
            if r[0] == "const" and r[1] == r[2]:
                l0 = l1 = int(r[1]) & 0xFFFF
            elif r[0] == "const" and 0 <= r[1] and r[2] <= 0xFFFF:
                l0, l1 = int(r[1]), int(r[2])            # a low half known as a range (MOVI)
            else:
                l0, l1 = 0, 0xFFFF                       # only the high half is known
            v0, v1 = (lo << 16) | l0, (hi << 16) | l1
            setreg(f["rd"], ("const", v0, v1))
            if v0 == v1:
                setz_const(v0)
            else:
                s.zf = 0 if (v0 > 0 and pc in ranges) else None
        elif name == "MOV":
            src = s.reg[f["rs"]]
            if src[0] == "time":
                s.z.assign(R[f["rd"]], R[f["rs"]], 0)
            setreg(f["rd"], src)
            s.zf = None if src[0] != "const" or src[1] != src[2] else int(src[1] == 0)
        elif name in ("ADDI", "ADD", "SUB"):
            a = s.reg[f["rd"]]
            b = (("const", *ranges[pc]) if pc in ranges else ("const", f["imm"], f["imm"]))                 if name == "ADDI" else s.reg[f["rs"]]
            sign = -1 if name == "SUB" else 1
            rd = f["rd"]
            if a[0] == "time" and b[0] == "const" and b[1] == b[2]:
                s.z.shift(R[rd], sign * _signed(b[1]))
                s.zf = None
            elif a[0] == "time" and name == "ADDI" and b[0] == "const":   # a range (band.py)
                s.z.shift_range(R[rd], b[1], b[2])
                s.zf = None
            elif a[0] == "time" and name == "ADD" and b[0] == "const" and \
                    (b[2] <= 0x7FFFFFFF or b[1] >= 0x80000000):
                # a range of values, all on one side of 2^31 (each is added as _signed
                # takes it, as an exact one is): a loaded constant of a band (band.py), or
                # a difference of two times
                s.z.shift_range(R[rd], _signed(b[1]), _signed(b[2]))
                s.zf = None
            elif name == "SUB" and a[0] == b[0] == "time":
                # the difference is the register's value modulo 2^32: an exact one is kept as
                # that (-4 is 0xFFFFFFFC, which a CMP must see), a range only inside 0..2^32-1
                # (a negative or unbounded one is not an interval of register values)
                lo, hi = s.z.diff(R[rd], R[f["rs"]])
                if lo == hi:
                    v = int(lo) % (1 << 32)
                    setreg(rd, ("const", v, v))
                    setz_const(v)
                elif 0 <= lo and hi <= 0xFFFFFFFF:
                    setreg(rd, ("const", lo, hi))
                    s.zf = None
                else:
                    setreg(rd, ("top",))
                    s.zf = None
            elif name != "SUB" and a[0] == "const" and b[0] == "time" and a[1] == a[2]:
                s.z.assign(R[rd], R[f["rs"]], _signed(a[1]))
                setreg(rd, ("time",))
                s.zf = None
            elif a[0] == b[0] == "const":
                if sign > 0:
                    v = ("const", a[1] + b[1], a[2] + b[2])
                else:
                    v = ("const", a[1] - b[2], a[2] - b[1])
                if v[1] == v[2] and 0 <= v[1] <= 0xFFFFFFFF:
                    setreg(rd, v)
                    setz_const(v[1])
                else:
                    setreg(rd, ("top",) if (v[1] < 0 or v[2] > 0xFFFFFFFF) else v)
                    s.zf = None
            else:
                setreg(rd, ("top",))
                s.zf = None
        elif name in ("CMPI", "CMP"):
            a = s.reg[f["rd"]]
            b = (("const", *ranges[pc]) if pc in ranges else ("const", f["imm"], f["imm"])) \
                if name == "CMPI" else s.reg[f["rs"]]
            s.zf = (int(a[1] == b[1]) if (a[0] == b[0] == "const" and a[1] == a[2]
                                          and b[1] == b[2]) else
                    0 if (pc in ranges and a[0] == "const" and a[1] == a[2]
                          and not b[1] <= a[1] <= b[2]) else None)
        elif name in ("AND", "OR", "XOR", "SHL", "SHR", "TSTI"):
            if name != "TSTI":
                setreg(f["rd"], ("top",))
            s.zf = None
        elif name in ("STSH", "GETP", "GETC"):
            setreg(f["rd"], ("top",))
            s.zf = None
        elif name == "GETM":
            setreg(f["rd"], ("top",))                # monitor or line unit state
            # Z from the value read (sec. 7.8); an unowned monitor reads 0
            s.zf = 1 if (f["imm"] <= 2 and not mons) else None
        elif name == "LDT":
            base = ("const", 0, 0) if f["rb"] in fixed else s.reg[f["rb"]]
            v = (consts.get((int(base[1]) + f["imm"]) & 0xFF)
                 if base[0] == "const" and base[1] == base[2] else None)
            if v is not None and f["ra"] in live_at.get(pc + 1, range(NREG)):   # (a dead load matters not)
                const_reads.add((int(base[1]) + f["imm"]) & 0xFF)
            setreg(f["ra"], ("top",) if v is None else ("const", v, v))
        elif name in ("WAITP", "RXREADY", "TXREADY"):
            s.zf = None                              # Z is written from an input
        elif name == "RDTIME":
            s.z.assign(R[f["rd"]], NOW, 0)
            setreg(f["rd"], ("time",))

        # ------------------------------------------------------------- control / time
        if name == "JMP":
            go(s, f["target"])
        elif name in ("JZ", "JNZ"):
            want = 1 if name == "JZ" else 0
            if s.zf is None and s.zrx:
                # only this context pops its RX mailbox, so where RXREADY saw a word
                # it is still there at the next POP (a POP between them ends zrx)
                for to, z in ((f["target"], want), (nxt, 1 - want)):
                    t = s.copy()
                    t.rxne = t.rxne or z == 0
                    go(t, to)
            elif s.zf is None:
                go(s, f["target"])
                go(s, nxt)
            else:
                go(s, f["target"] if s.zf == want else nxt)
        elif name in ("JC", "JNC"):
            go(s, f["target"])
            go(s, nxt)
        elif name == "LDLC":
            s.lc = f["imm"]
            go(s, nxt)
        elif name == "DJNZ":
            if s.lc is not None:
                s.lc = (s.lc - 1) & 0xFFFF
                go(s, f["target"] if s.lc else nxt)
            else:
                go(s, f["target"])
                go(s, nxt)
        elif name == "CALL":
            if nxt == len(words):            # sec. 7: a CALL at the last address faults
                flag(pc, "RANGE", "CALL at the last address")
            else:
                s.lr = frozenset({pc + 1})
                go(s, f["target"])
        elif name == "RET":
            for t in s.lr:
                go(s, t)
        elif name == "SETT":
            r = s.reg[f["rs"]]
            if r[0] == "time":
                s.z.assign(TMR, R[f["rs"]], 0)
            else:
                _any_time(s.z)
            go(s, nxt)
        elif name == "ADDT":
            if pc in ranges:
                s.z.shift_range(TMR, *ranges[pc])
            else:
                s.z.shift(TMR, f["imm"])
            go(s, nxt)
        elif name == "ADDTR":
            r = s.reg[f["rs"]]
            if r[0] == "const" and r[1] == r[2]:
                s.z.shift(TMR, _signed(r[1]))
            else:
                _any_time(s.z)
            go(s, nxt)
        elif name == "WAITT":
            # completes at the first slot c' >= tmr: c' - tmr in [0, 3], or now if passed
            t = s.copy()
            if t.z.constrain(TMR, NOW, 0):           # tmr <= now: immediate
                go(t, nxt)
            t = s.copy()
            if t.z.constrain(NOW, TMR, -1):          # tmr > now: wait until tmr..tmr+3
                t.z.assign(NOW, TMR, 0)
                _advance(t, 0, 3)
                go(t, nxt)
        elif name == "WAITP":
            # sec. 7: a match sets Z = 1, at any time up to the timeout slot (tmr..tmr+3 if
            # tmr is ahead); Z = 0 only once tmr is reached. Following the two apart lets a
            # branch on Z know that the timeout path is at or past tmr.
            t = s.copy()
            if t.z.constrain(TMR, NOW, 0):
                go(t, nxt)                               # tmr passed already: at once
            t = s.copy()
            if t.z.constrain(NOW, TMR, -1):
                # now' in [now, tmr + 3]
                _advance(t, 0, t.z.diff(TMR, NOW)[1] + 3)
                t.z.constrain(NOW, TMR, 3)
                u = t.copy()
                t.zf = 1                                 # a match
                go(t, nxt)
                if u.z.constrain(TMR, NOW, 0):           # timed out: now' >= tmr
                    u.zf = 0
                    go(u, nxt)
        elif name in ("POP", "PUSH"):
            if name == "POP":
                setreg(f["rd"], ("top",))
                # Z is unchanged, but an RXREADY answer in it described the mailbox before
                # this POP took a word: a branch on it no longer says one is there
                s.zrx = False
            if name == "POP" and s.rxne:
                s.rxne = False                           # a word is there: no wait
                go(s, nxt)
            else:
                go(s, nxt, 0, INF)
        elif name == "GETI":
            setreg(f["rd"], ("top",))
            s.zf = None                                  # Z is written from the sampled bits
            smp = [slot for slot, k in s.fifo if k == "SAMPLE"]
            if smp:
                last = smp[-1]
                t = s.copy()
                # completes at the first slot after the last SAMPLE retired: now' > f_last
                hi = t.z.diff(last, NOW)[1]
                _advance(t, 1, hi + 4 if hi < INF else INF)
                t.z.constrain(last, NOW, -1)
                go(t, nxt)
            else:
                go(s, nxt)
        elif name == "HALT":
            continue
        elif name in ("LDT", "STT") and lu_ctx and s.cp is not None:
            # A CONFIG reads the tape 4, 8, ... ticks after its LINE, up to a tick before its end
            # (sec. 6.6). An access tried in one of those cycles waits, retried every 4 ticks,
            # until the slot after: lue + 3. A paired context also has the slot between, 2 ticks
            # after each read, where it does not wait and the CONFIG may still be running.
            t = s.copy()
            if t.z.constrain(NOW, LUE, 0):
                lo, hi = t.z.diff(LUE, NOW)
                known = lo == hi
                if paired and not (known and (lo - 1) % SLOT == 0):
                    go(t, nxt)
                if not (paired and known and (lo - 1) % SLOT):
                    t.z.assign(NOW, LUE, 3)
                    t.cf = 2
                    _cl_settle(t, True)
                    go(t, nxt)
            t = s.copy()
            if t.z.constrain(LUE, NOW, -1):                  # it has ended: no access left
                t.cf = 2
                _cl_settle(t, True)
                go(t, nxt)
        elif name in ("LDT", "STT") and lu_ctx:
            for lo, hi, stale in _port_waits(s.lu, s.fast):
                t = s.copy()
                t.stale = t.stale or stale
                go(t, nxt, lo, hi)
        elif name == "LINE":
            r = s.reg[f["rs"]]
            v = int(r[1]) if r[0] == "const" and r[1] == r[2] else None
            op = None if v is None else (v >> 28) & 0xF
            # a CRC job of unknown length (operand known down to [31:16]: MOVHI): it ends
            # nb ticks after the commit, nb = [15:8] within the operand's range, and
            # writes no tape word
            crc_nb = None
            if v is None and r[0] == "const" and int(r[1]) >> 16 == int(r[2]) >> 16 \
                    and (int(r[1]) >> 28) & 0xF == 2:
                crc_nb = ((int(r[1]) >> 8) & 0xFF, (int(r[2]) >> 8) & 0xFF)
            if op is not None and op > 3:
                flag(pc, "ILLEGAL", f"LINE operation {op}")
                continue
            if op != 3:
                s = lu_owned(pc, s, op != 0)
                if s is None:
                    continue
            elif config_faults(pc, v & 0xFF):
                continue                                 # the owner faults at E_(c+9)
            if op == 0:                                  # OFF: no wait; the unit is left
                was, s.lu = s.lu, "idle"                 # unconfigured (sec. 6.6)
                s.cf = 3
                s.cl, s.cp = (0, True, False), None      # (a running CONFIG is aborted)
                t = s.copy()                             # the last job had ended: its end stays
                if was == "own" and t.z.constrain(LUE, NOW, 0) or was == "idle":
                    go(t, nxt)
                t = s.copy()                             # a job cut short records no end: e is an
                if was != "idle" and (was != "own" or t.z.constrain(NOW, LUE, 0)):  # earlier one's
                    t.z.free(LUE)
                    t.z.constrain(LUE, NOW, 0)
                    go(t, nxt)
                continue
            for t in _lu_wait(s):
                _cl_settle(t, True)                      # (it waited for a running CONFIG)
                if op == 1:                              # its buffer, as the unit sizes it
                    nw = -(-(256 if t.lng else 8) * (((v >> 8) & 0x1F) or 32) // 32)
                    for i in range(min(nw, 256)):
                        rx_bufs.setdefault(((v & 0xFF) + i) & 0xFF, pc)
                if op == 1:                              # RECV
                    t.lu = "armed"
                    t.z.assign(LUA, NOW, 0)
                    t.z.free(LUE)
                    t.z.constrain(LUA, LUE, 0 if t.cl[2] else -1)    # its job ends after the
                                                         # arm, or a refused one at it
                elif op == 2 and (v >> 8) & 0xFF:        # CRC: the last bit at E_(c+nb)
                    t.lu = "own"
                    t.z.assign(LUE, NOW, (v >> 8) & 0xFF)
                elif crc_nb is not None:
                    t.lu = "own"
                    t.z.free(LUE)
                    t.z.constrain(LUE, NOW, crc_nb[1])
                    t.z.constrain(NOW, LUE, -crc_nb[0])
                elif op == 3:                            # CONFIG: complete at E_(c+9)
                    t.lu = "own"                         # (E_(c+17) with ext)
                    t.cf = 2 if t.cf in (1, 2) else 1    # (a running one ended: it waited)
                    a = v & 0xFF
                    src = consts if consts else (early if pc in early_pcs else {})
                    blk = [src.get((a + i) & 0xFF) for i in range(3)]
                    if None in blk:                      # any pin; tx_pins: the image's W0
                        t.fast = True                    # (3.4 campaign: any receiver)
                        t.lng = True
                        t.cp = (0xFFFF, True, True)
                        t.z.free(LUE)                    # ext unknown: c+9 .. c+17
                        t.z.constrain(LUE, NOW, 17)
                        t.z.constrain(NOW, LUE, -9)
                    else:
                        from esciss.line import Cfg
                        ext = bool((blk[2] >> 25) & 1)
                        more = [src.get((a + i) & 0xFF) for i in (3, 4)] if ext else []
                        t.cp = (Cfg(*blk).claimed(), not Cfg(*blk).tx_pins,
                                None in more or _refuses_recv(Cfg(*blk, *more)))
                        if (blk[2] >> 25) & 1:
                            w4 = src.get((a + 4) & 0xFF)
                            if w4 is None or ((w4 >> 21) & 3) in (1, 2):
                                t.fast = True
                            elif ((w4 >> 21) & 3) == 3:
                                w3 = src.get((a + 3) & 0xFF)
                                t.fast = t.fast or w3 is None or Cfg(*blk, w3, w4).fast_rx
                            t.lng = t.lng or w4 is None or bool((w4 >> 25) & 1)
                        t.z.assign(LUE, NOW, 17 if (blk[2] >> 25) & 1 else 9)
                else:
                    # an operation not known: it may be an illegal one (ILLEGAL), OFF (a later
                    # RECV, CRC or SEND faults OWNER) or a CONFIG whose block is not checked,
                    # none of which this path follows. Said here, not left to the TAPE check
                    # below, which also catches it only because every word may be a buffer.
                    if op is None:
                        flag(pc, "LINE", "operation not known: it may be illegal, OFF or a "
                                         "CONFIG (sec. 7.7)")
                    t.lu = "top"
                    t.z.free(LUE)
                    if consts:
                        flag(pc, "TAPE", "LINE operand unknown: a receive buffer could "
                                         "overwrite words read as constants")
                    # it may be a RECV into any word: the F2 check below then flags a word
                    # read as constant from `early` too (before, only `consts` was covered)
                    for a in range(256):
                        rx_bufs.setdefault(a, pc)
                go(t, nxt)
            continue
        elif name == "GETL":
            s = lu_owned(pc, s, False)
            if s is None:
                continue
            setreg(f["rd"], ("top",))
            if s.lu == "armed" and not s.stale:
                w = s.z.diff(NOW, LUA)[1]
                cert.getls[pc] = max(cert.getls.get(pc, -INF), w)
            outs = []
            if s.lu == "idle":                           # the last job's end again
                t = s.copy()
                t.z.assign(TMR, LUE, 0)
                t.z.assign(GE, LUE, 0)
                outs.append((t, 1))
            else:
                ext = s.lu != "own"                      # its end comes from the line
                # a reception stays busy past e until its last word is written, in the
                # first owner slot after e (sec. 6.6 Finish): up to 4 ticks more
                tail = ((2 * SLOT if s.fast else SLOT) if ext else 0)
                t = _mark(s.copy())
                if t.z.constrain(LUE, NOW, -1):          # ended before this GETL
                    _advance(t, 0, tail)                 # (its last write may hold it a slot)
                    _align(t)                            # (0 always fits)
                    t.z.assign(TMR, LUE, 0)
                    t.z.assign(GE, LUE, 0)
                    t.stale = t.stale or ext
                    outs.append((t, 1))
                t = _mark(s.copy())
                if t.z.constrain(NOW, LUE, 0):           # ends while it waits
                    t.z.assign(NOW, LUE, 1)
                    _advance(t, 0, 3 + tail)
                    if _align(t) and t.z.constrain(NOW, TMR, 3):   # (no earlier timeout)
                        t.z.assign(TMR, LUE, 0)
                        t.z.assign(GE, LUE, 0)
                        if ext:
                            t.stale = False
                        outs.append((t, 1))
                t = s.copy()                             # timeout now, still busy
                if t.z.constrain(TMR, NOW, 0) and t.z.constrain(NOW, LUE, tail):
                    outs.append((t, 0))
                t = _mark(s.copy())                      # timeout in a later slot
                if t.z.constrain(NOW, TMR, -1):
                    t.z.assign(NOW, TMR, 0)
                    _advance(t, 0, 3)
                    if _align(t) and t.z.constrain(NOW, LUE, tail):
                        outs.append((t, 0))
                for t, zv in outs:                       # it was waiting until now:
                    if not zv:                           # W counts from here on
                        t.z.assign(LUA, NOW, 0)
            for t, zv in outs:
                t.zf = zv
                if zv:
                    t.lu = "idle"
                    _cl_settle(t, True)                  # (the job, a CONFIG too, ended)
                go(t, nxt)
            continue
        elif name == "SEND":
            cert.events += 1
            visited_events.add(pc)
            site = cert.sends.setdefault(pc, SendSite())
            if len(s.fifo) >= 4:                         # a full FIFO, as for events
                head = s.fifo[0][0]
                s.z.assign(NOW, head, 0)
                _advance(s, 0, 3)
                s.z.free(head)
                s.fifo = s.fifo[1:]
                splits = _retire_split(s)
            else:
                splits = [s]
            for s1 in splits:
                s1 = lu_owned(pc, s1, True)
                if s1 is None:
                    continue
                if s1.cp is not None and s1.cl[1]:       # sec. 6.2 step 3 comes before the wait: a CONFIG that
                    if s1.copy().z.constrain(NOW, LUE, 0):      # still runs leaves the old one in force
                        flag(pc, "OWNER", "the configuration in force has no tx_pins until the running CONFIG completes")
                    if not s1.z.constrain(LUE, NOW, -1):
                        continue
                for t in (e for w in _lu_wait(s1) for e in _entry_wait(w)):
                    if _cl_settle(t, True)[1]:           # sec. 6.2 step 3: tx_pins
                        flag(pc, "OWNER", "the line unit may be configured without tx_pins")
                    lo, hi = t.z.diff(TMR, NOW)
                    late = lo < 1 or hi >= HALF
                    if not t.stale:
                        site.lead = min(site.lead, _bound(lo))
                        g = t.z.diff(TMR, GE)
                        site.turn = (min(site.turn[0], g[0]), max(site.turn[1], g[1]))
                        site.drop = site.drop or late
                    elif late:
                        site.drop_stale = True
                    if late:                             # dropped: Z = 0, nothing else
                        u = t.copy()
                        if hi >= HALF or u.z.constrain(TMR, NOW, 0):
                            u.zf = 0
                            go(u, nxt)
                    u = t.copy()
                    if not (u.z.constrain(NOW, TMR, -1) and u.z.constrain(TMR, NOW, HALF - 1)):
                        continue
                    cert.min_lead = min(cert.min_lead, u.z.diff(TMR, NOW)[0])
                    if u.fifo:
                        flo, fhi = u.z.diff(TMR, u.fifo[-1][0])
                        if flo < 1:
                            flag(pc, "ORDER", f"tmr - tail in [{flo}, {fhi}]")
                        if not u.z.constrain(u.fifo[-1][0], TMR, -1):
                            continue
                    slot = u.free_slot()
                    u.z.assign(slot, TMR, 0)
                    u.fifo.append((slot, "LINE"))
                    u.lu = "own"
                    u.z.free(LUE)
                    u.z.constrain(TMR, LUE, 0)           # the packet ends at or after d
                    u.z.constrain(LUE, TMR, PACKET_MAX)
                    u.zf = 1
                    go(u, nxt)
            continue
        elif name in EVENTS:
            cert.events += 1
            visited_events.add(pc)
            # static admission rules (sec. 6.2 steps 2-3): decided by the image itself
            if name != "SAMPLE" and f["mask"] == 0:
                flag(pc, "MASK", "event with an empty mask")
                continue
            drive = name in ("EMIT", "EMITR", "EMITX")
            if drive and f["mask"] & ~owned:
                flag(pc, "OWNER", f"drives pins 0x{f['mask'] & ~owned & 0xFF:02x} not owned by ctx {ctx}")
                continue
            # FIFO full: 4 entries in Q -> complete 0..3 ticks after the head's deadline
            if len(s.fifo) >= 4:
                head = s.fifo[0][0]
                s.z.assign(NOW, head, 0)
                _advance(s, 0, 3)
                s.z.free(head)
                s.fifo = s.fifo[1:]
                # remaining entries may also have retired meanwhile
                splits = _retire_split(s)
            else:
                splits = [s]
            for t in splits:
                # sec. 6.2 step 3: a pin claimed by the configuration in force at the commit
                if drive and lu_ctx and f["mask"] & _cl_settle(t)[0]:
                    flag(pc, "OWNER", "may drive a pin the line unit claims")
                lead_lo, lead_hi = t.z.diff(TMR, NOW)
                cert.min_lead = min(cert.min_lead, _bound(lead_lo))
                if lead_lo < 1 or lead_hi >= HALF:
                    flag(pc, "PAST", f"lead in [{lead_lo}, {lead_hi}]")
                if t.fifo:
                    lo, hi = t.z.diff(TMR, t.fifo[-1][0])
                    if lo < 1:
                        flag(pc, "ORDER", f"tmr - tail in [{lo}, {hi}]")
                u = t.copy()
                # assume the checks passed (a failing path faults and stops)
                if not (u.z.constrain(NOW, TMR, -1)
                        and (not u.fifo or u.z.constrain(u.fifo[-1][0], TMR, -1))):
                    continue
                slot = u.free_slot()
                u.z.assign(slot, TMR, 0)
                u.fifo.append((slot, "SAMPLE" if name == "SAMPLE" else "DRIVE"))
                go(u, nxt)
            continue
        else:
            go(s, nxt)

    hit = sorted(a for a in const_reads if a in rx_bufs)
    if hit:                                       # a receive may change a word read as constant
        flag(rx_bufs[hit[0]], "TAPE", "the receive buffer covers tape words read as constants: "
             + ", ".join("0x%02x" % a for a in hit[:6]))
    # Guard against vacuous proofs: every event site the control-flow graph can reach must
    # have been analysed, otherwise the analysis lost paths (a bug or a precision limit).
    # (An analysis stopped by its state limit says so, and has of course not seen them all.)
    missed = sorted(_cfg_events(image, ctx) - visited_events)
    if missed and not any(f.kind == "UNBOUNDED" for f in cert.findings):
        flag(missed[0], "INCOMPLETE", f"event sites never analysed: {missed[:8]}")
    if cert.findings:
        cert.status = "POSSIBLE"
    if cert.old_waits:
        cert.notes.append(f"pc {', '.join(map(str, sorted(cert.old_waits)))} may set the timer to a tick from "
                          "2^31 ticks ago or earlier (a POP or PUSH before it can wait that long): a wait then "
                          "takes it for a coming one, up to 2^31 ticks away")
    return cert


def _cfg_events(image: Image, ctx: int) -> set:
    """Event instructions reachable in the control-flow graph (every branch both ways,
    RET to the return address of every CALL this context reaches, and to 0 where one can
    come with no CALL before it: another context's subroutines are not reachable through a
    RET)."""
    image = page_view(image, ctx)
    rets, ret_reached = set(_lr0(image, ctx)), False
    seen, todo, ev = set(), [image.entry_pcs[ctx]], set()
    while todo:
        pc = todo.pop()
        if pc in seen or not 0 <= pc < len(image.words):
            continue
        seen.add(pc)
        name, f = _decode(image.words[pc], len(image.words) - 1)
        if name is None or name == "HALT":
            continue
        if name in EVENTS or name == "SEND":
            ev.add(pc)
        if name == "JMP":
            todo.append(f["target"])
        elif name == "CALL":
            rets.add(pc + 1)
            todo += [f["target"], pc + 1] if ret_reached else [f["target"]]
        elif name in ("JZ", "JNZ", "JC", "JNC", "DJNZ"):
            todo += [f["target"], pc + 1]
        elif name == "RET":
            ret_reached = True
            todo += list(rets)
        else:
            todo.append(pc + 1)
    return ev


def certify(image: Image, witness_trials: int = 0, ranges: Optional[dict] = None) -> list[Cert]:
    """One Cert per enabled context. `ranges` ({ctx: {pc: (lo, hi)}}) widens immediates to
    ranges (RANGE_OPS, see analyse); a witness search, if asked for, runs on the image."""
    out = []
    for k, en in enumerate(image.ctx_enable):
        if not en:
            continue
        kw = {"ranges": ranges[k]} if ranges and ranges.get(k) else {}
        c = analyse(image, k, **kw)
        # Keeping loop counts past MAX_KEYS_PER_PC (up to MAX_KEYS_LC keys a pc) is more
        # precise for a counted loop inside an uncounted one, but in a program of many
        # counted loops (eth_tx) it can multiply the states past the limit. Then the
        # analysis runs again without that tier, as before it existed; each is sound.
        if any(f.kind == "UNBOUNDED" for f in c.findings):
            c2 = analyse(image, k, keys_lc=MAX_KEYS_PER_PC, **kw)
            if not any(f.kind == "UNBOUNDED" for f in c2.findings):
                c = c2
        if c.status == "POSSIBLE" and witness_trials:
            w = witness(image, k, witness_trials)
            c.status, c.witness = ("REFUTED", w) if w else ("NOT_PROVEN", None)
        out.append(c)
    return out


def witness(image: Image, ctx: int, trials: int = 50, ticks: int = 20_000,
            first_seed: int = 0, burst_only: bool = False) -> Optional[dict]:
    """Search for inputs that make context `ctx` fault with ADMIT on the ISS. Two input
    strategies alternate: random pin waveforms with sparse host words, and host words in
    back-to-back bursts over a long run (a frame-at-a-time protocol must cope with a host
    that never pauses). The host also reads the TX mailboxes, at times of its own: a program
    whose PUSH waits goes on only then. The fault counts whether or not another context has
    faulted before (the chip's first-fault record holds one). Seeds run from `first_seed`;
    `burst_only` keeps the second strategy alone. Returns a reproducer, or None."""
    from esciss import Machine
    for seed in range(first_seed, first_seed + trials):
        rng = random.Random(seed)
        burst = burst_only or seed % 2 == 1
        period = [rng.choice([1, 3, 7, 40, 300, 5000]) for _ in range(8)]
        phase = [rng.randrange(1000) for _ in range(8)]
        idle_high = burst and rng.random() < 0.7

        def board(t, out, oe, period=period, phase=phase, idle_high=idle_high):
            if idle_high:
                return ((oe & out) | (~oe & 0xFF)) & 0xFF        # pulled-up, quiet bus
            ext = 0
            for i in range(8):
                ext |= (((t + phase[i]) // period[i]) & 1) << i
            return ((oe & out) | (~oe & ext)) & 0xFF
        def board_b(t, ob, period=period, phase=phase, idle_high=idle_high):
            if idle_high:
                return 0x1F
            return sum((((t + phase[i]) // period[i]) & 1) << i for i in range(5))
        m = Machine(image, board=board, board_b=board_b)
        found: list = []
        real_fault = m._fault

        def fault(k, cause, sub, pc, tick, *args, found=found, real_fault=real_fault, **kw):
            if k == ctx and cause == ISA.fault_causes["ADMIT"] and not found:
                found.append({"tick": tick, "pc": pc, "subcode": sub})
            return real_fault(k, cause, sub, pc, tick, *args, **kw)
        m._fault = fault
        reads = random.Random(seed + 0x7C)       # (its own stream: the waveforms stay as they were)
        lazy = reads.choice([0.0, 0.02, 0.3])
        horizon = ticks * (8 if burst else 1)
        step = 23 if burst else 97
        for _ in range(0, horizon, step):
            m.run(step, stop_when_idle=False)
            if burst or rng.random() < 0.5:
                try:
                    m.host_rx_push(ctx, rng.randrange(1 << 32) if not burst else rng.randrange(256))
                except RuntimeError:
                    pass
            for k, x in enumerate(m.ctx):
                if x.tx and reads.random() >= lazy:
                    m.host_tx_pop(k)
            if found or m.ctx[ctx].state != 1:   # (halted or faulted otherwise: nothing more to see)
                break
        if found:
            return {"seed": seed, **found[0], "strategy": "burst" if burst else "random"}
    return None
