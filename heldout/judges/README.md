# Second judges for held-out round 2

In [round 2](../round2/README.md) one AI session drafted both the sixteen programs and the tests that passed them. A
review the next day [found faults in thirteen](../round2/RESULTS.md#after-the-round) that those tests had missed, and
two programs kept a FAIL mark because their tests let through a control the rules said they must catch.

Here each of the sixteen has a second judge, written on 31 December 2026: its own far end, its own rules taken from the
published specification, and nothing from the round's models. Each judged two versions of its program with the same
assembler, simulator and cases: the one handed in on 22 December and the one in the library now.

- **The handed-in programs:** the judges fail all 13 that had faults, and no others.
- **The programs now:** all 16 pass every case.
- **The FAIL marks:** the two were the old tests'. The disturbance they were meant to catch was legal on the bus.

This is regression testing. The faults were known when the judges were written, and 30 of the 117 cases were shaped by
one of them (`defect` in the [results](results)). It says the faults would be found again, and that the corrected
programs meet a second reading of the specifications. It does not say how many unknown faults such a judge finds.

## Results

Rows are cases, with the first case repeated at the program's other clocks and pins, and once more with the unused
memory filled the other way. *First score* is what the first
version of the judge made of the known fault, before anything in the judge was changed.

| Program | Handed in: rows failed | Now | The known fault | First score |
| --- | ---: | ---: | --- | --- |
| `dmx512_rx` | 4 of 15 | 15 pass | reads on in the middle of a packet after a late host; loses the packet after a full one | caught |
| `hd44780` | 2 of 9 | 9 pass | waits for ever for a display that is not there | caught |
| `hdlc` | 2 of 13 | 13 pass | sends the rest of a cut-off frame as a new one; takes a frame one bit too long | caught |
| `i2s_tx` | 0 of 8 | 8 pass | none | |
| `iolink_device` | 3 of 13 | 13 pass | stays in OPERATE when the master starts again; a deadline across the counter's wrap; a word never set | two of three |
| `iso7816_reader` | 1 of 11 | 11 pass | stops sending after a pause of 2³¹ ticks | unclear |
| `joybus_console` | 2 of 13 | 13 pass | misreads runs of 0 at 20 MHz | caught |
| `knx_tx` | 1 of 9 | 9 pass | tries for ever on a dead bus | caught |
| `mdio_manager` | 0 of 7 | 7 pass | none | |
| `midi_rx` | 3 of 12 | 12 pass | too slow at 8 MHz for a sender 1% fast; a framing error keeps the message | caught |
| `profibus_master` | 1 of 10 | 9 pass, 1 refused | 16 transmissions do not fit the 4 bits that count them | missed |
| `rcmm_tx` | 1 of 7 | 7 pass | stops sending after a pause of 2³¹ ticks | caught |
| `sdi12_sensor` | 3 of 9 | 9 pass | holds the line for a host that has stopped; sends an old answer; answers `?M!` | caught |
| `smbus_host` | 2 of 17 | 17 pass | keeps bits of a byte cut short; leaves SDA held when its host is late | caught |
| `ssi_master` | 7 of 9 | 9 pass | answers from a memory word never set | caught |
| `tm1637` | 0 of 9 | 9 pass | none | |

- **Missed at first.** The PROFIBUS judge compared whole words and took a count that had spilled out of its field. The
  IO-Link judge gave the process data before the cycle that should have had none, and filled the memory with a pattern
  whose lowest bit read as "not valid". The ISO 7816 judge saw that nothing was sent and called the run incomplete.
- **Refused.** Built for 15 retries, `profibus_master` no longer assembles, which is its correction.

## The two FAIL marks

[Round 2's harness](../round2/RESULTS.md#the-controls-missed) inverted a pulse on the busiest line, and showed the
device the chip at half and twice its speed. Four cases caught neither.

- **`smbus_host`, three cases.** The pulse kept SCL low for longer when it was low already. That is a target stretching
  the clock, which SMBus allows. The judge plays the same three disturbances: the host waits, takes the bit and
  finishes. A clock that is pulled low *after* it has risen is another matter, and the judge rejects it.
- **`iso7816_reader`, one case.** The card's clock went from 2.5 MHz to 1.25 and 5 MHz, both inside the 1 to 5 MHz of
  TS 102 221. The judge accepts both, and rejects 0.8 and 6.25 MHz.

The marks in round 2's results stay as they are.

## How the judges are tested

Without the chip. A device written in Python from the specification takes the program's place:

- it must pass every case but PROFIBUS's count of retries, which is about how the program is built, and at the two legal
  clock rates above;
- 123 times it carries one planted mistake, and the judge must fail it by the rule that the mistake breaks;
- a run cut short, and one in which nothing happens, must come out as *incomplete*.

All 273 of these controls come out right. On the chip's Verilog, in lockstep with the simulator, all 140 cases that
the co-simulation can play commit the same instructions, and the judges pass the Verilog's own pins and words. Tape
words that a program does not load hold junk, as the memory powers up undefined.

## What was changed after a first score

A judge's files were hashed before it first saw either version. These rules were wrong and were changed afterwards. No
change hid a known fault.

| Judge | What it had asked for |
| --- | --- |
| `midi_rx` | a receiver that finds its place again without a pause after a broken byte |
| `dmx512_rx` | slots that the last packet did not carry |
| `hdlc` | exact octets of a frame already reported as broken; the clock timed from before its first edge |
| `ssi_master` | a frame less than 1 µs old |
| `joybus_console` | bits within 0.05 µs summed over a command, a limit of our own |
| `knx_tx` | one bit grid for a whole telegram, where each character has its own start bit |
| `iolink_device` | an answer to the first message after a stray one that looks like a wake-up |
| `sdi12_sensor` | silence from a sensor that was still awake |

`iso7816_reader`, `profibus_master` and `iolink_device` were made stricter, as told above. The rest were time budgets
and faults of the bench.

## What the judges found in today's programs

Nothing that breaks a specification. Four limits were not written down:

- `midi_rx` can lose the message that follows a byte with a broken stop bit, if there is no pause between them.
- `dmx512_rx` stores four slots a word, so up to three slots after the end of a short packet read 0.
- `hd44780` gives up on a busy display after `BUSY_MS` at the least: 27 ms at 25 MHz and 35 ms at 4 MHz for its 20.
- `iolink_device` looks for new process data once a message, so data can go out one cycle later.

## Limits

- One AI session drafted all sixteen judges, under the authors' supervision and review, knowing the faults.
- Three specifications were not at hand and are read through others: clause 22 of IEEE 802.3 through a PHY's datasheet,
  RC-MM through the Linux kernel's decoder, and PROFIBUS through the open-source master profirust. KNX's telegram rules
  are quoted from round 2's notes. Each judge's file names its sources and marks the rules that are ours.
- In three cases the simulator moves the chip's tick counter on by hand, instead of waiting a minute and a half.

## Run them

```sh
python heldout/judges/controls.py                              # the judges' own controls, a few seconds
python heldout/judges/score.py midi_rx                         # the program in firmware/
python heldout/judges/score.py midi_rx --rev 6406211           # the program as it was handed in
COSIM_CASES=judges make cosim-parallel SIM=verilator JOBS=4    # the same cases on the chip's Verilog, in lockstep
```
