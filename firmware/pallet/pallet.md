# Pallet: the rules of the wire

A controller and a far end, a motor or a sensor for instance, on one wire. The controller sends a command on every beat
and gets an answer in the same beat. This page is all that either end has to know of the other. The programs beside it
are one way to do it, and [the documentation](../../docs/35-PALLET.md) has the reasons and the tests. The name is from
the lever escapement of a watch, in which the pallet fork passes each beat from the escape wheel to the balance.

## The wire

One line, high when nobody drives it (a pull-up). Whoever sends drives it both ways and lets go after the last bit.
The two never send at once.

A bit lasts 80 ns and is Manchester coded: a 1 is low for 40 ns and then high for 40, a 0 is high and then low. A
sender's own clock may be off by 200 ppm.

## A frame

64 bits, 5.12 µs, each byte or word lowest bit first unless noted:

| Bits | Content |
| ---: | --- |
| 8 | 0x55 |
| 8 | 0xD5. Its last two bits are the first two 1s in a row |
| 32 | the word |
| 16 | CRC-16 of the word in the order sent: polynomial 0x1021, from all ones, not inverted, highest power first |

A frame that ends early or has a wrong CRC is ignored.

## A beat

15 µs, by the controller's clock.

| From | To | Time |
| --- | --- | --- |
| the start of a command | the start of the next | 15 µs, always |
| the end of a command, as it reaches the far end | its levels on the far end's pins | 1.79 µs ± 30 ns |
| the same | the start of the answer | 2.19 µs ± 30 ns |
| the start of a command | the controller looks at the answer | 12.72 µs |

From one beat to the next the far end's times differ by 20 ns at most. The wire may take up to 100 ns each way.

The controller keeps its beat whatever happens on the wire. An answer that does not come, comes late or is damaged is
lost, and the beat after it is as any other.

## The words

| Command | Meaning |
| --- | --- |
| [31:25] | levels for pins 7 to 1 of the far end |
| [24] | 0 |
| [23:0] | for the far end's program |

The answer is free. In the example here a command has the drive in [15:0], the beat's number in [23:16], the number's
lowest bit in [25] and the drive's top six bits in [31:26]. An answer has the speed in [15:0] and the number of the
command it follows in [23:16].

## Silence

60 to 62 µs after the end of the last good command the far end lets go of its seven pins. A damaged frame does not put
that off. It takes them back with the next good command. A command that ends in the same moment as the silence may get
no answer.
