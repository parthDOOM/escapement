"""Live reload: the checks a host makes before it (CPython: uses escert).

plan_reload(running, new, ctx) returns the program-store runs that turn `running` (the image
the chip runs) into `new` for context ctx, after checking that the reload cannot disturb any
other context or break ctx's own timing:

- the configuration is unchanged (enables, entry PCs, pins, banks, pairing): a reload keeps
  the context's pins and slots, so the new program must be built for the same ones;
- no changed word is in a page another enabled context fetches from: its own page (v2, S-A)
  and, for a spanning context (3.1), its partner's. This is the assumption of the
  non-interference proof (formal/esc_ni_env.v: a live write never lands in a page j fetches
  from), and with it the proof covers the reload. A program store of one page (256 words)
  is shared by every context, so it can be reloaded only while no other context runs;
  give each context its own page instead (escasm.paged);
- no other enabled context can reach an instruction of the capture unit, whose drain shares
  the tape port with every context's LDT and STT; and one that uses the line unit or the bus
  timing monitor does so alone: no other context, ctx in its old program or its new one
  included, can reach that unit's claiming instruction (LINE, MON). These are the proof's
  other assumptions (3.4: before, any shared unit was refused);
- no other enabled context reads the tape (LDT, or through the line unit: a CONFIG reads its
  configuration words, a SEND or a CRC job streams tape words) while ctx, in its old program
  or its new one, can write it (STT, or a capture or line-unit reception into the tape): the
  proof gives both copies the same tape read data, so a tape word ctx writes must not be one
  another context reads. Tape addresses come from registers, so this is checked by
  instruction, not address;
- no other enabled context reads pins (GETP, WAITP, SAMPLE, EXPECT, a line-unit reception,
  the monitor) that can include a bank A pin ctx owns: a bank A pin reads back what drives
  it, and the proof gives both copies the same pins;
- the reload changes no word the images set with .tape: the host writes the tape only while
  the chip is stopped (WRITE_TAPE), so the chip keeps the running image's;
- every tape word escert takes as constant for ctx in `new` (a line unit's configuration
  words, read at its CONFIG) keeps that value for the whole run of `running`: escert reads
  them from the image as a run from START would find them, and the reloaded context finds
  instead what the run so far left there, which ctx's old program, a receive or a capture
  may have written;

- escert certifies ctx in `new` (CHECKED): a restarted context sees what a run start shows
  it (with the tape rules above), so the certificate holds for the reloaded program as it
  would after START.
"""

from __future__ import annotations

from escasm import page_view, spans
from escert import _decode, _reach, _uses_line, analyse, const_tape, const_tape_before_stores

# The capture unit's instructions. Its drain waits for a free tape port, and every context's
# LDT and STT makes the port busy (11-SEMANTICS §6.5), so a context that uses it sees the
# others' timing (GETC's pointer, and an overflow): the non-interference proof never covers
# it (ni_ok_insn in formal/esc_ni_env.v).
CAPTURE_OPS = frozenset({"CAPT", "GETC"})

# The line unit and the bus timing monitor belong to their first user in a run, and no other
# context can touch a unit it does not own (§7.7, §7.8). So a context that uses one is covered
# while no other context can claim it: none can reach the claiming instruction (a CONFIG is a
# LINE; MON). The proof (esc_ni_env.v, u_line and u_mon) assumes exactly that. GETM stays
# allowed everywhere: it reads 0 in a context that owns neither unit.
UNITS = {"line unit": (frozenset({"SEND", "LINE", "GETL"}), "LINE"),
         "bus timing monitor": (frozenset({"MON"}), "MON")}

# The instructions by which a context puts words into the tape: a store, and the capture unit
# and the line unit's receiver, which write their records and packets there.
TAPE_WRITE_OPS = frozenset({"STT", "CAPT", "LINE"})

# The instructions by which a context reads the tape: a load, and the line unit, which reads
# its configuration (W0 to W4) at a CONFIG and streams tape words for a SEND or a CRC job.
TAPE_READ_OPS = frozenset({"LDT"}) | UNITS["line unit"][0]

# The instructions by which a context reads its pins: GETP, WAITP, SAMPLE and EXPECT read its
# bank's inputs, the line unit receives from them, and the bus timing monitor watches any
# physical pin. A bank A pin is bidirectional, so a pin one context drives is an input every
# other context on bank A reads back, while the proof gives both copies the same pins
# (formal/esc_ni_env.v). A bank B pin's output and input are separate package pins.
MON_OPS = frozenset({"MON"})
PIN_READ_OPS = frozenset({"GETP", "WAITP", "SAMPLE", "EXPECT", "LINE"}) | MON_OPS


def _ops(image, k: int) -> set:
    """The instruction names context k can reach in `image`."""
    view = page_view(image, k)
    return {_decode(view.words[pc], len(view.words) - 1)[0] for pc in _reach(image, k)}


CONFIG = ("ctx_enable_mask", "entry_pcs_packed", "pin_owned_mask", "pin_owner_packed",
          "pin_od_mask", "ctx_bank_mask", "ctx_pair_mask", "ctx_page_packed", "ctx_span_mask")


def plan_reload(running, new, ctx: int) -> list:
    for f in CONFIG:
        if getattr(running, f, 0) != getattr(new, f, 0):
            raise ValueError(f"reload changes the configuration ({f}); load() it while stopped")
    if not running.ctx_enable[ctx]:
        raise ValueError(f"context {ctx} is not enabled")
    if len(running.words) != len(new.words):
        raise ValueError("reload changes the program store's size; load() it while stopped")
    tape = sorted(a for a in set(running.tape_used) | set(new.tape_used)
                  if running.tape[a] != new.tape[a])
    if tape:
        raise ValueError(f"reload changes tape words set by .tape ({tape[:8]}), which the host "
                         f"writes only while stopped; load() it while stopped")
    changed = [a for a in range(len(new.words)) if running.words[a] != new.words[a]]
    if not changed:
        return []
    paged = len(new.words) > 256
    writes = sorted((_ops(running, ctx) | _ops(new, ctx)) & TAPE_WRITE_OPS)
    all_ops = {m: _ops(running, m) if running.ctx_enable[m] else set() for m in range(4)}
    new_ops = _ops(new, ctx)
    drives_a = [i for i in range(8) if running.pin_owned[i] and running.pin_owner[i] == ctx]
    for k in range(4):
        if k != ctx and running.ctx_enable[k]:
            # the pages k fetches from: its own, and a spanning k's partner's
            pages = {running.ctx_page[k] if paged else 0}
            if paged and spans(running, k):
                pages.add(running.ctx_page[k ^ 2])
            hit = sorted(a for a in changed if a // 256 in pages)
            if hit:
                raise ValueError(f"reload writes page {hit[0] // 256}, which context {k} fetches "
                                 f"from (words {hit[:8]}); give each context its own page, or "
                                 f"load() it while stopped")
            ops = _ops(running, k)
            cap = sorted(ops & CAPTURE_OPS)
            if cap:
                raise ValueError(f"context {k} uses the capture unit ({', '.join(cap)}), whose "
                                 f"tape port every context shares; load() it while stopped")
            for unit, (uses, claim) in UNITS.items():
                if not ops & uses:
                    continue
                rivals = [m for m in range(4) if m != k and running.ctx_enable[m]
                          and claim in (all_ops[m] | (new_ops if m == ctx else set()))]
                if rivals:
                    raise ValueError(f"context {k} uses the {unit} and context {rivals[0]} can "
                                     f"claim it ({claim}); load() it while stopped")
            reads = sorted(ops & TAPE_READ_OPS)
            if writes and reads:
                raise ValueError(f"context {k} reads the tape ({', '.join(reads)}) and context "
                                 f"{ctx} can write it ({', '.join(writes)}), so the reload could "
                                 f"change what {k} reads; load() it while stopped")
            pin_reads = sorted(ops & (PIN_READ_OPS if not running.ctx_bank[k] else MON_OPS))
            if drives_a and pin_reads:
                raise ValueError(f"context {k} reads pins ({', '.join(pin_reads)}) and context "
                                 f"{ctx} drives bank A pins {drives_a}, which read back on the "
                                 f"chip, so the reload could change what {k} reads; load() it "
                                 f"while stopped")
    if _uses_line(new, ctx):
        # the words analyse(new, ctx) takes as constant (const_tape, and the words still
        # holding their image value before its first store with a register address)
        need = dict(const_tape(new))
        need.update(const_tape_before_stores(new, ctx)[0])
        have = const_tape(running)
        moved = sorted(a for a, v in need.items() if have.get(a) != v)
        if moved:
            raise ValueError(f"context {ctx}'s new program reads tape words {moved[:8]} (its line "
                             f"unit's configuration) as its image sets them, but in the running "
                             f"image they can change during the run (a store, a receive or a "
                             f"capture, context {ctx}'s old program included); load() it while "
                             f"stopped")
    cert = analyse(new, ctx)
    if cert.status != "CHECKED":
        raise ValueError(f"context {ctx} of the new image is not certified: {cert.status}")
    runs, start, prev = [], None, None
    for a in changed + [None]:
        if start is not None and a == prev + 1 and a % 256:      # a run stays in one page
            prev = a
            continue
        if start is not None:
            runs.append((start, new.words[start:prev + 1]))
        start = prev = a
    return runs
