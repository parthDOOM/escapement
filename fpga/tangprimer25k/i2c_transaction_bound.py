"""Compose the measured I2C controller's slot bounds on the decoded image."""

import argparse
import json
from dataclasses import replace
from pathlib import Path

import probe_bundles
from escasm import assemble
from esciss.decode import Decoded, decode
from escprobe import controller, emulate
from i2c_bit_timing import TIMEOUT, slot_at_or_after, wait_decision
from i2c_wait_sites import WAIT_SITES, check_sites, predecessors, replay
from replay_measured_i2c import PROFILE, require, sha256


def schedule(image, scl, sda, command, nack_bits, holds=None, stall_at=None, *, trace=None):
    """Exact slots for fixed ACK choices and holds, or latest slots if holds is None."""
    words = [decode(w) for w in image.words[:image.used_words]]
    loop = image.symbols["i2c_ctrl.loop"]
    timeout = image.symbols["i2c_ctrl.timeout"]
    ack_wait = image.symbols["i2c_ctrl.wb_ack"] - 7
    stop_wait = image.symbols["i2c_ctrl.stop"] + 10
    require(words[loop] == Decoded("POP", {"rd": 3}), "command entry changed")
    require(command & 2, "this contract requires a repeated-start read")

    # Normalize the POP commit to slot 3 and measure elapsed time from cycle 4.
    pc, tick, origin = loop + 1, 7, 4
    timer, link, count = None, None, 0
    times = [None] * 4
    events, waits = [], []
    branch = None
    ack_count = 0
    reply, stop = None, None
    for _ in range(1024):
        if pc == loop:
            require(reply is not None and stop is not None, "returned without publishing reply and scheduling STOP")
            require(ack_count == (4 if command & 1 else 3), "unexpected target ACK count")
            require(all(deadline < tick for deadline, _ in events), "event still pending at the next POP")
            return {"reply": reply, "stop": stop, "next_pop": tick + 1 - origin, "waits": waits}
        require(0 <= pc < len(words) and words[pc] is not None, f"illegal instruction at PC {pc}")
        inst = words[pc]
        op, f = inst.name, inst.f
        events = [event for event in events if event[0] >= tick]
        next_pc = pc + 1
        deadline = None
        if op == "RDTIME":
            times[f["rd"]] = tick
        elif op == "ADDI":
            rd = f["rd"]
            if times[rd] is not None:
                times[rd] += f["imm"]
        elif op == "SETT":
            timer = times[f["rs"]]
            require(timer is not None, f"timer at PC {pc} needs a fresh cycle-relative anchor")
        elif op in {"ADDT", "WAITT", "EMIT", "EMITR", "EMITX", "SAMPLE", "WAITP"}:
            require(timer is not None and abs(timer - tick) < 1 << 31, f"invalid timer at PC {pc}")
            if op == "ADDT":
                timer += f["imm"]
            elif op == "WAITT":
                tick = max(tick, slot_at_or_after(timer))
            elif op == "WAITP":
                d = timer - TIMEOUT
                require(pc in WAIT_SITES and not events and tick == slot_at_or_after(d) + 8,
                        f"bad WAITP entry at PC {pc}")
                index = len(waits)
                if index == stall_at:
                    tick, matched = wait_decision(d, None)
                elif holds is None:
                    tick, matched = slot_at_or_after(timer), True
                else:
                    hold = holds[index] if index < len(holds) else 0
                    tick, matched = wait_decision(d, d + 1 + hold)
                    require(matched, f"hold {hold} crosses the success envelope")
                waits.append({"pc": pc, "d": d - origin, "c": tick - origin})
                branch = (pc, matched)
                # A later match shifts every live time after the wait. Any use of
                # an older deadline or register before a new anchor is an error.
                timer = None
                times = [None] * 4
            else:
                require(timer > tick and (not events or timer > events[-1][0]) and len(events) < 4,
                        f"invalid event admission at PC {pc}")
                events.append((timer, inst))
                deadline = timer - origin
        elif op == "GETI":
            for deadline, event in events:
                if event.name == "SAMPLE":
                    tick = max(tick, slot_at_or_after(deadline + 1))
            times[f["rd"]] = None
        elif op == "TSTI":
            if f["rd"] == 3 and f["imm"] in (1, 2):
                zero = not (command & f["imm"])
            else:
                require(pc == ack_wait + 4 and f == {"rd": 1, "imm": sda} and
                        words[pc - 2:pc] == [Decoded("GETP", {"rd": 1}), Decoded("SHL", {"rd": 2, "n": 1})],
                        f"unmodeled flag source at PC {pc}")
                require(waits and waits[-1]["pc"] == ack_wait and tick - origin == waits[-1]["c"] + 16,
                        f"unmodeled entry to target ACK test at PC {pc}")
                zero = not (nack_bits & (1 << ack_count))
                ack_count += 1
            branch = (pc, zero)
        elif op in {"JZ", "JNZ"}:
            flag_source = "TSTI" if op == "JZ" else "WAITP"
            require(branch is not None and branch[0] == pc - 1 and words[pc - 1].name == flag_source,
                    f"unmodeled flag at PC {pc}")
            if branch[1] == (op == "JZ"):
                next_pc = f["target"]
        elif op == "LDLC":
            count = f["imm"]
        elif op == "DJNZ":
            require(count > 0, f"invalid loop counter at PC {pc}")
            count -= 1
            if count:
                next_pc = f["target"]
        elif op in {"JMP", "CALL"}:
            if op == "CALL":
                link = next_pc
            next_pc = f["target"]
        elif op == "RET":
            require(link is not None, f"invalid return at PC {pc}")
            next_pc = link
        elif op == "PUSH":
            require(reply is None and waits and waits[-1]["pc"] == stop_wait and
                    len(events) == 1 and events[0][1] == Decoded("EMIT", {"mask": sda, "value": sda, "oe": sda}),
                    "reply did not follow a pending STOP")
            reply, stop = tick + 1 - origin, events[0][0] + 1 - origin
        elif op == "IRQ":
            require(pc == timeout and f["code"] == 0xEE and reply is None and not events,
                    "unexpected recovery path")
            c = waits[-1]["c"]
            require(tick + 1 - origin == c + 9, "unexpected IRQ visibility")
            # check_sites binds the remaining recovery block to these offsets.
            return {"irq": c + 9, "released": c + 27, "waits": waits}
        elif op in {"GETP", "MOV", "MOVI", "OR", "SHL", "SHR"}:
            times[f["rd"]] = None
        else:
            require(op == "LDSH", f"unmodeled instruction at PC {pc}: {op}")
        require(op == "TSTI" or f.get("rd") != 3, f"command register overwritten at PC {pc}")
        if trace is not None:
            trace.append((inst, tick - origin, deadline))
        pc, tick = next_pc, tick + 4
    raise ValueError("transaction did not terminate")


def bounds_for_command(image, scl, sda, command):
    ack_count = 4 if command & 1 else 3
    wait_count = 47 if command & 1 else 38
    paths = []
    for nack_bits in range(1 << ack_count):
        latest = schedule(image, scl, sda, command, nack_bits)
        require(len(latest["waits"]) == wait_count, "successful path changed its wait count")
        paths.append({"nack_bits_chronological_lsb_first": nack_bits, **latest})
    # Up to the first timeout the prefix of each latest path is unchanged. Every
    # WAITP has an empty FIFO on entry and the same checked recovery sequence.
    c = max(w["c"] for path in paths for w in path["waits"])
    return {"command": command, "reply": max(path["reply"] for path in paths),
            "stop": max(path["stop"] for path in paths), "irq": c + 9, "released": c + 27, "paths": paths}


def cross_check(image, profile, scl, sda, bounds):
    command = bounds["command"]
    count = len(bounds["paths"][0]["waits"])
    holds = [(i * 193) % 377 for i in range(count)]
    holds[count // 2] = TIMEOUT - 3  # Accepted even at the least permissive phase.
    trials = []
    for delays, stall_at, peer in ((holds, None, True), (holds[:-1], count - 1, True), ((), None, False)):
        cmd = command if peer else command ^ (1 << 24)
        nack_bits = 0 if peer else len(bounds["paths"]) - 1
        observed = replay(image, profile, cmd, peer=peer, holds=delays, stall_at=stall_at)
        expected = schedule(image, scl, sda, cmd, nack_bits, delays, stall_at)
        origin = observed["command_consumed_at_tick"]
        waits = [{"pc": w["pc"], "d": w["scl_release_deadline"] - origin, "c": w["completed_tick"] - origin}
                 for w in observed["visits"]]
        require(waits == expected["waits"], "decoded schedule and ISS waits disagree")
        milestones = {"reply": "reply_observed_at_tick", "stop": "wire_stop_tick", "irq": "irq_observed_at_tick"}
        for name, key in milestones.items():
            if name in expected:
                require(observed[key] - origin == expected[name] <= bounds[name],
                        f"decoded schedule and ISS {name} disagree")
        if stall_at is not None:
            require(observed["recovery_event_deadline"] + 1 - origin == expected["released"] <= bounds["released"],
                    "decoded schedule and ISS recovery release disagree")
        trials.append(observed)
    return trials


def check_missing_anchor(image, scl, sda, command):
    pc = image.symbols["i2c_ctrl.wb_bit"] + 8
    words = list(image.words)
    require(decode(words[pc]) == Decoded("RDTIME", {"rd": 1}), "test needs the write-bit re-anchor")
    words[pc] = assemble("MOVI r1, 0\n").words[0]
    try:
        schedule(replace(image, words=words), scl, sda, command, 0)
    except ValueError as error:
        require(str(error) == f"timer at PC {pc + 2} needs a fresh cycle-relative anchor",
                f"changed anchor failed for the wrong reason: {error}")
        return {"changed_pc": pc, "rejection": str(error)}
    raise ValueError("missing re-anchor control passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="save the decoded path bounds and ISS witnesses")
    args = parser.parse_args()
    profile = json.loads(PROFILE.read_bytes())
    window = emulate.window_from_console(probe_bundles.EMU_CONSOLE)
    require(controller.timing(window, fast_mode=True) == profile["controller_timing"], "reference timing changed")
    image, certs = controller.checked_image(controller.source(window, fast_mode=True))
    require(len(certs) == 1 and certs[0].ctx == 0 and certs[0].min_lead >= 1, "positive admission lead required")
    scl_pin, sda_pin = (profile["controller_pins"][line] for line in ("SCL", "SDA"))
    check_sites(image, scl_pin, sda_pin)
    incoming = predecessors(image)
    ack_tail = image.symbols["i2c_ctrl.wb_ack"]
    for pc in range(ack_tail - 5, ack_tail - 1):
        require(incoming[pc] == {pc - 1}, f"alternate entry to target ACK sampling at PC {pc}")
    scl, sda = 1 << scl_pin, 1 << sda_pin
    command = profile["mailbox_command"]
    bounds = [bounds_for_command(image, scl, sda, cmd) for cmd in (command, command & ~1)]
    witnesses = [trial for case in bounds for trial in cross_check(image, profile, scl, sda, case)]
    control = check_missing_anchor(image, scl, sda, command)
    if args.out:
        evidence = {"image_words_sha256_le32": sha256(b"".join(w.to_bytes(4, "little") for w in image.words)),
                    "certificate": str(certs[0]), "bounds_after_pop_ticks": bounds,
                    "iss_witnesses": witnesses, "missing_anchor_control": control}
        args.out.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8", newline="\n")
    for case in bounds:
        print(f"Command {case['command']:#010x}: reply <= {case['reply']}, STOP <= {case['stop']}, "
              f"IRQ <= {case['irq']}, controller released <= {case['released']} ticks")
    print(f"PASS: {sum(len(case['paths']) for case in bounds)} ACK paths, "
          f"{sum(len(trial['visits']) for trial in witnesses)} wait visits in {len(witnesses)} ISS witnesses, "
          "and one rejecting re-anchor control")


if __name__ == "__main__":
    main()
