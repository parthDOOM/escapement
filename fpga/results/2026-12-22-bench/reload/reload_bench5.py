"""Bench item 13: one package replaced live while the other runs, on the FPGA (22 December 2026).

    python reload_bench.py build                       (images, checks, plans; no hardware)
    python reload_bench.py run --host COM8 --la COM12 --tc TerminalCapture.exe

The deployment, at 50 MHz:
  context 0, page 0: the I2C controller esccontract compiles from contracts/i2c-measured-50mhz.yaml
                     (packages/i2c-register-read.yaml), SCL uio[2], SDA uio[3];
  context 1, page 1: the measured bench's target (fpga/tangprimer25k/i2c_limit_target.asm, the
                     late-data settings), paired, on uio[6] and uio[7], joined to SCL and SDA by
                     the two J6 bridges: the I2C package's peer, on the same chip;
  context 2, page 2: the SPI READ target compiled from contracts/spi-read-mode{0,3}-50mhz.yaml
                     with `context: 2` (the bench target needs context 1; the repository's contracts
                     are unchanged; copies are written beside this script), bank B.
Both deployments (SPI mode 0 and mode 3) must be escert CHECKED on every context, and
eschost.live.plan_reload must accept replacing context 2 in each direction. (The admission
kernel does not take paired contexts, so it is not part of this deployment's checks.)

The run: load mode 0 and a random tape (seed 7) with read-back; START; then four rounds of
  - one I2C register command, its SCL and SDA captured by the analyser (GP2 SCL, GP3 SDA);
  - three SPI READs by the Pico W as controller in the current mode, compared with the tape;
  - the SPI context at its quiescent point (PC in its idle block, FIFO empty), then
    host.reload (CTX_STOP, the differing words by WRITE_IMEM, CTX_START), timed on the Pico;
and a final command and READ. Judged: every I2C reply 0xA5 with the target's 0x405A report and
final NACK; every capture's SCL and SDA edges, counted from START, the same as the first
capture's to within one sample; every READ equal to the tape in the mode the SPI context runs;
no fault and no proof tripwire at the end. Each capture is judged by its bytes and the
contract's SCL minima (high 600, low 1,760, period 2,500 ns, less a sample); its edges from START
are compared with round 0's and recorded, and --no-reload runs the same rounds without reloads as
the control for that comparison (the peer, restarted before each command at an arbitrary tick,
answers at its own polling phase, and the controller re-anchors on every SCL rise). A reload lands between I2C transactions: the host
link takes milliseconds a frame and a transaction about 130 us, so the run shows that the I2C
package keeps its program, timing and pins across reloads of its neighbour, not a reload
during a transaction (the ISS experiment, eschost.reload_experiment, covers those phases).
"""

import argparse
import hashlib
import json
import random
import struct
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2] / "wt-i2c-contract"
TOOLS = REPO / "fpga" / "tangprimer25k"
sys.path[:0] = [str(REPO / "sw"), str(REPO / "sw" / "rp2350"), str(TOOLS)]

CLOCK = 50_000_000
# Attempt 5 (item 21): one generator for the whole tape. reload_bench.py built a new Random(7)
# for every byte, which made all 256 bytes 0xA5 (RUNLOG item 19, correction).
_rng = random.Random(7)
TAPE = [_rng.randrange(256) for _ in range(256)]
assert len(set(TAPE)) > 100
LATE_DATA = (35, 0, 13)                      # escprobe.controller.LIMIT_CASES["late-data"]


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build():
    import yaml
    from escasm import assemble, paged
    from escert import certify
    from esccontract import i2c, load, spi
    from eschost.live import plan_reload
    from eschost.packages import IDLE_BLOCK
    from escprobe import controller

    rec = {"clock_hz": CLOCK, "inputs": {}}
    i2c_contract = REPO / "contracts/i2c-measured-50mhz.yaml"
    built = i2c.compile_contract(load(i2c_contract))
    assert built.verdict == "PASS", built.reason
    rec["inputs"]["contracts/i2c-measured-50mhz.yaml"] = sha(i2c_contract)
    target = assemble("".join(f".equ i2c_limit_target.{k}, {v}\n" for k, v in
                              zip(("DELAY", "RELEASE", "RISE_ADVANCE"), LATE_DATA))
                      + '.include "../fpga/tangprimer25k/i2c_limit_target.asm"\n',
                      base_dir=controller.FIRMWARE, name="target.asm")
    rec["inputs"]["fpga/tangprimer25k/i2c_limit_target.asm"] = sha(TOOLS / "i2c_limit_target.asm")
    spi_images, idle = {}, {}
    for mode in (0, 3):
        src = REPO / f"contracts/spi-read-mode{mode}-50mhz.yaml"
        rec["inputs"][f"contracts/spi-read-mode{mode}-50mhz.yaml"] = sha(src)
        doc = yaml.safe_load(src.read_text(encoding="utf-8"))
        doc["context"] = 2
        copy = HERE / f"spi-read-mode{mode}-50mhz-ctx2.yaml"
        copy.write_text("# A copy of " + src.name + " with context 2 for the bench deployment (item 13).\n"
                        + yaml.safe_dump(doc, sort_keys=False), encoding="utf-8", newline="\n")
        r = spi.compile_contract(load(copy))
        assert r.verdict == "PASS", r.reason
        spi_images[mode] = r.image
        base = next(v for k, v in r.image.symbols.items() if k.split(".")[-1] == "idle")
        idle[mode] = list(range(base, base + IDLE_BLOCK))
    deploy = {m: paged({0: built.image, 1: target, 2: spi_images[m]}) for m in (0, 3)}
    for m, img in deploy.items():
        certs = certify(img)
        assert certs and all(c.status == "CHECKED" for c in certs), [str(c) for c in certs]
        rec[f"escert_mode{m}"] = [str(c).splitlines()[0] for c in certs]
        (HERE / f"deploy-mode{m}.json").write_text(json.dumps(img.to_json()), encoding="utf-8", newline="\n")
        rec[f"deploy-mode{m}.json"] = sha(HERE / f"deploy-mode{m}.json")
        cfg = [img.ctx_enable_mask, img.entry_pcs_packed, img.pin_owned_mask, img.pin_owner_packed,
               img.pin_od_mask, img.ctx_bank_mask, img.ctx_pair_mask, img.ctx_page_packed, img.ctx_span_mask]
        words = list(img.words[:768]) + [0] * (768 - len(img.words[:768]))
        (HERE / f"deploy-mode{m}.bin").write_bytes(struct.pack("<9I", *cfg) + struct.pack("<768I", *words))
        rec[f"deploy-mode{m}.bin"] = {"sha256": sha(HERE / f"deploy-mode{m}.bin"), "cfg": cfg}
        assert not any(img.words[768:]), "a deployment word past page 2"
    rec["runs_0_to_3"] = plan_reload(deploy[0], deploy[3], 2)
    rec["runs_3_to_0"] = plan_reload(deploy[3], deploy[0], 2)
    rec["idle_pcs"] = idle
    rec["words_0_to_3"] = sum(len(w) for _, w in rec["runs_0_to_3"])
    rec["words_3_to_0"] = sum(len(w) for _, w in rec["runs_3_to_0"])
    (HERE / "plan.json").write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"built: escert mode 0 {rec['escert_mode0']}; mode 3 {rec['escert_mode3']}")
    print(f"plan_reload accepts context 2 both ways: {rec['words_0_to_3']} and {rec['words_3_to_0']} words "
          f"in {len(rec['runs_0_to_3'])} and {len(rec['runs_3_to_0'])} runs; idle PCs {idle}")
    return rec


def edges_from_start(cap):
    from probewitness import edges
    scl, sda = cap["SCL"], cap["SDA"]
    starts = [i for i in edges(sda, False) if scl[i] and scl[i - 1]]
    s0 = starts[0]
    return {"SCL": [i - s0 for i in edges(scl, False) + edges(scl, True) if i >= s0],
            "SDA": [i - s0 for i in edges(sda, False) + edges(sda, True) if i >= s0]}


def same_edges(a, b, tol=1):
    return all(len(a[k]) == len(b[k]) and all(abs(x - y) <= tol for x, y in zip(sorted(a[k]), sorted(b[k])))
               for k in ("SCL", "SDA"))


def run(a):
    from heldoutjudge import Analyser, Bench
    from probewitness import edges, measured_transfer

    def starts_of(cap):
        return [j for j in edges(cap["SDA"], False) if cap["SCL"][j] and cap["SCL"][j - 1]][0]

    plan = json.loads((HERE / "plan.json").read_text())
    tag = ("-noreload" if a.no_reload else "") + "-5"
    out = HERE / ("captures" + tag)
    out.mkdir(exist_ok=True)
    log = []

    def say(t):
        line = f"{time.strftime('%H:%M:%S')} {t}"
        print(line, flush=True)
        log.append(line)

    bench, la = Bench(a.host), Analyser(a.tc, a.la, out, a.arm)
    for f in ("reloadhost.py", "deploy-mode0.bin"):
        subprocess.run([bench.mp, "connect", a.host, "fs", "--no-verbose", "cp", str(HERE / f), f":{f}"], check=True)
    got = bench.run("import hashlib, binascii\nfor f in ('reloadhost.py', 'deploy-mode0.bin'):\n"
                    " h = hashlib.sha256()\n with open(f, 'rb') as x: h.update(x.read())\n"
                    " print(f, binascii.hexlify(h.digest()).decode())", resume=False)
    for f in ("reloadhost.py", "deploy-mode0.bin"):
        assert f"{f} {sha(HERE / f)}" in got, f"{f} differs on the Pico: {got}"
    say("reloadhost.py and deploy-mode0.bin verified on the Pico by SHA-256")
    say("setup: " + bench.run("import gc, json, reloadhost\nr = reloadhost.R()\nprint(json.dumps(r.setup()))",
                              resume=False).strip())
    n, ok = bench.result(f"print(json.dumps(r.load('deploy-mode0.bin', {TAPE})))")
    say(f"loaded mode 0 deployment: {n} words read back; tape read back {'equal' if ok else 'DIFFERENT'}")
    bad = [] if ok else ["tape read-back"]
    bench.run("r.h.start()")
    rate = 50_000_000
    cap_plan = {"names": ["SCL", "SDA"], "rate": rate, "pre": 1000, "post": rate * 15 // 10_000, "trig": (1, True)}
    rec = {"rounds": [], "plan_sha256": sha(HERE / "plan.json")}
    first = None
    mode = 0
    rng = random.Random(22)
    for rnd in range(5):
        r = {"round": rnd, "mode": mode}
        time.sleep(0.2)
        cap, (reply, target, irq) = la.capture(cap_plan, lambda: bench.result("print(json.dumps(r.i2c()))"))
        (out / f"i2c-{rnd}.json").write_text(json.dumps({"rate": rate, **cap}), newline="\n")
        wire = measured_transfer(cap, rate)
        e = edges_from_start(cap)
        first = first or e
        same = same_edges(first, e)
        r.update(reply=reply, target=target, irq=irq, wire_bytes=wire.get("bytes_and_ack_bits"),
                 edges=(len(e["SCL"]), len(e["SDA"])), same_as_first=same)
        good = reply == 0xA5 and target == [0x405A, 1] and irq == 0
        say(f"round {rnd} (SPI mode {mode}): I2C reply {hex(reply) if reply is not None else None}, target "
            f"{[hex(w) for w in target]}, IRQ {irq}; wire {wire.get('bytes_and_ack_bits')}; "
            f"{len(e['SCL'])} SCL and {len(e['SDA'])} SDA edges from START, "
            f"{'the same as round 0 to within a sample' if same else 'DIFFERENT from round 0'}")
        if not good:
            bad.append(f"round {rnd}: I2C outcome {reply}, {target}, {irq}")
        scl_stops = [j for j in edges(cap["SDA"], True) if cap["SCL"][j] and cap["SCL"][j - 1]]
        r["wire_min_phase_ns"] = wire.get("min_phase_ns")
        r["start_to_stop_ns"] = (scl_stops[-1] - starts_of(cap)) * 1e9 / rate if scl_stops else None
        mp = wire.get("min_phase_ns") or {}
        for phase, limit in (("high", 600), ("low", 1760), ("period", 2500)):
            if mp.get(phase, 0) - 1e9 / rate < limit:
                bad.append(f"round {rnd}: SCL {phase} {mp.get(phase)} ns does not establish the contract's {limit} ns")
        if wire.get("bytes_and_ack_bits") != [[132, 0], [64, 0], [90, 0], [133, 0], [165, 1]]:
            bad.append(f"round {rnd}: wire bytes {wire.get('bytes_and_ack_bits')}")
        reads = []
        for addr in (rng.randrange(256), rng.randrange(256), 0xFE):
            got = bench.result(f"print(json.dumps(r.spi_read({mode}, {addr}, 2)))")
            want = [TAPE[addr], TAPE[(addr + 1) % 256]]
            reads.append({"addr": addr, "got": got, "want": want})
            if got != want:
                bad.append(f"round {rnd}: SPI mode {mode} READ {addr:#04x} gave {got}, the tape {want}")
        other = bench.result(f"print(json.dumps(r.spi_read({3 - mode}, 0x10, 2)))")
        r.update(spi_reads=reads, cross_mode_read={"mode": 3 - mode, "got": other, "want": TAPE[0x10:0x12]})
        say(f"round {rnd}: SPI READs in mode {mode}: {sum(x['got'] == x['want'] for x in reads)} of 3 equal the "
            f"tape; a READ in mode {3 - mode} (for the record) gave {other}, the tape {TAPE[0x10:0x12]}")
        if rnd == 4 or a.no_reload:
            rec["rounds"].append(r)
            if rnd == 4:
                break
            continue
        pc, state, fifo = bench.result("print(json.dumps(r.where(2)))")
        quiet = (pc & 0xFF) in plan["idle_pcs"][str(mode)] and fifo == 0
        runs = plan["runs_0_to_3"] if mode == 0 else plan["runs_3_to_0"]
        r["before_reload"] = {"pc": pc, "state": state, "fifo": fifo, "quiescent": quiet}
        if not quiet:
            bad.append(f"round {rnd}: SPI context not quiescent (PC {pc}, FIFO {fifo})")
            rec["rounds"].append(r)
            break
        dt, st = bench.result(f"print(json.dumps(r.reload({json.dumps(runs)})))")
        mode = 3 - mode
        r["reload"] = {"to_mode": mode, "us": dt, "words": sum(len(w) for _, w in runs), "status": st}
        say(f"round {rnd}: SPI context at its idle wait (PC {pc}, FIFO {fifo}); reloaded to mode {mode}: "
            f"{r['reload']['words']} words in {dt} us over the host link; status {st}")
        if st.get("host_err") or st.get("fault"):
            bad.append(f"round {rnd}: status after reload {st}")
        rec["rounds"].append(r)
    ff, tw, st, where = bench.result("print(json.dumps(r.finish()))")
    rec["final"] = {"first_fault": ff, "tripwires": tw, "status": st, "contexts": where}
    say(f"end: first fault {ff:#x}, tripwires {tw:#x}, status {st}, contexts (PC, state, FIFO) {where}")
    if ff or tw:
        bad.append(f"first fault {ff:#x}, tripwires {tw:#x}")
    rec["pass"] = not bad
    rec["problems"] = bad
    rec["log"] = log
    (HERE / f"result{tag}.json").write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8", newline="\n")
    say("reload bench: " + ("PASS" if not bad else "FAIL: " + "; ".join(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("build", "run"))
    ap.add_argument("--host")
    ap.add_argument("--la")
    ap.add_argument("--tc")
    ap.add_argument("--arm", type=float, default=2.0)
    ap.add_argument("--no-reload", action="store_true", help="the control: the same rounds, no reload")
    a = ap.parse_args()
    if a.command == "build":
        build()
    else:
        sys.exit(run(a))
