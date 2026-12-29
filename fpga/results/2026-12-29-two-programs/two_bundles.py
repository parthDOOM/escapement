#!/usr/bin/env python3
"""The Pico's files for twobench.py: the pairs as JSON, and what the simulated chip said of each single-bit change.

    python two_bundles.py [bits.txt]        # writes two/; bits.txt from `test/pairs/run.py bits --out DIR`"""
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "test" / "pairs"))
import run as T  # noqa: E402

OUT = HERE / "two"
OUT.mkdir(exist_ok=True)
a, b, slow = T.build(T.SRC["a"]), T.build(T.SRC["b"]), T.build(T.SLOW)
for name, (lead, under) in {"ab": (a, b), "ba": (b, a), "slow_ab": (slow, b), "slow_ba": (b, slow)}.items():
    i = T.with_understudy(lead, 1, under)
    cfg = [i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask, i.ctx_bank_mask, i.ctx_pair_mask,
           i.ctx_page_packed, i.ctx_span_mask, i.ctx_under_mask]
    (OUT / f"{name}.json").write_text(json.dumps({"words": i.words[:512], "cfg": cfg}), encoding="utf-8", newline="\n")
if len(sys.argv) > 1:                 # x: reaches the pin, c: crashes (C: with the flag up before), a dot: neither
    runs, out = defaultdict(dict), {}
    for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
        if "golden" not in line:
            name, *f = [x.strip() for x in line.split("|")]
            name, how = name.rsplit("/", 1)
            runs[name][how] = f
    for name, r in runs.items():
        k, i, bit = name.split(".")
        crash = "F" in r["alone"][2] + r["lead"][2] + r["under"][2]
        c = ("C" if r["lead"][1] == "flag 1" else "c") if crash else "x" if r["alone"][0] == "pins differ" else "."
        out.setdefault(k, {}).setdefault(int(i), ["?"] * 32)[int(bit)] = c
    (OUT / "classes.json").write_text(json.dumps({k: ["".join(v[i]) for i in range(len(v))] for k, v in sorted(out.items())}), encoding="utf-8", newline="\n")
