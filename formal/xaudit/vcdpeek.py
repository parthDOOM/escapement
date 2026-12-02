#!/usr/bin/env python3
"""Print chosen signals of a VCD per time step: vcdpeek.py FILE sig1 sig2 ... (matched by the
last component of the hierarchical name, first match wins; a trailing * matches a prefix)."""
import sys

path, want = sys.argv[1], sys.argv[2:]
only = None                       # --scope NAME: only variables whose innermost scope is NAME
if want and want[0] == "--scope":
    only, want = want[1], want[2:]
ids, names, scope = {}, {}, []
vals, rows, t = {}, [], None
for line in open(path, encoding="utf-8", errors="replace"):
    p = line.split()
    if not p:
        continue
    if p[0] == "$scope":
        scope.append(p[2])
    elif p[0] == "$upscope":
        scope.pop()
    elif p[0] == "$var":
        code, name = p[3], p[4]
        if only is not None and (not scope or scope[-1] != only):
            continue
        for w in want:
            ok = name == w or (w.endswith("*") and name.startswith(w[:-1]))
            if ok and w not in names.values() and code not in ids:
                ids[code] = w if not w.endswith("*") else name
                names[code] = ids[code]
    elif p[0].startswith("#"):
        if t is not None:
            rows.append((t, dict(vals)))
        t = int(p[0][1:])
    elif p[0][0] in "01xz" and len(p) == 1:
        c = p[0][1:]
        if c in ids:
            vals[ids[c]] = p[0][0]
    elif p[0][0] == "b" and len(p) == 2:
        if p[1] in ids:
            b = p[0][1:]
            vals[ids[p[1]]] = hex(int(b, 2)) if set(b) <= {"0", "1"} else b
if t is not None:
    rows.append((t, dict(vals)))
cols = sorted(set(ids.values()))
print("t".ljust(6) + " ".join(c[:10].ljust(10) for c in cols))
for t, v in rows:
    print(str(t).ljust(6) + " ".join(str(v.get(c, "-"))[:10].ljust(10) for c in cols))
