#!/usr/bin/env python3
"""Exclusion audit (3.4, 2026-12-02): a dead-value check for a mutant that only changes what one
register is loaded with at one site.

A copy of the unit gets a shadow register REG_s that is written wherever REG is written,
with the same value (REG replaced by REG_s on the right-hand side), except at the mutated
line, where it takes the mutant's value. REG_s is then exactly the mutant's REG for as long
as every other register agrees, which holds as long as no read of REG sees REG != REG_s. The
check asserts that: whenever REG != REG_s, READ (the condition under which any non-check
logic reads REG, written out from the RTL) is false. Proved by k-induction, it shows the
mutant equals the original at every output, for all time.

    deadval.py SRC_IN SRC_OUT REG LINE VALUE READ
      LINE   the mutated line (1-based, in SRC_IN); its single write to REG gets VALUE in REG_s
      READ   a Verilog expression over the unit's signals

Every write to REG is printed, for review. Writes inside `ifdef blocks are refused: the check
blocks (FORMAL, ESC_LINE_CHECK, ...) never write a design register.
"""
import re
import sys

src_in, src_out, reg, line_no, value, read = sys.argv[1:7]
# optional: a file of extra check logic (an indirect read: a register loaded from REG in
# cycles where REG may differ gets its own dirty flag and read condition)
extra = open(sys.argv[7], encoding="utf-8").read().replace("\r", "") if len(sys.argv) > 7 else ""
line_no = int(line_no)
lines = open(src_in, encoding="utf-8").read().split("\n")
w = re.compile(r"(?<![\w.])" + re.escape(reg) + r"(\s*\[[^\]]*\])?\s*<=\s*([^;]+);")
use = re.compile(r"(?<![\w.])" + re.escape(reg) + r"(?!\w)")
decl = re.compile(r"^\s*reg\s*(\[[^\]]+\])?\s*([\w\s,]*?)\b" + re.escape(reg) + r"\b")
# the mutated write gives the shadow VALUE as written: a VALUE that reads REG would read the
# original's REG where the mutant reads its own, which is REG_s (review 3.4.1: write it so)
if line_no and use.search(value):
    sys.exit(f"VALUE reads {reg}: write it with {reg}_s, the mutant's own {reg}")

depth, out, n_w, hit, declared, cat_decl = [], [], 0, False, False, []
for i, ln in enumerate(lines, 1):
    s = ln.strip()
    if s.startswith("`ifdef") or s.startswith("`ifndef"):
        depth.append(s)
    elif s.startswith("`endif"):
        depth.pop()
    code = ln.split("//", 1)[0]
    # a write through a concatenation {A, REG} <= RHS (REG last, so its low bits): the shadow
    # takes the same RHS with REG -> REG_s, its A part going to a dummy (A itself keeps the
    # original's value: a difference in A is a read of REG, which READ must cover). Any other
    # concatenation shape is refused (unsound otherwise).
    cm = re.search(r"\{\s*(\w+)\s*,\s*" + re.escape(reg) + r"\s*\}\s*<=\s*([^;]+);", code)
    if cm:
        a, rhs = cm.group(1), cm.group(2)
        wd = next((re.match(r"^\s*reg\s*(\[[^\]]+\])", x).group(1) for x in lines
                   if re.match(r"^\s*reg\s*(\[[^\]]+\])?[^;]*\b" + re.escape(a) + r"\b", x)
                   and re.match(r"^\s*reg\s*(\[[^\]]+\])", x)), "")
        cat_decl.append(f"  reg {wd} xa_cat_{a};   // exclusion audit: the dummy beside {reg}_s")
        new = code.replace(cm.group(0), f"begin {cm.group(0)} {{xa_cat_{a}, {reg}_s}} <= "
                           f"{use.sub(reg + '_s', rhs)}; end")
        n_w += 1
        print(f"  write {i} (concatenation, A = {a} {wd}): {s}")
        out.append(new + (("//" + ln.split("//", 1)[1]) if "//" in ln else ""))
        continue
    if re.search(r"\{[^{}]*(?<![\w.])" + re.escape(reg) + r"(?!\w)[^{}]*\}\s*<=", code):
        sys.exit(f"line {i}: {reg} is written through a concatenation of another shape")
    if line_no == 0:          # the shadow is written by hand in the extra file
        out.append(ln)
        continue
    if not declared and decl.match(code) and ";" in code:
        m = decl.match(code)
        out.append(ln)
        out.append(f"  reg {m.group(1) or ''} {reg}_s;   // exclusion audit dead-value shadow")
        declared = True
        continue
    if w.search(code):
        guarded = [d for d in depth if "ESC_GREG_PLAIN" not in d and "ESC_CG_FORMAL" not in d]
        if guarded:
            sys.exit(f"line {i}: a write to {reg} inside {guarded}")

        def dup(m):
            global n_w, hit
            n_w += 1
            sel, rhs = m.group(1) or "", m.group(2)
            if i == line_no:
                hit = True
                if sel:
                    sys.exit("mutated write has a part select: not handled")
                return f"begin {reg} <= {rhs}; {reg}_s <= {value}; end"
            rhs_s = use.sub(reg + "_s", rhs)
            sel_s = use.sub(reg + "_s", sel)
            # begin/end: the pair must stay one statement under an unbraced if
            return f"begin {reg}{sel} <= {rhs}; {reg}_s{sel_s} <= {rhs_s}; end"

        new = w.sub(dup, code)
        print(f"  write {i}: {s}")
        if use.search(w.sub("", code)):
            print(f"  READ  {i} (beside a write): {s}")
        out.append(new + (("//" + ln.split("//", 1)[1]) if "//" in ln else ""))
        continue
    if use.search(code):
        where = "check" if any(("ESC_GREG_PLAIN" not in d and "ESC_CG_FORMAL" not in d) for d in depth) else "READ "
        print(f"  {where} {i}: {s}")
    out.append(ln)
if line_no != 0 and (not declared or not hit):
    sys.exit(f"declared={declared} mutated line hit={hit}")
if cat_decl:     # the dummies go right after the shadow's declaration
    k = next(i for i, x in enumerate(out) if "exclusion audit dead-value shadow" in x)
    out[k + 1:k + 1] = sorted(set(cat_decl))
# the check goes in its own file, xa_dead.vh beside SRC_OUT, so that its assertions can be
# told apart from the unit's own (by their src attribute) when those are assumed
end = max(i for i, x in enumerate(out) if x.strip().startswith("endmodule"))
out[end:end] = ["`ifdef XA_DEAD", '`include "xa_dead.vh"', "`endif"]
vh = (([f"  always @(*) if ({reg} != {reg}_s) assert (!({read}));"] if line_no else [])
      + extra.rstrip("\n").split("\n"))
import os
open(os.path.join(os.path.dirname(src_out) or ".", "xa_dead.vh"), "w", encoding="utf-8",
     newline="\n").write("\n".join(vh) + "\n")
open(src_out, "w", encoding="utf-8", newline="\n").write("\n".join(out))
print(f"{n_w} writes shadowed; check: {reg} != {reg}_s -> !({read})")
