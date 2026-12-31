# Held-out round 3: six new tasks drawn from twelve

Rounds [one](../README.md) and [two](../round2/README.md) wrote the 24 protocols of a list made before any of them was
started. This round asks two more questions about the same chip. Can it take on tasks chosen after its hardware was
finished? And can such a program lose its driving copy in the middle of an exchange without the other end noticing?

We wrote twelve task briefs, four in each of three groups. A public random number, produced after the briefs were
fixed, picks two from each group. All six are attempted, and each keeps its row in the results whatever happens to it.

| Group | The chip | Tasks |
| --- | --- | --- |
| `responder` | answers another party and keeps state between exchanges | [`sht1x`](briefs/sht1x.md), [`opentherm`](briefs/opentherm.md), [`adb`](briefs/adb.md), [`ds1302`](briefs/ds1302.md) |
| `turnaround` | shares a line whose direction changes within an exchange | [`unio`](briefs/unio.md), [`sbw`](briefs/sbw.md), [`c2`](briefs/c2.md), [`iec`](briefs/iec.md) |
| `stream` | sends or reads a stream whose edge times depend on the data | [`zxtape`](briefs/zxtape.md), [`ltc`](briefs/ltc.md), [`mfm`](briefs/mfm.md), [`nfca`](briefs/nfca.md) |

## What stays the same

[`MANIFEST.json`](MANIFEST.json) has the commit and the SHA-256 of every file below. None of them changes during the
round.

- The chip's Verilog, which is version 4.0's, and the FPGA image built from it.
- The instruction set, the assembler, the simulator and the certificate checker `escert`.
- The board and host classes of `sw/escmodels/` (`board.py`, `host.py`).

If the round finds a fault in one of these tools, the first results stand. The corrected tool is a second, separate
result.

## How the twelve were chosen

Each task meets all six rules. [`EXCLUDED.md`](EXCLUDED.md) lists what was considered and left out, with the rule.

1. No program for the protocol has been in `firmware/` on any branch, and it is on no earlier list of ours. A variant
   of one we have (another remote control, another time-code station) is out too.
2. It has a public description with numbers in it: a standard, a datasheet or a published reference.
3. It fits 13 pins at logic level. Transceivers, the magnetic head, the radio field and the opto-coupler are outside.
4. It can run with bits of 1 µs or longer. The chip's clock is at most 50 MHz.
5. No answer is due sooner than 0.56 µs after an edge from outside. That is the 28 ticks the
   [firmware guide](../../docs/14-FIRMWARE-GUIDE.md) gives for a reaction, at 50 MHz.
6. A program at the other end, or a decoder, can tell from the pins alone whether the exchange was right.

Whether a task could run with an understudy was not looked at.

## The draw

[`pool.json`](pool.json) names the random number in advance: a round of the
[drand](https://docs.drand.love/) network's default chain, which publishes a signed number every 30 seconds. The file
also has the SHA-256 of this page and of each brief. [`draw.py`](draw.py) hashes the pool, the number, the group and
the brief for each task and takes the two smallest hashes of each group. If the number is late we wait for it. We do
not pick another round.

```sh
python heldout/round3/draw.py heldout/round3/pool.json heldout/round3/pulse.json \
    8990e7a9aaed2ffed73dbd7092123d6f289930540d7651336225dc172e51b2ce
```

## One task at a time

1. **The checker first.** It is written from the brief: a model of the other end, the rules it applies to the pins,
   and the cases. It must pass its own controls before there is a program to check:
   - a correct exchange made without the chip, and one at each limit the brief allows, are accepted;
   - each violation the brief lists is planted, seen at the pins, and rejected by the rule it breaks;
   - a recording cut short, and one in which nothing happens, come out as *incomplete*, never as passed.
2. **Its hashes** go into `checkers/NAME.json`, with the hash of each case.
3. **The program** is written from the brief. Tests used while writing it are kept apart in `development/NAME.md`.
4. **The hand-in**, `handins/NAME.json`, has the program's hash and the builds it is offered at. It is fixed before the
   checker first sees the program. The random cases take their seed from the drawn number and the hash of the hand-in,
   `sha256("escapement-eval-v1\n" + randomness + "\n" + name + "\n" + sha256(hand-in))`, so nobody knows them earlier.
5. **The first score** stands. A corrected program is a new hand-in with its own row. If the checker turns out to be
   wrong, the same program is scored with the old and the new checker, and both are shown.

## What is scored

| Column | It passes when |
| --- | --- |
| Assembles | every build assembles |
| Certificate | `escert` says CHECKED for every build. Its MAY DROP and other warnings are listed |
| Exchanges | the brief's exchanges and 20 random ones are right at the pins and at the host |
| Limits | the other end works at each limit of the brief |
| Bad peer | the program does what the brief says when the other end misbehaves or stays silent |
| Next exchange | a normal exchange right after each of those is right |
| RTL | the chip's Verilog, run beside the simulator, commits the same instructions in every case |
| Can be protected | the program fits a page and a context, so that it can run with an understudy |
| Protected | with the driving copy stopped, the other end gets the same answers as without the stop |

*Protected* compares three runs with the same other end and the same inputs: the pair undisturbed, the pair with its
driving copy stopped, and a single copy stopped at the same moment, which shows what the stop does without an
understudy. The stop is tried at every tick of a short exchange, and in each phase of a longer one, and the number of
moments tried is given. The exchange that follows has to be right too.

The columns are never added up into one number. Results from the simulator, the Verilog, the FPGA and a real peer stay
separate.

## What this cannot show

The briefs, the checkers and the programs are drafted by one session of an AI assistant, under the authors'
supervision and review ([how AI was used](../../docs/29-AI-USE.md)). Whoever wrote a program had also written its
checker, so a misreading of a specification can be in both. The random number keeps us from choosing the six, but the
twelve are our own choice.
