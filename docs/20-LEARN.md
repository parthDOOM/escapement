# Learning a protocol from a recording

`sw/esclearn` takes a recording of one pin and works out the code on it: the symbols, their lengths, the frames and
the words in them. It writes a [timing table](18-PROTOCOLS-AS-DATA.md), and `escgen` makes a certified transmitter and
receiver from it. The chip can then send a button that the remote control does not have.

[A remote control](#a-remote-control) ·
[From edges to a table](#from-edges-to-a-table) ·
[Receiving it too](#receiving-it-too) ·
[On the chip](#on-the-chip) ·
[Real recordings](#tested-against-real-recordings) ·
[Invented protocols](#tested-against-protocols-nobody-designed) ·
[Asking a device](#asking-a-device) ·
[Limits](#limits)

```sh
python -m esclearn capture.sr                          # what it found, frame by frame
python -m esclearn capture.sr -o remote.yaml           # the timing table
python -m esclearn capture.sr --send 10ff00 -o remote.yaml --check
python -m escgen remote.yaml --out .                   # the transmitter
python -m escgen remote.yaml --rx --out .              # its receiver
```

The commands run from `sw/`. The recording is a [capture](17-INSTRUMENT.md) made by the chip, a VCD file or a sigrok
session. `--pin` picks the channel by its number and `--signal` by its name. The
[playground](https://parthdoom.github.io/escapement/#play) runs the same code in the browser.

## A remote control

A logic analyser recorded 21 buttons of an NEC remote at 1 MHz:

```text
$ python -m esclearn tests/data/sigrok/nec_all.sr
pulse distance, 32 bits per frame, idle high
leader mark 9091.0 us space 4482.0 us
zero: mark 597.0 us space 586.0 us; one: mark 597.0 us space 1640.5 us
trailer mark 597.0 us
gap 96111.0 us
byte 3 is the complement of byte 2
frame 0xba45ff00
frame 0xb946ff00
...
30 frame(s) of another shape not modelled (raw replay sends them)
the 30 frames of another shape are all alike: mark 9090.0 us, space 2220.0 us, mark 604.0 us
```

Byte 3 is the complement of byte 2 in all 21 frames, so it is taken for a check byte. Byte 1 is the complement of byte
0 too, but the address never changes in this recording, and a constant proves nothing, so that rule is not claimed.
The 30 short frames are the repeat codes of held keys.

The remote has no button with command 0x10. `--send` takes the words of a whole frame in hexadecimal, separated by
commas, and overwrites the check bytes, wherever in the frame they are:

```text
$ python -m esclearn tests/data/sigrok/nec_all.sr --send 10ff00 -o remote.yaml --check --clk-khz 2500
send 0xef10ff00 (check bytes recomputed)
table: remote.yaml (source constant)
check: 3 frame(s) regenerated on the ISS, worst duration error 5.40% (30.0 us), decoded back: yes
```

The table gives each length with the spread it was measured over:

```yaml
constants:
  M1: CLK_KHZ * 227275 // 25000    # mark 9091.0 us; 51 seen, 9079.0 us to 9102.0 us
  S1: CLK_KHZ * 112050 // 25000    # space 4482.0 us; 21 seen, 4477.0 us to 4489.0 us
  M2: CLK_KHZ * 14925 // 25000     # mark 597.0 us; 723 seen, 567.0 us to 607.0 us
  S2: CLK_KHZ * 14650 // 25000     # space 586.0 us; 336 seen, 556.0 us to 593.0 us
  S3: CLK_KHZ * 41012 // 25000     # space 1640.5 us; 336 seen, 1633.0 us to 1646.0 us
  GAP: CLK_KHZ * 2402775 // 25000  # 96111.0 us of quiet after a frame
symbols:
  leader: [[{OUT: 0}, M1], [{OUT: 1}, S1]]
  zero:   [[{OUT: 0}, M2], [{OUT: 1}, S2]]
  one:    [[{OUT: 0}, M2], [{OUT: 1}, S3]]
  stop:   [[{OUT: 0}, M2]]
  gap:    [[{OUT: 1}, GAP]]
frame: [{bits: 32, order: lsb, choose: [zero, one]}]
source: {kind: constant, words: [4010868480]}
packet: {before: [leader], after: [stop, gap]}
```

`--check` runs the table's program on the simulator for the first three recorded frames, here at a clock of 2.5 MHz to
save time. Every mark and space it sends must lie within the lengths recorded for that symbol, give or take two
samples, and the same model must read the words back. For serial it compares the bit time. The printed error is
another comparison, of each length sent with the one recorded at that place. It shows the remote's own spread: the
program sends the typical space of 586 µs where one recorded space was 556.

## From edges to a table

**Marks and spaces.** The level at the start and the end of the recording is idle, or that of the longest run if the
two differ. A run at the other level is a mark. Short regular pulses in bursts are a carrier, and each burst becomes
one mark. The raw output of an infrared diode and the output of a receiver module then give the same frames, but not
the same transmitter. A table learned with a carrier sends the carrier, which an LED needs. One learned behind a
receiver module, like the one above, sends the module's active-low level.

**Frames.** A frame ends at a long space. Every jump of four times or more between the sorted lengths of the spaces is
tried as the border, since the space of a leader can make one too. A recording without such a jump is one frame. The
gap in its table is then a guess, and `esclearn` says so.

**Models.** Three learners read the frames at each border:

| Model | What it asks of the runs | Examples |
| --- | --- | --- |
| Pulse code | Two symbols, each a mark and a space, that differ in the space (pulse distance), the mark (pulse length), or both, often with a constant sum (pulse width). A leader and a trailer are optional | NEC, SIRC, PT2262, WS2812 |
| Manchester | Every run is one or two half bits, and the halves of every bit differ. A 1 rises in its middle, or with a carrier switches it on there. A leader of another length does not fit | RC-5, DALI |
| Asynchronous serial | Every mark is a whole number of bits, and every edge inside a character falls on a bit boundary. The idle time between characters can have any length. Formats 8N, 8E, 8O, 7E, 7O, 7N, 9N, 6N and 5N with one or two stop bits, standard rates or not, and breaks | UART, MIDI, DMX512 |

A signal often fits more than one. NEC's lengths are all multiples of 562.5 µs, so it can be read as serial characters
after a line break, and a WS2812 stream reads as 9N2 at 3.125 Mbaud. The choice is by minimum description length: the
model that writes the whole recording down in the fewest bits, frames it cannot read included. An NEC frame costs 32
bits as a pulse code and about 100 as characters. No rule names a protocol.

**Reasons to refuse.** A half bit or a serial bit must span at least four samples. A pulse code has no such limit, but
the two lengths that tell a 0 from a 1 must have a gap of more than one sample between them and not be a cut through
one range. A frame carries at least four bits and some frame has both symbols. If every mark is alike and every space
is alike, the signal carries no data. Glitches are not filtered: a frame with one is left unread, and the others are
still read. When nothing fits, `esclearn` prints each model's reason, and the recording can still be [replayed as it
is](17-INSTRUMENT.md).

**Words.** The first bit sent is bit 0. A frame of up to 32 bits is one word, which the learned program takes from its
host's mailbox. A longer one is cut into words of the largest size from 32 down to 8 that divides it, and a frame of
37 bits is refused. Its table sends constants, the words of the first frame or those of `--send`. For serial a word is
a character. `--unit 24 --msb` numbers the bits of an LED strip as its data sheet does.

**Check bytes.** The complement of an earlier byte, or the XOR, the sum or the negated sum of all bytes before it, in
frames whose words are whole bytes. A rule counts only if its inputs took at least three values in the recording. The
chip does not compute it: the program sends the word it is given, and `--send` or the host completes the word.

**Related tools.** The analyser of [rtl_433](https://github.com/merbanan/rtl_433) measures pulses and suggests a
decoder. [Universal Radio Hacker](https://github.com/jopohl/urh) finds the modulation of a radio signal, helps to
label the fields of its messages, and sends changed ones through a software radio. `esclearn` starts from logic levels
and ends in a program for the chip with a certificate for its timing.

## Receiving it too

[`escgen --rx`](18-PROTOCOLS-AS-DATA.md#a-receiver-from-the-same-table) makes a receiver from the table of a pulse
code, 63 instructions for this remote. Manchester and serial tables are refused. A length *d* is taken from 0.75 *d* −
60 µs to 1.25 *d* + 60 µs, and `receive: {tolerance, slack_us}` in the table changes both. A run that fits no window
drops the packet, and the receiver waits for the line to go quiet. The remote's repeat codes are dropped that way.

[The tests](../sw/tests/test_escgen_rx.py) play the recording of the remote to its receiver. It reports the 21 frames,
word for word, and nothing for the 30 repeat codes. They also send command 0x10 with the learned transmitter and read
it with the learned receiver, on two contexts of one simulated chip.

## On the chip

The chip can make the recording itself. On the FPGA bench of 27 December 2026 a Pico played four frames of a PT2262
433 MHz remote, taken from a recording of the real one, onto a pin. The chip captured them, and `esclearn` found the
code: 25 bits, 290 and 920 µs. The learned receiver then ran on the same chip and reported each of the four, played
twice, as its own word. The learned transmitter sent an address that the recording does not have. Besides our own
model, [rc-switch](https://github.com/sui77/rc-switch), a library that receives such remotes on microcontrollers, read
that word from the marks the Pico had timed. The [bench page](../fpga/tangprimer25k/README.md#learned-on-the-bench)
has the steps.

The same loop is a test on the RTL and on the final netlist (`make pin-test` and `make gl-pin-test`,
`test_learned_nec_on_chip`). A model of an NEC remote presses three buttons, the logic analyser program records them,
and the chip sends a fourth command, which a receiver model written from the specification decodes and measures. Times
are 20 times shorter there.

## Tested against real recordings

Twelve public-domain recordings from [sigrok-dumps](https://github.com/sigrokproject/sigrok-dumps), kept in
[`sw/tests/data/sigrok`](../sw/tests/data/sigrok/README.md). sigrok's decoders are a second reading of the same
samples, by other people.

| Recording | `esclearn` | sigrok 0.7.2 |
| --- | --- | --- |
| Philips RC-5 remote, three recordings | Manchester, 14 bits, a carrier measured at 37 kHz; address 5, commands 1, 2 and 12 | The same |
| The same with one broken packet | 4 frames, 1 left unread | The same 4 |
| Matsui remote (NEC) | 3 frames: address 0x40, command 0x12, both complements right; 13 repeat codes | The same |
| Joy-IT remote (NEC), two recordings | 21 buttons, and one pressed five times | Misreads it: the timing is outside the decoder's fixed 5% |
| Ceiling light (NEC, 16-bit address) | Address 0xEA41 | Reports an address error, since it knows only 8-bit addresses |
| PT2262 socket remote, two recordings | 25 bits, buttons A to D | The same codes. In the second one it reads 25 frames whole and `esclearn` 15; the other ten have ragged ends |
| Sony SIRC, two recordings | 20 bits | Has no decoder |

Five of them, NEC twice, SIRC, PT2262 and RC-5 on its carrier, are also sent again by the learned program on the
simulator and pass `--check`.

## Tested against protocols nobody designed

[`protogen.py`](../sw/tests/protogen.py) draws protocols at random: pulse distance, width or length or Manchester, a
time unit from 2 µs to 2 ms, 8 to 64 bits a frame, with or without leader and carrier, either idle level, up to 5%
jitter, sampled at 1 or 10 MHz or exactly.

| Signal | Result |
| --- | --- |
| 200 random protocols | every word of every frame, and the coding named |
| 40 with the sender's clock drifting by 10% | every word |
| 120 with 8 to 12% jitter and 5 to 8 samples a unit | 88 exact, 2 with some frames left unread, 30 refused, no wrong word |
| 50 random serial streams of 7 or 8 bits, with and without parity, one or two stop bits, standard rate or not | every byte |
| 50 with two protocols taking turns on one pin | 27 read one of the two, 23 refused, no frame that is neither |
| 90 of random edges | all refused |
| 120 regular signals without data: square waves, servo pulses, tone bursts, equal pulses at random times | all refused |

## Asking a device

A recording shows what a transmitter sends and not what a receiver would still accept. `sw/escprobe` asks an I²C
target. It sends its address with one phase shortened to a chosen number of ticks and looks for the acknowledgement,
for the clock's low and high phase, data setup and data hold in turn. A search finds the shortest phase the target
takes five times out of five. Each trial is repeated with an address that nobody has, so that a line that always
acknowledges is noticed. The four programs are certified, and the host loads them one after the other and gives each
trial its value.

An SSD1306 display and a 24C256 EEPROM on the FPGA bench, 28 December 2026 and 1 January 2027, at 50 MHz:

| Phase | Shortest the display accepted | Shortest the EEPROM accepted | I²C Fast-mode asks the controller for |
| --- | --- | --- | --- |
| Clock high | 200 ns; 180 ns refused | 180 ns; 160 ns refused | 600 ns |
| Data setup | 40 ns; 20 ns refused | 20 ns, one tick, the shortest the probe sends | 100 ns |
| Clock low | 40 ns, two ticks, the shortest the probe sends | the same | 1,300 ns |
| Data hold | 20 ns, one tick, the shortest the probe sends | the same | 0 |

`escprobe.emulate` turns the display's answer back into a device: a target that acknowledges only if the measured
phases were kept. The [bus monitor](22-BUS-MONITOR.md) has a rule for each phase with a measured limit, here clock high
and data setup, and the capture unit reads the bits. The probe was then run on the emulator, both on one chip: the
probe owned SCL and SDA, and the emulator read them and acknowledged on a third pin, wired to SDA. With either limit
moved by 10 ticks as a control, its answer moved by 10 and by 11. An analyser on the wire saw the same acknowledgements
as the chip in four runs of four. The numbers are those of one module of each kind on one bench, at the chip's pins.
For the display two [placements of the FPGA](../fpga/tangprimer25k/README.md#the-image) gave the same four. On its bus
the clock line takes about 130 ns to rise, so it itself sees a shorter high phase ([how it was
measured](../fpga/tangprimer25k/README.md#probing-a-device)).

## Limits

- **One wire and three kinds of code.** A code of another kind is usually refused, but it can come out as one of the
  three. Our recordings of DCC and USB PD are partly read as Manchester, and one wire of a Wiegand reader as serial at
  2,611 baud. That Wiegand table even passes `--check`, since it reproduces the wire. The words are not the
  protocol's, though, and a new message made from them means nothing. Clocked buses need a [program written for
  them](14-FIRMWARE-GUIDE.md).
- **What the waveform does not show.** 7N1 with an idle bit after each character is the same signal as 7N2. 8N1 reads
  as 7N2 if every byte is 0x80 or above. An idle-high Manchester line can be DALI or the output of an infrared
  receiver, whose bits are the inverse. `esclearn` picks one reading, and in the last two cases prints the other.
- **Other checks.** CRCs are not found. Such a frame can be sent as recorded but not changed.
- **Coarse recordings.** In a WS2812 stream sampled at 6 or 7 MHz the two pulse widths can no longer be told apart.
- **Frames that vary.** The model is the commonest shape with bits in it. Frames of another shape are counted and not
  read, and a frame cut by the start or the end of the recording is dropped.
