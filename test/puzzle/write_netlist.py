"""Write the puzzle chip's recovered netlist as flat Verilog (for equiv_puzzle.sh).

    python3 write_netlist.py PUZZLE_REPO FLOAT OUT.v [gate]

`gate` inverts one gate in success's cone (followed back through flip-flops): a control
that the proof must refute.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gatenet import GateNet  # noqa: E402


def main() -> None:
    repo, flt, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    control = sys.argv[4] if len(sys.argv) > 4 else "none"
    net = GateNet(repo, ties={"net_589": flt})
    if control == "gate":
        # success comes from a flip-flop (through buffers): follow flip-flops back to their D
        d_of = {q: d for _, _, q, d, _ in net.flops}
        cone, todo = set(), [net.pins["success"]]
        while todo:
            n = todo.pop()
            if n in cone:
                continue
            cone.add(n)
            if n in net.driver:
                todo += net.driver[n][1]
            elif n in d_of:
                todo.append(d_of[n])
        target = next(n for n in net.order
                      if n in cone and net.driver[n][0] in ("nand", "nor", "and", "or"))
        op, ins = net.driver[target]
        inverse = {"nand": "and", "and": "nand", "nor": "or", "or": "nor"}[op]
        net.driver[target] = (inverse, ins)
        print("control: gate driving", target, "changed from", op, "to", inverse)
    Path(out).write_text(net.to_verilog("puzzle_net", expose=True), newline="\n")
    print(f"netlist: {len(net.order)} gates, {len(net.flops)} flip-flops, net_589 = {flt}")


if __name__ == "__main__":
    main()
