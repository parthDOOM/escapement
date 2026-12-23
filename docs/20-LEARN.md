# Record it, speak it

Point the chip at a transmitter it has never seen: an IR remote, a 433 MHz socket
remote, an LED strip controller, a serial device. It records the waveform, `sw/esclearn`
works out the protocol's timing table from the recording, `escgen` turns the table into
firmware that escert certifies, and the chip then sends **new** messages in that
protocol, such as a button the remote never sent. A recording that fits no model is
refused, with the reason, and can still be replayed unchanged (`esctape.build_replay`).

```text
python -m esclearn capture.sr                          # what it found, frame by frame
python -m esclearn capture.sr -o remote.yaml           # the timing table (escgen's format)
python -m esclearn capture.sr --send 10ff00 -o remote.yaml --check
python -m escgen remote.yaml --out firmware/           # firmware, refused unless CHECKED
python -m escgen remote.yaml --rx --out firmware/      # its receiver, <name>_rx.asm
```

The input is one pin of a chip capture ([instrument](17-INSTRUMENT.md)), a VCD or a
sigrok session (`.sr`, from PulseView or sigrok-cli); `--pin` or `--signal` picks the
channel. Everything is pure Python with only PyYAML, so the same code can run in the
browser.

## An example

Twenty-one buttons of a NEC remote, recorded by a logic analyser at 1 MHz
([`sw/tests/data/sigrok/nec_all.sr`](../sw/tests/data/sigrok/README.md)):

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
the 30 frames of another shape are all alike: mark 9090.0 us, space 2220.0 us, mark 604.0 us
```

The check byte is found from the data: in every frame, byte 3 is the complement of
byte 2. Byte 1 is also the complement of byte 0, but the address never changes in this
recording, so that rule is not claimed (a constant byte proves nothing). The held keys'
repeat codes are not modelled, but they are reported as one shape with its timing.
To send a command the remote never sent, give the address and the new command; the
check byte is recomputed:

```text
$ python -m esclearn tests/data/sigrok/nec_all.sr --send 10ff00 -o remote.yaml --check --clk-khz 2500
send 0xef10ff00 (check bytes recomputed)
table: remote.yaml (source constant)
check: 3 frame(s) regenerated on the ISS, worst duration error 5.40% (750 ticks), decoded back: yes
```

The table names every constant with the spread it was measured over:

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

## How it works

1. **Edges and runs.** One pin's edges become alternating runs. The idle level is the
   level the recording starts and ends at; a mark is a run away from it. Durations are
   ticks of the 25 MHz clock, and the recording's sample period is kept as its
   resolution, so a 1 MHz recording is never asked for 40 ns agreement.
2. **Carrier.** Short, regular pulses in bursts separated by spaces several periods
   long are a carrier. Each burst becomes one mark of whole carrier periods (what
   `escgen` sends), and the period and duty are kept. A raw IR channel at 38 kHz and the
   demodulated channel of the same recording give the same frames.
3. **Frames.** Frames end at gaps. Every jump of 4× or more among the sorted spaces is
   a candidate gap; a leader's long space can make the first one, so which one ends
   frames is decided with the models, in the next step.
4. **Models.** Three learners try the frames at each candidate gap:
   - *Manchester* (RC-5, DALI): every run is one or two half-bits and every bit has
     opposite halves. The half-bit is the one most runs fit, so a ragged receiver
     output or one bogus packet leaves that frame unread, not the recording.
   - *Asynchronous serial* (UART, MIDI, DMX512): marks are whole numbers of one bit
     time; nine formats from 8N1 to 5N1, parity, stop bits, standard baud rates, line
     breaks and mark-after-break.
   - *Pulse codes*: pulse distance (NEC, SIRC-like), pulse width (WS2812, PT2262),
     pulse length, or any two symbols; leaders and trailers are the outliers at the
     ends.

   Some signals fit more than one model. A WS2812 stream also reads as 9N2 serial at
   3.125 Mbaud, idling low (its runs are whole 320 ns quarter-bits, and three of its bits
   are one character), and NEC's runs are all whole
   multiples of 562.5 µs, so it reads as serial too, with its leader as a line break.
   The choice is by minimum description length: of every model at every framing, the
   one that writes the recording down in the fewest bits. A NEC frame costs 32 bits as a
   pulse code and about 100 as serial characters. A frame no model reads is written in
   the model's own symbols, so one glitch costs little more than the glitch. Repeat
   codes, and the gaps between frames, cost each distinct shape once. Times that are
   whole multiples of the shortest one cost the multiple. Nothing in the rule names a
   protocol.

Each learner also has to show that its reading is real. A serial character's edges must
fall on bit boundaries, and a bit must span at least 4 samples. A pulse code's two
symbols must be separated by a gap in length, not a cut through a continuous range. Some
frame must mix both symbols. And a signal whose marks are all one length and whose
spaces are all one length carries no data at all. 5.

**Words.** Bits are numbered as sent: the first bit sent is bit 0, a frame of up to 32
bits is one word, a longer one words of its largest divisor from 32 down to 8. `--unit`
and `--msb` number the same bits another way: `--unit 24 --msb` gives an LED strip's
colours as its datasheet writes them, and the table sends MSB first. 6.

**Check bytes.** A byte that, in every frame, is the complement of an earlier byte, or
the XOR, the 8-bit sum or the negated sum of all the bytes before it. A rule is believed
only if its inputs take at least three values across the frames. 7.

**Check.** `--check` builds the table, runs it on the instruction-set simulator once per
recorded frame, and compares every generated mark and space with the recording. A
transmitter varies and the firmware sends each symbol's typical length, so a generated
duration passes if it lies within the lengths the recording shows for that symbol, give
or take two samples. The output is then decoded again by the same model. The "worst
duration error" above is the remote's own spread: its shortest mark is 5% below the
median.

## Real recordings

esclearn's tests use twelve public-domain recordings from
[sigrok-dumps](https://github.com/sigrokproject/sigrok-dumps), kept with the others the
real-device tests use in [`sw/tests/data/sigrok`](../sw/tests/data/sigrok/README.md)
([04-VERIFICATION](04-VERIFICATION.md#real-devices)). Where sigrok-cli has
a decoder that reads the file, the tests compare its decode with esclearn's, frame by
frame. That is a separate implementation reading the same samples. CI installs sigrok-cli.

| Recording | esclearn | sigrok-cli 0.7.2 |
| --- | --- | --- |
| Philips RC-5 VCR remote, buttons 1, 2 and standby | Manchester, 14 bits, 37 kHz carrier; address 5, commands 1, 2, 12 | ir_rc5: address 5, commands 1, 2, 12 |
| The same, with one bogus packet | 4 frames read, 1 left unread | 4 frames |
| Matsui TV remote (NEC), standby held | 3 frames: address 0x40, command 0x12, both complements; 13 repeat codes reported | ir_nec: address 0x40, command 0x12 (standby), 13 repeat codes |
| Joy-IT remote (NEC), 21 buttons | 21 frames, the command's complement found | misreads it: the remote is outside the decoder's fixed 5% tolerance, as the recording's notes say |
| Ceiling light remote (extended NEC) | 16-bit address 0xEA41; only the command's complement is claimed | address 0x41, then an address error: it does not know extended addresses |
| Sony SIRC, PT2262 433 MHz socket remote | pulse length, 20 bits; pulse width, 25 bits, buttons A to D | no decoder |

Four of them, NEC, SIRC, PT2262 and RC-5 on its carrier, are regenerated on the
simulator and pass the check.

## Protocols nobody designed

A tool tested only on the protocols its author knows can be tuned to them without
anyone noticing. So the tests also draw protocols at random
([`sw/tests/protogen.py`](../sw/tests/protogen.py)):
- **Coding:** pulse distance, pulse width, pulse length or Manchester.
- **Timing:** a time unit from 2 µs to 2 ms, and a long symbol 2 to 4 times the short.
- **Frames:** 8 to 64 bits, with or without a leader, random words.
- **Line:** either idle level, a carrier or none.
- **Damage:** jitter and coarse sampling.

A protocol must be decoded word for word, or refused. A wrong word fails the test.

| Test | Result |
| --- | --- |
| 200 random protocols (1,000 more in development runs) | every word of every frame, and the coding named |
| 40 with the transmitter's clock drifting 10% across the recording | every word |
| 120 under abuse: 8 to 12% jitter on every run, 5 to 8 samples a time unit | no wrong word; more than half still decode exactly, the rest are refused |
| 50 random serial streams: any rate, standard or not, 5 formats, either idle level, gaps | every byte |
| 50 recordings with two random protocols interleaved at different speeds | one of them read, or nothing; never a frame that is neither |
| 120 signals with structure but no data: square waves, servo pulses of any width, tone bursts, equal pulses at random times | all refused |

These tests were written after esclearn's first version, and it failed them:

| On the same 200 random protocols | Exact | Partial | Wrong |
| --- | --- | --- | --- |
| First version | 169 | 27 | 4 |
| Now | 200 | 0 | 0 |

It also read square waves as serial, 30 of 30, servo pulses as a pulse-width code, 30
of 30, and tone bursts and random pulse trains as data, 38 of 60. The causes:
- A hand-made ranking of models.
- A leader's long space taken for the gap between frames.
- Serial characters whose edges were never checked against bit boundaries; on coarse
  recordings, the sample grid itself was read as a bit clock.
- Symbols cut out of a continuous range of lengths.

Each is fixed by one of the principles above, not by a special case.

## Receiving it too

The same table gives a receiver. `escgen --rx` (`sw/escgen/rx.py`) turns a table into a
program that listens on the table's pin and pushes to the host, for every packet it hears,
the word the transmitter would have been given to send it:

```text
$ python -m esclearn tests/data/sigrok/nec_all.sr -o remote.yaml
$ python -m escgen remote.yaml --rx --out .
remote.yaml: learned_nec_all_rx.asm (63 words, CHECKED)
```

The receiver reads pulse codes, where every phase boundary is an edge. The packet becomes a
list of runs, marks and spaces, and the receiver measures each one edge to edge: a WAITP for
the other level, its timeout longer than any run the packet accepts, then RDTIME.

Where two fixed symbols in a row meet at one level, say a header that ends with a mark and a
sync that begins with one, the wire has no edge between them, so they are one run and are
measured as one (until 3.4.1 the receiver timed the first alone, found it too long and
dropped every packet, though escert certified it). A run is accepted within 25% and 60 µs of
its length, the slack an IR receiver module's pulse stretching needs. Both can be set per
table (`receive: {tolerance, slack_us}`). For each bit the first run where its two symbols
differ decides it, and the bit's other runs must fit either symbol.

The windows of a deciding run are checked at assembly (`.assert`) to be disjoint at the
build's clock, so a run is never read as both. A run outside every window drops the packet,
and the receiver waits for the line to go quiet before it listens again. The NEC remote's
repeat codes are dropped that way, since their 2.2 ms space fits no symbol.

The receiver queues no events, so escert certifies it with nothing to refuse, and it reads
the pin whoever owns it. The tests (`sw/tests/test_escgen_rx.py`) show it four ways:

- **Against the recording.** The receiver built from the table that esclearn learned from
  `nec_all.sr`, fed that recording, reports the 21 frames esclearn read, word for word, and
  none for the 30 repeat codes.
- **Against its transmitter.** A word the remote never sent (command 0x10) goes out from the
  learned table's transmitter on one context and is read back by its receiver on another.
- **Against the shipped tables.** The NEC, Samsung, JVC and Sony SIRC tables loop through a
  demodulator model (active low, two carrier periods of delay) and EV1527 straight from
  the pin. Each receiver reads back every word its transmitter sends.
- **Across symbols that meet at one level.** A header ending with a mark, then a sync
  beginning with one: the receiver reads back every word its transmitter sends.

The other eleven tables are refused with the reason. RC-5, MIDI and UART are Manchester or
asynchronous codes, whose equal bits merge into one run, so edges do not delimit them.
Wiegand and WS2801 use two pins. DMX512 and Sharp pack four and two units into each host
word, where the receiver pushes one word a frame. DCC and RC-6 have several fields that are
not all LSB first (RC-6, a Manchester code, would be refused for that too). A WS2812 bit is
too short to time with WAITP and RDTIME. The
Panasonic receiver does not fit a 256-word page: the frame's first 20 bits are a fixed vendor
code, and each of their runs is measured on its own.

## On the chip

`make pin-test` runs the whole loop on the RTL, and `make gl-pin-test` on the final
gate-level netlist (`test_learned_nec_on_chip`):

1. A remote built from the NEC specification presses three buttons on `uio[1]`.
2. The chip records them with the logic analyser firmware, and the host reads the tape.
3. esclearn learns the protocol from the capture, and escgen builds firmware that
   escert certifies.
4. The host keeps the address, changes the command to one the remote never sent (the
   complement follows), and the chip sends it on `uio[0]`.
5. The specification's receiver decodes it and checks every mark and space against the
   windows a real decoder accepts.

Every duration is scaled down 20 times (the models take a tick as 800 ns) to keep the
simulation short, as the other infrared tests on the RTL scale theirs. It takes about
90 seconds in Icarus on the RTL, and 6 minutes on the netlist.

The same loop has run on the FPGA build, at full speed and with a recording of a real device
instead of a model. A Pico played a PT2262 433 MHz socket remote's frames, from a sigrok-dumps
recording, into a pin, and the chip captured them with its own capture unit. esclearn learned
the protocol from that capture, and the transmitter and receiver escgen built from it ran on the
same chip. The receiver took every frame played to it as its own word. The transmitter sent a
word the recording never has, which read back correctly.

The run has been repeated on each version: 3.1 on 24 November 2026, 3.2 on 27 November, 3.3 on
29 November, 3.4 on 3 December and 3.4.1 on 22 December. In the last, rc-switch, a decoder
written by other people, read the transmitted word too, so the learned model was not its only
judge ( [the learning bench](../fpga/tangprimer25k/README.md#learned-on-the-bench)).

## Asking instead of listening

A recording shows what a transmitter sends. It cannot show what a receiver will accept,
because nothing on the wire tells you how much shorter a pulse could have been before the
device stopped answering. For that the chip has to ask. `sw/escprobe` does this for an I2C
target. It generates four trial programs, one each for the SCL low phase, the SCL high
phase, data setup and data hold. Each sends the target's address with that one phase
shortened to a value the host chooses per transaction, and reports whether the target
acknowledged. A search over the value finds the shortest phase the target still takes,
repeating each value to tell a sharp edge from a fuzzy one. Every trial is also sent to an
address nothing answers, so a target that acknowledges anything cannot pass for one that
accepts every timing. Each trial program is certified by escert like any other firmware: it
adds the value to its timer one bit at a time, the firmware guide's form for a computed
delay, so every path has a bound.

The answer is a timing table of a kind esclearn does not produce: the device's acceptance
window. `escprobe.emulate` turns that window back into firmware, an I2C target that
acknowledges only when the window was kept. The bus timing monitor
([22-BUS-MONITOR](22-BUS-MONITOR.md)) holds one rule per measured minimum, and the capture
unit records the bus so that the bits are read exactly however short the phases are. Probed
in its turn, the emulator has to give back the window it was built from. A window moved by
some ticks has to move the answers by as many, and with no rules it must refuse nothing.

On the FPGA build, a Pico's PIO first played a target with a window set on purpose: the
probe found it exactly, at 25 and at 50 MHz, once the bus's rise time was below the window.
Then the probe measured an SSD1306 display module. At 50 MHz it acknowledged an SCL high
phase of 200 ns and a data setup of 40 ns, and took the shortest low phase and hold the chip
can make (40 and 20 ns). The I2C specification's Fast-mode minimums for a controller are
600 ns, 100 ns, 1.3 us and 0. The chip then probed its own emulator of that display, and an
outside logic analyser confirmed on the wire what the chip reported
([probing a device](../fpga/tangprimer25k/README.md#probing-a-device)).

The window is the part's acceptance as the chip's pins drove it, on one bench, for one
module. It is what that part took, not what every part of its kind will take, and the
numbers for a phase the part accepted at the shortest value sent are bounds.

## What it will not do

- **Guess.** Random edges, a recording that is too short, and frames with no repeating
  shape are refused: none of the 90 noise recordings in the tests (300 random edges
  each, three distributions of spacing) yields a model. Neither does a signal with
  structure but no data (above), nor a data signal that never changes: an LED strip
  with every LED off is, on the wire, a clock.
- **Tell apart what the waveform does not.** 7N1 with one idle bit between characters
  is the same waveform as 7N2, and esclearn reports 7N2; the replay is identical. An 8N1 recording whose bytes are all 0x80 or above is also a 7N2 waveform: esclearn reports 7N2 and adds a note that says so, since the words, and any new message, differ. An
  idle-high pin with no carrier can be a DALI line (a 1 rises mid-bit) or an IR
  receiver's output (low while the carrier is on, so an RC-5 1 falls). esclearn uses
  the first convention and prints the other reading as well.
- **Resolve what was not sampled.** A Manchester half-bit and a serial bit must span at
  least 4 samples. At 8 MHz, a WS2812 stream's runs fit some half-bit, so it stays a
  pulse-width code (at 6 and 7 MHz its 320 and 640 ns marks are no longer told apart).
  A raw carrier needs a few samples per pulse.
- **Drive several wires, or receive codes that edges do not delimit.** It generates
  transmitters for single-wire, self-timed codes, and receivers for the pulse codes among
  them. Clocked buses (SPI, I2C) already have firmware, and checksums beyond the simple
  check bytes above (CRCs) are not inferred: such a frame can be replayed but not changed,
  and its receiver reports the bits without checking them.

## Prior work

Radio tools analyse recordings too: rtl_433's analyser (`-A`) measures pulse timings
and suggests a flex decoder, and Universal Radio Hacker detects modulation parameters
and helps find message fields. Both decode. Here the learned protocol becomes a
transmitter: firmware with a static timing certificate, run on a chip that cannot emit
a late edge, and checked edge by edge against the recording it came from.
