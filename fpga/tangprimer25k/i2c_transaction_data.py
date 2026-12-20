"""Check the measured I2C image's data and reply across its digital peer envelope."""

import argparse
import json
from bisect import bisect_right
from dataclasses import replace
from pathlib import Path

import probe_bundles
from escasm import assemble
from esciss import Machine
from esciss.decode import Decoded, decode
from esciss.machine import SAMPLE
from escprobe import controller, emulate
from i2c_bit_timing import SYNC_TICKS, TIMEOUT
from i2c_transaction_bound import schedule
from i2c_wait_sites import WAIT_SITES, check_sites, predecessors
from replay_measured_i2c import PROFILE, require, sha256

MASK32 = (1 << 32) - 1
DRIVES = {"EMIT", "EMITX", "EMITR"}


def bits(byte):
    return [(byte >> i) & 1 for i in range(7, -1, -1)]


def phases(command, nacks, received):
    """Expected clock phases and SDA ownership, independent of instruction addresses."""
    address = ((command >> 24) & 0x7F) << 1
    writes = [address, (command >> 16) & 0xFF]
    if command & 1:
        writes.append((command >> 8) & 0xFF)
    result = []
    for i, byte in enumerate([*writes, address | 1]):
        if i == len(writes):
            result.append(("repeated START", 1))
        result.extend(("write data bit", bit) for bit in bits(byte))
        result.append(("target ACK", (nacks >> i) & 1))
    result.extend(("read data bit", bit) for bit in bits(received))
    return result + [("controller ACK/NACK", 1), ("STOP", 0)]


def expected_reply(command, nacks, received):
    count = 4 if command & 1 else 3
    return (int(f"{nacks:0{count}b}"[::-1], 2) << 8) | received


def check_windows(scl, sda, trace, timing, plan):
    """Locate SDA sources and readers within each clock's stable high phase."""
    lines = {scl: [], sda: []}
    for i, (inst, _, deadline) in enumerate(trace):
        if inst.name in DRIVES:
            pin = inst.f["mask"]
            require(pin in lines and inst.f["oe"] == pin, "unexpected pin drive")
            require(pin != scl or inst.name == "EMIT", "data-dependent SCL")
            lines[pin].append((deadline + 1, i))
    scl_times = [tick for tick, _ in lines[scl]]
    sda_times = [tick for tick, _ in lines[sda]]
    require(len(plan) == len(timing["waits"]), "incomplete wire phase coverage")
    require(trace[lines[sda][0][1]][0] == Decoded("EMIT", {"mask": sda, "value": 0, "oe": sda}) and
            sda_times[0] < scl_times[0], "missing initial START")
    checks = []
    for visit, (role, _) in zip(timing["waits"], plan):
        d, c = visit["d"], visit["c"]
        require(WAIT_SITES[visit["pc"]] == role, f"unexpected clock phase {role}")
        si = bisect_right(scl_times, d + 1)
        di = bisect_right(sda_times, d + 1)
        require(si and di and sda_times[di - 1] < d + 1 and scl_times[si - 1] == d + 1 and
                trace[lines[scl][si - 1][1]][0].f["value"] == scl,
                "SCL release did not follow SDA setup")
        before = lines[sda][di - 1][1]
        fall = scl_times[si] if si < len(scl_times) else None
        if role in {"repeated START", "STOP"}:
            sda_edge = sda_times[di]
            value = sda if role == "STOP" else 0
            require(sda_edge > c and trace[lines[sda][di][1]][0] ==
                    Decoded("EMIT", {"mask": sda, "value": value, "oe": sda}),
                    f"missing {role} transition after SCL goes high")
            if role == "STOP":
                require(fall is None and sda_edge == timing["stop"] < timing["next_pop"],
                        "continuous operation did not leave the wire idle before the next POP")
            else:
                require(fall is not None and sda_edge < fall, "repeated START lacks a high SCL")
        else:
            require(fall is not None and trace[lines[scl][si][1]][0].f["value"] == 0 and
                    (di == len(sda_times) or sda_times[di] >= fall), f"unstable controller SDA in {role}")
        checks.append({"role": role, "last_sda_drive": before, "wait_commit": c, "fall": fall})

    samples = {}
    for i, (inst, tick, deadline) in enumerate(trace):
        if inst.name not in {"GETP", "SAMPLE"}:
            continue
        role, offset = ("target ACK", 8) if inst.name == "GETP" else ("read data bit", 40)
        observation = tick if deadline is None else deadline
        possible = [(j, w) for j, w in enumerate(checks)
                    if w["role"] == role and w["wait_commit"] + offset == observation]
        require(len(possible) == 1, f"unbound {role} observation")
        index, phase = possible[0]
        # A matched WAITP proves that the physical rise was no later than c - 2.
        latest_rise = phase["wait_commit"] - SYNC_TICKS
        raw_sample = observation - SYNC_TICKS
        require(latest_rise <= raw_sample < phase["fall"],
                f"{role} samples outside its stable high phase")
        require(inst.name != "SAMPLE" or inst.f == {"pin": sda.bit_length() - 1, "dir": 1},
                "SAMPLE changed pin or shift direction")
        samples[i] = index
    require(sorted(samples.values()) == [i for i, (role, _) in enumerate(plan)
                                         if role in {"target ACK", "read data bit"}],
            "each target-driven phase needs exactly one observation")
    return checks, samples, sda_times[0]


def check_result(sda, command, trace, checks, samples, plan):
    """Execute the data operations on the checked instruction and event order."""
    regs = [None, None, None, command]
    shift, sampled, reply = None, 0, None
    sampled_at = None
    drives = {}
    for i, (inst, tick, deadline) in enumerate(trace):
        op, f = inst.name, inst.f
        if op == "MOVI":
            regs[f["rd"]] = f["imm"] & MASK32
        elif op == "MOV":
            regs[f["rd"]] = regs[f["rs"]]
        elif op == "RDTIME":
            # Timer values may vary with holds and wrap. Any data dependency on one
            # fails below rather than assuming a value from this schedule.
            regs[f["rd"]] = None
        elif op in {"SHL", "SHR", "ADDI", "OR"}:
            rd = f["rd"]
            if op == "SHL":
                regs[rd] = (regs[rd] << f["n"]) & MASK32
            elif op == "SHR":
                regs[rd] >>= f["n"]
            elif op == "ADDI" and regs[rd] is not None:
                regs[rd] = (regs[rd] + f["imm"]) & MASK32
            elif op == "OR":
                regs[rd] |= regs[f["rs"]]
        elif op == "LDSH":
            shift = regs[f["rs"]]
        elif op in DRIVES and f["mask"] == sda:
            if op == "EMITX":
                require(f["dir"] == 1, "write shift is not MSB first")
                drives[i] = shift >> 31
                shift = (shift << 1) & MASK32
            else:
                value = f["value"] if op == "EMIT" else regs[f["rs"]]
                drives[i] = int(bool(value & sda))
        elif op == "GETP":
            regs[f["rd"]] = sda * plan[samples[i]][1]
        elif op == "SAMPLE":
            sampled = ((sampled << 1) | plan[samples[i]][1]) & MASK32
            sampled_at = deadline
        elif op == "GETI":
            require(sampled_at is not None and sampled_at < tick, "GETI precedes the final SAMPLE")
            regs[f["rd"]], sampled = sampled, 0
            sampled_at = None
        elif op == "PUSH":
            reply = regs[f["rs"]]
    for check, (role, bit) in zip(checks, plan):
        level = 1 if role in {"target ACK", "read data bit"} else bit
        require(drives[check["last_sda_drive"]] == level, f"wrong controller SDA during {role}")
    require(sampled == 0 and sampled_at is None, "read shift register was not cleared")
    return reply


def check_controls(image, scl, sda, command):
    stop = image.symbols["i2c_ctrl.stop"]
    controls = (
        (stop - 2, Decoded("MOVI", {"rd": 0, "imm": sda}), "MOVI r0, 0",
         "wrong controller SDA during controller ACK/NACK"),
        (stop + 16, Decoded("SHL", {"rd": 2, "n": 8}), "SHL r2, 9", "wrong ACK status or returned byte"),
    )
    evidence = []
    nacks, received = 0b0101, 0x81
    plan = phases(command, nacks, received)
    for pc, original, replacement, reason in controls:
        words = list(image.words)
        require(decode(words[pc]) == original, f"control at PC {pc} no longer targets its instruction")
        words[pc] = assemble(replacement + "\n").words[0]
        trace = []
        timing = schedule(replace(image, words=words), scl, sda, command, nacks, (), trace=trace)
        checks, samples, _ = check_windows(scl, sda, trace, timing, plan)
        try:
            reply = check_result(sda, command, trace, checks, samples, plan)
            require(reply == expected_reply(command, nacks, received), "wrong ACK status or returned byte")
        except ValueError as error:
            require(str(error) == reason, f"control at PC {pc} failed for the wrong reason: {error}")
            evidence.append({"pc": pc, "replacement": replacement, "rejection": reason})
        else:
            raise ValueError(f"control at PC {pc} passed")
    return evidence


def wire_contract(transactions):
    """Build independent clock phases and the expected wire transcript."""
    plan, transcript = [], []
    for command, nacks, received in transactions:
        transcript.append(["start"])
        for role, bit in phases(command, nacks, received):
            plan.append((role, bit))
            transcript.append(["rise", bit])
            if role in {"repeated START", "STOP"}:
                transcript.append([role])
    return plan, transcript


def wire_observer(scl, sda, transactions, holds):
    """Return a fresh closed-loop peer and the wire observations it collects."""
    plan, _ = wire_contract(transactions)
    require(len(holds) == len(plan), "missing peer clock holds")
    actual, stops, starts, trace = [], [], [], []
    ctrl_low = False
    bus = scl | sda
    index = -1
    fall = controller_release = None

    def wire(tick, out, oe):
        nonlocal index, ctrl_low, bus, fall, controller_release
        if tick < 0:
            return scl | sda
        pair = scl | sda
        controller_low = oe & ~out & pair
        peer_low = 0
        require(not oe & out & pair, "open-drain controller is driving high")
        low_now = bool(controller_low & scl)
        if low_now and not ctrl_low:
            index += 1
            fall, controller_release = tick, None
        if ctrl_low and not low_now:
            controller_release = tick
        ctrl_low = low_now
        if 0 <= index < len(plan):
            hold = holds[index]
            if hold is None or (hold and (controller_release is None or tick < controller_release + hold)):
                peer_low |= scl
            role, bit = plan[index]
            if role in {"target ACK", "read data bit"} and not bit:
                # For stretched phases present the bit at the last low tick.
                ready = tick > fall if hold == 0 else (
                    hold is not None and controller_release is not None and tick >= controller_release + hold - 1)
                if ready:
                    peer_low |= sda
        level = pair & ~(controller_low | peer_low)
        pins = [controller_low, peer_low, level]
        if not trace or trace[-1][1:] != pins:
            trace.append([tick, *pins])
        if level & scl and not bus & scl:
            actual.append([tick, "rise", int(bool(level & sda))])
        if level & bus & scl and (level ^ bus) & sda:
            if level & sda:
                actual.append([tick, "STOP"])
                stops.append(tick)
            else:
                actual.append([tick, "start" if len(starts) == len(stops) * 2 else "repeated START"])
                starts.append(tick)
        bus = level
        return level | (0xFF & ~pair)

    return wire, {"starts": starts, "stops": stops, "wire_events": actual, "line_transitions": trace}


def observe_wire(image, scl, sda, transactions, queued_at, holds):
    """Run the exact controller on the ISS with the witness's peer and host."""
    require(len(queued_at) == len(transactions) and sorted(set(queued_at)) == list(queued_at),
            "commands need distinct host enqueue cycles")
    wire, observation = wire_observer(scl, sda, transactions, holds)
    stops = observation["stops"]
    consumed, replies, sample_ticks = [], [], []
    irq = None
    host = {tick: command for tick, (command, _, _) in zip(queued_at, transactions)}
    machine = Machine(image, board=wire, record=False)
    loop = image.symbols["i2c_ctrl.loop"]
    for _ in range(queued_at[-1] + 17_000 + sum(hold or 0 for hold in holds)):
        if machine.now in host:
            machine.host_rx_push(0, host[machine.now])
        ctx = machine.ctx[0]
        pc = ctx.pc
        if ctx.fifo and ctx.fifo[0].kind == SAMPLE and ctx.fifo[0].deadline == machine.now:
            sample_ticks.append(machine.now)
        machine.run(1, stop_when_idle=False)
        if pc == loop and machine.ctx[0].pc == loop + 1:
            consumed.append(machine.now)
        if irq is None and machine.ctx[0].irq_pending:
            irq = [machine.now, machine.ctx[0].irq_code]
        if machine.ctx[0].tx:
            replies.append([machine.now, machine.host_tx_pop(0)])
        if irq is not None and machine.now >= irq[0] + 32:
            break
        if len(stops) == len(transactions) and len(replies) == len(transactions) and machine.now >= stops[-1] + 2:
            break
    return {**observation, "consumed": consumed, "replies": replies,
            "irq": irq, "fault": bool(machine.ff.valid), "sample_shift": machine.ctx[0].ish, "sample_retire_ticks": sample_ticks,
            "end_tick_exclusive": machine.now}


def run_wire(image, scl, sda, transactions, arrival, holds):
    queued_at = [200 + arrival, 201 + arrival]
    observation = observe_wire(image, scl, sda, transactions, queued_at, holds)
    _, transcript = wire_contract(transactions)
    require([edge[1:] for edge in observation["wire_events"]] == transcript,
            "pin-level START, clock data or STOP differs from the contract")
    require(not observation["fault"] and observation["irq"] is None and observation["sample_shift"] == 0,
            "unexpected fault, IRQ or uncleared samples")
    consumed, stops = observation["consumed"], observation["stops"]
    starts, replies = observation["starts"], observation["replies"]
    require(len(consumed) == len(replies) == len(transactions), "command or reply count mismatch")
    for i, (command, nacks, received) in enumerate(transactions):
        require(replies[i] == [stops[i] - 6, expected_reply(command, nacks, received)], "wrong mailbox reply")
    require(consumed[1] == stops[0] + 2 and starts[2] - stops[0] >= 80,
            "second command starts too early or missed its first eligible POP")
    return {"arrival_offset": arrival, "consumed": consumed, "starts": starts,
            "stops": stops, "replies": replies, "holds": holds, "commands": transactions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="save path coverage and ISS witnesses")
    args = parser.parse_args()
    profile = json.loads(PROFILE.read_bytes())
    window = emulate.window_from_console(probe_bundles.EMU_CONSOLE)
    require(controller.timing(window, fast_mode=True) == profile["controller_timing"], "reference timing changed")
    image, certificates = controller.checked_image(controller.source(window, fast_mode=True))
    require(len(certificates) == 1 and certificates[0].ctx == 0 and certificates[0].min_lead >= 1,
            "positive event lead required")
    scl_pin, sda_pin = (profile["controller_pins"][pin] for pin in ("SCL", "SDA"))
    check_sites(image, scl_pin, sda_pin)
    scl, sda = 1 << scl_pin, 1 << sda_pin
    # GETP reads all pins. On both ACK branches the only consumer of its result
    # is the SDA-masked TSTI before r1 is replaced by RDTIME.
    tail = image.symbols["i2c_ctrl.wb_ack"]
    ack_block = [Decoded("GETP", {"rd": 1}), Decoded("SHL", {"rd": 2, "n": 1}),
                 Decoded("TSTI", {"rd": 1, "imm": sda}), Decoded("JZ", {"target": tail}),
                 Decoded("ADDI", {"rd": 2, "imm": 1}), Decoded("RDTIME", {"rd": 1})]
    require([decode(word) for word in image.words[tail - 5:tail + 1]] == ack_block, "ACK reduction changed")
    incoming = predecessors(image)
    require(all(incoming[pc] == {pc - 1} for pc in range(tail - 5, tail)),
            "alternate ingress to ACK reduction")
    reference = profile["mailbox_command"]
    coverage = []
    cases = 0
    for command in (reference, reference & ~1):
        for nacks in range(16 if command & 1 else 8):
            trace = []
            timing = schedule(image, scl, sda, command, nacks, (), trace=trace)
            checks, samples, start = check_windows(scl, sda, trace, timing, phases(command, nacks, 0))
            for received in range(256):
                reply = check_result(sda, command, trace, checks, samples, phases(command, nacks, received))
                require(reply == expected_reply(command, nacks, received), "wrong ACK status or returned byte")
                cases += 1
            coverage.append({"command": command, "nack_bits_chronological_lsb_first": nacks,
                             "waits": len(checks), "read_bytes": 256, "samples": len(samples),
                             "stop_to_next_pop": timing["next_pop"] - timing["stop"], "pop_to_start": start})
    controls = check_controls(image, scl, sda, reference)
    witnesses = []
    for arrival in range(4):
        transactions = [(reference, 0b0101, 0x81), (reference & ~1, 0b110, 0x36)]
        if arrival & 1:
            transactions.reverse()
        count = sum(len(phases(*tx)) for tx in transactions)
        holds = [(i * 37 + arrival * 29) % 83 for i in range(count)]
        holds[6 + arrival] = TIMEOUT - 3
        witnesses.append(run_wire(image, scl, sda, transactions, arrival, holds))
    if args.out:
        evidence = {"image_words_sha256_le32": sha256(b"".join(w.to_bytes(4, "little") for w in image.words)),
                    "reply_cases": cases, "decoded_paths": coverage, "two_command_iss_witnesses": witnesses,
                    "rejecting_controls": controls}
        args.out.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"PASS: {cases} reply cases on {len(coverage)} ACK paths, {len(witnesses)} continuous ISS pairs, "
          f"and {len(controls)} rejecting controls")


if __name__ == "__main__":
    main()
