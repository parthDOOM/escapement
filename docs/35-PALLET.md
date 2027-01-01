# Pallet: a control link of our own

A controller sends a command to a motor over one wire every 15 µs and gets the speed back in the same beat, at 12.5
Mbit/s, the highest rate at which the [line unit](19-LINE-UNIT.md) sends. Each command starts on its own tick for any
input, which [`escert`](33-CERTIFICATES.md) certifies, and shows on the motor's pins within one 20 ns tick of the same
place in every beat. When a program at either end is stopped, its [understudy](32-UNDERSTUDY.md) goes on. In 1,500
such stops on the RTL of two complete chips the motor's path was the one worked out for an undisturbed run, to the last
bit. On the FPGA the controller held a motor simulated on another board through 252,150 stops in 104 million beats,
125,716 of them of a copy that drove, each drive the one worked out; [one earlier run](#on-the-bench) failed with
damaged frames.

[The rules](../firmware/pallet/pallet.md) are a page of their own, enough to write either end from.
[Programs](#the-programs) · [A beat](#a-beat) · [Checks](#how-it-is-checked) · [On the bench](#on-the-bench) · [What the
work found](#what-the-work-found) · [Limits](#limits) · [Earlier work](#earlier-work)

## The programs

```mermaid
flowchart LR
    subgraph C[Controller's chip]
        L["law.asm<br/>speed regulator, 61 instructions<br/>+ understudy"] <-->|tape| A["controller.asm<br/>89 instructions<br/>+ understudy"]
    end
    subgraph F[Far chip]
        N["node.asm<br/>53 instructions<br/>+ understudy"] <-->|tape| M["motor.asm<br/>stands in for a motor"]
    end
    A <-->|one wire| N
```

They are in [`firmware/pallet/`](../firmware/pallet) and count neither among the library's 107 programs nor among its
61 protocols.

The ends of the link carry 32 bits each way and know nothing of the regulator. The regulator is a PI controller in
32-bit integers. It has its own context and its own understudy, so all four contexts of the controller's chip are busy.
A real motor would take the place of the far chip's fourth program, driven by the six pins that carry the drive's
highest bits or by another program.

## A beat

750 ticks at 50 MHz:

| Tick | Controller | Far end |
| ---: | --- | --- |
| 0 | the command starts: 64 bits of 4 ticks | |
| 256 | turns the wire round and listens | |
| about 345 | | the command's levels are on seven pins |
| about 365 | | the answer starts |
| 636 | looks at the answer | |
| 760 | the regulator starts on the drive for the beat after next | |

The controller never waits for the wire. It listens, looks at the answer at a fixed tick and turns the receiver off,
whatever it is doing. Each beat begins 750 ticks after the last one, so noise, a babbling far end or no far end at all
cannot move it. That also is what makes the beat provable: `escert` allows a packet or a reception any length the
hardware could give it, so a program that waited for the end of one would have no bound.

The far end sets its time from the last bit of each command and needs no clock of its own to agree with the
controller's. 60 µs after the last good command it lets go of its pins.

The regulator stops adding to its integral while the drive is at a limit. Without that, a motor that cannot reach its
speed, or a cut wire, would make the 32-bit sum wrap around within seconds.

**A copy that comes back** has to find the beat of the one that is running. The controller leaves the tick of each beat
on the tape. A copy that starts reads it, works out the distance to a beat still to come and adds it to its timer bit by
bit, as a sum of constants that `escert` can bound. It is back within two beats. The regulator keeps its integral on the
tape for the same reason.

## How it is checked

[`test/pallet`](../test/pallet) joins two complete chips on the RTL with one wire, each chip with its own clock. A
receiver written from the rules reads both sides of the wire tick by tick. Every drive and every speed is compared with
the regulator and the motor worked out in Python, so a beat that is lost, repeated or late shows in all that follow.
Each run draws the two clocks up to 200 ppm off, the offset between them, and up to 100 ns of wire.

| `python test/pallet/run.py` | Beats | Result |
| --- | ---: | --- |
| Undisturbed, 40 runs. A load comes on halfway, in every other run one under which the motor cannot reach its speed | 23,960 | every drive and speed as worked out |
| One of the six copies stopped at a random tick, 1,500 runs | 118,500 | the same, in every run |
| Copies stopped and started again one after another, 13,607 stops in 150 runs | 89,929 | the same, in every run |
| 40 µs of random levels on the wire, 100 runs | 11,900 | three beats without an answer in each run; no beat off its tick |
| To compare, the stops of the second row without understudies, 200 runs | | the link or the regulator ended in all 200 |

No command started off its tick. The levels came 1.78 to 1.80 µs and the answer 2.18 to 2.20 µs after the end of the
command, each within 20 ns in any one run. The bench fails a run that leaves the times of the rules. We tried it on
twelve programs broken on purpose, such as a beat of 751 ticks, the bits inverted at both ends or a copy that comes back
a tick off. It failed ten of them; the other two made a store once instead of twice, which takes more runs to show
([below](#what-the-work-found)).

[`test_pallet.py`](../sw/tests/test_pallet.py) holds each end alone to the page of rules on the simulator, with frames
made by a third implementation of the page.

## On the bench

The chip on the FPGA is the controller. The far end is a second Pico with its own crystal and another implementation of
the rules, in PIO programs and MicroPython. It simulates the motor, works out from its speeds what the regulator has to
send, and compares every drive and beat number. Its LED is as bright as the motor is fast. The [bench
page](../fpga/tangprimer25k/README.md#pallet) has the wires and commands, and [the
record](../fpga/results/2026-12-31-pallet/RUNLOG.md) the logs.

<img src="img/pallet-bench.jpg" width="440" alt="The Pallet bench">

| 31 December 2026 | Beats | Result |
| --- | ---: | --- |
| Undisturbed | 4,000,000 | every drive and number as worked out |
| The four copies stopped and started again at random moments, 252,150 stops in 13 runs, 125,716 of them of a copy that drove | 104,000,000 | the same, and no frame damaged or lost |
| The first such run, 19,383 stops | 8,000,000 | right for 7,588,867 beats, then 17 damaged frames |
| To compare, without second copies, 40 stops | | the control ended in all 40. The far end heard nothing more, or the last command again and again |

In every run that passed, each beat came 14,995 to 15,005 ns after the one before, measured in steps of 10 ns.

In the damaged frames of the first run the word and the CRC were whole, and only the start was wrong. In simulation the
far end reads such frames when the wire goes low for a moment before the command, even for 6 ns, while only the resistor
holds it. We take a loose contact for the cause but have not shown it.

## What the work found

- **A mistake in `escert`.** It certified the first version of the far end, and the simulator stopped it with a fault.
  A `SEND` that comes while the line unit changes from receiving to sending is refused, because the old configuration
  counts until the new one is complete. `escert` took the `SEND` to wait. The RTL, the simulator and the specification
  agree. It is [number 28](33-CERTIFICATES.md#mistakes-found-in-escert-all-fixed) of the list, and no library program
  was affected.
- **A far end that would not let go.** Each damaged frame put off the 60 µs, so a noisy wire could have held the motor's
  pins for good. A test written from the rules found it.
- **Two ways to go wrong with an understudy**, in our programs and not in the chip.
  - A store to the tape has to be made twice if a stop must not lose it, as [the page on
    understudies](32-UNDERSTUDY.md#how-two-contexts-stay-in-step) says. With every store made once, 38 of 700 runs of
    some 90 stops each left the path; made twice, none did.
  - Two copies that wait for a word on the tape are in step only after a `WAITT` that both reach in time. The first
    version of the regulator reached it late in some beats, and a stop there counted a step twice or not at all. The
    second passed all 13,607 stops and still came six ticks late now and then, which only a measurement showed. A test
    now measures it.

## Limits

- **Two devices.** The rules have no addresses.
- **The far chip's own programs have run on the RTL only.** On the bench a Pico takes their place, and it leaves out the
  seven pins and the silence.
- **No real motor.** The motor is a program in every test.
- **An idle wire is held by its resistor alone.** A spike of a few nanoseconds just before a frame can cost that frame.
- **50 MHz at both ends.** A bit of 80 ns is the shortest that the line unit can send, and only at that clock.
- **The CRC has 16 bits.** About one in 65,536 of the frames that noise has scrambled passes it.
- **Our own rules and our own ends.** No decoder or device of others can judge this link, as they do for [86 of the
  library's programs](31-PROTOCOLS.md#outside-decoders).
- **An understudy guards against a program that stops**, not against a wrong regulator, which both copies would run,
  or a chip that fails.

## Earlier work

Links with a fixed schedule are common where a late message is as bad as a wrong one.
[TTP](https://doi.org/10.1109/2.248873) (Kopetz and Grünsteidl, 1994) gives every node of a bus its own slots, and
[FlexRay](31-PROTOCOLS.md), of which the library has a transmitter, does so in cars. For motors, [HIPERFACE
DSL](https://www.sick.com/us/en/hiperface-dsl-motor-feedback-purely-digital-for-the-first-time/w/blog-hiperface-dsl-motor-feedback-purely-digital-for-the-first-time)
sends the encoder's position over the wires of its supply, in step with the regulator, in cycles down to 11.95 µs.
