# References

The work this design follows, and what its programs, proofs and checks were built from.

[Earlier work](#earlier-work) ·
[Proof and certificates](#proof-and-certificates) ·
[Protocols](#protocols) ·
[Recordings, decoders and designs](#recordings-decoders-and-designs) ·
[Process, shuttle and tools](#process-shuttle-and-tools)

## Earlier work

[The write-up](00-WRITEUP.md#9-earlier-work) says how the chip relates to these.

### Input and output at an exact time

| Work | What it does |
| --- | --- |
| [RP2040 datasheet](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf), chapter 3 | The PIO: state machines that keep time by counting instructions and delays |
| [Texas Instruments, PRU Assembly Instruction User Guide](https://www.ti.com/lit/spruij2), SPRUIJ2, 2018 | A small processor beside the main one, with instructions of known length |
| D. May, [*The XMOS XS1 Architecture*](https://research-information.bris.ac.uk/en/publications/the-xmos-xs1-architecture/), XMOS, 2009 | Hardware threads whose ports have timers: an output can wait for a given time |
| S. A. Edwards and E. A. Lee, [The Case for the Precision Timed (PRET) Machine](https://doi.org/10.1145/1278480.1278545), DAC 2007 | Timing as part of the instruction set, with deadline instructions |
| I. Liu, J. Reineke, D. Broman, M. Zimmer and E. A. Lee, [A PRET Microarchitecture Implementation with Repeatable Timing and Competitive Performance](https://doi.org/10.1109/ICCD.2012.6378622), ICCD 2012 | Interleaved hardware threads that do not disturb each other's timing |
| [ARTIQ manual, real-time input and output](https://m-labs.hk/artiq/manual/rtio.html) | Outputs queued with timestamps for physics experiments; one scheduled in the past raises an exception |
| J. Hui, K. J. Edwards and S. A. Edwards, [Timestamp Peripherals for Precise Real-Time Programming](https://doi.org/10.1145/3610579.3611084), MEMOCODE 2023 | Capture and output at timestamps, built from the RP2040's PIO |

### Going on after a fault

| Work | What it does |
| --- | --- |
| J. F. Bartlett, [A NonStop Kernel](https://doi.org/10.1145/800216.806587), SOSP 1981 | Process pairs: a backup process takes over from its primary |
| [Delayed lock-step CPU compare](https://patents.google.com/patent/WO2008119756A1/en), WO 2008/119756 | Two processors run the same program a few cycles apart, and their outputs are compared |
| [Data processing system having lockstep operation](https://patents.google.com/patent/US10802932B2/en), US 10,802,932 | One processor carries on when the other of a pair fails |
| X. Iturbe et al., [The Arm Triple Core Lock-Step (TCLS) Processor](https://doi.org/10.1145/3323917), ACM TOCS 36(3), 2019 | Three processors in lockstep behind a voter |
| C. Gkiokas and M. Schoeberl, [A Fault-Tolerant Time-Predictable Processor](https://doi.org/10.1109/NORCHIP.2019.8906947), NORCAS 2019 | The same for a processor built for predictable timing |
| Siemens, [SIMATIC S7-1500R/H](https://www.siemens.com/s7-1500-rh), system manual A5E41814787 | A plant controller and its backup, which takes over when the first one fails |
| A. Avižienis, [The N-Version Approach to Fault-Tolerant Software](https://doi.org/10.1109/TSE.1985.231893), IEEE TSE SE-11(12), 1985 | Independently written versions of a program, run side by side and compared |
| J. C. Knight and N. G. Leveson, [An Experimental Evaluation of the Assumption of Independence in Multiversion Programming](https://doi.org/10.1109/TSE.1986.6312924), IEEE TSE SE-12(1), 1986 | 27 versions, a million tests: more failures in common than independent faults would give |
| S. S. Brilliant, J. C. Knight and N. G. Leveson, [The Consistent Comparison Problem in N-Version Software](https://doi.org/10.1109/32.41339), IEEE TSE 15(11), 1989 | Correct versions that each compare a value for themselves can decide differently |
| J. Ron, B. Baudry and M. Monperrus, [N-Version Programming with Coding Agents](https://arxiv.org/abs/2606.20158), 2026 | The 1986 experiment with 48 versions written by coding agents: again failures in common, many where the specification is hard or ambiguous |
| [High reliability industrial controller using tandem independent programmable gate-arrays](https://patents.google.com/patent/US6463339B1/en), US 6,463,339 | One control program built differently in several FPGAs, whose outputs are compared |
| M. Hicks and S. Nettles, [Dynamic Software Updating](https://doi.org/10.1145/1108970.1108971), ACM TOPLAS 27(6), 2005 | Changing a program while it runs |

### Links with a fixed schedule

[Pallet](35-PALLET.md#earlier-work) says how our own link relates to these. FlexRay is under [Protocols](#protocols).

| Work | What it does |
| --- | --- |
| H. Kopetz and G. Grünsteidl, [TTP: A Protocol for Fault-Tolerant Real-Time Systems](https://doi.org/10.1109/2.248873), IEEE Computer 27(1), 1994 | A bus on which every node sends in slots of its own |
| SICK, [HIPERFACE DSL](https://www.sick.com/us/en/hiperface-dsl-motor-feedback-purely-digital-for-the-first-time/w/blog-hiperface-dsl-motor-feedback-purely-digital-for-the-first-time) | A motor's position over the wires of the encoder's supply, in step with the regulator |

### Programs from hardware

[Chips from their Verilog](34-CHIPS-FROM-VERILOG.md) says how `escrtl` relates to these.

| Work | What it does |
| --- | --- |
| F. Balarin et al., [Synthesis of Software Programs for Embedded Control Applications](https://doi.org/10.1109/43.766731), IEEE TCAD 18(6), 1999 | State machines to microcontroller programs, through a graph that also predicts size and running time |
| D. J. Greaves, [A Verilog to C Compiler](https://www.cl.cam.ac.uk/~djg11/pubs/A008_djgreaves.pdf), RSP 2000 | Synthesisable Verilog to C, for simulation |
| [Verilator](https://www.veripool.org/verilator/) | Verilog to C++, for simulation. We also use it for lint and for long runs of the RTL |
| V. Tomoiagă, [FakePGA](https://hackaday.com/2022/12/31/want-to-play-with-fpgas-use-your-pico/), 2022 | Verilator's C++ on an RP2040, with the design's ports on its pins |

## Proof and certificates

| Work | Used for |
| --- | --- |
| M. Sheeran, S. Singh and G. Stålmarck, [Checking Safety Properties Using Induction and a SAT-Solver](https://doi.org/10.1007/3-540-40922-X_8), FMCAD 2000 | k-induction, one of the two methods of the unbounded [proofs](04-VERIFICATION.md#formal-proofs) |
| A. R. Bradley, [SAT-Based Model Checking without Unrolling](https://doi.org/10.1007/978-3-642-18275-4_7), VMCAI 2011 | IC3, also called PDR, the other |
| J. A. Goguen and J. Meseguer, [Security Policies and Security Models](https://doi.org/10.1109/SP.1982.10014), IEEE S&P 1982 | Non-interference, the property that lets one context be reloaded beside the others |
| [riscv-formal](https://github.com/YosysHQ/riscv-formal) | The form of the instruction-set proof: one checker for each instruction, held against the core at every commit |
| D. L. Dill, [Timing Assumptions and Verification of Finite-State Concurrent Systems](https://doi.org/10.1007/3-540-52148-8_17), LNCS 407, 1990 | Zones and difference bounds, on which [`escert`](33-CERTIFICATES.md) is built |
| J. Bengtsson and W. Yi, [Timed Automata: Semantics, Algorithms and Tools](https://doi.org/10.1007/978-3-540-27755-2_3), LNCS 3098, 2004; K. G. Larsen, P. Pettersson and W. Yi, [UPPAAL in a Nutshell](https://doi.org/10.1007/s100090050010), STTT 1(1–2), 1997 | The algorithms on those zones |
| T. Hune, J. Romijn, M. Stoelinga and F. Vaandrager, [Linear Parametric Model Checking of Timed Automata](<https://doi.org/10.1016/S1567-8326(02)00037-1>), JLAP 52–53, 2002; É. André and L. Fribourg, [Behavioral Cartography of Timed Automata](https://doi.org/10.1007/978-3-642-15349-5_5), RP 2010 | Timing with the clock as a parameter, for certificates that cover every clock |
| G. C. Necula, [Proof-Carrying Code](https://doi.org/10.1145/263699.263712), POPL 1997 | The [admission kernel](28-CONTRACTS.md#admission-certificates): an untrusted tool finds the certificate, and the host checks it |

## Protocols

Which program implements what, and what checks each one, is in [Protocols](31-PROTOCOLS.md). [The audit of December
2026](history/PROTOCOL-AUDIT.md) goes through the clauses and limits of the first 28 models. The programs for
quadrature encoders and RC servos follow common practice, without a document. A row can hold several protocols, and a
few rows are devices or formats that the list counts under the bus they use.

The edition named is the one we read. Where the current standard is sold and we did not read it, the entry says so and
names what we used instead.

| Protocol | Source |
| --- | --- |
| 1-Wire | Maxim, DS18B20 datasheet 19-7487, rev. 6 (July 2019) |
| 10BASE-T | [IEEE Std 802.3-2012, section one](https://www.my-wire.de/schnittstellenbeschreibung/ethernet.pdf), clauses 3, 4, 7 and 14, with the [2022 edition](https://standards.ieee.org/ieee/802.3/10422/)'s errata |
| AVR serial programming | Microchip, [ATmega48A to ATmega328P datasheet](https://ww1.microchip.com/downloads/aemDocuments/documents/MCU08/ProductDocuments/DataSheets/ATmega48A-PA-88A-PA-168A-PA-328-P-DS-DS40002061B.pdf), DS40002061B (August 2020) |
| BiSS C | [Protocol description](https://biss-interface.com/wp-content/uploads/2025/10/BiSS_C_protocol_D2en.pdf) rev. D2 (2023), [AN3](https://biss-interface.com/wp-content/uploads/2025/07/BiSS_AN3_appnote_E3en.pdf) rev. E3 (2025) for the CRC, [AN21](https://biss-interface.com/wp-content/uploads/2025/07/BiSS_AN21_appnote_A1en.pdf) rev. A1 (2017) for its test vectors |
| CAN | Bosch, CAN Specification 2.0 (1991), part B; Hartwich and Bassemir, "The Configuration of the CAN Bit Timing", 6th iCC, 1999. ISO 11898-1:2024 is sold and was not read |
| DALI | Renesas, [R01AN5396](https://www.renesas.com/en/document/apn/rx65n-group-application-note-dali-2-lighting-communication-using-rx65n-cloud-kit-control) (2022) and [R01AN4653](https://www.renesas.com/en/document/apn/rl78g13-dali-2-communication-driver-application-notes-rev101) (2019), and Microchip, [TB3200](https://onlinedocs.microchip.com/oxy/GUID-0CDBB4BA-5972-4F58-98B2-3F0408F3E10B-en-US-1/GUID-910C4B97-3A38-4F04-A78A-DF74EE1A3612.html), which reproduce the timing of IEC 62386-101 edition 2. The standard is sold and was not read |
| DCF77 | PTB, [time code](https://www.ptb.de/cms/en/ptb/fachabteilungen/abt4/fb-44/ag-442/dissemination-of-legal-time/dcf77/dcf77-time-code.html) and [50 years of time dissemination with DCF77](https://www.ptb.de/cms/fileadmin/internet/fachabteilungen/abteilung_4/4.4_zeit_und_frequenz/pdf/2011_PTBMitt_50a_DCF77_engl.pdf), PTB-Mitteilungen 119 (2009) |
| DHT22 | Aosong, [AM2302 technical manual](https://www.aosong.com/uploadfiles/2025/04/20250417105409216.pdf) V1.0 (March 2019) |
| DMX512 | [ANSI E1.11-2024](https://tsp.esta.org/tsp/documents/published_docs.php) (ESTA) |
| DShot | [DSHOT, the missing handbook](https://brushlesswhoop.com/dshot-and-bidirectional-dshot/). There is no official text |
| EM4100 | EM Microelectronic, [EM4100 datasheet](https://docs.rs-online.com/6ee7/0900766b8161beae.pdf) (2004) and the compatible [EM4200](https://www.emmicroelectronic.com/sites/default/files/products/datasheets/em4200_ds.pdf) v3.2 (2013); [AN428](https://www.emmicroelectronic.com/sites/default/files/products/datasheets/an428.pdf) (2010) |
| EV1527 | Silvan Chip, EV1527 datasheet |
| FlexRay | FlexRay Communications System, Protocol Specification v2.1 rev. A and v3.0.1 |
| HD44780 | Hitachi, HD44780U datasheet, ADE-207-272(Z) rev. 0.0 (1999) |
| HDLC | [RFC 1662](https://www.rfc-editor.org/rfc/rfc1662), PPP in HDLC-like Framing (1994) |
| HDMI-CEC | HDMI Specification 1.3 (2006), supplement 1. The CEC text of HDMI 1.4b and 2.1b goes to adopters and was not read |
| I²C | NXP, [UM10204](https://www.nxp.com/docs/en/user-guide/UM10204.pdf) rev. 7.0 (October 2021); Solomon Systech, SSD1306 datasheet rev. 1.1, for the display |
| I²S | NXP, UM11732 rev. 3.0 (February 2022) |
| Infrared: NEC | Vishay, [Data Formats for IR Remote Control](https://www.vishay.com/docs/80071/dataform.pdf), doc. 80071; [SB-Projects, NEC](https://www.sbprojects.net/knowledge/ir/nec.php) |
| Infrared: JVC, RC5, RC6, RC-MM, Sharp, Sony SIRC | [SB-Projects](https://www.sbprojects.net/knowledge/ir/index.php), one page for each. The makers' own texts are not public |
| Infrared: Panasonic | [IRMP](https://www.mikrocontroller.net/articles/IRMP) and [Arduino-IRremote](https://github.com/Arduino-IRremote/Arduino-IRremote), from their descriptions of the Kaseikyo frame |
| Infrared: Samsung | Samsung, KS51840 datasheet; Arduino-IRremote |
| IO-Link | [IO-Link Interface and System Specification](https://io-link.com) V1.1.4 (June 2024) |
| ISO 7816-3 | [ETSI TS 102 221](https://www.etsi.org/deliver/etsi_ts/102200_102299/102221/) V18.4.0 (May 2026), which gives the same electrical layer, characters and T = 0. ISO/IEC 7816-3 is sold and was not read |
| J1850 VPW | Freescale's and Texas Instruments' application notes on VPW. SAE J1850 is sold and was not read |
| Joybus | N64brew wiki, [Joybus Protocol](https://n64brew.dev/wiki/Joybus_Protocol), revision 5942 (October 2026), made by measurement. Nintendo has published none |
| JTAG | Texas Instruments, [SSYA002D, IEEE Std 1149.1 Testability Primer](https://www.ti.com/lit/an/ssya002d/ssya002d.pdf) (1997) and [LM3S2678 datasheet](https://www.ti.com/lit/ds/symlink/lm3s2678.pdf) (2014); AMD, [UG570](https://docs.amd.com/r/en-US/ug570-ultrascale-configuration/TAP-Controller-and-Architecture). IEEE 1149.1-2013 is sold and was not read |
| KNX TP1 | KNX Association, "Serial Data Transmission and KNX Protocol" (tutor seminar, E0808f); onsemi, NCN5121/D rev. 5 (2026) |
| LIN | LIN Specification Package, revision 2.2A (2010). ISO 17987-3:2025 is sold and was not read |
| M-Bus | [The M-Bus: A Documentation](https://m-bus.com/documentation), rev. 4.8. EN 13757-2 is sold and was not read |
| MAX7219 | Maxim, MAX7219/MAX7221 datasheet |
| MDIO | IEEE Std 802.3 clause 22, from published accounts of it. We did not have the clause itself |
| Microwire | Microchip, [93AA46/93LC46/93C46 datasheet](https://ww1.microchip.com/downloads/aemDocuments/documents/MPD/ProductDocuments/DataSheets/93AA46A-B-C-93LC46A-B-C-93C46A-B-C-1-Kbit-Microwire-Compatible-Serial-EEPROM-Data-Sheet-DS20001749.pdf), DS20001749L (2022) |
| MIDI | [MIDI 1.0 Electrical Specification Update](https://midi.org/specs), CA-033 (2014) |
| MIL-STD-1553B | [MIL-STD-1553B](https://quicksearch.dla.mil/qsDocDetails.aspx?ident_number=36973) (1978) with notices 1, 2 and 4; its limits checked against revision C (2018) |
| Modbus RTU | [MODBUS over Serial Line](https://www.modbus.org/modbus-specifications) V1.02 (2006) and MODBUS Application Protocol V1.1b3 |
| Morse code | [Recommendation ITU-R M.1677-1](https://www.itu.int/rec/R-REC-M.1677-1-200910-I/en) (2009) |
| NMRA DCC | [NMRA S-9.1](https://nmra.org/index-nmra-standards-and-recommended-practices) (draft of June 2026) and S-9.2 |
| nRF24L01+ | Nordic, nRF24L01+ Product Specification 1.0 |
| Oregon Scientific v2.1 | "Oregon Scientific RF Protocol Description", versions 1.0, 2.1 and 3.0 (June 2011) |
| PROFIBUS DP | The open-source master [profirust](https://github.com/rahix/profirust); Siemens, SIMATIC NET FDL Programming Interface. IEC 61158 is sold and was not read |
| PS/2 | IBM, [Personal System/2 Hardware Interface Technical Reference](https://www.bitsavers.org/pdf/ibm/pc/ps2/84F9735_PS2_Hardware_Interface_Technical_Reference_Common_Interfaces_Oct90.pdf) (1990, with pages of 1991) and [Keyboards (101- and 102-Key)](https://ardent-tool.com/docs/pdf/ibm_hitrc11.pdf) (1990) |
| Qi | [Qi Specification](https://www.wirelesspowerconsortium.com/knowledge-base/qi-specification/) v1.3, Communications Protocol and Physical Layer; NXP, AN4701 |
| S.BUS | [bolderflight/sbus](https://github.com/bolderflight/sbus) and other open implementations. Futaba has published none |
| S/PDIF | [EBU Tech 3250-E](https://tech.ebu.ch/docs/tech/tech3250.pdf), 3rd edition (2004), which has the same frame. IEC 60958 is sold and was not read |
| SD card, in SPI mode | [SD Physical Layer Simplified Specification](https://www.sdcard.org/downloads/pls/) v9.10 (2023); [SanDisk product manual](https://www.brokentoaster.com/arduinomp3/files/Sandiskmanual-SecureDigital2.2.pdf#page=109) rev. 2.2 (2004), for the timing that the first leaves out |
| SDI-12 | [SDI-12 standard](https://www.sdi-12.org/), version 1.4 (February 2023) |
| SENT | NXP, [AN4219](https://www.nxp.com/docs/en/application-note/AN4219.pdf); Microchip, [the recommended J2716 CRC](https://onlinedocs.microchip.com/oxy/GUID-04B5982F-17EC-4A6E-B7FE-72DF0A5463B9-en-US-3/GUID-23F22D39-15E3-4B81-A752-CC095EE469F1.html). SAE J2716 is sold and was not read |
| SMBus | [SMBus Specification](https://smbus.org/specs/) 3.2 (January 2022) |
| SNES controller | [US patent 5,207,426](https://patents.google.com/patent/US5207426A/en); Texas Instruments, [CD4021B datasheet](https://www.ti.com/lit/gpn/cd4021b), SCHS024C; the bit order from the [SNES Development Manual](https://archive.org/details/snes_manual1), book I (1993) |
| SPI | Microchip, 25AA020A/25LC020A datasheet, DS20001833H; Winbond, [W25Q80DV/DL datasheet](https://datasheet.lcsc.com/datasheet/pdf/a7f66f56b779e6b9f43a9efa6e77d65e.pdf?productCode=C115408), rev. H (2015) |
| SSI | SICK, Technical Information 8027422, "SSI Interface Description" (February 2022) |
| STEP/DIR | Allegro, A4988 datasheet |
| SWD | Arm, [Debug Interface Architecture ADIv5.0 to ADIv5.2](https://support.arm.com/documentation/ihi0031/latest), IHI 0031G (2022) |
| SWIM | STMicroelectronics, [UM0470](https://www.st.com/resource/en/user_manual/cd00173911-stm8-swim-communication-protocol-and-debug-module-stmicroelectronics.pdf) rev. 4 (2016) |
| TM1637 | Titan Micro Electronics, TM1637 datasheet V2.4 |
| UART | [Recommendation ITU-T V.14](https://www.itu.int/rec/T-REC-V.14/en) (March 1993), for how far a sender's rate may be off |
| UDP over IPv4 | The formats of [RFC 768](https://www.rfc-editor.org/rfc/rfc768) and [RFC 791](https://www.rfc-editor.org/rfc/rfc791), checked by Wireshark |
| USB, low and full speed | [Universal Serial Bus Specification 2.0](https://www.usb.org/document-library/usb-20-specification) (2000), in the bundle of June 2025 with its errata; [Device Class Definition for HID 1.11](https://www.usb.org/document-library/device-class-definition-hid-111) |
| USB Power Delivery | [Specification revision 3.3, version 1.0](https://www.usb.org/document-library/usb-power-delivery) (16 October 2026), chapter 5 |
| VGA | [The 640 × 480 timing at 60 Hz](https://en.wikipedia.org/wiki/Video_Graphics_Array#Signal_timings) |
| Wiegand | [SIA AC-01-1996.10](https://www.securityindustry.org/industry-standards/sia-ac-01-1996-10/), its limits as reader makers quote them. The standard is sold and was not read |
| WS2801 | Worldsemi, WS2801 datasheet |
| WS2812 | Worldsemi, WS2812B-V5W datasheet V6.1 (2020) and WS2812B-V6 V1.1 (2025) |
| XY2-100 | SCANLAB, "XY2-100 Standard"; Raylase, "XY2-100 protocol" |

## Recordings, decoders and designs

| Source | Used for |
| --- | --- |
| [sigrok-dumps](https://github.com/sigrokproject/sigrok-dumps) | Recordings of real devices, which [programs are run against](31-PROTOCOLS.md#how-they-are-tested) and from which [`esclearn`](20-LEARN.md) learns protocols |
| [sigrok](https://sigrok.org), [IRMP](https://www.mikrocontroller.net/articles/IRMP), [Wireshark](https://www.wireshark.org), [rtl_433](https://github.com/merbanan/rtl_433), [rc-switch](https://github.com/sui77/rc-switch) and the [DCC](https://github.com/FrightRisk/sigrok-DCC-Protocoll) and [SENT](https://github.com/enp6s0/sent-decoder) decoders for sigrok, and [three proposed to it](31-PROTOCOLS.md#outside-decoders) | [Decoders written by others](31-PROTOCOLS.md#outside-decoders) that read the chip's pins |
| [LogicAnalyzer](https://github.com/gusmanb/logicanalyzer), by gusmanb | The firmware of the second Pico that records the FPGA bench |
| [rp2040-doom](https://github.com/kilograham/rp2040-doom), by Graham Sanderson, from [Chocolate Doom](https://github.com/chocolate-doom/chocolate-doom) | The game on the [DOOM console](25-DOOM-CONSOLE.md)'s Pico W |
| [`tt06_ttrpg_dice`](https://github.com/sanojn/tt06_ttrpg_dice) by Jonas Nilsson, [`tt02-verilog-spi-7-channel-pwm-driver`](https://github.com/krasin/tt02-verilog-spi-7-channel-pwm-driver) by Ivan Krasin, [`tt02-rc5-receiver`](https://github.com/jeanthom/tt02-rc5-receiver) by Jean Thomas and [`74hc595`](https://github.com/splinedrive/74hc595) by Hirosh Dabui, all Apache-2.0 | The [four chips](34-CHIPS-FROM-VERILOG.md#the-four-chips) that `escrtl` translates. The commit of each is beside its copy in [`test/chips/`](../test/chips) |
| [Jane Street's ASIC puzzle of 2026](https://github.com/janestreet/asic-puzzle-2026) | The chip that [one program stands in for](26-PUZZLE-CHIP.md) |

## Process, shuttle and tools

[Toolchain](05-TOOLCHAIN.md#versions) has the revision of each tool, and [Tool bugs](24-TOOL-BUGS.md) the reports we
rely on.

| Source | Used for |
| --- | --- |
| Tiny Tapeout: [IHP template](https://github.com/TinyTapeout/ttihp-verilog-template), [GPIO](https://www.tinytapeout.com/specs/gpio/), [demo board](https://tinytapeout.com/specs/pcb-etr/), [clock](https://www.tinytapeout.com/specs/clock/) and [local hardening](https://www.tinytapeout.com/guides/local-hardening/) | The tile, its pins, and the board that carries the chip |
| [LibreLane configuration reference](https://librelane.readthedocs.io/en/stable/reference/configuration.html) | The settings of the layout flow |
| [IHP-Open-PDK](https://github.com/IHP-GmbH/IHP-Open-PDK) and its [SRAM documentation](https://ihp-open-pdk-docs.readthedocs.io/en/latest/contents/reference_libraries/sram.html) | Standard cells and the two memories |
| [Loom, CMOS5L integration notes](https://github.com/thomasgilbert481/tt_um_loom/blob/main/docs/tt_cmos5l_facts.md) (Apache 2.0) | The recipe for placing, powering and extracting the memories, from which ours is adapted |
| [Tiny Tapeout, SRAM example for CMOS5L](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example) | The shuttle's own use of a memory, with Magic's DRC off as in ours |
| [K. Pettit, IHP SRAM macro on a CMOS5L tile](https://kdp1965.github.io/ihp-um-janestreet-prism/ihp_sram_macro.html) | Another way to integrate them |
