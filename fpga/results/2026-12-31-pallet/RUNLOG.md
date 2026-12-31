# Pallet on the bench, 31 December 2026

Version 4.0 on the FPGA, the image of 28 December (`chip.fs` SHA-256 `20bf9e1e...`, seed 13, its
[manifest](../2026-12-28-bench/chip-seed13.MANIFEST)), with the controller and the regulator of
[`firmware/pallet`](../../../firmware/pallet), each beside its understudy. The far end and its motor are
[`palletfar.py`](../../tangprimer25k/palletfar.py) on a second Pico with its own crystal. The Pico W loads the chip and
stops the copies. The [wires](../../tangprimer25k/README.md#pallet) are one signal, one ground and a 1 kΩ pull-up.

The far end works out from the speeds it sends what the regulator has to answer, and compares every drive and every
beat number. The motor's load changes every 1,024 beats.

## The runs

| Run | Beats | Copies stopped and started again | Result |
| --- | ---: | ---: | --- |
| Undisturbed, [`calm.txt`](calm.txt) | 4,000,000 | | every drive and number as worked out |
| Stops, [`stops-first.txt`](stops-first.txt) | 8,000,000 | 19,383 | **failed**: right for 7,588,867 beats, then [17 damaged frames](#the-run-that-failed) |
| The same again, 13 runs, [`stops-1.txt`](stops-1.txt) to [`stops-13.txt`](stops-13.txt) | 104,000,000 | 252,150, 125,716 of them of the copy that drove | every drive and number as worked out, no frame damaged, no answer lost |
| To compare, without second copies, [`alone.txt`](alone.txt) | | 40 stops | the control ended in all 40: silence in the 20 stops of the link, the last command again and again in the 20 of the regulator |

By the second Pico's crystal a beat took 15,000.7 ns on average, and each one between 14,995 and 15,005; it measures in
steps of 10 ns. The speed ran from 27,160 to 32,861 with a set point of 30,000 in the undisturbed run and in all that
passed.

The number of a stops run is the seed of its random moments. `stops-first` had seed 1, as `stops-1` did.

`least_spare` counts how often the second Pico's processor looked for the next command in vain in its busiest beat, about
40 ns a look. It was 41 in twelve of the 13 runs and 0 in `stops-7`, where the next command was already there once.

## The run that failed

At beat 7,588,867, 113.8 seconds in, a drive was not the one worked out, as when the chip misses an answer. In the next
0.25 s 17 commands arrived damaged: eleven within 66 beats, five within 12 beats 24 ms later, and one 0.23 s after
those. The 411,101 wrong numbers follow from the first lost frame, because `palletfar.py` counts whole
frames and does not catch up.

In all 17 the word and its CRC were whole, and only the start was wrong: a first bit read as 0, or a bit too many. That
is what the far end reads when the wire goes low for a moment before the command, while neither end drives it and the
resistor alone holds it high. [`disturb.py`](disturb.py) runs the far end's code against the simulated chip with such
lows. One of 6 to 12 ns, two of them in a row and one of 20 ns or more give [the same patterns](disturb.txt), and one
just before the answer costs the chip the answer. A level that a program puts on a pin lasts at least a tick, 20 ns.

Afterwards the second Pico pulled the wire low and let go 6.7 million times in 40 seconds, and it always came back at
once. The bench may have been touched at the time of the failure. We take a loose contact for the cause but have not
shown it.

## Runs that do not count

[`before/`](before) has the short runs in which our bench scripts were still wrong:

- The far end looked at the bit between two words 10 ns before an edge, and about one frame in a hundred came out
  damaged (`calm-090517`, `calm-090551`). It looks a quarter of a bit into each now, and the rehearsal has uneven edges.
- The chip still ran from the test before when the far end began to listen (`stops-090728`, `alone-090738`). The Pico W
  stops it first now.
- A flag left in the second Pico's PIO by the run before looked like the end of a frame (`alone-090912`).
- `of_them_driving` was counted wrong until 09:09 and is not the number of stops of the driving copy in those logs.

`calm-090715`, `stops-090847` and `alone-090956` are the first short runs that passed.

## To repeat it

```sh
python fpga/tangprimer25k/pallet_bundles.py                # then the files onto the two Picos, as the bench page says
python fpga/tangprimer25k/palletrun.py all                 # wire, calm, stops, alone: 6 minutes
python fpga/tangprimer25k/palletrun.py stops --seed 2      # other moments
```
