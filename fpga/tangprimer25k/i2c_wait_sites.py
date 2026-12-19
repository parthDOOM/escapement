"""Discharge the local timing entry conditions at all measured-controller SCL waits."""

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

import probe_bundles
from escasm import assemble
from esciss import Machine
from esciss.decode import Decoded, decode
from esciss.machine import HALTED
from escmodels.board import Board, Device
from escmodels.i2c import I2cTarget
from escprobe import controller, emulate
from i2c_bit_timing import TIMEOUT, check_instruction_blocks, slot_at_or_after, wait_decision
from replay_measured_i2c import PROFILE, require, sha256

WAIT_SITES = {35: "repeated START", 60: "STOP", 84: "write data bit", 97: "target ACK",
              120: "read data bit", 135: "controller ACK/NACK"}
FALLTHROUGH = frozenset("ADDI ADDT EMIT EMITR EMITX GETI GETP IRQ LDLC LDSH MOV MOVI OR POP PUSH "
                        "RDTIME SAMPLE SETT SHL SHR TSTI WAITT WAITP".split())
MODULUS = 1 << 32
RUN_TICKS = 16_000


def predecessors(image):
    """Conservative completed-instruction CFG with the single ISA link register."""
    entry = image.entry_pcs[0]
    incoming = defaultdict(set, {entry: {None}})
    seen = set()
    pending = [(entry, 0)]
    while pending:
        pc, lr = pending.pop()
        if (pc, lr) in seen:
            continue
        seen.add((pc, lr))
        require(0 <= pc < image.used_words, f"control leaves the measured image at PC {pc}")
        inst = decode(image.words[pc])
        require(inst is not None, f"illegal instruction at PC {pc}")
        if inst.name in FALLTHROUGH:
            successors = [(pc + 1, lr)]
        elif inst.name in {"JZ", "JNZ", "DJNZ"}:
            successors = [(pc + 1, lr), (inst.f["target"], lr)]
        elif inst.name == "JMP":
            successors = [(inst.f["target"], lr)]
        elif inst.name == "CALL":
            successors = [(inst.f["target"], pc + 1)]
        elif inst.name == "RET":
            successors = [(lr, lr)]
        elif inst.name == "HALT":
            successors = []
        else:
            raise ValueError(f"unsupported control-flow instruction at PC {pc}: {inst.name}")
        for dest, new_lr in successors:
            incoming[dest].add(pc)
            pending.append((dest, new_lr))
    return incoming


def check_sites(image, scl, sda):
    require(image.ctx_enable == [True, False, False, False] and
            not (image.ctx_pair[0] or image.ctx_span[0] or image.ctx_bank[0] or image.ctx_page[0]),
            "the contract requires unpaired bank-A context 0 on page 0")
    require(all(image.pin_owned[p] and image.pin_owner[p] == 0 and image.pin_od[p] for p in (scl, sda)),
            "the contract requires both pins to be open drain, owned by context 0")
    incoming = predecessors(image)
    waits = {pc for pc in incoming if decode(image.words[pc]).name == "WAITP"}
    require(waits == WAIT_SITES.keys(), f"WAITP coverage changed: {sorted(waits)}")
    mask = 1 << scl
    timeout = image.symbols["i2c_ctrl.timeout"]
    sequence = [Decoded("EMIT", {"mask": mask, "value": mask, "oe": mask}), Decoded("WAITT", {}),
                Decoded("ADDT", {"imm": TIMEOUT}), Decoded("WAITP", {"mask": mask, "value": mask}),
                Decoded("JNZ", {"target": timeout})]
    for pc in sorted(waits):
        require([decode(w) for w in image.words[pc - 3:pc + 2]] == sequence,
                f"SCL wait sequence changed at PC {pc}")
        for dest in range(pc - 2, pc + 2):
            require(incoming[dest] == {dest - 1}, f"alternate entry to PC {dest} at wait PC {pc}")
    require(incoming[timeout] == {pc + 1 for pc in WAIT_SITES}, "unexpected entry to timeout recovery")
    check_instruction_blocks(image, mask, 1 << sda)
    return {str(pc): sorted(incoming[pc]) for pc in sorted(waits)}


def check_ingress_control(image, scl, sda):
    """Redirect the loop back-edge into a WAITP, bypassing its clock release."""
    words = list(image.words)
    loop = image.symbols["i2c_ctrl.loop"]
    pc = next(i for i, word in enumerate(words[:image.used_words]) if decode(word) == Decoded("JMP", {"target": loop}))
    target = min(WAIT_SITES)
    words[pc] = assemble(f"JMP {target}\n").words[0]
    try:
        check_sites(replace(image, words=words), scl, sda)
    except ValueError as error:
        require(str(error) == f"alternate entry to PC {target} at wait PC {target}",
                f"changed jump failed for the wrong reason: {error}")
        return {"jump_pc": pc, "new_target": target, "rejection": str(error)}
    raise ValueError("alternate ingress control passed")


class ClockHold(Device):
    """A separate open-drain drive that can prolong each low phase independently."""

    def __init__(self, scl):
        self.scl = scl
        self.start = self.end = 0

    def step(self, tick, bus):
        return (self.scl if self.start <= tick < self.end else 0), 0


def replay(image, profile, command, stalled_pc=None, peer=True, holds=(), stall_at=None):
    scl_pin, sda_pin = (profile["controller_pins"][line] for line in ("SCL", "SDA"))
    scl, sda = 1 << scl_pin, 1 << sda_pin
    # With the optional write, the target's pointer advances before the repeated START.
    target = I2cTarget(scl_pin, sda_pin, 0x42, {0x40: 0xA5, 0x41: 0xA5}, tick_ns=20)
    clock_hold = ClockHold(scl)
    devices = (target, clock_hold) if peer else (clock_hold,)
    board = Board(*devices, record=stalled_pc is None and stall_at is None)
    loop = image.symbols["i2c_ctrl.loop"]
    consumed_at = None
    stall_deadline = None
    applied_stall_at = None
    irq_seen_at = None
    release_seen_at = None
    recovery_deadline = None
    reply_seen_at = None
    stop_tick = None

    def wire(tick, out, oe):
        nonlocal applied_stall_at, release_seen_at
        level = board(tick, out, oe)
        if irq_seen_at is not None and release_seen_at is None and oe & (scl | sda) == 0:
            release_seen_at = tick
        if tick == clock_hold.start and clock_hold.end > tick:
            require(oe & scl and not out & scl, "the peer must begin its hold while SCL is already low")
            if tick == stall_deadline:
                applied_stall_at = tick
        return level

    machine = Machine(image, board=wire)
    machine.run(200, stop_when_idle=False)
    machine.host_rx_push(0, command)
    releases = {}
    visits = []
    current_wait = None
    timeout = image.symbols["i2c_ctrl.timeout"]
    for _ in range(RUN_TICKS + sum(holds)):
        tick, previous = machine.now, len(machine.commits)
        ctx = machine.ctx[0]
        pc = ctx.pc
        pending = tuple(entry.deadline for entry in ctx.fifo)
        machine.run(1, stop_when_idle=False)
        if ctx.irq_pending and irq_seen_at is None:
            irq_seen_at = machine.now
        if previous == len(machine.commits):
            continue
        commit = machine.commits[-1]
        require(commit["pc"] == pc, "unexpected commit PC in the single-context replay")
        if pc == loop and commit["outcome"] == "C":
            require(consumed_at is None, "unexpected second command")
            consumed_at = machine.now
        if pc == timeout + 4 and commit["outcome"] == "C":
            recovery_deadline = commit["post"]["tmr"]
        if pc + 3 in WAIT_SITES and commit["outcome"] == "C":
            deadline = commit["post"]["tmr"]
            require(ctx.fifo and ctx.fifo[-1].deadline == deadline, "release did not become the newest event")
            releases[pc + 3] = deadline
            index = len(visits)
            if (pc + 3 == stalled_pc or index == stall_at) and stall_deadline is None:
                stall_deadline = deadline
                clock_hold.start, clock_hold.end = deadline, float("inf")
            elif index < len(holds) and holds[index]:
                clock_hold.start, clock_hold.end = deadline, deadline + 1 + holds[index]
        if pc in WAIT_SITES:
            d = releases[pc]
            require(not pending, f"PC {pc}: nonempty queue at WAITP commit tick {tick}")
            require(commit["post"]["tmr"] == (d + TIMEOUT) % MODULUS, f"PC {pc}: timeout based on wrong deadline")
            if current_wait is None:
                require(tick == slot_at_or_after(d) + 8, f"PC {pc}: incorrect first WAITP slot")
                current_wait = {"pc": pc, "scl_release_deadline": d, "first_attempt_tick": tick}
            if commit["outcome"] == "C":
                if holds or stall_at is not None:
                    hold = holds[len(visits)] if len(visits) < len(holds) else 0
                    rise = None if d == stall_deadline else d + 1 + hold
                    if rise is not None and board.record:
                        require(not board.history[rise - 1] & scl and board.history[rise] & scl,
                                f"unexpected resolved SCL rise at tick {rise}")
                    require(wait_decision(d, rise) == (tick, bool(commit["post"]["z"])),
                            f"unexpected WAITP decision after hold {hold} at PC {pc}")
                visits.append(dict(current_wait, completed_tick=tick, matched=bool(commit["post"]["z"])))
                current_wait = None
        if ctx.tx and reply_seen_at is None:
            reply_seen_at = machine.now
        if (reply_seen_at is not None and machine.now >= reply_seen_at + 80) or (
                irq_seen_at is not None and ctx.state == HALTED and release_seen_at is not None):
            break
    require(not machine.ff.valid and not board.contention, "unexpected hardware fault or contention")
    require(consumed_at is not None, "controller did not consume the command")
    if stalled_pc is None and stall_at is None:
        ack = (0 if peer else 0xF) if command & 1 else (0 if peer else 0x7)
        expected = (ack << 8) | (0xA5 if peer else 0xFF)
        require(list(machine.ctx[0].tx) == [expected] and irq_seen_at is None, "unexpected transaction outcome")
        if peer:
            require(not board.errors(), f"target reported timing violations: {board.errors()}")
            transcript = ["S", ("addr", 0x84, True), ("w", 0x40)]
            if command & 1:
                transcript.append(("w", 0x5A))
            # The target enters data_r before sampling the read address's ACK slot.
            # It logs that ACK as well as the actual controller NACK after the data.
            transcript.extend(["Sr", ("addr", 0x85, True), ("rdack", 0), ("rdack", 1), "P"])
            require(target.transactions == [transcript], f"unexpected peer transcript {target.transactions}")
        pair = scl | sda
        stops = [t for t in range(1, len(board.history))
                 if board.history[t - 1] & pair == scl and board.history[t] & pair == pair]
        require(len(stops) == 1, f"expected one STOP on the wire, found {stops}")
        stop_tick = stops[0]
        require(set(v["pc"] for v in visits) == WAIT_SITES.keys() and all(v["matched"] for v in visits),
                "successful fixture did not reach and complete all waits")
    else:
        require(not machine.ctx[0].tx and machine.ctx[0].irq_code == 0xEE and applied_stall_at is not None,
                "stuck peer did not give the expected IRQ and empty TX mailbox")
        last = visits[-1]
        c = slot_at_or_after(last["scl_release_deadline"] + TIMEOUT)
        require((stalled_pc is None or last["pc"] == stalled_pc) and
                (stall_at is None or len(visits) == stall_at + 1) and not last["matched"] and last["completed_tick"] == c,
                f"wrong timeout decision at PC {last['pc']}")
        require(irq_seen_at == c + 9 and recovery_deadline == c + 26 and release_seen_at is not None and
                release_seen_at <= c + 27 and board.bus & scl == 0 and machine.outputs()[1] & (scl | sda) == 0,
                f"wrong recovery timing at PC {last['pc']}")
    return {"command": command, "peer_addressed": peer, "stalled_pc": stalled_pc, "visits": visits,
            "command_consumed_at_tick": consumed_at, "peer_holds": list(holds), "stalled_wait_index": stall_at,
            "reply": next(iter(machine.ctx[0].tx), None), "reply_observed_at_tick": reply_seen_at, "wire_stop_tick": stop_tick,
            "irq_observed_at_tick": irq_seen_at, "recovery_event_deadline": recovery_deadline,
            "controller_pins_first_seen_released_after_irq": release_seen_at}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="save the graph checks and ISS witnesses")
    args = parser.parse_args()
    profile = json.loads(PROFILE.read_bytes())
    window = emulate.window_from_console(probe_bundles.EMU_CONSOLE)
    require(controller.timing(window, fast_mode=True) == profile["controller_timing"], "reference timing changed")
    image, certificates = controller.checked_image(controller.source(window, fast_mode=True))
    require(len(certificates) == 1 and certificates[0].ctx == 0 and certificates[0].min_lead >= 1,
            "the controller requires a CHECKED positive admission lead")
    pins = profile["controller_pins"]
    incoming = check_sites(image, pins["SCL"], pins["SDA"])
    control = check_ingress_control(image, pins["SCL"], pins["SDA"])
    command = profile["mailbox_command"]
    transactions = [replay(image, profile, command), replay(image, profile, command & ~1),
                    replay(image, profile, command ^ (1 << 24), peer=False)]
    faults = [replay(image, profile, command, stalled_pc=pc) for pc in WAIT_SITES]
    for trial in faults:
        print(f"PC {trial['stalled_pc']:3d} {WAIT_SITES[trial['stalled_pc']]}: stuck SCL timed out and pins released")
    if args.out:
        evidence = {"image_words_sha256_le32": sha256(b"".join(w.to_bytes(4, "little") for w in image.words)),
                    "certificate": str(certificates[0]), "wait_site_predecessors": incoming,
                    "ingress_control": control, "iss_transactions": transactions, "iss_stuck_clock": faults}
        args.out.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8", newline="\n")
    counts = Counter(v["pc"] for trial in transactions for v in trial["visits"])
    print(f"PASS: {len(incoming)} SCL wait sites, {sum(counts.values())} completed waits in three transactions, "
          f"{len(faults)} stuck-clock witnesses, and one rejecting ingress control")


if __name__ == "__main__":
    main()
