#!/usr/bin/env python3
"""Prove the FPGA and IHP SRAM wrapper contracts with the vendored functional models.

Run with the OSS CAD Suite on PATH: python3 formal/fpga_sram.py OUT_DIR
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAP = ".proof_addr(proof_addr), .proof_word(proof_word),"


def insert_once(text, anchor, addition):
    if text.count(anchor) != 1:
        raise ValueError(f"expected one occurrence of {anchor!r}")
    return text.replace(anchor, anchor + addition)


def module_from(path, name):
    text = path.read_text(encoding="utf-8")
    match = re.search(rf"^module {name}\b.*?^endmodule\b", text, re.MULTILINE | re.DOTALL)
    if match is None:
        raise ValueError(f"{name} missing in {path}")
    return match[0] + "\n"


def tap_ansi(module, aw):
    header, body = module.split("\n);", 1)
    return (
        f"{header},\n    input wire [{aw - 1}:0] proof_addr,\n"
        f"    output wire [31:0] proof_word\n);{body}"
    )


def tap_vendor(module, address_width):
    header, body = module.split(");", 1)
    return (
        f"{header.rstrip()}, proof_addr, proof_word\n);\n"
        f"input wire [{address_width}-1:0] proof_addr;\n"
        f"output wire [31:0] proof_word;{body}"
    )


def prepare(out, aw):
    size = 2 ** aw
    name = "escapement_sram" if aw == 8 else f"escapement_sram{size}"
    vendor_name = f"RM_IHPSG13_1P_{size}x32_c2_bm_bist"
    macro_dir = ROOT / "macro" / vendor_name
    # The three vendor wrappers parameterize the same model, vendored in the 256-word kit.
    vendor_core = ROOT / "macro/RM_IHPSG13_1P_256x32_c2_bm_bist"
    base_wrapper = ROOT / "src/escapement_sram.v"
    macro_path = base_wrapper if aw == 8 else ROOT / "src/escapement_sram_big.v"

    fpga = tap_ansi(module_from(ROOT / "fpga/escapement_sram_fpga.v", name), aw)
    fpga = fpga.replace(f"module {name} (", "module fpga_sram (", 1)
    fpga = insert_once(fpga, f"  reg [31:0] mem [0:{size-1}];",
                       "\n  assign proof_word = mem[proof_addr];")

    asic = tap_ansi(module_from(macro_path, name), aw)
    asic = asic.replace(f"module {name} (", "module macro_sram (", 1)
    asic = insert_once(asic, ".A_CLK      (clk),", f"\n      {TAP}")
    vendor = tap_vendor(module_from(macro_dir / f"{vendor_name}.v", vendor_name), aw)
    functional, timed = vendor.split("`else", 1)
    vendor = insert_once(functional, ".A_CLK(A_CLK),", f"\n                    {TAP}") + "`else" + timed
    core = tap_vendor(
        module_from(vendor_core / "RM_IHPSG13_1P_core_behavioral_bm_bist.v",
                    "SRAM_1P_behavioral_bm_bist"),
        "P_ADDR_WIDTH",
    )
    # The width parameter is declared after the port declaration in this non-ANSI module.
    core = insert_once(core, "assign A_DOUT=  dr_r;", "\nassign proof_word = memory[proof_addr];")

    (out / "implementations.v").write_text(
        fpga + asic + module_from(base_wrapper, "escapement_mbuf") + vendor + core,
        encoding="utf-8",
    )
    (out / "contract.sby").write_text(f"""[tasks]
prove
cover

[options]
prove: mode prove
prove: depth 6
cover: mode cover
cover: depth 6

[engines]
smtbmc boolector

[script]
read_verilog -DFUNCTIONAL -DSYNTHESIS implementations.v
read -formal fpga_sram_contract.v
chparam -set AW {aw} fpga_sram_contract
prep -top fpga_sram_contract -flatten
check -assert

[files]
implementations.v
{ROOT / 'formal/fpga_sram_contract.v'}
""", encoding="utf-8")


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    out = Path(sys.argv[1]).resolve()
    for width in (8, 9, 10):
        task = out / str(2 ** width)
        task.mkdir(parents=True, exist_ok=True)
        prepare(task, width)
        subprocess.run(["sby", "-f", "contract.sby", "prove", "cover"], cwd=task, check=True)


if __name__ == "__main__":
    main()
