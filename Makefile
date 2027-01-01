# Escapement: common entry points. RTL simulation needs Icarus Verilog and cocotb
# (test/requirements.txt); formal needs SymbiYosys; hardening needs Docker (docs/05-TOOLCHAIN.md).
PYTHON ?= python3
# replay.asm is a template: sw/esctape fills in its pins and trace, and its deadlines come
# from data, so it is checked by the replay tests instead of by escert.
FIRMWARE := $(filter-out firmware/replay.asm,$(wildcard firmware/*.asm))

.PHONY: help quickstart load translate chips-test rerun env sw-test bench-test cert contracts contract-rtl proof-table fw-mutants pad-audit judges test gl-test pin-test gl-pin-test cosim cosim-parallel host-test bringup-test unit-test line-test mon-test lint formal formal-quick formal-bmc formal-props formal-pdr formal-v2 formal-teeth equiv gds-equiv microscope puzzle-files puzzle-proofs mutation harden precheck clean

help:
	@echo "quickstart one program from its source to the RTL, about a minute (start here)"
	@echo "load       PROGRAM=mine/pulse.asm: a program of your own on the RTL, loaded over the SPI port"
	@echo "rerun      six slices of the checks, each beside the figure the README cites (~23 min on 4 cores; JOBS cores)"
	@echo "sw-test    assembler, ISS, certificate checker and bus-model tests (pytest)"
	@echo "bench-test the FPGA bench's scripts against the simulated chip (pytest, fpga/tangprimer25k)"
	@echo "translate  CHIP=folder: the chip whose Verilog is there as a program, checked against it (needs yosys, iverilog; writes folder/chip.asm)"
	@echo "chips-test the four chips of test/chips against their originals on the chip's RTL (needs verilator)"
	@echo "cert       static timing certificate for every firmware (escert)"
	@echo "contracts  timed contracts: compile each, validate it and its hand-written reference with the oracle,"
	@echo "           check admission certificates over firmware/, and replace a package live (CONTRACTS_OUT=dir; ~16 min)"
	@echo "contract-rtl  the generated contract images on the RTL against the ISS, then through the chip pins (~5 min)"
	@echo "proof-table  every certified lead beside the lead the ISS measures (RTL=file adds the RTL's)"
	@echo "fw-mutants timing bugs planted in the firmware: escert must reject every one that can fault"
	@echo "pad-audit  every co-simulation case with its pins delayed 0 to 3 ticks each way (pads and board)"
	@echo "judges     sigrok's protocol decoders read each case's pins, each with a control that must fail (needs sigrok-cli)"
	@echo "test       chip-level tests on the RTL (test/, as in CI)"
	@echo "gl-test    chip-level tests on a gate-level netlist (test/gate_level_netlist.v); SDF=<file> CLK_NS=20: with timing, every SDF error audited"
	@echo "pin-test   SWD, SPI target, NEC (25, 33, 50 MHz), two banks, a learned protocol and VGA Pong through the chip pins (gl-pin-test: on the netlist)"
	@echo "cosim      ISS vs RTL lockstep co-simulation (COSIM_SEEDS random programs, default 200)"
	@echo "cosim-parallel  the same, split over JOBS cores (default 8)"
	@echo "host-test  host SPI interface tests"
	@echo "bringup-test  sw/rp2350/bringup.py against the RTL on a simulated demo board (~30 min; 32 on the 3.4 run)"
	@echo "           (add SIM=verilator to any simulation target to run it on Verilator: 3-7x faster on the long ones)"
	@echo "unit-test  directed core tests"
	@echo "line-test  line unit RTL against the ISS model, every output every cycle (LINE_SEEDS, default 8)"
	@echo "mon-test   bus timing monitor RTL against its model (sw/esciss/monitor.py)"
	@echo "lint       Verilator lint of the core"
	@echo "formal     formal-quick, then the unbounded core proof split over JOBS cores (formal-pdr)"
	@echo "formal-quick  formal-bmc and formal-props"
	@echo "formal-bmc    the bounded core check from reset, one task per assertion group (BMC_JOBS side by side)"
	@echo "formal-props  cover, ahead, never-late, clock-gate, latch, configuration, live-write grant, line unit, capture unit, bus monitor and what the core hands it, host interface (X1-X11), tape path, digest, waiting-fetch (park) and instruction (isa) proofs"
	@echo "formal-v2  the v2 proofs: tripwires (esc_core tw), the line and capture units bounded from reset, non-interference (esc_ni_ind kind + base; esc_ni_units kind + base, 3.4), the tape macro, the tape path, the digest and the monitor from reset (3.4)"
	@echo "formal-teeth  known bugs planted one at a time (formal/teeth.sh): each proof they stand for must fail (TEETH_SHARD=K/N: every N-th from the K-th)"
	@echo "equiv      the gate-level netlist is sequentially equivalent to the RTL (yosys, ABC; ~6 min)"
	@echo "gds-equiv  the GDS read back (KLayout, cells by geometry) = sign-off netlist = RTL (RUN=runs/wokwi; ~6 min)"
	@echo "microscope which contexts reach each flip-flop and latch, on the GDS read back; redraws paper/fig/microscope.pdf and the site data (RUN=runs/wokwi; ~7-13 min)"
	@echo "puzzle-files the puzzle's GDS and VCD at a pinned commit, its netlist rebuilt (KLayout); then PUZZLE_REPO=\$$PWD/test/puzzle/build/puzzle for sw-test"
	@echo "puzzle-proofs the puzzle chip's netlist = its reference model = the Verilog escrtl translates, and eight controls caught (after puzzle-files; ~5 min)"
	@echo "mutation   RTL mutation campaign against the co-simulation (JOBS in parallel)"
	@echo "harden     local LibreLane harden with the pinned CI toolchain (TAG=name)"
	@echo "precheck   Tiny Tapeout precheck on a local harden (RUN=runs/name)"
	@echo "env        report which tools are installed"

env:
	@bash scripts/check-env.sh

# Assemble, certify, simulate and judge uart_tx (and refuse an impossible one), then load it
# into the chip's RTL over SPI: the same bytes on the pin, the same execution digest.
quickstart:
	$(PYTHON) scripts/quickstart.py
	cd test && $(MAKE) -B COCOTB_TEST_FILTER='test_load_and_run_uart_tx\|test_digest_matches_iss'

# quickstart, certificates and the admission kernel, the tools' tests, a lockstep slice, the
# outside judges and planted bugs, each printed beside its published figure (scripts/rerun.py;
# the container in .devcontainer has every tool it needs). JOBS given: that many cores, else
# every core up to 8
rerun:
	$(PYTHON) scripts/rerun.py $(if $(filter command line environment,$(origin JOBS)),--jobs $(JOBS))

# Uses every core when pytest-xdist is installed.
sw-test:
	cd sw && $(PYTHON) -m pytest -q $$($(PYTHON) -c "import xdist" 2>/dev/null && echo "-n auto") $(PYTEST_ARGS) tests
	cd sw && USB_PAIR=1 $(PYTHON) -m pytest -q tests/test_usb_hid.py

# The full contract run; the CI smoke tests are sw/tests/test_esccontract.py, test_escproof.py
# and test_packages.py, which sw-test runs.
CONTRACTS_OUT ?= contracts/results
CONTRACT_FILES = i2c-measured-50mhz i2c-fast-25mhz i2c-fmplus-50mhz spi-read-mode0-50mhz spi-read-mode3-50mhz
contracts:
	mkdir -p $(CONTRACTS_OUT)
	set -e; for c in $(CONTRACT_FILES); do \
	  PYTHONPATH=sw $(PYTHON) -m esccontract compile contracts/$$c.yaml --out $(CONTRACTS_OUT)/$$c --compare || \
	    test "$$c" = i2c-fmplus-50mhz; done
	PYTHONPATH=sw $(PYTHON) -m esccontract compile contracts/i2c-fmplus-50mhz.yaml --out $(CONTRACTS_OUT)/i2c-fmplus-1300ns \
	  --edit "controller.t_period_max=1300 ns"
	PYTHONPATH=sw $(PYTHON) -m esccontract compile contracts/i2c-fmplus-50mhz.yaml --out $(CONTRACTS_OUT)/fast-part \
	  --edit "controller.t_period_max=3 us" --edit "peer.data_valid=900 ns" --edit "peer.release=900 ns"
	PYTHONPATH=sw $(PYTHON) -m esccontract compile contracts/i2c-fmplus-50mhz.yaml --out $(CONTRACTS_OUT)/fast-part-ignore-peer \
	  --edit "controller.t_period_max=3 us" --edit "peer.data_valid=900 ns" --edit "peer.release=900 ns" --ignore-peer || true
	set -e; for m in 0 3; do \
	  PYTHONPATH=sw $(PYTHON) -m esccontract compile contracts/spi-read-mode$$m-50mhz.yaml --out $(CONTRACTS_OUT)/spi-mode$$m-1200ns \
	    --trials 80 --edit "peer.t_sck_high=1.2 us" --edit "peer.t_sck_low=1.2 us"; \
	  PYTHONPATH=sw $(PYTHON) -m esccontract compile contracts/spi-read-mode$$m-50mhz.yaml --out $(CONTRACTS_OUT)/spi-mode$$m-1180ns \
	    --edit "peer.t_sck_high=1.18 us" --edit "peer.t_sck_low=1.18 us" || true; done
	PYTHONPATH=sw $(PYTHON) -m escproof corpus --out $(CONTRACTS_OUT)/admission-corpus.json
	PYTHONPATH=sw $(PYTHON) -m eschost.reload_experiment --seeds 6 --out $(CONTRACTS_OUT)/reload.json

# the FPGA bench's own scripts under CPython, against the simulated chip of
# sw/tests/demoboard_mock.py (fpga/tangprimer25k/test_*.py; their conftest.py sets the paths)
bench-test:
	cd fpga/tangprimer25k && $(PYTHON) -m pytest -q $$($(PYTHON) -c "import xdist" 2>/dev/null && echo "-n auto") $(PYTEST_ARGS) .

cert:
	@cd sw && for f in $(FIRMWARE); do echo "== $$f"; $(PYTHON) -m escert ../$$f || exit 1; done

# RTL=file: the telemetry test/cosim/test_cosim.py records with COSIM_PROOF_OUT=file
proof-table:
	$(PYTHON) test/cosim/proof_table.py $(if $(RTL),--rtl $(RTL))

fw-mutants:
	$(PYTHON) test/mutation/fw_mutants.py --jobs $(JOBS)

pad-audit:
	$(PYTHON) test/cosim/pad_audit.py --jobs $(JOBS)

judges:
	$(PYTHON) test/cosim/judges.py --jobs $(JOBS)

test:
	cd test && $(MAKE) -B

pin-test:
	cd test && $(MAKE) -B COCOTB_TEST_MODULES=test_firmware_pins COCOTB_RESULTS_FILE=results_pins.xml

# (no waveform file: writing one makes this run take hours instead of minutes)
gl-pin-test:
	cd test && $(MAKE) -B GATES=yes FST=-none COCOTB_TEST_MODULES=test_firmware_pins COCOTB_RESULTS_FILE=results_pins.xml

# Generated contract images (docs/28-CONTRACTS.md) on the RTL: against the ISS at the core, then
# through the chip's pins; GATES=yes GL_NETLIST=... PDK_ROOT=... runs the pin test on a netlist.
contract-rtl:
	cd test/cosim && $(MAKE) -B COCOTB_TEST_MODULES=test_contract_rtl COCOTB_RESULTS_FILE=contract_rtl_results.xml
	cd test && CLK_NS=20 $(MAKE) -B COCOTB_TEST_MODULES=test_contract_pins COCOTB_RESULTS_FILE=results_contract_pins.xml

# SDF=<a harden's final/sdf/<corner>/*.sdf> (with CLK_NS): with timing, then test/sdf_audit.py, since
# Icarus reports an SDF error without failing the run and one may mean part of the file went unread
# (docs/24-TOOL-BUGS.md): every SDF error and warning must be a known, harmless kind.
gl-test:
ifeq ($(SDF),)
	cd test && $(MAKE) -B GATES=yes
else
	mkdir -p test/sim_build
	cd test && { $(MAKE) -B GATES=yes SDF=$(abspath $(SDF)) > sim_build/gl_sdf.log 2>&1; s=$$?; \
	  cat sim_build/gl_sdf.log; exit $$s; }
	$(PYTHON) test/sdf_audit.py test/sim_build/gl_sdf.log test/sim_build/gl_sdf_prep
endif

cosim:
	cd test/cosim && $(MAKE) -B

JOBS ?= 8
cosim-parallel:
	$(PYTHON) test/cosim/run_parallel.py --jobs $(JOBS)

host-test:
	cd test/host && $(MAKE) -B

bringup-test:
	cd test/bringup && $(MAKE) -B

# PROGRAM=mine/pulse.asm: a program of your own, written into the chip's RTL over its SPI port by the
# board's script and compared with the simulator (docs/30-TUTORIAL.md).
load:
	@test -f "$(PROGRAM)" || { echo "make load PROGRAM=path/to/program.asm"; exit 1; }
	@cd sw && $(PYTHON) -m escert "$(abspath $(PROGRAM))"
	@cd test/bringup && LOAD_PROGRAM="$(abspath $(PROGRAM))" COCOTB_LOG_LEVEL=WARNING $(MAKE) -s -B \
	  COCOTB_TEST_MODULES=load_program COCOTB_RESULTS_FILE=results_load.xml

# CHIP=a folder with a small chip's Verilog: drafts its chip.yaml if there is none, writes its program to
# chip.asm (and chip_2.asm, if it takes two) and plays inputs to both (sw/escrtl). YOSYS=path if it is not on PATH
YOSYS ?= yosys
translate:
	@test -d "$(CHIP)" || { echo "make translate CHIP=path/to/folder"; exit 1; }
	cd sw && $(PYTHON) -m escrtl "$(abspath $(CHIP))" --yosys "$(YOSYS)" -o "$(abspath $(CHIP))/chip.asm" --check

chips-test:
	$(PYTHON) test/chips/run.py $(CHIPS_ARGS)

unit-test:
	cd test/rtl_unit && $(MAKE) -B

line-test:
	$(PYTHON) test/line/run.py --jobs $(JOBS)

mon-test:
	cd test/mon && $(MAKE) -B

# Verilator only: no simulator or cocotb needed (test/rtl_unit's own lint target is the same check)
LINT_SRC := $(addprefix src/,esc_core.v esc_ctx.v esc_pins.v esc_cap.v esc_mon.v esc_line.v esc_greg.v)
lint:
	verilator --lint-only -Wall --top-module esc_core $(LINT_SRC)

formal: formal-quick formal-pdr

# SKIP=1: skip each proof whose inputs (its .sby, the files it lists, the tools) match its
# last PASS (formal/fcache.py); every skip is printed. For iterating, never for a release.
SKIP_FLAG = $(if $(SKIP),--skip)
# SHARD=K/N: the K-th of N shares of a target's proofs, dealt by their times in CI (formal/costs.json)
SHARD_FLAG = $(if $(SHARD),--shard $(SHARD))
PROOF_JOBS ?= 1

# the unbounded core proof, one PDR task per assertion group, JOBS side by side.
# FORMAL_HISTORY=FILE (an earlier FORMAL_JSON): a group that passed there is limited to 10x
# its solver time (at least 600 s), so a proof that stops converging fails in minutes.
formal-pdr:
	cd formal && $(PYTHON) split_core.py $(SKIP_FLAG) $(SHARD_FLAG) --jobs $(JOBS) $(if $(FORMAL_TIMEOUT),--timeout $(FORMAL_TIMEOUT)) \
	  $(if $(FORMAL_JSON),--json $(abspath $(FORMAL_JSON))) $(if $(FORMAL_HISTORY),--history $(abspath $(FORMAL_HISTORY)))

formal-quick: formal-bmc formal-props

# the bounded core check from reset (esc_core.sby bmc's depth), one task per assertion group
# (formal/split_bmc.py, boolector), BMC_JOBS side by side: each solver can need about 2.5 GB
BMC_JOBS ?= 1
formal-bmc:
	cd formal && $(PYTHON) split_bmc.py $(SKIP_FLAG) $(SHARD_FLAG) --jobs $(BMC_JOBS) $(if $(BMC_JSON),--json $(abspath $(BMC_JSON))) \
	  $(if $(BMC_HISTORY),--history $(abspath $(BMC_HISTORY)))

# each proof runs (fcache.py runs them all and fails if any fails)
formal-props:
	cd formal && $(PYTHON) fcache.py $(SKIP_FLAG) $(SHARD_FLAG) --jobs $(PROOF_JOBS) esc_core.sby:cover esc_core.sby:ahead esc_ctx.sby:kind esc_ctx.sby:cover esc_gate.sby:kind esc_gate.sby:cover esc_pins.sby:kind esc_pins.sby:cover \
	  esc_greg.sby esc_lreg.sby esc_host.sby esc_top.sby esc_line.sby:kind esc_mon.sby:kind esc_mon.sby:cover \
	  esc_cap.sby:kind esc_cap.sby:cover \
	  esc_core.sby:park esc_core.sby:park_cover esc_core.sby:isa_flow esc_core.sby:isa_regs esc_core.sby:isa_vals esc_core.sby:isa_time esc_core.sby:isa_head \
	  esc_core.sby:isa_tail esc_core.sby:isa_tel esc_core.sby:isa_flag esc_core.sby:isa_unit esc_core.sby:isa_hand esc_core.sby:isa_grid esc_core.sby:isa_cover \
	  esc_core.sby:monh esc_core.sby:monh_cover \
	  esc_host_check.sby:kind esc_host_check.sby:kind_open esc_host_check.sby:cover esc_host_check.sby:cover_spec \
	  esc_core.sby:tape esc_core.sby:tape_cover esc_tape_macro.sby:cover esc_core.sby:dg esc_core.sby:dg_cover

# v2: the tripwire proof, the line unit bounded from reset (depth 32), and non-interference
# for live reload, by induction (kind) and bounded from reset (base); the tape macro (Y9,
# bounded only), the tape path from reset (tape_bmc, about 2 minutes) and the digest from
# reset (dg_bmc, about 9 minutes), and the monitor from reset (esc_mon bmc, about 3 minutes;
# monh_bmc, seconds). export_widths.sh runs first: the NI environment unpacks the core's
# formal exports by field width (v3)
formal-v2:
	bash formal/export_widths.sh
	cd formal && $(PYTHON) fcache.py $(SKIP_FLAG) $(SHARD_FLAG) --jobs $(PROOF_JOBS) esc_core.sby:tw esc_line.sby:bmc esc_cap.sby:bmc esc_ni_ind.sby:kind esc_ni_ind.sby:base \
	  esc_under.sby:kind2 esc_under.sby:cover esc_under.sby:last esc_under_rev.sby:lu esc_under_ni.sby:kind esc_under_ni.sby:base esc_under_ni.sby:lu esc_under_ni.sby:lubase \
	  esc_ni_units.sby:kind esc_ni_units.sby:base esc_tape_macro.sby:bmc esc_core.sby:tape_bmc esc_core.sby:dg_bmc \
	  esc_mon.sby:bmc esc_core.sby:monh_bmc

formal-teeth:
	bash formal/teeth.sh

equiv:
	bash formal/equiv.sh

gds-equiv:
	bash formal/gds_equiv.sh $(RUN)

microscope:
	bash test/microscope/run.sh $(RUN)

puzzle-files:
	bash test/puzzle/fetch.sh

puzzle-proofs:
	bash test/puzzle/small/prove.sh
	bash test/puzzle/prove_all.sh test/puzzle/build/puzzle

mutation:
	$(PYTHON) test/mutation/run_mutants.py --jobs $(JOBS)

TAG ?= wokwi
harden:
	bash scripts/local-harden.sh --tag $(TAG)

RUN ?= runs/wokwi
precheck:
	bash scripts/local-precheck.sh $(RUN)

# the simulation builds and results, every SymbiYosys work directory (formal/esc_*/, as
# .gitignore has it) and the generated split scripts
clean:
	rm -rf test/sim_build test/*/sim_build \
	  test/results.xml test/results_*.xml test/*/results.xml test/cosim/results_*.xml test/cosim/cells_results_*.xml test/cosim/cosim_failures
	rm -rf formal/esc_*/ formal/esc_core_split.sby formal/esc_core_bmcsplit.sby formal/equiv_build \
	  formal/gds_equiv_build test/microscope/build test/puzzle/build
