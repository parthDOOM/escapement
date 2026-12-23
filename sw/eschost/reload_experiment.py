"""Two packages, one replaced live: the ISS experiment for the package workflow.

    python -m eschost.reload_experiment --out reload.json      (sw/ on PYTHONPATH)

The I2C package (context 0, bank A) serves a schedule of register commands against the
contract oracle's peer, which makes an independent choice on every clock. The SPI package
(context 1, bank B) serves READ frames: mode 0 first, then, after a live reload in a gap
between frames, mode 3, and so on, four reloads at different tick phases. The same I2C
stimulus and the same SPI waveform run a second time with no reload. The I2C pin channels
(controller drive, peer drive, resolved level) and its mailbox replies must agree tick for
tick, and both runs must pass the I2C oracle; every SPI frame is judged by the SPI oracle
in the mode its package served at the time.

Then the refusals: an update whose words land in the I2C package's page, an update that
changes the deployment's pin configuration, an update asked for while an SPI frame is in
progress, and a stop that lands just after a frame began (the context is left stopped and
the report says so; the I2C service is checked again).
"""

from __future__ import annotations

import argparse
import json
import random
from dataclasses import replace
from pathlib import Path

from escasm import paged
from esciss import Machine

from esccontract import oracle as i2c_oracle
from esccontract import spi_oracle
from esccontract.oracle import Transaction

from .packages import ROOT, build, compose, live_reload

CLOCK = 50_000_000


def spi_schedule(c0, c3, rng, segments, start=400, frames_per_segment=3, gap=3_000):
    """Alternate mode-0 and mode-3 segments of READ frames with gaps for the reloads."""
    rows, judged, gaps = [], [], []
    now = start
    for s in range(segments):
        contract = c0 if s % 2 == 0 else c3
        frames = [spi_oracle.Frame(0x03, rng.randrange(256), rng.randrange(1, 3)) for _ in range(frames_per_segment)]
        choices = spi_oracle.edge_choices(contract, frames, rng)
        seg_rows, seg_frames, end = spi_oracle.waveform(contract, frames, choices, start=now)
        if not rows:
            rows.extend(seg_rows)
        else:
            rows.append((now - 200, seg_rows[0][1], 0, 1))      # SCK idle level for this mode, CS high
            rows.extend(r for r in seg_rows[1:])
        judged.append({"mode": contract.options["mode"], "frames": seg_frames, "contract": contract})
        gaps.append(end + 400)                                   # a reload may start here
        now = end + gap
    return rows, judged, gaps[:-1], now


def run(image, contracts, i2c_txs, i2c_queue, i2c_choices, spi_rows, tape, reloads=(), stop_hooks=None, until=None):
    i2c_contract, c0, c3 = contracts
    peer = i2c_oracle.Peer(i2c_contract, i2c_txs, i2c_choices)
    master = spi_oracle.Controller(c0, spi_rows, "B")
    m = Machine(image, board=peer, board_b=master.board_b, record=False)
    for a, v in enumerate(tape):
        m.tape[a] = v
    host = dict(zip(i2c_queue, (tx.command for tx in i2c_txs)))
    replies, irq, reports = [], None, []
    pending = sorted(reloads, key=lambda r: r["at"])
    while m.now < until:
        if m.now in host:
            m.host_rx_push(0, host[m.now])
        if pending and m.now >= pending[0]["at"]:
            r = pending.pop(0)
            hook = (stop_hooks or {}).get(r["at"])
            reports.append({**live_reload(m, r["running"], r["new"], r["package"], r["was"], on_stop=hook), "asked_at": r["at"],
                            "to": r["label"]})
            continue
        m.run(1, stop_when_idle=False)
        if irq is None and m.ctx[0].irq_pending:
            irq = [m.now, m.ctx[0].irq_code]
        if m.ctx[0].tx:
            replies.append([m.now, m.host_tx_pop(0)])
    obs = {"line_transitions": peer.trace, "replies": replies, "irq": irq, "fault": bool(m.ff.valid),
           "drive_high_ticks": peer.drive_high[:4], "end_tick": m.now, "queued_at": list(i2c_queue),
           "choices": i2c_choices, "transactions": [tx.__dict__ for tx in i2c_txs]}
    return m, obs, master.miso, reports


def judge_spi(judged, miso, tape, end):
    """Judge every frame together (MISO must be idle outside all data windows), then give
    each segment the violations that fall inside it. Any other (in a gap, where the reloads
    happen, or after the last frame) is reported in an entry of its own."""
    frames = [f for seg in judged for f in seg["frames"]]
    found = spi_oracle.judge(judged[0]["contract"], tape, {"miso": miso, "frames": frames, "fault": False, "end": end})
    release = judged[0]["contract"].ticks("controller.t_release")
    out, inside = [], []
    for seg in judged:
        lo, hi = seg["frames"][0]["cs_fall"], seg["frames"][-1]["cs_rise"] + release
        mine = [v for v in found if lo <= v["tick"] <= hi]
        inside += mine
        out.append({"mode": seg["mode"], "frames": len(seg["frames"]), "violations": mine[:3]})
    between = [v for v in found if v not in inside]
    if between:
        out.append({"between_segments": True, "frames": 0, "violations": between[:3]})
    return out


def experiment(seed=0):
    rng = random.Random(seed)
    i2c_pkg = build(ROOT / "packages/i2c-register-read.yaml")
    spi0 = build(ROOT / "packages/spi-memory-read-mode0.yaml")
    spi3 = build(ROOT / "packages/spi-memory-read-mode3.yaml")
    d0, checks = compose([i2c_pkg, spi0], CLOCK)
    d3, checks3 = compose([i2c_pkg, spi3], CLOCK)
    i2c_contract, c0, c3 = i2c_pkg.contract, spi0.contract, spi3.contract
    tape = [rng.randrange(256) for _ in range(256)]

    segments = 5
    spi_rows, judged, gaps, spi_end = spi_schedule(c0, c3, rng, segments)
    i2c_txs = [Transaction(rng.choice([0x42405A03, 0x42405A02, 0x42405A01]), rng.randrange(16), rng.randrange(256))
               for _ in range(12)]
    i2c_choices = i2c_oracle.random_choices(i2c_contract, i2c_txs, rng, long_holds=0.0)
    # One command at a time, as the contract assumes (mailbox space for each): a command takes
    # under 8,000 ticks here, so 12,000 apart with jitter keeps the host inside that assumption.
    i2c_queue = [300 + 12_000 * i + rng.randrange(4) for i in range(len(i2c_txs))]
    until = max(spi_end, i2c_queue[-1]) + 20_000
    images = [d0, d3]
    reloads = [{"at": g + phase, "running": images[i % 2], "new": images[(i + 1) % 2], "package": [spi0, spi3][(i + 1) % 2],
                "was": [spi0, spi3][i % 2],
                "label": f"mode {[0, 3][(i + 1) % 2]}"} for i, (g, phase) in enumerate(zip(gaps, (0, 1, 2, 3)))]
    contracts = (i2c_contract, c0, c3)
    _, with_reload, miso, reports = run(d0, contracts, i2c_txs, i2c_queue, i2c_choices, spi_rows, tape, reloads,
                                        until=until)
    _, without, miso_plain, _ = run(d0, contracts, i2c_txs, i2c_queue, i2c_choices, spi_rows, tape, until=until)
    i2c_same = (with_reload["line_transitions"] == without["line_transitions"] and
                with_reload["replies"] == without["replies"])
    result = {
        "deployment": {"mode0": checks, "mode3": checks3},
        "reloads": reports,
        "i2c": {"transactions": len(i2c_txs), "replies": len(with_reload["replies"]),
                "pin_transitions_compared": len(with_reload["line_transitions"]),
                "identical_with_and_without_reloads": i2c_same,
                "oracle_with_reloads": [v["rule"] for v in i2c_oracle.judge(i2c_contract, i2c_txs, with_reload)],
                "oracle_without": [v["rule"] for v in i2c_oracle.judge(i2c_contract, i2c_txs, without)]},
        "spi_segments_with_reloads": judge_spi(judged, miso, tape, until),
        "spi_segments_without_reloads": judge_spi(judged, miso_plain, tape, until),
    }

    # Refusals.
    refusals = {}
    words = list(i2c_pkg.image.words)
    spare = max(range(256), key=lambda a: (words[a] == 0, a))
    words[spare] = 0x01000000
    shared = paged({0: replace(i2c_pkg.image, words=words), 1: spi3.image})
    m = Machine(d0, record=False)
    m.run(2_000, stop_when_idle=False)
    refusals["update_covers_context_0_page"] = live_reload(m, d0, shared, spi3, spi0)
    moved = replace(d3, pin_owned=list(d3.pin_owned))
    moved.pin_owned[4] = True
    moved.pin_owner = list(d3.pin_owner)
    moved.pin_owner[4] = 1
    refusals["update_changes_pin_configuration"] = live_reload(m, d0, moved, spi3, spi0)
    # During a frame: ask while CS is low and the target is past its idle wait.
    busy_rows, busy_judged, _, busy_end = spi_schedule(c0, c3, random.Random(5), 1)
    mid = busy_judged[0]["frames"][0]["rises"][4]
    _, obs, _, reports_busy = run(d0, contracts, i2c_txs[:2], [300, 301], i2c_oracle.random_choices(i2c_contract, i2c_txs[:2], rng, 0.0),
                                  busy_rows, tape, [{"at": mid, "running": d0, "new": d3, "package": spi3, "was": spi0, "label": "mode 3"}],
                                  until=busy_end + 20_000)
    refusals["update_during_a_frame"] = reports_busy[0]
    # The race: checked at idle, and the frame begins before the stop lands.
    cs_fall = busy_judged[0]["frames"][0]["cs_fall"]

    def let_frame_start(machine):
        machine.run(cs_fall + 60 - machine.now, stop_when_idle=False)

    _, race_obs, _, race = run(d0, contracts, i2c_txs[:2], [300, 301], obs["choices"], busy_rows, tape,
                               [{"at": cs_fall - 30, "running": d0, "new": d3, "package": spi3, "was": spi0, "label": "mode 3"}],
                               stop_hooks={cs_fall - 30: let_frame_start}, until=busy_end + 20_000)
    refusals["stop_after_a_frame_began"] = race[0]
    refusals["i2c_after_the_race"] = [v["rule"] for v in i2c_oracle.judge(i2c_contract, i2c_txs[:2], race_obs)]
    result["refusals"] = refusals
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--seeds", type=int, default=1, help="run seeds seed .. seed + seeds - 1")
    args = parser.parse_args()
    results = [experiment(s) for s in range(args.seed, args.seed + args.seeds)]
    for s, r in zip(range(args.seed, args.seed + args.seeds), results):
        r["seed"] = s
        print(f"seed {s}: reloads {[x['outcome'] for x in r['reloads']]}, I2C identical "
              f"{r['i2c']['identical_with_and_without_reloads']} over {r['i2c']['pin_transitions_compared']} "
              f"transitions, SPI segments failing {sum(bool(x.get('violations')) for x in r['spi_segments_with_reloads'])}")
    result = results[0]
    text = json.dumps(results if args.seeds > 1 else result, indent=1, default=str) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps({"reloads": [(r["outcome"], r.get("words"), r["to"]) for r in result["reloads"]],
                      "i2c": result["i2c"], "spi": result["spi_segments_with_reloads"],
                      "spi_without": [s["violations"][:1] for s in result["spi_segments_without_reloads"]],
                      "refusals": {k: (v if isinstance(v, list) else v["outcome"] + ": " + v.get("reason", ""))
                                   for k, v in result["refusals"].items()}}, indent=1, default=str))


if __name__ == "__main__":
    main()
