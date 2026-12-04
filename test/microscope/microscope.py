"""The non-interference microscope: which contexts can reach each flip-flop and latch of the
chip, measured on the gate netlist read back from the GDS and drawn where the cells sit.

One run of gatesim carries 64 copies of the chip (lanes). Lane 0 runs the workload below.
Each of lanes 1..60 runs it with the program of ONE context changed (15 lanes a context): a
random bit of one of that context's program words flipped, kept only if the host's reload
guard (eschost.live.plan_reload) accepts the changed program for that context. That guard
is the non-interference proof's scope made executable (formal/esc_ni_env.v, docs/04
"Live reload and non-interference"): the changed program certifies, it uses no unit another
context can reach, and it writes nothing another context reads. So lanes 1..60 differ from
lane 0 exactly as copy B of the proof differs from copy A, at the gate level and in the
layout's own netlist rather than the RTL.

Every cycle, each flip-flop and latch is compared with lane 0; a cell that ever differs in a
lane of context c is "reached" by c. The proof says context j's state, commits and pins are
the same whatever the others' programs are, so a cell that belongs to context j can be
reached by j only. Cells shared by design (the pipeline registers every context passes
through, the write registers of the latch banks, the global digest and first-fault record
the proof leaves out) can be reached by several.

The control, lanes 61..63: context 0 runs a program that writes tape word 1, which contexts 1
and 2 read. The reload guard must refuse it, and the microscope must see context 0 reach
cells of contexts 1 and 2. If it does not, the microscope cannot see a real channel and its
picture would mean nothing.

Two audits. Without names: context k's pin (uio k) may differ from lane 0 only in k's
lanes. With names (from the DEF, paired by placement, never used for the colouring): every
cell named as context k's own state (u_core.g_ctx[k], u_core.g_park[k]) must be reached by k
alone. The layout's netlist keeps the latches' names but not the flip-flops', so the second
audit covers the latch banks (every context's registers, timer, FIFO and mailboxes, D-40)
and the flip-flops are measured and drawn but not audited by name.

  python test/microscope/microscope.py EXTRACTED.json LIBERTY.lib DEF -o OUT_DIR [--cycles N]
"""

from __future__ import annotations

import argparse
import copy
import json
import random
import re
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "sw"))
sys.path.insert(0, str(REPO / "formal"))

from chip import Chip  # noqa: E402
from escasm import assemble, paged  # noqa: E402
from eschost.live import plan_reload  # noqa: E402
from gatesim import GateSim  # noqa: E402

FW = REPO / "firmware"
LANES, PER_CTX = 64, 15
CONTROL_LANES = range(1 + 4 * PER_CTX, LANES)       # 61, 62, 63

# One unchanged module per context, each in its own page, each on its own bank A pin.
MODULES = {
    0: ("uart_tx", {"CTX": 0, "PIN": 0}),
    1: ("ws2812_gen", {"CTX": 1, "PIN_D": 1}),
    2: ("dmx512_tx", {"CTX": 2, "PIN_TX": 2}),
    3: ("uart_tx", {"CTX": 3, "PIN": 3, "BAUD": 57600}),
}
# The tape: a three-LED WS2812 frame (word 0 the count, then GRB colours) that context 1
# sends and context 2 sends as DMX slots.
TAPE = [3, 0x00FF00, 0xFF0000, 0x0000FF]
# The control: context 0 writes tape word 1, which contexts 1 and 2 read.
INTRUDER = """
.entry 0, start
start:
    MOVI  r1, 0x5A5A
    MOVI  r3, 0
    STT   r1, r3, 1
    HALT
"""


def module(name, params) -> str:
    return "".join(f".equ {name}.{k}, {v}\n" for k, v in params.items()) + f'.include "{name}.asm"\n'


def workload():
    pages = {}
    for k, (name, params) in MODULES.items():
        src = module(name, params)
        if k == 1:
            src += "".join(f".tape {a}, {w}\n" for a, w in enumerate(TAPE))
        pages[k] = assemble(src, base_dir=FW)
    return paged(pages)


def with_page(image, k, words):
    new = copy.copy(image)
    new.words = list(image.words)
    new.words[256 * k:256 * (k + 1)] = words
    return new


def perturbations(image, rng, tries=4000):
    """{lane: (context, image)} for lanes 1..60: one bit of one word of the context's program
    flipped, accepted by the reload guard."""
    out, lane = {}, 1
    for k in range(4):
        page = image.words[256 * k:256 * (k + 1)]
        used = [i for i, w in enumerate(page) if w]
        got, n = 0, 0
        while got < PER_CTX:
            n += 1
            if n > tries:
                raise RuntimeError(f"context {k}: only {got} accepted changes in {tries} tries")
            i, b = rng.choice(used), rng.randrange(32)
            words = list(page)
            words[i] ^= 1 << b
            new = with_page(image, k, words)
            try:
                plan_reload(image, new, k)
            except ValueError:
                continue
            out[lane] = (k, new, (i, b))
            lane, got = lane + 1, got + 1
    return out


def intruder(image):
    src = INTRUDER
    words = assemble(src, base_dir=FW).words[:256]
    new = with_page(image, 0, words)
    try:
        plan_reload(image, new, 0)
    except ValueError as e:
        return new, str(e)
    raise AssertionError("the reload guard accepted the control program")


def run(extracted, liberty, cycles, seed=2026, log=print):
    ext = json.loads(Path(extracted).read_text())
    image = workload()
    rng = random.Random(seed)
    lanes = perturbations(image, rng)
    bad, refusal = intruder(image)
    log(f"workload: 4 contexts, {sum(1 for w in image.words if w)} program words; "
        f"{len(lanes)} accepted changes; control refused by the guard: {refusal}")
    sim = GateSim(ext, liberty, lanes=LANES)
    chip = Chip(sim)
    chip.reset()
    chip.load_config(image)
    chip.load_program(image)
    for lane, (k, new, _) in lanes.items():
        words = new.words[256 * k:256 * (k + 1)]
        for i, w in enumerate(words):
            if w != image.words[256 * k + i]:
                sim.sram("RM_IHPSG13_1P_1024x32_c2_bm_bist").load(256 * k + i, w, 1 << lane)
    for lane in CONTROL_LANES:
        for i in range(256):
            if bad.words[i] != image.words[i]:
                sim.sram("RM_IHPSG13_1P_1024x32_c2_bm_bist").load(i, bad.words[i], 1 << lane)
    chip.host.start()
    chip.strict = False                   # from here the lanes' answers may rightly differ
    M = sim.M
    cells = list(sim.state_cells.items())
    seen = {k: 0 for k, _ in cells}
    pins = [f"uio_out[{k}]" for k in range(4)]          # context k's pin is uio k (MODULES)
    pin_seen = {p: 0 for p in pins}
    v = sim.v
    t0 = time.time()

    def watch(c):
        for k, q in cells:
            x = v[q]
            d = x ^ (M if x & 1 else 0)
            if d:
                seen[k] |= d
        for p in pins:
            x = c.outs[p]
            pin_seen[p] |= x ^ (M if x & 1 else 0)
    chip.run(cycles, watch)
    log(f"ran {cycles} cycles x {LANES} lanes in {time.time() - t0:.0f} s; "
        f"status {chip.host.status()}")
    groups = {k: sum(1 << ln for ln, (c, _, _) in lanes.items() if c == k) for k in range(4)}
    ctl = sum(1 << ln for ln in CONTROL_LANES)

    def who(d):
        return {"ctx": [c for c in range(4) if d & groups[c]], "control": bool(d & ctl)}
    return {"image": image, "lanes": lanes, "reach": {k: who(d) for k, d in seen.items()},
            "pins": {p: who(d) for p, d in pin_seen.items()}, "sim": sim, "ext": ext,
            "refusal": refusal, "cycles": cycles}


# ---- the audits --------------------------------------------------------------------------

def names_by_cell(ext, def_path):
    from gds_netlist import read_def
    at = {(round(c["ll"][0] * 1000), round(c["ll"][1] * 1000)): k for k, c in enumerate(ext["cells"])}
    return {at[(x, y)]: name for name, (cell, x, y) in read_def(def_path).items() if (x, y) in at}


# A context's own state, by its sign-off name: its registers, timer, FIFO and mailboxes
# (g_ctx[k]), and the instruction word held while it waits (g_park[k], esc_core.v).
OWN_NAME = re.compile(r"u_core\.g_(?:ctx|park)\[(\d)\]\.")


def audit_names(reach, names):
    """(wrong, own, present, control_hits) over the cells named as a context's own state:
    wrong, those reached by another context's in-scope changes; own[j], those reached by j
    alone; present[j], how many such cells context j has at all; control_hits[j], those the
    control reached."""
    wrong, own, present, control_hits = [], Counter(), Counter(), Counter()
    for k, r in reach.items():
        m = OWN_NAME.search(names.get(k, ""))
        if not m:
            continue
        j = int(m.group(1))
        present[j] += 1
        if r["ctx"]:
            own[j] += r["ctx"] == [j]
            if r["ctx"] != [j]:
                wrong.append((names[k], r["ctx"]))
        if r["control"] and j != 0:
            control_hits[j] += 1
    return wrong, own, present, control_hits


def verdict(reach, pins, names) -> list:
    """The reasons the experiment fails; empty means PASS. Each check must also be able to
    fail for want of evidence: a context with no cells named as its own (the names no longer
    match the design), or none reached (the changes never exercised it), a pin its own
    context never changed, or a control that reached nothing, is a failure, not a pass."""
    why = []
    wrong, own, present, ctl = audit_names(reach, names)
    for name, who in wrong[:10]:
        why.append(f"{name}, named as a context's own, was reached by contexts {who}")
    for j in range(4):
        if not present[j]:
            why.append(f"no cell is named as context {j}'s own state ({OWN_NAME.pattern}): the "
                       f"design's names have changed, so the name audit would check nothing")
        elif not own[j]:
            why.append(f"none of context {j}'s {present[j]} named cells was reached: its changes "
                       f"never exercised its own state")
    for k in range(4):
        r = pins[f"uio_out[{k}]"]
        if r["ctx"] != [k]:
            why.append(f"context {k}'s pin uio_out[{k}] was reached by contexts {r['ctx']} "
                       f"(only {k} expected, and {k} required)")
    for j in (1, 2):
        if not ctl[j]:
            why.append(f"the control reached no cell of context {j}: the microscope did not see "
                       f"the tape channel")
    if not pins["uio_out[1]"]["control"]:
        why.append("the control did not change context 1's pin")
    return why


def groups_of(reach, names):
    """{(name group, contexts): cells}; anonymous cells (the flip-flops) grouped by cell type."""
    out = Counter()
    for k, r in reach.items():
        n = names.get(k, "")
        g = re.sub(r"\[\d+\]", "[k]", ".".join(n.split(".")[:3])) if not re.fullmatch(r"_\d+_", n) \
            else "flip-flops (no name in the layout's netlist)"
        out[(g, "".join(map(str, r["ctx"])) or "-")] += 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("extracted")
    ap.add_argument("liberty")
    ap.add_argument("def_")
    ap.add_argument("-o", "--out", default="microscope_out")
    ap.add_argument("--cycles", type=int, default=20000)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    res = run(args.extracted, args.liberty, args.cycles)
    names = names_by_cell(res["ext"], args.def_)
    wrong, own, present, ctl = audit_names(res["reach"], names)
    why = verdict(res["reach"], res["pins"], names)
    kinds = Counter("".join(map(str, r["ctx"])) or "-" for r in res["reach"].values())
    print("cells by the contexts that reach them:", dict(sorted(kinds.items())))
    for (g, who), n in sorted(groups_of(res["reach"], names).items()):
        print(f"  {g:48s} {who:5s} {n:5d}")
    print("cells named as a context's own:", dict(sorted(present.items())),
          "reached, by it alone:", dict(sorted(own.items())))
    print("pins: the contexts whose changes reached each:",
          {p: r["ctx"] for p, r in sorted(res["pins"].items())})
    print("control: context 0's tape write reaches cells of contexts 1, 2:", dict(sorted(ctl.items())),
          "and context 1's pin:", res["pins"]["uio_out[1]"]["control"])
    data = {"cycles": res["cycles"], "lanes": LANES, "per_ctx": PER_CTX,
            "changes": {ln: [k, i, b] for ln, (k, _, (i, b)) in res["lanes"].items()},
            "control_refusal": res["refusal"],
            "cells": [{"ll": res["ext"]["cells"][k]["ll"], "ref": res["ext"]["cells"][k]["ref"],
                       "ctx": r["ctx"], "control": r["control"], "name": names.get(k, "")}
                      for k, r in sorted(res["reach"].items())],
            "pins": res["pins"],
            "srams": [{"ref": c["ref"], "ll": c["ll"]} for c in res["ext"]["cells"]
                      if c["ref"].startswith("RM_IHPSG13")],
            "wrong": wrong, "own": own, "present": present, "control_hits": ctl,
            "verdict": why}
    (out / "microscope.json").write_text(json.dumps(data, indent=0))
    for w in why:
        print("  " + w)
    print("PASS" if not why else f"FAIL ({len(why)} reasons above)")
    return 0 if not why else 1

if __name__ == "__main__":
    sys.exit(main())
