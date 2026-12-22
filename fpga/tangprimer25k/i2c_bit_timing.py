"""Check the measured controller's local WAITP, timeout and read-bit timing rules."""

import argparse
import json
from pathlib import Path

import probe_bundles
from esciss import Machine
from esciss.decode import Decoded, decode
from escmodels.board import Board
from escmodels.i2c import I2cTarget
from escprobe import controller, emulate
from i2c_timeout_boundary import observe
from replay_measured_i2c import PROFILE, require

MODULUS = 1 << 32
STRIDE = 4
COMMIT_PHASE = 3
SYNC_TICKS = 2
TIMEOUT = 5000
SAMPLE_OFFSET = 40
FALL_OFFSET = 57


def slot_at_or_after(tick):
    return tick + (COMMIT_PHASE - tick) % STRIDE


def wait_decision(drive_deadline, rise):
    """First SCL WAITP that completes, after the preceding WAITT and ADDT."""
    first_attempt = slot_at_or_after(drive_deadline) + 2 * STRIDE
    timeout_slot = slot_at_or_after(drive_deadline + TIMEOUT)
    match = None if rise is None else slot_at_or_after(max(first_attempt, rise + SYNC_TICKS))
    if match is not None and match <= timeout_slot:
        return match, True
    return timeout_slot, False


def modular_wait(drive_deadline, rise):
    """Direct ISA reduction, sampling the pin on the unpaired context's commit slots."""
    compare_to = (drive_deadline + TIMEOUT) % MODULUS
    first = slot_at_or_after(drive_deadline) + 8
    for commit in range(first, first + TIMEOUT + 4, STRIDE):
        if rise is not None and commit - 2 >= rise:
            return commit, True
        if (commit - compare_to) % MODULUS < MODULUS // 2:
            return commit, False
    raise ValueError("WAITP did not complete")


def check_equations():
    """The normalized local domain, including releases and comparisons across wrap."""
    rows = []
    for origin in (500, MODULUS - 2500, MODULUS - 2):
        for d in range(origin, origin + STRIDE):
            output_release = d + 1
            samples = []
            offsets = []
            for hold in (*range(TIMEOUT + STRIDE + 1), None):
                rise = None if hold is None else output_release + hold
                decision = wait_decision(d, rise)
                require(decision == modular_wait(d, rise), f"WAITP equations disagree at {d=}, {hold=}")
                commit, matched = decision
                if matched:
                    offsets.append(hold)
                    sample_input = commit + SAMPLE_OFFSET - SYNC_TICKS
                    fall_output = commit + FALL_OFFSET
                    require(rise <= sample_input < fall_output, "sample looks outside SCL high")
                    samples.append(sample_input - rise)
            last_hold = slot_at_or_after(d + TIMEOUT) - output_release - SYNC_TICKS
            require(offsets == list(range(last_hold + 1)), "timeout boundary is not contiguous")
            rows.append({"drive_deadline": d, "last_matching_hold": last_hold,
                         "first_timeout_hold": last_hold + 1,
                         "raw_sda_sample_offset_from_scl_rise": [min(samples), max(samples)]})
    return rows


def check_instruction_blocks(image, scl, sda):
    """Bind the arithmetic to decoded words from the compiled reference controller."""
    read = image.symbols["i2c_ctrl.rb_bit"]
    write = image.symbols["i2c_ctrl.wb_bit"]
    timeout = image.symbols["i2c_ctrl.timeout"]
    wait = [("EMIT", {"mask": scl, "value": scl, "oe": scl}), ("WAITT", {}),
            ("ADDT", {"imm": TIMEOUT}), ("WAITP", {"mask": scl, "value": scl}),
            ("JNZ", {"target": timeout})]
    read_tail = [("RDTIME", {"rd": 1}), ("ADDI", {"rd": 1, "imm": 32}), ("SETT", {"rs": 1}),
                 ("SAMPLE", {"pin": sda.bit_length() - 1, "dir": 1}), ("ADDT", {"imm": 16}),
                 ("EMIT", {"mask": scl, "value": 0, "oe": scl}), ("DJNZ", {"target": read})]
    both = scl | sda
    recovery = [("IRQ", {"code": 0xEE}), ("RDTIME", {"rd": 1}), ("ADDI", {"rd": 1, "imm": 14}),
                ("SETT", {"rs": 1}), ("EMIT", {"mask": both, "value": both, "oe": both}), ("HALT", {})]
    for pc, spec in ((read + 3, wait + read_tail), (write + 3, wait), (timeout, recovery)):
        decoded = [decode(word) for word in image.words[pc:pc + len(spec)]]
        require(decoded == [Decoded(name, fields) for name, fields in spec], f"firmware block changed at PC {pc}")
    return read + 6, read + 11, read + 13


def simulate_read(image, profile, value, stretch, glitch_tick=None):
    pins = profile["controller_pins"]
    scl_pin, sda_pin = pins["SCL"], pins["SDA"]
    target = I2cTarget(scl_pin, sda_pin, 0x42, {0x41: value}, tick_ns=20, stretch_ticks=stretch)
    board = Board(target)

    def sample_input(tick, out, oe):
        bus = board(tick, out, oe)
        # A synthetic glitch at the controller input only. The peer sees the original bus.
        return bus ^ (1 << sda_pin) if tick == glitch_tick else bus

    machine = Machine(image, board=sample_input)
    machine.run(200, stop_when_idle=False)
    machine.host_rx_push(0, profile["mailbox_command"])
    for _ in range(12_000):
        machine.run(1, stop_when_idle=False)
        if machine.ctx[0].tx:
            break
    require(len(machine.ctx[0].tx) == 1 and not machine.ff.valid and not machine.irq_pending,
            f"missing or failed read for {value:#04x}, stretch {stretch}")
    require(not board.errors(), f"peer timing check failed: {board.errors()}")
    return board, machine


def check_read(image, profile, read_pcs, value, stretch):
    pins = profile["controller_pins"]
    scl, sda_pin = 1 << pins["SCL"], pins["SDA"]
    board, machine = simulate_read(image, profile, value, stretch)
    require(list(machine.ctx[0].tx) == [value], f"wrong returned byte for {value:#04x}, stretch {stretch}")
    checked = []
    completed = [r for r in machine.commits if r["outcome"] == "C"]
    waits = [r for r in completed if r["pc"] == read_pcs[0]]
    samples = [r for r in completed if r["pc"] == read_pcs[1]]
    falls = [r for r in completed if r["pc"] == read_pcs[2]]
    require(len(waits) == len(samples) == len(falls) == 8, "expected exactly eight read-bit paths")
    for bit, (wait, sample, fall) in enumerate(zip(waits, samples, falls)):
        commit = wait["t"]
        d = wait["post"]["tmr"] - TIMEOUT
        rise = next(t for t in range(d + 1, commit + 1) if board.history[t] & scl)
        sample_tick = sample["post"]["tmr"]
        fall_tick = fall["post"]["tmr"] + 1
        require(wait_decision(d, rise) == (commit, True) and wait["post"]["z"] == 1, "read WAITP decision differs")
        require(sample["t"] == commit + 20 and sample_tick == commit + SAMPLE_OFFSET, "sample deadline differs")
        require(fall_tick == commit + FALL_OFFSET and not board.history[fall_tick] & scl, "SCL fall differs")
        input_tick = sample_tick - SYNC_TICKS
        input_bit = (board.history[input_tick] >> sda_pin) & 1
        require((value >> (7 - bit)) & 1 == input_bit, "raw SDA at sample does not match the returned byte")
        require(all(level & scl for level in board.history[rise:fall_tick]), "SCL dropped during high phase")
        checked.append({"bit_index": bit, "drive_deadline": d, "scl_rise_tick": rise, "wait_commit_tick": commit,
                        "sample_tick": sample_tick, "raw_sample_tick": input_tick, "raw_sample_bit": input_bit,
                        "next_scl_fall_tick": fall_tick})
    return {"read_byte": value, "peer_stretch_from_ack_fall_ticks": stretch, "bits": checked}


def check_sample_control(image, profile, read):
    value = read["read_byte"]
    stretch = read["peer_stretch_from_ack_fall_ticks"]
    raw_tick = read["bits"][0]["raw_sample_tick"]
    outcomes = []
    for tick in (raw_tick - 1, raw_tick, raw_tick + 1):
        _, machine = simulate_read(image, profile, value, stretch, glitch_tick=tick)
        expected = value ^ 0x80 if tick == raw_tick else value
        require(list(machine.ctx[0].tx) == [expected], f"synthetic SDA glitch had wrong outcome at tick {tick}")
        outcomes.append({"input_glitch_tick": tick, "returned_byte": expected})
    return outcomes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="save the normalized and ISS checks")
    args = parser.parse_args()
    profile = json.loads(PROFILE.read_bytes())
    window = emulate.window_from_console(probe_bundles.EMU_CONSOLE)
    require(controller.timing(window, fast_mode=True) == profile["controller_timing"], "reference timing changed")
    image, _ = controller.checked_image(controller.source(window, fast_mode=True))
    pins = profile["controller_pins"]
    read_pcs = check_instruction_blocks(image, 1 << pins["SCL"], 1 << pins["SDA"])
    equations = check_equations()
    boundary = []
    for hold in (4999, 5000, None):
        observation = observe(image, profile, 200, hold)
        d = observation["controller_scl_release_tick"] - 1
        commit, matched = wait_decision(d, observation["peer_scl_release_tick"])
        require(matched == (observation["outcome"] == "continued"), "address WAITP differs from the ISS")
        if not matched:
            require(observation["irq_observed_at_tick"] == commit + 9 and
                    observation["controller_sda_release_tick"] == commit + 27, "recovery timing differs from the ISS")
        boundary.append(dict(observation, predicted_waitp_commit_tick=commit))
    reads = [check_read(image, profile, read_pcs, value, stretch)
             for value, stretch in ((0, 0), (255, 0), (0xA5, 130), (0x5A, 130))]
    control = check_sample_control(image, profile, reads[2])
    if args.out:
        evidence = {"normalized_equations": equations, "iss_timeout_witnesses": boundary, "iss_read_witnesses": reads,
                    "iss_sda_sampling_control": control}
        args.out.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"PASS: {len(equations) * (TIMEOUT + STRIDE + 2):,} normalized WAITP cases, "
          f"{len(boundary)} ISS timeout witnesses, {sum(len(r['bits']) for r in reads)} ISS read bits, "
          f"and {len(control)} SDA sampling controls")


if __name__ == "__main__":
    main()
