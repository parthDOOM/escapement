# How AI was used

AI assistants did a large share of the typing and much of the searching on this project. This
chapter covers what they did, who worked with them, how they were run, and how their work was
checked. The checks are built so that an assistant's say-so is not enough: solvers check the
proofs, tests must catch planted bugs, decoders written by other people read the pins, and the
bench runs the programs. They have a known gap, described below: where a program and its bus
model were both written with an assistant, a misreading they share can pass every check.

## What the assistants did

| Area | Work |
| --- | --- |
| Writing | Code and patches across the RTL, toolchain, tests and site; documentation; commit messages |
| Checking | Bug hunting after version 3.3; adversarial testing; ideas for which kinds of test to write |
| Research | Reading data sheets and specifications for timing numbers and protocol details |
| Infrastructure | Setting up and maintaining the tool environments; continuous-integration setup and fixes; code management across branches and worktrees |
| Physical design | Experiments with different layout settings; the move from a 6 × 4 to an 8 × 4 tile design |
| Bench | Recording logs of FPGA bench runs |
| Demos | Changes to the DOOM code so that it runs with the chip as its display and sound processor ([25-DOOM-CONSOLE](25-DOOM-CONSOLE.md)); the project video, which is generated from code |

## Who worked with them

The project is mine (parthDOOM), and the design decisions are mine. Other people drove parts of
it with an assistant beside them:

- **Samhita** drove the first held-out round ([heldout/RESULTS.md](../heldout/RESULTS.md)), with AI
  as the assistant.
- **Dhruv and Gahan** took that work on to the second held-out round, of the pool's other sixteen protocols, done on 22 December 2026. There one AI session wrote each protocol's interface sheet, bus model, cases and program ([its results](../heldout/round2/RESULTS.md)).
- **Pranav** worked on the transition from 6 × 4 to 8 × 4 tiles, with AI as the assistant.

## How the assistants were run

Every session ran in manual mode: each command and each change needed approval before it ran. In
automatic mode the assistants often started long, unbounded tasks where a targeted run, chosen
from experience on earlier projects, answered the question far faster. Keeping a person on every step kept the runs short and the machine free for
the jobs that mattered.

The models used most were Claude Opus 5.5 and Astra 6.1, both at high reasoning effort.

## How AI-written work is checked

An assistant can write a plausible test that checks nothing, or misread a specification the same
way twice. The project's verification is built so that no result depends on trusting the code's
author, human or AI:

- **Formal proofs.** SymbiYosys proves the deadline property and each of the 55 instructions
  against the specification ([04-VERIFICATION](04-VERIFICATION.md)). The proofs are also run
  against 194 planted bugs, each of which must make its proof fail, so a proof that checks
  nothing is caught.
- **Mutation testing.** Bugs are planted in the RTL and in the firmware's timing, and the test
  suites must catch them. The counts are in the [README](../README.md#results-in-detail).
- **Independent models.** The instruction-set simulator and the RTL run in lockstep and must agree
  on every pin, every cycle. A timing certificate checker (`escert`) proves each program's
  deadlines statically, and the bench checks them on an FPGA.
- **Outside judges.** Where one exists, a sigrok protocol decoder, written by other people, reads
  the pins and must decode what the test meant to send.
- **Separation inside the first held-out round.** The bus model a program is tested against was written by a separate, fresh session from the specification, not by the session that wrote the program. The second round was not separated: one session wrote both, so there the outside decoders and the published controls carry that weight. Both came from the same kind of assistant, so a shared misreading is possible, and
  it happened: the December specification audit, which read each program and model again
  against the current edition of its specification, found four bugs that the models, controls, decoders and
  bench had all passed, because each model shared the gap with its program. Each is fixed and
  its model now checks the case ([heldout/RESULTS.md](../heldout/RESULTS.md#after-the-round-the-specification-audit-december-2026)).
- **Contracts and the oracle.** Generated firmware is judged by an oracle that sees only the pins
  and plays a worst-case peer inside the contract's envelope ([28-CONTRACTS](28-CONTRACTS.md)).
- **The bench.** Hardware results come from FPGA builds of the RTL, each run logged with the
  version it used ([fpga/results](../fpga/results/), [16-BRING-UP](16-BRING-UP.md)).

When these checks caught an assistant's mistake, the fix and the finding were recorded rather
than smoothed over: the tool bugs are in [24-TOOL-BUGS](24-TOOL-BUGS.md), and the decisions in
[06-DECISIONS](06-DECISIONS.md).

## Credits

With thanks to these videos:

- [Designing Silicon From Scratch](https://youtu.be/q6ytRHaTEXI) by Breaking Taps.
- [FPGAs Aren't Processors (Unless You Want Them to Be)](https://youtu.be/d3nuepnbmC4) by Excessive
  Overkill.
