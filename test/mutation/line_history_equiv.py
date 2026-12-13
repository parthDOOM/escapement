"""Inductive equivalence of the line unit with an alternative RX history guard.

Compare all outputs and all register state, except that pair_prev and pair_old
need agree only in four-tick ARM/RX. The shared input assumptions are the
one-command and admission rules from formal/esc_line_env.v.
"""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

HISTORY = {"pair_prev", "pair_old"}


def expose(work: Path, name: str, source: Path):
    shutil.copyfile(source, work / f"{name}.v")
    subprocess.run(
        ["yosys", "-Q", "-q", "-p", f"read_verilog -DESC_NO_CG {name}.v esc_greg.v; "
         f"hierarchy -top esc_line; proc; flatten; opt_clean; write_json {name}.json"],
        cwd=work, check=True,
    )
    design = json.loads((work / f"{name}.json").read_text())
    unit = design["modules"].pop("esc_line")
    design["modules"][name] = unit
    unit["attributes"].pop("top", None)
    ports = {key: (port["direction"], len(port["bits"])) for key, port in unit["ports"].items()}
    state = set()
    observed = {}
    for cell in unit["cells"].values():
        kind = cell["type"]
        if kind != "$adff":
            assert kind not in {"$dff", "$dffe", "$adffe", "$sdff", "$sdffe", "$dlatch", "$adlatch"}, kind
            continue
        bits = cell["connections"]["Q"]
        names = sorted(key for key, net in unit["netnames"].items()
                       if not key.startswith("$") and net["bits"] == bits)
        assert names, bits
        key = next(iter(HISTORY.intersection(names)), names[0])
        assert key not in state
        state.add(key)
        observed[f"st_{key.replace('.', '_')}"] = bits
    assert HISTORY <= state
    for key in ("fast_rx", "arm_on", "rx_on"):
        observed[key] = unit["netnames"][key]["bits"]
    for key, bits in observed.items():
        assert key not in unit["ports"]
        unit["ports"][key] = {"direction": "output", "bits": bits}
    (work / f"{name}.json").write_text(json.dumps(design))
    return ports, {key: len(bits) for key, bits in observed.items()}


def prove(gold: Path, mutant: Path, work: Path):
    work.mkdir()
    shutil.copyfile(gold.parent / "esc_greg.v", work / "esc_greg.v")
    assert (gold.parent / "esc_greg.v").read_bytes() == (mutant.parent / "esc_greg.v").read_bytes()
    ports, observed = expose(work, "gold", gold)
    assert (ports, observed) == expose(work, "mutant", mutant)
    inputs = {key: width for key, (direction, width) in ports.items() if direction == "input"}
    outputs = {key: width for key, (direction, width) in ports.items() if direction == "output"}
    outputs.update(observed)
    guarded_ports = {f"st_{name}" for name in HISTORY}
    arguments = ", ".join(f"input wire [{width-1}:0] {key}" for key, width in inputs.items())
    lines = [f"module relation({arguments});"]
    for name in ("gold", "mutant"):
        lines.extend(f"wire [{width-1}:0] {key}_{name};" for key, width in outputs.items())
        conns = [f".{key}({key})" for key in inputs]
        conns.extend(f".{key}({key}_{name})" for key in outputs)
        lines.append(f"{name} u_{name} ({', '.join(conns)});")
    lines += [
        "reg past_valid = 1'b0;",
        "always @(posedge clk) past_valid <= 1'b1;",
        "always @* begin",
        "  if (!past_valid) assume(!rst_n);",
        "  assume(({2'd0, op_send} + op_off + op_recv + op_crc + op_cfg) <= 3'd1);",
        "  if (op_send || op_recv || op_crc || op_cfg) assume(!engaged_gold);",
        "  if (op_recv || op_crc) assume(conf_gold);",
    ]
    lines.extend(f"  assert({key}_gold == {key}_mutant);" for key in outputs
                 if key not in guarded_ports)
    lines += ["  if (fast_rx_gold && (arm_on_gold || rx_on_gold)) begin"]
    lines.extend(f"    assert(st_{key}_gold == st_{key}_mutant);" for key in sorted(HISTORY))
    lines += ["  end", "end", "endmodule"]
    (work / "relation.v").write_text("\n".join(lines) + "\n")
    subprocess.run(
        ["yosys", "-Q", "-T", "-p",
         "read_json gold.json; read_json mutant.json; read_verilog -formal relation.v; "
         "prep -top relation -flatten; check -assert; async2sync; chformal -lower; dffunmap; "
         "sat -verify -set-assumes -prove-asserts -tempinduct -seq 1 -maxsteps 3"],
        cwd=work, check=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gold", type=Path)
    parser.add_argument("mutant", type=Path)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    prove(args.gold, args.mutant, args.work)
