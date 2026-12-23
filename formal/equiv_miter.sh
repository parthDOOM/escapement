# Shared sequential miter for the ASIC and FPGA equivalence runs.
# prove DIR: the miter of DIR/gold.il and DIR/gate.il (modules gold and gate, same ports), then
# dprove. The reset (rst_n, and the cut rst_n_s) is held for the first three steps and
# outputs are compared from the fifth on (a register the netlist stores inverted only matches
# its RTL twin once reset has been seen). The clock toggles every step; reset and all other
# inputs are free afterwards.
# Every step's failure is prove's: callers write `if prove DIR`, and inside an `if` bash ignores
# set -e, so each step returns by itself, and nothing an earlier run left can be read.
prove() {
  cd "$1" || return 1
  rm -f miter.v miter.aig aig.log aig.err dprove.log
  python3 - <<'EOF' || { echo "prove: no miter of $1's gold.il and gate.il" >&2; return 1; }
import re
def ports(path, top):
    text = open(path).read()
    body = text[text.index(f"module \\{top}\n"):]          # the top module only, not the
    body = body[:body.index("\nend\n")]                     # SRAM blackbox's definition
    return [(m.group(3), int(m.group(1) or 1), m.group(2)) for m in
            re.finditer(r"^\s*wire (?:width (\d+) )?(input|output) \d+ \\(\S+)$", body, re.M)]
g, t = ports("gold.il", "gold"), ports("gate.il", "gate")
assert sorted(g) == sorted(t), set(g) ^ set(t)
ins = [p for p in g if p[2] == "input"]
outs = [p for p in g if p[2] == "output"]
esc = lambda n: "\\" + n + " "
L = ["module top("]
L += [f"  input wire [{w-1}:0] {esc(n)}," for n, w, _ in ins]
L += ["  output wire bad);",
      "  reg [2:0] steps = 3'd0;",
      "  always @($global_clock) if (steps != 3'd7) steps <= steps + 3'd1;",
      "  reg clk_r = 1'b0;",
      "  always @($global_clock) clk_r <= ~clk_r;",
      "  wire in_reset = (steps < 3'd3);",
      "  wire compare = (steps > 3'd3);"]
for n, w, _ in outs:
    L += [f"  wire [{w-1}:0] {esc('g.' + n)}, {esc('t.' + n)};"]
def conns(pfx):
    c = []
    for n, w, _ in ins:
        if n == "clk":
            src = "clk_r"
        elif n in ("rst_n", "rst_n_s"):       # the pin and the cut synchroniser output
            src = "(" + esc(n) + "& ~in_reset)"
        else:
            src = esc(n)
        c.append(f"    .{esc(n)}({src})")
    for n, w, _ in outs:
        c.append(f"    .{esc(n)}({esc(pfx + n)})")
    return ",\n".join(c)
L += ["  gold u_gold (", conns("g."), "  );", "  gate u_gate (", conns("t."), "  );"]
diff = " | ".join(f"({esc('g.' + n)} != {esc('t.' + n)})" for n, w, _ in outs)
L += [f"  assign bad = compare & ({diff});", "endmodule"]
open("miter.v", "w").write("\n".join(L) + "\n")
bits = sum(w for n, w, _ in outs)
print(f"miter: {len(outs)} outputs ({bits} bits) compared")
EOF
  yosys -q -l aig.log -p "
read_rtlil gold.il
read_rtlil gate.il
read_verilog -formal miter.v
hierarchy -top top
proc; flatten
clk2fflogic
setundef -undriven -anyseq
setundef -zero -init
opt -fast; techmap; opt -fast
dffunmap
abc -g AND; aigmap; opt_clean
write_aiger -zinit miter.aig" 2>aig.err || { echo "prove: yosys failed on the miter:" >&2; tail -5 aig.err >&2; return 1; }
  [ -s miter.aig ] || { echo "prove: yosys wrote no miter.aig" >&2; return 1; }
  yosys-abc -c "read_aiger miter.aig; print_stats; dprove -v" | tee dprove.log
  grep -q "Networks are equivalent" dprove.log
}
