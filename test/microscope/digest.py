"""The gate simulator on the chip's own netlist, before the microscope relies on it (run.sh).

    python digest.py EXTRACTED.json LIBERTY.lib

uart_tx runs through the pins of the netlist read back from the GDS, then one read of the digest has to equal the ISS's.
To compare, one read bit of the program store is left open on purpose, which must change it."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "sw"), str(Path(__file__).resolve().parent)]

from escasm import assemble_file  # noqa: E402
from esciss import Machine  # noqa: E402


def run(ext, liberty, image):
    """(context 0's state, the digest) after uart_tx's four 8N1 bytes (217 ticks a bit) and a margin."""
    from chip import Chip
    from gatesim import GateSim
    chip = Chip(GateSim(ext, liberty, lanes=1))
    chip.reset()
    chip.load_config(image)
    chip.load_program(image)
    chip.host.start()
    chip.run(4 * 10 * 218 + 2000)
    return (chip.host.read_dbg(0, 7) >> 2) & 3, chip.host.read_dbg(0, 16)


def main(extracted, liberty) -> int:
    ext = json.loads(Path(extracted).read_text(encoding="utf-8"))
    image = assemble_file(ROOT / "firmware" / "uart_tx.asm")
    m = Machine(image)
    m.run(200_000)
    state, digest = run(ext, liberty, image)
    bad = copy.deepcopy(ext)
    store = next(c for c in bad["cells"] if c["ref"].startswith("RM_IHPSG13_1P_1024"))
    store["pins"]["A_DOUT<5>"] = "control_open"
    broken = run(bad, liberty, image)[1]
    print(f"digest {digest:#010x}, the ISS's {m.dg:#010x}; with a store bit left open {broken:#010x}")
    ok = (state, digest) == (2, m.dg) and broken != m.dg
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
