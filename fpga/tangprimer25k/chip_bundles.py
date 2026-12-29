#!/usr/bin/env python3
"""The Pico's files for chipbench.py: the translated chips, their input lists, and what the originals do on them.

    python chip_bundles.py OUT [--bugs] [--iverilog PATH] [--steps N] [--lists N]

For each chip OUT/NAME.json (program, configuration, timing, the digest of every list) and OUT/NAME.bin (the lists).
The digests are those of the netlist's model; with Icarus Verilog at hand its run of the authors' own source has to
give the same outputs. --bugs also writes OUT/NAME.bugs: translations of the original with one cell changed.
"""
import argparse
import copy
import json
import random
import re
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import islice
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CHIPS = REPO / "test" / "chips"
sys.path[:0] = [str(REPO / "sw"), str(CHIPS)]
from escmodels.rtlchip import differences, first_sample  # noqa: E402
from escrtl import compile_chip, image_of, load, original  # noqa: E402
from escrtl.model import Model  # noqa: E402
from chip_stimuli import LISTS, i2c_transfer  # noqa: E402

NAMES = ("hc595", "rc5", "spi_pwm", "i2c_regs")
STEPS, SKIP = 6000, 8                            # as in chipbench.py
RUN = 0                                          # ticks from RUN's rise to tick 0 of the run (test/chips/run.py measures it)
LAG = {"pins": 0, "pin": 1, "timer": 2}          # the pins read in step i show the outputs of step i - LAG
SETTLE = 4                                       # hc595: steps until the pull-ups have the released outputs
BIT = {**{f"A{i}": i + 8 if i else 0 for i in range(6)}, "A6": 17, "A7": 18, **{f"B{i}": i + 4 for i in range(5)}}   # a pin's place in a recorded word


def words_of(chip, seed: int, n: int) -> list[int]:
    """A list of test/chips/chip_stimuli.py as the bench can play it."""
    words = LISTS[chip.name](seed, n)
    if chip.clock == "pins":                     # one pin at a time: a clock and its data that change together are a race in any chip
        r, out = random.Random(seed), [words[0]]
        for w in words[1:]:
            bits = [b for b in range(5) if (out[-1] ^ w) >> b & 1]
            r.shuffle(bits)
            for b in bits:
                out.append(out[-1] ^ 1 << b)
        return out[:n]
    if chip.clock == "timer":                    # the GPIO pin is not driven, so it is high; one reset, at the start
        r = random.Random(seed)                  # the reset leaves the memory as it was: it is filled first
        words = [7] * 3 + [39] * 12 + i2c_transfer(0x70, [0, *(r.getrandbits(8) for _ in range(8))]) + words[3:]
        return ([w | 1 for w in words[:3]] + [w | 33 for w in words[3:]])[:n]
    return words


def to_bytes(chip, words: list[int]) -> bytes:
    """Bits 0 to 4 for the pins, bit 7 for a step nobody compares."""
    if chip.clock == "timer":
        return bytes(~w >> 1 & 15 for w in words)
    out, wait = [], 0
    for w in words:
        wait = SETTLE if chip.name == "hc595" and w & 16 and not (out and out[-1] & 16) else wait - 1
        out.append(w | (128 if wait > 0 else 0))
    return bytes(out)


def digest(chip, words: list[int], outputs: list[str], data: bytes) -> tuple[int, int]:
    """chipbench._digest of the recording that these outputs make."""
    outs = sorted({(b, p) for b, p, _, _ in chip.outputs}, reverse=True)
    od, lag, a, b = {x for x in chip.spec.get("open_drain", ())}, LAG[chip.clock], 0, 0
    line = {f"{k}{p}": i for i, (k, p) in chip.inputs.items()}
    for i in range(SKIP, len(words)):
        if data[i] < 128:
            x, s = 0, outputs[i - lag]
            for j, (bank, pin) in enumerate(outs):
                name, v, e = f"{bank}{pin}", s[2 * j], s[2 * j + 1]
                assert e != "x" and (v != "x" or e == "0"), f"{chip.name}: step {i - lag} is not defined"
                up = words[i] >> line[name] & 1 and e == "0" if name in od else e == "0" or v == "1"
                x |= bool(up) << BIT[name]
            a, b = (a * 251 + x) & 0x7FFFFF, (b * 113 + x) & 0x7FFFFF
    return a, b


def own() -> list[int]:
    """The step and the first step of originals.v, for the chip that has no clock pin."""
    text = (HERE / "originals.v").read_text(encoding="utf-8")
    return [int(re.search(rf"parameter integer {k} *= (\d+)", text)[1]) for k in ("PERIOD", "FIRST")]


def config(image) -> list[int]:
    i = image
    return [i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask, i.ctx_bank_mask, i.ctx_pair_mask,
            i.ctx_page_packed, i.ctx_span_mask, i.ctx_under_mask]


def used(image) -> list[int]:
    return list(image.words[:max(k + 1 for k, w in enumerate(image.words) if w)])


def timing(chip, image) -> dict:
    return {"period": image.symbols["PERIOD"], "first": RUN + first_sample(image) if chip.clock == "timer" else 0}


def bugs(name: str, lists: list[list[int]], want: list[list[str]], trials: int = 40, every: int = 1):
    """Every cell change of test/chips/run.py that still fits one program: the program, and the lists on which the Pico
    would see the changed netlist differ; or one change in `every`."""
    from escrtl import read_chip
    from run import changes
    kept = load(CHIPS / name)
    data = [to_bytes(kept, w) for w in lists]
    right = [digest(kept, *x) for x in zip(lists, want, data)]
    for what, d in islice(changes(copy.deepcopy(kept.source[0]), kept.cells), 0, None, every):
        try:
            chip = read_chip(d, kept.spec, name)
            shows = [digest(chip, w, run_model(chip, w), b) != r for w, b, r in zip(lists, data, right)]
            image = compile_chip(chip, trials=trials, two=False).image()
        except Exception:       # noqa: BLE001  (a change can make a loop, or a program that does not fit)
            continue
        yield {"what": what, "shows": shows, "words": used(image), "cfg": config(image), "tape": list(image.tape[:64]), **timing(chip, image)}


def run_model(chip, words: list[int]) -> list[str]:
    m = Model(chip)
    return [m.step(w) for w in words]


def one(name: str, out: Path, iverilog: str | None, steps: int, lists: int, with_bugs: bool) -> str:
    chip, said = load(CHIPS / name), []
    ws = [words_of(chip, 700 + k, steps) for k in range(lists)]
    want = [run_model(chip, w) for w in ws]
    if iverilog:
        for w, y in zip(ws, want):
            assert not differences(y, original.run(CHIPS / name, chip, original.ports_of(chip.source[0], chip.spec), w, iverilog)), name
    data = [to_bytes(chip, w) for w in ws]
    (out / f"{name}.bin").write_bytes(b"".join(data))
    d = {"kind": chip.clock, "sel": NAMES.index(name), "mask": sum(1 << BIT[f"{b}{p}"] for b, p, _, _ in chip.outputs), "lists": f"{name}.bin",
         "head": 15 + len(i2c_transfer(0x70, [0] * 9)) if chip.clock == "timer" else 4, "piece": 4000 if chip.clock == "timer" else 400, "release": 16 if name == "hc595" else 0, "settle": SETTLE,
         "digests": [digest(chip, w, y, b) for w, y, b in zip(ws, want, data)], **({"own": own()} if chip.clock == "timer" else {})}
    source = lambda n: (REPO / f"firmware/chips/{n}.asm").read_text(encoding="utf-8")      # noqa: E731
    images = {name: image_of(source(name))}
    if chip.clock == "timer":
        images[name + "_2"] = image_of(source(name + "_pair"), source(name + "_pair_2"))
    for n, image in images.items():
        text = json.dumps({**d, "words": used(image), "cfg": config(image), "tape": list(image.tape[:64]), **timing(chip, image)})
        (out / f"{n}.json").write_text(text, encoding="utf-8", newline="\n")
        said.append(f"{n}: {sum(w != 0 for w in image.words)} words, period {image.symbols['PERIOD']}, {lists} lists of {steps} steps"
                    f"{', as Icarus runs the source' if iverilog else ''}")
    if with_bugs:
        es = [json.dumps(e, separators=(",", ":")) for e in bugs(name, ws, want)]
        (out / f"{name}.bugs").write_text("\n".join(es) + "\n", encoding="utf-8", newline="\n")
        said.append(f"  {len(es)} changes")
    return "\n".join(said)


def write(out: Path, iverilog: str | None, steps: int = STEPS, lists: int = 4, with_bugs: bool = False, only: tuple = NAMES) -> None:
    out.mkdir(parents=True, exist_ok=True)
    a = (out, iverilog, steps, lists, with_bugs)
    if len(only) == 1:
        one(only[0], *a)
        return
    with ProcessPoolExecutor(len(only)) as pool:
        for f in [pool.submit(one, n, *a) for n in only]:
            print(f.result(), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(usage=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--bugs", action="store_true")
    ap.add_argument("--iverilog", default=shutil.which("iverilog"))
    ap.add_argument("--steps", type=int, default=STEPS)
    ap.add_argument("--lists", type=int, default=4)
    a = ap.parse_args()
    write(a.out, a.iverilog, a.steps, a.lists, a.bugs)
