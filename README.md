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
Directed RTL co-simulation passed a preloaded IN reply and a SETUP/ACK exchange. On 20 December
the v3.4.1 FPGA build enumerated on a Windows laptop at full speed as a HID keyboard, and its key
reports arrived in six consecutive runs. The bench firmware for those runs was written for the
bench, and every image was CHECKED. A full-speed keyboard in the firmware library and
measurements at the connector are still to do.
[Line-unit configuration](docs/19-LINE-UNIT.md) · [Full-speed bench](fpga/results/2026-12-20-usb-full-speed/RUNLOG.md)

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
| [Timed contracts](docs/28-CONTRACTS.md) | Firmware compiled from a timing contract, a black-box oracle, checked admission and a live package reload |

The [documentation](docs/) also covers the machine semantics, host protocol, physical
design, demos, and [tool bugs](docs/24-TOOL-BUGS.md).

## Results

Tests, formal proofs and RTL mutation passed at `ce3139c`. The clean GDS harden and
firmware mutation are from `7c9ee21`. The test fixes since then left the RTL, layout
and firmware inputs to those runs unchanged. The die render and workload power come
from the local pinned-flow harden.

| Aspect | Result |
| --- | --- |
| [Layout](docs/03-PHYSICAL-DESIGN.md#v341-layout) | 8 × 4 tiles, 42,113 standard cells, two SRAMs and 67.26% core utilisation including the SRAMs. Local timing passed at 50 MHz across all three corners with zero slew and capacitance violations and +0.134 ns worst hold slack. CI's clean harden on master passed shuttle precheck. [GDS CI](https://github.com/parthDOOM/escapement/actions/runs/50657446554) |
| [Proofs](docs/04-VERIFICATION.md) | 151 formal proof, cover and bounded-check tasks passed, including the unbounded deadline property and the checks of all 55 instructions against the specification. All 194 planted controls produced the expected proof failures. CI proved both the routed and GDS-extracted netlists equivalent to the RTL. [Formal CI](https://github.com/parthDOOM/escapement/actions/runs/50208602959) · [Master netlists](https://github.com/parthDOOM/escapement/actions/runs/50657446554) |
| Tests | 2,738 software tests passed, 7 skipped. CI passed 12/12 chip RTL tests, 91/91 timing certificates and 108/108 lockstep cases in each of two builds. The local gate-level runs passed 12/12 with SDF at each corner and 9/9 through the pins. [Test CI](https://github.com/parthDOOM/escapement/actions/runs/50657446552) |
| Mutation | Of 1,028 RTL mutants, 935 were caught, 34 proved equivalent and 59 excluded with written reasons. Of 837 firmware timing mutants, 187 were refuted, 34 remained unproved and 616 were certified. None of the certified mutants faulted in the checks. Protocol tests rejected 162 of the 311 certified mutants they exercised. [RTL CI](https://github.com/parthDOOM/escapement/actions/runs/50657446628) · [Firmware CI](https://github.com/parthDOOM/escapement/actions/runs/50657446561) |
| FPGA bench | On 18 December, all 91 library programs at `ce3139c` matched the model and met their certified leads at 25 MHz. Both refusal controls passed. The 13 December run also passed a 48 MHz host link and SRAM smoke test and measured-I²C late data, stretching and timeout cases. On 20 December the same build enumerated on Windows as a full-speed (12 Mb/s) HID keyboard and delivered key reports. [Release bench](fpga/results/2026-12-18-v341-regression/RUNLOG.md) · [Earlier bench](fpga/results/2026-12-13-v341-regression/RUNLOG.md) · [Full-speed USB](fpga/results/2026-12-20-usb-full-speed/RUNLOG.md) |
| [Contracts](docs/28-CONTRACTS.md) | In simulation, a timed I²C contract compiled to a second controller (144 words, certified) that passed 740 oracle runs against a hostile peer, as did the hand-written controller. A 1 MHz Fast-mode Plus requirement was refused with its lower bound (1.3 µs), and the contract edited to 1.3 µs passed. Generated SPI READ targets for modes 0 and 3 passed at their 416 kHz bound and were refused just above it. A 259-line kernel admitted 11 of the 92 library programs, none that escert does not certify. One package was replaced live 24 times while the other's pins stayed identical tick for tick. The generated images matched the ISS on the RTL in all 1,614 runs of the oracle's suites and passed through the chip's pins on the v3.4.1 netlist, with SDF timing at 50 MHz at all three corners. The bench runs are still to do. |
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
make contracts                                # timed contracts, admission certificates, live package reload (~16 min)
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
