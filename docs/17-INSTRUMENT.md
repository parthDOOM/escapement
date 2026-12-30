# Capture and replay

The chip can record a bus as well as speak on it. Its capture unit writes down every change of up to eight pins with
the tick at which it happened, and the host tools turn the recording into files for PulseView and GTKWave, or into a
program that drives the same edges again. A tick is 40 ns at 25 MHz and 20 ns at 50. How the recording is kept in the
chip is in [the tape](13-TAPE-AND-DIGEST.md). This page is about using it.

[Three ways to record](#three-ways-to-record) ([after a STOP](#after-a-stop), [streamed](#streamed), [live in PulseView](#live-in-pulseview)) ·
[Files](#files) ·
[Driving it again](#driving-it-again) ·
[Reading a bus as it runs](#reading-a-bus-as-it-runs) ·
[Limits](#limits)

## Three ways to record

| | Length | The host |
| --- | --- | --- |
| [After a STOP](#after-a-stop) | Up to 256 records | Reads the tape at the end |
| [Streamed](#streamed) | No limit in the chip, as long as the host keeps up | Reads and acknowledges records during the run |
| [Live in PulseView](#live-in-pulseview) | As streamed, up to 16,384 records at a time | A board that looks like an Openbench Logic Sniffer |

All three run [`logic_analyzer.asm`](../firmware/logic_analyzer.asm), four instructions that arm the capture unit and
halt. The unit then works alone, and the other three contexts are free for programs of their own. A record has all
eight levels and the tick. There is one for each change, one when the capture is armed, and one every 2²⁴ ticks.

It records what is on the pads, two ticks late, so it also sees what the chip itself drives on `uio[7:0]`. A capture
watches one bank. On bank B that is the inputs, `ui[7:3]`, as channels 0 to 4, and not the outputs, which have pins of
their own. `.equ logic_analyzer.MASK, 0x21F` watches all five. The parameter goes into the upper half of the word that
`CAPT` takes, where the eight pins have bits 7 to 0 and the bank has [bit 9](11-SEMANTICS.md#76-tape-and-capture).

### After a STOP

With `Host` from `sw/eschost` on any SPI link to the chip:

```python
from escasm import assemble_file
from eschost import Host
from esctape import capture_order
from esctape.export import save_capture

host = Host(xfer)                            # xfer(bytes) -> bytes, one SPI frame
host.load(assemble_file("firmware/logic_analyzer.asm"))
host.start()
...                                          # the bus does its work
host.stop()
status, cfg = host.read_dbg(0, 17), host.read_dbg(0, 18)
assert not status >> 30 & 1                  # the overflow flag
words = capture_order(host.read_tape(0, 256), status, cfg)
save_capture("capture.json", words, clock_hz=25_000_000)
```

The overflow flag can be set only if other programs keep the tape busy, since the analyser alone has the port to
itself. By default the capture ends when the tape is full. With `.equ logic_analyzer.RING, 1` it keeps the newest
records instead, for what happened before a fault, but a ring that has overwritten a record of the 2²⁴ ticks gives
times modulo that. `BASE` and `LIM` choose the part of the tape, and equal values, the default, are all of it.

### Streamed

With `.equ logic_analyzer.STREAM, 1` the region is a ring that the host empties while the chip goes on recording.
`Host.stream_poll` does one round of reading and [acknowledging](12-HOST-PROTOCOL.md#reading-the-tape-during-a-run).
On the demo board, `escapement_demo.stream(seconds=5)` records `uio[7:0]` into `capture.json`.

The rate that can be kept up is the SPI link's. The board's tools use a ring of 64 words, which leaves three quarters
of the tape to other programs, and a round that empties it costs 34 bits for each record:

| Host | SCK | Changes a second |
| --- | --- | ---: |
| Hardware SPI, chip at 50 MHz | 6.25 MHz | 184,000 |
| Hardware SPI, chip at 25 MHz | 3.125 MHz | 92,000 |
| MicroPython on the [FPGA bench](../fpga/tangprimer25k/README.md), pin by pin | 7 kHz | 200 |

The first two are what the protocol allows, without the host's own pauses. The third follows from the bench's measured
SCK.

A burst may be far denser. While the tape's port is free the unit takes a change in every tick, and 65 records fit
between two rounds, 63 in that ring and two staged. With the whole tape as the ring it is 257. When they are full the
capture ends and notes the tick, and everything before it is intact.

### Live in PulseView

`sump.serve()` on the board answers the `openbench-logic-sniffer` driver of libsigrok over the USB serial port, so
PulseView and sigrok-cli record from the chip as they are.

```sh
mpremote fs cp sw/rp2350/sump.py :sump.py                # beside bringup.py, protocol.py and the bundles
mpremote exec --no-follow "import sump; sump.serve()"    # then PulseView: Openbench Logic Sniffer & SUMP compatibles
```

PulseView asks for a sample rate, a number of samples and a trigger. The board keeps the chip's records, not samples,
and expands them at that rate only when it sends them. The trigger is the first record whose pins have the levels
asked for, the one at arming included. The window is placed around it as PulseView's pre-trigger setting says, and if
it begins before the first record, that record's levels fill it.

On 27 December 2026, on version 4 on the FPGA bench, sigrok-cli recorded 2 ms at 1 MHz of two square waves on `uio[2]`
and `uio[3]`, 10 kHz and 1 kHz. Every interval was exactly 50 and 500 samples. A longer capture can overflow. At
22,000 changes a second the ring is full after 2.9 ms on that link, and the capture ends there. The protocol has no
way to say so: PulseView shows the last level to the end of the window. The bridge writes a line for each capture to
`sump.log` on the board, and the overflow is in it.

- **The chip** is taken over. The bridge loads its own program, watches bank A, and runs at the clock the board
  already gives, 25 MHz unless `config.ini` says otherwise. It reports that clock as its highest sample rate, and the
  driver refuses a higher one. A rate that does not divide the clock takes the level at the nearest earlier tick.
- **A capture** has up to 4 Mi samples and 16,384 records, and one trigger stage. The driver offers level triggers
  only. While the bridge waits for a trigger it keeps the last 8,192 records, without a time limit, until PulseView's
  Stop ends it.
- **Identification.** libsigrok 0.5.2 waits about 10 ms for the bridge to answer its scan. If the PC is busy it can
  miss the answer, and a second try finds it.
- **The USB port** belongs to the bridge while it runs, Ctrl-C included. The board's reset button gives the REPL back.

## Files

A capture file is JSON: the records as the chip wrote them, the clock they were taken at and the names of the pins.
The board's own tools take the clock from the board. It converts to two others:

```sh
# in sw/
python -m esctape export ../capture.json -o ../capture.vcd           # GTKWave, PulseView
python -m esctape export ../capture.json -o ../capture.sr            # PulseView, sigrok-cli
python -m esctape export ../capture.json -o ../capture.sr --div 25   # the same, one sample in 25 ticks
```

A VCD has one entry for each change and loses none. Its time unit is the longest of ns, ps and fs in which a tick is
whole, and for a clock such as 24 MHz, where none is, each time is rounded to a femtosecond by itself. A sigrok
session has samples, one byte each, from the first record to the last, so a long quiet recording makes a large file.
`--div` trades resolution for size, and a pulse shorter than its step can fall between two samples. sigrok-cli decodes
a UART out of such a file in [`test_export.py`](../sw/tests/test_export.py).

[esclearn](20-LEARN.md) reads the same files and works out the protocol of a remote control from them.

## Driving it again

```sh
# in sw/
python -m esctape replay ../capture.json --pins 1 -o ../replay.json
python -m esctape replay ../trace.vcd --signals sda,scl --pins 0,1 --od 0,1 -o ../i2c.json
```

The input is a capture file, a VCD from any tool or a sigrok session. `--signals` picks up to eight one-bit signals of
a VCD, which become pins 0, 1 and so on, where the other two have their channels already. `--pins` is a list of the
pins to drive, not a mask, and `--od` of those that are open drain. The trace is converted to ticks of 25 MHz, or of
the clock given with `--clock`, so its edges keep their spacing in time. Records that change none of the chosen pins
are left out. The result is an assembled image of [`replay.asm`](../firmware/replay.asm) with the trace in its tape,
for `host.load(Image.from_json(text))`, not a capture file or a [bundle](16-BRING-UP.md#building-the-bundles).

A trace of more than 256 records or 2²⁴ ticks is refused when the image is built, and one that is too dense when it
runs, by the chip's admission rule: the context faults at the first edge it cannot place, instead of driving it late.
The simulator faults at the same edge, so a trace can be tried there first.

## Reading a bus as it runs

A recording has every edge. Two other units watch without driving a pin either, and keep less:

- **Packets.** The [line unit](19-LINE-UNIT.md#receiving) decodes the traffic between two other devices into bytes on
  the tape. [`spi_sniff.asm`](../firmware/spi_sniff.asm) logs each frame of an SPI controller, by the controller's own
  clock, and [`eth_rx.asm`](../firmware/eth_rx.asm) receives 10BASE-T frames and checks their CRC.
- **Timing.** The [bus monitor](22-BUS-MONITOR.md) holds up to four rules against every edge, such as a setup time or
  a longest pulse. [`i2c_timing.asm`](../firmware/i2c_timing.asm) reports each I²C interval that breaks one, with its
  length and its tick.

Each runs in a context of its own, so one bus can be recorded, decoded and checked at the same time, with separate
parts of the tape for the recording and the packets. They share the tape's port, and the capture comes last, so the
programs beside it cut into the bursts it can take. No other context of such an image can be
[reloaded](12-HOST-PROTOCOL.md#live-reload) during the run.

## Limits

- **One capture at a time**, of one bank, at one sample a tick. A pulse shorter than a tick can be missed.
- **A program that captures** [cannot have an understudy](13-TAPE-AND-DIGEST.md#limits) and is outside the
  non-interference proof.
- **Replay** drives pins of bank A, holds up to 256 records, the first being the levels it starts from, within 2²⁴
  ticks (0.67 s at 25 MHz, 0.34 s at 50), and needs 40 ticks for each, unpaired. Five may come a tick apart if as much
  time is left around them. A recording does not say which device drove a level, so replayed pins are driven
  throughout, or as open drain.
