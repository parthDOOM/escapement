# Tests

All RTL tests use [cocotb](https://docs.cocotb.org/) with Icarus Verilog
(`pip install -r requirements.txt`). Each directory has its own Makefile; the top-level
`Makefile` has a target for each. Any of them also runs on Verilator 5.036 or later with
`SIM=verilator` (options in `sim.mk`), several times faster on the long suites; Icarus
is the default and the reference.

| Directory | Make target | What it checks |
| --- | --- | --- |
| `test/` | `make test`, `make gl-test` | The whole chip through its pins (`tb.v`, `test.py`): identity over SPI, loading and running UART firmware, the execution digest against the ISS, the logic analyser, and a slow bit-banged host like the demo board's. Runs on the RTL, or on the gate-level netlist with `GATES=yes` |
| `test/` | `make pin-test`, `make gl-pin-test` | `test_firmware_pins.py`: SWD, the SPI target in modes 0 and 3, NEC infrared at 25, 33 and 50 MHz, two banks at once, a learned NEC protocol and VGA Pong, loaded over SPI and run against their bus models through the chip's pins, on the RTL or on the gate-level netlist |
| `line/` | `make line-test` | The line unit RTL alone against the simulator's model, every output on every cycle, on random stimulus that follows the core's rules (`LINE_SEEDS`, default 8); `CELLS=yes` for the clock-gated build |
| `cosim/` | `make cosim`, `make cosim-parallel` | Lockstep co-simulation of the core against the Python ISS: every commit, every pin on every tick, debug state and all 256 tape words, for every firmware with its bus models and for random programs (`COSIM_SEEDS`, default 200), with the instruction checker `formal/esc_isa_check.v` held to every commit as well (`ISA=no` leaves it out). `cosim-parallel` runs the same comparisons split across `JOBS` cores, and fails a job on a failed check (`isa_fail.py`), which a plain `make cosim` only prints |
| `host/` | `make host-test` | The host SPI interface: status, memory round trips at the SCK limit and with jitter, configuration, start and stop, debug reads, mailboxes, malformed frames and tape access |
| `bringup/` | `make bringup-test` | The silicon bring-up script `sw/rp2350/bringup.py`, stages 0–6, against the RTL of the whole chip on a simulated demo board (`tb_bringup.v`), and a stale bundle failing stage 5 ([bring-up](../docs/16-BRING-UP.md)) |
| `rtl_unit/` | `make unit-test`, `make lint` | Directed tests of the core for each instruction class, admission rule and lifecycle case; Verilator lint |
| `mon/` | `make mon-test` | The bus timing monitor RTL alone against the simulator's model, every read on every cycle: random pins and rules, starts, stops and clears, a stretch that saturates a violation count and one interval longer than the 16-bit count; it fails if any kind of event never happened |
| `mutation/` | `make mutation` | Mutation campaign: each mutant is a one-line change to a copy of `src/`, run against the suites that can see the mutated file, cheapest first, and proved equivalent if none fails ([verification](../docs/04-VERIFICATION.md#mutation-testing)); `JOBS` mutants at a time |
| `power.py` | via `scripts/power-workload.sh` | Gate-level workloads that produce switching activity for power analysis |
| `puzzle/` | `make puzzle-files`, `make puzzle-proofs` | The puzzle chip: its netlist rebuilt from the puzzle's GDS at a pinned commit (hash-checked), proved equal to the reference model `starchip_ref.v` (parts A and C, both values of the undriven net) with five controls that must fail; part B, the board's uniqueness, runs with the software tests |
| `microscope/` | `make microscope` | Non-interference on the gate netlist read back from a hardened GDS: 64 lanes, each context's program changed within the reload guard, every flip-flop and latch watched; fails for want of evidence as well as on a crossing |
| `cosim/escert_diff.py`, `cosim/test_escdiff.py` | by hand | The escert differential campaign (docs/04): certificates against ISS runs, and the certified programs again in lockstep with the RTL |

## Gate-level simulation

Harden the design (`make harden`), copy the final netlist
(`runs/<tag>/final/nl/tt_um_escapement.nl.v`) to `test/gate_level_netlist.v`, and run
`make gl-test` with `PDK_ROOT` pointing at the pinned IHP-Open-PDK. With timing:
`make gl-test SDF=runs/<tag>/final/sdf/<corner>/<file>.sdf CLK_NS=20`. `sdf_prep.py` makes the
harden's SDF and netlist readable by Icarus, and `sdf_audit.py` then accounts for every SDF error
the run printed (Icarus reports one without failing the run; [tool bugs](../docs/24-TOOL-BUGS.md)).

## Waveforms

The chip-level tests write `tb.fst`; open it with GTKWave (`gtkwave tb.fst tb.gtkw`) or
Surfer.
