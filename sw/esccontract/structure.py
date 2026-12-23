"""Read an image's decoded words and check the conditions for one bounding schedule.

If an image passes, its instruction path and every deadline depend only on the command
word and on the slots in which its SCL waits complete. Then a later match at one wait
shifts everything after it by the same multiple of four ticks, and the run in which every
wait completes in its last served slot bounds every peer whose holds stay in the envelope.
The same argument, written out for the hand-written controller, is in
fpga/tangprimer25k/I2C-REFERENCE.md ("Transaction timing bounds").

The checks, over every path from the entry with the ISA's single link register:

  waits     every WAITP is `EMIT` (release SCL) / `WAITT` / `ADDT TO` / `WAITP SCL` /
            `JNZ recovery`, entered only in that order, all with the same TO and the same
            recovery block, which raises the IRQ and releases both lines
  anchors   after a WAITP match or a POP, the timer is set from a register read by RDTIME
            (then only ADDI) before ADDT, WAITT, WAITP or any event uses it
  branches  JZ/JNZ test only the Z of a WAITP, or one computed from the command register
            alone, which nothing but POP writes. Every instruction that writes Z (semantics 7)
            changes where the flag comes from. DJNZ counts come from LDLC; no indirect jumps
"""

from __future__ import annotations

from collections import defaultdict

from esciss.decode import decode

TIMER_USERS = {"ADDT", "WAITT", "WAITP", "EMIT", "EMITR", "EMITX", "SAMPLE", "EXPECT", "SEND"}
FALLTHROUGH = {"ADDI", "ADDT", "EMIT", "EMITR", "EMITX", "GETI", "GETP", "IRQ", "LDLC", "LDSH", "MOV",
               "MOVI", "OR", "POP", "PUSH", "RDTIME", "SAMPLE", "SETT", "SHL", "SHR", "TSTI", "WAITT", "WAITP"}
WRITES_Z = {"ADDI", "GETI", "GETP", "MOV", "MOVI", "OR", "SHL", "SHR", "TSTI"}   # of FALLTHROUGH; WAITP too
WRITES_RD = {"ADDI", "GETI", "GETP", "MOV", "MOVI", "OR", "POP", "RDTIME", "SHL", "SHR"}


class StructureError(ValueError):
    pass


def need(cond, text):
    if not cond:
        raise StructureError(text)


def _successors(pc, inst, lr):
    name = inst.name
    if name in FALLTHROUGH:
        return [(pc + 1, lr)]
    if name in {"JZ", "JNZ", "DJNZ"}:
        return [(pc + 1, lr), (inst.f["target"], lr)]
    if name == "JMP":
        return [(inst.f["target"], lr)]
    if name == "CALL":
        return [(inst.f["target"], pc + 1)]
    if name == "RET":
        need(lr is not None, f"RET at PC {pc} with no return address")
        return [(lr, None)]
    if name == "HALT":
        return []
    raise StructureError(f"unsupported instruction at PC {pc}: {name}")


def check(image, ctx, scl_pin, sda_pin, command_reg=3):
    """Return a summary of the waits; raise StructureError naming the first broken rule."""
    entry = image.entry_pcs[ctx]
    words = {}

    def word(pc):
        need(0 <= pc < image.used_words, f"control reaches PC {pc}, outside the image")
        if pc not in words:
            inst = decode(image.words[pc])
            need(inst is not None, f"illegal instruction at PC {pc}")
            words[pc] = inst
        return words[pc]

    scl, both = 1 << scl_pin, (1 << scl_pin) | (1 << sda_pin)
    # State: (pc, lr, timer_fresh, fresh_regs, z_source) explored to a fixed point.
    seen = set()
    incoming = defaultdict(set)
    pending = [(entry, None, True, frozenset(), None, None)]
    waits, timeouts = {}, set()
    while pending:
        state = pending.pop()
        pc, lr, timer, fresh, zsrc, prev = state
        if prev is not None:
            incoming[pc].add(prev)
        if state[:5] in seen:
            continue
        seen.add(state[:5])
        inst = word(pc)
        name, f = inst.name, inst.f
        if name in TIMER_USERS:
            need(timer, f"PC {pc}: {name} uses a timer not re-anchored since the last wait or POP")
        if name in {"JZ", "JNZ"}:
            need(zsrc in {"wait", "command"}, f"PC {pc}: {name} tests a flag that may come from the bus")
        nxt_timer, nxt_fresh, nxt_z = timer, set(fresh), zsrc
        if name == "WAITP":
            need(f == {"mask": scl, "value": scl}, f"PC {pc}: WAITP must wait for SCL high")
            seq = [word(pc - 3), word(pc - 2), word(pc - 1), word(pc + 1)]
            need(seq[0].name == "EMIT" and seq[0].f == {"mask": scl, "value": scl, "oe": scl} and
                 seq[1].name == "WAITT" and seq[2].name == "ADDT" and seq[3].name == "JNZ",
                 f"PC {pc}: a WAITP must follow EMIT SCL release, WAITT, ADDT and precede JNZ")
            waits[pc] = seq[2].f["imm"]
            timeouts.add(seq[3].f["target"])
            nxt_z = "wait"
            # The match path re-anchors; the timeout path goes to recovery.
            nxt_timer, nxt_fresh = False, set()
        elif name == "POP":
            nxt_timer, nxt_fresh = False, set()
            need(f["rd"] == command_reg, f"PC {pc}: POP must load the command register")
        elif name in WRITES_Z:
            read = {"MOVI": set(), "MOV": {f.get("rs")}, "OR": {f.get("rd"), f.get("rs")},
                    "GETI": {None}, "GETP": {None}}.get(name, {f.get("rd")})   # (None: the pins)
            nxt_z = "command" if read <= {command_reg} else "data"
        if name == "RDTIME":
            nxt_fresh.add(f["rd"])
        elif name == "ADDI":
            pass
        elif name == "SETT":
            nxt_timer = f["rs"] in fresh
        elif name in WRITES_RD:
            nxt_fresh.discard(f["rd"])
        if name in WRITES_RD and name != "POP":
            need(f.get("rd") != command_reg, f"PC {pc}: {name} overwrites the command register")
        for dest, new_lr in _successors(pc, inst, lr):
            dz = nxt_z
            if name == "JNZ" and zsrc == "wait" and dest == f["target"]:
                continue        # the timeout path: checked as the recovery block below
            pending.append((dest, new_lr, nxt_timer, frozenset(nxt_fresh), dz, pc))
    need(waits, "no SCL waits")
    need(len(set(waits.values())) == 1, f"waits use different timeouts: {sorted(set(waits.values()))}")
    need(len(timeouts) == 1, f"waits time out to different blocks: {sorted(timeouts)}")
    recovery = timeouts.pop()
    block = [word(recovery + i) for i in range(6)]
    need([w.name for w in block] == ["IRQ", "RDTIME", "ADDI", "SETT", "EMIT", "HALT"] and
         block[4].f == {"mask": both, "value": both, "oe": both},
         f"recovery at PC {recovery} must be IRQ, RDTIME, ADDI, SETT, EMIT (release both), HALT")
    for pc in waits:
        for p in range(pc - 2, pc + 2):
            need(incoming[p] <= {p - 1}, f"PC {p}: entered other than from PC {p - 1} (wait at PC {pc})")
    return {"waits": sorted(waits), "timeout_ticks": next(iter(waits.values())), "recovery_pc": recovery,
            "irq": block[0].f["code"], "recovery_release_offset": block[2].f["imm"],
            "states": len(seen)}
