# How AI was used

Escapement was designed, directed, verified and brought up on hardware by its authors. We used AI coding assistants to
draft code, tests, proofs, scripts and prose, to run layout trials, and to condense specifications, under our
supervision and review. Nothing went into the project without at least one of the authors looking at it. Every
architectural choice, specification rule, verification target and sign-off decision is ours.

Working with assistants has a known way to fail, and review does not always catch it. One misreading of a
specification can go into a program, the model that tests it and the page that describes it. All three then agree with
each other and not with the standard. So we did not rest correctness on an assistant's judgment, or on tests that share
its reading. We audited the work against the primary documents, and anchored it in evidence that depends neither on us
nor on an assistant: a solver's verdict, other people's decoders, and real hardware with controllers of its own.

[Division of work](#division-of-work) ·
[What does not depend on an assistant](#what-does-not-depend-on-an-assistant) ·
[What the audits and the hardware caught](#what-the-audits-and-the-hardware-caught)

## Division of work

**parthDOOM** conceived the architecture, owns the specification and the design decisions, reviewed and integrated the
changes, and ran the FPGA and bus-controller benches. **Samhita** led the [first held-out round](../heldout/RESULTS.md)
and verified its work. **Dhruv** and **Gahan** led the [second](../heldout/round2/RESULTS.md) and the
[third](../heldout/round3/RESULTS.md), and parthDOOM reviewed the work of all three. **Pranav** drove the move of the
physical design to 8 × 4 tiles. Work that is not attributed to anyone by name has had input from all the authors, to
varying degrees.

| Area | Decided and owned by us | Done with AI, reviewed by us |
| --- | --- | --- |
| Architecture and specification | The instruction set, the model of queued deadlines, the understudy, the trade-offs of pins and units, the formal semantics | Drafting the specification's text, checking its tables against the RTL, a second reading for gaps |
| Protocol specifications | The choice of the primary standards, and checking the extracts against them | Condensing long standards and datasheets to the details a program needs: timing limits, frame formats, state rules |
| Code and firmware | Module specifications, microarchitecture, the choice of protocols, debugging, acceptance | Drafting RTL, tools, programs, tests, site code, documentation and commit messages from our specifications |
| Verification | Which properties to prove, the invariants, the design of the mutation campaigns, the judgement on every failure | Drafting properties, test benches and mutation scripts, and reading RTL, programs and models for faults |
| Physical design | The floorplan, 6 × 4 and then 8 × 4 tiles, the constraints, the sign-off targets, and which trial became the layout | Layout trials when routing failed or an area was congested: changing settings and placement, running the flow, comparing the timing, routing and DRC reports |
| Benches and demos | The wiring, work with the oscilloscope and logic analyser, the physical runs (FPGA, ESP32, USB, SWD, 10BASE-T), the design of the demos | Drafting bench scripts, log parsers, the glue between [DOOM and the chip](25-DOOM-CONSOLE.md), and media scripts |

**Programs written by hand.** The authors led the assistants through the drafting of these programs step by step, and
reviewed what came out. Where a page calls a program written by hand, it means written in assembly in this way, and not
generated from a table, a contract or a chip's Verilog.

The models used were mostly Claude Opus 5.5, Claude Opus 5.6 and Sol 6.1, at high reasoning effort.

Four pieces of work were divided between AI sessions on purpose, so that one could show up the mistakes of another:

- The [RTL and the simulator](04-VERIFICATION.md#two-implementations-of-one-specification) were drafted from one
  specification in separate sessions that could not read each other's code, and are held to the same pins and commits
  on every tick.
- The [checker of the 53 instructions](04-VERIFICATION.md#what-each-instruction-does) was drafted from the specification
  in a session that had not read the core's execute logic.
- In the [first held-out round](../heldout/README.md) each program and the bus model that judges it came from separate
  sessions, kept apart by instruction and not by a barrier. In the second round one session drafted both, and [second
  judges](../heldout/judges/README.md) followed from another. In the [third](../heldout/round3/README.md) the briefs
  came from one session, and the checkers and programs from one that had never seen the project, each checker before
  its program.
- The second program of the [pair of UART transmitters](32-UNDERSTUDY.md#two-programs) was drafted without sight of
  the first.

## What does not depend on an assistant

- **Solvers.** SymbiYosys proves the deadline property and each of the 53 instructions against the specification. A
  property can still be written so that it says nothing, so 261 bugs are planted in the RTL, and each makes its
  proof fail ([verification](04-VERIFICATION.md)).
- **Other people's decoders.** sigrok, IRMP, Wireshark, rtl_433 and others read the pins of 86 of the library's 107
  programs. Each must also reject the same waveform with one pulse inverted ([outside
  decoders](31-PROTOCOLS.md#outside-decoders)).
- **Other people's hardware.** Eight protocols ran against an ESP32's controllers, a laptop's USB and Ethernet ports,
  an RP2040's debug port, a flash chip, an EEPROM or a display. [Recordings of 21 real
  devices](31-PROTOCOLS.md#recordings-of-real-devices) are played against the programs and models.
- **The chip itself.** It checks every deadline when an event is queued. A bug in `escert` can let a program through
  that later faults, but cannot put a late edge on a pin.

`escert` itself is tested with timing bugs planted in the library's programs. [None of the 757 it
certified](33-CERTIFICATES.md#how-far-to-trust-it) could be made to miss a deadline.

## What the audits and the hardware caught

No single check catches everything. These faults had passed the checks before them:

- **Six faults in the specification.** The RTL, the simulator and the proofs all followed it, so comparing them could
  not show that it was wrong. Reading the specification for what it should say, and running the chip against itself,
  found four, fixed in version 3.4.2 ([D-86 to D-89](06-DECISIONS.md#version-342)). A fifth came from reading too
  ([D-95](06-DECISIONS.md#the-understudy)), and the sixth from writing down the bus monitor's limits
  ([D-101](06-DECISIONS.md#the-bus-monitor)). Both are fixed in version 4.
- **Four of the first round's eight programs.** They had passed bus models from separate sessions, tests with planted
  mistakes, outside decoders and the first bench runs. The [audit](history/PROTOCOL-AUDIT.md) of programs and models
  against the published specifications found them.
- **Thirteen of the second round's sixteen programs.** Program and model had come from one session and shared their
  blind spots, the failure described at the top of this page. A [review the next
  day](../heldout/round2/RESULTS.md#after-the-round) against the specifications found them. [Second
  judges](../heldout/judges/README.md), drafted in one more session after that review, now catch all thirteen.
- **`escert`.** Random programs, planted bugs and reading its code turned up 28 mistakes that let it certify something
  it should not have, one of which hid a real fault in two Ethernet transmitters ([the
  list](33-CERTIFICATES.md#mistakes-found-in-escert-all-fixed)). The chip would have refused the late edges in any case.
- **`i2c_eeprom`.** Its model, its decoder and earlier benches had passed it. An ESP32 then lost transfers, because the
  program also reacted to two unconnected pins ([the ESP32 bench](../fpga/esp32/README.md#a-fault-it-found)).

Every one of these faults is fixed and has a test or a proof that fails without the fix. Twenty-one programs have no
outside decoder, eleven of them from the second round, and rest on our own models, which were checked against the
specifications. [Outside decoders](31-PROTOCOLS.md#outside-decoders) gives the reason for each of the other ten.
