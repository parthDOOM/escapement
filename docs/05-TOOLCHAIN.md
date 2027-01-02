# Toolchain

Our own tools take a protocol to a program that runs on the chip. The tools that build and check the chip are other
people's, each pinned to an exact revision, so that a layout, a proof or a simulation can be repeated with the tools
that produced it, on GitHub or on a laptop.

[Our tools](#our-tools) ·
[Versions](#versions) ·
[Setting up](#setting-up) ·
[What each check needs](#what-each-check-needs) ·
[Continuous integration](#continuous-integration) ·
[Layout](#layout) ·
[FPGA image](#fpga-image) ·
[Boards](#boards) ·
[Analysis scripts](#analysis-scripts)

## Our tools

They are Python, need only PyYAML beside it, and run from `sw/` as `python -m NAME`. The [tutorial](30-TUTORIAL.md)
uses the first three on one program, from an empty file into the chip.

| Tool | Takes | Gives | More |
| --- | --- | --- | --- |
| `escasm` | assembly | the image: program words, pins and contexts, first tape contents | [Instruction set](02-ISA.md#assembly) |
| `esciss` | an image or assembly | a cycle-exact run on the simulator | [Tutorial](30-TUTORIAL.md) |
| `escert` | assembly | a lower bound on how early every event is queued, or inputs that make the program fault | [Certificates](33-CERTIFICATES.md) |
| `escgen` | a table of symbols and durations | a transmitter in assembly, or with `--rx` a receiver for a pulse code | [Protocols as data](18-PROTOCOLS-AS-DATA.md) |
| `esclearn` | a recording | such a table, and the words of every frame | [Learning](20-LEARN.md) |
| `esccontract` | rules on the wire, each with its bound | an I²C or SPI program that keeps them, or the bound that rules it out | [Contracts](28-CONTRACTS.md) |
| `escrtl` | the Verilog of a small chip | a program that does the same on the pins | [Chips from their Verilog](34-CHIPS-FROM-VERILOG.md) |
| `escproof` | an image | a certificate that a 337-line kernel checks before loading | [Admission certificates](28-CONTRACTS.md#admission-certificates) |
| `esctape` | a recording | a file for PulseView or GTKWave, or an image that plays it back | [Capture and replay](17-INSTRUMENT.md) |

[`esc`](36-PROJECTS.md) puts the assembler, the checkers and the simulator behind one command. A project says what a
device has to do and what its other end has to see, and `esc` builds it, checks it, runs it against a model of that
other end and takes it to a board.

Three more are libraries. `eschost` loads, starts, reloads and swaps programs over the [host link](12-HOST-PROTOCOL.md)
and says [which copy of a pair may end](32-UNDERSTUDY.md#which-copy-may-end), `escmodels` has the [devices at the other
end of the wire](31-PROTOCOLS.md#how-they-are-tested) for the simulator and the RTL, and `escprobe` [measures an I²C
device](20-LEARN.md#asking-a-device). On a board, `rp2350/bringup.py` does the [loading and comparing](16-BRING-UP.md).

The examples are the library's 107 programs in [`firmware/`](../firmware), the tables in [`protocols/`](../protocols)
and the contracts in [`contracts/`](../contracts). Beside the library, [`firmware/pallet/`](../firmware/pallet) is
[our own control link](35-PALLET.md), [`firmware/chips/`](../firmware/chips) has the programs translated from
[other chips' Verilog](34-CHIPS-FROM-VERILOG.md), and [`firmware/pairs/`](../firmware/pairs) the [two programs written
independently](32-UNDERSTUDY.md#two-programs) to one page of rules.

[`isa/isa.yaml`](../isa/isa.yaml) holds the instruction encodings, and nothing else is shared between the assembler,
the simulator, the RTL and the proofs. The assembler and the simulator read it, the constants of the proofs'
instruction checker are generated from it, and the RTL's decoder has a separate copy of its own. What an
instruction does is written separately in the RTL, in the simulator and in the checker, so that one mistake cannot
pass in all three.

## Versions

[`scripts/versions.txt`](../scripts/versions.txt) has the full hashes. The workflows name the shuttle's action and
tools by commit, so an upstream change cannot alter a result without a change here.

| | Version | Used for |
| --- | --- | --- |
| Tiny Tapeout action | `tt-gds-action` `cb8b422` | layout, precheck, gate-level test |
| Tiny Tapeout support tools | `tt-support-tools` `18d8371` | tile template, precheck rules |
| LibreLane | 3.1.0, with OpenROAD 26.4.post5 and Yosys 0.72 in its container | layout |
| Process kit | IHP-Open-PDK `e73adb4`, SG13CMOS5L | layout, sign-off, cell models |
| OSS CAD Suite | 4 October 2026: Yosys 0.69+190, SymbiYosys, Verilator, nextpnr | proofs, lint, equivalence, FPGA image |
| Icarus Verilog | 13.0, built from its tag | simulation |
| Python, cocotb, pytest | 3.11, 2.1.0, 8.4.2 | tests, assembler, simulator, `escert` |
| sigrok, tshark, rtl_433 | Ubuntu 24.04's; other decoders by commit in [`outside_decoders.sh`](../test/cosim/outside_decoders.sh) | outside decoders |

Version 4.0 is signed off on the shuttle's flow as it has stood since 23 December.

Icarus 12, the version Ubuntu ships, gives unknown values on the process's cell models. A campaign run on it once
counted every simulation failure as a caught fault, so both the setup script and CI build version 13.

## Setting up

[Our tools](#our-tools) run on Windows, macOS and Linux with Python 3.10 or later and
[`test/requirements.txt`](../test/requirements.txt). For the checks and the layout, on Linux or WSL2, x86-64:

```sh
bash scripts/setup-wsl.sh     # OSS CAD Suite, Icarus 13 and a Python 3.11 environment, into ~/eda
source ~/eda/env.sh
make env                      # which tools were found
make help                     # every test, proof and layout target
```

[`.devcontainer`](../.devcontainer/Dockerfile) is a container with everything `make rerun` needs. A GitHub Codespace
on the repository builds the same one:

```sh
docker build -f .devcontainer/Dockerfile -t escapement-rerun .
docker run --rm -v "$PWD:/work" -w /work escapement-rerun make rerun
```

## What each check needs

| Target | Tools beyond Python 3.11 with [`test/requirements.txt`](../test/requirements.txt) |
| --- | --- |
| `cert`, `proof-table`, `pad-audit`, `contracts`, `fw-mutants` | none |
| `sw-test`, `bench-test` | none; the tests that need sigrok or a finished layout are skipped without them |
| `quickstart`, `load`, `test`, `pin-test`, `unit-test`, `host-test`, `mon-test`, `line-test`, `bringup-test`, `cosim-parallel`, `contract-rtl` | Icarus Verilog 13, or Verilator with `SIM=verilator` |
| `judges` | sigrok-cli, tshark, rtl_433 and the decoders of `outside_decoders.sh` |
| `rerun` | Icarus Verilog 13 and the tools of `judges` |
| `lint`, `chips-test` | Verilator |
| `translate` | Yosys and Icarus Verilog |
| `formal`, `formal-v2`, `formal-teeth` | SymbiYosys and its solvers, about 2.5 GB of memory for each bounded task |
| `gl-test`, `gl-pin-test`, anything with `CELLS=yes` | Icarus Verilog 13 and the process kit |
| `equiv` | Yosys and ABC |
| `gds-equiv`, `microscope` | the same, and KLayout's Python module; the microscope's figure also needs matplotlib |
| `harden`, `precheck` | Docker |

[Verification](04-VERIFICATION.md#rerunning) says what each one establishes.

## Continuous integration

| Workflow | Starts on | Jobs |
| --- | --- | --- |
| `test` | every push to master; on other branches, a push that changes more than documentation | lint; chip tests; software tests on three machines; everything else that needs no layout; the second held-out round on four machines |
| `formal` | the RTL and the proofs | 17: property proofs in four shares, the unbounded core proof in four, the bounded one in three, planted bugs in six |
| `gds` | the RTL, the memories, the settings and what the chip tests load | two: the layout; then the precheck, gate-level tests and both equivalence proofs on it (D-102) |
| `mutation` | the RTL, its tests and the simulator | 80 shares, each checking first that the unmodified design passes; the controls beside them |
| `fw-mutants` | the programs, `escert`, the simulator, the bus models | 24 shares |
| `docs` | any push | builds Tiny Tapeout's datasheet; checks every relative link and every listed bench file |
| `equivalence` | by hand | the newest layout with the same RTL, after a change to that proof alone |
| `site` | the last of a master commit's workflows to finish, or a release | this project's site and its results page |

The proofs take about 40 hours on one of GitHub's machines, and a job there may take six, so each proof goes to a
share by the time it took before ([`formal/costs.json`](../formal/costs.json)). The mutation campaign is divided the
same way.

GitHub runs 40 of our jobs at a time, in the order they arrive. The campaigns therefore queue from a job of their own,
a few seconds after the checks that decide a change. A campaign does not run again for a commit it has passed (D-69).

The layout job retries only if OpenROAD's placer crashes, a [known fault](24-TOOL-BUGS.md) that a second run does not
repeat. It keeps the logs of the attempt that failed. Any other failure ends the job.

## Layout

[`scripts/local-harden.sh`](../scripts/local-harden.sh) runs the same flow as CI on every core of the machine.
[Physical design](03-PHYSICAL-DESIGN.md#reproducing-it) shows a full run. For an experiment, any setting can be given
on the command line and the flow stopped after any step:

```sh
scripts/local-harden.sh --tag trial --to OpenROAD.ResizerTimingPostCTS PL_TARGET_DENSITY_PCT=65
```

OpenROAD's detailed router gives the same result with any number of threads, and since version 3.0 every layout CI
built from scratch has had the local netlist, byte for byte. [24-TOOL-BUGS](24-TOOL-BUGS.md) has the faults we met in
the tools, how each shows itself, and what we do about it.

## FPGA image

[`fpga/`](../fpga/README.md) builds the chip's RTL for an FPGA. Clock gates and latches become plain flip-flops
(`ESC_NO_CG`), and each SRAM becomes block RAM with the same timing. Every bench runs on the Sipeed Tang Primer 25K,
with an image built with Yosys and nextpnr by [`fpga/tangprimer25k/build.sh`](../fpga/tangprimer25k/build.sh).

With the tools' defaults the version 4.0 image reached 45.1 MHz, too slow for full-speed USB, which runs it at 48 MHz.
Three changes took the estimate to 59.2:

- Yosys maps logic for every Gowin family with the delays of the GW1N, two to three times those of the GW5A on this
  board. The build gives it the GW5A's.
- The logic is rebalanced for depth before mapping. The deepest path then has 19 lookup tables in series.
- nextpnr's router took detours of 3 to 6 ns between neighbouring tiles. On one placement, slower than the 45.1 MHz
  one, its alternative weights alone gave 49.6 MHz instead of 35.8.

The image with the corrected bus monitor (D-101) takes 15,043 LUTs. Which placement of it runs at 50 MHz is decided on
the board, because nextpnr's estimate is [no guide](../fpga/tangprimer25k/README.md#the-image).

The build fails if the image is slower than 50 MHz, if its clock leaves the global network, if the clock's skew
exceeds 0.05 ns, or if the half-tick sampler's path takes more than half a cycle. nextpnr's report leaves that path
out, since it runs from a falling edge to a rising one, so [`clkskew.py`](../fpga/tangprimer25k/clkskew.py) adds it up
from the routed delays. `fpga/build.sh` builds the chip for a Radiona ULX3S, and `fpga/estimate.sh` gives its size on
other families.

## Boards

| Board | Role | Software |
| --- | --- | --- |
| Tiny Tapeout demo board | host of the finished chip | `sw/rp2350/bringup.py`, MicroPython ([bring-up](16-BRING-UP.md)) |
| Raspberry Pi Pico W | host of the FPGA bench | the same script, with `barepico.py` in place of the demo board's firmware; MicroPython 1.24.1 |
| Sipeed Tang Primer 25K | the chip | the image above, loaded with openFPGALoader |
| ESP32 | the other end of the wire | a sketch built with arduino-cli and Espressif's core 4.0.0 ([bench](../fpga/esp32/README.md)) |

Any microcontroller with SPI mode 0 can be the host.

## Analysis scripts

| Script | Gives |
| --- | --- |
| `scripts/frequency-headroom.sh` | shortest passing clock period at each corner; `DUTY=40` for an uneven clock |
| `scripts/compare-runs.sh` | two layouts compared: netlist, metrics, geometry |
| `scripts/power-workload.sh`, `power_vcd.tcl` | power of three workloads from gate-level activity |
| `scripts/sram_energy.py` | energy of each SRAM, counted edge by edge |
| `scripts/clock_gating.py` | which flip-flops and latches of a netlist are behind a clock gate |
| `scripts/m1_fill_overlap.py` | Metal1 of filler and logic cells against the wires |
| `scripts/hold_sweep.tcl`, `congestion_map.tcl`, `drc_map.py` | hold endpoints, routing congestion and routing errors on a layout in progress |
| `scripts/layout_figures.py`, `takeover_figure.py`, `line_unit_figure.py`, `puzzle_figure.py`, `tutorial_figure.py` | the figures of the physical design, understudy, line unit, puzzle chip and tutorial pages, from layouts and simulator runs |
| `scripts/ci_budget.py` | how long CI will take to route a layout |
