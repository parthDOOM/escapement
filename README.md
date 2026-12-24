# Escapement

![Annotated render of the Escapement v3.4.2 layout: the logic on the left, the data tape SRAM at the top right and the program SRAM below it](docs/img/usb-full-die-annotated.png)

**Escapement is a chip that speaks hardware protocols as small programs, and checks, before a
program runs, that every edge it schedules will come out on time, or names the ones it cannot
promise.**

It is an entry to the [Jane Street protocol emulator competition](https://blog.janestreet.com/protocol-emulator-asic-competition/),
built for IHP's 130 nm SG13CMOS5L process as an 8 × 4 tile Tiny Tapeout design. The chip knows
nothing about UART, I²C or USB. It knows how to change a pin at a chosen clock tick, how to read
a pin at a chosen tick, and how to refuse a request it cannot meet instead of carrying it out
late. Each protocol it speaks is a program, so a protocol it was not built for needs a new
program, not a new chip.

## In five answers

| Question | Answer | Shown in |
| --- | --- | --- |
| Can it run protocols it was not designed for? | Yes, so far. Eight protocols were drawn at random from a public pool of 24 after version 3.1 was tagged, and all eight fit with the chip unchanged. Seven were judged on the FPGA: the M-Bus slave answered a live master, and the other six were judged on the chip's side of the bus, with no device attached. The pool's other sixteen then fit version 3.4.1, by one author and in simulation, and ran on the FPGA with version 3.4.2 as library programs, with no device attached; two are marked FAIL by the round's own rule for a control they miss. A later audit found faults in four of the eight, and a review found more in the sixteen, that the rounds' checks had missed; they are fixed. The library has 107 programs for 62 protocols. | [Held-out round](heldout/RESULTS.md) · [Round 2](heldout/round2/RESULTS.md) · [The protocols](docs/31-PROTOCOLS.md) · [Firmware guide](docs/14-FIRMWARE-GUIDE.md) |
| What does this architecture make possible? | Pin changes are queued with an absolute deadline and checked when they are issued, so a late edge at the pin registers becomes a reported fault, not a silent glitch. That lets a static checker bound each program's timing before it runs, lets I²C and SPI firmware be compiled from their timing rules, and lets one program be replaced while another keeps its timing. | [Write-up](docs/00-WRITEUP.md) · [Timed contracts](docs/28-CONTRACTS.md) |
| How is it verified? | Formal proofs (SymbiYosys) of the deadline property, for all time, and of all 55 instructions against the specification. The routed netlist, and one read back from the final layout's wiring and cell pins, are proved equivalent to the RTL. Simulator and RTL run in lockstep, mutation testing covers RTL and firmware, outside protocol decoders read the pins, and programs are run against recordings of 21 real devices, from a USB PD charger to an SD card. A static checker, `escert`, certifies every program's timing; it is tested, not itself proved. | [Verification](docs/04-VERIFICATION.md) |
| What runs on hardware? | The chip's RTL on an FPGA (Tang Primer 25K). On 23 December version 3.4.2 ran there: all 107 library programs matched the model at 25 MHz, and four faults that version 3.4.1 shows on the same board were gone. The chip typed lines into a laptop as a USB keyboard at low and at full speed, answered the laptop's ping over 10BASE-T, debugged an RP2040 over SWD, and ran DOOM as its display and sound processor. A controller compiled from a timed contract, admission by certificate and live reload passed there too. SWD, DOOM and the measured I²C benches were not repeated: nothing version 3.4.2 changed affects them. They ran last on version 3.4.1, on 22 December. | [Bench records](fpga/results/) · [Write-up §8](docs/00-WRITEUP.md#8-on-the-bench) |
| What are the limits? | The guarantee holds at the pin registers; pads and the board add their own delay. A context issues one instruction every 4 clock ticks (2 when paired), which sets clock floors and rate ceilings. One line unit and one bus monitor serve all four contexts. `escert` and the admission kernel are tested, not proved. USB and 10BASE-T need a few external resistors and capacitors, and Ethernet a dedicated clock. Live reload was checked on the bench between transactions; a reload in the middle of one is checked in simulation only. | [Limits](docs/00-WRITEUP.md#11-limits) |

## Try it

- **In a browser, with nothing to install:** the [playground](https://parthdoom.github.io/escapement/#play)
  runs the real assembler, timing checker and simulator.
- **On a machine with Python 3.10+, GNU Make and Icarus Verilog 13:** `make quickstart` assembles,
  certifies and simulates the UART example on the RTL in about a minute ([commands below](#quick-start)).
- **In a container with the tools CI uses:** `make rerun` runs six slices of the checks and
  prints each result beside the figure this README cites: the quickstart, the certificates
  and the admission kernel on every program, the tools' own tests, the RTL in lockstep with
  the simulator, the outside decoders with their controls, and planted timing bugs. All six
  passed in 23 minutes on four cores of a laptop. A GitHub Codespace opens the same container.

  ```sh
  docker build -f .devcontainer/Dockerfile -t escapement-rerun .
  docker run --rm -v "$PWD:/work" -w /work escapement-rerun make rerun
  ```

## How it works

```mermaid
flowchart LR
    Host[Host SPI] <--> Ctl[Host interface + mailboxes]
    Ctl --> IMEM[Program SRAM 1024x32<br/>four pages]
    IMEM --> Core[4-context barrel core]
    Core --> Q[Per-context event queues<br/>DRIVE / EXPECT / SAMPLE / LINE]
    Time[32-bit tick counter] --> Q
    Q -->|DRIVE| Drive[Pin drive]
    Drive --> Pins[Bank A: 8 pins<br/>push-pull or open-drain]
    Drive --> PinsB[Bank B: 5 split pins]
    Pins --> Sync[Input side]
    PinsB --> Sync
    Sync --> Core
    Sync --> Cap[Capture unit]
    Sync --> Mon[Bus timing monitor]
    Core <--> Tape[Tape SRAM 256x32]
    Cap --> Tape
    Ctl <--> Tape
    Q -->|LINE| LU[Line unit<br/>coding, stuffing, CRC]
    LU <--> Tape
    LU --> Drive
    Sync --> LU
```

Four hardware contexts share one core. Each runs its own program and queues pin events with
absolute deadlines on a 32-bit tick counter. A late pin write faults its context; a late packet
launch is dropped with a status the firmware can read. A line unit handles packet bit coding,
stuffing and CRC, a capture unit timestamps edges, and a bus monitor checks pin intervals against
limits the firmware sets. The [architecture](docs/01-ARCHITECTURE.md) and the
[instruction set](docs/02-ISA.md) describe them in full.

| Term | Meaning |
| --- | --- |
| Context | One of four hardware threads, each with its own program, registers, pins and event queue |
| Lead | How many ticks before its deadline an event was queued; it must be at least one |
| `CHECKED` | `escert`'s verdict that every event a program queues has a lead of at least one, for every input |
| Refusal | The chip declining a late or unowned event, with a fault or status, instead of carrying it out |
| Line unit | Shared hardware for packet bit coding, bit stuffing and CRC (USB, Ethernet, CAN) |
| Tape | A 256-word memory the contexts, the host and the units share for data |
| Paired | A context that takes a switched-off partner's instruction slots, issuing one instruction every 2 ticks instead of 4 |
| Spans | A context that also uses a switched-off partner's 256-word program page, for up to 512 words |
| `MAY DROP` | `escert`'s mark on a packet launch it cannot prove on time; if late, the chip drops the launch and reports a status the firmware reads, never sending it late |
| Admission kernel | A 333-line checker (`sw/escproof`) a host can run at load time to refuse an image whose timing certificate does not check; much smaller than `escert`, and so far it accepts fewer programs |

### Compared with PIO and PRU

The competition points to the RP2040's PIO and TI's PRU. Both keep time by counting
instructions: an edge comes out when the program reaches it, so its timing is right if every path
to it takes the right number of cycles, and nothing reports it when one does not. Escapement
separates when an edge happens from when the program asks for it. A program queues an edge with
an absolute deadline up to four events ahead, the hardware puts it on the pin on that tick, and
an edge asked for too late is refused rather than shifted. Because the deadline is in the
request, a checker can read a program and prove its timing, and two programs can share the chip
without one's branches moving the other's edges. The cost is speed: a context issues one
instruction every 4 ticks (every 2 when it pairs with a neighbour), where a PIO state machine
issues one per cycle, so PIO reaches higher bit rates. [Write-up §2](docs/00-WRITEUP.md#2-deciding-an-edge-and-making-it)

Hardware that keeps time for software is older than this chip: XMOS processors give their
threads timed ports, and precision-timed (PRET) machines add deadline instructions and
repeatable timing ([references](docs/09-REFERENCES.md)). Escapement builds on both.

### Pins, clock and external parts

| Pins | Use |
| --- | --- |
| `ui[0:2]`, `uo[0]` | Host SPI link (CS_N, SCK, MOSI, MISO), through which programs are loaded and data exchanged |
| `uo[1]`, `uo[2]` | IRQ or fault, and RUN |
| `uio[0:7]` | Bank A: eight protocol pins, push-pull or open-drain |
| `ui[3:7]`, `uo[3:7]` | Bank B: five protocol pins with separate input and output |

The chip runs at 25 MHz by default and is rated up to 50 MHz. Some programs state a higher
minimum clock: full-speed USB uses 48 MHz. USB and 10BASE-T need resistors and capacitors on the
board, and 10BASE-T a dedicated 40 MHz oscillator for its 100 ppm limit
([write-up §8](docs/00-WRITEUP.md#8-on-the-bench), [FPGA bench wiring](fpga/tangprimer25k/README.md)).

### Bring-up on the demo board

```sh
python sw/rp2350/make_bundle.py bundles          # on the PC: one checked bundle per program
mpremote fs cp sw/eschost/protocol.py :protocol.py && mpremote fs cp sw/rp2350/bringup.py :bringup.py
mpremote fs cp -r bundles :
mpremote repl                                    # then: import bringup; bringup.run()
```

`bringup.run()` steps through stages 0 to 5, from selecting the design and checking clock and
reset to running the program bundles, and stops at the first failure with its likely cause. Stage 0 needs a demo-board
firmware release whose shuttle index lists this shuttle, `ttihp27a`
([bring-up guide](docs/16-BRING-UP.md)).

## Where to read

| If you want to | Read |
| --- | --- |
| Learn it by doing | [Tutorial](docs/30-TUTORIAL.md): a protocol of your own, from source to certificate, in about twenty minutes |
| Understand the design and why it is built this way | [The write-up](docs/00-WRITEUP.md), then the [paper](paper/escapement.pdf) |
| Write or load a program | [Firmware guide](docs/14-FIRMWARE-GUIDE.md), [toolchain](docs/05-TOOLCHAIN.md), [bring-up](docs/16-BRING-UP.md) |
| Look something up | [Instruction set](docs/02-ISA.md), [semantics](docs/11-SEMANTICS.md), [host protocol](docs/12-HOST-PROTOCOL.md), [line unit](docs/19-LINE-UNIT.md) |
| Check a claim | [Verification](docs/04-VERIFICATION.md), [timed contracts](docs/28-CONTRACTS.md), [held-out round](heldout/RESULTS.md), [round 2](heldout/round2/RESULTS.md), [the protocols](docs/31-PROTOCOLS.md) |
| See it working | [The site](https://parthdoom.github.io/escapement/): playground, die views, proof runs and the FPGA bench |
| Know how it was made | [Decisions, and how it started](docs/06-DECISIONS.md), [the versions](docs/01-ARCHITECTURE.md#how-the-architecture-grew), [how AI was used](docs/29-AI-USE.md) |

The [documentation](docs/) also covers physical design, power, demos and
[tool bugs](docs/24-TOOL-BUGS.md).

## Results in detail

This source is version 3.4.2, and the results are its own unless a row names another version. The
last tagged release is version 3.4.1, at `2c7acc2`.

A review on 23 December found four faults in the RTL that need a
program or a host to do something unusual: a SEND after a cancelled one started at the wrong
deadline; a context restart left the old program's pins, line unit, monitor and capture in place; a
timer more than 2^31 ticks past counted as ahead again; and an EXPECT that long after the last one was
refused ([semantics](docs/11-SEMANTICS.md), version 3.4.2). Version 3.4.2 fixes them in ten flip-flops, with
a property and a planted bug for each. It has its own layout, netlist proofs, test runs and FPGA
bench.

| Where | What ran there |
| --- | --- |
| `04a1c1d`, 23 December | CI's harden from scratch, with the same routed netlist and geometry as the local one, its precheck, gate-level chip tests and both netlist equivalence checks ([GDS](https://github.com/parthDOOM/escapement/actions/runs/51314580990)), and the mutation campaigns ([RTL](https://github.com/parthDOOM/escapement/actions/runs/51314581089), [firmware](https://github.com/parthDOOM/escapement/actions/runs/51314580978)) |
| `a36e185`, 23 December | the chip tests, lockstep, certificates, measured leads, slower pins and outside judges ([tests](https://github.com/parthDOOM/escapement/actions/runs/51315377012)), the proofs ([formal](https://github.com/parthDOOM/escapement/actions/runs/51315377126)) and the FPGA bench ([record](fpga/results/2026-12-23-bench/RUNLOG.md)) |
| the laptop | the harden that the die render and the power figures come from; the gate-level runs with SDF timing; the software tests |
| `2c7acc2`, 19 December | the `v3.4.1` tag, with its runs in [its own README](https://github.com/parthDOOM/escapement/blob/v3.4.1/README.md#results-in-detail); its FPGA bench of [22 December](fpga/results/2026-12-22-bench/RUNLOG.md) is the last run of SWD, DOOM, Pong, probing and measured I²C |

The shuttle's layout is the GDS that Tiny Tapeout's
GitHub Action builds from this repository ([physical design](docs/03-PHYSICAL-DESIGN.md#v342-layout)).

| Aspect | Result |
| --- | --- |
| [Layout](docs/03-PHYSICAL-DESIGN.md#v342-layout) | 8 × 4 tiles, 42,080 standard cells, two SRAMs and 67.13% core utilisation including the SRAMs. Timing passes at 50 MHz at all three corners with zero slew and capacitance violations and +0.038 ns worst hold slack, after a 0.05 ns uncertainty and a 5% derate. CI's harden from scratch built the same layout and passed shuttle precheck. [GDS CI](https://github.com/parthDOOM/escapement/actions/runs/51314580990) |
| [Proofs](docs/04-VERIFICATION.md) | 162 formal proof, cover and bounded-check tasks pass, including the unbounded deadline property and the checks of all 55 instructions against the specification. CI passed 161 of them. The last, that a retiring DRIVE reaches its pins, ran past its three-hour limit there; with two lemmas added it proves in 3 s on the laptop. All 207 planted bugs made their proof fail: 123 with a counterexample, and 84, the 80 in single instructions among them, in the induction step. CI proved both the routed and GDS-extracted netlists equivalent to the RTL. [Formal CI](https://github.com/parthDOOM/escapement/actions/runs/51315377126) · [Netlists](https://github.com/parthDOOM/escapement/actions/runs/51314580990) |
| Tests | 3,117 software tests passed, 7 skipped. CI passed 12/12 chip tests on the RTL, 107/107 timing certificates and every lockstep case in each of two builds. On the final netlist 12/12 chip tests pass, again with SDF timing at each corner, and 9/9 firmware tests through the pins. [Test CI](https://github.com/parthDOOM/escapement/actions/runs/51315377012) |
| Certificates against measurements | In 85 cases on the RTL, 86 contexts have a finite certified lead: 69 measured exactly at it, 17 above, none below. In round 2's cases, 99 of 105 exactly at it and none below. The 85 cases also pass with every pin up to three ticks slower each way. |
| [Real devices](docs/04-VERIFICATION.md) | Recordings of 21 real devices played into the programs: an STM32's UART up to 921,600 baud, OpenOCD's 416 SWD requests, 492 USB PD messages from commercial chargers, an SD card, eleven RFID tags, CAN at full load. They found three firmware bugs, one of them a lost byte that every written model had missed. |
| Mutation | Of 1,045 RTL mutants, 948 are caught, 35 proved equivalent and 62 excluded with written reasons. Of 1,024 firmware timing mutants, 234 were refuted, 35 remained unproved and 755 were certified. None of the certified mutants faulted in the checks. [RTL CI](https://github.com/parthDOOM/escapement/actions/runs/51314581089) · [Firmware CI](https://github.com/parthDOOM/escapement/actions/runs/51314580978) |
| FPGA bench | The same programs, on the same board and wires, showed four RTL faults on the version 3.4.1 bitstream and none on version 3.4.2's. All 107 library programs match the model and keep their certified leads at 25 MHz. The chip refused both programs built to be late or to drive a pin they do not own, learned a remote's protocol from its own capture, and swapped a program beside a running one. It typed 6 of 6 lines as a USB keyboard at low and at full speed, and over 10BASE-T sent 20 of 20 frames, received 25 of 25 good, and in two runs answered 8 of 10 pings each and echoed 19 and 18 of 20 datagrams. On version 3.4.1 the day before it also debugged an RP2040 over SWD and ran DOOM's display and sound. Several first attempts failed on the breadboard or in the bench's scripts; the records give each. [23 December](fpga/results/2026-12-23-bench/RUNLOG.md) · [22 December](fpga/results/2026-12-22-bench/RUNLOG.md) |
| [Contracts](docs/28-CONTRACTS.md) | A timed I²C contract compiled to a second controller, which passed the same 740 oracle runs against a hostile peer as the hand-written one. A 1 MHz Fast-mode Plus requirement was refused with its lower bound (1.3 µs). Generated SPI READ targets pass at their 416 kHz bound and are refused just above it. A 333-line admission kernel accepts 39 of the 108 programs in `firmware/`, none that escert does not certify. On version 3.4.1 the generated images matched the simulator in all 1,614 runs of the oracle's suites on the RTL, and passed them through the netlist's pins without delays and with SDF timing at three corners. Version 3.4.2 passed the directed cases on the RTL and on its own netlist at the same timings. On the FPGA bench the compiled controller kept its clock inside the contract's minima on the wire. |
| [Power](docs/15-POWER.md) | Gate-level activity on the local routed layout at 25 MHz and the typical corner, with SRAM energy counted edge by edge: **2.19 mW** sending UART and **1.41 mW** stopped. |

The full-speed USB keyboard is bench firmware: its images are CHECKED, but its replies are marked `MAY DROP`, so their timing
was tested, not proved. A full-speed keyboard in the firmware library and measurements at the connector are still to do
([line unit](docs/19-LINE-UNIT.md)).

## Quick start

Use Python 3.10 or later, GNU Make and Icarus Verilog 13. With `sigrok-cli` installed,
the quickstart also decodes the example UART waveform independently.

```sh
python -m pip install -r test/requirements.txt
make quickstart                               # assemble, certify, simulate and run the UART example on RTL
make sw-test                                  # assembler, ISS, certificates, models
make cert                                     # timing certificates for the firmware library
make proof-table                              # certified leads alongside simulator leads
make contracts                                # timed contracts, admission certificates, live package reload (~16 min)
make test                                     # chip-level RTL tests
make cosim                                    # ISS against RTL, in lockstep
make rerun                                    # six slices of the checks beside the cited figures (~23 min; tools in .devcontainer)
```

From `sw/`, run the assembler and certificate checker directly with
`python -m escasm ../firmware/uart_tx.asm -l -o uart_tx.json` and
`python -m escert ../firmware/uart_tx.asm`. The [toolchain](docs/05-TOOLCHAIN.md) chapter
covers the proofs, mutation testing, hardening and the FPGA builds.
Ordinary [board bundles](docs/16-BRING-UP.md#2-build-the-bundles-on-the-pc) require
a CHECKED timing certificate for every enabled context.

## How AI was used

AI assistants wrote much of the code, documentation and commit messages, helped hunt bugs,
design adversarial tests, set up environments and CI, run layout experiments, read data sheets,
record bench logs and generate the project video. Samhita drove the first held-out round with AI
as the assistant, Dhruv and Gahan drove a second round, of the pool's 16 other protocols ([results](heldout/round2/RESULTS.md)), and Pranav worked on the
move from 6 × 4 to 8 × 4 tiles. Every session ran in manual mode, each step approved, mostly
with Claude Opus 5.5 and Astra 6.1 at high reasoning effort. Results are checked by
solvers, by planted bugs the tests must catch, by protocol decoders written by other people and
by the bench. Where a program and its bus model were both written with an assistant, a
misreading they share can pass every check: the held-out audit found four such bugs.
[How AI was used](docs/29-AI-USE.md)

## Credits

[Designing Silicon From Scratch](https://youtu.be/q6ytRHaTEXI) by Breaking Taps, and
[FPGAs Aren't Processors (Unless You Want Them to Be)](https://youtu.be/d3nuepnbmC4) by
Excessive Overkill.

## Repository layout

| Path | Contents |
| --- | --- |
| `src/` | RTL and the Tiny Tapeout flow configuration |
| `macro/` | The IHP SRAM macro views (vendored, unmodified) |
| `firmware/` | Protocol and device firmware in Escapement assembly |
| `protocols/` | Timing tables that `escgen` turns into transmitter firmware, and for pulse codes into receivers |
| `isa/isa.yaml` | Canonical instruction encodings for the assembler and generated ISA checker definitions |
| `sw/` | Assembler (`escasm`), instruction-set simulator (`esciss`), certificate checker (`escert`), admission kernel (`escproof`), contracts and their oracle (`esccontract`), the target probe (`escprobe`), firmware generator (`escgen`), protocol learner (`esclearn`), host library (`eschost`), tape tools (`esctape`), bus models (`escmodels`), USB/IP bridge to a Linux kernel (`escusbip`), RP2350 demo host (`rp2350`) |
| `test/` | Chip-level, co-simulation, host, unit, monitor and mutation tests |
| `formal/` | SymbiYosys proofs, and the instruction checker (`esc_isa_check.v`) that the proofs and the co-simulation hold the core to |
| `scripts/` | Local hardening, precheck, power and timing analysis |
| `asic/reports/` | [Area history](asic/reports/area.csv) and [v3.4 sign-off record](asic/reports/v3.4-chain.md) |
| `fpga/` | FPGA builds: the Tang Primer 25K bench and a ULX3S build |
| `site/` | The project site and a playground that runs the assembler, certifier and simulator under Pyodide |

## Licence

Apache-2.0 ([LICENSE](LICENSE)). The SRAM macro views come from
[IHP-Open-PDK](https://github.com/IHP-GmbH/IHP-Open-PDK) (Apache-2.0); see
[macro/](macro/).
