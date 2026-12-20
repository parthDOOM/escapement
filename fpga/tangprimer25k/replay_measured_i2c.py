"""Rebuild and replay the December 13 measured-I²C reference without the bench."""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

import probe_bundles
from escasm import assemble
from esciss import Machine
from escprobe import controller, emulate
from probewitness import edges, measured_transfer, measured_violations

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PROFILE = HERE / "i2c_reference.json"
START_TICK = 200
MAX_TICKS = 90_000


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def check_capture(cap, expected):
    """Check the sampled bus transcript and return the existing bench judge's metrics."""
    scl, sda = cap["SCL"], cap["SDA"]
    require(len(scl) == len(sda) and bool(scl), "SCL and SDA sample counts differ or are empty")
    require(cap["rate"] > 0, "capture sample rate must be positive")
    require(set(scl) <= {0, 1} and set(sda) <= {0, 1}, "capture levels must be binary")
    wire = measured_transfer(cap, cap["rate"])
    require(wire["bytes_and_ack_bits"] == expected, "wire bytes or ACK bits differ from the reference")
    require(scl[-1] == sda[-1] == 1, "capture did not end with both lines high")
    return wire


def flip_final_nack(cap):
    """Plant a target read's incorrect ACK, changing SDA while SCL is low."""
    scl, sda = cap["SCL"], cap["SDA"].copy()
    stop = next(i for i in edges(sda, True) if scl[i] and scl[i - 1])
    ack_rise = [i for i in edges(scl, True) if i < stop][-2]
    falls = edges(scl, False)
    before = max(i for i in falls if i < ack_rise)
    after = next(i for i in falls if i > ack_rise)
    sda[before + 1:after + 1] = [0] * (after - before)
    return {**cap, "SDA": sda}


def replay_captures(evidence, profile, observations):
    witness = json.loads((evidence / "i2c-measured-witness.json").read_bytes())
    for key in ("analyser_channels", "timebase_uncertainty_samples"):
        require(witness[key] == profile[key], f"archived {key} changed")
    expected = [row for frame in profile["wire_frames"] for row in frame["bytes_and_ack_bits"]]
    paths = sorted((evidence / "i2c-captures").glob("*.json"))
    records = {record["capture_sha256"]: record for record in witness["captures"]}
    require(len(paths) == len(records) == 4, "expected four archived captures")
    report = []
    control = None
    for path in paths:
        raw = path.read_bytes()
        digest = sha256(raw)
        require(digest in records, f"{path.name}: capture hash missing from the witness")
        record = records.pop(digest)
        case = record["case"]
        cap = json.loads(raw)
        require(cap["rate"] == record["sample_rate_hz"], f"{path.name}: sample rate mismatch")
        require(record["reply"] == observations[case], f"{path.name}: FPGA result differs from bench log")
        wire = check_capture(cap, expected)
        require(wire == record["wire"], f"{path.name}: decoded wire disagrees with the witness")
        bad = measured_violations(case, wire, observations[case])
        require(not bad and not record["violations"], f"{path.name}: {bad}")
        print(f"{path.name}: PASS at {cap['rate'] // 1_000_000} MS/s")
        report.append({"case": case, "path": path.relative_to(ROOT).as_posix(), "sha256": digest, "wire": wire})
        if control is None:
            altered = flip_final_nack(cap)
            decoded = measured_transfer(altered, cap["rate"])
            require(decoded["bytes_and_ack_bits"] == expected[:-1] + [[expected[-1][0], 0]],
                    "negative control must change only the last ACK bit in the decoded transcript")
            try:
                check_capture(altered, expected)
            except ValueError as error:
                control = {"name": "final-nack-replaced-by-ack", "capture": path.name, "reason": str(error)}
            else:
                raise ValueError("negative control passed the wire transcript check")
    print(f"Negative control: rejected {control['name']}")
    return report, control


def simulate_pair(image, profile, command):
    """Run a controller and peer on the two ideal open-drain jumpers."""
    pins = profile["controller_pins"]
    pairs = [1 << pins[line] | 1 << profile["target_pins"][line] for line in pins]
    transitions = []

    def wires(tick, out, oe):
        drives = oe & 0xFF
        require(not out & drives, f"active high drive on the open-drain fixture at tick {tick}")
        resolved = 0xFF ^ sum(pair for pair in pairs if pair & drives)
        levels = (resolved, drives)
        if not transitions or transitions[-1][1:] != levels:
            transitions.append((tick, *levels))
        return resolved

    machine = Machine(image, board=wires, record=False)
    machine.run(START_TICK, stop_when_idle=False)
    machine.host_rx_push(0, command)
    target = []
    reply = irq = None
    terminal_tick = None
    for _ in range(MAX_TICKS):
        machine.run(1, stop_when_idle=False)
        if (word := machine.host_tx_pop(1)) is not None:
            target.append(word)
        if (word := machine.host_tx_pop(0)) is not None:
            require(reply is None, "duplicate controller reply")
            reply = word
        ctx = machine.ctx[0]
        if ctx.irq_pending:
            irq = 0x100 | ctx.irq_code
        if terminal_tick is None and (reply is not None or irq is not None):
            terminal_tick = machine.now
        if terminal_tick is not None and machine.now >= terminal_tick + 200:
            break
    require(terminal_tick is not None, f"no terminal observation within {MAX_TICKS} ticks")
    return machine, {"outcome": {"reply": reply, "target": target, "irq": irq or 0},
                     "command_queued_at_tick": START_TICK, "terminal_observed_at_tick": terminal_tick,
                     "transitions_tick_resolved_uio_drive_enable": transitions}


def simulate(bundle, window, profile, case):
    """Check the historical pair image and its offline digital trace."""
    image = assemble(controller.limit_source(window, **bundle["target"]), base_dir=controller.FIRMWARE)
    machine, result = simulate_pair(image, profile, bundle["command"])
    pins = profile["controller_pins"]
    controller_mask = sum(1 << pin for pin in pins.values())
    transitions = result["transitions_tick_resolved_uio_drive_enable"]
    outcome = result["outcome"]
    require(outcome == profile["cases"][case], f"{case}: ISS outcome {outcome}")
    require(not machine.ff.valid, f"{case}: unexpected ISS hardware fault")
    for ctx, status, lead in bundle["cert"]:
        require(status == "CHECKED" and lead <= machine.ctx[ctx].min_lead < 0xFFFF,
                f"{case}: context {ctx} did not reproduce its certificate bound")
    require(not transitions[-1][2] & controller_mask, f"{case}: controller still driving after completion")
    if outcome["reply"] is not None:
        cap = {"rate": profile["controller_timing"]["CLK_KHZ"] * 1000}
        spans = zip(transitions, [entry[0] for entry in transitions[1:]] + [machine.now])
        levels = [value for (start, value, _), end in spans for _ in range(end - start)]
        for line, pin in pins.items():
            cap[line] = [(value >> pin) & 1 for value in levels]
        expected = [row for frame in profile["wire_frames"] for row in frame["bytes_and_ack_bits"]]
        result["digital_wire"] = check_capture(cap, expected)
    print(f"{case}: ISS PASS, terminal observation at tick {result['terminal_observed_at_tick']}")
    return result


def replay():
    profile = json.loads(PROFILE.read_bytes())
    evidence = ROOT / profile["evidence"]
    require(sha256((evidence / "chip.MANIFEST").read_bytes()) == profile["bench_manifest_sha256"],
            "FPGA build manifest differs from the recorded fixture")
    log = (evidence / "i2c-measured.log").read_text(encoding="utf-8").splitlines()
    saved = {name: digest for line in log[:3] for digest, name in [line.split()]}
    observations = {}
    for line in log:
        if not line.startswith(probe_bundles.OBS):
            continue
        row = json.loads(line.removeprefix(probe_bundles.OBS))["measured"]
        case = row["case"]
        require(case not in observations, f"duplicate bench observation for {case}")
        require(all(row[key] == expected for key, expected in profile["cases"][case].items()),
                f"{case}: archived bench outcome differs from the reference")
        require(not row["fault"] and row["uio"] & 0xCC == 0xCC, f"{case}: bench fault or non-idle bus")
        require(row["timing"] == profile["controller_timing"], f"{case}: bench timing changed")
        observations[case] = row
    require(observations.keys() == profile["cases"].keys(), "missing bench outcome")
    captures, control = replay_captures(evidence, profile, observations)
    window = emulate.window_from_console(probe_bundles.EMU_CONSOLE)
    cases = {}
    with tempfile.TemporaryDirectory(prefix="esc-i2c-reference-") as directory:
        out = Path(directory)
        probe_bundles.main(out, measured=True)
        for case in profile["cases"]:
            name = f"measured-{case}.json"
            raw = (out / name).read_bytes()
            digest = sha256(raw)
            require(digest == saved[name], f"{name}: regenerated bundle does not match the one used on the bench")
            bundle = json.loads(raw)
            require(bundle["command"] == profile["mailbox_command"], f"{case}: command changed")
            certified = [lead for _, _, lead in bundle["cert"]]
            observed = observations[case]["leads"]
            require(len(certified) == len(observed) and all(lead == bound <= actual < 0xFFFF
                    for lead, (actual, bound) in zip(certified, observed)), f"{case}: bench lead below certificate")
            cases[case] = {"bundle_sha256": digest, "certificate": bundle["cert"],
                           "bench_observation": observations[case], "iss": simulate(bundle, window, profile, case)}
    return {"profile_sha256": sha256(PROFILE.read_bytes()), "bench_rtl_revision": profile["bench_rtl_revision"],
            "bench_manifest_sha256": profile["bench_manifest_sha256"],
            "timebase_uncertainty_samples": profile["timebase_uncertainty_samples"],
            "captures": captures, "negative_control": control, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="also write compact replay evidence as JSON")
    args = parser.parse_args()
    try:
        result = replay()
    except (KeyError, OSError, ValueError) as error:
        parser.exit(1, f"I²C replay failed: {error}\n")
    if args.out:
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("I²C reference PASS: three exact bundles, four wire captures, three ISS outcomes, one rejecting control")


if __name__ == "__main__":
    main()
