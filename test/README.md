# Tests

The simulations of the chip. [Verification](../docs/04-VERIFICATION.md) says what they establish. The assembler's, the
certificate checker's and the bus models' own tests are in [`sw/tests`](../sw/tests), and the proofs in
[`formal`](../formal).

The testbenches use [cocotb](https://docs.cocotb.org/) (`pip install -r test/requirements.txt`) with Icarus Verilog
13. Every target runs from the top of the repository.

## Folders

| Folder | Target | What runs there |
| --- | --- | --- |
| [`test/`](.) | `make test` | The whole chip through its pins ([`test.py`](test.py)): load over SPI, run, compare the digest with the simulator's, capture and stream, reload a context, use the four pages, and talk to a host as slow as a bit-banged one |
| | `make pin-test` | Nine firmware tests through the same pins ([`test_firmware_pins.py`](test_firmware_pins.py)) |
| [`cosim/`](cosim) | `make cosim-parallel` | The core in lockstep with the [simulator](../sw/esciss/README.md): the library with its bus models, directed cases and random programs, with the [instruction checker](../formal/esc_isa_check.v) on every commit. A plain `make cosim` runs the same in one process, but prints the checker's failures without failing on them |
| | `make proof-table`, `make judges`, `make pad-audit` | The same library cases on the simulator: certified leads beside measured ones, other people's decoders reading the pins, and pins that are one to three ticks late |
| | `make contract-rtl` | The programs [compiled from contracts](../docs/28-CONTRACTS.md), on the core and through the pins |
| [`rtl_unit/`](rtl_unit) | `make unit-test`, `make lint` | Directed tests of the core, one rule of the specification at a time |
| [`host/`](host) | `make host-test` | The SPI host interface alone, malformed frames and the highest SCK included |
| [`line/`](line) | `make line-test` | The line unit alone against its model, every output on every edge |
| [`mon/`](mon) | `make mon-test` | The bus monitor alone against its model. The test fails if some kind of event never happened |
| [`bringup/`](bringup) | `make bringup-test`, `make load PROGRAM=…` | The board's own [bring-up script](../docs/16-BRING-UP.md) on the RTL. `load` puts one program of yours through it ([tutorial](../docs/30-TUTORIAL.md)) |
| [`mutation/`](mutation) | `make mutation`, `make fw-mutants` | Faults planted in the RTL, and timing bugs planted in the programs. `judge_probe.py` looks for checks in the bus models that no test ever trips |
| [`pairs/`](pairs) | `python test/pairs/run.py` | [Two independently written programs as one pair](../docs/32-UNDERSTUDY.md#two-programs), on the whole chip in Verilator: random traffic, stops, crashes, and changed programs against the difference flag: 3,520 with one bit changed, 397 with one source line. `--quick` takes a tenth |
| | `python test/pairs/joined.py` | What a hard stop costs `can_tx`, which builds its frame on the tape, once [a copy has joined alone](../docs/32-UNDERSTUDY.md#when-a-copy-joins-alone), on the simulator |
| [`pallet/`](pallet) | `python test/pallet/run.py` | [A control link of our own](../docs/35-PALLET.md) between two whole chips in Verilator, one wire and two clocks: stops, restarts and noise, every word against the regulator worked out in Python |
| [`microscope/`](microscope) | `make microscope` | [Which contexts reach each flip-flop](../docs/04-VERIFICATION.md#non-interference-under-a-microscope), on the netlist read back from a GDS |
| [`puzzle/`](puzzle) | `make puzzle-files`, `make puzzle-proofs` | The [puzzle chip](../docs/26-PUZZLE-CHIP.md): its netlist from the GDS, two proofs against a model, and five controls that must fail. `small/` has the Verilog that `escrtl` translates, proved equal to the model |

## Options

| Setting | Effect |
| --- | --- |
| `SIM=verilator` | Runs on Verilator 5.036 or later, three to seven times faster on the long suites. Icarus is the reference |
| `CELLS=yes` | The process's own clock gate and latch cells in place of their behavioural models. Needs `PDK_ROOT` |
| `JOBS=N` | Processes side by side, for the targets that split their work |
| `COSIM_CASES=main` | Leaves out the second held-out round, whose 97 cases take hours. `round2` runs only those, `judges` its second judges and `round3` the third round's cases |
| `COSIM_SEEDS`, `LINE_SEEDS` | Number of random programs (200 by default) and of line unit runs (8) |
| `BRINGUP_FIRMWARE=all` | The whole library in the bring-up test, in place of four programs |
| `COCOTB_TEST_FILTER=…` | Only the tests whose names match |

`make test` and `make pin-test` write `test/tb.fst`, which GTKWave opens with `gtkwave tb.fst tb.gtkw`.

## On a netlist

`make harden` builds a layout in Docker. Copy its netlist and run the chip tests on it, with `PDK_ROOT` at the [pinned
IHP kit](../docs/05-TOOLCHAIN.md):

```sh
cp runs/wokwi/final/nl/tt_um_escapement.nl.v test/gate_level_netlist.v
make gl-test                                                              # no delays
make gl-test SDF=runs/wokwi/final/sdf/<corner>/<file>.sdf CLK_NS=20       # the layout's delays, at 50 MHz
make gl-pin-test
```

Icarus carries on after an error in a delay file, so a run may pass with part of its delays missing ([tool
bugs](../docs/24-TOOL-BUGS.md)). [`sdf_prep.py`](sdf_prep.py) removes the causes we know from copies of the files, and
[`sdf_audit.py`](sdf_audit.py) fails the run unless every error left is of one harmless kind. [`power.py`](power.py)
records a netlist's switching activity for [the power figures](../docs/15-POWER.md).
