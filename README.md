# Escapement

**No pin edge is ever late, whatever program runs. Proved for every program, and the
signed-off netlist is proved equivalent to the design the proof is about.**

Escapement is a programmable protocol engine for the
[Jane Street protocol emulator competition](https://blog.janestreet.com/protocol-emulator-asic-competition/),
built for IHP's 130 nm SG13CMOS5L process and Tiny Tapeout as an 8 × 4 tile design.
Four hardware contexts run firmware that schedules pin changes at absolute clock ticks.
Each change is checked when it is queued: if its deadline can still be met it happens on
exactly that tick, and if not, the context stops with a fault that says why (a whole packet
for the line unit is dropped instead, and the program told). A late edge
is not one of the possible outcomes, and that is proved for every program, not checked
one firmware at a time.

UART, SPI, I2C, CAN, PS/2, WS2812, 1-Wire, JTAG, ARM SWD, low-speed USB, 10BASE-T
Ethernet, HDMI-CEC, DALI, SENT, DShot and many more are firmware: the repository holds
91 programs (and `replay.asm`, a template the tape tools fill in), and none of those protocols is in the hardware. Eight of them are for protocols
drawn at random from a public pool of 24 and written on version 3.1 as tagged. The draw was
sealed by a hash committed before any was written, and all eight fit
([the held-out round](heldout/RESULTS.md)). What the hardware adds is
time and the work that firmware cannot do bit by bit: a line unit for the bits of packet
protocols, a capture unit that records timestamped pin changes, and a bus timing monitor
that checks other devices against their datasheets.

```mermaid
flowchart LR
    Host[Host SPI] --> Ctl[Host interface + mailboxes]
    Ctl --> IMEM[Program SRAM 1024x32<br/>four pages]
    IMEM --> Core[4-context barrel core]
    Core --> Q[Per-context event queues<br/>DRIVE / EXPECT / SAMPLE]
    Time[32-bit tick counter] --> Q
    Q --> Pins[Bank A: 8 pins<br/>push-pull or open-drain]
    Q --> PinsB[Bank B: 5 split pins]
    Pins --> Sync[Input side]
    PinsB --> Sync
    Sync --> Core
    Sync --> Cap[Capture unit]
    Sync --> Mon[Bus timing monitor]
    Core <--> Tape[Tape SRAM 256x32]
    Cap --> Tape
    Ctl <--> Tape
    Q --> LU[Line unit<br/>coding, stuffing, CRC]
    LU <--> Tape
    LU --> Pins
    Sync --> LU
```

## Where to read

| Document | What it covers |
| --- | --- |
| [The write-up](docs/00-WRITEUP.md) | The design, why it is built this way, and how each claim is checked |
| [The site](https://parthdoom.github.io/escapement/) | The firmware running in your browser, the die, the proofs' latest runs and the FPGA bench |
| [Verification](docs/04-VERIFICATION.md) | Every method, every result, and how to rerun them |
| [How it was built](docs/07-STORY.md) | The project's history, from the first question to version 3.4 |

The rest of the documentation is in [docs/](docs/): architecture, instruction set, the
normative machine semantics, host protocol, physical design, power, bring-up, the line
unit, the bus monitor, the demos (VGA and OLED Pong, the DOOM console, [the puzzle chip](docs/26-PUZZLE-CHIP.md)), the decision log, and the [tool bugs](docs/24-TOOL-BUGS.md) the design
has met.

## Results

| Aspect | Result |
| --- | --- |
| Layout | Version 3.4: 8 × 4 tiles (1724.16 × 710.64 µm), 39,699 standard cells and two SRAM macros, 64.8% utilisation. Signed off at 20 ns at every corner, so the chip is rated for clocks up to 50 MHz (25 MHz by default); worst setup slack into a flip-flop +2.691 ns, worst hold slack +0.128 ns; the slow corner passes setup down to 17.4 ns, so 57.5 MHz is possible but not rated. Every electrical rule met at every corner: no slew or capacitance violation, and 17 fanout flags on the roots of gated clocks, accepted. LVS, DRC and antenna clean, and the `ttihp27a` shuttle's precheck passes. For versions 3.3 and 3.4 the CI harden and the local one produced the same netlist, bit for bit (version 3.4's: SHA-256 `944a77f442b08c67…`, CI on `2267b0e`, run 47016971906, and again on the tool versions of 3 December, `eca573c`, run 47098541572, where the shuttle's precheck and the netlist-to-RTL equivalence also pass; [physical design](docs/03-PHYSICAL-DESIGN.md)) |
| Proofs | "Never late" is proved unbounded with the program memory a free input, so for every program; each of the 55 instructions is proved to do what the specification says, against a checker written from the specification alone; the sign-off netlist is proved equivalent to the RTL. In the final run, version 3.4's chain, all 146 proof tasks pass: the 47 unbounded core proofs (PDR, one per assertion group), 17 more proofs and 15 cover checks, the bounded check from reset (55 tasks, 77 assertion lines, depth 20), and twelve more proofs: the tripwire, the line unit and the capture unit from reset, non-interference (four tasks), and the tape macro, tape path, digest and monitor from reset; 169 planted bugs each make their proof fail, and the 170 of CI on master's `1991c4b`, one added by the review after version 3.4, each bite. ([verification](docs/04-VERIFICATION.md); [the chain's record](asic/reports/v3.4-chain.md)) |
| Tests | PENDING-CI software tests; 12 chip tests on the RTL and on the final gate-level netlist; 9 firmware tests through the pins; 191 random programs, 100 corner programs and 85 firmware cases co-simulated against the RTL; the line unit against its model over 3.8 million edges; 91 of 91 timing certificates, at every kHz from 4 to 50 MHz each program admits; 1,027 planted RTL faults, 935 caught, 33 proved harmless, 59 excluded with an argument, none surviving (version 3.4's audit found two of version 3.3's arguments wrong, now caught by a new test); decoders written by other people (sigrok's, IRMP, Wireshark's, rtl_433, rc-switch) agree with all 80 of the 91 programs they can read (the other eleven have no outside decoder or nothing for one to read), and the puzzle chip's own waveform and the netlist recovered from its layout agree with its emulation ([the puzzle chip](docs/26-PUZZLE-CHIP.md)), each judge with a control that must fail; 840 timing bugs planted in the firmware, none certified that can fault; every firmware case still passes with its pins up to three ticks slower each way. |
| Hardware | The chip's RTL on a Sipeed Tang Primer 25K, driven by a Raspberry Pi Pico W running the bring-up script, runs all 91 programs, and on version 3.4, on 4 December 2026, every one matches the reference model and stays within its timing certificate, `modbus_full` and two held-out programs spanning two pages among them ([the run](fpga/tangprimer25k/README.md#result-2026-12-04-version-34-firmware-91)): 69 by the digest the board predicts and checks, the 16-second `westminster` chime in a run of its own, and 21 that neither halt nor settle by replay, the board recording each one's digest, state, registers, pins and first fault after 40 ms and the model, replayed on the laptop to the chip's digest, holding the same record. The 90 programs before the puzzle chip did the same there on 3 December. The puzzle chip, firmware 91, is also played by the Pico as the puzzle's own tester would play it: 113 input sequences, on both values of the net its layout leaves undriven, every byte and success flag as the reference model says ([the puzzle bench](fpga/tangprimer25k/README.md#the-puzzle-chip)). On versions 3.1 to 3.3 (21 November to 29 November 2026) the board judged those 21 only by their first fault, so 69 programs matched the model there and 21 ran without a fault within their certificates. Version 3.1's bitstream talks 10BASE-T Ethernet with a laptop both ways and answers its ping, debugs a real RP2040 over SWD while an outside logic analyser and sigrok's decoder confirm every access, and enumerates on a laptop's USB port as a keyboard that types exactly the line it is given ([the bench](https://parthdoom.github.io/escapement/fpga/)). With a Pico W running DOOM as its host, it streams the game's frames to an OLED and plays its sound, with no word lost on the host link ([the DOOM console](docs/25-DOOM-CONSOLE.md)). The keyboard was rerun on version 3.3 with the same result, unlogged (its log is the version 3.1 run's), and DOOM ran again on version 3.4 on 3 December 2026, its log showing 2,488 frames and 557,287 sound words in three minutes, none lost or dropped. It refuses a program asking for a late edge and one asking for a pin it does not own exactly where `escert` and the model said, with no such edge reaching a pin, and it learns a 433 MHz remote's protocol from its own capture of the remote's recorded frames and runs the certified transmitter and receiver generated from it ([the refusal](fpga/tangprimer25k/README.md#the-chip-refuses) and [learning](fpga/tangprimer25k/README.md#learned-on-the-bench) benches, on version 3.1 on 24 November 2026, on version 3.2 on 27 November 2026, on version 3.3 on 29 November 2026 and on version 3.4 on 3 December 2026, where rc-switch, an outside decoder, also reads the learned transmitter's word) |
| Held-out round | Eight protocols drawn at random from a public pool of 24, the drawn list sealed by a hash committed before any was written: a MIL-STD-1553B remote terminal, an S/PDIF transmitter, a Microwire 93C46 EEPROM master, a DHT22 host, a BiSS C master, a PS/2 host, a SNES pad reader and an M-Bus slave. Each was written on version 3.1 from its specification, tested against a bus model written by a separate session barred from the firmware, certified, co-simulated on the RTL, judged by sigrok where a decoder exists (six of eight) and run on the FPGA bench. All eight fit, each with stated limits, and no instruction was missing; the round found no bug in the chip and one in `escert`, now fixed ([results](heldout/RESULTS.md), [the seal](heldout/README.md)) |
| Power | Version 3.4: 2.15 mW sending UART and 1.38 mW stopped, at 25 MHz and the typical corner, from gate-level simulation of the signed-off layout with the wiring extracted from its routes (version 3.3: 2.15 and 1.41 mW). Measured the way every earlier version was, after clock-tree synthesis with the wiring estimated from placement, version 3.2 uses 1.85 and 1.27 mW, against 4.42 and 3.36 mW for version 3.1 ([power](docs/15-POWER.md)) |

## Quick start

```sh
pip install -r test/requirements.txt          # cocotb, pytest, pyyaml (Python 3.10 or later); Icarus Verilog for RTL
make quickstart                               # one program: assemble, certify, simulate, judge, then the RTL
make sw-test                                  # assembler, ISS, certificates, models
make cert                                     # timing certificate for every firmware
make proof-table                              # each certificate beside the measured leads
make test                                     # chip-level RTL tests
make cosim                                    # ISS against RTL, in lockstep
```

The assembler and the certificate checker also run on their own, from `sw/`:
`python -m escasm ../firmware/uart_tx.asm -l -o uart_tx.json` and
`python -m escert ../firmware/uart_tx.asm`. The [toolchain](docs/05-TOOLCHAIN.md) chapter
covers the proofs, mutation testing, hardening and the FPGA builds.

## Repository layout

| Path | Contents |
| --- | --- |
| `src/` | RTL and the Tiny Tapeout flow configuration |
| `macro/` | The IHP SRAM macro views (vendored, unmodified) |
| `firmware/` | Protocol and device firmware in Escapement assembly |
| `protocols/` | Timing tables that `escgen` turns into transmitter firmware, and for pulse codes into receivers |
| `isa/isa.yaml` | The single source of instruction encodings |
| `sw/` | Assembler (`escasm`), instruction-set simulator (`esciss`), certificate checker (`escert`), firmware generator (`escgen`), protocol learner (`esclearn`), host library (`eschost`), tape tools (`esctape`), bus models (`escmodels`), USB/IP bridge to a Linux kernel (`escusbip`), RP2350 demo host (`rp2350`) |
| `test/` | Chip-level, co-simulation, host, unit, monitor and mutation tests |
| `formal/` | SymbiYosys proofs, and the instruction checker (`esc_isa_check.v`) that the proofs and the co-simulation hold the core to |
| `scripts/` | Local hardening, precheck, power and timing analysis |
| `asic/reports/` | Recorded physical measurements (`area.csv`, every layout run) and the version 3.4 local chain's record (`v3.4-chain.md`: every check, proof task and planted bug with its result) |
| `fpga/` | FPGA builds: the Tang Primer 25K bench and a ULX3S build |
| `site/` | The project site, with the in-browser playground that runs `sw/` under Pyodide |

## Licence

Apache-2.0 ([LICENSE](LICENSE)). The SRAM macro views come from
[IHP-Open-PDK](https://github.com/IHP-GmbH/IHP-Open-PDK) (Apache-2.0); see
[macro/](macro/).

AI coding assistants were used for writing code.
