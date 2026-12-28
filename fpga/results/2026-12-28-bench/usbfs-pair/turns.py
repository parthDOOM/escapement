"""python turns.py RUNDIR...: the keyboard's replies on the wire, from the Pico's 48 MHz samples of D- and D+ (GP18, GP19): time from the end of the
host's packet (SE0 to J) to the start of the reply (J to K), in bit times of 12 Mbit/s"""
import collections, json, sys; sys.path.insert(0, "<repo>/sw")
from pathlib import Path
from escmodels import usb
LEVEL = [usb.SE0, usb.K, usb.J, "1"]
def look(p):
    lv = [v for w in p.read_bytes() for v in (w & 3, w >> 2 & 3, w >> 4 & 3, w >> 6 & 3)]
    for i in range(1, len(lv) - 1):
        if lv[i] in (0, 3) and {lv[i - 1], lv[i + 1]} == {1, 2}: lv[i] = lv[i - 1]
    rate = int(p.stem.rsplit("-", 1)[-1]); pk = [q for q in usb.decode([LEVEL[v] for v in lv], rate / 12, full_speed=True) if q.end > q.start and not q.error]; out = []
    for a, b in zip(pk, pk[1:]):
        want = {"IN": ("NAK", "DATA0", "DATA1", "STALL"), "DATA0": ("ACK",), "DATA1": ("ACK",)}.get(a.name, ())
        if b.name not in want or b.start - a.end > 20 * rate / 12: continue
        e = a.end
        while e < len(lv) and lv[e] == 0: e += 1
        while e > 0 and lv[e - 1] != 0: e -= 1                       # the first J after the SE0
        s = b.start
        while lv[s] != 1: s += 1
        while lv[s - 1] == 1: s -= 1
        out.append((a.name, b.name, (s - e) * 12 / rate))
    return collections.Counter(q.name for q in pk), out
tot = collections.defaultdict(collections.Counter)
for d in sys.argv[1:]:
    for p in sorted(Path(d).glob("trace-*.bin")):
        c, o = look(p)
        if "-v" in sys.argv or len(sys.argv) == 2: print(p.name, dict(c), [(a, b, round(t, 2)) for a, b, t in o][:6])
        for a, b, t in o: tot[(int(p.stem.rsplit("-", 1)[-1]), a, b)][round(t, 2)] += 1
for k, v in sorted(tot.items()): print(k, dict(sorted(v.items())))
