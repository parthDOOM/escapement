# The tape and the execution digest

The **tape** is a memory of 256 words that the programs, the line unit, the capture unit and the host all use. The
**execution digest** is a 32-bit signature of a run: its commits, the values written to general registers, and its
outputs. The rules of both are in [11-SEMANTICS](11-SEMANTICS.md) (§6.5, §6.6, §7.6 and §10). This page explains the
choices behind them.

[One memory for four jobs](#one-memory-for-four-jobs) ·
[Sharing without delay](#why-sharing-costs-no-determinism) ·
[Regions](#regions) ·
[The record](#the-record) ·
[The digest](#the-execution-digest) ·
[Cost](#cost) ·
[Evidence](#evidence) ·
[Limits](#limits)

## One memory for four jobs

A chip that drives, samples and checks pins still needs somewhere to keep things. An emulated EEPROM needs its 256
bytes, a logic analyser needs a buffer of timestamped edges, a packet has to wait somewhere until its CRC is known,
and playing a recording back needs the recording. Only one of these is usually wanted at a time, and they all fit
words of 32 bits, so they share one single-port SRAM macro of 49,488 µm², 4% of the block. In flip-flops the same
8,192 bits would take more storage cells than the whole chip has (5,460).

| User | Access | When |
| --- | --- | --- |
| A program | `LDT` and `STT`, at a register plus a constant | In its own commit cycle |
| Line unit | Packet data, configuration, CRC input | In its owner's commit cycles |
| Capture unit | One record for each change of a watched pin, for the moment of arming and for each 2²⁴ ticks | In any cycle the first two leave free |
| Host | `READ_TAPE`, during a run too; `WRITE_TAPE` only while stopped | A read in any cycle the others leave free. A write goes before records that capture has still to store |

- **A device's memory.** [`i2c_eeprom.asm`](../firmware/i2c_eeprom.asm) is a 24C02 whose 256 bytes are the tape, one
  to a word, and [`spi_target.asm`](../firmware/spi_target.asm) serves the same words as a 256-byte SPI part of the
  25xx kind.
- **A packet buffer.** The line unit receives up to 1,024 bytes into the tape, and sends up to 8,191 bits from it.
- **A logic analyser.** [`logic_analyzer.asm`](../firmware/logic_analyzer.asm) arms the capture unit and halts, four
  instructions in all. [Capture and replay](17-INSTRUMENT.md) covers its use.
- **A replay source.** A capture record holds a tick and the levels at it, which is what a DRIVE event needs too. So
  `esctape.build_replay()` turns a capture into an image of [`replay.asm`](../firmware/replay.asm) that drives the
  same edges at the same spacing, to the tick.

A program can read capture records too. Two of them give the interval between two input edges to the tick, where a
wait would leave up to three ticks of doubt at each.

## Why sharing costs no determinism

A shared memory usually means that one user can delay another, and then no program's timing can be known by itself.
Here the port has a fixed order, and only one of its users can ever make an instruction wait.

- **Programs never meet.** A program uses the port only in its own commit cycle, and one context commits in a tick. A
  store writes at the commit edge. A load reads there and writes its register one edge later, which no program can
  observe, because that context's next commit is four ticks away, in pair mode too.
- **The line unit meets only its owner.** It uses its owner's commit cycles, so the owner's own loads and stores can
  wait for it and nobody else's can. The owner's [certificate](33-CERTIFICATES.md) counts that wait.
- **Capture takes what is left.** Two staged records wait for a free cycle. If a third change comes before one is
  free, capture stops, notes the tick, and still writes the two it has. The recording is then complete up to a known
  tick, which is the same choice the chip makes for an edge that would be late: refuse it and say so.
- **The host comes last.** Each word it reads during a run is fetched in a free cycle. If one could not be fetched in
  time, host error tells the host not to trust the word it was sent.

Whether a capture overflows depends on the programs and the inputs, and for a streamed one on when the host
acknowledges, so the simulator predicts it. The lockstep runs provoke it both ways, with bursts of loads and stores
and with a slow host, and compare the overflow flag, its tick and all 256 words.

**An understudy pair** runs two copies of a program, and only the stores of the one that drives the pins are written.
In step, the two make the same stores a tick apart, so none is lost when the lead copy ends. One is if the understudy
drives and ends on the tick of its own ([why](32-UNDERSTUDY.md#a-store-at-the-takeover)). Two different
builds store at different ticks, which is why a swap waits for a quiet moment ([the understudy](32-UNDERSTUDY.md)).

### Regions

`CAPT` gives the capture a region of the tape, up to all of it, and one of three ways to use it.

- **Once through.** Capture ends when the region is full. All the records are kept, from the moment of arming.
- **Ring.** The newest record overwrites the oldest, for the history before a trigger.
- **Stream.** The region is a ring shared with the host, which reads records during the run and acknowledges them
  ([12-HOST-PROTOCOL](12-HOST-PROTOCOL.md#reading-the-tape-during-a-run)). An unread record is never overwritten, so a
  host that falls too far behind ends the capture instead of losing part of it. The length is then set by the SPI link
  and not by the tape.

### The record

A record is one word, `{levels[7:0], tick[23:0]}`.

- **All eight levels, whichever pin changed.** A record can then be read, or replayed, without the ones before it. A
  mask chooses which pins cause a record. On bank B, with five pins, the upper three levels are 0.
- **24 bits of the tick, and a marker.** A full 32-bit tick would have needed a second word and halved the capture.
  The short one wraps every 2²⁴ ticks (0.34 s at 50 MHz, 0.67 s at 25 MHz), and a record is written at each wrap, so
  the absolute tick can be rebuilt from the words alone, as long as a ring has not overwritten a marker.
- **A first record when capture is armed**, so that the levels at the start are known.

`logic_analyzer` watches a line that falls at tick 100 and rises 217 ticks later, one bit of 115,200 baud at 25 MHz:

| Word on the tape | Levels | Tick | |
| --- | --- | ---: | --- |
| `ff00000c` | all high | 12 | the capture is armed |
| `fe000066` | pin 0 low | 102 | the fall, two ticks late in the synchroniser |
| `ff00013f` | all high | 319 | the rise, late by the same two, so the interval is exactly 217 |

## The execution digest

The simulator and the chip are both exact to the tick, so a run on the bench can be compared with its prediction.
Reading out every commit and pin change would take far more than an SPI link has. The digest folds them into one word
as they happen, and the host reads that word after the run (`READ_DBG` select 16).

At every edge where something happens the chip folds in the pin levels and output enables, the committing context, its
address and outcome, and any value written to a general register ([the exact
fold](11-SEMANTICS.md#101-execution-digest)). "Something" is a commit, the arrival of a loaded word or a change of an
output. At other edges the digest stays as it is. So it is final once every context has stopped and the queues are
empty, and the moment at which the host's STOP arrives cannot change it.

The register is shifted with the CRC-32 polynomial at each fold. That step can be undone, so a difference, once in the
digest, does not fade: a run that differs from its prediction in one folded word always ends with another digest.
`uart_tx`, for example, ends its run with `63114ed9`, in the simulator and [on the FPGA](16-BRING-UP.md) alike. With
one of its delays a tick longer, 218 instead of 217, the simulator ends with `69d7b28e`.

Several differences can cancel, for unrelated ones with odds of about one in 2³². The lockstep tests therefore compare
the records themselves, and the digest is for the bench and the finished chip, where the records cannot be seen.

Three things are not in it.

- **The tape's contents.** The host reads those directly.
- **The inputs**, except through what the programs read. To check a program whose behaviour depends on its inputs,
  capture them in the run itself, give the recording to the simulator as the input of the same image, capture
  included, and compare the two digests. The recording has no half-tick samples, so it cannot stand in for the input
  of a 10BASE-T receiver.
- **Host commands.** A live reload or a swap falls on a tick the host cannot choose exactly, so after one the
  prediction has to be made for the tick at which it happened.

## Cost

Counted in the source, in flip-flops:

| Part | Flip-flops | Mostly |
| --- | ---: | --- |
| Capture unit | 158 | two staged records (64) and the overflow tick (32) |
| Digest | 53 | the signature (32) and the outputs of the cycle before (21) |
| Host's tape reads and acknowledgements | 44 | the word being sent (32) |
| Write-back of a loaded word | 42 | the word, held for the register's latches (32) |

These are all flip-flops, none of them latches. The read address is not counted, since the host interface needs it
anyway. The 297 bits would themselves hold nine records.

## Evidence

- [Lockstep](04-VERIFICATION.md#two-implementations-of-one-specification) compares the digest, the capture state and
  all 256 words at the end of every run, and reads the tape through the host port while programs run.
- [Proofs](04-VERIFICATION.md#capture-unit-tape-and-digest) against models written from the specification: what each
  record holds and when it is written (C1 to C5, C7 to C13), that every read returns the last word written and no
  write is lost (Y1 to Y8), which copy of a pair writes (Y10), and the digest (DG1 to DG3). The memory macro's
  wrapper has a bounded check (Y9).
- [`test_v11.py`](../sw/tests/test_v11.py) and [`test_v13.py`](../sw/tests/test_v13.py) check the simulator against
  values worked out by hand, and compute the digest again from the observation records alone.
- [`test_tape_replay.py`](../sw/tests/test_tape_replay.py) captures a UART, replays it, both on the simulator, and
  finds the same spacing at every edge. A trace too dense for the replay program is refused at admission and never
  driven late.

## Limits

- **Capture** sees the synchronised inputs. Every record is two ticks late, by the same amount, and a pulse shorter
  than a tick can be missed. The half-tick samples are not recorded.
- **One capture at a time**, of one pin bank. It is not covered by the [non-interference
  proof](04-VERIFICATION.md#live-reload-and-non-interference), because every context can keep its port busy, and a
  program that uses it cannot have an understudy.
- **Replay** covers one span of 2²⁴ ticks and spends ten instructions, 40 ticks, on each record. The four-entry queue
  absorbs short bursts. A record has no output enable, so the replay drives its pins throughout, or as open-drain
  pins, where a 1 lets go.
- **The tape is undefined at power-up**, and neither a reset nor a START clears it.
