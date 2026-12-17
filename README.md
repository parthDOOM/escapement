# Escapement

![Annotated render of the Escapement v3.4.1 layout, the local pinned-flow harden](docs/img/usb-full-die-annotated.png)

**Scheduled pin writes never retire late. The RTL proof covers arbitrary firmware.**

Escapement is a programmable protocol engine for the
[Jane Street protocol emulator competition](https://blog.janestreet.com/protocol-emulator-asic-competition/),
built for IHP's 130 nm SG13CMOS5L process and Tiny Tapeout as an 8 × 4 tile design.
Four hardware contexts schedule pin changes at absolute clock ticks. Each event is checked
at admission. A late pin-write request faults the context, and a late packet launch request
is dropped with a status the firmware can read. A stop or fault can cancel queued events.
The proof covers tick-counter wraparound and applies at the chip's output registers.

UART, SPI, I2C, CAN, PS/2, WS2812, 1-Wire, JTAG, ARM SWD, low-speed USB, 10BASE-T
Ethernet, HDMI-CEC, DALI, SENT and DShot are among the **91 library firmware programs**.
The line unit handles packet bits, the capture unit records timestamped edges, and the
bus monitor checks pin intervals against firmware-configured timing limits.

Eight programs came from a random draw from a public pool of 24 protocols. A committed
hash sealed the draw before implementation, and all eight fit on the tagged v3.1 design
within their stated limits. [Held-out results](heldout/RESULTS.md)

**v3.4.1 adds four-tick receive for USB full-speed packets at 12 Mb/s with a 48 MHz core clock.**
Directed RTL co-simulation passed a preloaded IN reply and a SETUP/ACK exchange. Full-speed HID
firmware, real-host enumeration and connector measurements are still pending.
[Line-unit configuration](docs/19-LINE-UNIT.md)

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

## Where to read

| Document | What it covers |
| --- | --- |
| [The write-up](docs/00-WRITEUP.md) | The design, why it is built this way, and how each claim is checked |
| [The site](https://parthdoom.github.io/escapement/) | Firmware playground, die views, proof runs and the FPGA bench |
| [The paper](paper/escapement.pdf) | The architecture, verification and versioned results |
| [Verification](docs/04-VERIFICATION.md) | Proof assumptions, test results and reproduction commands |
| [How it was built](docs/07-STORY.md) | The project's design history |

The [documentation](docs/) also covers the machine semantics, host protocol, physical
design, demos, and [tool bugs](docs/24-TOOL-BUGS.md).

## Results

The CI rows below cover the **v3.4.1 baseline** at `2a59ae3`, with the earlier firmware
mutation run identified in its row; CI on the release commit is PENDING-CI. The die render,
layout and power rows come from the local harden of the release RTL with the pinned
shuttle flow. CI hardens the same configuration from scratch.

| Aspect | Result |
| --- | --- |
| [Layout](docs/03-PHYSICAL-DESIGN.md#v341-layout) | 8 × 4 tiles, 42,113 standard cells, two SRAMs and 67.26% core utilisation including the SRAMs, from the local pinned-flow harden. Timing passed at 50 MHz across all three corners with no slew or capacitance violation, +0.134 ns worst hold slack. Routed DRC, LVS and antenna found no error. CI harden, precheck, netlist equivalence and GDS read-back on the release commit: PENDING-CI |
| [Proofs](docs/04-VERIFICATION.md) | Unbounded deadline proof and all 55 instructions checked against the specification. At `2a59ae3` the shuttle CI netlist passed RTL equivalence; on the release commit, CI's routed and GDS read-back equivalence are PENDING-CI. [Formal CI](https://github.com/parthDOOM/escapement/actions/runs/49048817329) · [Netlist CI](https://github.com/parthDOOM/escapement/actions/runs/49048817371/job/150872640830) |
| Tests | CI passed 2,621 software tests (7 skipped), 12/12 chip RTL tests and 91/91 timing certificates. On the local release layout, gate-level tests passed 12/12 with SDF timing at each corner and 9/9 through the pins. [Test CI](https://github.com/parthDOOM/escapement/actions/runs/49048817411) |
| Mutation | Of 1,025 RTL mutants, tests caught 932, proofs showed 34 equivalent and 59 were excluded with written arguments. Of 853 firmware timing mutants, 621 were certified and none faulted in the checks. Protocol tests rejected 162 of the 322 certified mutants they exercised. [RTL CI](https://github.com/parthDOOM/escapement/actions/runs/49048817357) · [Firmware CI at `8df6243`](https://github.com/parthDOOM/escapement/actions/runs/49009235565) |
| FPGA bench | At 25 MHz, all 91 library programs matched the model and met their certified lead bounds. The separate 48 MHz smoke test checked the host link and SRAM. Measured I2C passed late data, clock stretching and timeout. [Bench run](fpga/results/2026-12-13-v341-regression/RUNLOG.md) |
| [Power](docs/15-POWER.md) | Gate-level activity on the local routed layout at 25 MHz and the typical corner, with SRAM energy counted edge by edge: **2.22 mW** sending UART and **1.42 mW** stopped. |

## Quick start

Use Python 3.10 or later, GNU Make and Icarus Verilog 13. With `sigrok-cli` installed,
the quickstart also decodes the example UART waveform independently.

```sh
python -m pip install -r test/requirements.txt
make quickstart                               # assemble, certify, simulate and run the UART example on RTL
make sw-test                                  # assembler, ISS, certificates, models
make cert                                     # timing certificates for the firmware library
make proof-table                              # certified leads alongside simulator leads
make test                                     # chip-level RTL tests
make cosim                                    # ISS against RTL, in lockstep
```

From `sw/`, run the assembler and certificate checker directly with
`python -m escasm ../firmware/uart_tx.asm -l -o uart_tx.json` and
`python -m escert ../firmware/uart_tx.asm`. The [toolchain](docs/05-TOOLCHAIN.md) chapter
covers the proofs, mutation testing, hardening and the FPGA builds.
Ordinary [board bundles](docs/16-BRING-UP.md#2-build-the-bundles-on-the-pc) require
a CHECKED timing certificate for every enabled context.

## Repository layout

| Path | Contents |
| --- | --- |
| `src/` | RTL and the Tiny Tapeout flow configuration |
| `macro/` | The IHP SRAM macro views (vendored, unmodified) |
| `firmware/` | Protocol and device firmware in Escapement assembly |
| `protocols/` | Timing tables that `escgen` turns into transmitter firmware, and for pulse codes into receivers |
| `isa/isa.yaml` | Canonical instruction encodings for the assembler and generated ISA checker definitions |
| `sw/` | Assembler (`escasm`), instruction-set simulator (`esciss`), certificate checker (`escert`), firmware generator (`escgen`), protocol learner (`esclearn`), host library (`eschost`), tape tools (`esctape`), bus models (`escmodels`), USB/IP bridge to a Linux kernel (`escusbip`), RP2350 demo host (`rp2350`) |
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

AI coding assistants were used for writing code.
