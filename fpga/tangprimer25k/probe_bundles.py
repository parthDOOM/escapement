"""Probing a device (probebench.py, README.md): the trial programs and the emulator's images
for the Pico, and the laptop's second judgement of what the Pico saw.

    python fpga/tangprimer25k/probe_bundles.py OUT_DIR          (bench.ps1 probe)
    python fpga/tangprimer25k/probe_bundles.py judge CONSOLE.log

OUT_DIR (the Pico's probe/) gets one bundle per probed quantity, <mode>.json: the program
escprobe.i2c generates (words, tape, configuration), escert's verdict, and what the Pico
needs to read its trials (`bits`, and `offset`, the ticks a value v stands for less v).
It also gets six emulator images, emu-<mode>-<rule>.json (`emu_runs`): the probe on
context 0 and escprobe.emulate's target on context 1, built from the display's window as
the bench measured it (EMU_CONSOLE), as measured and with SCL high and data setup each
moved by EMU_MOVE ticks. A bundle is refused unless escert certifies every context.

`judge` reads the "probe-obs" lines of the bench's console and checks, from the trials
alone: no control address was ever acknowledged; the trials of one search agree with the
threshold it reported (every value at or above it accepted on every try, the value it
reports rejected never accepted); for the ground truth, that the two thresholds differ by
the difference set, to within one tick; and for the emulator, `emu_checks`. The thresholds
set and the chip's clock are read from each result (`set_ns`, `f_chip`), not assumed.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sw"))
from escasm import assemble  # noqa: E402
from escert import certify  # noqa: E402
from escprobe import controller, emulate, i2c  # noqa: E402

OBS = "probe-obs "
# the window the emulator stands for: the SSD1306 as the bench measured it at 50 MHz
EMU_CONSOLE = Path(__file__).resolve().parent / "results" / "2026-12-05-probe" / "probe-ssd1306-20261205-223214.log"
EMU_ADDR = 0x3D                 # the display keeps 0x3C on the same bus
EMU_MOVE = 10                   # the control: the same window with one minimum moved by this


def emu_runs(window: dict) -> list[tuple[str, dict, int | None]]:
    """(mode, window, the rule probed) for the bench's emulator runs: SCL low and data hold
    as measured (no rule: the part took the shortest the probe sends), SCL high and data
    setup as measured and moved by EMU_MOVE ticks."""
    runs = [(m, window, None) for m in ("low", "hold")]
    for m in ("high", "setup"):
        runs += [(m, window, window[m]), (m, dict(window, **{m: window[m] + EMU_MOVE}), window[m] + EMU_MOVE)]
    return runs


def main(out: Path, emu_console: Path = EMU_CONSOLE, measured: bool = False) -> None:
    out.mkdir(parents=True, exist_ok=True)
    window = emulate.window_from_console(emu_console)
    if measured:
        builds = []
        for case, (delay, release, rise_advance) in controller.LIMIT_CASES.items():
            img = assemble(controller.limit_source(window, delay, release, rise_advance),
                           base_dir=controller.FIRMWARE)
            builds.append(("measured", f"measured-{case}.json", img, {
                "command": controller.LIMIT_COMMAND,
                "timing": controller.timing(window, fast_mode=True),
                "target": {"delay": delay, "release": release, "rise_advance": rise_advance},
                "source": window["source"],
            }))
    else:
        builds = [(mode, f"{mode}.json", i2c.image(mode), {}) for mode in i2c.MODES]
        for mode, win, rule in emu_runs(window):
            name = f"emu-{mode}-{rule if rule else 'none'}.json"
            builds.append((mode, name, emulate.with_probe(mode, win, EMU_ADDR),
                           {"emu": {"addr": EMU_ADDR, "rule": rule, "f_chip": window["f_chip"],
                                    "window": {m: win[m] for m in emulate.RULES}, "source": window["source"]}}))
    for mode, name, img, extra in builds:
        certs = certify(img)
        if not certs or any(c.status != "CHECKED" for c in certs):
            raise SystemExit(f"{name}: escert {[str(c) for c in certs]}")
        used = [i for i, w in enumerate(img.words) if w]
        trial = {} if measured else {
            "bits": i2c.BITS, "offset": i2c.phase_ticks(mode, 0), "long": i2c.long_phase(),
        }
        doc = {"name": name, "mode": mode, **trial, **extra,
               "words": img.words[: max(used) + 1],
               "tape": {str(a): img.tape[a] for a in img.tape_used},
               "cfg": [img.ctx_enable_mask, img.entry_pcs_packed, img.pin_owned_mask,
                       img.pin_owner_packed, img.pin_od_mask, img.ctx_bank_mask, img.ctx_pair_mask],
               "cert": [[c.ctx, c.status, int(c.min_lead)] for c in certs]}
        (out / name).write_text(json.dumps(doc), newline="\n")
        print(f"{name}: {len(doc['words'])} words, escert {doc['cert']}")


def emu_checks(results: list[dict], say=print) -> list[str]:
    """The emulator runs' checks (results carrying `rule`), the same on the Pico and here:
    a quantity with no rule must be accepted down to the shortest the probe sends, and the
    two runs of a quantity, its window as measured and moved, must differ by the move, to
    within a tick. What the bench adds to the rule (its pads' rise, seen by the chip's own
    inputs) is reported, not judged."""
    bad, by_mode = [], {}
    for r in results:
        if "rule" not in r:
            continue
        if r["rule"] is None:
            if r["reason"] != "accepts lo":
                bad.append(f"emulator {r['mode']}, no rule: {r['ticks']} ticks ({r['reason'] or 'sharp'}), "
                           "not the shortest the probe sends")
        elif r["ticks"] is not None:
            by_mode.setdefault(r["mode"], []).append(r)
    for mode in ("high", "setup"):
        rs = sorted(by_mode.get(mode, []), key=lambda r: r["rule"])
        if len(rs) != 2:
            if any(r.get("mode") == mode and r.get("rule") for r in results):
                bad.append(f"emulator {mode}: a run found no threshold")
            continue
        got, want = rs[1]["ticks"] - rs[0]["ticks"], rs[1]["rule"] - rs[0]["rule"]
        say(f"emulator {mode}: rules {rs[0]['rule']} and {rs[1]['rule']} -> thresholds {rs[0]['ticks']} "
            f"and {rs[1]['ticks']}, {got} apart, set {want}; the bench adds {rs[0]['ticks'] - rs[0]['rule']}")
        if abs(got - want) > 1:
            bad.append(f"emulator {mode}: thresholds {got} ticks apart, set {want}")
    return bad


def judge(console: Path) -> int:
    searches, pending, measured = [], [], []
    for line in console.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if line.startswith(OBS):
            o = json.loads(line[len(OBS):])
            if "measured" in o:
                measured.append(o["measured"])
            elif "result" in o:
                searches.append((o["result"], pending))
                pending = []
            else:
                pending.append(o)
    results = [r for r, _ in searches]
    if measured:
        return judge_measured(measured)
    bad = []
    if pending:
        bad.append(f"{len(pending)} trials after the last result")
    for r, mine in searches:
        if any(t["addr"] == 0x55 and t["ack"] for t in mine):
            bad.append(f"{r['mode']}: the control address was acknowledged")
        if any(t["mode"] != r["mode"] or t["addr"] not in (r["addr"], 0x55) for t in mine):
            bad.append(f"{r['mode']}: trials of another search among its own")
        acc = {}
        for t in mine:
            if t["addr"] == r["addr"]:
                acc.setdefault(t["v"], []).append(t["ack"])
        th, below = r["threshold_v"], r["rejected_below_v"]
        if not acc:
            bad.append(f"{r['mode']} at 0x{r['addr']:02x}: a result with no trial of the device")
        if th is None and "rule" not in r:       # (the emulator's searches: emu_checks, below)
            bad.append(f"{r['mode']} at 0x{r['addr']:02x}: no threshold ({r['reason']})")
        if th is not None:
            wrong = [v for v, a in acc.items() if v >= th and not all(a)]
            if wrong:
                bad.append(f"{r['mode']} at 0x{r['addr']:02x}: values {sorted(wrong)[:5]} at or above the "
                           f"threshold {th} were not always accepted")
            if below is not None and any(acc.get(below, [True])):
                bad.append(f"{r['mode']}: value {below}, reported rejected, was accepted")
        print(f"judge: {r['mode']} at 0x{r['addr']:02x}: {len(mine)} trials, threshold "
              f"{r['ticks']} ticks ({r['ns']} ns), {'sharp' if r['sharp'] else r['reason']}")
    gt = [r for r in results if r["addr"] == 0x0C]
    if gt:
        if len(gt) != 2 or None in (gt[0]["ticks"], gt[1]["ticks"]):
            bad.append("the ground truth needs two thresholds found")
        elif None in (gt[0].get("set_ns"), gt[1].get("set_ns")) or gt[0].get("f_chip") != gt[1].get("f_chip"):
            bad.append("the ground truth's results do not say what was set (set_ns, f_chip)")
        else:
            want = (gt[0]["set_ns"] - gt[1]["set_ns"]) * gt[0]["f_chip"] // 1_000_000_000
            got = gt[0]["ticks"] - gt[1]["ticks"]
            print(f"judge: ground truth: thresholds {gt[0]['ticks']} and {gt[1]['ticks']} ticks, "
                  f"{got} apart, set {want} apart")
            if abs(got - want) > 1:
                bad.append(f"the ground truth's thresholds are {got} ticks apart, set {want}")
    bad += emu_checks(results, say=lambda x: print("judge: " + x))
    for b in bad:
        print("judge:   " + b)
    print("judge: " + ("PASS" if not bad and results else "FAIL"))
    return 0 if not bad and results else 1


def judge_measured(results: list[dict]) -> int:
    seen = [r["case"] for r in results]
    good = sorted(seen) == sorted(controller.LIMIT_CASES)
    for r in results:
        timeout = r["case"] == "timeout"
        expected = (None, [], 0x1EE) if timeout else (0xA5, [0x405A, 1], 0)
        good &= (r["reply"], r["target"], r["irq"]) == expected
        good &= not r["fault"] and len(r["leads"]) == 2
        good &= all(lead != 0xFFFF and lead >= bound for lead, bound in r["leads"])
        good &= r["uio"] & 0xCC == 0xCC
        print(f"judge {r['case']} {r}")
    print("judge: " + ("PASS" if good else "FAIL"))
    return 0 if good else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["judge"]:
        sys.exit(judge(Path(sys.argv[2])))
    main(Path(sys.argv[1]), measured="--measured" in sys.argv[2:])
