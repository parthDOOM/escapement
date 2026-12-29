# How AI was used

Escapement was designed, directed, verified, and brought up on hardware by its authors. We used AI coding assistants
as drafting and implementation tools—to accelerate writing boilerplate, code, tests, proof scaffolding, scripts, and
prose—strictly under human specification, review, and integration. Every architectural choice, specification rule,
verification target, and signoff decision belongs to the team.

Even with human review, working with assistants carries a known failure mode: a single misreading of a specification
can propagate across an implementation, its test model, and its documentation so that all three agree with each other
while disagreeing with the standard. We did not rely on an assistant's judgment—or on self-consistent tests alone—to
catch that. Alongside manual audits against primary datasheets, we anchored verification in evidence independent of
both the authors and any assistant: a formal solver's verdict, third-party decoders, and real hardware with its own
controllers.

## Division of work

**parthDOOM** conceived the architecture, owns the specification and design decisions, reviewed and integrated the
changes, and ran the physical FPGA and bus-controller bring-up. **Samhita** led the [first held-out
round](../heldout/RESULTS.md), **Dhruv** and **Gahan** led the [second](../heldout/round2/RESULTS.md), and parthDOOM
reviewed the work of both. **Pranav** drove the physical-design move to 8 × 4 tiles. Work that is not attributed to
anyone by name here has had input and work from all the authors, to varying degrees.

Assistants were used strictly for drafting speed within boundaries set and verified by the team:

| Area | Owned and decided by the team | Assisted by AI (reviewed by the team) |
| --- | --- | --- |
| Architecture & spec | ISA, deadline-queue model, understudy mechanism, pin/unit trade-offs, formal semantics, and specification audits | Drafting specification prose and cross-checking tables against RTL |
| Code & firmware | Module specs, microarchitecture, protocol selection, debugging, review, and audits against published standards | Drafting RTL, toolchain code, firmware, tests, site code, docs, and commit messages from team specifications |
| Verification | Choosing properties to prove, specifying invariants, designing mutation and adversarial checks, and investigating every failure | Drafting formal property boilerplate, test harnesses, and mutation/fuzzing scripts |
| Physical design | Floorplan choices (including the move from 6 × 4 to 8 × 4 tiles), constraint decisions, and signoff targets | Writing parameter-sweep scripts and summarizing timing and DRC reports for team review |
| Bench & demos | Hardware wiring, oscilloscope and logic-analyser debugging, physical runs (FPGA, ESP32, USB, SWD, 10BASE-T), and demo architecture | Drafting bench harness scripts, log parsers, DOOM console output-bridge glue ([25-DOOM-CONSOLE](25-DOOM-CONSOLE.md)), and media scripts |
| Research | Selecting primary standards and verifying every timing limit and edge case by hand against published datasheets | First-pass lookup and summarization of datasheet sections before manual verification |

The models used were mostly Claude Opus 5.5, Claude Opus 5.6, and Sol 6.1, at high reasoning effort.

## What does not depend on an assistant

- **Solvers.** SymbiYosys proves the deadline property and each of the 53 instructions against the team's
  specification. Because a formal property can still be written vacuously, 258 bugs are planted in the RTL, and each
  must make its proof fail ([04-VERIFICATION](04-VERIFICATION.md)).
- **Other people's decoders.** sigrok, IRMP, Wireshark, rtl_433 and others decode the pins of 81 of the 91 programs
  outside the second held-out round. Each decoder must also reject the same waveform with one pulse inverted ([outside
  decoders](31-PROTOCOLS.md#outside-decoders)).
- **Other people's hardware.** Eight protocols ran against an ESP32's controllers, a laptop's USB and Ethernet ports,
  an RP2040's debug port, a flash chip, or a display. [Recordings of 21 real devices](31-PROTOCOLS.md#recordings-of-real-devices)
  are played against the programs and models.
- **The chip itself.** Hardware admission checks every deadline when an event is queued. A bug in `escert` can cause a
  program to be rejected at build time or fault at runtime, but cannot put a late edge on a pin.

Two further checks set independent engineering artifacts against each other. Starting from the team's formal
semantics, the RTL and the simulator were implemented in separate passes that could not read each other's code, and
are held to cycle-by-cycle pin lockstep. `escert` is tested against adversarial timing bugs planted in the library,
and [none of the 757 programs it certified](33-CERTIFICATES.md#how-far-to-trust-it) has ever faulted on a deadline.

## What our audits and hardware caught

No single check catches everything, and we treated every layer—human-written or assistant-drafted—as suspect until
independently verified. The faults caught before signoff show why we kept manual spec audits, adversarial testing, and
real-hardware runs mandatory:

- **Four faults in the specification.** Because the RTL, the simulator, and the proofs all implemented the written
  specification faithfully, equivalence checks could not flag them. Manual specification review by the team caught all
  four, fixed in version 3.4.2 ([D-86 to D-89](06-DECISIONS.md)), and a fifth was caught and fixed in version 4. The
  chip is now also self-checked across short vs. long waits and across restarts vs. resets.
- **Four of the first round's eight programs.** These subtle protocol edge cases passed independently built models,
  negative controls, external decoders, and initial bench runs. They were caught when the team ran an
  [audit](history/PROTOCOL-AUDIT.md) of every program and model directly against its published specification.
- **Thirteen of the second round's sixteen programs.** During the timed second held-out sprint, drafting each program
  and its test model within the same workflow produced correlated blind spots—exactly the failure mode described at
  the top of this page. Before accepting the round, the team ran a planned next-day
  [review](../heldout/round2/RESULTS.md#after-the-round) against the primary standards, which caught and fixed all
  thirteen.
- **`escert` itself.** Deliberate adversarial testing, mutation campaigns, and manual audits of the analyzer uncovered
  27 soundness bugs that let `escert` certify too loosely, including one that masked a real fault in two Ethernet
  transmitters ([the list](33-CERTIFICATES.md#soundness-bugs-found-so-far)). Throughout, hardware admission prevented
  any late edge from reaching a pin.
- **`i2c_eeprom`.** Its model, its decoder, and earlier benches all passed it. Testing against a physical ESP32 then
  exposed dropped transfers caused by the program watching two unconnected pins ([the ESP32
  bench](../fpga/esp32/README.md#a-fault-it-found)).

Every one of these faults is fixed and locked behind a regression test or proof that fails without the fix.
Twenty-one programs still have no outside decoder, eleven of them from the second round, and rely on our own
spec-audited models. [Protocol tests](31-PROTOCOLS.md#outside-decoders) gives the reason for each of the other ten.
