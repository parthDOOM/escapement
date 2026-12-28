"""python spikes.py CAPTURES OUT: the replay's captures without spikes of 50 ns or less, the length an I2C Fast-mode input ignores (UM10204, tSP).

At 100 MS/s the recorder's own level flickers for up to 80 ns while a line rises through its threshold. Level changes 5 samples apart or
fewer are one edge, at the first of them."""
import json, sys
from pathlib import Path
N = 5

def clean(v):
    edges = [i for i in range(1, len(v)) if v[i] != v[i - 1]]; bursts = []
    for i in edges:
        if bursts and i - bursts[-1][-1] <= N: bursts[-1].append(i)
        else: bursts.append([i])
    out, at = [], 0
    level = v[0]
    for b in bursts:
        out += [level] * (b[0] - at); at, level = b[0], v[b[-1]]
    return out + [level] * (len(v) - at), len(edges), len(bursts), max((b[-1] - b[0] for b in bursts), default=0)

src, dst = map(Path, sys.argv[1:]); dst.mkdir(exist_ok=True)
for p in sorted(src.glob("*.json")):
    d = json.loads(p.read_text())
    if "capture" in d:
        for k in ("SCL", "SDA"):
            d["capture"][k], n, m, w = clean(d["capture"][k])
            print(f"{p.stem} {k}: {n} level changes, {m} edges, longest flicker {w * 10} ns")
    (dst / p.name).write_text(json.dumps(d), newline="\n")
