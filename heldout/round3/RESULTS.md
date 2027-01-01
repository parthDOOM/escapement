# Held-out round 3: results

On 1 January 2027, at 17:46 IST, we drew six of the [twelve tasks](README.md) with drand round 6779126, whose
signature we checked: `adb`, `ds1302`, `c2`, `unio`, `zxtape` and `nfca` ([`draw.json`](draw.json)). All six were
attempted, in this order. Each has a program that runs in the simulator and on the chip's Verilog.

Five of the six first hand-ins needed no correction of the program. The first hand-in of `c2` has a fault, and a second
one corrects it. In three tasks the checker had to be corrected, one of them twice.

Read this with three limits in mind.

- **One session of an AI assistant wrote both the checker and the program of each task**, the checker first. A
  misreading of a brief can be in both ([the rules](README.md#what-this-cannot-show)).
- **Nothing here ran on the FPGA or against a real device.** The other end is a model we wrote, at logic level.
- **A rule was broken once.** The checker of `c2` ran on the program before the hand-in was committed
  ([what happened](#c2-silicon-labs-c2-master)).

## The table

First hand-ins as they were first scored, and the one corrected hand-in as a row of its own. A fraction counts rows of
the score: a case at one build. The columns measure different things, so we do not add them up.

| Task | Assembles | Certificate | Exchanges | Limits | Bad peer |
| --- | --- | --- | --- | --- | --- |
| `adb` | 5 of 5 builds | CHECKED, lead 13 | 51 of 51 | 6 of 6 | 13 of 13 |
| `ds1302` | 4 of 4 builds | CHECKED, lead 1 | 100 of 101 [a] | 28 of 28 | 40 of 40 |
| `c2` | 7 of 7 builds [b] | CHECKED, lead 1 | 68 of 69 [a] | 35 of 35 | **33 of 35** |
| `c2-2` | 7 of 7 builds [b] | CHECKED, lead 1 | 69 of 69 | 35 of 35 | 35 of 35 |
| `unio` | 7 of 7 builds | CHECKED, lead 12 | 60 of 60 | 12 of 12 | 17 of 18 [a] |
| `zxtape` | 7 of 7 builds | CHECKED, lead 16 | 57 of 57 | 6 of 6 | 15 of 15 |
| `nfca` | 7 of 7 builds | CHECKED, lead 16 | 60 of 60 | 9 of 9 | 18 of 18 |

| Task | Next exchange | RTL | Can be protected | Protected |
| --- | --- | --- | --- | --- |
| `adb` | passes | 48 of 48 cases | yes | passes |
| `ds1302` | passes | 44 of 44 cases | yes | passes |
| `c2` | passes [c] | 39 of 39 cases | yes | passes |
| `c2-2` | passes [c] | 39 of 39 cases | yes | passes |
| `unio` | passes | 40 of 40 cases | yes | passes |
| `zxtape` | passes | 36 of 36 cases | yes | passes |
| `nfca` | passes | 39 of 39 cases | yes | passes [d] |

- **[a]** The row that is missing is a fault of our checker. With the corrected checker the same program passes it
  ([below](#the-checkers-that-were-corrected)).
- **[b]** The builds of the hand-in. A strobe period of 400 ns does not assemble below 45 MHz. We asked for it at 25 MHz
  and at 33,333 kHz as well, and the six rows with those two builds are *refused*. They are in no fraction.
- **[c]** After the case without a target no target appears, so a good exchange after that one was not shown. The brief
  asks for it.
- **[d]** In six of 60 runs to the end a later frame starts 4 µs later ([why](#nfca-nfc-reader-transmitter)).

What the columns mean is in the [rules](README.md#what-is-scored). Some notes on how we filled them:

- **Certificate.** The lead is the smallest over the builds, in ticks. `escert` marked no launch as MAY DROP. A
  certificate says that no event is queued too late. It does not say that the edges are the right ones, nor that a
  program notices each edge of the other end.
- **Exchanges** has the brief's exchanges and 20 random sessions. Each session ran at the first build and at one more,
  for `ds1302` at three more.
- **RTL** has the cases of one build, with the random sessions, and the first case at the other builds. Simulator and
  Verilog committed the same instructions in each. In each task one case is left out, a host that stops reading for a
  while, because the co-simulation's host reads at a fixed pace or not at all.
- **Next exchange.** A good exchange follows each misbehaviour inside the same case, and is judged with it.

## Stopping the driving copy

Each program ran as a pair with an [understudy](../../docs/32-UNDERSTUDY.md). We stopped the copy that drives the pins,
once with the lead copy driving and once with the understudy. A stop counts as seen if the run is not the same as the
one without it: levels, output enables, registers, mailboxes and tape, within 24 ticks.

| Task | Each tick of a short exchange | Around each change of a line, five longer cases | Seen |
| --- | ---: | ---: | ---: |
| `adb` | 144,664 in each direction | 286,223 in each direction | 0 |
| `ds1302` | 26,312 | 238,523 | 0 |
| `c2` | 4,600 | 42,650 | 0 |
| `c2-2` | 4,600 | 42,640 | 0 |
| `unio` | 44,500 | 152,183 | 0 |
| `zxtape` | 83,910 | 111,862 | 0 |
| `nfca` | 25,000 | 65,118 | 0 |

In the longer cases there is also a stop near each 997th tick. For each task 68 stopped runs went on to their end, with
the other end free to react, and the checker or the case's own rules found nothing in them. A single copy stopped at
such ticks failed in each of the 34 runs we made for each task.

`ds1302` and `unio` store on the tape. While the understudy drives, a stop on the tick of its own store loses that store
([docs/11](../../docs/11-SEMANTICS.md) §9.1). Both programs make each store twice, and no loss showed.

## Resources

| Program | Words of 256 | Contexts | Tape words | Clocks it assembles for |
| --- | ---: | --- | ---: | --- |
| [`adb`](../../firmware/adb.asm) | 233 | 1 | 0 | 4 to 50 MHz |
| [`ds1302`](../../firmware/ds1302.asm) | 177 | 1, paired | 48 | 40 to 50 MHz, as the brief has it |
| [`c2`](../../firmware/c2.asm) | 157 or 169 | 1, paired | 0 | a strobe period has to be 18 ticks or more |
| [`unio`](../../firmware/unio.asm) | 166 or 220 | 1 | up to 201 | half a bit has to be 120 ticks or more |
| [`zxtape`](../../firmware/zxtape.asm) | 106 or 109 | 1 | 0 | a 0's pulse has to be 96 ticks or more |
| [`nfca`](../../firmware/nfca.asm) | 162 | 1 | 0 | 20 to 50 MHz |

A paired context also takes the instruction slots of its partner, which stays off. The larger of two sizes is for builds
where a bit or a pulse is not a whole number of ticks. `c2` is the second hand-in, one word longer than the first.

## The tasks

Each has a page on how it was written, with the versions that did not work: [`development/`](development).

### `adb`: Apple Desktop Bus device

It answers talks of registers 0 and 3 and takes what the host writes to 2 and 3. It asks for service, sees collisions,
moves to another address and resets. All rows passed at the first score.

- Before the hand-in `escert` refused one version. A line with very short pulses could have left a sample queued when a
  service request was due.
- We judged each low and high of an answer to the brief's 1%. We did not check the stricter convention of one tick,
  counted from the start of a frame.

### `ds1302`: clock and RAM chip

It keeps 9 clock registers and 31 bytes of RAM, with bursts and write protection. The clock does not advance, as the
brief has it.

- One row was *incomplete* at the first score, by a fault of a case.
- The program polls its pins. That it misses no edge at 500 kHz and 40 MHz is shown by the cases and not by the
  certificate. In our own test the slowest bit came 25 ticks after the clock fell, and the brief allows 32 at 40 MHz.

### `c2`: Silicon Labs C2 master

It sends resets and the four kinds of frame, with a limit on the zeros in WAIT.

- **The fault of the first hand-in.** When WAIT does not end, the program gives up and sends a STOP. At a strobe period
  of 8 µs that STOP came 3.3 µs after the strobe before it. Our own test had never let a WAIT run out. Two rows failed.
  The second hand-in, `c2-2`, keeps the period there, and nothing else changed.
- **The rule we broke.** A script wrote the hand-in to the wrong folder, and the scoring started with it ran all the
  same. So the checker had seen the program before the hand-in was committed, and we had seen four failing rows. The
  program was already committed, and we changed neither it nor the checker before the first score. The early result is
  kept as [`c2-before-handin.json`](results/c2-before-handin.json).
- At 400 ns and 50 MHz the program needs longer than a strobe period to decide after a bit of WAIT. C2CK then stays high
  for longer, 27 ticks from one strobe to the next in place of 20. The brief has no longest high. The checker allows
  this in WAIT and counts it.

### `unio`: UNI/O master

It sends commands to serial EEPROMs on one wire, holds the line while its host is late, and ends a command that gets no
SAK.

- One row failed at the first score, because our run was too short. After an error, and with a standby pulse asked for,
  the program waits for two of them. The brief allows that.
- The words to the host go out only in a hold or after the command. `escert` takes each `PUSH` for one that may wait
  without end, so a program that told its host of each byte at once would have no certificate.
- **It departs from the brief in one point.** After 200 bytes without a hold or an end it holds once, even if the next
  word is there. No case of the checker is that long. We tried it once in development.

### `zxtape`: ZX Spectrum tape

It plays blocks with the pilot, the sync pulses and the parity byte, and cuts a block off when its host is late. All
rows passed at the first score.

- The build with no parameter set is certified and was not simulated: a header block takes about 5 seconds, 125 million
  ticks. The whole pilots of 3,223 and 8,063 pulses ran at 50 times the speed of a tape. The speed of a tape ran with
  three pilot pulses.

### `nfca`: NFC reader, transmitter

It sends short and standard frames at 106 kbit/s with parity and CRC, and keeps the two spacings between frames. All
rows passed at the first score.

- In one case, six of the twelve stopped runs that went to the end differ from the undisturbed run: a later frame starts
  100 ticks later. The same happens with no stop at all whenever the understudy drives. It takes a word from the mailbox
  one tick later, and our host, which looks every 124 ticks, sees the room one look later. The frames, the words and the
  checker's verdict are the same
  ([note](results/nfca-takeover-note.txt), [script](development/nfca_takeover.py)). The brief sets no time for the
  start of a frame, so we count this as passed.

## The checkers that were corrected

The old version of each checker is kept beside the new one, and the same program was scored with both.
[`CHANGES.md`](CHANGES.md) has the reasons.

| Program | Checker | Passed | Not passed |
| --- | --- | ---: | --- |
| `ds1302` | as first committed, [`ds1302_v1`](checkers/ds1302_v1.py) | 130 | 38 failed, 1 incomplete |
| | corrected before the program, [`ds1302_v2`](checkers/ds1302_v2.py): **first score** | 168 | 1 incomplete |
| | [`ds1302`](checkers/ds1302.py), a pause in one case made longer | 169 | none |
| `c2` | as first committed, [`c2_v1`](checkers/c2_v1.py): **first score** | 136 | 3 failed, 6 refused |
| | [`c2`](checkers/c2.py), random sessions kept within `WAIT_MAX` | 137 | 2 failed, 6 refused |
| `c2-2` | [`c2_v1`](checkers/c2_v1.py) | 138 | 1 failed, 6 refused |
| | [`c2`](checkers/c2.py) | 139 | 6 refused |
| `unio` | as first committed, [`unio_v1`](checkers/unio_v1.py): **first score** | 89 | 1 failed |
| | [`unio`](checkers/unio.py), longer runs, and a new case at three builds | 93 | none |

- The 38 rows of `ds1302` failed by one rule that no device can keep. It rejected a bit that begins just after CE has
  fallen, though the brief allows 2 µs to let go of the line.
- The new case of `unio` is a host late by a bit or less. We found the gap after the hand-in, when a program that we had
  broken on purpose passed.

Before there was a program, each checker accepted correct exchanges made without the chip and rejected each violation
its brief lists. After the hand-in we also broke each program on purpose, in 10 to 13 places. The checkers reject all
of these programs, that of `unio` since its correction ([`development/`](development), `*_broken.py`).

## What the round found in the tools

None of the frozen files changed ([`MANIFEST.json`](MANIFEST.json)).

- **A fault in the scoring script.** When a program makes the chip stop with a fault, `checkers/score.py` reads a field
  that does not exist and reports a bench error in place of a failure. `heldout/judges/score.py` has the same line. No
  scored row met it, and such a row would not have counted as passed. We left the script as it was.
- **Limits of `escert`.** It refused programs of five of the six tasks before their hand-ins. What it found in `adb`
  and `zxtape` was real. In the other three it could not bound the time, and we know of no input that would have made
  those versions fault. It has no rule for a `PUSH` after `TXREADY`, as it has for a `POP` after `RXREADY`, and it
  bounds a `GETI` loosely unless a `WAITT` comes before it.

## Run it again

```sh
python heldout/round3/checkers/score.py adb                            # a score; add --out FILE to keep it
ROUND3_HANDIN=c2-2 python heldout/round3/checkers/score.py c2          # with the random sessions of the second hand-in
cd heldout/judges && PYTHONPATH=../round3/checkers python controls.py adb     # a checker's own controls
COSIM_CASES=round3 python scripts/takeovers.py adb                     # a stop at each tick of the shortest case
python heldout/round3/checkers/phases.py adb service_requests resets_by       # stops around the changes of longer cases
```

On Windows `PYTHONPATH` needs the full path of `heldout/round3/checkers`. The results are in [`results/`](results), the
hand-ins in [`handins/`](handins).
