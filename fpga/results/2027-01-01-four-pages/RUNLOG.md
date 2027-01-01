# Every page changed under two streams, and the repair's new checks, 1 January 2027

The bench, image and wires of [the repair](../2026-12-31-repair/RUNLOG.md): version 4.0 on the FPGA (`chip.fs` SHA-256
`20bf9e1e...`, seed 13, its [manifest](../2026-12-28-bench/chip-seed13.MANIFEST)) at 25 MHz, a Pico W as its host, and
an ESP32 at the other end.

## Every page changed

`python run.py four`. Two pairs of UART transmitters send a stream each, on `uio[0]` and `uio[1]` at 115,200 baud.
Two of the ESP32's UARTs receive them. The ESP32 knows both sequences and compares every byte, finds its place again
after a wrong or missing one, and measures the time from one byte to the next. All four pages hold [program
A](../../../firmware/pairs/uart_slots_a.asm) at the start. The Pico replaces one page after the other with [program
B](../../../firmware/pairs/uart_slots_b.asm), always that of the copy that does not drive, gives it the pins, and then
changes all four back. Each restart needs a pause of four and a half slots in its own stream, which is a rule of [the two
programs](../../../firmware/pairs/uart-slots.md).

[`four.txt`](four.txt), after a start of 80 pages:

| 1,000 rounds of four pages | Bytes on the two lines | Pages changed | Longest from one byte to the next, of those up to 20 ms | Over 20 ms, counted apart |
| --- | ---: | ---: | ---: | ---: |
| the streams alone | 228,216 and 228,199 | 0 | 1.31 ms, once; else one slot of 164 µs, and two 16 times | 3 |
| the same pauses, nothing changed | 239,160 and 234,099 | 0 | 1.48 ms, 9 slots | 12 |
| every page changed | 154,617 and 152,979 | 4,004 | 1.97 ms, 12 slots | 45 |

In the whole run 625,079 and 618,333 bytes were sent and as many were received, each right and in order. At the end,
with the chip stopped, all four pages held program B word for word, no fault was recorded and the tripwires were clear.

The update sends about two thirds as many bytes in the same time, because the Pico writes the new program over the same
SPI port through which it feeds the streams. The pauses of over 20 ms are the host's too: with nothing else to explain
them we take them for MicroPython freeing memory. The longest write of a page took 27.3 ms instead of 5.7. The ESP32
measures a byte when its interrupt has delivered it, so these times are good to some tens of microseconds and not to a
tick.

To try the receiver, one bit of a byte was changed in the first stream and one byte left out of the second. It reported
one wrong and one missing, in those streams.

[`four-first.txt`](four-first.txt) is the run before, with the same result: 624,710 and 617,914 bytes, all right. In it
the script freed memory on purpose every 50 rounds, which cost the streams 20 ms each time. Before that,
[`four-failed.txt`](four-failed.txt) ended after 1,400 rounds because the Pico had no memory left for a list of times.
710,800 bytes had arrived right by then.

## The repair, with a check before the swap

The step `repair` used to go on to its swap after a stage that had failed. The six runs of 31 December had passed every
stage before theirs, so their results stand. It now stops at the first failed stage, and the Pico looks at the pair
again right before the swap.

- [`repair.txt`](repair.txt): a repair that goes well, 21,374 transfers without an error. The faulty program alone broke
  50 of 2,645 under the same traffic and 52 of 2,450 when it drove the pair.
- [`refused.txt`](refused.txt): the corrected program was kept from reaching the silent copy on purpose. After forty
  starts the two still differed, the swap was refused, and the other copy went on: 14,412 transfers, none wrong.

## The host lost halfway

[`cuts.txt`](cuts.txt), `python run.py cuts` three times, now with the `i2c_eeprom` that stores each byte twice. Its
installation has 30 frames and 171 words, as in the simulation. The host was lost at each of 201 places. All 603
installations were finished by the next host, and 297,365 transfers had no error. The longest wait between two was 959
µs, and 952 before.
