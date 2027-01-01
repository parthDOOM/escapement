# Held-out protocols

Escapement is meant to take protocols that nobody had in mind when it was designed. To test that, we fixed a list of
24 on 4 November 2026 and committed it the next day, before writing any of them. Each has a public specification or a
published interface reference, and none was in [`firmware/`](../firmware). For three the library had the other end of
the wire: the PS/2 device, the DMX512 transmitter and the MIDI transmitter. The list is [`pool.txt`](pool.txt).

All 24 are written now, in two rounds, and the sixteen of the second have [second judges](judges/README.md). A [third
round](#round-3) drew six more from a pool published after the hardware was final. No round changed the chip, and no
protocol was dropped.

## Rounds 1 and 2

| | First round | Second round |
| --- | --- | --- |
| Protocols | Eight, drawn at random and sealed | The other sixteen, so there was nothing to choose |
| Written | 24 November, on version 3.1 | 22 December, on version 3.4.1 |
| Who wrote the test | The program and the bus model that judges it came from separate sessions of an AI assistant, under the authors' supervision and review. The model's session got the specification and the interface, and was told to use nothing else | Planned as two sessions that could not see each other's files, and [not done that way](round2/RESULTS.md): one session drafted both, under the same supervision and review |
| Led by | Samhita Patil, who verified the round's work | Dhruv Shah and Gahan Makwana |
| Result | All eight run, each with stated limits | All sixteen run. `iso7816_reader` and `smbus_host` keep the round's FAIL, because four of their cases let through a control that the rules say they must catch |
| Found later | An audit against the specifications found faults in four programs, which the models had missed because they shared them | A review the next day found faults in thirteen programs, which their cases had missed |
| On the FPGA | Seven recorded on the pins, in November and on three later versions, [the last being version 4](../fpga/results/2026-12-28-bench/RUNLOG.md). The 1553B terminal is silent without a bus controller and is judged by its digest | In the library run on version 4, where each matches the simulator |
| Pages | [Results](RESULTS.md), [briefs](BRIEFS.md) | [Rules fixed beforehand](round2/README.md), [results](round2/RESULTS.md), [briefs](round2/BRIEFS.md), [interface sheets](round2/sheets) |

parthDOOM reviewed the work of all three rounds ([how AI was used](../docs/29-AI-USE.md)). Every fault in the table is
fixed, and the 24 programs are now in the [library](../docs/31-PROTOCOLS.md) with the rest. The results pages keep what
each round found at the time.

The list is ours, so it shows what we thought of as a fair range of protocols and nothing wider. The first round's
separation was an instruction to the sessions, not a barrier, and one kind of assistant drafted both sides. Where they
exist, decoders by other people read the pins as well.

## Round 3

On 31 December 2026 we published [twelve tasks](round3/README.md), four in each of three groups: devices that answer,
buses on which the direction of a line changes, and streams whose edges depend on the data. Each has a brief with its
numbers, its bad peers and the violations that a checker must reject. A public random number of the next day, named in
advance, picked two from each group: Apple Desktop Bus, the DS1302 clock chip, Silicon Labs' C2, UNI/O, the ZX
Spectrum's tape and an NFC reader's transmitter.

Dhruv Shah and Gahan Makwana led the round. An AI assistant that had not worked on the project before drafted the
checkers and the programs, under the authors' supervision and review. All six run, in the simulator, on the chip's
Verilog and on the FPGA with the other end played live, and each goes on through a stop of its driving copy in the
middle of an exchange.

[Results](round3/RESULTS.md) · [Rules](round3/README.md) · [Briefs](round3/briefs) · [Changes to the
plan](round3/CHANGES.md) · [Record of the FPGA](../fpga/results/2027-01-01-round3/RUNLOG.md)

[`draw.py`](round3/draw.py) repeats the draw, and [`check_round3.py`](check_round3.py) compares the rules, the briefs
and the pool with the commit that published them.

## The draw of round 1

[`draw.json`](draw.json) records the draw with its date, its 128-bit seed and both hashes. [`sealed.txt`](sealed.txt)
holds the eight lines and a random salt, and [`SEAL.sha256`](SEAL.sha256) its hash, which was
[committed](https://github.com/parthDOOM/escapement/commit/6269713cbf55f17db6fc3dfe6b5ef78874367cb0) before the first
of the eight was written. The seal was opened on 24 November. From this folder:

```sh
sha256sum -c SEAL.sha256
python3 -c "import random; print(random.Random('e3839cc985016dea828246d4a44981f5').sample(range(1, 25), 8))"
```

The second line prints `[19, 9, 14, 24, 1, 21, 16, 6]`, the numbers in the pool of the eight in `sealed.txt`. This
shows that the seed gives this draw. It cannot show that no other seed was tried, and the second round makes that
question moot by taking every protocol that was left.

| File | SHA-256 |
| --- | --- |
| `pool.txt` | `624a3f4ca04f7f05ed692a565981550b5aa3613630c65bc76c5474feb11d513d` |
| `sealed.txt` | `c8599fffda4d8a9ea7393c1617fb6320c0168cc1614577d74fc177895cd9b6ab` |
| `draw.json` | `bcc601f0c2f239e6e683bc8eac5500688d6c9bf915a521dd080d1000e95119e6` |
