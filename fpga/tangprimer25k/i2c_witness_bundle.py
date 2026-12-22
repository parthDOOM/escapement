"""Export and replay measured-I2C digital witnesses and saved bus observations."""

import argparse
import json
from dataclasses import replace
from itertools import zip_longest
from pathlib import Path

import probe_bundles
from escasm import Image, assemble
from esciss.decode import Decoded, decode
from escprobe import controller, emulate
from i2c_bit_timing import SAMPLE_OFFSET, SYNC_TICKS, TIMEOUT, slot_at_or_after, wait_decision
from i2c_transaction_data import expected_reply, observe_wire, wire_contract
from probewitness import measured_violations
from replay_measured_i2c import PROFILE, ROOT, check_capture, require, sha256

SCHEMA = "escapement.measured-i2c.witness.v1"
PIN_COLUMNS = ["core_tick", "controller_low_mask", "peer_low_mask", "resolved_high_mask"]
INITIAL = {"start": "ISS reset then start edge", "first_core_tick": 0, "pullups": ["SCL", "SDA"],
           "host_tx": "drain when visible", "host_rx": "empty before the recorded writes"}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def first_discrepancy(case, observation, scl, sda):
    """Judge a fresh observation against the fixture, without consulting the saved trace."""
    transactions = case["transactions"]
    transitions = observation["line_transitions"]
    releases = [row[0] for a, row in zip(transitions, transitions[1:]) if a[1] & scl and not row[1] & scl]
    if (offset := case.get("boundary_sample_offset")) is not None:
        require(len(releases) >= 2, "boundary witness never released its second clock")
        release = releases[1]
        timeout_slot = slot_at_or_after(release - 1 + TIMEOUT)
        observed_rise = next((row[0] for row in transitions if row[0] >= release and row[3] & scl), None)
        expected_rise = timeout_slot + offset - SYNC_TICKS
        if expected_rise != observed_rise:
            return {"property": "timeout-boundary-rise", "tick": expected_rise,
                    "expected": expected_rise, "observed": observed_rise}
    if case["outcome"] == "complete":
        plan, transcript = wire_contract(transactions)
        for index, (wanted, got) in enumerate(zip_longest(transcript, observation["wire_events"])):
            if got is None or got[1:] != wanted:
                return {"property": "wire-transcript", "index": index,
                        "tick": got[0] if got else observation["end_tick_exclusive"],
                        "expected": wanted, "observed": got[1:] if got else None}
        rises = [row[0] for row in observation["wire_events"] if row[1] == "rise"]
        if len(releases) != len(rises):
            return {"property": "scl-release-count", "expected": len(rises), "observed": len(releases)}
        reads = []
        for (role, _), released, rise in zip(plan, releases, rises):
            if role == "read data bit":
                matched_at, matched = wait_decision(released - 1, rise)
                require(matched, "a recorded read clock missed its SCL wait")
                reads.append(matched_at + SAMPLE_OFFSET)
        for bit, (wanted, got) in enumerate(zip_longest(reads, observation["sample_retire_ticks"])):
            if wanted != got:
                return {"property": "read-sample-deadline", "index": bit, "tick": got if got is not None else wanted,
                        "expected": wanted, "observed": got}
        expected = [[stop - 6, expected_reply(*tx)] for stop, tx in zip(observation["stops"], transactions)]
        if observation["replies"] != expected:
            return {"property": "mailbox-reply", "expected": expected, "observed": observation["replies"]}
        if observation["irq"] or observation["fault"] or observation["sample_shift"]:
            return {"property": "clean-completion"}
        if len(transactions) == 2:
            stop = observation["stops"][0]
            expected = [stop + 2, stop + 90]
            actual = [*observation["consumed"][1:], observation["starts"][2]]
            if actual != expected:
                return {"property": "second-command", "expected": expected, "observed": actual}
        return None

    # The boundary witness stalls the second address-bit clock, whose SDA is low.
    # Measure from the controller's release channel even when the resolved SCL is held low.
    if len(releases) != 2:
        return {"property": "stall-clock-ordinal", "expected": 2, "observed": len(releases)}
    decision = slot_at_or_after(releases[1] - 1 + TIMEOUT)
    expected = [decision + 9, 0xEE]
    if observation["irq"] != expected:
        return {"property": "timeout-irq", "tick": expected[0], "expected": expected, "observed": observation["irq"]}
    tick = decision + 27
    drive, peer, wire = next(row[1:] for row in reversed(transitions) if row[0] <= tick)
    if drive & (scl | sda):
        return {"property": "timeout-controller-release", "tick": tick, "expected": 0, "observed": drive}
    if case["holds"][1] is None and (not peer & scl or wire & scl):
        return {"property": "timeout-peer-still-holding", "tick": tick}
    if observation["fault"] or observation["replies"]:
        return {"property": "timeout-no-reply-or-fault"}
    return None


def image_for_case(image, case):
    patch = case.get("control")
    if patch is None:
        return image
    pc = patch["pc"]
    words = list(image.words)
    require(words[pc] == patch["original"], f"control image mismatch at PC {pc}")
    words[pc] = patch["replacement"]
    return replace(image, words=words)


def trial(image, scl, sda, case):
    image = image_for_case(image, case)
    observation = observe_wire(image, scl, sda, case["transactions"], case["queued_at"], case["holds"])
    return {"observation": observation, "first_discrepancy": first_discrepancy(case, observation, scl, sda)}


def cases_for(image, scl, sda, command):
    single = [[command, 0, 0xA5]]
    plan, _ = wire_contract(single)
    boundary = {"transactions": single, "queued_at": [200], "holds": [0] * len(plan)}
    definitions = []
    for name, hold, outcome, offset in (("last-match", 4999, "complete", 0),
                                        ("first-timeout", 5000, "timeout", 1),
                                        ("stuck-clock", None, "timeout", None)):
        holds = list(boundary["holds"])
        holds[1] = hold
        definitions.append({**boundary, "name": name, "holds": holds, "outcome": outcome,
                            "boundary_sample_offset": offset})
    pairs = [[command, 0b0101, 0x81], [command & ~1, 0b110, 0x36]]
    plan, _ = wire_contract(pairs)
    holds = [(i * 37) % 83 for i in range(len(plan))]
    holds[21] = TIMEOUT - 3
    definitions.append({"name": "back-to-back", "transactions": pairs, "queued_at": [200, 201],
                        "holds": holds, "outcome": "complete"})

    # These controls change copies of the exact image. Their baseline property
    # remains the original complete wire transcript or timeout recovery.
    stop = image.symbols["i2c_ctrl.stop"]
    recovery = image.symbols["i2c_ctrl.timeout"]
    read_sample_offset = image.symbols["i2c_ctrl.rb_bit"] + 9
    controls = [
        ("sample-one-tick-early", definitions[0], read_sample_offset,
         Decoded("ADDI", {"rd": 1, "imm": 32}), "ADDI r1, 31", "read-sample-deadline"),
        ("missing-repeated-start", definitions[0], 40,
         Decoded("EMIT", {"mask": sda, "value": 0, "oe": sda}), f"EMIT {sda}, {sda}, {sda}", "wire-transcript"),
        ("ack-instead-of-final-nack", definitions[0], stop - 2,
         Decoded("MOVI", {"rd": 0, "imm": sda}), "MOVI r0, 0", "wire-transcript"),
        ("timeout-keeps-sda-low", definitions[2], recovery + 4,
         Decoded("EMIT", {"mask": scl | sda, "value": scl | sda, "oe": scl | sda}),
         f"EMIT {scl}, {scl}, {scl}", "timeout-controller-release"),
    ]
    for name, base, pc, inst, assembly, failure in controls:
        require(decode(image.words[pc]) == inst, f"{name}: control instruction changed")
        definitions.append({**base, "name": name, "expected_rejection": failure,
                            "control": {"pc": pc, "original": image.words[pc],
                                        "replacement": assemble(assembly + "\n").words[0]}})
    return definitions


def import_captures(profile):
    root = ROOT / profile["evidence"]
    require(sha256((root / "chip.MANIFEST").read_bytes()) == profile["bench_manifest_sha256"],
            "bench build manifest changed")
    witness = json.loads((root / "i2c-measured-witness.json").read_bytes())
    for field in ("timebase_uncertainty_samples", "analyser_channels"):
        require(witness[field] == profile[field], f"capture {field} changed")
    records = {row["capture_sha256"]: row for row in witness["captures"]}
    captures = []
    for path in sorted((root / "i2c-captures").glob("*.json")):
        raw = path.read_bytes()
        digest = sha256(raw)
        row = records.pop(digest)
        cap = json.loads(raw)
        require(cap["rate"] == row["sample_rate_hz"] and len(cap["SCL"]) == len(cap["SDA"]),
                "unexpected raw capture length or sample rate")
        transitions = []
        for i, (scl, sda) in enumerate(zip(cap["SCL"], cap["SDA"])):
            if not transitions or transitions[-1][1:] != [scl, sda]:
                transitions.append([i, scl, sda])
        captures.append({"source": path.relative_to(ROOT).as_posix(), "source_sha256": digest,
                         "case": row["case"], "sample_rate_hz": cap["rate"], "sample_count": len(cap["SCL"]),
                         "observed_transitions": transitions, "wire": row["wire"], "bench_telemetry": row["reply"]})
    require(len(captures) == 4 and not records, "unexpected archive capture inventory")
    return {"capture_kind": "resolved-wire-observation", "transition_columns": ["sample_index", "SCL", "SDA"],
            "unknown_channels": ["controller_low_mask", "peer_low_mask", "precise_host_event_ticks"],
            "analyser_channels": witness["analyser_channels"],
            "uncertainty_samples": witness["timebase_uncertainty_samples"],
            "bench_manifest_sha256": profile["bench_manifest_sha256"],
            "expected_bytes_and_ack_bits": [row for frame in profile["wire_frames"]
                                            for row in frame["bytes_and_ack_bits"]],
            "captures": captures}


def verify_captures(bench):
    require(bench["capture_kind"] == "resolved-wire-observation" and
            set(bench["unknown_channels"]) == {"controller_low_mask", "peer_low_mask", "precise_host_event_ticks"} and
            bench["uncertainty_samples"] == 1 and len(bench["captures"]) == 4,
            "bench observation lost its uncertainty, missing channels or coverage")
    for row in bench["captures"]:
        transitions = row["observed_transitions"]
        require(transitions[0][0] == 0 and all(a[0] < b[0] for a, b in zip(transitions, transitions[1:])) and
                transitions[-1][0] < row["sample_count"], "invalid capture transition indices")
        cap = {"rate": row["sample_rate_hz"], "SCL": [], "SDA": []}
        end_ticks = [following[0] for following in transitions[1:]] + [row["sample_count"]]
        for (start, scl, sda), end in zip(transitions, end_ticks):
            cap["SCL"].extend([scl] * (end - start))
            cap["SDA"].extend([sda] * (end - start))
        wire = check_capture(cap, bench["expected_bytes_and_ack_bits"])
        require(wire == row["wire"] and not measured_violations(row["case"], wire, row["bench_telemetry"]),
                f"archive verdict differs for {row['source']}")


def make_bundle():
    profile = json.loads(PROFILE.read_bytes())
    window = emulate.window_from_console(probe_bundles.EMU_CONSOLE)
    require(controller.timing(window, fast_mode=True) == profile["controller_timing"], "reference timing changed")
    image, certs = controller.checked_image(controller.source(window, fast_mode=True))
    pins = profile["controller_pins"]
    scl, sda = (1 << pins[pin] for pin in ("SCL", "SDA"))
    config = json.loads(image.to_json())
    cases = cases_for(image, scl, sda, profile["mailbox_command"])
    for case in cases:
        case["result"] = trial(image, scl, sda, case)
    return {"schema": SCHEMA, "clock_hz": 50_000_000, "core_tick_ns": 20, "initial": INITIAL,
            "pins": pins, "line_transition_columns": PIN_COLUMNS,
            "image": config, "image_sha256": sha256(canonical(config)),
            "admission_certificate": [[c.ctx, c.status, c.min_lead] for c in certs],
            "digital_cases": cases, "bench_observations": import_captures(profile)}


def digital_fixture(bundle):
    require(bundle["schema"] == SCHEMA and bundle["clock_hz"] == 50_000_000 and bundle["core_tick_ns"] == 20 and
            bundle["initial"] == INITIAL and bundle["line_transition_columns"] == PIN_COLUMNS,
            "unsupported witness schema, timebase or initial state")
    config = bundle["image"]
    require(sha256(canonical(config)) == bundle["image_sha256"], "image configuration digest differs")
    image = Image.from_json(json.dumps(config))
    scl, sda = (1 << bundle["pins"][pin] for pin in ("SCL", "SDA"))
    cases = bundle["digital_cases"]
    require(cases and len({case["name"] for case in cases}) == len(cases), "missing or duplicate digital witnesses")
    return image, scl, sda, cases


def verify_bundle(bundle):
    image, scl, sda, cases = digital_fixture(bundle)
    for case in cases:
        actual = trial(image, scl, sda, case)
        discrepancy = actual["first_discrepancy"]
        require((discrepancy or {}).get("property") == case.get("expected_rejection"),
                f"{case['name']}: unexpected contract verdict {discrepancy}")
        require(actual == case["result"], f"{case['name']}: recorded trace differs from the ISS replay")
        print(f"{case['name']}: {discrepancy if discrepancy else 'PASS'}")
    verify_captures(bundle["bench_observations"])
    print(f"PASS: {len(bundle['digital_cases'])} digital witnesses and "
          f"{len(bundle['bench_observations']['captures'])} resolved-wire observations")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--export", type=Path)
    action.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.export:
        bundle = make_bundle()
        args.export.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8", newline="\n")
        verify_bundle(json.loads(args.export.read_bytes()))
    else:
        verify_bundle(json.loads(args.replay.read_bytes()))


if __name__ == "__main__":
    main()
