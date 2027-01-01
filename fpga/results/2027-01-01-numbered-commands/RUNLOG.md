# Numbered commands done once while copies stop, 1 January 2027

The bench, image and wires of [the day before](../2026-12-31-repair/RUNLOG.md): version 4.0 on the FPGA (`chip.fs`
SHA-256 `20bf9e1e...`, seed 13, its [manifest](../2026-12-28-bench/chip-seed13.MANIFEST)) at 25 MHz, a Pico W as its
host, an ESP32 at the other end. The step is `python run.py tally`.

The chip runs [a counter behind a UART](../../../test/pairs/tally.asm) at 500,000 baud as a pair. In each session the
ESP32 sends commands 1 to 127, with questions and old numbers between them. One answer in eight it does not take, and
sends that request again under the same number. It compares every answer with the one that the rules ask for. The Pico
stops the driving copy at a random moment, starts it again 0.1 ms later beside the other one, and does the same to the
new driver some 2 ms after that, for as long as the command number on the chip's tape says that the session goes on. At
the end it stops the chip and reads the number and the value from the tape.

| [`tally.txt`](tally.txt) | Commands | Requests | Repeated on purpose | Without an answer | Wrong answers | Stops in a session |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A pair, 400 sessions | 50,800 | 91,471 | 10,267 | 0 | 0 | 8,097 |
| To compare, one copy alone, 40 sessions | 5,080 | 10,060 | 1,075 | 815 | 0 | 1,770 |
| To compare, a pair of a program that does a repeated command again, 5 sessions | | | | 0 | 1,006 of 1,040 | |

In the first two rows the value on the tape was right at the end of every session, no fault was recorded and the
tripwires were clear. Of the 8,097 stops 4,147 made the understudy the driver and 3,950 the lead copy. Each session had
at least 6. Where in an exchange a stop fell was not recorded, but the second row shows what such stops do to a program
without an understudy.

A copy that was stopped comes back alone here, so it can run up to four ticks beside the other one, which is outside
[what is proved](../../../docs/32-UNDERSTUDY.md#which-copy-may-end).

[`before.txt`](before.txt) has two short tries. In the first a session was over before most of the stops came. The row
for one copy showed it: no request went without an answer. The stops have since been tied to the number on the tape, and
the ESP32 waits 0.1 to 0.4 ms between requests.
