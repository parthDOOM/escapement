#!/usr/bin/env python3
"""Prove the Tang Primer synthesis netlist against the board RTL."""

import argparse
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOP = "escapement_board"
SRAMS = {
    "tape": ("chip.u_tape", 36, (32,)),
    "program": ("chip.u_sram", 18, (18, 14)),
}
FPGA_RAM = "fpga/escapement_sram_fpga.v"
FPGA_BOARD = "fpga/escapement_board.v"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check_manifest(source, bench, manifest):
    inputs = re.findall(r"^([0-9a-f]{64})  (\S+)$", manifest.read_text(encoding="utf-8"),
                        re.MULTILINE)
    # (the mapper's own tables and cells are inputs of the build, not of the chip)
    sources = [name for _, name in inputs if name.endswith(".v") and not name.startswith("fpga/tangprimer25k/")]
    assert {FPGA_RAM, FPGA_BOARD, "src/project.v", "src/esc_line.v"} <= set(sources)
    assert {"chip.fs", "chip.cst"} <= {name for _, name in inputs}
    for expected, name in inputs:
        path = (source if "/" in name else bench) / name
        assert digest(path) == expected, f"{path} differs from the bench manifest"
    assert digest(source / FPGA_RAM) == digest(ROOT / FPGA_RAM), "SRAM contract source differs"
    return sources


def yosys(source, out, name, commands):
    # Use the source checkout as cwd to preserve the paths embedded in the synthesis netlist.
    script = out / f"{name}.ys"
    script.write_text(commands + "\n", encoding="utf-8")
    subprocess.run(["yosys", "-Q", "-q", "-l", out / f"{name}.log", "-s", script],
                   cwd=source, check=True)


def replay(source, bench, out, sources, manifest):
    # The v3.4 bench read the artwork module and removed its instance before synthesis.
    art = "hierarchy -top escapement_board; delete tt_um_escapement/t:escapement_art;"
    legacy = art if "src/escapement_art.v" in sources else ""
    # the options the build recorded (none before version 4)
    line = re.search(r"^synthesis: (synth_gowin .*)$", manifest.read_text(encoding="utf-8"), re.MULTILINE)
    synth = line[1] if line else f"synth_gowin -family gw5a -top {TOP}"
    line = re.search(r"^mapping: (.+)$", manifest.read_text(encoding="utf-8"), re.MULTILINE)
    tail = f"map_luts\n{line[1]}\n{synth} -run map_cells:" if line else ""
    neg = "t:$_DFF_N* t:$_DFFE_N*"
    yosys(source, out, "replay", f"""
read_verilog -DESC_NO_CG {' '.join(sources)}
{legacy}
{synth} -run :map_ffs
select {TOP}
write_json -selected "{out / 'before-ff.json'}"
select -clear
dfflegalize -cell $_DFF_?P?_ r -cell $_DFFE_?P?P_ r {neg}
techmap -map +/gowin/cells_map.v {neg}
{synth} -run map_ffs:{tail} -json "{out / 'replay.json'}"
""")
    checksum = digest(bench / "synth.json")
    assert digest(out / "replay.json") == checksum, "synthesis replay differs from the archive"
    print(f"Matched archived synthesis SHA-256 {checksum}", flush=True)
    return legacy


class Netlist:
    def __init__(self, path):
        self.module = json.loads(path.read_text(encoding="utf-8"))["modules"][TOP]
        self.ports = self.module["ports"]
        self.cells = self.module["cells"]
        self.nets = self.module["netnames"]
        self.next_bit = 1 + max(bit for wire in self.nets.values() for bit in wire["bits"]
                                if isinstance(bit, int))

    def port(self, name, direction, bits):
        assert name not in self.ports and name not in self.nets, name
        self.ports[name] = {"direction": direction, "bits": bits}
        self.nets[name] = {"hide_name": 0, "bits": bits, "attributes": {}}

    def split_pads(self):
        # Compare drive and disable, and share an arbitrary sampled value on each pad.
        raw = self.ports.pop("uio")
        assert raw["direction"] == "inout" and len(raw["bits"]) == 8
        pads = {}
        for name, cell in list(self.cells.items()):
            if cell["type"] == "IOBUF":
                pins = cell["connections"]
                pad, = pins["IO"]
                assert pad not in pads and not cell["parameters"]
                pads[pad] = pins
                del self.cells[name]
        assert pads.keys() == set(raw["bits"])
        for name, pin, direction in (
            ("pad_sample", "O", "input"),
            ("pad_drive", "I", "output"),
            ("pad_disabled", "OEN", "output"),
        ):
            bits = [pads[pad][pin][0] for pad in raw["bits"]]
            self.port(name, direction, bits)

    def cut_reset(self):
        bit, = self.nets["chip.rst_n_s"]["bits"]
        drivers = [(bits, bits.index(bit)) for cell in self.cells.values()
                   for pin, bits in cell["connections"].items()
                   if cell["port_directions"][pin] == "output" and bit in bits]
        (pins, index), = drivers
        pins[index] = self.next_bit
        self.port("rst_n_s", "input", [bit])
        self.port("rst_n_s_drv", "output", [self.next_bit])

    def write(self, out, top):
        for name, cell in list(self.cells.items()):
            if cell["type"] == "$scopeinfo":
                del self.cells[name]
        path = out / f"{top}.json"
        path.write_text(json.dumps({"modules": {top: self.module}}), encoding="utf-8")
        yosys(out, out, top, f"""
read_json "{path}"
read_verilog +/gowin/cells_sim.v
hierarchy -check -top {top}
proc; flatten; opt_clean; check -assert
write_rtlil "{out / (top + '.il')}"
""")


def bram_names():
    return sorted(f"{instance}.mem.0.{i}" for instance, _, lanes in SRAMS.values()
                  for i in range(len(lanes)))


def bram_cells(net):
    cells = {name: cell for name, cell in net.cells.items() if cell["type"] == "SPX9"}
    assert set(cells) == set(bram_names()), f"unexpected block RAMs: {sorted(cells)}"
    return cells


def check_bram(checkpoint):
    cells = bram_cells(checkpoint)
    drivers = {bits[0]: cell for cell in checkpoint.cells.values()
               for pin, bits in cell["connections"].items()
               if cell["port_directions"][pin] == "output" and len(bits) == 1}

    def evaluate(bit, values):
        if bit in values:
            return values[bit]
        if bit in ("0", "1"):
            return bit == "1"
        cell = drivers[bit]
        pins = cell["connections"]

        def read(name):
            return evaluate(pins[name][0], values)

        match cell["type"]:
            case "$_AND_":
                return read("A") and read("B")
            case "$_OR_":
                return read("A") or read("B")
            case "$_NOT_":
                return not read("A")
            case "$_MUX_":
                return read("B") if read("S") else read("A")
            case _:
                raise ValueError(f"unexpected RAM enable driver {cell['type']}")

    for instance, width, lanes in SRAMS.values():
        logical = {pin: checkpoint.nets[f"{instance}.{pin}"]["bits"]
                   for pin in ("clk", "rst_n", "re", "we", "addr", "wdata", "rdata")}
        offset = 0
        for i, count in enumerate(lanes):
            cell = cells[f"{instance}.mem.0.{i}"]
            params, pins = cell["parameters"], cell["connections"]
            # UG285 SPX9 normal-write and bypass-read modes. Unused data lanes are padding.
            assert int(params["BIT_WIDTH"], 2) == width
            assert params["READ_MODE"] == "0" and int(params["WRITE_MODE"], 2) == 0
            assert params["BLK_SEL"] == "000" and params["RESET_MODE"] == "ASYNC"
            init = {k: v for k, v in params.items() if k.startswith("INIT_RAM_")}
            assert init == {f"INIT_RAM_{j:02X}": "0" * 288 for j in range(64)}
            assert pins["CLK"] == logical["clk"] and pins["OCE"] == ["1"]
            assert pins["RESET"] == ["0"] and pins["BLKSEL"] == ["0"] * 3
            byte_enables = width // 9
            low = pins["WRE"] * byte_enables + ["0"] * (2 if width == 18 else 1)
            addr = low + logical["addr"]
            assert pins["AD"] == addr + ["0"] * (14 - len(addr))
            for physical, rtl in (("DI", "wdata"), ("DO", "rdata")):
                assert pins[physical][:count] == logical[rtl][offset:offset + count]
            assert "x" not in pins["DI"][:count]
            control = [logical[pin][0] for pin in ("rst_n", "re", "we")]
            for rst_n, read, write in product((False, True), repeat=3):
                values = dict(zip(control, (rst_n, read, write)))
                assert evaluate(pins["CE"][0], values) == (rst_n and (read or write))
                assert evaluate(pins["WRE"][0], values) == (rst_n and write)
            offset += count
        assert offset == 32
        print(f"Checked block RAM wiring and mode for {instance}", flush=True)


def prepare_mapping(out, archive, checkpoint):
    gold, gate = Netlist(checkpoint), Netlist(archive)
    check_bram(gold)
    for i, name in enumerate(bram_names()):
        a, b = (net.cells.pop(name) for net in (gold, gate))
        assert a["type"] == b["type"] == "SPX9"
        assert a["parameters"] == b["parameters"]
        assert a["port_directions"] == b["port_directions"]
        for pin in a["connections"]:
            left, right = a["connections"][pin], b["connections"][pin]
            assert len(left) == len(right)
            assert [j for j, bit in enumerate(left) if bit == "x"] == [
                j for j, bit in enumerate(right) if bit == "x"]
            for net, bits in ((gold, left), (gate, right)):
                direction = "input" if pin == "DO" else "output"
                net.port(f"ram{i}_{pin.lower()}", direction,
                         ["0" if bit == "x" else bit for bit in bits])
    for top, net in (("gold", gold), ("gate", gate)):
        net.split_pads()
        net.write(out, top)


def prove(out):
    with (out / "run.log").open("w", encoding="utf-8") as log:
        result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c",
                                 'source "$1"; prove "$2"', "fpga-equivalence",
                                 ROOT / "formal/equiv_miter.sh", out],
                                cwd=out, stdout=log, stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        raise RuntimeError(f"proof {out.name} failed, see {out / 'run.log'} and {out / 'aig.log'}")
    print(f"PASS {out.name}. See {out / 'dprove.log'}", flush=True)


def prepare_logic(source, out, sources, legacy, checkpoint):
    line = out / "line"
    line.mkdir(exist_ok=True)
    init = ("read_verilog -DESC_NO_CG src/esc_line.v src/esc_greg.v; "
            "hierarchy -top esc_line; proc; flatten;")
    fsm = "opt_expr; opt_clean; opt -nodffe -nosdff; fsm; opt;"
    for top, passes in (("gold", ""), ("gate", fsm)):
        yosys(source, line, top, f'{init} {passes} memory_map; opt_clean; '
              f'rename esc_line {top}; write_rtlil "{line / (top + ".il")}"')
    prove(line)

    # The board's uio tri-state buffer, expressed as separate digital ports.
    board = out / "proof_board.v"
    board.write_text("""module escapement_board (
    input clk, rst_n, input [7:0] ui_in, pad_sample,
    output [7:0] uo_out, pad_drive, pad_disabled
);
    wire [7:0] uio_oe;
    tt_um_escapement chip (
        .ui_in(ui_in), .uo_out(uo_out),
        .uio_in(pad_sample), .uio_out(pad_drive), .uio_oe(uio_oe),
        .ena(1'b1), .clk(clk), .rst_n(rst_n)
    );
    assign pad_disabled = ~uio_oe;
endmodule
""", encoding="utf-8")
    rtl = " ".join(name for name in sources if name not in {FPGA_RAM, FPGA_BOARD, "src/esc_line.v"})
    yosys(source, out, "reference", f"""
read_verilog -DESC_NO_CG src/esc_line.v
delete esc_line
read_rtlil "{line / 'gate.il'}"
rename gate esc_line
read_verilog -lib {FPGA_RAM}
read_verilog -DESC_NO_CG {rtl} "{board}"
hierarchy -top {TOP}
{legacy}
proc; flatten; memory_map; opt_clean
write_json "{out / 'reference.json'}"
""")
    gold, gate = Netlist(out / "reference.json"), Netlist(checkpoint)
    gate.split_pads()
    buffered_clk, = (cell["connections"]["O"] for cell in gate.cells.values()
                     if cell["type"] == "IBUF" and cell["connections"]["I"] ==
                     gate.ports["clk"]["bits"])
    for name in bram_cells(gate):
        del gate.cells[name]
    for prefix, (instance, _, _) in SRAMS.items():
        cell = gold.cells.pop(instance)
        assert cell["type"] in {"escapement_sram", "escapement_sram1024"}
        assert cell["connections"]["clk"] == gold.ports["clk"]["bits"]
        assert cell["connections"]["rst_n"] == gold.nets["chip.rst_n_s"]["bits"]
        assert gate.nets[f"{instance}.clk"]["bits"] == buffered_clk
        assert gate.nets[f"{instance}.rst_n"]["bits"] == gate.nets["chip.rst_n_s"]["bits"]
        for pin in ("re", "we", "addr", "wdata", "rdata"):
            direction = "input" if pin == "rdata" else "output"
            gold.port(f"{prefix}_{pin}", direction, cell["connections"][pin])
            gate.port(f"{prefix}_{pin}", direction, gate.nets[f"{instance}.{pin}"]["bits"])
    for top, net in (("gold", gold), ("gate", gate)):
        net.cut_reset()
        net.write(out, top)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="checkout of the bench manifest's source revision")
    parser.add_argument("bench", type=Path, help="archived chip build directory")
    parser.add_argument("out", type=Path, help="proof output directory")
    parser.add_argument("--manifest", type=Path, help="manifest recorded with the bench run")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without Python optimization so the archive and wiring checks execute")
    source, bench, out = (p.resolve() for p in (args.source, args.bench, args.out))
    out.mkdir(parents=True, exist_ok=True)
    sources = check_manifest(source, bench, args.manifest or bench / "MANIFEST")
    legacy = replay(source, bench, out, sources, args.manifest or bench / "MANIFEST")
    mapping, logic = out / "mapping", out / "rtl-logic"
    mapping.mkdir(exist_ok=True)
    logic.mkdir(exist_ok=True)
    checkpoint = out / "before-ff.json"
    prepare_mapping(mapping, bench / "synth.json", checkpoint)
    with ThreadPoolExecutor(max_workers=2) as pool:
        mapping_proof = pool.submit(prove, mapping)
        prepare_logic(source, logic, sources, legacy, checkpoint)
        prove(logic)
        mapping_proof.result()


if __name__ == "__main__":
    main()
