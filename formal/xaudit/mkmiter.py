#!/usr/bin/env python3
"""Exclusion audit (3.4): build a unit miter, the original unit against one mutant of it.

    python3 formal/xaudit/mkmiter.py UNIT MUTANT_ID OUTDIR [--tree DIR] [--engine pdr|bmc] [--depth N]

UNIT names a template here (<module>_xm.v, see UNITS) whose top instantiates `<module>`
(the original, src/) and `<module>_m` (the mutant: the original with the mutant's line
replaced, as test/mutation/run_mutants.py applies it, and the module renamed). MUTANT_ID is
a generated mutant's id (test/mutation/generate.py), `none` (the original against itself,
a sanity check), or file=PATH (another version of the file, a canary). Writes OUTDIR with
the sources and xm.sby; formal/xaudit/xaudit.sh runs it.
"""
import argparse
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE_SUBS = ["esc_greg.v", "esc_ctx.v", "esc_pins.v", "esc_cap.v", "esc_mon.v", "esc_line.v"]
# unit -> (mutated file, module, other sources, defines)
UNITS = {
    "line": ("esc_line.v", "esc_line", ["esc_greg.v"], "-DESC_NO_CG"),
    # the same, reset in the first cycle only (esc_line_xm.v XM_RESET_ONCE): for scorr -l
    "line3": ("esc_line.v", "esc_line", ["esc_greg.v"], "-DESC_NO_CG -DXM_RESET_ONCE"),
    "host": ("escapement_host.v", "escapement_host", ["esc_greg.v"], "-DESC_NO_CG"),
    # the same miter, MISO compared outside READ_TAPE words sent unfetched (docs/12: undefined)
    "host_stale": ("escapement_host.v", "escapement_host", ["esc_greg.v"],
                   "-DESC_NO_CG -DESC_HOST_CHECK -DXM_STALE"),
    "core": ("esc_core.v", "esc_core", CORE_SUBS, "-DESC_NO_CG"),
    # a mutant in esc_line.v (the line unit, or esc_lpair around it) seen from the core
    "corel": ("esc_line.v", "esc_core", CORE_SUBS, "-DESC_NO_CG"),
    # escapement_host_const_4f254f37 (the host's dbg_ctx reset value) seen from the core: both
    # cores the original (MUTANT_ID none), the second's dbg_sel_ctx 1 until the host loads its selects
    "core_dbgctx": ("esc_core.v", "esc_core", CORE_SUBS, "-DESC_NO_CG -DXM_DBGCTX"),
    "cap": ("esc_cap.v", "esc_cap", ["esc_greg.v"], "-DESC_NO_CG"),
    "mon": ("esc_mon.v", "esc_mon", ["esc_greg.v"], "-DESC_NO_CG"),
    "ctx": ("esc_ctx.v", "esc_ctx", ["esc_greg.v"], "-DESC_NO_CG"),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("unit", choices=sorted(UNITS))
    ap.add_argument("mutant")
    ap.add_argument("out")
    ap.add_argument("--tree", default=str(HERE.parents[1]), help="repository root (src/, test/mutation/)")
    ap.add_argument("--engine", default="pdr", choices=("pdr", "bmc"))
    ap.add_argument("--depth", type=int, default=30)
    a = ap.parse_args()
    tree, out = Path(a.tree), Path(a.out)
    f, mod, others, defs = UNITS[a.unit]
    sys.path.insert(0, str(tree / "test" / "mutation"))
    import generate
    generate.SRC = tree / "src"
    if a.mutant == "none":
        new_text = (tree / "src" / f).read_text()
    elif a.mutant.startswith("file="):
        new_text = Path(a.mutant[5:]).read_text()
    else:
        m = {g.id: g for g in generate.generate()}[a.mutant]
        assert m.file == f, (m.file, f)
        lines = (tree / "src" / f).read_text().split("\n")
        assert lines[m.line - 1] == m.old, "the mutant's line moved"
        lines[m.line - 1] = m.new
        new_text = "\n".join(lines)
    if a.unit == "corel":          # the mutant core: the original one on the mutant's unit
        core = (tree / "src" / "esc_core.v").read_text()
        for m in ("esc_line", "esc_lpair"):
            new_text = re.sub(rf"\b{m}\b", f"{m}_m", new_text)
            core = re.sub(rf"\b{m}\b", f"{m}_m", core)
        new_text, f, others = core + "\n" + new_text, "esc_core.v", others
    elif f == "esc_line.v":        # the unit alone: without the pair's logic, which is also in its file
        new_text = re.sub(r"(?ms)^module esc_lpair\b.*?^endmodule\n", "", new_text)
    assert len(re.findall(rf"\bmodule\s+{mod}\b", new_text)) == 1
    new_text = re.sub(rf"\bmodule\s+{mod}\b", f"module {mod}_m", new_text)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copy(tree / "src" / f, out / f)
    (out / f"{mod}_m.v").write_text(new_text)
    for o in others:
        shutil.copy(tree / "src" / o, out / o)
    tmpl = HERE / f"{mod}_xm.v"
    shutil.copy(tmpl, out / tmpl.name)
    srcs = " ".join(others + [f, f"{mod}_m.v"])
    mode = "prove" if a.engine == "pdr" else "bmc"
    eng = "abc pdr" if a.engine == "pdr" else "smtbmc boolector"
    files = "\n".join(str(out / x) for x in others + [f, f"{mod}_m.v", tmpl.name])
    (out / "xm.sby").write_text(f"""[options]
mode {mode}
depth {a.depth}

[engines]
{eng}

[script]
read_verilog {defs} {srcs}
read -formal {defs} {tmpl.name}
prep -top {mod}_xm
flatten t:esc_cg
opt_clean

[files]
{files}
""")
    print("built", out)


if __name__ == "__main__":
    main()
