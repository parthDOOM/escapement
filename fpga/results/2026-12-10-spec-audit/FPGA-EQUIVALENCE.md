# Tang Primer 25K FPGA equivalence

The 11 December 2026 proofs use the synthesis netlist archived alongside the
bitstream loaded for the 10 December bench run. The source revision is
`27b6e493b8f0005d27a9946f399e7649cac9d91f`. Yosys 0.69+190
(`0e8336b4e`) reproduced the synthesis netlist byte for byte using the inputs
listed in the bench manifest. [Bench record](RUNLOG.md) · [Chip manifest](chip.MANIFEST).

| Artifact | SHA-256 |
| --- | --- |
| `synth.json` | `d2a61b82059bf00399030c08eea1e8ef8be3386ea43ada56600f3b4be0f08cd7` |
| `chip.fs` | `fb1d4f119f60e974decd342877d6cf9b10bb3552ffdd79c1eab6c800411a6346` |

| Check | Result |
| --- | --- |
| Line-unit FSM recoding | Equivalent at 156 output bits |
| `ESC_NO_CG` RTL to checkpoint before Gowin flip-flop mapping | Equivalent at 111 output bits, with shared logical SRAM read data |
| Checkpoint to the archived synthesis netlist | Equivalent at 198 output bits, with shared block RAM read data |
| Logical SRAM ports to the three `SPX9` cells | Address, data, clock, enables and configuration checked |
| FPGA and IHP SRAM wrapper contract | Induction and both cover goals passed at 256, 512 and 1,024 words |
| `ESC_NO_CG` bridge | The existing `esc_greg.sby` (G1–G3) and `esc_lreg.sby` (G4) proofs passed again |

[Recorded solver results](fpga-equivalence-results.txt).

The two whole-design miters compare digital outputs after reset with a free-running
ideal clock. The SRAM proofs cover reads of written words and holding the read
result on cycles without reads. This leaves power-up values to each memory's
initialization. The FPGA comparison ends at the synthesis netlist. The bench
record and its timing report cover the routed build at 25 MHz. [Verification
chapter](../../../docs/04-VERIFICATION.md#the-tang-primer-fpga-synthesis-netlist).

The miter found a counterexample when the first pad's drive bit was inverted.
The block RAM wiring check rejected a disconnected tape write enable. The SRAM
harness caught a write allowed during reset in the FPGA wrapper and a write-through
introduced into the IHP wrapper by asserting read and write together.

## Reproduce

Use the bench's OSS CAD Suite tools on `PATH` and the archived chip directory
containing `synth.json`, `chip.fs`, `chip.cst` and `MANIFEST`. The evidence archive
from this run includes those four files. The runner accepts the bench record's
`chip.MANIFEST` explicitly when a build directory carries a different manifest.
Run from the repository root in a shell where the Git checkout is accessible.

```bash
src=$(mktemp -d)
git archive 27b6e49 src fpga | tar -x -C "$src"
python3 formal/fpga_equiv.py "$src" /path/to/archived/chip /tmp/fpga-equivalence \
  --manifest fpga/results/2026-12-10-spec-audit/chip.MANIFEST
python3 formal/fpga_sram.py /tmp/fpga-sram-contract
```

The netlist runner writes the staged synthesis and the three ABC `dprove.log`
files under its output directory. The SRAM runner writes the SBY proof and cover
logs per depth. The archive replay depends on the Yosys build recorded in the
manifest.
