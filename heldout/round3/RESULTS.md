# Held-out round 3: results

On 31 December 2026 we published a pool of [twelve tasks](README.md), each with its brief. The next day a public random
number, drand round 6779126, picked six: `adb`, `ds1302`, `c2`, `unio`, `zxtape` and `nfca` ([`draw.json`](draw.json)).
Dhruv Shah and Gahan Makwana, who had led round 2, led this one too. An AI assistant that had never seen the project
drafted the checker and then the program of each task, under the authors' supervision and review.

**All six work**: in the simulator, on the chip's Verilog, and on the FPGA with the other end played live. In each, the
copy that drives the pins can be stopped in the middle of an exchange, and the other end gets the same answers.

[On the FPGA](#on-the-fpga) · [Stopping the driving copy](#stopping-the-driving-copy) · [The scores](#the-scores) ·
[Resources](#resources) · [The tasks](#the-tasks) · [The checkers](#the-checkers) · [Run it again](#run-it-again)

## On the FPGA

Each program ran the exchange of its brief on the FPGA bench. A Pico W made the chip's clock, played the other end live
from the checker's own model, gave the host's words and recorded the pins. Each recording was judged twice: against the
simulator, edge by edge, and by the task's checker.

| Program | Edges of the chip | Furthest from the simulator's | Driving copy stopped | Same stop, understudy switched off |
| --- | ---: | --- | --- | --- |
| `adb` | 72 | 7 ticks | 20 of 20 pass | 4 of 4 fail |
| `ds1302` | 99 | 9 ticks | 20 of 20 pass | 4 of 4 fail |
| `c2` | 453 | 0 | 20 of 20 pass | 4 of 4 fail |
| `unio` | 449 | 0.5 tick | 20 of 20 pass | 4 of 4 fail |
| `zxtape` | 124 | 0.2 tick | 20 of 20 pass | 4 of 4 fail |
| `nfca` | 168 | 0.5 tick | 20 of 20 pass | 4 of 4 fail |

- **Undisturbed.** Every edge was where the simulator has it, and the checker passed every recording. The chip's edges
  were within 1 tick of 40 ns for the four programs that send at their own times. `adb` and `ds1302` answer edges that
  they wait for, so a few ticks depend on when one falls: up to 7 ticks of 40 ns and 9 of 20 ns.
- **Stopped.** One stop in each run of a pair, at a moment drawn within the exchange. Every such run was judged like the
  undisturbed one. The same stop with no understudy broke the exchange each time.
- **Broken on purpose.** One or two programs for each task from [`development/`](development), such as an even parity
  bit in `nfca`. All were refused.
- **A whole tape header.** `zxtape` also played a header block at the speed of a tape, 8,063 pilot pulses and 19 bytes:
  8,370 edges in 5.09 s, each within 0.7 tick of its place.

The [record](../../fpga/results/2027-01-01-round3/RUNLOG.md) has every recording, and
[`round3bench.py`](../../fpga/tangprimer25k/round3bench.py) judges them again without the boards.

## Stopping the driving copy

In the simulator each program ran as a pair with an [understudy](../../docs/32-UNDERSTUDY.md), and the copy that drives
was stopped tick by tick, once with the lead copy driving and once with the understudy. A stop counts as seen if the
run is not the same as the one without it: levels, output enables, registers, mailboxes and tape, within 24 ticks.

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
the other end free to react, and all were right. A single copy, stopped at such ticks without an understudy, failed in
each of 34 runs for each task.

`ds1302` and `unio` store on the tape, and make each store twice, as [programs with an
understudy](../../docs/32-UNDERSTUDY.md#a-store-at-the-takeover) do. No store was lost.

`python scripts/replay.py adb` shows one such stop from a [recording](../../scripts/replay/adb.json), with an understudy
and without.

## The scores

Each hand-in as it was first scored. `c2-2` is the second hand-in of `c2`. A fraction counts rows of
the score: a case at one build. The columns measure different things, so we do not add them up.

| Task | Assembles | Certificate | Exchanges | Limits | Bad peer |
| --- | --- | --- | --- | --- | --- |
| `adb` | 5 of 5 builds | CHECKED, lead 13 | 51 of 51 | 6 of 6 | 13 of 13 |
| `ds1302` | 4 of 4 builds | CHECKED, lead 1 | 100 of 101 [a] | 28 of 28 | 40 of 40 |
| `c2` | 7 of 7 builds [b] | CHECKED, lead 1 | 68 of 69 [a] | 35 of 35 | 33 of 35 |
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

- **[a]** The other row was a fault of the checker. The same program passes it with the [corrected one](#the-checkers).
- **[b]** A strobe period of 400 ns needs a clock of 45 MHz or more. The assembler refuses it at 25 MHz and 33,333 kHz,
  in six rows that are in no fraction.
- **[c]** The case without a target has none later either, and so no exchange after it.
- **[d]** With the same frames. In six of 60 runs to the end one of them starts [4 µs
  later](#nfca-nfc-reader-transmitter).

What the columns mean is in the [rules](README.md#what-is-scored). Some notes on how we filled them:

- **Certificate.** The lead is the smallest over the builds, in ticks. `escert` marked no launch as MAY DROP.
- **Exchanges** has the brief's exchanges and 20 random sessions. Each session ran at the first build and at one more,
  for `ds1302` at three more.
- **RTL** has the cases of one build, with the random sessions, and the first case at the other builds. Simulator and
  Verilog committed the same instructions in each. A host that stops reading for a while ran in the simulator alone.
- **Next exchange.** A good exchange follows each misbehaviour inside the same case, and is judged with it.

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

Each has a page on how it was written: [`development/`](development).

### `adb`: Apple Desktop Bus device

It answers talks of registers 0 and 3 and takes what the host writes to 2 and 3. It asks for service, sees collisions,
moves to another address and resets. The address bits in register 3 come from the tick counter, so that two devices with
one address collide, as the bus wants it.

### `ds1302`: clock and RAM chip

It keeps 9 clock registers and 31 bytes of RAM, with bursts and write protection, on a bus of up to 500 kHz. Its host
sets the time. The slowest bit came 25 ticks after the clock fell, and the brief allows 32 at 40 MHz.

### `c2`: Silicon Labs C2 master

It sends resets and the four kinds of frame, with a limit on the zeros in WAIT.

- The second hand-in keeps the strobe period in one more place: before the STOP of a WAIT that never ends. At a period
  of 8 µs the first had sent that STOP early, in the two rows that the table shows.
- At 400 ns and 50 MHz a strobe in WAIT can come 7 ticks later, while the program decides what follows. C2 has no
  longest high time, so in WAIT the checker counts such strobes, 1,690 in 17 cases, and does not hold them to the
  [conventions'](briefs/README.md) one tick.
- The checker had run once on the program before its hand-in was committed. Neither changed before the first score
  ([how it happened](CHANGES.md)).

### `unio`: UNI/O master

It sends commands to serial EEPROMs on one wire, holds the line while its host is late, and ends a command that gets no
SAK. What it has to tell its host goes out in a hold or after the command, so a command of more than 200 bytes gets one
hold for it.

### `zxtape`: ZX Spectrum tape

It plays blocks with the pilot, the sync pulses and the parity byte, and cuts a block off when its host is late. On the
FPGA it played a whole header block at the speed of a tape. The simulator ran whole pilots at 50 times that speed.

### `nfca`: NFC reader, transmitter

It sends short and standard frames at 106 kbit/s with parity and CRC, and keeps the two spacings between frames. An
understudy takes a word from the mailbox one tick later than the lead copy. A host that looks every 124 ticks can then
see the room one look later, and the next frame starts 4 µs later with the same bits
([note](results/nfca-takeover-note.txt), [script](development/nfca_takeover.py)).

## The checkers

Before there was a program, each checker accepted correct exchanges made without the chip and rejected each violation
its brief lists. After the hand-in we broke each program on purpose in 10 to 13 places, and the checkers reject every
one ([`development/`](development), `*_broken.py`).

Three checkers were corrected on the way. The old version is kept beside the new one, and the same program was scored
with both ([why](CHANGES.md)).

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

The round also gave two notes on the tools, whose [files](MANIFEST.json) did not change. `escert` found real
timing faults in early versions of `adb` and `zxtape`, before they had run. And the scoring script called a chip that
stops with a fault a bench error, which no row met. It has been corrected since, with the same scores.

## Run it again

```sh
python heldout/round3/checkers/score.py adb                            # a score; add --out FILE to keep it
ROUND3_HANDIN=c2-2 python heldout/round3/checkers/score.py c2          # with the random sessions of the second hand-in
cd heldout/judges && PYTHONPATH=../round3/checkers python controls.py adb     # a checker's own controls
COSIM_CASES=round3 python scripts/takeovers.py adb                     # a stop at each tick of the shortest case
python heldout/round3/checkers/phases.py adb service_requests resets_by       # stops around the changes of longer cases
python fpga/tangprimer25k/round3bench.py judge fpga/results/2027-01-01-round3      # the recordings of the FPGA again
```

On Windows `PYTHONPATH` needs the full path of `heldout/round3/checkers`. The results are in [`results/`](results), the
hand-ins in [`handins/`](handins).
