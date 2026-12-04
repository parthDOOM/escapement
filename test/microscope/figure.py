"""The microscope's picture: every flip-flop and latch at its place on the die, coloured by
the contexts that reached it (test/microscope/microscope.py), for the paper and the site.

    python test/microscope/figure.py OUT_DIR/microscope.json DEF [--pdf paper/fig/microscope.pdf]
                                     [--site site/public/data/microscope.json]

(a) In scope: a cell in one context's colour was reached by changes to that context's
    program only; dark grey, by changes to two or more contexts' programs; light grey, by
    none in this run.
(b) The control: the cells context 0 reached only through its tape write (reached in the
    control lanes, never in context 0's own lanes), in context 0's colour.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
# the site's print colours for the four contexts (site/src/styles.css, light theme)
CTX = ["#b07812", "#1f8579", "#6a55d0", "#c24a38"]
SHARED, NONE = "#3a3a3a", "#d4d4d4"
ROW = 3.78                                     # standard-cell row height (um)


def die_area(def_path):
    text = Path(def_path).read_text()
    units = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", text).group(1))
    xs = [int(v) / units for v in re.search(r"DIEAREA\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)",
                                            text).groups()]
    return xs


def macro_size(ref):
    lef = REPO / "macro" / ref / f"{ref}.lef"
    w, h = re.search(r"SIZE\s+([\d.]+)\s+BY\s+([\d.]+)", lef.read_text()).groups()
    return float(w), float(h)


def classify(cells):
    """(colour key per cell, counts): 0..3 a single context, 's' shared, '-' none."""
    keys = [str(c["ctx"][0]) if len(c["ctx"]) == 1 else ("s" if c["ctx"] else "-") for c in cells]
    return keys, Counter(keys)


def site_data(data, die):
    """A compact form for the site: die size, macros, and one row per cell [x, y, key, ctl]."""
    x0, y0 = die[0], die[1]
    keys, counts = classify(data["cells"])
    rows = [[round(c["ll"][0] - x0, 1), round(c["ll"][1] - y0, 1), k,
             int(c["control"] and 0 not in c["ctx"])] for c, k in zip(data["cells"], keys)]
    return {"die_um": [round(die[2] - die[0], 2), round(die[3] - die[1], 2)],
            "macros": [{"ref": m["ref"], "box": [round(m["ll"][0] - x0, 2), round(m["ll"][1] - y0, 2),
                                                 *macro_size(m["ref"])]} for m in data["srams"]],
            "cycles": data["cycles"], "lanes": data["lanes"], "per_ctx": data["per_ctx"],
            "counts": counts, "cells": rows}


def draw(data, die, out_pdf):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle

    keys, counts = classify(data["cells"])
    x0, y0, x1, y1 = die
    W, H = x1 - x0, y1 - y0
    fig, axes = plt.subplots(1, 2, figsize=(7.1, 7.1 * H / W / 2 + 0.45))
    colour = {str(k): CTX[k] for k in range(4)} | {"s": SHARED, "-": NONE}
    ctl = [c["control"] and 0 not in c["ctx"] for c in data["cells"]]
    for ax, panel in zip(axes, ("a", "b")):
        for m in data["srams"]:
            w, h = macro_size(m["ref"])
            ax.add_patch(Rectangle((m["ll"][0] - x0, m["ll"][1] - y0), w, h, facecolor="#ececec",
                                   edgecolor="#777777", lw=0.5))
            big = "1024" in m["ref"]
            ax.text(m["ll"][0] - x0 + w / 2, m["ll"][1] - y0 + h / 2,
                    "program store" if big else "tape", ha="center", va="center", fontsize=5.5,
                    color="#555555")
        order = ["-", "s", "0", "1", "2", "3"]
        for key in order:
            pts = [(c["ll"][0] - x0 + 1.0, c["ll"][1] - y0 + ROW / 2)
                   for c, k, t in zip(data["cells"], keys, ctl)
                   if (k == key if panel == "a" else (key == "-" and not t))]
            if panel == "b" and key == "0":
                pts = [(c["ll"][0] - x0 + 1.0, c["ll"][1] - y0 + ROW / 2)
                       for c, t in zip(data["cells"], ctl) if t]
            elif panel == "b" and key != "-":
                continue
            if pts:
                xs, ys = zip(*pts)
                ax.scatter(xs, ys, s=0.9 if key == "-" else 1.6, c=colour[key], marker="s",
                           linewidths=0, rasterized=True)
        ax.set_xlim(0, W)
        ax.set_ylim(0, H)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        for s in ax.spines.values():
            s.set_linewidth(0.5)
            s.set_color("#777777")
        ax.set_title({"a": "(a) changes inside the proof's scope",
                      "b": "(b) control: context 0 writes a tape word 1 and 2 read"}[panel],
                     fontsize=7, pad=3)
    mk = lambda col, label: Line2D([], [], marker="s", ls="", color=col, markersize=3.5, label=label)  # noqa: E731
    handles = [mk(CTX[k], f"context {k} only ({counts[str(k)]:,})") for k in range(4)]
    handles += [mk(SHARED, f"two or more contexts ({counts['s']:,})"),
                mk(NONE, f"not reached in this run ({counts['-']:,})")]
    n_ctl = sum(ctl)
    handles += [mk(CTX[0], f"(b) reached by context 0 through the tape only ({n_ctl:,})")]
    fig.legend(handles=handles, loc="lower center", ncol=4, fontsize=5.8, frameon=False,
               handletextpad=0.3, columnspacing=1.0, bbox_to_anchor=(0.5, -0.01))
    fig.subplots_adjust(left=0.01, right=0.99, top=0.93, bottom=0.16, wspace=0.03)
    fig.savefig(out_pdf, dpi=600, bbox_inches="tight", pad_inches=0.02)
    return counts, n_ctl


def numbers(data) -> list:
    """The figures the paper and docs/04 quote, from one run, in the order the text uses them."""
    cells = data["cells"]
    keys, counts = classify(cells)
    shared_named = sum(1 for c, k in zip(cells, keys) if k == "s" and not re.fullmatch(r"_\d+_", c["name"]))
    unreached_units = {g: sum(1 for c in cells if g in c["name"] and c["ctx"])
                       for g in ("u_core.u_mon.", "u_core.u_line.")}
    own, present, hits = (data.get(x, {}) for x in ("own", "present", "control_hits"))
    return [
        ("cycles", f"{data['cycles']:,}"),
        ("copies changing one context's program", f"{len(data['changes'])} ({data['per_ctx']} a context)"),
        ("flip-flops and latches", f"{len(cells):,}"),
        ("reached", f"{len(cells) - counts['-']:,}"),
        ("by one context only, contexts 0..3", ", ".join(str(counts[str(k)]) for k in range(4))),
        ("by two or more contexts", f"{counts['s']:,} ({shared_named} of them named, i.e. latches)"),
        ("not reached", f"{counts['-']:,}"),
        ("named own-state cells, each context", ", ".join(str(present.get(str(k), 0)) for k in range(4))),
        ("of them reached, by their own context alone", f"{sum(own.values())} ("
         + ", ".join(str(own.get(str(k), 0)) for k in range(4)) + ")"),
        ("monitor / line unit latches reached", f"{unreached_units['u_core.u_mon.']} / "
         f"{unreached_units['u_core.u_line.']}"),
        ("control: latches of contexts 1, 2", f"{hits.get('1', 0)}, {hits.get('2', 0)}"),
        ("control: context 1's pin changed", str(data["pins"]["uio_out[1]"]["control"])),
        ("panel (b): cells context 0 reached only through the tape", str(sum(
            1 for c in cells if c["control"] and 0 not in c["ctx"]))),
    ]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("data")
    ap.add_argument("def_")
    ap.add_argument("--pdf")
    ap.add_argument("--site")
    ap.add_argument("--numbers", action="store_true", help="print the figures the text quotes")
    args = ap.parse_args(argv)
    data = json.loads(Path(args.data).read_text())
    if data.get("verdict", ["no verdict in the data (an older microscope.py?)"]):
        print("figure.py: the run did not PASS, nothing drawn:", *data.get("verdict", ["no verdict"]),
              sep="\n  ", file=sys.stderr)
        return 1
    die = die_area(args.def_)
    if args.pdf:
        counts, n_ctl = draw(data, die, args.pdf)
        print(f"{args.pdf}: {dict(counts)}, control-only {n_ctl}")
    if args.site:
        Path(args.site).write_text(json.dumps(site_data(data, die), separators=(",", ":")))
        print(f"{args.site}: {Path(args.site).stat().st_size:,} bytes")
    if args.numbers:
        print("Quoted in paper/escapement.tex (Non-interference under a microscope, Fig. "
              "microscope) and docs/04-VERIFICATION.md (the section of that name); update by hand:")
        for k, v in numbers(data):
            print(f"  {k:58s} {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
