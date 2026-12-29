"""Runs a chip's own Verilog under Icarus on a list of input words and returns what its pins do.

The testbench is made from chip.yaml. It adds nothing to the design: it drives the inputs, makes
the clock, applies the reset, joins the chip's own level to two-way pins, and prints value and
output enable of every output after each step. A level that Icarus calls x (a register nobody has
reset, a memory word nobody has written) is printed as x and counts as "either".
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from .draft import top_of
from .netlist import Chip

RESET = 64                      # steps in reset, as many as read_chip gives its model


def ports_of(data: dict, spec: dict) -> dict[str, tuple[str, int]]:
    ports = {p: (d["direction"], len(d["bits"])) for p, d in data["modules"][top_of(data)]["ports"].items()}
    ports.update({p: ("output", 8) for p in spec.get("drop", ()) if p not in ports})
    return ports


def testbench(chip: Chip, ports: dict[str, tuple[str, int]], words: list[int]) -> str:
    """The simulation starts with every asynchronous reset off for a moment, so that one that is
    on from the first word is an edge, as `always @(posedge clk or negedge rst_n)` wants it."""
    n = len(words)
    off = sum(1 << i for i, on in chip.async_pins.items() if words[0] >> i & 1 == on)
    spec = chip.spec
    idx = {f"{b}{p}": i for i, (b, p) in chip.inputs.items()}
    pins, reset = spec["pins"], spec.get("reset", {})
    out = lambda k: ports[k.split("[")[0]][0] == "output"      # noqa: E731
    outs = sorted({v.removesuffix(".oe") for k, v in pins.items() if out(k)}, key=lambda a: (a[0], int(a[1])), reverse=True)
    w = max(1, len(idx))
    L = ["`timescale 1ns/1ps", "module tb;", f"  reg [{w - 1}:0] v = {w}'d{words[0] ^ off}; reg tick = 0, held = 0;",
         f"  reg [{w - 1}:0] list [0:{n - 1}]; integer k, f;"]
    for p, (_, bits) in ports.items():
        L.append(f"  wire [{bits - 1}:0] {p};")
    level = {}
    for o in outs:
        level[o] = (next((k for k, x in pins.items() if x == o and out(k)), "1'b0"),
                    next((k for k, x in pins.items() if x == o + ".oe"), "1'b1"))
    tie = spec.get("tie", {})
    for p, (d, bits) in ports.items():
        if d != "input":
            continue
        for i in range(bits):
            key = p if bits == 1 else f"{p}[{i}]"
            if spec["clock"] == "timer" and key == spec["clk"]:
                src = "tick"
            elif key in reset:
                src = "held" if reset[key] else "~held"
            elif key in pins:
                a = pins[key]
                src = "tick" if spec["clock"] == "pin" and idx[a] == chip.clk_pin else f"v[{idx[a]}]"
                if a in level and a[0] == "A":   # a two-way pin shows the chip's level when it drives
                    val, oe = level[a]
                    src = f"({oe} === 1'b1 ? {val} : {src})"
            else:
                src = f"1'b{tie.get(key, tie.get(p, 0) >> i & 1)}"
            L.append(f"  assign {p}{'' if bits == 1 else f'[{i}]'} = {src};")
    L.append(f"  {spec['top']} dut ({', '.join(f'.{p}({p})' for p in ports)});")
    show = ", ".join(x for o in outs for x in level[o])
    print_ = f'      $fdisplay(f, "%b", {{{show}}});'
    clock = [] if spec["clock"] == "pins" else ["      tick = 1; #5;"]
    down = [] if spec["clock"] == "pins" else ["      tick = 0; #5;"]
    L += ["  initial begin", '    $readmemh("list.hex", list); f = $fopen("out.txt", "w"); #5;',
          f"    v = {w}'d{words[0]}; held = {int(bool(reset))}; #5;"]
    if reset:
        L += [f"    for (k = 0; k < {RESET}; k = k + 1) begin", "      #5;", *clock, *down, "    end", "    held = 0; #5;"]
    L += [f"    for (k = 0; k < {n}; k = k + 1) begin", "      v = list[k]; #5;", *clock]
    L += [*down, print_] if spec["clock"] == "timer" else [print_, *down]
    L += ["    end", "    $fclose(f); $finish;", "  end", "endmodule"]
    return "\n".join(L) + "\n"


def run(folder: Path, chip: Chip, ports, words: list[int], iverilog: str = "iverilog", netlist: Path | None = None) -> list[str]:
    """One string per step, two characters per output pin (value, enable), highest pin first.
    With `netlist` it is what Yosys made of the source that runs, not the source itself."""
    folder, spec = Path(folder).resolve(), chip.spec
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        (d / "tb.v").write_text(testbench(chip, ports, words), encoding="utf-8")
        (d / "list.hex").write_text("\n".join(f"{w:x}" for w in words), encoding="utf-8")
        inc = [x for i in ("", *spec.get("include", ())) for x in ("-I", str(folder / i))]
        vvp = str(Path(iverilog).with_name("vvp")) if "/" in iverilog else "vvp"
        subprocess.run([iverilog, "-g2012", "-s", "tb", "-o", "sim", *inc, "tb.v", *([str(Path(netlist).resolve())] if netlist else [str(folder / f) for f in spec["files"]])],
                       cwd=d, check=True, capture_output=True, text=True)
        subprocess.run([vvp, "-n", "sim"], cwd=d, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
        return (d / "out.txt").read_text(encoding="utf-8").split()
