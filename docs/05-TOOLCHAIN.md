# Toolchain and reproduction

Every tool that touches the design is pinned to an exact revision
([`scripts/versions.txt`](../scripts/versions.txt)). A harden can therefore be repeated
bit for bit, in CI or on a laptop, and a result in this repository can be traced to the
tools that produced it.

## Pinned flow

| Component | Revision |
| --- | --- |
| Tiny Tapeout template | `ttihp-verilog-template` branch `main` @ `4b1204a` (the ttihp27a shuttle's) |
| GDS action | `TinyTapeout/tt-gds-action` @ `df73a1e` (the `ttihp27a` tag; version 3.4 was signed off on `e7a50f8`, below) |
| Support tools and precheck | `TinyTapeout/tt-support-tools` @ `bd9a819` (`main` on 3 December 2026, the action's default; version 3.4 was signed off on `0922544`, below) |
| PDK | `IHP-GmbH/IHP-Open-PDK` @ `89d42ee` (SG13CMOS5L), installed by ciel |
| LibreLane | 3.1.0.dev4, container `ghcr.io/librelane/librelane:3.1.0.dev4` (digest in `versions.txt`) |
| Python | 3.11 |
| Simulation and formal | OSS CAD Suite release 2026-10-04 (Yosys and ABC, Verilator, SymbiYosys, nextpnr); Icarus Verilog 13.0 (built from its `v13_0` tag in CI, `.github/actions/iverilog`); cocotb 2.1.0 |

The workflows name the action and the support tools by commit, not by branch, so a change
upstream cannot alter a harden without a change here.

The current design is signed off on the flow of the shuttle it targets, `ttihp27a`, as version 2
was. Versions 1.2 to 1.6 were signed off on the flow that came before it: action `3412659` (branch
`ihp-cmos5l`), tools `d66cf17`, PDK `2bbec755`, LibreLane 3.1.0.dev3. `FLOW=pre` in the local
scripts still reproduces that flow. Version 3.0 was signed off on tools `9d13ff3`; the 15 commits up
to `0922544` add a datasheet generator and a sky130-only precheck rule and leave the cmos5l harden,
precheck and `info.yaml` checks as they were. The action stayed at `e7a50f8`, the commit its
`ttihp27a` tag named when the flow was pinned, until 3 December 2026 (below).

On 24 November 2026 the tag moved three commits on, to `df73a1e`: two make the docs check and the
custom-GDS render read the PDK from an input that defaults to sky130A, and one fixes the GDS viewer,
which this repository does not use. None touches the harden, the precheck or the gate-level test;
moving to it would need `pdk: ihp-sg13cmos5l` in `docs.yaml`. Of the eight commits on the support
tools' `main` after `0922544` (checked 28 November), seven add the new micro tile size and one
tightens the precheck's cell-name rule to `A-Z a-z 0-9 _ $ -`, which every one of version 3.2's 339
cells already meets. Versions 3.2 to 3.4 are signed off on this same flow.

On 3 December 2026 both pins moved to what Tiny Tapeout's FAQ asks for, the latest `ttihp27a`
release of the action (`df73a1e`, with `pdk: ihp-sg13cmos5l` in `docs.yaml`) and the support
tools' `main` (`bd9a819`, 24 commits after `0922544`). Three checks were made on version 3.4
before moving. The precheck of `bd9a819`, with its stricter rules (cell-name characters, Magic
reading the GDS and the LEF, the foundry's hvi, hvntm and cfom rules), passes on version 3.4's
GDS, and so does its documentation check, which since that day fails a malformed `info.yaml`.
The configuration the tools generate for the harden (`src/user_config.json` and
`src/config_merged.json`) is byte-identical from both versions. The harden step and the 8x4
floorplan template are unchanged; the other commits add the new micro tile. The cell models and
liberty files that ciel installs at `89d42ee` are byte-identical to the IHP-Open-PDK tree at
that commit, which the simulation and equivalence jobs check out directly. The first harden on
the new pins, master's CI on `eca573c` (run 47098541572), built version 3.4's netlist again, bit
for bit (SHA-256 `944a77f442b08c67…`), and its precheck, netlist-to-RTL equivalence and
gate-level tests pass.

## Implementation languages

- **RTL:** Verilog in the subset Yosys synthesises (`src/`).
- **Software:** Python 3.11 for the assembler, the instruction-set simulator, the
  certificate checker, the host library, the tape tools and the cocotb tests (`sw/`,
  `test/`); MicroPython for the host boards (`sw/rp2350`, `fpga/tangprimer25k`).
- **Encodings:** `isa/isa.yaml` is the only definition the implementations share. The
  assembler and the simulator read it and the RTL decoder mirrors it. Execution semantics
  are never generated from it, because a shared decoder would let two models agree on the
  same mistake ([04-VERIFICATION](04-VERIFICATION.md)).

## Continuous integration

| Workflow | Runs |
| --- | --- |
| `test.yaml` | Five jobs, after a small one (`changes`) that skips them when a branch's push changes only documentation. `lint`: `make lint` (Verilator with every warning, and ruff on the Python tools). `test`: the chip-level cocotb tests on the RTL. `software`: the quickstart and `make sw-test`. `verification`: the puzzle chip's proofs, the bench scripts' tests (`bench-test`), `cert`, `cosim-parallel`, `proof-table` (the certificates against the co-simulation's RTL telemetry), the outside judges, the pad audit, `pin-test`, the contract images on the RTL and through the chip pins (`contract-rtl`), the line unit lockstep on the RTL (`line-test`), and the co-simulation and line unit lockstep again on the standard-cell models. `round2`: held-out round 2's cases, four runners sharing them, through the co-simulation, the certificates and the outside judges |
| `formal.yaml` | Seventeen jobs side by side, each a share (`SHARD=K/N`) dealt by the proofs' measured times (`formal/costs.json`): the property proofs with the v2 proofs (tripwires, the line unit from reset, non-interference, the tape, digest and monitor from reset: `make formal-props formal-v2`) in four; the unbounded core proof (`make formal-pdr`) in four; the bounded core check from reset (`make formal-bmc`) in three; and the teeth in six (`make formal-teeth` with `TEETH_SHARD=1/6` to `6/6`). A last job merges the shares' results |
| `mutation.yaml` | The mutation campaign in 80 shards dealt by each mutant's measured cost, after a baseline of every suite on the unmutated RTL, with the canaries in a job of their own |
| `gds.yaml` | The Tiny Tapeout harden (LibreLane), then in the same job the precheck, the gate-level test, the hardened netlist against the RTL of its commit (`formal/equiv.sh`), and the netlist read back from the GDS against both (`formal/gds_equiv.sh`) |
| `equivalence.yaml` | By hand only, after a change to the proof alone: the newest hardened netlist on the branch whose commit has the dispatched commit's `src/` against the RTL; it fails if there is none |
| `fw-mutants.yaml` | On every push that changes the firmware, the assembler, the simulator, the bus models, round 2's cases, `escert`, the encoding table (`isa/`) or the campaign's own files: timing bugs planted in every shipped program, in 24 shards; `escert` must refute every one that can fault, and a mutant it certifies is attacked on the simulator ([04-VERIFICATION](04-VERIFICATION.md#planted-timing-bugs)) |
| `docs.yaml` | The Tiny Tapeout datasheet build from `info.yaml` and `docs/info.md`; and `scripts/check_records.py`, which fails on a relative link that leads nowhere, or on a bench record that lists a file the repository does not hold |
| `site.yaml` | The project site and its results page, once per master commit, when the last of its verification workflows finishes |

The checks that decide a change (`test`, `formal`, `gds`, `docs`) start first; the mutation
campaigns queue their shards from a plan job (`.github/actions/campaign-plan`) just after
them, fill every runner left, and skip a commit that already passed them in another run. A
newer push to a branch cancels that branch's runs ([06-DECISIONS](06-DECISIONS.md), D-69).

Every job that simulates the standard-cell models (`CELLS=yes`) builds Icarus Verilog 13
from source. Version 12, which the Ubuntu runners ship, gives X on those models, and for one
campaign that made every co-simulation fail within seconds and read as a kill
([04-VERIFICATION](04-VERIFICATION.md#mutation-testing)).

## Local environment

On Linux or WSL2 (x86-64):

```sh
bash scripts/setup-wsl.sh        # OSS CAD Suite, Icarus 13 from source, Python 3.11 venv with cocotb, into ~/eda
source ~/eda/env.sh
make help                        # all test, formal and hardening entry points
```

## Local hardening

[`scripts/local-harden.sh`](../scripts/local-harden.sh) runs the same LibreLane flow as
the CI job, with the same tools revision, PDK and container (`FLOW=ttihp27a`, the default;
`FLOW=pre` for the v1.2 to v1.6 flow), but on every local core:

```sh
scripts/local-harden.sh --tag NAME                    # full flow into runs/NAME
scripts/local-harden.sh --tag NAME --to OpenROAD.ResizerTimingPostCTS   # stop after CTS
scripts/local-harden.sh --tag NAME KEY=VALUE ...      # override flow variables for an experiment
scripts/local-precheck.sh runs/NAME                   # Tiny Tapeout precheck on that run
python3 scripts/ci_budget.py runs/NAME                # predicted CI time of that run
```

Detailed routing in OpenROAD gives the same result at any thread count, so a local run
predicts the CI result, and `ci_budget.py` turns its routing CPU time into an estimate of CI
wall time. The final netlist of a local harden and of the CI harden can be compared
directly: for the signed-off version 3.1 layout both had SHA-256 `1342fef1bc2f9f99…`, for
version 3.2 `90aa97b297b9515a…`, for version 3.3 `c7710a8f6e276158…`, for version 3.4
`944a77f442b08c67…` (the CI harden of `2267b0e`, run 47016971906, and on the new pins the CI
harden of `eca573c`, run 47098541572), for version 3.4.1 `3901bdcd8a079659…` (run 50041804713) and for
version 3.4.2 `465360ed06f5…` (run 51469330239)
([03-PHYSICAL-DESIGN](03-PHYSICAL-DESIGN.md#sign-off-results)).

Two defects of the flow's OpenROAD (commit `dcf36133`) show up on this design, and neither
can pass unnoticed. Clock-tree synthesis can drop a clock gate's input when two gates' banks
share a centre (issue #9816); LibreLane's disconnected-pin check stops the flow, and a nearby
placement density avoids it (D-45). Timing-driven global placement can crash, either with a
segmentation fault in the timing engine or with a delay too large for the resizer's
fixed-point type (RSZ-1008), in the resizer pass that runs inside placement. Both are the
same bug: one placement input gave either symptom at the same point, and it matches
OpenROAD issue #11977, reported on the same commit and still open, in which the resizer
follows timing-path records freed by its own buffer insertion. Replaying global placement
alone from the final layout's input, it crashed 8 times in 8 when repair was allowed to
rebuffer the memories' input nets, with one thread as with four, and never in 24 runs that
kept those nets untouched, as the committed settings do. It still happens now and then on a
full run; a rerun of the same job passes. [24-TOOL-BUGS](24-TOOL-BUGS.md) has both, with the
reproducer, and the other tool defects this design has met.

## Analysis scripts

| Script | Purpose |
| --- | --- |
| `scripts/frequency-headroom.sh` | Shortest passing clock period per corner: OpenSTA on a run's final netlist and parasitics with the sign-off constraints, with minimum pulse width; `DUTY=40` (or 60) checks a clock that is not high for exactly half the period |
| `scripts/compare-runs.sh` | Two harden runs compared: netlist and GDS SHA-256, every flow metric, and GDS geometry (KLayout's layout diff) |
| `scripts/power-workload.sh` | Workload power: gate-level simulation of three workloads, activity into OpenSTA |
| `scripts/clock_gating.py` | Flip-flops and latches behind a clock gate in a final netlist, each clock pin traced to the clock port or a gate |
| `scripts/sram_energy.py` | SRAM energy counted edge by edge from a VCD, per macro, using each macro liberty's per-state energies |
| `scripts/power_vcd.tcl` | OpenSTA power report from a VCD |
| `scripts/hold_sweep.tcl` | Hold endpoints against clock-uncertainty settings on a post-CTS database |
| `scripts/congestion_map.tcl` | One global-route pass and a congestion report on a placed database |
| `scripts/drc_map.py` | Maps detailed-route violations to regions of the die |
| `scripts/m1_fill_overlap.py` | Checks fill and decap cell Metal1 against signal wires |
| `scripts/check-env.sh` | Reports which tools are installed |

## FPGA build

[`fpga/`](../fpga/README.md) builds the same RTL for an FPGA, with plain flip-flops
(`ESC_NO_CG`) in place of the clock-gated banks and a block-RAM model of each SRAM macro.
It needs about 15,000 LUT4s, 5,300 flip-flops and three block RAMs on an ECP5, so a
25k-LUT part or larger. `fpga/estimate.sh` gives the size for Xilinx, ECP5
and iCE40 with Yosys, and `fpga/build.sh` places and routes the chip for the Radiona ULX3S
with yosys and nextpnr.

The board the design has run on is a Sipeed Tang Primer 25K, driven through the chip's
24 pins by a Raspberry Pi Pico W ([`fpga/tangprimer25k`](../fpga/tangprimer25k/README.md),
its own `build.sh`). The Pico runs the same bring-up script as the Tiny Tapeout demo board,
with a small shim (`barepico.py`) in place of the demo board's firmware.

## Host hardware

The reference host is the RP2350 on the Tiny Tapeout demo board, running MicroPython
(`sw/rp2350/bringup.py` and `escapement_demo.py`; `make_bundle.py` packs firmware images
and the model's predictions for them; [bring-up](16-BRING-UP.md)). Any microcontroller
that can drive SPI mode 0 works; the FPGA bench uses an RP2040 on a Pico W.
