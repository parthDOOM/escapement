"""The puzzle chip on the bench (puzzlebench.py, README.md "The puzzle chip"): its two images,
the input sequences the Pico plays into it, and what the reference model says it must show.

    python fpga/tangprimer25k/puzzle_bundles.py OUT_DIR [--quick]     (bench.ps1 puzzle)
    python fpga/tangprimer25k/puzzle_bundles.py judge OUT_DIR CONSOLE.log

OUT_DIR (the Pico's puzzle/) gets, apart from bundles/ so that stage 5 never runs them:
    puzzle_chip.json         firmware/puzzle_chip.asm, the undriven net_589 taken as 0
    puzzle_chip_float1.json  the same with .equ puzzle_chip.FLOAT, 1: the control, which
                             must differ from the first on a touching board
    seqs.jsonl               one sequence a line: its name, the inputs of each clock period
                             (one digit, rst_n + 2 enable + 4 I) and, for each rising edge
                             after the first, O and success as three hex digits ("exp0"; and
                             "exp1" where net_589 = 1 changes them)

Each image carries make_bundle.py's words, tape and configuration, escert's verdict and
bound for each context, its FLOAT value and the rated clock (CLK_PERIOD, CLK_HIGH, CLK_LOW
in ticks), so the bench can refuse a run whose own clock was faster than the rating.

The sequences are stimuli.named_sequences()'s seventeen, the ones test_puzzle_chip.py runs
(the solution, every reply, gaps, short and long frames, resets mid-frame and mid-reply,
random activity), and the 96 of stimuli.suite with its `boards` at 40 (near misses, 40
count-correct touching boards, counter stress, random boards, raw activity, protocol
corners): 113 in all. --quick keeps four of the seventeen, for the tests.

`judge` reads the Pico's observations (its "puzzle-obs" console lines, which bench.ps1
keeps) and judges them again on the laptop, from the sequences alone: it runs
escmodels.starchip itself rather than trusting the expectations the Pico was given, and
requires the control.
"""
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "sw"))
sys.path.insert(0, str(ROOT / "sw" / "rp2350"))
sys.path.insert(0, str(ROOT / "test" / "puzzle"))
import make_bundle  # noqa: E402
from escasm import assemble_file  # noqa: E402
from escmodels.starchip import StarChip  # noqa: E402
from stimuli import named_sequences, suite  # noqa: E402

FW = ROOT / "firmware" / "puzzle_chip.asm"
IMAGES = {"puzzle_chip.json": 0, "puzzle_chip_float1.json": 1}
OBS = "puzzle-obs "            # puzzlebench.py's observation lines in its console log
QUICK = ("solution", "not_touch", "empty_sky", "reset_mid_reply")


def expected(seq, floating):
    """(O, success) just before each rising edge k >= 1, as StarChipDriver.expected gives it:
    the model after edge k - 1, or the reset values if rst_n is already low in period k."""
    m = StarChip(floating)
    after = [m.edge(*x) for x in seq]
    return [(0, 0) if seq[k][0] == 0 else after[k - 1] for k in range(1, len(seq))]


def encode_seq(seq):
    return "".join(str(r | e << 1 | i << 2) for r, e, i in seq)


def decode_seq(s):
    return [(int(c) & 1, int(c) >> 1 & 1, int(c) >> 2 & 1) for c in s]


def encode_exp(exp):
    return "".join("%02x%x" % (o, s) for o, s in exp)


def main(out: Path, quick: bool = False) -> None:
    out.mkdir(parents=True, exist_ok=True)
    sym = assemble_file(FW).symbols           # the rating is the same in both images
    rated = {"period": sym["CLK_PERIOD"], "high": sym["CLK_HIGH"], "low": sym["CLK_LOW"]}
    for fn, floating in IMAGES.items():
        b = make_bundle.bundle(FW, fn, {"FLOAT": 1} if floating else None)
        doc = {"name": fn, "floating": floating, "words": b["words"], "tape": b["tape"],
               "cfg": b["cfg"], "cert": b["cert"], "rated_ticks": rated}
        if [c[1] for c in b["cert"]] != ["CHECKED", "CHECKED"]:
            raise SystemExit(f"{fn}: escert {b['cert']}, not CHECKED for both contexts")
        (out / fn).write_text(json.dumps(doc))
        print(f"{fn:26s} FLOAT {floating}, {len(b['words'])} words, {len(b['tape'])} tape words, "
              f"escert {b['cert']}")
    seqs = named_sequences()
    if quick:
        seqs = [s for s in seqs if s[0] in QUICK]
    else:
        seqs += suite(random.Random(1), 40)
    edges = differ = 0
    with open(out / "seqs.jsonl", "w", newline="\n") as f:
        for name, seq in seqs:
            e0, e1 = expected(seq, 0), expected(seq, 1)
            line = {"name": name, "seq": encode_seq(seq), "exp0": encode_exp(e0)}
            if e1 != e0:
                line["exp1"] = encode_exp(e1)
                differ += 1
            f.write(json.dumps(line) + "\n")
            edges += len(seq)
    if not differ:
        raise SystemExit("no sequence tells the two net_589 values apart: the control would be empty")
    print(f"seqs.jsonl: {len(seqs)} sequences, {edges} clock periods; {differ} differ with "
          f"net_589 = 1; rated clock {rated} ticks")


def judge(d: Path, observed: Path) -> int:
    """Every observation against the model, recomputed here; 0 if all agree and the control
    holds, else 1."""
    floating = {fn: json.loads((d / fn).read_text())["floating"] for fn in IMAGES}
    # names repeat (the suite has many near_miss, random_board, raw ...): the bench plays the
    # lines in order, so its k-th observation of an image is the k-th line, whose name it must carry
    seqs = []
    for line in (d / "seqs.jsonl").read_text().splitlines():
        s = json.loads(line)
        seqs.append((s["name"], decode_seq(s["seq"])))
    runs = {fn: [] for fn in IMAGES}
    bad, control, timing = [], [], []
    for line in observed.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith(OBS):              # the bench's console: only its observations
            continue
        o = json.loads(line[len(OBS):])
        if "timing_us" in o:
            timing.append(o)
            continue
        fn, name, obs = o["image"], o["name"], o["obs"]
        k = len(runs[fn])
        runs[fn].append(name)
        if k >= len(seqs) or seqs[k][0] != name:
            bad.append(f"{fn}: observation {k + 1} is named {name!r}, line {k + 1} of seqs.jsonl "
                       f"{seqs[k][0] if k < len(seqs) else 'does not exist'!r}")
            continue
        seq = seqs[k][1]
        want = encode_exp(expected(seq, floating[fn]))
        if obs != want:
            j = next((i for i in range(0, min(len(obs), len(want)), 3) if obs[i:i + 3] != want[i:i + 3]),
                     min(len(obs), len(want)))
            bad.append(f"{fn} {name} (line {k + 1}): before edge {j // 3 + 1} the chip showed "
                       f"{obs[j:j + 3]!r}, the model {want[j:j + 3]!r}")
        other = encode_exp(expected(seq, 1 - floating[fn]))
        if other != want:
            control.append((fn, name, obs != other))
    missing = [f"{fn}: {len(seqs) - len(runs[fn])} lines not observed" for fn in IMAGES
               if len(runs[fn]) < len(seqs)]
    tells = [c for c in control if c[2]]
    print(f"judge: {sum(len(r) for r in runs.values())} runs of {len(seqs)} sequences on "
          f"{len(IMAGES)} images; {len(bad)} differ from the model; {len(missing)} images short")
    for t in timing:
        print(f"judge: {t['image']}: clock as played, shortest low {t['timing_us']['low']} us, "
              f"high {t['timing_us']['high']} us, period {t['timing_us']['period']} us")
    print(f"judge: control: {len(tells)} of {len(control)} runs where net_589's value changes "
          f"the reply show the image's own value, not the other")
    for x in bad[:10] + missing[:10]:
        print("judge:   " + x)
    ok = not bad and not missing and control and len(tells) == len(control)
    print("judge: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["judge"]:
        sys.exit(judge(Path(sys.argv[2]), Path(sys.argv[3])))
    main(Path(sys.argv[1]), quick="--quick" in sys.argv[2:])
