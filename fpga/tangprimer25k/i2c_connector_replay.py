"""Prepare and judge the measured I2C timeout-boundary connector captures."""

import argparse
import json
import subprocess
from pathlib import Path
from uuid import uuid4

import probe_bundles
from escprobe import controller, emulate
from heldoutjudge import Analyser, Bench
from i2c_witness_bundle import digital_fixture
from probewitness import edges, measured_violations
from replay_measured_i2c import PROFILE, check_capture, require, sha256, simulate_pair

RATE = 100_000_000
CLOCK_HZ = 50_000_000
CHANNELS = {"GP2": "SDA", "GP3": "SCL"}
BRACKET = (
    ("unstretched", 0, 0, "complete"),
    ("below-guard", 5001, 4920, "complete"),
    ("envelope-edge", 5078, 4997, None),
    ("last-match", 5080, 4999, None),
    ("first-timeout", 5081, 5000, None),
    ("above-guard", 5161, 5080, "timeout"),
)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def judge_capture(cap, telemetry, expected_frame):
    scl, sda = cap["SCL"], cap["SDA"]
    rate = cap["rate"]
    require(len(scl) == len(sda) and bool(scl) and rate == RATE and
            set(scl) <= {0, 1} and set(sda) <= {0, 1}, "invalid two-channel capture")
    starts = [i for i in edges(sda, False) if scl[i] and scl[i - 1]]
    require(starts and scl[0] == sda[0] == scl[-1] == sda[-1] == 1,
            "capture must include START and idle wire at both ends")
    falls = [i for i in edges(scl, False) if i > starts[0]]
    rises = [i for i in edges(scl, True) if i > starts[0]]
    require(len(falls) >= 2 and len(rises) >= 2 and falls[0] < rises[0] < falls[1] < rises[1],
            "capture did not include the first two complete low intervals")
    require(sda[rises[0]] == 1, "wrong first address bit")
    require(not telemetry["fault"] and not telemetry["tripwires"] and telemetry["uio"] & 0xCC == 0xCC,
            "unexpected fault, proof tripwire or final pin state")
    require(len(telemetry["leads"]) == 2 and all(0 < bound <= lead < 0xFFFF
                                               for lead, bound in telemetry["leads"]),
            "observed lead below certificate")
    if telemetry["reply"] is not None:
        wire = check_capture(cap, expected_frame)
        bad = measured_violations("stretch", wire, telemetry)
        require(not bad, f"completed transaction failed the wire judge: {bad}")
        require(sda[rises[1]] == 0, "wrong second address bit")
        verdict = "complete"
    else:
        require(telemetry["irq"] == 0x1EE and telemetry["target"] == [] and
                len(starts) == 1 and len(falls) == len(rises) == 2,
                "wrong timeout telemetry or extra clocks after the held address bit")
        wire = None
        verdict = "timeout"
    sample_ns = 1_000_000_000 // rate
    return {"verdict": verdict, "second_clock_low_ns": (rises[1] - falls[1]) * sample_ns,
            "low_width_uncertainty_ns": sample_ns, "wire": wire}


def pair_capture(rows, end_tick, pins):
    # Two samples per ideal 20 ns cycle, for an offline check of the analyser judge.
    levels = []
    ends = [row[0] for row in rows[1:]] + [end_tick]
    for (start, value, _), end in zip(rows, ends):
        levels.extend([value] * (2 * (end - start)))
    return {"rate": RATE, **{line: [(value >> pin) & 1 for value in levels] for line, pin in pins.items()}}


def prepare(witness_path, out):
    raw = witness_path.read_bytes()
    image, scl, sda, _ = digital_fixture(json.loads(raw))
    profile = json.loads(PROFILE.read_bytes())
    pins = profile["controller_pins"]
    require((1 << pins["SCL"], 1 << pins["SDA"]) == (scl, sda), "witness pinout differs from the bench profile")
    window = emulate.window_from_console(probe_bundles.EMU_CONSOLE)
    timing = controller.timing(window, fast_mode=True)
    require(timing == profile["controller_timing"], "reference controller timing changed")
    expected_frame = [item for frame in profile["wire_frames"] for item in frame["bytes_and_ack_bits"]]
    records = []
    out.mkdir(parents=True, exist_ok=True)
    for name, target_delay, expected_hold, required in BRACKET:
        source = (f".equ i2c_limit_target.ADDRESS_RELEASE, {target_delay}\n" +
                  controller.limit_source(window, *controller.LIMIT_CASES["late-data"]))
        pair, certs = controller.checked_image(source)
        count = image.used_words
        require(pair.words[:count] == image.words[:count] and pair.entry_pcs[0] == image.entry_pcs[0] and
                pair.ctx_bank[0] == image.ctx_bank[0] and pair.ctx_pair[0] == image.ctx_pair[0] and
                pair.ctx_page[0] == image.ctx_page[0] and pair.ctx_span[0] == image.ctx_span[0] and
                all(pair.pin_owned[p] and pair.pin_owner[p] == 0 and pair.pin_od[p] for p in pins.values()),
                "paired program changed the certified controller")
        cert = [[c.ctx, c.status, int(c.min_lead)] for c in certs]
        command = profile["mailbox_command"]
        machine, result = simulate_pair(pair, profile, command)
        rows = result["transitions_tick_resolved_uio_drive_enable"]
        released = [row[0] for a, row in zip(rows, rows[1:]) if a[2] & scl and not row[2] & scl]
        rise = next(row[0] for row in rows if row[0] >= released[1] and row[1] & scl)
        require(rise - released[1] == expected_hold, f"{name}: digital SCL hold shifted")
        expect = "complete" if expected_hold <= 4999 else "timeout"
        if expect == "timeout":
            release_bound = result["terminal_observed_at_tick"] + 18
            output_enable = next(row[2] for row in reversed(rows) if row[0] <= release_bound)
            require(not output_enable & (scl | sda), f"{name}: controller missed its release bound")
        telemetry = dict(result["outcome"], fault=int(machine.ff.valid), tripwires=0, uio=rows[-1][1],
                         leads=[[machine.ctx[k].min_lead, lead] for k, _, lead in cert])
        digital = judge_capture(pair_capture(rows, machine.now, pins), telemetry, expected_frame)
        require(digital["verdict"] == expect, f"{name}: digital result shifted")
        digital["controller_scl_release_tick"] = released[1]
        digital["resolved_scl_rise_tick"] = rise
        digital["terminal_observed_at_tick"] = result["terminal_observed_at_tick"]

        filename = f"measured-boundary-{name}.json"
        cfg = [pair.ctx_enable_mask, pair.entry_pcs_packed, pair.pin_owned_mask, pair.pin_owner_packed,
               pair.pin_od_mask, pair.ctx_bank_mask, pair.ctx_pair_mask]
        write_json(out / filename, {"name": filename, "mode": "measured", "command": command,
                                    "words": pair.words[:pair.used_words], "tape": {}, "cfg": cfg,
                                    "cert": cert, "timing": timing, "source": window["source"]})
        records.append({"name": name, "file": filename, "sha256": sha256((out / filename).read_bytes()),
                        "target_release_delay_ticks": target_delay, "ideal_added_hold_ticks": expected_hold,
                        "required_bench_verdict": required, "digital": digital})
        print(f"{name}: {expected_hold} digital hold ticks, {digital['verdict']}, both contexts CHECKED")
    write_json(out / "connector-plan.json", {"witness_sha256": sha256(raw), "clock_hz": CLOCK_HZ,
                                            "sample_rate_hz": RATE, "analyser_channels": CHANNELS,
                                            "expected_frame": expected_frame, "cases": records})


def read_capture_set(plan, captures):
    results, mistakes = [], []
    baseline = None
    for row in plan["cases"]:
        path = captures / f"{row['name']}.json"
        raw = path.read_bytes()
        saved = json.loads(raw)
        result = judge_capture(saved["capture"], saved["telemetry"], plan["expected_frame"])
        if baseline is None:
            require(row["target_release_delay_ticks"] == 0, "connector plan must start with the unstretched case")
            baseline = result["second_clock_low_ns"]
        result["added_low_ns_from_unstretched"] = result["second_clock_low_ns"] - baseline
        result["added_low_uncertainty_ns"] = 2 * result["low_width_uncertainty_ns"]
        required = row["required_bench_verdict"]
        if required is not None and result["verdict"] != required:
            mistakes.append(f"{row['name']}: {result['verdict']} outside the required margin {required}")
        if results:
            previous = results[-1]
            tolerance = result["added_low_uncertainty_ns"]
            if result["second_clock_low_ns"] + tolerance < previous["second_clock_low_ns"]:
                mistakes.append(f"{row['name']}: second clock got shorter outside sample uncertainty")
        result.update(name=row["name"], capture_sha256=sha256(raw), ideal_added_hold_ticks=row["ideal_added_hold_ticks"])
        results.append(result)
        print(f"{row['name']}: {result['verdict']}, added low "
              f"{result['added_low_ns_from_unstretched']} ± {result['added_low_uncertainty_ns']} ns")
    return {"results": results, "violations": mistakes}


def load_plan(path):
    plan = json.loads(path.read_bytes())
    require(plan["sample_rate_hz"] == RATE and plan["clock_hz"] == CLOCK_HZ and
            plan["analyser_channels"] == CHANNELS, "unexpected connector plan timebase or channel map")
    actual = [(row["name"], row["target_release_delay_ticks"], row["ideal_added_hold_ticks"],
               row["required_bench_verdict"]) for row in plan["cases"]]
    require(actual == list(BRACKET) and
            all(row["file"] == f"measured-boundary-{row['name']}.json" for row in plan["cases"]),
            "connector plan bracket differs from the reference")
    return plan


def capture(plan_path, out, host, la_port, tc, arm):
    plan = load_plan(plan_path)
    out.mkdir(parents=True, exist_ok=True)
    bench, la = Bench(host), Analyser(tc, la_port, out, arm)
    remote = f"i2c-witness-{uuid4().hex[:10]}"
    bench.run("import os, json, hashlib, binascii\n"
              "def sha_file(path):\n"
              " h = hashlib.sha256()\n"
              " with open(path, 'rb') as f:\n"
              "  while True:\n"
              "   data = f.read(512)\n"
              "   if not data: break\n"
              "   h.update(data)\n"
              " return binascii.hexlify(h.digest()).decode()\n" + f"os.mkdir({remote!r})", resume=False)
    files = []
    try:
        for row in plan["cases"]:
            path = plan_path.parent / row["file"]
            require(sha256(path.read_bytes()) == row["sha256"], f"{path.name}: changed bundle")
            name = f"{remote}/{path.name}"
            files.append(name)
            # Use the existing mpremote host helper for on-device digest verification.
            cp = subprocess.run([bench.mp, "connect", bench.port, "resume", "fs", "cp", str(path), f":{name}"],
                                capture_output=True, text=True, timeout=60)
            require(cp.returncode == 0, f"could not stage {path.name}: {cp.stderr.strip()}")
            digest = bench.result(f"print(json.dumps(sha_file({name!r})))")
            require(digest == row["sha256"], f"staged bundle {path.name} differs")
        bench.run("import barepico, probebench\n"
                  "io = barepico.open_io(sys_hz=100_000_000)\n"
                  f"s = probebench.ProbeBench(io, d={remote!r}, f_chip=50_000_000)\n"
                  "s.setup()\ns.check_measured_wiring()")
        for row in plan["cases"]:
            settings = {"names": ["SDA", "SCL"], "rate": RATE, "pre": 1000, "post": 65000, "trig": (0, True)}
            code = (f"r = s.measured({'boundary-' + row['name']!r})\n"
                    "r['tripwires'] = s.host.tripwires()\nprint(json.dumps(r))")
            cap, telemetry = la.capture(settings, lambda: bench.result(code))
            write_json(out / f"{row['name']}.json", {"capture": {"rate": RATE, **cap}, "telemetry": telemetry})
    finally:
        bench.run("try:\n"
                  " if 's' in globals() and s.host is not None: s.host.stop()\n"
                  " if 'io' in globals(): io.uio_pullups()\n"
                  "finally:\n" +
                  f" for path in {files!r}:\n"
                  "  try: os.remove(path)\n"
                  "  except OSError: pass\n" +
                  f" os.rmdir({remote!r})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("witness", type=Path)
    prep.add_argument("out", type=Path)
    for action in ("capture", "judge"):
        cmd = commands.add_parser(action)
        cmd.add_argument("plan", type=Path)
        cmd.add_argument("out", type=Path)
        if action == "capture":
            cmd.add_argument("--host", required=True)
            cmd.add_argument("--la", required=True)
            cmd.add_argument("--tc", required=True)
            cmd.add_argument("--arm", type=float, default=2.0)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.witness, args.out)
        return
    if args.action == "capture":
        capture(args.plan, args.out, args.host, args.la, args.tc, args.arm)
    report = read_capture_set(load_plan(args.plan), args.out)
    write_json(args.out / "connector-result.json", report)
    require(not report["violations"], str(report["violations"]))


if __name__ == "__main__":
    main()
