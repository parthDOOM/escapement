"""Constrained-random Escapement programs and boards for ISS <-> RTL co-simulation.

Programs are assembly text (assembled by escasm), so every generated case is a
readable, replayable artifact. Generation is deterministic in the seed.
The generator deliberately produces faults (every ADMIT subcode, ILLEGAL words) and
waits, not only "nice" programs: agreement on failure behaviour is the point. (PC_RANGE
needs code at PC 255: the directed case stt_faults_do_not_write in test_cosim.py.)
v1.6: a third of the seeds also call subroutines and use the host mailboxes (PUSH, POP,
RXREADY, TXREADY), from a third generator, with a host (make_host) that pushes and drains;
every other seed keeps its earlier program.
v3.4 (corner coverage): gen_corner_program / corner_case, corner-biased programs in a seed range
of their own (CORNER_SEED0 on); every seed below it keeps its program.
v1.2: some contexts use pin bank B, and capture may watch it. Those choices come from a
second generator, so a seed that picks no bank B context yields its v1.1 program.
"""

from __future__ import annotations

import random

DATA_R = ["MOV", "ADD", "SUB", "AND", "OR", "XOR", "CMP"]
DATA_I = ["MOVI", "MOVHI", "ADDI", "CMPI", "TSTI"]
BRANCH = ["JZ", "JNZ", "JC", "JNC", "JMP"]


def _reg(rng: random.Random) -> str:
    return f"r{rng.randrange(6)}"


def _mask(rng: random.Random, pins: list[int], nasty: bool = True) -> int:
    if pins and rng.random() < (0.85 if nasty else 0.99):
        m = 0
        for p in pins:
            if rng.random() < 0.6:
                m |= 1 << p
        return m or (1 << rng.choice(pins))
    return rng.randrange(256)  # may hit unowned pins (OWNER) or be 0 (MASK)


def _tape_op(rng: random.Random, nasty: bool, capt_bank: float = 0.0) -> list[str]:
    """v1.1 tape/capture traffic: loads/stores (bursts contend with capture drains),
    CAPT with sensible or garbage configurations (a quarter of the sensible ones in
    stream mode, v1.3), GETC, SAMPLE -> GETI (GETI waits)."""
    r = rng.random()
    if r < 0.40:
        n = rng.choice([1, 1, 2, 3, 6]) if nasty else rng.choice([1, 2, 4, 8])
        return [f"    {rng.choice(['LDT', 'STT'])} {_reg(rng)}, {_reg(rng)}, {rng.randrange(256)}"
                for _ in range(n)]
    if r < 0.65:
        reg = _reg(rng)
        if nasty and rng.random() < 0.4:
            v = rng.randrange(1 << 32)
        else:
            base = rng.randrange(256)
            size = rng.choice([1, 2, 3, 8, 64, 256])
            v = ((1 << 31) | (rng.randrange(2) << 24) | (rng.choice([0xFF, rng.randrange(256)]) << 16)
                 | (((base + size) & 0xFF) << 8) | base)
            if capt_bank and rng.random() < capt_bank:
                v |= 1 << 25                       # watch bank B (v1.2)
            if (base * 7 + size) % 4 == 0:
                v |= 1 << 26                       # stream (v1.3); no host acks: holds
            if rng.random() < 0.15:
                v &= 0x7FFFFFFF                    # disable
        return [f"    MOVI {reg}, {v & 0xFFFF}", f"    MOVHI {reg}, {v >> 16}", f"    CAPT {reg}"]
    if r < 0.80:
        return [f"    GETC {_reg(rng)}"]
    return [f"    SAMPLE {rng.randrange(8)}, {rng.choice(['LSB', 'MSB'])}",
            f"    GETI {_reg(rng)}"]


def _mon_op(rng: random.Random, nasty: bool) -> list[str]:
    """v3 bus timing monitor: MON with a rule on pins 0..12 (sometimes 13..15, which never
    change), limits near the intervals random programs make, or garbage; GETM with each
    selector (and one past them; 3 and 4 read the line unit for its owner only)."""
    if rng.random() < 0.6:
        ra, rb = rng.sample(["r0", "r1", "r2", "r3", "r4", "r5"], 2)
        if nasty and rng.random() < 0.2:
            a, b = rng.randrange(1 << 32), rng.randrange(1 << 32)
        else:
            pf = rng.randrange(16) if rng.random() < 0.1 else rng.randrange(13)
            pt = rng.randrange(16) if rng.random() < 0.1 else rng.randrange(13)
            mn = rng.choice([0, rng.randrange(1, 12), rng.randrange(1, 200)])
            mx = rng.choice([0, rng.randrange(1, 20), rng.randrange(1, 400)])
            a = (int(rng.random() < 0.85) << 31 | rng.randrange(4) << 29 | pf << 25
                 | rng.randrange(4) << 23 | pt << 19 | rng.randrange(4) << 17 | mn)
            b = int(rng.random() < 0.1) << 31 | mx
        return [f"    MOVI {ra}, {a & 0xFFFF}", f"    MOVHI {ra}, {a >> 16}",
                f"    MOVI {rb}, {b & 0xFFFF}", f"    MOVHI {rb}, {b >> 16}",
                f"    MON {ra}, {rb}"]
    return [f"    GETM {_reg(rng)}, {rng.choice([0, 1, 2, 0, 1, 3, 4, 3, 4, 5])}"]


LU_CFG = 0xF4      # v1.4: line unit configuration blocks at tape words 0xF4..0xFF


def lu_blocks(rng: random.Random, owned: dict[int, list[int]], owner: int) -> list[str]:
    """Four configuration blocks (W0, W1, W2) at LU_CFG: mostly valid, with short bit
    periods so packets fit a run. Block 0 is valid on the owner's pins (no tx_pins if it
    owns fewer than two); the others may be invalid or on pins it does not own (CONFIG
    faults OWNER or CONFIG)."""
    pins = sorted({p for ps in owned.values() for p in ps}) or [0, 1]
    mine = owned.get(owner) or []
    words = []
    for b in range(4):
        d, n, r = rng.choice(pins), rng.choice(pins), rng.choice(pins)
        if b == 0 and len(mine) >= 2:
            d, n = rng.sample(mine, 2)
        elif b == 0:
            d = n = r = rng.choice(mine or [0])
        w0 = (d | n << 3 | r << 6 | rng.randrange(2) << 9 | rng.randrange(2) << 10
              | rng.randrange(2) << 11 | rng.choice([0, 0, 1, 3, 5, 6]) << 12 | rng.randrange(2) << 15
              | rng.randrange(4) << 16 | rng.randrange(2) << 18 | rng.randrange(2) << 19
              | int(rng.random() < 0.8) << 20 | rng.choice([0, 0x80, rng.randrange(256)]) << 24)
        p = rng.choice([8, 9, 12, 16])
        w1 = p | rng.choice([0, 0, 64, 255]) << 12 | rng.randrange(4, p) << 20
        if rng.random() < 0.15:
            w1 = rng.choice([7 | 5 << 20, 10 | 10 << 20, 10 | 3 << 20])     # invalid
        w2 = (rng.choice([0, 0x8005, 0x2800, 0x8B32, 0x3100]) | rng.randrange(1 << 9) << 16
              | rng.choice([0, 0, 1, 2]) << 21)
        if b == 0:
            w1 = p | rng.choice([0, 64]) << 12 | rng.randrange(4, p) << 20
            if len(mine) < 2:
                w0 &= ~(1 << 20)                                            # receive only
        elif rng.random() < 0.1:
            w0 = rng.randrange(1 << 32)                                     # anything
        words += [w0, w1, w2]
    return [f".tape {LU_CFG}, " + ", ".join(f"0x{w:08x}" for w in words)]


def _line_op(rng: random.Random, nasty: bool) -> list[str]:
    """v1.4 line unit traffic: CONFIG, RECV, CRC, SEND, GETL waits and OFF, from any
    context (only the owner may, so the others fault OWNER), with real waits on jobs and
    on the unit's tape cycles."""
    reg = _reg(rng)
    r = rng.random()

    def val(v: int) -> list[str]:
        return [f"    MOVI {reg}, {v & 0xFFFF}", f"    MOVHI {reg}, {(v >> 16) & 0xFFFF}"]

    if r < 0.14:
        return val(3 << 28 | (LU_CFG + 3 * rng.randrange(4))) + [f"    LINE {reg}"]
    if r < 0.30:
        lim = rng.choice([0, 1, 2, 8, 31, rng.randrange(32)])
        return val(1 << 28 | lim << 8 | rng.randrange(0x80, 0xF0)) + [f"    LINE {reg}"]
    if r < 0.40:
        nb = rng.choice([0, 1, 5, 16, 32, 33, 64, rng.randrange(256)])
        return val(2 << 28 | rng.randrange(2) << 16 | nb << 8 | rng.randrange(256)) + [f"    LINE {reg}"]
    if r < 0.62:
        nb = rng.choice([0, 0, 1, 8, 16, 32, 33, rng.randrange(128)])
        v = rng.randrange(256) << 16 | rng.randrange(2) << 15 | nb << 8 | rng.randrange(256)
        lead = rng.choice([1, 2, 6, 20, 40, rng.randrange(1, 300)])
        return [f"    RDTIME {reg}", f"    ADDI {reg}, {lead}", f"    SETT {reg}"] + val(v) + [f"    SEND {reg}"]
    if r < 0.86:
        return [f"    ADDT {rng.choice([1, 8, 50, 300, 2000])}", f"    GETL {reg}"]
    if r < 0.94:
        return val(rng.randrange(1 << 28)) + [f"    LINE {reg}"]          # OFF
    v = rng.randrange(4, 16) << 28 if nasty else 0
    return val(v) + [f"    LINE {reg}"]                                    # ILLEGAL (nasty)


def _mbx_op(rng: random.Random, nasty: bool, subs: list[str], k: int, new_label) -> list[str]:
    """v1.6: a subroutine call or a mailbox instruction. A bare POP on an empty RX mailbox
    or PUSH on a full TX mailbox waits for the host; READY tests skip the wait instead."""
    r, reg = rng.random(), _reg(rng)
    if r < 0.2:
        return [f"    PUSH {reg}"]
    if r < 0.38:
        return [f"    POP {reg}"]
    if r < 0.64:
        lbl = new_label()
        test, op = ("RXREADY", f"POP {reg}") if r < 0.52 else ("TXREADY", f"PUSH {reg}")
        return [f"    {test}", f"    JZ {lbl}", f"    {op}", f"{lbl}:"]
    if r < 0.7:
        return [f"    {rng.choice(['RXREADY', 'TXREADY'])}"]
    if r < 0.97 or not nasty:
        subs.append(f"c{k}_S{len(subs)}")
        return [f"    CALL {subs[-1]}"]
    return ["    RET"]                              # with no CALL: to the reset link


def _subroutine(rng: random.Random, name: str, owned: list[int], nasty: bool) -> list[str]:
    """A subroutine body, placed after the context's last HALT: a few data, timer, event
    and mailbox instructions, then RET (in nasty seeds sometimes a nested CALL first,
    which overwrites the one link register)."""
    lines = [f"{name}:"]
    for _ in range(rng.randrange(1, 4)):
        r, reg = rng.random(), _reg(rng)
        if r < 0.4:
            lines.append(f"    {rng.choice(DATA_R)} {reg}, {_reg(rng)}")
        elif r < 0.6:
            lines.append(f"    ADDT {rng.randrange(1, 60)}")
        elif r < 0.8 and owned:
            m = 1 << rng.choice(owned)
            lines.append(f"    EMIT 0x{m:02x}, 0x{rng.randrange(256) & m:02x}, 0x{m:02x}")
        else:
            lines.append(f"    {rng.choice(['PUSH', 'POP'])} {reg}")
    if nasty and rng.random() < 0.1:
        lines.append(f"    CALL {name}")
    lines.append("    RET")
    return lines


def gen_context(rng: random.Random, k: int, owned: list[int], length: int,
                nasty: bool = True, capt_bank: float = 0.0,
                lu: random.Random | None = None, lu_rate: float = 0.0,
                mb: random.Random | None = None, mb_rate: float = 0.0,
                mo: random.Random | None = None, mo_rate: float = 0.0) -> list[str]:
    lines = [f"ctx{k}_start:"]
    if lu is not None and lu_rate > 0.1:          # the line unit's intended owner
        lines += [f"    MOVI r3, {LU_CFG}", "    MOVHI r3, 0x3000", "    LINE r3"]
    label_n = 0
    pending_forward: list[str] = []
    subs: list[str] = []

    def new_label() -> str:
        nonlocal label_n
        label_n += 1
        return f"c{k}_L{label_n}"

    # Start with a small tmr lead so early events are usually admissible.
    lines.append(f"    ADDT {rng.randrange(4, 40)}")
    i = 0
    while i < length:
        r = rng.random()
        if not nasty:
            # "nice" profile: keep events admissible and runs long
            if r >= 0.97:
                r = rng.random() * 0.97          # no raw words, fewer HALTs
            if i % 9 == 0:
                reg = _reg(rng)
                lines += [f"    RDTIME {reg}", f"    ADDI {reg}, {rng.randrange(16, 60)}",
                          f"    SETT {reg}"]
            if 0.57 <= r < 0.76:
                lines.append(f"    ADDT {rng.randrange(6, 40)}")
            if 0.91 <= r < 0.94:
                r = 0.92                          # more DJNZ loops
        if pending_forward and rng.random() < 0.25:
            lines.append(f"{pending_forward.pop()}:")
        if lu is not None and lu.random() < lu_rate:   # v1.4 line unit (own generator)
            lines += _line_op(lu, nasty)
        if mb is not None and mb.random() < mb_rate:   # v1.6 subroutines, mailboxes
            lines += _mbx_op(mb, nasty, subs, k, new_label)
        if mo is not None and mo.random() < mo_rate:   # v3 monitor (own generator)
            lines += _mon_op(mo, nasty)
        if rng.random() < 0.10:                    # v1.1 tape / capture / GETI-wait
            ops = _tape_op(rng, nasty, capt_bank)
            lines += ops
            i += len(ops)
            continue
        if r < 0.22:
            op = rng.choice(DATA_R)
            lines.append(f"    {op} {_reg(rng)}, {_reg(rng)}")
        elif r < 0.36:
            op = rng.choice(DATA_I)
            imm = rng.choice([0, 1, 0xFFFF, rng.randrange(1 << 16), rng.randrange(16)])
            lines.append(f"    {op} {_reg(rng)}, {imm}")
        elif r < 0.41:
            lines.append(f"    {rng.choice(['SHL', 'SHR'])} {_reg(rng)}, {rng.choice([0, 1, 31, rng.randrange(32)])}")
        elif r < 0.44:
            lines.append(f"    {rng.choice(['LDSH', 'STSH'])} {_reg(rng)}")
        elif r < 0.52:
            lines.append(f"    ADDT {rng.choice([1, 2, 3, 4, rng.randrange(1, 120), rng.randrange(1, 600)])}")
        elif r < 0.55:
            reg = _reg(rng)
            lines += [f"    RDTIME {reg}", f"    ADDI {reg}, {rng.randrange(0, 80)}", f"    SETT {reg}"]
            i += 2
        elif r < 0.57:
            reg = _reg(rng)
            lines += [f"    MOVI {reg}, {rng.randrange(0, 200)}", f"    ADDTR {reg}"]
            i += 1
        elif r < 0.68:
            m = _mask(rng, owned, nasty)
            kind = rng.random()
            if kind < 0.45:
                lines.append(f"    EMIT 0x{m:02x}, 0x{rng.randrange(256):02x}, 0x{rng.randrange(256) & m | (m if rng.random() < 0.7 else 0):02x}")
            elif kind < 0.7:
                lines.append(f"    EMITR 0x{m:02x}, {_reg(rng)}, 0x{m:02x}")
            else:
                lines.append(f"    EMITX 0x{m:02x}, {rng.choice(['LSB', 'MSB'])}, 0x{m:02x}")
        elif r < 0.76:
            lines.append(f"    SAMPLE {rng.randrange(8)}, {rng.choice(['LSB', 'MSB'])}")
        elif r < 0.80:
            lines.append(f"    {rng.choice(['GETP', 'GETI'])} {_reg(rng)}")
        elif r < 0.83:
            m = rng.randrange(256)
            lines.append(f"    WAITP 0x{m:02x}, 0x{rng.randrange(256) & m:02x}")
        elif r < 0.85:
            lines.append("    WAITT")
        elif r < 0.91:
            lbl = new_label()
            pending_forward.append(lbl)
            lines.append(f"    {rng.choice(BRANCH)} {lbl}")
        elif r < 0.94:
            lbl = new_label()
            n = rng.randrange(1, 5) if nasty else rng.randrange(2, 12)
            lines += [f"    LDLC {n}", f"{lbl}:", f"    ADDT {rng.randrange(1, 50)}"]
            if owned and rng.random() < 0.7:
                lines.append(f"    EMITX 0x{1 << rng.choice(owned):02x}, LSB, 0x{1 << rng.choice(owned):02x}")
            lines.append(f"    DJNZ {lbl}")
            i += 3
        elif r < 0.955:
            lines.append(f"    IRQ {rng.randrange(256)}")
        elif r < 0.97:
            lines.append("    NOP")
        elif r < 0.985:
            # Raw word, uniform over all 2^32: mostly unknown opcodes or reserved bits set
            # (ILLEGAL). Each opcode comes up in about one raw word in 256, so the reserved
            # bits of every opcode are checked in test/rtl_unit (test_reserved_bits_*).
            lines.append(f"    .word 0x{rng.randrange(1 << 32):08x}")
        else:
            lines.append("    HALT")
        i += 1
    for lbl in pending_forward:
        lines.append(f"{lbl}:")
    lines.append("    HALT")
    for name in subs:
        lines += _subroutine(mb, name, owned, nasty)
    return lines


def gen_program(seed: int) -> str:
    """Even seeds: "nasty" (deliberate faults, raw words); odd seeds: "nice" (long runs)."""
    rng = random.Random(seed)
    nasty = seed % 2 == 0
    n_ctx = rng.choice([1, 1, 2, 3, 4])
    ctxs = rng.sample(range(4), n_ctx)
    pins = list(range(8))
    rng.shuffle(pins)
    owned: dict[int, list[int]] = {k: [] for k in ctxs}
    out = [f"; generated by progen seed {seed}"]
    own_lines: list[tuple[int, str]] = []
    for p in pins[: rng.randrange(1, 9)]:
        k = rng.choice(ctxs)
        owned[k].append(p)
        own_lines.append((k, f".own {p}, {k}"))
        if rng.random() < 0.3:
            own_lines.append((-1, f".od {p}"))
    # v1.2: contexts in bank B own split pins B0..B4 instead (their logical pins 0..4)
    rngb = random.Random(seed * 7919 + 0xB)
    in_b = [k for k in ctxs if rngb.random() < 0.3]
    for k in in_b:
        owned[k] = []
        out.append(f".bank {k}")
    out += [line for k, line in own_lines if k not in in_b]
    if in_b:
        for j in rngb.sample(range(5), rngb.randrange(1, 6)):
            k = rngb.choice(in_b)
            owned[k].append(j)
            out.append(f".own B{j}, {k}")
    capt_bank = 0.5 if in_b else 0.0
    budget = 240
    # v1.4: a third of the seeds use the line unit, from a generator of their own, so
    # every other seed keeps its earlier program (drawn here, before the tape: its own stream)
    rngl = random.Random(seed * 104729 + 0x1E)
    use_lu = rngl.random() < 0.35
    # v1.1: host-loaded tape contents, so loads see varied data. With the line unit, its
    # configuration blocks hold words LU_CFG..255, so a block at 240 keeps only the words
    # below LU_CFG. (Until 3.4.1 it kept all 16, the assembler refused the program ("tape word
    # 244 written twice") and the co-simulation skipped the seed: 34 of seeds 1-1000. Every
    # word is still drawn, so every other seed keeps its program.)
    for a in rng.sample(range(0, 256, 16), rng.randrange(0, 4)):
        words = [rng.randrange(1 << 32) for _ in range(16)]
        if use_lu and a + 16 > LU_CFG:
            words = words[:LU_CFG - a]
        out.append(f".tape {a}, " + ", ".join(f"0x{w:08x}" for w in words))
    for k in ctxs:
        out.append(f".entry {k}, ctx{k}_start")
    if use_lu:
        out += lu_blocks(rngl, owned, ctxs[0])
    # v1.6: a third of the seeds call subroutines and use the mailboxes (a fourth generator)
    rngm = random.Random(seed * 15485863 + 0x16)
    use_mb = rngm.random() < MBX_SHARE
    # v3: a third of the seeds program the bus timing monitor (a fifth generator)
    rngo = random.Random(seed * 32452843 + 0x3E)
    use_mo = rngo.random() < 0.35
    body: list[str] = []
    for k in ctxs:
        length = rng.randrange(8, max(9, budget // (n_ctx * 2)))
        body += gen_context(rng, k, owned[k], length, nasty, capt_bank,
                            rngl if use_lu else None, 0.25 if k == ctxs[0] else 0.02,
                            rngm if use_mb else None, 0.08,
                            rngo if use_mo else None, 0.06)
    # Not trimmed: a program longer than the 256-word store (2 of seeds 1-1000) is refused by
    # the assembler, and the co-simulation skips it, within a floor (test_cosim.random_image).
    return "\n".join(out + body) + "\n"


MBX_SHARE = 0.35


def make_host(seed: int):
    """v1.6: for a seed whose program uses the mailboxes, a factory for its host (twins
    for the ISS and the RTL): words pushed into the RX mailboxes at random ticks, at most
    one per context per tick, and every TX mailbox drained every `poll` ticks. None for
    the other seeds."""
    if not random.Random(seed * 15485863 + 0x16).random() < MBX_SHARE:
        return None
    from escmodels import HostScript
    rng = random.Random(seed * 31 + 0x40)
    n = rng.choice([0, 2, 8, 30, 120])
    when = {(rng.randrange(1, 4000), rng.randrange(4)) for _ in range(n)}
    pushes = sorted((t, k, rng.randrange(1 << 32)) for t, k in when)
    drain, poll = [k for k in range(4) if rng.random() < 0.8], rng.choice([1, 3, 17, 100, 600])
    return lambda: HostScript(list(pushes), drain=drain, poll=poll)


def gen_lu_program(seed: int, bank_b: bool = False) -> str:
    """v1.4: a firmware-shaped line unit program. The owner configures the unit (block 0
    valid on its pins), then loops over receptions, packets sent at a fresh deadline or
    right after the last job's end tick, CRC jobs, GETL with and without a timeout, OFF
    and reconfiguration, and LDT/STT bursts that meet the unit's tape cycles. Another
    context keeps emitting on its own pins and using the tape. Board: lu_board.
    bank_b (v1.7): the owner uses pin bank B (its line on B0..B4: lu_board_b), the other
    context bank A; the default programs are unchanged."""
    rng = random.Random(seed * 7 + 0x14 + (0x5B00 if bank_b else 0))
    owner, other = rng.sample(range(4), 2)
    mine = rng.sample(range(5 if bank_b else 8), 3)
    theirs = [p for p in range(8) if p not in mine][:3]
    owned = {owner: mine, other: theirs}
    out = [f"; generated by progen gen_lu_program seed {seed}" + (" bank B" if bank_b else "")]
    out += [f".bank {owner}"] if bank_b else []
    out += [f".own {p}, {owner}" for p in mine] + [f".own {p}, {other}" for p in theirs]
    out += lu_blocks(rng, owned, owner)
    out += [".tape 0x80, " + ", ".join(f"0x{rng.randrange(1 << 32):08x}" for _ in range(16))]
    out += [f".entry {owner}, own", f".entry {other}, oth"]
    body = ["own:", f"    MOVI r3, {LU_CFG}", "    MOVHI r3, 0x3000", "    LINE r3",
            "    ADDT 40", "    GETL r0", "loop:"]
    n = 0
    for _ in range(rng.randrange(6, 14)):
        n += 1
        r = rng.random()
        if r < 0.3:                                   # receive, wait with a timeout
            lim = rng.choice([1, 2, 4, 8, 0])
            body += [f"    MOVI r1, {lim << 8 | 0xC0}", "    MOVHI r1, 0x1000", "    LINE r1",
                     f"    ADDT {rng.choice([200, 800, 3000])}", "    GETL r0"]
            if rng.random() < 0.6:                    # v3: the whole bit count and CRC
                body += [f"    GETM r2, {rng.choice([3, 4, 3])}"]
        elif r < 0.55:                                # a packet, from the end tick or fresh
            nb = rng.choice([0, 8, 16, 33, 64])
            v = rng.randrange(256) << 16 | rng.randrange(2) << 15 | nb << 8 | 0x80
            if rng.random() < 0.5:
                body += [f"    ADDT {rng.choice([1, 4, 40, 72])}"]
            else:
                body += ["    RDTIME r2", f"    ADDI r2, {rng.choice([1, 2, 12, 30])}", "    SETT r2"]
            body += [f"    MOVI r1, {v & 0xFFFF}", f"    MOVHI r1, {v >> 16}", "    SEND r1",
                     f"    ADDT {rng.choice([100, 2000])}", "    GETL r0"]
        elif r < 0.68:                                # CRC job over tape words
            nb = rng.choice([5, 16, 33, 64, 255])
            body += [f"    MOVI r1, {nb << 8 | 0x80}", f"    MOVHI r1, {0x2000 | rng.randrange(2)}",
                     "    LINE r1", "    ADDT 400", "    GETL r0"]
            if rng.random() < 0.6:
                body += [f"    GETM r2, {rng.choice([4, 3, 4])}"]
        elif r < 0.85:                                # tape traffic against the unit's cycles
            body += [f"    {rng.choice(['LDT', 'STT'])} r{rng.randrange(4)}, r3, {rng.randrange(8)}"
                     for _ in range(rng.randrange(1, 5))]
        elif r < 0.93:                                # another configuration
            body += [f"    MOVI r1, {LU_CFG + 3 * rng.randrange(4)}", "    MOVHI r1, 0x3000",
                     "    LINE r1", "    ADDT 40", "    GETL r0"]
        else:                                         # OFF, and back
            body += ["    MOVI r1, 0", "    LINE r1", "    LINE r3"]
    body += ["    JMP loop"]
    body += ["oth:", "    ADDT 30", "oloop:"]
    for _ in range(rng.randrange(2, 6)):
        m = 0
        for p in range(len(theirs)):
            if rng.random() < 0.6:
                m |= 1 << p
        m = m or 1
        lm = sum(1 << theirs[i] for i in range(len(theirs)) if (m >> i) & 1)
        body += [f"    ADDT {rng.choice([3, 17, 60])}", f"    EMIT 0x{lm:02x}, 0x{rng.randrange(256) & lm:02x}, 0x{lm:02x}"]
        if rng.random() < 0.4:
            body += [f"    LDT r1, r0, {rng.randrange(0x80, 0x90)}"]
        if rng.random() < 0.5:                        # v3: not the owner, so GETM 3 / 4 read 0
            body += [f"    GETM r2, {rng.choice([3, 4])}"]
    body += ["    WAITT", "    JMP oloop"]
    return "\n".join(out + body) + "\n"


def lu_board_b(seed: int):
    """v1.7: lu_board's world on bank B (B0..B4, released high), for gen_lu_program(bank_b)."""
    rng = random.Random(seed ^ 0xB11E)
    bursts = []
    t = rng.randrange(50, 400)
    while t < 200000:
        bursts.append((t, t + rng.choice([3, 20, 120, 600]), rng.randrange(32), rng.choice([2, 5, 9, 16])))
        t += rng.choice([300, 1500, 5000])

    def board_b(t: int, ob: int) -> int:
        if t < 0:
            return 0x1F
        ext = 0x1F
        for s, e, mask, per in bursts:
            if s <= t < e:
                if ((t - s) // per) & 1:
                    ext &= ~mask
                break
            if s > t:
                break
        return ob & ext & 0x1F

    return board_b


def lu_board(seed: int):
    """The line unit's world: an idle-high bus that loops the chip's drive back (so a
    receive can see the unit's own packets), with seeded noise bursts and SE0-like drops
    on every pin, and occasional long quiet stretches."""
    rng = random.Random(seed ^ 0x11E)
    bursts = []
    t = rng.randrange(50, 400)
    while t < 200000:
        bursts.append((t, t + rng.choice([3, 20, 120, 600]), rng.randrange(256), rng.choice([2, 5, 9, 16])))
        t += rng.choice([300, 1500, 5000])

    def board(t: int, uio_out: int, uio_oe: int) -> int:
        if t < 0:
            return 0
        ext = 0xFF
        for s, e, mask, per in bursts:
            if s <= t < e:
                if ((t - s) // per) & 1:
                    ext &= ~mask
                break
            if s > t:
                break
        return ((uio_oe & uio_out) | (~uio_oe & ext)) & 0xFF

    return board


def make_board(seed: int):
    """Deterministic external world: per pin, a pull-up, optionally an external
    driver that pulls low in a seeded pattern. uio_in = chip drive where oe=1."""
    rng = random.Random(seed ^ 0x5EED)
    period = [rng.choice([3, 7, 13, 50, 211]) for _ in range(8)]
    phase = [rng.randrange(256) for _ in range(8)]
    active = [rng.random() < 0.5 for _ in range(8)]

    def board(t: int, uio_out: int, uio_oe: int) -> int:
        if t < 0:
            return 0
        ext = 0
        for i in range(8):
            level = 1
            if active[i] and ((t + phase[i]) // period[i]) % 3 == 0:
                level = 0
            ext |= level << i
        return ((uio_oe & uio_out) | (~uio_oe & ext)) & 0xFF

    return board


def make_board_b(seed: int):
    """Bank B world: each ui_in[3+i] is either wired back from uo_out[3+i] or driven
    externally in a seeded pattern."""
    rng = random.Random(seed ^ 0xB0B)
    wired = rng.randrange(32)
    period = [rng.choice([2, 5, 11, 37, 101]) for _ in range(5)]
    phase = [rng.randrange(128) for _ in range(5)]

    def board_b(t: int, ob: int) -> int:
        if t < 0:
            return 0
        ext = sum((((t + phase[i]) // period[i]) & 1) << i for i in range(5))
        return ((ob & wired) | (ext & ~wired)) & 0x1F

    return board_b


def loopback_board(t: int, uio_out: int, uio_oe: int) -> int:
    if t < 0:
        return 0
    return ((uio_oe & uio_out) | (~uio_oe & 0xFF)) & 0xFF


# --------------------------------------------------------------------------- v3.4 corners
# Corner-biased programs (corner coverage, 3.4; the corners are 11-SEMANTICS's, section by section): a seed
# range of its own (CORNER_SEED0 on), so every seed below it keeps its program. Each seed is
# one of three kinds:
#   rx    the line unit receiving fast: the cell decoder with S <= 1 (two cells, P_int 2 or
#         3, with or without both-edge decoding) or an external clock 2 to 4 ticks a bit,
#         packets whose end (a stuffing violation, an SE0, silence, the limit) falls 0 to 2
#         bits after a completed 32-bit word, at every phase of the owner's write slot; and
#         now and then one long receive of 8,176 bits or more. Every received word is read
#         back with LDT, so a word the RTL loses shows in the commit records at once.
#   tx    the line unit sending: streams of 8,176 bits or more that wrap the tape, a stuff
#         bit after the last packet bit, a 32-bit CRC, OFF while a SEND is pending, CRC jobs
#         whose words wrap.
#   core  machine corners: FIFO full against a mask fault, leads of 2^30 and more, the
#         half-range horizon, tmr wrapping, the monitor
#         saturating and cleared at a violation, an instruction waiting at the last address,
#         capture regions of one word with the port busy, mailbox pops on empty.
# and a third of the seeds of every kind get host events (HostEvents): a run stop, irq_clear,
# TAPE_ACK and TX pops, placed from a dry run of the ISS on the cycles where they meet
# something (an entry due, the line unit busy, records staged, an IRQ or CAPT committing).

CORNER_SEED0 = 1_000_000
CORNER_KINDS = ("rx", "rx", "rx", "tx", "core", "core")


class HostEvents:
    """Host strobes beside the program, the same for both models: `stop_at` (STOP during
    that cycle: the run stops at its edge), `irq` {t: mask} (irq_clear), `acks` {t: rptr}
    (TAPE_ACK), `pops` {t: [ctx]} (a TX pop strobe whether or not the mailbox holds a word;
    the chip ignores one on an empty mailbox). `popped` collects (t, ctx, word)."""

    def __init__(self, stop_at=None, irq=None, acks=None, pops=None, cstop=None, cstart=None, swaps=None):
        self.stop_at = stop_at
        self.irq = dict(irq or {})
        self.acks = dict(acks or {})
        self.pops = {t: list(k) for t, k in (pops or {}).items()}
        self.cstop, self.cstart = dict(cstop or {}), dict(cstart or {})
        self.swaps = dict(swaps or {})         # {t: (pair, n, cancel)} (CTX_SWAP, 4.0)
        self.popped: list[tuple[int, int, int]] = []
        self.ports: list[tuple] = []           # what the host ports show in each cycle

    def iss_cycle(self, m, t: int) -> None:
        """Called from the ISS's board during cycle t (before its edge)."""
        # docs/11 7.5, 9.1 Host ports: a pair with an understudy shows its driver's as context k's; for u
        # the ports read full, empty and not pending
        row = []
        for k in range(4):
            und = m.under[k >> 1]
            x = m.ctx[(k & 2) + m.driver[k >> 1]] if und else m.ctx[k]
            off = und and k & 1
            row.append((off or len(x.rx) >= 2, off or not x.tx, not off and bool(x.irq_pending),
                        x.tx[0] if x.tx and not off else None))
        self.ports.append((t, row))
        if t in self.irq:
            m.host_irq_clear(self.irq[t])
        if t in self.acks:
            m.host_tape_ack(self.acks[t])
        if t in self.cstop:
            m.host_ctx_stop(self.cstop[t])
        if t in self.cstart:
            m.host_ctx_start(self.cstart[t])
        if t in self.swaps:
            m.host_ctx_swap(*self.swaps[t])
        for k in self.pops.get(t, ()):
            w = m.host_tx_pop(k)
            if w is None:
                from esciss import cover
                cover.hit("HS11_host_pop_tx_empty")
            else:
                self.popped.append((t, k, w))
        if t == self.stop_at:
            m.stop()

    def rtl_cycle(self, dut, t: int, n: int) -> None:
        """The same strobes on the RTL's host ports during cycle t (mid-cycle)."""
        live = t < n
        if live:
            f, e, q, d = (int(s.value) for s in (dut.mbx_rx_full, dut.mbx_tx_empty, dut.irq_pending, dut.mbx_tx_data))
            self.ports.append((t, [(bool(f >> k & 1), bool(e >> k & 1), bool(q >> k & 1),
                                    None if e >> k & 1 else d >> 32 * k & 0xFFFFFFFF) for k in range(4)]))
        dut.stop.value = int(live and t == self.stop_at)
        dut.irq_clear.value = self.irq.get(t, 0) if live else 0
        ack = self.acks.get(t) if live else None
        dut.tape_ack.value = int(ack is not None)
        dut.tape_ack_v.value = ack or 0
        dut.ctx_stop.value = self.cstop.get(t, 0) if live else 0
        dut.ctx_start.value = self.cstart.get(t, 0) if live else 0
        p, n_, cancel = self.swaps.get(t, (0, 0, False)) if live else (0, 0, False)
        dut.ctx_swap.value = int(live and t in self.swaps) << p
        dut.swap_v.value = cancel << 4 | n_
        pm = 0
        if live and t in self.pops:
            empty, data = int(dut.mbx_tx_empty.value), int(dut.mbx_tx_data.value)
            for k in self.pops[t]:
                pm |= 1 << k
                if not (empty >> k) & 1:
                    self.popped.append((t, k, (data >> (32 * k)) & 0xFFFFFFFF))
        dut.mbx_tx_pop.value = pm


def _lu_words(**f) -> list[int]:
    """W0..W4 of an ext configuration from named fields (§6.6)."""
    g = f.get
    w0 = (g("d", 0) | g("n", 0) << 3 | g("r", 0) << 6 | g("diff", 0) << 9 | g("nrzi", 0) << 10
          | g("lsb", 1) << 11 | g("N", 0) << 12 | g("any", 0) << 15 | g("eop", 0) << 16
          | g("idle_drive", 0) << 18 | g("sync_skip", 0) << 19 | g("tx_pins", 0) << 20
          | g("prefix", 0) << 24)
    w1 = g("P", 2) | g("frac", 0) << 12 | g("S", 1) << 20
    w2 = (g("poly", 0) | g("init_ones", 0) << 16 | g("inv", 0) << 17 | g("hdr", 0) << 18
          | g("fall", 0) << 19 | g("abort", 0) << 20 | g("idle_min", 0) << 21 | 1 << 25)
    w3 = ((g("cells", 1) - 1) | g("p0", 0b01) << 3 | g("p1", 0b10) << 11 | g("clk", 0) << 19
          | g("pc", 0) << 20 | g("cidle", 0) << 28)
    w4 = (g("poly_hi", 0) | g("prep", 0) << 16 | g("eopl", 0) << 19 | g("ilow", 0) << 20
          | g("rxs", 0) << 21 | g("rxpol", 0) << 23 | g("both", 0) << 24 | g("long", 0) << 25)
    return [w0, w1, w2, w3, w4]


class LineWorld:
    """The rx corners' board: the owner's line pins follow a waveform in half ticks, W[2t]
    at the falling edge inside cycle t (the half-tick sample, §5) and W[2t+1] during cycle
    t; every other bank A pin reads back the chip's drive, or floats high."""

    def __init__(self, mask: int, idle: int):
        self.mask, self.idle = mask, idle
        self.W: list[int] = []

    def add(self, v: int, halves: int = 1) -> None:
        self.W += [v & self.mask] * halves

    def ticks(self, v: int, n: int) -> None:
        self.add(v, 2 * n)

    def board(self, t: int, uio_out: int, uio_oe: int) -> int:
        if t < 0:
            return 0
        lv = self.W[2 * t + 1] if 2 * t + 1 < len(self.W) else self.idle
        return ((((uio_oe & uio_out) | (~uio_oe & 0xFF)) & ~self.mask) | lv) & 0xFF

    def half(self, t: int, before: int, cur: int) -> int:
        if t < 0:
            return 0
        lv = self.W[2 * t] if 2 * t < len(self.W) else self.idle
        return ((before & ~self.mask) | lv) & 0x1FFF


def _stuffed(rng, K: int, cfg, first=None, tail=False):
    """K stored bits with stuffing as the receiver expects it (esciss.line.Stuffer): the line
    bits, whether a stuff bit is due after the last one, and that stuff bit. `first` forces
    stored bit 0; `tail` makes the last N stored bits a run that makes a stuff bit due."""
    from esciss.line import Stuffer
    data = [rng.getrandbits(1) for _ in range(K)]
    if first is not None and K:
        data[0] = first
    N = cfg.N
    if tail and N and K > N + 1:
        c = rng.getrandbits(1) if cfg.any else 1
        data[K - N - 1] = c ^ 1
        data[K - N:] = [c] * N
    st, line = Stuffer(), []
    for b in data:
        if st.due(cfg):
            sb = st.stuff_bit(cfg)
            line.append(sb)
            st.push(sb, cfg)
        line.append(b)
        st.push(b, cfg)
    return line, st.due(cfg), st.stuff_bit(cfg)


_RX_K = [32, 32, 32, 32, 64, 64, 64, 96, 96, 128, 33, 34, 65, 31, 30, 63, 40, 7, 0]


def _rx_world(rng, cfg, prof: str, pins: dict, ticks: int, long_k: int = 0) -> LineWorld:
    """Bursts on the line until `ticks`, each ending 0 to 2 stored bits after a word or
    elsewhere, at random gaps (so at every phase of the owner's slot)."""
    from esciss.line import Stuffer
    r, d, n = pins["r"], pins["d"], pins["n"]
    if prof in ("r2v", "r2s"):                   # the external clock on n
        dp = d if cfg.diff else r
        act = cfg.rxpol ^ 1
        rest = act ^ 1
        w = LineWorld((1 << dp) | (1 << n), (1 << dp) | (rest << n))

        def lv(L, ck):
            return (L << dp) | (ck << n)
    else:                                        # the cell decoder on d (diff) or r
        dp = d if cfg.diff else r
        idle = (1 << dp) if not cfg.diff else (1 << dp)        # diff: d = 1, n = 0
        w = LineWorld((1 << dp) | ((1 << n) if cfg.diff else 0), idle)

        def lv(L, se0=False):
            if cfg.diff:
                return 0 if se0 else (L << dp) | ((L ^ 1) << n)
            return L << dp
    w.ticks(w.idle, 150 if long_k else rng.randrange(30, 120))
    first_long = bool(long_k)
    gap0 = 120                                   # (the program re-arms within it)
    while len(w.W) < 2 * ticks:
        K = long_k if first_long else rng.choice(_RX_K)
        first_long = False
        fast = K > 1000                          # a long burst: the fastest strobes
        delta = rng.choice([0, 0, 0, 0, 1, 2])       # stored bits after the word
        K += delta if K % 32 == 0 else 0
        se0_len = rng.choice([1, 1, 1, 2, 3, 260]) if cfg.diff else 0
        if prof == "r2v":                        # stuffing violation or silence
            h = 1 if fast else rng.choice([1, 1, 1, 2])
            end = "viol" if (cfg.N and rng.random() < 0.8) else "sil"
            bits, due, sb = _stuffed(rng, K, cfg, tail=end == "viol")
            if end == "viol" and due:
                bits.append(sb ^ 1)
            ref = 1
            for b in bits:
                L = (ref if b else ref ^ 1) if cfg.nrzi else b
                ref = L
                w.ticks(lv(L, rest), h)
                w.ticks(lv(L, act), h)
            w.ticks(lv(1, rest), rng.randrange(gap0, gap0 + 200))
        elif prof == "r2s":                      # diff, falling strobes, all ones, SE0
            h = 1 if fast else rng.choice([1, 1, 2])
            for _ in range(K):
                w.ticks(lv(1, rest), h)
                w.ticks(lv(1, act), h)
            w.ticks(lv(0, rest), h)              # d low, n high: not yet SE0
            w.ticks(0, se0_len)                  # n falls: the strobe samples SE0
            w.ticks(lv(1, act), 1)               # d high: SE0 ends
            w.ticks(lv(1, rest), rng.randrange(gap0, gap0 + 200))
        elif prof == "r1d":                      # cell decoder, diff, every edge a strobe
            st, stored, cur = Stuffer(), 0, 0
            w.ticks(lv(0), rng.choice([1, 2]))   # the start: d falls

            def edge():
                nonlocal cur, stored
                cur ^= 1
                b = cur ^ cfg.rxpol
                due = st.due(cfg)                # alternating bits: a due bit is the stuff bit
                st.push(b, cfg)
                stored += not due
                w.ticks(lv(cur), rng.choice([1, 1, 1, 2]))
            while stored < K:
                edge()
            if cur == 0:                         # the edge into SE0 must be a fall of d
                edge()
            w.ticks(lv(0, se0=True), se0_len)    # the edge into SE0 is a strobe
            w.ticks(lv(1), rng.randrange(gap0, gap0 + 200))
        else:                                    # r1b: both-edge decoding, no diff
            end = "viol" if (cfg.N and rng.random() < 0.6) else "sil"
            bits, due, sb = _stuffed(rng, K, cfg, first=1 ^ cfg.rxpol, tail=end == "viol")
            if end == "viol" and due:
                bits.append(sb ^ 1)
            seq = [b ^ cfg.rxpol for b in bits]  # the level after each accepted edge
            ell = 0
            w.ticks(lv(0), 1)                    # the start: the line falls
            for i, v in enumerate(seq):
                nxt = seq[i + 1] if i + 1 < len(seq) else None
                if nxt == v:                     # a half-tick pulse: decodes v, line stays
                    w.add(lv(v))
                    w.add(lv(ell))
                else:                            # an edge into v
                    w.add(lv(ell))
                    w.add(lv(v))
                    ell = v
                if rng.random() < 0.15:
                    w.ticks(lv(ell), 1)          # (a tick with no edge)
            w.ticks(lv(ell), 8)                  # silence (or after the violation)
            w.ticks(lv(1), rng.randrange(gap0, gap0 + 200))
    return w


def _gen_rx(rng, seed: int):
    """An rx corner program and its LineWorld (see the section comment)."""
    from esciss.line import Cfg
    prof = rng.choice(["r1b", "r1b", "r1d", "r1d", "r2v", "r2v", "r2s"])
    owner = rng.randrange(4)
    pins = rng.sample(range(8), 3)
    pin = {"r": pins[0], "d": pins[0], "n": pins[1]}
    longrx = rng.random() < 0.15
    f = dict(lsb=rng.randrange(2), rxpol=rng.randrange(2), idle_min=rng.choice([0, 0, 1, 2]),
             poly=rng.choice([0, 0x8005, 0x1DB7]), poly_hi=rng.choice([0, 0x04C1]),
             init_ones=rng.randrange(2), long=int(longrx))
    if prof in ("r1b", "r1d"):
        f.update(rxs=1, cells=2, P=rng.choice([2, 2, 2, 3]), S=rng.choice([0, 1, 1]),
                 sync_skip=int(prof == "r1d" and rng.random() < 0.2),
                 both=int(prof == "r1b"), diff=int(prof == "r1d"), r=pin["r"], d=pin["d"],
                 n=pin["n"], N=rng.choice([0, 1, 2, 3, 5]) if prof == "r1b" else rng.choice([0, 1, 2]))
        f["any"] = rng.randrange(2) if (prof == "r1b" and f["N"] > 1) else 0
    else:
        P = rng.choice([8, 9, 12])
        f.update(rxs=2, cells=1, P=P, S=rng.randrange(4, P), r=pin["r"], d=pin["d"], n=pin["n"],
                 diff=int(prof == "r2s"), nrzi=rng.randrange(2) if prof == "r2v" else 0,
                 N=rng.choice([1, 2, 3, 5, 6]) if prof == "r2v" else 0)
        f["any"] = rng.randrange(2) if prof == "r2v" else 0
        if prof == "r2s":
            f["rxpol"] = 1                       # falling strobes: SE0 is sampled at one
            f["N"] = rng.choice([0, 0, 3])       # all ones: N > 0 is a violation (STUFF)
            f["sync_skip"] = int(rng.random() < 0.3)
    words = _lu_words(**f)
    cfg = Cfg(*words)
    assert cfg.valid(), (prof, f)
    ticks = 6000
    long_k = 0
    if longrx:
        long_k = rng.choice([8176, 8180, 8191, 8192, 8200])
        ticks = 22000 if prof in ("r2v", "r2s") else 12000
    world = _rx_world(rng, cfg, prof, pin, ticks, long_k)
    out = [f"; generated by progen gen_corner_program seed {seed}: rx {prof}"]
    pair = rng.random() < 0.3
    other = rng.choice([k for k in range(4) if k not in (owner, owner ^ 2)] if pair else
                       [k for k in range(4) if k != owner])
    if pair:
        out.append(f".pair {owner}")
    free = [p for p in range(8) if p not in pins[:2]]
    oth_pins = rng.sample(free, 2)
    out += [f".own {p}, {other}" for p in oth_pins]
    out.append(f".tape {LU_CFG}, " + ", ".join(f"0x{x:08x}" for x in words))
    for a in range(0x10, 0x90, 16):              # the receive buffers, preset
        out.append(f".tape {a}, " + ", ".join(f"0x{rng.randrange(1 << 32):08x}" for _ in range(16)))
    out += [f".entry {owner}, own", f".entry {other}, oth"]
    body = ["own:", f"    MOVI r3, {LU_CFG}", "    MOVHI r3, 0x3000", "    LINE r3", "    ADDT 40",
            "    GETL r0", "loop:"]
    iters = 1 if longrx else rng.randrange(4, 7)
    abort = rng.random() < 0.35                  # OFF or a fault mid-receive
    for i in range(iters):
        if longrx:
            buf, lim = rng.choice([0x80, 0x10, 0xF0]), 0
        else:
            buf, lim = 0x10 + 16 * i, rng.choice([0, 0, 0, 4, 8, 12, 2, 16])
        tmo = (rng.choice([rng.randrange(60, 400), rng.randrange(120, 300), 1500]) if abort
               else rng.choice([1500, 1500, 3000]))
        if longrx:
            tmo = 2 * ticks
        lbl = f"ok{i}"
        body += [f"    MOVI r1, {lim << 8 | buf}", "    MOVHI r1, 0x1000", "    LINE r1"]
        if abort and rng.random() < 0.5:
            # poll the bit count (GETM 3) and stop the receive just after it passes a
            # threshold near a word boundary: OFF (or a fault) meets the word's write slot
            thr = rng.randrange(4, 30) + 32 * rng.randrange(2)
            body += ["    MOVI r2, 0", "    LDLC 100", f"pa{i}:", "    GETM r0, 3", "    CMPI r0, 8",
                     f"    JC pb{i}", f"    DJNZ pa{i}",      # (the count restarts when it starts)
                     f"pb{i}:", "    LDLC 80", f"pl{i}:", "    GETM r0, 3", f"    CMPI r0, {thr}",
                     f"    JNC go{i}", f"    DJNZ pl{i}", f"go{i}:"]
            body += ["    .word 0xFF000000"] if rng.random() < 0.3 else ["    LINE r2"]
            body += ["    ADDT 1", "    GETL r0"]
        else:
            body += ["    RDTIME r2", f"    MOVI r0, {tmo & 0xFFFF}", f"    MOVHI r0, {tmo >> 16}",
                     "    ADD r2, r0", "    SETT r2", "    GETL r0", f"    JZ {lbl}"]
            if abort and rng.random() < 0.2:
                body += ["    .word 0xFF000000"]   # the owner faults mid-receive (§8)
            body += ["    MOVI r2, 0", "    LINE r2"]
        body += [f"{lbl}:"]
        nw = 3 if longrx else rng.choice([4, 5, 6])
        offs = list(range(nw)) + ([254, 255] if longrx else [])
        body += [f"    LDT r2, r1, {j}" for j in offs] + ["    GETM r2, 3"]
    body += ["    JMP loop" if not longrx else "    HALT"]
    body += ["oth:"]
    for _ in range(rng.randrange(3, 8)):         # tape traffic and stray SENDs
        x = rng.random()
        m = sum(1 << p for p in oth_pins)
        if x < 0.4:
            body += [f"    {rng.choice(['LDT', 'STT'])} r1, r0, {rng.randrange(0x90, 0xF0)}"]
        elif x < 0.7:
            body += [f"    ADDT {rng.choice([3, 17, 60])}", f"    EMIT 0x{m:02x}, 0x{rng.randrange(256) & m:02x}, 0x{m:02x}"]
        elif x < 0.8:
            body += ["    SEND r0"]              # not the owner: ADMIT/OWNER, engaged or not
        else:
            body += [f"    ADDT {rng.choice([40, 200])}", "    WAITT"]
    body += ["    ADDT 5", "    WAITT", "    JMP oth"]
    return "\n".join(out + body) + "\n", world.board, world.half, ticks


def _gen_tx(rng, seed: int):
    """A tx corner program (see the section comment); the board reads the drive back."""
    owner = rng.randrange(4)
    d, n = rng.sample(range(8), 2)
    diff = rng.randrange(2)
    longtx = rng.random() < 0.3
    N = rng.choice([0, 6]) if longtx else rng.choice([0, 3, 4, 6])
    f = dict(d=d, n=n, r=d, diff=diff, tx_pins=1, nrzi=rng.randrange(2), lsb=rng.randrange(2), N=N,
             any=rng.randrange(2) if N else 0, eop=rng.choice([0, 1, 2]) if diff else 0,
             idle_drive=rng.randrange(2), prefix=rng.choice([0, 0x55, 0x80]), prep=rng.randrange(3),
             P=2, S=1, cells=2, p0=0b01, p1=0b10, poly=0x1DB7, poly_hi=0x04C1,
             init_ones=rng.randrange(2), inv=rng.randrange(2), hdr=rng.randrange(2))
    words = _lu_words(**f)
    out = [f"; generated by progen gen_corner_program seed {seed}: tx",
           f".own {d}, {owner}"] + ([f".own {n}, {owner}"] if diff else [])
    out.append(f".tape {LU_CFG}, " + ", ".join(f"0x{x:08x}" for x in words))
    out.append(".tape 0x40, " + ", ".join(["0xffffffff"] * 4 + [f"0x{rng.randrange(1 << 32):08x}" for _ in range(12)]))
    out.append(f".entry {owner}, own")
    body = ["own:", f"    MOVI r3, {LU_CFG}", "    MOVHI r3, 0x3000", "    LINE r3", "    ADDT 40",
            "    GETL r0"]
    ticks = 6000

    def send(v, lead, tmo):
        return [f"    MOVI r1, {v & 0xFFFF}", f"    MOVHI r1, {v >> 16}", "    RDTIME r2",
                f"    ADDI r2, {lead + 16}", "    SETT r2", "    SEND r1", "    RDTIME r2",
                f"    MOVI r0, {tmo & 0xFFFF}",
                f"    MOVHI r0, {tmo >> 16}", "    ADD r2, r0", "    SETT r2", "    GETL r0"]
    if longtx:
        nb = rng.choice([8176, 8180, 8191])
        a = rng.randrange(256)
        v = a | (nb & 0x7F) << 8 | rng.randrange(2) << 15 | rng.randrange(256) << 16 | (nb >> 7) << 24
        body += send(v, rng.choice([2, 20]), 60000)
        ticks = int(4 * (nb + 40) * (1 + (1 / N if N else 0))) + 4000
    steps = ["stuff", "crc", "offpend", "crcjob", "wrap"]
    rng.shuffle(steps)
    for s in steps[:rng.randrange(2, 6)]:
        if s == "stuff":                         # data of ones: a stuff bit after the last bit
            nb = rng.choice([8, 16, 31, 32, 40])
            body += send(0x40 | nb << 8, rng.choice([3, 30]), 1500)
        elif s == "crc":                         # a 32-bit CRC appended
            body += send(0x44 | rng.choice([16, 33]) << 8 | 1 << 15, 10, 1500)
        elif s == "offpend":                     # OFF while the SEND waits for its deadline
            body += ["    RDTIME r2", "    ADDI r2, 200", "    SETT r2", "    MOVI r1, 0x1044",
                     "    SEND r1", "    MOVI r2, 0", "    LINE r2", "    ADDT 300", "    WAITT",
                     "    LINE r3", "    ADDT 40", "    GETL r0"]
        elif s == "crcjob":                      # a CRC job whose words wrap past 255
            body += [f"    MOVI r1, {rng.choice([100, 255]) << 8 | rng.randrange(0xF9, 0x100)}",
                     f"    MOVHI r1, {0x2000 | rng.randrange(2)}", "    LINE r1", "    ADDT 600",
                     "    GETL r0", "    GETM r2, 4"]
        else:                                    # a stream whose words wrap past 255
            body += send(rng.randrange(0xFD, 0x100) | rng.choice([70, 100]) << 8, 5, 3000)
    body += ["    HALT"]
    return "\n".join(out + body) + "\n", loopback_board, None, ticks


def core_board(seed: int):
    """The core corners' board: pins 0..3 read the chip's drive back (each context owns one),
    pins 4..7 are driven from outside: pin 4 toggles every tick, 5..7 slower."""
    rng = random.Random(seed ^ 0xC0DE)
    per = {4: 1, 5: rng.choice([2, 3]), 6: rng.choice([5, 9, 13]), 7: rng.choice([50, 211])}

    def board(t: int, uio_out: int, uio_oe: int) -> int:
        if t < 0:
            return 0
        ext = 0x0F
        for p, q in per.items():
            ext |= ((t // q) & 1) << p
        return ((uio_oe & uio_out) | (~uio_oe & ext)) & 0xFF
    return board


def _core_recipes(rng, k: int, longrun: bool) -> tuple[list[str], list[str]]:
    """(recipes, terminal recipe) for context k, which owns pin k."""
    m = 1 << k
    fresh = ["    RDTIME r2", f"    ADDI r2, {rng.choice([6, 12, 30])}", "    SETT r2"]

    def hi_tmr(hi, lo):
        return ["    RDTIME r2", f"    MOVI r1, {lo}", f"    MOVHI r1, {hi}", "    ADD r2, r1",
                "    SETT r2"]
    rec = {
        "half_reached": hi_tmr(0x8000, rng.randrange(1, 50)) + ["    WAITT", "    WAITP 0x10, 0x10"],
        "tmr_wrap": ["    MOVI r2, 0xFFF0", "    MOVHI r2, 0xFFFF", "    SETT r2",
                     f"    ADDT {rng.choice([0x10, 0x40, 0x1000])}", "    WAITT"],
        "mon": ["    MOVI r1, 0x0032", f"    MOVHI r1, {0x8000 | 4 << 9 | 1 << 7 | 4 << 3 | 2 << 1}",
                "    MOVI r2, 0", "    MON r1, r2"] + fresh + ["    ADDT 700", "    WAITT", "    GETM r0, 0"]
               + ["    MOVI r1, 0", "    MOVHI r1, 1", "    MOVI r2, 0", "    MOVHI r2, 0x8000",
                  "    MON r1, r2", "    NOP", "    MON r1, r2", "    GETM r0, 1"],
        "irq": [f"    IRQ {rng.randrange(256)}", "    NOP", f"    IRQ {rng.randrange(256)}"],
        "capt_stream": ["    MOVI r1, " + str((rng.randrange(1, 6) + 0xC0) << 8 | 0xC0),
                        f"    MOVHI r1, {0x8400 | 0xF0}", "    CAPT r1", "    ADDT 50", "    GETC r0"],
        "capt_one": ["    MOVI r1, 0xC1C0", f"    MOVHI r1, {0x8000 | rng.choice([0x10, 0xF0])}",
                     "    CAPT r1"] + ["    LDT r0, r3, 1"] * 4 + ["    GETC r0"],
        "ldt_storm": [f"    {rng.choice(['LDT', 'STT'])} r0, r3, {rng.randrange(0x90, 0xB0)}"
                      for _ in range(rng.randrange(4, 9))],
        "mbx": ["    PUSH r0", "    PUSH r1", "    PUSH r2", "    TXREADY"],
    }
    if longrun:                                   # a rule armed for 65,535 ticks and more
        rec["mon"] = (["    MOVI r1, 0", f"    MOVHI r1, {0x8000 | k << 9 | 1 << 7 | 15 << 3 | 1 << 1}",
                       "    MOVI r2, 0", "    MON r1, r2"] + fresh
                      + [f"    EMIT 0x{m:02x}, 0x00, 0x{m:02x}", "    ADDT 4", f"    EMIT 0x{m:02x}, 0x{m:02x}, 0x{m:02x}",
                         "    MOVI r1, 0", "    MOVHI r1, 1", "    ADDTR r1", "    ADDT 600", "    WAITT",
                         "    GETM r0, 1"])
    term = {
        "full_mask": fresh + ["    ADDT 300"] + ["    SAMPLE 4, LSB", "    ADDT 1"] * 4
                     + ["    EMIT 0x00, 0x00, 0x00"],
        "lead_far": fresh + ["    MOVI r2, 0", "    MOVHI r2, 0x4000", "    ADDTR r2", "    SAMPLE 5, LSB", "    WAITT"],
        "lead_max": hi_tmr(0x7FFF, 0xFFFF) + ["    SAMPLE 5, LSB", "    HALT"],
        "past_half": hi_tmr(0x8000, rng.randrange(0, 50)) + [f"    EMIT 0x{m:02x}, 0x00, 0x{m:02x}"],
        "illegal_wait": [f"    .word 0x{_illegal_wait(rng):08x}"],
    }
    names = list(rec)
    rng.shuffle(names)
    chosen = [rec[x] for x in names[:rng.randrange(2, 5)]]
    if longrun:
        chosen = [rec["mon"]]
    t = rng.choice(list(term) + [None, None])
    return chosen, term[t] if t else ["    HALT"]


def _illegal_wait(rng) -> int:
    """A wait-class opcode with one of its reserved bits set (§7: FAULT ILLEGAL, not WAIT)."""
    from esciss.decode import ISA, _RESERVED
    ops = [ISA.by_name[n].op for n in ("HALT", "WAITT", "WAITP", "GETI", "POP", "PUSH", "LINE",
                                       "GETL", "LDT", "STT", "EMIT", "EMITR", "EMITX",
                                       "SAMPLE", "SEND")]
    ops = [o for o in ops if _RESERVED[o]]
    op = rng.choice(ops)
    bits = [b for b in range(24) if _RESERVED[op] >> b & 1]
    return op << 24 | 1 << rng.choice(bits)


def _gen_core(rng, seed: int):
    """A core corner program (see the section comment)."""
    longrun = rng.random() < 0.06
    n_ctx = rng.choice([2, 3, 4, 4])
    ctxs = sorted(rng.sample(range(4), n_ctx))
    last = rng.choice(ctxs) if (rng.random() < 0.35 and n_ctx > 1 and not longrun) else None
    pair = [k for k in ctxs if (k ^ 2) not in ctxs and rng.random() < 0.4]
    rngf = random.Random(seed * 31 + 0xF1)
    for attempt in range(6):
        out = [f"; generated by progen gen_corner_program seed {seed}: core"]
        out += [f".pair {k}" for k in pair]
        out += [f".own {k}, {k}" for k in ctxs]
        out += [".tape 0x90, " + ", ".join(f"0x{rng.randrange(1 << 32):08x}" for _ in range(16))]
        out += [f".entry {k}, {'last%d' % k if k == last else 'c%d_go' % k}" for k in ctxs]
        body, nfill = [], 0
        for k in ctxs:
            if k == last:
                continue
            recs, term = _core_recipes(rng, k, longrun)
            body += [f"c{k}_go:", "    MOVI r3, 0x90"]
            for r in recs:
                body += r
                if rng.random() < 0.5 and not longrun:   # some ordinary traffic between
                    fill = gen_context(rngf, k, [k], rngf.randrange(2, 6), nasty=False)[2:-1]
                    nfill += 1
                    body += [ln.replace(f"c{k}_L", f"c{k}f{nfill}_L") for ln in fill]
            body += term
        if last is not None:
            tail = rng.choice([["    WAITT"], ["    WAITP 0x10, 0x10"], ["    SAMPLE 4, LSB", "    GETI r0"]])
            pad = 6 - len(tail) - 3
            body += [".org 250", f"last{last}:", "    RDTIME r2", "    ADDI r2, 40", "    SETT r2"]
            body += ["    NOP"] * pad + tail
        src = "\n".join(out + body) + "\n"
        try:
            from escasm import assemble
            assemble(src)
            break
        except Exception:
            ctxs = ctxs[:-1] if len(ctxs) > 1 else ctxs
            if last not in ctxs:
                last = None
    ticks = 70000 if longrun else 8000
    return src, core_board(seed), None, ticks


def gen_corner_program(seed: int):
    """Corner-biased program for a seed of CORNER_SEED0 on: (source, board, half, ticks)."""
    rng = random.Random(seed * 2246822519 + 0x34)
    kind = CORNER_KINDS[seed % len(CORNER_KINDS)]
    return {"rx": _gen_rx, "tx": _gen_tx, "core": _gen_core}[kind](rng, seed)


def _dry(image, board, half, ticks, ev=None, watch=None):
    """An ISS run with host events `ev`; watch(m, t) is called in every cycle before its edge."""
    from esciss import Machine

    def b(t, o, oe):
        if t >= 0 and ev is not None:
            ev.iss_cycle(m, t)
        return board(t, o, oe)
    m = Machine(image, board=b, half=half)
    for t in range(ticks):
        if not m.run_flag:
            break
        if watch is not None:
            watch(m, t)
        try:
            m.run(1, stop_when_idle=False)
        except AssertionError:                   # (the ISS's own checks: the real run reports it)
            break
    return m


def corner_case(seed: int) -> dict:
    """Everything a corner seed runs: the program (src, image), its board and half-tick
    sample, the run length and a factory of HostEvents (one per model). The host events are
    placed from dry runs of the ISS, which is deterministic: an irq_clear on cycles where an
    IRQ commits, a TAPE_ACK where a CAPT enables (and rptr values outside the region), TX
    pops on random cycles, and a run stop on a cycle with an entry due, the line unit busy,
    capture records staged, an LDT's register write pending or a monitor violation."""
    from escasm import assemble
    from esciss import cover
    src, board, half, ticks = gen_corner_program(seed)
    image = assemble(src)
    rng = random.Random(seed * 40503 + 0xE7)
    if rng.random() >= 0.35:
        return {"src": src, "image": image, "board": board, "half": half, "ticks": ticks,
                "events": lambda: HostEvents()}
    was, cover.ON = cover.ON, False             # (the dry runs count nothing)
    try:
        m = _dry(image, board, half, ticks)
        irq, acks, pops = {}, {}, {}
        for c in m.commits:
            name = _op_name(c["insn"])
            if name == "IRQ" and c["outcome"] == "C" and rng.random() < 0.7:
                irq[c["t"]] = 1 << c["ctx"]
            if name == "CAPT" and c["outcome"] == "C" and rng.random() < 0.8:
                acks[c["t"]] = rng.choice([0xC0, 0xC2, 0x10, 0xFF])
                acks[c["t"] + rng.randrange(1, 60)] = rng.choice([0x10, 0xFF, 0x00])
        n = len(m.pins)
        for _ in range(rng.randrange(0, 6)):
            irq[rng.randrange(1, max(2, n))] = rng.randrange(16)
        for _ in range(rng.randrange(0, 8)):
            acks[rng.randrange(1, max(2, n))] = rng.choice([0xC0, 0xC1, 0xC3, 0x00, 0xEE])
        for _ in range(rng.randrange(0, 30)):
            pops.setdefault(rng.randrange(1, max(2, n)), set()).add(rng.randrange(4))
        cands: dict[str, list[int]] = {}

        def watch(mm, t):
            if t < 8:
                return
            for x in mm.ctx:
                if x.fifo and x.fifo[0].deadline == t:
                    cands.setdefault("due", []).append(t)
                    break
            if mm.lu.mode != 0:
                cands.setdefault("lu", []).append(t)
            if mm.lu.access_scheduled(t):
                cands.setdefault("lu_acc", []).append(t)
            if mm.cap.stage:
                cands.setdefault("cap", []).append(t)
            if mm._ld_dg is not None:
                cands.setdefault("ld", []).append(t)
            e, l = cover._mon_viol(mm.mon, mm.s2 & 0x1FFF)
            if any(e) or any(l):
                cands.setdefault("mon", []).append(t)
            if any(x.state == 1 for x in mm.ctx):
                cands.setdefault("run", []).append(t)
        cstop, cstart = {}, {}
        if rng.random() < 0.3:                   # a context stopped, maybe restarted
            ts = rng.randrange(8, max(9, n))
            cstop[ts] = 1 << rng.randrange(4)
            if rng.random() < 0.7:
                cstart[ts + rng.randrange(2, 400)] = cstop[ts]
        ev = HostEvents(None, irq, acks, pops, cstop, cstart)
        _dry(image, board, half, ticks, ev, watch)
        stop_at = None
        if cands and rng.random() < 0.8:
            stop_at = rng.choice(cands[rng.choice(sorted(cands))])
    finally:
        cover.ON = was
    return {"src": src, "image": image, "board": board, "half": half, "ticks": ticks,
            "events": lambda: HostEvents(stop_at, irq, acks, {t: sorted(k) for t, k in pops.items()},
                                         cstop, cstart)}


def _op_name(insn: int):
    from esciss.decode import ISA
    o = ISA.by_op.get((insn >> 24) & 0xFF)
    return o.name if o is not None else None
