# The protocol audit

In December 2026 we read each of our first 28 bus models again beside the published specification, limit by limit. AI
assistants helped with the reading, under the authors' supervision and review ([how AI was used](../29-AI-USE.md)). The
programs had passed those models, sigrok's decoders and, some of them, the FPGA bench. A limit that a model does not
know cannot fail, so the question was what the models had missed, and what a stricter model would then find.

Fifteen models were tightened, and most of the protocols turned out to have a faulty program. Each entry names the
edition and the clauses it used, what the model did not check, what was wrong in the program, and the fix. The entries
describe the programs as they stood in versions 3.4 to 3.4.2, and numbers such as program lengths and leads have
changed since. What checks each program today is in [the protocol tests](../31-PROTOCOLS.md#how-they-are-tested), and
the sources are in [the references](../09-REFERENCES.md#protocols).

| Protocol | What was found in the programs |
| --- | --- |
| [I2C](#i2c) | `i2c_eeprom` put its data out late and let go of a stretched clock too soon. An ESP32 later found that a floating pin made it lose a clock |
| [1-Wire](#1-wire) | `onewire` broke its table at every clock that is not a whole number of MHz |
| [WS2812](#ws2812) | All three programs met a table of 2013 that WorldSemi has replaced, and not the current one |
| [DMX512](#dmx512) | `dmx512_tx` was under a minimum at most clocks, because its durations were rounded down. [The other tables](#the-other-generated-tables) had the same fault in `midi_tx` and `dcc_tx`, at a few low clocks |
| [UART](#uart) | `uart_tx` could be more than 1% fast. `uart_rx` lost bytes inside V.14's basic range |
| [CAN](#can) | `can_rx` needed 5 to 11 idle bits between frames where three are legal. `can_tx` rounded its bit. `can_tx_lu` did not wait for the bus |
| [LIN](#lin) | `lin_tx` rounded its bit and could send a short delimiter. `lin_resp` missed legal headers |
| [CEC](#cec) | `cec` waited too long before a frame and missed the frame of the winner of an arbitration |
| [DALI](#dali) | `dali` took a frame that ended in a 0 too early |
| [PS/2](#ps2) | `ps2_device` did not listen while it sent |
| [Modbus](#modbus) | Both servers took incomplete frames |
| [Low-speed USB](#low-speed-usb) | `usb_hid` answered overlong tokens |
| [10BASE-T](#10base-t) | Both transmitters could let the link drop while they waited for the host |
| [USB Power Delivery](#usb-power-delivery) | `usbpd_tx` started its preamble wrongly and could omit the last edge |
| [MIL-STD-1553B](#mil-std-1553b) | `mil1553_rt` accepted an overlong sync and missed commands at the minimum gap |
| [SD card](#sd-card-in-spi-mode) | `sd_spi` missed the latest legal answer and could give up on a card that was still writing |
| [STM8 SWIM](#stm8-swim) | `swim_host` used the slow half-period where the fast one begins |
| [BiSS C](#biss-c) | `biss_c` skipped the INIT request |
| [JTAG](#jtag) | The assembler allowed half-periods at which the scan could fault |
| [DHT22](#dht22) | `dht22` could reject a valid answer at a fractional clock |
| [93C46](#93c46-microwire) | The fastest builds could read the bit before |
| [EM4100](#em4100) | A partial update from the host could stop the stream |
| [SPI flash](#spi-flash) | `spi_flash` could report success after a timeout |
| [AVR ISP](#avr-isp) | A second session sent its first command with RESET high |

A model judges a run while it goes and once more when it ends: a limit that has already been exceeded as the run stops
counts, such as a line held low too long or a driver left on, and so does a line left at a level other than the one
its bus rests at. `sw/tests/test_model_faults.py` plays each such model one faulty waveform beside the same waveform
without the fault. `sw/tests/test_firmware_faults.py` holds the faults found in programs that had passed their models,
each as the shortest run that shows it.

## I2C

Model: `escmodels.i2c`, the target that judges a controller; `escmodels.i2c_ctrl`, the controller that judges a
target; `escmodels.ssd1306`, a target with the same checks.

The specification is NXP's UM10204, rev. 7.0 of 1 October 2021, Table 11 (the model cited Table 10, which in this
revision is the I/O stages' table). Of the table's timing limits the models checked tLOW, tHIGH, tHD;STA, tSU;STA,
tSU;STO, tBUF and tSU;DAT, with the table's values. Two were missing:

- **fSCL.** The clock period was in the target's table of limits but nothing checked it, and Fast-mode's tLOW and
  tHIGH minimums (1.3 and 0.6 us) allow a 526 kHz clock. The target now checks it, from one SCL rise to the next
  within a transfer.
- **tVD;DAT and tVD;ACK**, the time from SCL falling to the transmitter's bit on SDA: 0.9 us in Fast-mode, 3.45 us in
  Standard-mode. The table's value is exactly tLOW(min) − tSU;DAT(min) − tr(max) (1.3 − 0.1 − 0.3 = 0.9 us; 4.7 − 0.25
  − 1.0 = 3.45 us): the latest a bit can come and still be set up, after the slowest legal rise, when the low is the
  shortest. Note [3] asks it only of a low that is not stretched, and note [4] says what a device that stretches owes
  instead: "it must output the next data bit to the SDA line tr(max) + tSU;DAT = 1000 + 250 = 1250 ns ... before the
  SCL line is released". Both are one rule, a bit on SDA tSU;DAT + tr(max) before SCL rises (400 ns Fast, 1,250 ns
  Standard), and both models now check it: the target model for every bit and ACK the controller drives (a controller
  that lengthens its own low is held to the same as one that stretches), and the controller model for every bit and
  ACK the target drives. The controller model now lets SCL go at the table's shortest low (1.32 us and 4.72 us, the
  high time making up a 390 kHz or 99.6 kHz clock), so a target that leaves the clock alone meets tVD exactly as the
  table states it.

Rise and fall times (tr, tf), capacitance and noise margins are the board's, not a program's, and stay outside a model
of ideal edges beyond the tr(max) above. The controller model's timings were fixed tick counts, so the rated-clock
tests at 33 and 50 MHz drove the eeprom with a clock faster than 400 kHz (harsher, so nothing was hidden); they are
now kept in real time at any tick.

Measured against the whole table, the six controller programs (`i2c_ctrl` in Fast and Standard mode, `combo_uart_i2c`,
`i2c_burst` in both its uses, and OLED Pong with and without its menu) meet every limit, the closest a 347 kHz clock,
tHD;STA 800 ns against 600 and tLOW 1,440 ns against 1,300; their late bits all come in lows they lengthened, set up
1,040 ns or more before SCL rises. `i2c_timing`, the chip's own monitor, rounds its limits down to whole ticks, so a
bus within its limits never reports and a violation under a tick may go unseen, as its source says.

**`i2c_eeprom` broke the table twice.** It put each bit of a read on SDA 26 ticks after SCL fell (the pin's
synchroniser, the 4-tick slot, three instructions and the 2-tick lead), 1.04 us at 25 MHz against Fast-mode's 0.9 us;
and the stretch it already made before every ACK let SCL go 320 ns after the ACK, short of note [4]'s 1,250 ns (400 ns
even in Fast-mode), so in Standard-mode an ACK 3.7 to 4.2 us after the fall, past the 3.45 us tVD;ACK, was not covered
by its stretch either.

It now holds SCL low while it puts each bit of a read out too, and every stretch lets SCL go 1,250 ns after the bit:
legal in either mode at any clock, at the cost of slower reads. Waiting for that release before it watches SCL again
(it cannot rise before then) keeps the program certified at every clock from 500 kHz to 50 MHz (lead 2 at 25 MHz, as
before). The model's own lows then made a third gap show. Cut to the table's 1.3 us (33 ticks at 25 MHz, 38 before),
they left the stretches and the ACK release, each up to 28 ticks after SCL fell, five ticks to spare, and the [pad
audit](../31-PROTOCOLS.md#slower-pins) failed at three ticks each way: the stretch reached the bus after the
controller had let SCL go.

The program now runs [paired](../14-FIRMWARE-GUIDE.md), so each answer comes within 18 ticks, and it passes the pad
audit up to seven ticks each way. The two recorded buses it stands in on, a Cypress FX2's boot and a Tektronix scope's
EEPROMs, still see every bit as recorded, its stretches hidden inside their own lows.

**An ESP32 found one more fault in it.** On the bench of 26 December 2026 the ESP32's own I2C controller read and
wrote the emulated memory while pins 0 and 1 carried nothing and floated: 205 of 8,250 transfers failed, at 400 kHz as
at 50 kHz. With those pins held, none of 24,373 did. The wait for SCL to fall compared all eight pins with its last
sample; when a pin it does not use had moved it took a second sample, and an SCL that fell between the two was lost.
The wait now tests SCL and SDA alone, every 10 ticks whatever the other pins do, and
`test_i2c_eeprom_ignores_the_other_pins` moves the other six at random. No other program compares whole samples.

The controller also has a measured mode (`I2C_KHZ=0`). The laptop derives its clock-low, clock-high and data-hold
values from the probe's address-byte results and certifies the assembled image. At 50 MHz the Fast-mode profile built
from the recorded SSD1306 measurements uses 88 ticks low, 30 high and 12 before changing SDA. The simulated open-drain
target delivered ACK and read-data edges as late as 900 ns after SCL fell without stretching. In the near-timeout test
it held SCL for up to 99.92 us after the controller released it and set up the new data 440 ns before releasing SCL.
Both transfers returned `0xA5` and ended with the controller's NACK. A longer stretch raised IRQ `0xEE` and the
controller released SCL and SDA. [Bench
procedure](../../fpga/tangprimer25k/README.md#measured-controller-and-a-target-at-the-timing-limits).

The Tang Primer 25K passed the late-data, stretch and timeout cases. With the target's SDA release adjusted for the
board, the analyser recorded an 880 ns maximum data-valid lag on the unstretched transfer and 420 ns minimum data
setup on the stretched transfer at 50 MS/s. Both captures decoded the full write and repeated-START read. [Bench
results](../../fpga/results/2026-12-11-i2c-measured/RUNLOG.md).

## 1-Wire

Model: `escmodels.onewire`: `OneWireDevice`, the device that judges the master program `onewire`; `OneWireMaster`, the
master that judges the device program `onewire_dev`.

The specification is Maxim's DS18B20 datasheet (19-7487, Rev 6 of July 2019, the current revision; its revision
history, back to 2007, records no change to the AC table), its AC electrical characteristics: tSLOT 60-120 us, tREC >=
1 us, tLOW0 60-120 us, tLOW1 1-15 us, tRDV 15 us, tRSTH and tRSTL >= 480 us, tPDHIGH 15-60 us, tPDLOW 60-240 us, and
the device sampling a write 15-60 us after the fall. The device model checked one thing, a low between 120 and 480 us;
the master model checked the presence pulse (added just before this audit, from the same table). Now:

- **The master's side**, in the device model: every low the master makes is a write 1 or read start (tLOW1 1-15 us), a
  write 0 (tLOW0 60-120 us) or a reset (480 us or more), so a low between 15 and 60 us, which a device may read either
  way, is reported; consecutive slots start 61 us apart or more (tSLOT and tREC) with the line high a microsecond or
  more between them; and a slot waits tRSTH, 480 us, after a reset.
- **tRDV**: the device model held its 0 for 30 us, twice what a DS18B20 promises, so a master sampling 20 us into the
  slot passed here and would misread a real sensor. It now holds it exactly 15 us.
- **The device's side**, in the master model: a 0 the device sends must stay on the line 15 us from the slot's start
  and end inside the slot's 60 us, and the device may pull the line low nowhere else, not in a write slot, which the
  master never reads back.

The device program `onewire_dev` meets all of it, at AN126's timing and at every datasheet minimum (with its fix from
just before the audit), and so does `onewire` at whole-MHz clocks. **`onewire` broke the table at every other clock**:
its times were multiples of a ticks-per-microsecond constant rounded down, which made the write 0 59.4 us at 33.333
MHz (under tLOW0's 60 us, inside the window where a device may sample) and, at 4.999 MHz, where the constant is 4
instead of 5, the reset 400 us, too short to be one: the device never answered and the read came back wrong, as it did
at 10.5 MHz (a 476 us reset). Each time is now its own constant, rounded toward its limit (the lows with a minimum up,
the sample down), so it holds at any clock: no violation and the right ROM at 4, 4.999, 10.5, 25, 33, 33.333, 49.999
and 50 MHz, the image unchanged at whole MHz, and the certificate unchanged (lead 4).

## SPI

Model: `escmodels.spi`: `SpiTarget`, the target that judges the controller programs `spi_ctrl`, `spi_tx` and the SPI
half of `combo_two_banks`; `SpiController`, the controller that judges the target program `spi_target` and drives
`spi_sniff`'s bus.

SPI has no specification with a timing table: the mode definitions say which edge samples and which shifts, and every
number comes from the part on the other end. So the target model now holds a controller to a named part's AC table,
with the two the programs' sources name. The default is Microchip's 25AA020A/25LC020A, DS20001833H (2003-2022), Table
1-2, in its 2.5 to 4.5 V band, the one a 3.3 V bus is in: this is the 256-byte 25xx memory `spi_target` imitates, and
a part `spi_ctrl` could drive. The other is Winbond's W25Q80DV, Revision H of 2 October 2015, section 9.6, for
`spi_tx`, which runs at line rate for listeners such as flash. (A 25xx has modes 0 and 3 only; the model holds modes 1
and 2 to the same numbers, from the mode's own sampling edge.) Of the table's limits on a controller, the model
checked one: MOSI set up 2 ticks before the sampling edge. That is a tick count rather than a time, 80 ns at 25 MHz
and 40 ns at 50 MHz, and the rated-clock tests never told the model their clock. Its docstring also promised a check,
no SCK edges while CS_n is high, that the code did not make (and a 25xx allows them, as tCLD and tCLE below say). It
now checks, in time from the bench's tick:

- **The clock**: fCLK (5 MHz, so a 200 ns period), tHI and tLO (100 ns each) inside a frame. For a 25xx those minimums
  already imply the period; for the W25Q80DV (104 MHz, 4 ns phases) they do not.
- **Chip select**: tCSS (100 ns from CS_n falling to the first SCK edge), tCSH (200 ns from the last edge to CS_n
  rising), tCSD (CS_n high for 50 ns), and tCLD and tCLE, an SCK edge while CS_n is high kept 50 ns from CS_n's rise
  before it and its fall after. `spi_ctrl` makes such edges before its first frame: it drives SCK low as it starts
  (the bench's undriven bus reads high until then), and in modes 2 and 3 high again for a CPOL of 1, 2.4 us or more
  before CS_n first falls.
- **Data**: tSU (20 ns before the sampling edge, and at least one tick so the sample is unambiguous) and tHD (40 ns
  after it), which the model did not check at all.

A unit test breaks each limit alone with an otherwise legal controller, and the model names it each time.

Measured against the 25xx table, with a decoder independent of the model, `spi_ctrl` meets every limit in all four
modes at 19.001 MHz (its clock floor), 25, 33, 33.333 and 50 MHz, and so does `combo_two_banks`. Its closest margins
are tCSS (1,040 ns against 100) and tSU (960 ns against 20); SCK at 500 kHz leaves room. `spi_tx` meets the W25Q80DV
table at every cell size and clock tried (2 to 4 ticks a cell, 25 to 50 MHz). At its default 2-tick cells it does not
meet a 3.3 V 25xx's: SCK at a quarter of the chip clock passes 5 MHz above a 20 MHz chip clock. This is a choice of
part, not a fault: for a 25xx at 3.3 V, the cell (half a bit) has to be 100 ns or more, so 3 ticks at 25 MHz, 4 at 40
MHz and 5 at 50 MHz.

`spi_target` is a target, so the table it would answer to is a 25xx's output side: tV, data valid at most 100 ns after
SCK falls. A target that polls its pins cannot meet that. Its bit reaches MISO 240 to 840 ns after the fall at the
rated 416 kHz, so it imitates a 25xx's commands, not its speed. Its source states its own limits instead: MISO set up
at least period - 51 ticks before each rising edge and held at least 36 ticks after it. The bus shows exactly those, 9
and 36 ticks at the rated 60-tick period. The controller model, though, checked only 2 ticks either side. The
every-phase test at the rated period now checks the source's own numbers, 72 runs with none reported; one tick more of
hold is reported. (They are a promise at the pins, which a round trip through pads and board spends, so the
co-simulation case, which the pad audit reruns with every pin delayed, keeps the controller's own need of 2 ticks.)
The falling-edge build's source gives no MISO bound, so modes 1 and 2 keep the model's 2 ticks; its bus shows 13 to 15
ticks of setup and 37 to 38 of hold at the rated 76-tick period.

## WS2812

Model: `escmodels.ws2812`: `Ws2812Decoder`, the LED chain that judges `ws2812`, `ws2812_gen` and `ws2812_lu`.

The model and all three programs cited WorldSemi's WS2812B table of 2013 (T0H 0.4, T1H 0.8, T0L 0.85 and T1L 0.45 us,
each ±150 ns; a bit of 1.25 us ±600 ns; RES above 50 us). That table has been superseded. WorldSemi's current
datasheets all carry the table of V5 (revision record to 23 March 2019): the WS2812B-V5W (document V6.1, July 2020)
and the WS2812B-V6 (V1.1, October 2025), both on world-semi.com. That table is T0H 220 to 380 ns, T1H, T0L and T1L
each 580 to 1,000 ns, and RES above 280 us. The two tables conflict: a 1's low is 300 to 600 ns in one and 580 to
1,000 ns in the other. All three programs met the 2013 table at every clock and broke the current one at every clock.
Their 0s were high for 400 to 420 ns, against 380, and their 1s low for 417 to 440 ns, against 580. `ws2812` also
latched after 80 us, against 280. The model let all of that through: it checked each high against the 2013 windows and
the bit period, but no low on its own, so a 0 with a 300 ns low passed. Its reset defaulted to 50 us. And at the end
of a run it counted the frame in hand whether or not the line had stayed low long enough to latch it.

The programs now meet the current table:

- **`ws2812` and `ws2812_gen`**: T0H 355, T0L 975 and T1L 605 ns, each rounded to the nearest tick on its own, with
  the bit and T1H (725 ns) following from them. Every limit is 25 ns away, more than half a tick at any clock either
  runs at. The table allows a 1 at exactly half the bit, but sigrok's `rgb_led_ws281x` reads a 1 only when its high is
  more than half the period. These programs keep T1H 29 ns or more over T1L, so the outside judge still reads them.
  Both latch after 300 us. `ws2812`'s clock floor falls from 23.791 to 22.052 MHz, where the 30-tick bit its loop
  needs starts, and its source's assert stays exact. Its certified lead rises from 5 to 10 ticks, `ws2812_gen`'s from
  5 to 6; both are measured exactly.
- **`ws2812_lu`**: four cells of 316 ns where it had three of 417. A 0 is high for one cell and a 1 for two, which
  leaves every limit 52 ns away. The line unit times a cell as P or P + 1 ticks, so a pulse is within a tick of its
  length, and its clock floor rises from 12 to 20 MHz, where a tick is 50 ns. Equal cells cannot put a 1 above half
  the bit inside the table. So sigrok's decoder reads its 1s as 0s, and after this change only the model
  judged its pulses. Since 29 December 2026 [a newer decoder](../31-PROTOCOLS.md#outside-decoders) reads it too.

The model holds either table (`table`, the current one by default). It now classes each high as a 0 or a 1, and checks
the low that follows against that code's window, unless it lasts RES. A low that is neither, longer than the code
allows and shorter than RES, is reported. A frame counts only once the line has been low for RES after it, so a run
that ends sooner shows the frame missing. Eight unit tests break one limit each (a long T0H, a short T1L, a long T0L,
a 50 us low inside a frame, a 200 us latch at the end and before a second frame, and the 2013 table on the current
waveform), and each is caught.

Measured with a decoder independent of the model, against the current table:

- `ws2812`: at 22.052, 22.053, 24.321, 25, 33, 33.333, 49.999 and 50 MHz;
- `ws2812_gen`: from 24.194 to 50 MHz;
- `ws2812_lu`: at 20, 20.001, 23.456, 25, 33.333, 40 and 50 MHz;
- all three co-simulation cases, on the simulator and on the RTL.

Every pulse is inside the table. The closest is `ws2812`'s T0L at its floor, 997.6 ns against 1,000. Every case also
passes the pad audit with each pin 3 ticks late both ways. Recordings of `ws2812_gen` also feed the protocol learner
([LEARN](../20-LEARN.md)), which still reads them as a pulse-width code, now from 8 MHz samples (the 320 and 640 ns
marks blur at 6 and 7 MHz). The serial reading it weighs against that code is now 9N2 at 3.125 Mbaud. The FPGA bench's
runs of the three programs are of the earlier images.

## DMX512

Model: `escmodels.dmx`: `DmxRx`, the receiver that judges `dmx512_tx`.

The specification is ANSI E1.11-2024 (25 April 2024, a full revision; ESTA lists the 2008 edition, which the model and
the program cited, as superseded). Its Table 6 is a transmitter's output, the same as 2008's: a bit time of 3.92 to
4.08 us, a BREAK of 92 us or more, a MARK AFTER BREAK of 12 us or more (and under a second), marks between slots and
before a break under a second, and break to break 1,204 us to a second. Table 7 is what a receiver must accept: the
same bit time, a break of 88 us up to a second (the maximum is new in 2024), an 8 us mark after break, and break to
break 1,196 us to 1.25 s. A packet carries at most 513 slots (the START Code and 512, clause 8.1), and a receiver that
finds a stop bit missing discards that slot and every later one of the packet (clause 9.1, new in 2024). The model
judged a transmitter by Table 7's minimums alone: it left Table 6's 92 and 12 us to each test, did not measure the bit
time at all, checked neither break to break nor the slot count, and a stop bit sampled low dropped the slot without a
report. It now holds a transmitter to Table 6 (`table`, with Table 7 for a receiver, with its break maximum). It takes
the bit time from every edge inside a slot, measured from its start bit, and checks break to break, the marks, the
slot count and the stop bits, discarding the rest of a packet after a framing error as 9.1 has a receiver do. Nine
unit tests each break one limit (and a 90 us break passes Table 7, as a receiver must take it, while a 1.1 s break
fails Table 7 and not Table 6), and every one is reported.

**`dmx512_tx` broke Table 6 at most clocks.** Its constants were divided down. The mark after break, 12 us exactly,
came out 11.97 us at 12.345, 24.999, 33.333 and 49.999 MHz, under its minimum. At 4.999 MHz the bit was 19 ticks, 3.8
us, under 3.92, and the receiver model read the wrong data. Now the mark after break rounds up, and the bit rounds to
the nearest tick. Since half a tick is more than 2% of a bit below 6.25 MHz, the table gained two asserts that keep
the bit inside 3.92 to 4.08 us: a build at a clock where no whole number of ticks fits (4.1 MHz) does not assemble,
and one where one does (4, 5.1 or 6.2 MHz) does. escgen's tables did not have asserts; they do now (`asserts`,
[protocols as data](../18-PROTOCOLS-AS-DATA.md)). The image is unchanged at 5 and 25 MHz, the certificate is
unchanged, and the program now meets every limit of Table 6 at 4.999, 5, 5.1, 12.345, 24.999, 25, 33.333, 49.999 and
50 MHz, measured with a decoder independent of the model. The co-simulation case (at 5 MHz) matches on the RTL and
passes the pad audit with every pin 3 ticks late. The older table now fails the model at 33.333 MHz.

## The other generated tables

`dmx512_tx` and `ws2812_gen` were not the only escgen tables that divided a duration down, so every table was read for
the same flaw. The infrared tables and `uart_tx_gen` round to the nearest tick and their sources give a nominal value
with no window. That leaves five tables whose durations round down and whose specifications give a window. Each was
checked at every kHz from the lowest clock it builds at to 50 MHz, each duration evaluated from the table's own
expressions:

- `midi_tx`: the MIDI 1.0 Electrical Specification Update (CA-033, 2014) replaces the Hardware section of the MIDI 1.0
  Detailed Specification 4.2. It still gives 31.25 (+/- 1%) Kbaud. The bit, divided down, made every clock that is not
  a multiple of 31.25 kHz fast, and below 3.125 MHz (a bit of 100 ticks) by more than 1%. The program certified from
  219 kHz. 1,351 clocks between 221 kHz and 3.062 MHz were outside the window, 13.8% fast at 249 kHz.
- `dcc_tx`: NMRA S-9.1 (16 June 2026), Table 2.1, has a transmitter send a 1 half bit of 55 to 61 us and a
  non-stretched 0 half bit of 95 to 123 us; 52 to 64 and 90 to 10,000 us are what a decoder accepts. The table cited
  the decoder's figures. Its 1 half bit, 58 us divided down, was under 55 us at 291, 292, 293 and 310 kHz (54.61 us at
  293 kHz).
- `wiegand_tx` (pulse 20 to 100 us, interval 200 us to 20 ms), `ws2801_tx` (latch of 500 us or more) and `ev1527_tx`
  met their limits at every clock they build at. The EV1527 datasheet gives no tolerance; the largest error from 350
  us is 7.8% at 31 kHz.

Both failing tables now round to the nearest tick, and asserts keep each duration inside its window. `midi_tx` builds
at 217 kHz (7 ticks, 31,000 baud). Its asserts refuse 576 clocks between there and 1.484 MHz where no whole number of
ticks is within 1%; above them every clock builds, 1.485 MHz exactly 1% slow (48 ticks) and 1.515 MHz exactly 1% fast.
`dcc_tx` certifies at every clock from 268 kHz, and no clock above that is refused. The images are unchanged at 25, 33
and 50 MHz and at the co-simulation's clocks (25 MHz for `midi_tx`, 4 MHz for `dcc_tx`). At 33.333 MHz `midi_tx`'s bit
is 1,067 ticks where it was 1,066; both are inside 1%. New unit tests run MIDI at 217, 1,515 and 1,516 kHz into a
receiver at the nominal rate, and check that 221 kHz and 1.484 MHz are refused. They also measure every DCC half bit
from the pin at 275, 291, 310 and 4,000 kHz against S-9.1's transmitter window rather than the decoder model's wider
one. An assert message with a semicolon was cut short by the assembler, which reads the rest as a comment. escgen now
refuses one.

## UART

Model: `escmodels.uart`: `UartRx`, which judges `uart_tx`, `uart_tx_gen`, `midi_tx` and `combo_uart_i2c`'s
transmitter, and `UartTx`, which drives `uart_rx`.

No single standard covers a UART. The timing of start-stop characters is in ITU-T V.14 (03/93, in force with its 1998
corrigendum). V.14 is written for converters up to 19,200 bit/s, but its limits are the only published ones for
start-stop timing. Section 3 has a sender's character rate within +1% to -2.5% of nominal (the basic range, preferred)
or +2.3% to -2.5% (extended). Section 4 has one start unit, the data units and a stop element of at least one unit,
with characters sent back to back or with any number of added stop elements between them. In 7.2, a receiver behind a
converter is given characters up to the overspeed limit with the stop element up to 12.5% short (basic) or 25%
(extended), and all start and data elements of one nominal length. (`uart_tx_gen` cited TIA-232-F for its character
format. TIA-232 covers the electrical interface only, so it now cites V.14.)

The receiver model sampled each bit at its centre and reported a missing stop bit, and nothing else. A sender 4% fast,
with uneven elements or a short stop element, passed if the centre samples happened to land. It now holds the sender
to V.14 (`table`, basic by default, or extended):

- the rate, from each character's last edge before the stop element, with the edges' quantisation allowed for;
- every edge at a whole number of elements;
- the stop element at least one element long before the next start.

`quantum` widens these by the capture's sample period for a recording replayed at a finer tick. `UartTx` gained
`stop_bits`, for the short stop elements of 7.2. Of nine unit tests, five each break one limit, and every one is
reported: 1.2% fast against basic, 3% fast against extended, 3% slow, a stop 25% short, and one edge 5 ticks late.
Four must pass: a nominal sender, 1.2% fast against extended, 2% slow, and no table. Every recording of a real sender
passes the basic range: the STM32 at all eleven rates from 1,200 to 921,600 baud (measured rates -1.1% to +0.7% where
the capture resolves them), and the MTK3339 GPS module after the capture's first 31 ms. Those 31 ms, where the capture
starts mid-character and the model has not yet found the framing, hold its only violations and its two framing errors.

**`uart_tx` could be more than 1% fast.** Its bit was the nearest whole tick. Below 50 ticks per bit the nearest tick
can be more than 1% short: at 115,200 baud, 532 clocks between the escert floor (2,247 kHz) and 5.702 MHz; at 9,600,
460,800 and 921,600 baud, 41, 2,140 and 4,282 clocks. V.14's range is uneven, 1% fast but 2.5% slow, so the bit is now
the nearest tick unless that is more than 1% fast, and then one tick longer, the fewest ticks no more than 1% fast.
That is inside the range from 29 ticks per bit. Below that, two asserts refuse a clock where no whole number of ticks
fits (at 115,200 baud, 139 clocks between 2,247 kHz and 3.144 MHz). The image is unchanged wherever the nearest tick
was inside the range, including 25, 33 and 50 MHz at 115,200 baud. Measured from the pin with a decoder independent of
the model, every character is inside the basic range at the floor and at the clocks that failed, at all four rates.
Every edge is at a whole number of elements and every stop element is a full element. `uart_tx_gen` has the same rule
and asserts, and regenerates unchanged at 25 MHz. Its test of a late table now drops the asserts, which would
otherwise refuse the table before escert sees it.

**`uart_rx` lost bytes inside V.14's basic range.** The audit drove it with an independent sender at the range's
corners: 1% fast with the stop element 12.5% short, 2.5% slow, and nominal. Each corner was run at every gap from back
to back to 5 idle bits in eighths of a bit, from four start phases. At its floor of 28 ticks per bit it lost bytes
from an exact sender 1.9 to 2.9 idle bits apart (the band its header stated), lost bytes sent back to back by a fast
sender, and lost bytes from a slow one. A higher floor did not cure it. At each tick count from 48 to 54, at the clock
where its own bit rounds 0.49 tick long, a fast sender's bytes 2.4 to 2.6 idle bits apart were still lost. There were
two causes:

- After a byte, the program watched the line for 2.5 bits and then spent four instructions (16 ticks) pushing the byte
  and waiting again. A start edge in those ticks was seen up to 16 ticks late, and a fast sender's samples then fell
  off the end of its bits.
- Each sample was one rounded bit after the last, so the rounding added up: at the stop bit it was up to 4.75 ticks
  off, enough to miss a slow sender's stop element.

The program is rewritten. It checks and pushes each byte straight after its stop bit (GETI, JZ, PUSH) and watches the
line again in the fourth slot after the stop's sample, so no gap between bytes is seen late. The only slots left
unwatched are two at the idle wait's timeout, every 0.67 s. Each sample is at its own nearest tick from the start
edge, (k + 1.5) bits, so no rounding error builds up. The stop bit is sampled an eighth of a bit early: a fast
sender's shortened stop element ends 0.28 bits after its centre, and the next start edge may come at once. A slow
sender's stop element starts 0.27 bits before the centre. The program is 40 words, 4 fewer than before.

Swept the same way, with the idle wait's timeout cut to 3 bits so the longer gaps also cross it, the program reads
every gap at the three corners from 30 ticks per bit. That holds at both worst clocks of each tick count run (the
ideal bit 0.49 tick over and under the whole number): every tick count from 30 to 32 and from 65 to 79, and 40, 48,
56, 80, 88, 96, 112, 150 and 217. The back-to-back fast corner, the closest case, was run again from 29 to 36 ticks
with the unit tests' sender, started at 32 phases a quarter tick apart, with two data sets. At 29 ticks, at the clock
where the bit rounds 0.49 tick long (3,284 kHz), one data set lost bytes at every phase. The audit's own sender had
passed 29 with the other set, even at gaps in sixteenths of a bit. From 30 every phase passed. The floor is now 30
ticks per bit (3,399 kHz at 115,200 baud, from 3,168). escert certifies the program from 20 ticks per bit, so the
floor comes from V.14, not from timing.

V.14's extended range (2.3% fast, the stop element 25% short) is read at every gap from 71 ticks per bit. From 65 to
70 it fails at one worst clock of 66, 67, 69 and 70, and at every count run below 65 bytes sent back to back are lost.
The next start edge comes 0.155 bits after the stop's sample and is seen a few ticks late, and that byte's short stop
element has ended by its own sample. The header states this limit. New unit tests run the three corners at both worst
clocks of the floor and the extended range at 71 ticks. Their negative controls check that bytes sent back to back are
lost at 29 ticks (the assert lowered to build it) and at 69 in the extended range.

## CAN

Models, in `escmodels.can`: `CanBus`, the receiving node that judges `can_tx` and `can_tx_lu`; `CanSource`, the nodes
that drive `can_rx`; and `CanNode`, a node that also sends, for a bus that `can_tx_lu` shares.

The model and the programs cited ISO 11898-1, with no edition, for the CRC-15 polynomial only. The current standard is
ISO 11898-1:2024 (third edition, May 2024). It is sold, and the audit did not read it, so anything it changed is not
covered here. The audit reads Bosch's CAN Specification 2.0 (September 1991), part B, which covers both frame formats,
and for the oscillator tolerance a bit timing allows, Hartwich and Bassemir, "The Configuration of the CAN Bit Timing"
(Bosch, 6th iCC, 1999). The limits:

- Part B 3.2.5: after a frame, three recessive bits of intermission, in which no node may start a frame. A frame
  pending meanwhile "is started in the first bit following INTERMISSION", and a dominant bit sampled in the third bit
  is taken as a start of frame. One in the first or second is an overload condition (3.2.4).
- Part B 10: a bit of SYNC_SEG, PROP_SEG, PHASE_SEG1 and PHASE_SEG2, 8 to 25 time quanta, sampled at the end of
  PHASE_SEG1. A recessive-to-dominant edge in bus idle is a hard synchronisation. The others resynchronise, at most
  once a bit and only after a recessive sample, by lengthening PHASE_SEG1 or shortening PHASE_SEG2 by the edge's phase
  error or the jump width (1 to min(4, PHASE_SEG1)), whichever is less. Bosch fixes one bit time outright, for SLIO
  devices: 1 + 1 + 4 + 4 quanta.
- Part B 9: an oscillator tolerance of at most 1.58%, and "the chip of the CAN network with the highest requirement
  for its oscillator accuracy determines the oscillator accuracy which is required from all the other nodes."
- Hartwich and Bassemir, section 4: a bit timing allows df <= min(PHASE_SEG1, PHASE_SEG2) / (2 (13 bit - PHASE_SEG2))
  and df <= SJW / (20 bit). The SLIO timing with a jump width of 4 gives the largest, 4 / 252 = 1.587%: Bosch's 1.58%.

The receiver model had four faults:

- It waited 11 recessive bits after every frame before it took a start of frame. Eleven is for bus integration only,
  at start-up. A frame sent at three bits of intermission, or at six, was dropped with nothing reported.
- It sampled at the tick equal to the start of frame plus a whole number of bits, so a fractional bit never matched:
  at 43.5 ticks a bit it read no frame at all. Every caller passed a whole number, so this never showed.
- It never resynchronised: every sample was placed from the start of frame.
- It never measured the sender's rate.

It now keeps a bit clock as part B 10 defines it, with the SLIO timing and a jump width of 4 by default, and
resynchronises by Bosch's rules. After a frame it counts three bits of intermission: a dominant bit in the first or
second is reported, and one in the third starts a frame. After that the bus is idle. Eleven recessive bits are needed
only before the first frame and after a stuff error, counted from the last dominant bit. The sender's rate comes from
its last recessive-to-dominant edge before the ACK slot, against that edge's bit count. It is reported in each frame
and is a violation beyond the timing's df (1.587% by default). A sender's rounding counts against the same budget as
its crystal, so this is the most a perfect crystal could leave.

Of the model's new unit tests, one sends two frames at 0 to 6 bits of intermission at 43.5 ticks a bit: both are read
at 2 bits or more, and the sender is reported at 0 and 1. One runs a sender 1.5% fast and slow, inside the tolerance:
both frames are read and the rate is measured within 0.05%. Its control switches resynchronisation off, and the frames
are lost. One runs senders 2.5% off, which are reported. The old model, run on the same two frames, dropped the second
at 3 and 6 bits.

**`can_rx` needed 5 to 11 idle bits between frames.** After a reception it computed the frame's length from the DLC,
had the line unit's CRC engine run over the frame, and only then re-armed, up to about 240 ticks after the reception
ended (its header). Measured with a nominal sender, the fewest idle bits it caught every frame at were 5 at 500 kbit/s
and 11 at 1 Mbit/s at 25 MHz, and 7 at 250 kbit/s at 10 MHz. At 250 kbit/s and three bits it lost frames at each bit
length tried from 52 to 72 ticks. The fix comes from the line unit itself: every bit a reception stores also goes
through the CRC register, which was 0 at the end of the CRC field of a good frame. At the end of a reception the
register therefore holds the CRC of the bits stored after the CRC field, and those are fixed. The CRC delimiter, ACK
slot, ACK delimiter and end of frame are not stuffed (part B 3.2.1), but the line unit destuffs through them and stops
at the first violation. With the ACK slot dominant the tail is 1011111 (the fifth end-of-frame bit is the violation).
Without, it is 1 to 6 recessive bits. So the program re-arms first, into the other of two buffers, and then compares
the register with a table of eight values, one per tail length. The table is indexed by the bits stored less the
frame's length from SOF to the CRC field. At 25 MHz it reads every frame back to back at three bits of intermission at
125, 250, 500 and 1,000 kbit/s, from senders at nominal, 1% and 1.58% fast and slow, with no CRC error. At 250 kbit/s
it does so from 11 ticks a bit. At 10, one frame from the sender 1.58% fast comes out as a CRC error. An assert keeps
the bit at 12 ticks or more, a tick of margin. It is 178 words (179 before). All CAN tests pass, among them the real
MCP2515 recordings (125 kbit/s, 25% and 100% bus load) and the comparison with sigrok's decoder, and on the RTL it
matches the simulator, passes the pad audit up to 3 ticks each way, and passes its judge, whose control still fails.
New unit tests run 500 kbit/s and 1 Mbit/s at three bits from senders 1.58% fast and slow, and the floor at 12 ticks
with the assert refusing 11. The old program fails both at 1 Mbit/s and at 500 kbit/s.

**`can_tx`'s bit was one rounded length.** Its bit was the nearest whole tick, the same for every bit, so its rate was
off by the rounding. The worst was at its escert floor, 10.875 MHz, where 43.5 ticks rounded to 44: bits 1.15% long,
the sender 1.14% slow. That is most of the 1.58% part B 9 allows a node, and a crystal must share what is left. A
second pass after composing now carries the bit time's fraction from bit to bit and marks each bit that needs one more
tick, so bit k ends at the nearest tick to (k + 1) bit times from the start of frame. The play loop adds the tick with
a constant `ADDT 1` under the mark, because escert cannot bound a wait read from tape. Measured from TXD at twelve
clocks from 10.875 to 50 MHz, every edge is on the nearest tick to its place (1 tick off only where the bit is exactly
half a tick over, and ties round the other way), and the rate over a frame is within 0.023% of 250 kbit/s. escert
certifies the program from 8.75 MHz, where it was 10.875, with the same lead of 3. It is 190 words (157 before). A new
test measures the rate with the bus model at five clocks, among them 10.875 MHz (43.5-tick bits) and the floor, and
holds it within 0.05%. The old program fails it, 1.14% slow at 10.875 MHz and 0.99% at 12.376. On the RTL, with the
new model, it matches the simulator, the pad audit passes up to 3 ticks each way, and its judge passes with the
control failing.

`can_tx_lu` needed nothing. The line unit's bit period carries a fraction (1/256 tick), and measured from TXD at seven
clocks and rates the rate is within 0.03%. After losing arbitration it waits 11 recessive bits before sending again.
Counted from the other frame's ACK slot, that is the ACK delimiter, seven bits of end of frame and three of
intermission, which ends exactly where part B 3.2.5 lets a pending frame start. It matches the simulator on the RTL
with the new model.

**`can_tx_lu` did not wait for the bus.** Preparing a bench test with a second sender on 27 December 2026 showed that
it sent a frame as soon as the host had delivered it, whatever was on the bus. After a lost arbitration it did wait,
but from the time it looked and not from the end of the other frame. Every test until then had left it alone on the
bus. With one other node halfway through a frame, it destroyed that frame in 7 of 10 trials.

It now waits before every frame until RXD has been recessive for 11 bit times, which is the end of the other frame and
the intermission, counted from RXD's last edge. Its frame starts 0 to 3 ticks after that, in the bit in which another
waiting node starts, and the identifiers decide. A start by another node in the last 19 ticks before its own comes too
late to be seen. With the other node's start moved a tick at a time from 60 ticks before the chip's to 39 after, and
200 ns of transceiver delay, three of the 100 places collided at 1 Mbit/s: the chip sent its frame again or told the
host that nobody had acknowledged it. At 250 kbit/s none did. `CanNode` sends, arbitrates, acknowledges and signals
errors as part B 3.1, 3.2 and 6 define, and `test_can_lu.py` runs it against the program with and without pauses at
250, 500 and 1,000 kbit/s. The program is 67 words (63 before) and CHECKED at the same clocks.

**28 December, `can_tx_lu` again.** On a wire shared with an ESP32 and a third node it reported frames as acknowledged
that no node had accepted. Part B 5 makes a message valid for its sender "if there is no error until the end of END OF
FRAME". The program looked at the ACK slot alone, where an error flag for a fault in the CRC delimiter is dominant
too, and a flag for a CRC error comes only after the ACK delimiter (part B 7.2). It now reads the delimiter, watches
RXD to the last bit of the end of frame and sends the frame again after a flag, acknowledged or not. `test_can_lu.py`
places a flag at five offsets, two of them also without an acknowledgement, and the earlier program fails all seven.
73 words, CHECKED at the same clocks.

## LIN

Model: `escmodels.lin`: `LinReceiver`, which reads every frame on the bus as a responder sees it and judges `lin_tx`
and `lin_resp`'s responses; `LinCommander`, which sends the headers `lin_resp` answers.

The model and both programs cited LIN 2.2A as quoted by other sources. The current standard is ISO 17987-3:2025
(second edition, July 2025). It is sold, and the audit did not read it, so anything it changed is not covered here.
The audit reads the LIN Consortium's LIN Specification Package, Revision 2.2A (31 December 2010). CAN in Automation's
LIN page names this revision, but its link was empty, so the copy read is the one NXP's community site hosts. The
limits:

- 2.3.1.1: a break of at least 13 nominal bit times dominant, then a delimiter of at least one nominal bit time. A
  responder takes a break from 11 of its own bit times.
- 2.3.1.2: a responder "shall always be able to detect the break/sync field sequence, even if it expects a byte
  field".
- 2.3.2: the header takes at most 1.4 × 34 = 47.6 nominal bits, from the break's fall to the end of the identifier's
  stop bit, and the response at most 1.4 × 10 (N + 1). Spaces between bytes may be any length that keeps to these, and
  a receiver accepts the frame up to the next break.
- 6.3: the commander's bit rate within 0.5% of nominal, and a responder that does not synchronise to the sync byte
  within 1.5%. Each is a sum that includes "inaccuracy of setting the bit rate (systematic failure due to granularity
  of the configurable bit rate)" as well as the clock's stability. LIN runs at 1 to 20 kbit/s.
- 6.4.3: a byte is synchronised on its start edge to tBFS, at most 2/16 of a bit. Each data bit is sampled between
  7/16 and 10/16 − tBFS of it.

The receiver model had four faults:

- It ended a frame after 4 bit times of quiet, so a legal frame with a longer space was cut short and reported as a
  bad frame.
- It checked neither the header's nor the response's maximum.
- It never measured a bit rate.
- It allowed the break and the delimiter a tick short of their nominal lengths.

It now reads a frame's bytes up to the next break; a byte with a dominant stop bit ends the frame there, and the scan
goes on from its edge, which may be a break. It checks both maxima. It measures the commander's rate as 6.4.2 does,
between the sync byte's falling edges 8 bits apart. It measures the response's rate from each response byte's start
edge to its last falling edge. Each rate allows for the tick's quantisation: 0.5% for the commander, and
`response_tol` for the response, 0.5% by default (the commander publishes) and 1.5% for a responder. `LinCommander`
rounded its break and delimiter to the nearest tick, so they could be short too; it now rounds them up, and it gained
a delimiter length and a space before the identifier.

Of eight new model tests, one reads a frame with a 10-bit space before the identifier and 5-bit spaces in its
response, inside both maxima. Six each break one limit, and each is reported: a header over 47.6 bits, a response over
its maximum, a break of 12.9 bits, a delimiter of 0.95, and a commander and a publisher each 0.7% off. One holds a
responder to its 1.5%, passing a response 1.4% fast and reporting one 1.7% fast. The old model ended the first of
those frames early and missed both rates.

**`lin_tx`'s bit was one rounded length, and its delimiter could be short.** Every bit was the nearest whole tick, so
the rate was off by the rounding. escert certified the program from 279 kHz, a 14.5-tick bit at 19,200 baud. At 298
kHz its bits were 3.1% long, and at 699 clocks between 280 and 1,872 kHz they were 0.5% or more off, all of a
commander's budget before its crystal. At 9,600, 2,400 and 20,000 baud the band scales with the rate. The delimiter
was one rounded bit, short of one nominal bit at 24,340 of the 49,721 clocks from the floor to 50 MHz, by under half a
tick. The program now carries the bit's fraction in a register (1/32768 tick) and adds one tick when it carries, so
every bit ends at the nearest tick to its place from the sync byte's start. The delimiter is rounded up, and two
asserts keep the rate inside LIN's 1 to 20 kbit/s. Measured from the pin at eight clocks from 653 kHz to 50 MHz, every
edge is within half a tick of its place, every delimiter is at least one nominal bit and every break at least 13. The
per-bit carry costs instructions, so escert now certifies the program from 653 kHz (34 ticks a bit), up from 279.
Below 1,872 kHz the old program's rate was outside LIN's limit at many clocks anyway. It is 120 words (104 before),
with the same lead of 9. A new test runs it at five clocks from the floor with the new model and checks every edge
against its place; the old program fails it on its delimiter at all three clocks tried.

**`lin_resp` missed legal headers, and at its floor sampled the identifier late.** Three faults:

- It waited 14 bits for the sync byte after the break and 3 bits for the identifier after the sync byte. A legal
  header may have a 14.6-bit delimiter or a 13.6-bit space there. Measured at 1.335 and 25 MHz, a header with either,
  or with a space of only 4.5 bits, was not answered.
- A break where it expected a byte read as a framing error. It then waited for the bus to go recessive, so it missed
  the break and the header after it.
- After the sync byte's stop sample it ran ten instructions, about 40 ticks, before it started waiting for the
  identifier's start edge. At its escert floor (1.335 MHz, 70-tick bits) a back-to-back start edge comes 35 ticks
  after that sample, so the wait began after the edge. Measured over eight start phases from a nominal commander, it
  placed that edge 1.4 to 2.1/16 of a bit late and sampled up to 11.0/16. From a commander 0.5% fast it placed it
  3.2/16 late and sampled up to 12.8/16, against LIN's 2/16 and 10/16 − tBFS. From 2 MHz up the instructions fitted.

The program now takes RDTIME straight after each WAITP that sees a start edge. Its byte routine returns at the stop
bit's sample, so the caller is waiting for the next start edge within four slots and checks the sync byte afterwards.
Both waits are 15 bits. A dominant stop bit with the bus still dominant 11 bits after the byte's start edge is taken
as a break, and the program goes on to wait for its end. At the floor, from a nominal commander, both bytes' start
edges are now placed −0.46 to +0.23/16 from the true edge, and every sample falls at 7.70 to 9.15/16. Every header at
the limits above is answered, and so is the header after a break that cuts the identifier. escert's floor is unchanged
at 1.335 MHz, with the same lead of 13. It is 196 words (185 before). Its response's bit is still the nearest whole
tick, at most 0.72% off at the floor. That counts against a responder's 1.5%, which 6.3 says includes the bit rate's
granularity, and leaves 0.78% for the crystal.

New tests run the longest headers at the floor and 25 MHz, a break 0 and 2 bits after the sync byte, and the sample
window at the floor over eight phases. The old program fails each of them.

Every LIN test passes, among them the rated-clock checks and the sigrok `lin` decoder comparisons. On the RTL both
programs match the simulator with the new model, pass the pad audit up to 3 ticks each way, and `lin_tx`'s judge
passes with its control failing.

## CEC

Model: `escmodels.cec`: `CecDevice`, a device on the bus that follows every frame, acknowledges its own, and sends
frames as an initiator; it judges `cec` both ways.

The model and the program cited the Linux kernel's software CEC driver (`cec-pin.c`) for their timing. The CEC text of
HDMI 1.4b, its Supplement 1, is given to adopters or on an emailed request, and HDMI 2.1b, the current specification,
is for adopters and relies on it. The audit did not read either, so anything they changed is not covered here. The
audit reads the HDMI Specification 1.3 (22 June 2006), Supplement 1, Consumer Electronics Control. The limits:

- 5.2.1: a start bit low 3.7 ms (3.5 to 3.9) of 4.5 ms (4.3 to 4.7).
- 5.2.2: a data bit of 2.4 ms, the next starting 2.05 to 2.75 ms after its falling edge. A 1 rises 0.4 to 0.8 ms after
  the fall and a 0 1.3 to 1.7 ms; the safe sample is 0.85 to 1.25 ms. A follower acknowledging holds the ACK bit low
  until 1.3 to 1.7 ms.
- 7.1: a frame is retransmitted, up to 5 times, if it is not acknowledged, if a broadcast is refused, or if the
  initiator sees the line low while it sends a 1 outside the ACK bit.
- 7.4: a period between falling edges under 2.05 ms (the start bit's aside) is a line error. A follower notifies it by
  holding the line low 1.4 to 1.6 nominal bit periods (3.36 to 3.84 ms), and the initiator stops.
- 9: arbitration runs to the end of the initiator address. An initiator that sends a 1 there and sees a 0 has lost,
  and "shall stop transmitting and become a follower".
- 9.1, Table 4: before a frame the line is inactive for a signal free time, counted from the start of the previous
  frame's final bit: at least 7 and under 10 bit periods for the present initiator's next frame, at least 5 and under
  7 for a new initiator, at least 3 and under 5 after an unsuccessful attempt. A frame that ends in an error
  notification has no final bit, so the model counts from the notification's end, where the line becomes inactive.

The model had four faults:

- It checked no signal free time. Its own frames waited 5 bit periods counted from the line's release, also after its
  own frame, where the table asks for 7.
- It took any 1 sent and a 0 seen as lost arbitration, also after the initiator address, where it is an error.
- It neither notified a line error nor knew a notification: a 3.6 ms low read as a bad bit.
- It did not count retransmissions.

It now checks every frame's free time against Table 4 from the previous frame's final bit (a retry only when the same
initiator sends the same header after a failure; for a retry it checks the upper bound too, since the frame was
pending throughout, while for the others it cannot tell when the frame became pending). It reports an initiator that
sends a frame more than 5 times after a failure. As a follower it notifies a line error with a 3.6 ms low unless
`notify_errors` is off, and takes a low of 3.36 to 3.84 ms as a notification. A line error with no notification after
it, with every follower's notification off, is reported. As an initiator it waits 7 bit periods after its own frame
and 5 otherwise, tells lost arbitration from an error by the bit, and retries after an error, a refusal or no
acknowledgement at 3.

Four new model tests: a new initiator 3 bit periods after a frame is reported and 5.5 is not; 6 retransmissions are
reported and 5 are not; a device that loses at its second bit reports "lost", while one that meets a notification in
its second block reports an error, retries and is acknowledged; and a short period is notified with a 3.6 ms low, or,
with notification off, reported as notified by nobody. The old model reports none of these.

**`cec` waited too long before a frame, missed the winner's frame, and notified no line error.** Measured against the
model's Table 4 from a script that reads the bus on its own:

- Before a frame the host loaded, the program counted the free time again from the moment it was loaded. Its next
  frame after its own came 13.08 bit periods after the final bit's start, over the table's 10, and a frame after
  another device's 10.7, over 7.
- Having lost arbitration, it stopped and waited for a free bus, so it neither received the frame that won nor
  acknowledged it. A TV's frame to the chip that beat the chip's own was refused.
- It dropped a frame with a short bit period and notified nobody.
- After another follower's notification it waited the 5 bit periods of a new initiator before retrying (the model
  measures 5.01 from the notification's end, where the table asks under 5).

The program now notes when a host word came while the bus was free, and keeps the free time counted so far if the
frame is loaded within 1 ms: a start bit is low at least 3.5 ms, so no frame can have passed unseen. Its next frame
after its own now comes at 7.68 bit periods, after another device's at 5.7, a retry at 3.63, all inside the table. On
losing arbitration it carries on as a follower from that bit, with the header bits it has already sent as the bits
received, and acknowledges the frame if it is to its own address: the TV's frame is now acknowledged and reported to
the host. As a follower it notifies an early falling edge after its sample point with a 3.61 ms low, timed from the
edge as seen, and then waits for a free bus. As an initiator, a 0 seen for a 1 after the initiator address, such as
another follower's notification, is a failed attempt, retried at 3. The host's report 0x40000001 now means not
acknowledged or disturbed. The bit routine was reshaped so that the program's own events have provably left the queue
before a notification is queued (escert proves each event is queued after the ones before it).

One gap remains: an early edge between a 1's rise and its 1.05 ms sample reads as a 0 and is not notified. The program
waits on that sample, and a notification queued before it would come out of order; the frame goes on, and the header
byte or the checksum the host reads is wrong. It is 252 words (233 before), close to the 256-word page; escert
certifies it with the same lead of 4. New tests: the initiator's next frame at 7 to 10 bit periods, a new initiator at
5 to 7, the loser of arbitration receiving and acknowledging the winner, a notified line error after bit 5 (1.5 ms)
and bit 9 (1.8 ms), and a retry after a TV's notification at 3 to 5. The old program fails each of them. Every CEC
test passes, among them the rated-clock checks, the recording of a Sony TV and a Denon amplifier read block for block
as the model reads it, and the mutant bench. On the RTL, with the new model, it matches the simulator, passes the pad
audit up to 3 ticks each way, and its judge passes with the control failing.

## DALI

Model: `escmodels.dali`: `DaliController`, the application controller that sends forward frames to `dali` and judges
its backward frames.

The model and the program cited Microchip's DALI pages for the format and the settling time. The current standard is
IEC 62386-101:2022 (third edition). It is sold, its free preview stops before clause 8, where the timing is, and no
earlier edition is free, so the audit did not read the standard at all. It reads the second edition's tables as
Renesas reproduces them, with their numbers and their table numbers: application note R01AN5396 (RX65N, November 2022,
after edition 2.1) for the transmitter and its settling times, and R01AN4653 (RL78/G13, September 2019, after edition
2.0) for the receiver. Anything the third edition changed is not covered here, and neither is IEC 62386-102, which
defines the commands (also sold). The limits:

- Single-master transmitter bit timing (R01AN5396 Table 17), which a control gear's backward frame is also held to: a
  half bit 366.7 to 466.7 us, a double half bit 733.3 to 933.3 us, and a stop condition of at least 2,450 us.
- Settling time (Table 18): a backward frame starts 5.5 to 10.5 ms after the forward frame, counted from "the start of
  stop condition measurement", the forward frame's last edge. For a frame that ends in a 1 that is its mid-bit edge,
  half a bit before the frame ends.
- Receiver bit timing (R01AN4653, after edition 2.0 Tables 18 and 19): a half bit 333.3 to 500 us and a double half
  bit 666.7 to 1,000 us. Counted from the start of a logical bit, 750 to 1,400 us is a bit timing violation; counted
  from an edge inside one, 1,200 to 1,400 us. A stop condition from 2,400 us. Between these are grey areas a receiver
  may read either way.

The model had three faults:

- It counted the settling time from the end of the forward frame's last bit, so for a frame ending in a 1 it measured
  0.42 ms short. An answer 10.7 ms after 0x0191's last edge passed.
- It judged the backward frame on a grid of 0.1 Te from its first edge, which is not the table's limit: the table
  bounds each interval, not the drift. A gear 11% slow or fast, inside the table, was reported, and with its samples
  placed on the nominal grid the byte was read wrong (0x55 as 0x2A or 0x53).
- It could send only at a uniform rate, so the gear's receiver was never driven at the table's corners.

It now counts the settling time from the last edge, decodes the backward frame from its edges, and checks every
interval against the transmitter's half and double half bit. A new option, `halves_us`, sets each half bit the
controller sends. Twelve new model tests, from a stand-in gear: half bits of 370 and 463 us are decoded and pass; 360
and 470 us, and double half bits of 730 and 940 us, are reported; answers 10.4 and 5.6 ms after a 1's mid-bit edge
pass, and 10.7 after it, and 10.7 and 5.4 after a 0's end, are reported. The old model read both legal gears' byte
wrong and reported them, passed the answer 10.7 ms after a 1's mid-bit edge, and measured every answer after a 1 0.42
ms short.

**`dali` took a frame ending in a 0 too early.** It timed the stop condition from the last mid-bit edge: 4.25 Te of
quiet from there. For a frame ending in a 1 that is 1.77 ms of the line high, inside the grey area. For a frame ending
in a 0 the line rises one Te later, so it was 1.35 ms, inside the 750 to 1,400 us violation band: a falling edge 1.36
or 1.39 ms after such a frame left it taken, where the receiver table makes it a bit timing violation. The program now
finds the frame's last edge (the mid-bit edge of a final 1, the rise that ends a final 0) and takes the frame only
after 1.9 ms high from it, the middle of the grey area. It answers 7.5 ms after that edge, where before it answered
7.5 ms after the end of the last bit (7.92 ms after the last edge of a frame ending in a 1). It follows every interval
the receiver table allows: measured with every half bit at 333.3 us, at 500, alternating, and drawn at random from
that range, it reads every frame and answers every query. Its backward frame's half bits are 416.8 us at 2.5 MHz. It
is 147 words (145 before), and escert certifies it with the same lead of 13. New tests drive the script's frames at
the four receiver corners and send a falling edge 1.2, 1.38 and 2.45 ms after frames ending in a 0 and a 1. The old
program fails the 1.38 ms case after a 0; it already met the corners, so those tests add coverage, not a fault found.
Every DALI test passes, among them the rated-clock checks, the Rako controller recording, the learner's DALI frames
and the mutant bench. On the RTL, with the new model, it matches the simulator, passes the pad audit up to 3 ticks
each way, and its judge passes with the control failing.

## PS/2

Model: `escmodels.ps2`: `Ps2Host`, the host that judges `ps2_device`.

The model cited "IBM PS/2 technical reference" with no edition, and Adam Chapweske's PS/2 notes for the 50 us of idle
before a frame and the limits on each DATA change. PS/2 never had a standard beyond IBM's own references, so the audit
reads their last editions, the ones `ps2_host` and its keyboard model were written from in the held-out round: the
Personal System/2 Hardware Interface Technical Reference, Common Interfaces (84F9735, October 1990, whose
Keyboard/Auxiliary Device Controller pages are dated September 1991), System Receiving Data and Figure 8, and
Keyboards (101- and 102-Key) (October 1990), Data Output and Data Input. The limits:

- Figure 8, device to host: T1, a DATA change to the CLK fall that samples it, 5 to 25 us, drawn for the start bit as
  for every other; T2, a CLK rise to the next DATA change, 5 us to T4 - 5; T3 and T4, CLK low and high, 30 to 50 us
  each. T5: the host may inhibit up to 50 us after clock 11, drawn from its rising edge, and still stop the next byte,
  so a device begins a frame only after 50 us of CLK high.
- System Receiving Data, steps 3 and 4: while it sends, the device looks at CLK "at intervals not exceeding 100
  microseconds"; the host "can terminate transmission anytime during the first 10 clock cycles"; a final check comes
  at least 5 us after the 10th clock. Data Output calls the host's pull line contention: before the leading edge of
  the 10th clock the keyboard lets both lines go, after it the keyboard completes the byte. It sends only when CLK and
  DATA are both high: DATA low with CLK high is the host's request to send.

The model checked Figure 8's numbers, with Chapweske as their source. It held the first frame's start bit to T1's 5 us
minimum but not its 25 us maximum (every later frame was held to both), and it could never stop a byte or ask to send,
so the device's duties while it sends were not tested. It now cites IBM for every limit (the 50 us is T5), checks the
first start bit as it checks the rest, and has two new host actions. `terminate` pulls CLK low 10 us after a chosen
clock of a chosen byte (0, the start bit's DATA fall, to 9) for 250 us; the device must change DATA no later than 100
us into the pull, have let both lines go when the host lets CLK go, and send the byte again from the start. `rts`
holds CLK low 100 us, pulls DATA low, lets CLK go and gives up after a set time, during which the device must not pull
CLK low. Five new model tests, on a waveform written for them, give the start bit's T1 20 and 25 us (pass), 30 us in
the first and in the second frame, and 4 us (reported); the old model passed the first frame's 30 us.

**`ps2_device` did not listen while it sent.** It queued each frame's events ahead and never read CLK, so it clocked
straight through a host's termination: its DATA changed under the host's pull for the rest of the frame, the cut byte
came out garbled or not at all (0xF0 as 0x3F, 0x1F, 0x8F, 0xC7, 0xE3, 0x71 or 0x38, or dropped), and nothing sent it
again. It began a byte after 50 us of CLK high whatever DATA was, so it also clocked its byte over a host's request to
send. It now reads CLK 5 us after each of the first ten clocks rises, every 80 us, the tenth being IBM's final check.
If the host holds CLK low it lets both lines go and sends the byte again from the start once the bus is idle; after
the tenth clock it completes the byte. It begins a byte only if DATA is high at the end of the 50 us, and since it
takes no commands it waits until the host gives up. Not done: taking a host's commands, and with them the Resend a
host could send instead of waiting for the byte to come again. Its timing is unchanged: DATA 20 us before each fall,
CLK 40 us low and 40 us high, DATA changed 20 us after each rise. It is 65 words (46 before) and escert certifies it
with the same lead of 4 (`combo_two_banks`'s PS/2 context goes from 5 to 4). Ten new tests cut the second of three
bytes after clocks 0 to 9, and two make a request to send that the host abandons after 1 and 3 ms; each also runs the
program with the new check deleted, which loses or garbles the byte, or clocks under the request. Every PS/2 test
passes, among them the PC that inhibits after every frame. On the RTL, `ps2_device` and `combo_two_banks` match the
simulator, pass the pad audit up to 3 ticks each way and pass their judges with the controls failing; a termination
after clock 4 and a 1 ms request to send, run on the RTL as an extra case, match too.

## PS/2 keyboard

Model: `escmodels.ps2kbd`: `Ps2Keyboard`, the keyboard that judges `ps2_host`.

The model was written in the held-out round from the same two IBM references, with each rule cited by section, so the
audit checked every number it uses against the text: Figure 8 for its own clock (T1 5 to 25 us, T2 5 us to T4 - 5, T3
and T4 30 to 50 us), Figure 9 for the host's bytes (T7 and T8 30 to 50 us, T9 5 to 25 us), System Sending Data step 5
(the host's DATA stable within 1 us of the rising edge), and from the keyboard's reference a request to send of more
than 60 us, a look for one every 10 ms or less, an answer within 20 ms, line contention before the 10th clock's
leading edge, the Reset's ACK accepted after 500 us of both lines high, the BAT's 300 to 500 ms after it, and Read
ID's second byte within 500 us of the first. All of them agree, and the code checks what its text says, so the model
is unchanged. Its tests, though, ran the keyboard only with a 100 us poll and a 1 ms answer. Three new tests take both
to the limit, a request looked for every 10 ms and each answer 20 ms late, at the shortest, longest and random clock,
at the lowest clock its source supports, 4 MHz: `ps2_host` gets every answer and both scan codes with nothing broken,
so these add coverage, not a fault found. A new control waits only 5 ms for the keyboard's first clock and reports the
send as never started.

## SWD

Model: `escmodels.swd`: `SwdTarget`, the SW-DP that judges `swd_idcode`.

The model and the program cite Arm's Debug Interface Architecture Specification ADIv5.0 to ADIv5.2, IHI 0031G, section
by section. Issue G (25 February 2022) is the last issue for ADIv5, and the audit read it. ADIv6 (IHI 0074) is a later
architecture with its own debug port, DPv3; neither the model nor the program claims it. ADIv5 has almost no timing:
the target samples SWDIO on SWCLK's rising edge and changes it on the rising edge (B4.3.1), a turnaround is a cycle in
which neither side drives (B4.1.3), a line reset is at least 50 cycles high and then at least two idle cycles
(B4.3.3), and after a transaction the host starts the next, keeps clocking idle cycles, or clocks at least 8 idle
cycles before it stops SWCLK (B4.1.1). It sets no clock rate and no setup or hold time; those are each device's own.
Every sequence the model and the program use matches the text: the JTAG-to-SWD select 0xE79E and the SWD-to-dormant
select 0xE3BC, LSB first; the 128-bit selection alert 0x19BC0EA2 E3DDAFE9 86852D95 6209F392, LSB first; four low
cycles; the SW-DP activation code 0b0101_1000, MSB first; and in the reset state, only a DPIDR read, a select sequence
or a TARGETSEL write. So do the ACK tables, the posted AP reads and the multi-drop selection. One rule had no check:
the 8 idle cycles. The model now counts the idle cycles after each transaction and reports a host that stops clocking
with fewer. `swd_idcode` already ends every transaction, read, write, WAIT or FAULT, with a turnaround and 8 idle
cycles. A new test passes with them and fails with the tail cut to 2. Of the four OpenOCD captures, the FTDI adapter's
end with 8 idle cycles after the last transaction; the ST-Link's stop within half a microsecond of the last
turnaround, so they cannot show it.

Two limits stay as they were. A turnaround's level is undefined on a real wire, and the target's 100K pull-up (B4.3.2)
takes many clock periods to bring a released low line back. The simulated pull-up is immediate, so the model's report
of a low turnaround means someone drove it there, which is what it is for. The program rests SWCLK high between the
segments of a packet, for 48 to 143 ticks instead of H. ADIv5 lets the clock stop only "when the debug port is idle",
but it sets no clock rate, and a target acts only on rising edges, so a long high phase is a slow cycle, not a stopped
clock. Bit-banged probes do the same, and the real RP2040 on the FPGA bench answered it. On the RTL `swd_idcode`
matches the simulator with the new model, passes the pad audit up to 3 ticks each way, and its judge passes with the
control failing.

## Modbus

Model: `escmodels.modbus`: `ModbusClient`, the client that judges `modbus_rtu` and `modbus_full`.

The model and both programs cite Modbus over Serial Line V1.02 and the Modbus Application Protocol V1.1b3. Both are
the current editions on modbus.org (V1.02 is dated 20 December 2006), and the audit read both from there. The timing
is in section 2.5.1.1:

- Frames are separated by at least 3.5 character times of silence, t3.5.
- A frame is "a continuous stream of characters". More than 1.5 character times, t1.5, between two characters make it
  incomplete, to be discarded.
- "These two timers must be strictly respected" at 19200 baud and below. Above 19200 the fixed values "should be
  used": 750 us for t1.5 and 1.75 ms for t3.5.
- The state diagram (Figure 14) lets a device emit only from the idle state, which it reaches when t3.5 has expired.

The programs kept t3.5, with the fixed value above 19200 baud, but said in their headers that the 1.5-character limit
was not enforced. A frame with 2 character times of silence inside it was taken and answered, and a test asserted that
it should be. That is a violation at the default 19200 baud. The model sent requests 4 character times apart at any
rate, 0.38 ms at 115200 baud, under the 1.75 ms the specification recommends there. It checked nothing about the
timing of the server's replies.

**`modbus_rtu` and `modbus_full` took incomplete frames.** After each character they now wait t1.5 for the next (from
the stop bit's centre, 1.5 characters or 750 us above 19200 baud); a character that comes later but inside t3.5 marks
the frame incomplete. They keep receiving it to its end, 3.5 characters of silence, and drop it, as the state diagram
does. The silence before the first frame goes through the same path, so whatever arrives before it is received and
dropped too. `modbus_rtu` fills its 256-word page, so the change is paid for. The startup block goes, and the
exception path no longer reloads a register that is already 0 on every way into it, the Read Holding Registers check
now coming before that register moves. It stays at 256 words; `modbus_full` grows from 419 to 420. Both keep escert's
lead of 9.

The model now:

- checks that each reply begins at least t3.5 after the request's last stop bit and that no two of its characters are
  more than t1.5 apart (the fixed values above 19200 baud, given the tick by a new `tick_ns`);
- waits 2 ms between its own requests above 19200 baud.

On the simulator the programs drop a request with 18 bit times of silence inside it at 19200 baud and keep one with
16, against t1.5's 16.5. At 115200 baud they drop one with 92 and keep one with 80, against 86.4. The old programs
answered all four frames over the limit. Two controls check the model's new reply checks: the program with its frame
end cut to t1.5, which answers too early, and with 19 bit times between the characters of its reply. The model reports
both. In the test suite the gap test now has 1, 2 and 4 character times of silence at 19200 baud (the 2 dropped, as
the 4 always were), and a new test has 2 and 12 at 115200. Every Modbus test passes, among them the PC polling an IO
module, whose requests the program still answers byte for byte as the module did. On the RTL the program matches the
simulator, passes the pad audit up to 3 ticks each way and its judge, and a request with 22 bit times inside it, run
as an extra case, is dropped there too.

## Low-speed USB

Model: `escmodels.usb`, the host that judges `usb_hid`.

The model cited USB 2.0 without an edition. The audit uses revision 2.0 of 27 April 2000, from the USB-IF package of 3
June 2025, with its errata and the Connect Timing ECN. Sections 7.1.11 and 7.1.13, Table 7-10 and Figures 7-49 to 7-51
give the wire limits. A low-speed function transmits at 1.5 Mb/s ±1.5%, while the host's rate is within ±500 ppm. The
source's EOP drives SE0 for 1.25 to 1.50 us and then J for one bit time (Table 7-2). At the receiver, SE0 can be as
short as 670 ns. The delay from SE0-to-J to the next J-to-K is at least two bit times, with a 6.5-bit maximum for
replies measured at the device's detachable-cable connector (7.1.18.1). The host waits 18 bit times from SE0-to-J
before starting another transaction if the device is silent (7.1.19.1).

The host model allowed an extra tick on each side of the source's SE0 window and could read a pulled-up J as a driven
one. It rounded run lengths to bits without checking whether one legal bit period and the source's jitter limits
explained the edges. Its nominal two-bit gap between consecutive host packets included a further bit of J, and its
reply timeout counted from the end of that J. The model now checks the differential intervals, the final transition
into SE0, SE0 width and the driven J before release. It also checks the source's full SYNC, final stuffing, PID,
packet length and data CRC, and measures its own gap and timeout from SE0-to-J. The transaction helpers discard
malformed replies and keep them in the capture for diagnosis. A malformed request without a final J gets a fresh
listen window so any unexpected reply can still be caught. These are digital pin checks. Crossover voltages, rise and
fall times, impedance, suspend and resume, and electrical testing on a compliance fixture are outside the audit.

**The keyboard used to answer an overlong token or one whose SE0 ended in K.** A long ACK could also advance the data
toggle, and a good data CRC could hide a bad PID. The firmware now checks for J, the receive cause and packet length,
and the data PID. Tokens and ACKs may end with one repeated bit before EOP (dribble, 7.1.9.1). For DATA the firmware
checks the CRC residue for the received length, including the residue produced by one repeated bit. This check also
admits a bad CRC if an extra transition leaves the same residue. The receiver gives the firmware a packet end tick and
status, so the J check samples the pins after that tick. The firmware keeps the same 72-tick deadline from the
recorded end (75 ticks at the host model's pins) by taking its partner's scheduling slot. It uses 249 of 256
instruction words, up from 187, and keeps its certificate. A standalone SE0 of 60 ticks or less stays below reset
detection. At 61 ticks it resets, the first whole tick above the 2.5 us threshold. A keep-alive is an EOP (11.8.4.1),
so it leaves the device's address and data toggle alone. This audit covers signalling and packet timing for the
[keyboard demonstration](../19-LINE-UNIT.md#a-usb-keyboard), including its control-transfer paths for enumeration.

The simulator transfers a descriptor at the minimum inter-packet delay with the host at both rate limits and nominal,
with 17-, 30-, 32- and 36-tick SE0. At the device pins it measures bit intervals in multiples of 16 ticks, SE0 for 32
and driven J for 16. Tests stretch the last data bit, send overlong tokens and handshakes, use a bad PID with a good
CRC, and cross the reset threshold. Synthetic device waveforms exercise the source limits, including the first tick
outside each end of the SE0 and turnaround windows. A 17-tick transmitter and a bad reply PID both passed the old
model's waveform checks and are reported now. The keyboard matches the simulator on the RTL in the enumeration case
and in a separate case with a 17-tick EOP and malformed tokens and ACKs. It passes the pad audit up to three ticks
each way and passes sigrok with its failing control.

The limits above are the low-speed ones. Version 3.4.1's full-speed receive (D-84) is exercised by directed simulator
tests and two whole-chip co-simulations that drive the same model at 12 Mb/s, with replies held to the 6.5-bit
turnaround of 7.1.18.1; no program in the corpus runs at full speed, and the model's full-speed paths have not been
audited against the specification here the way the low-speed ones were.

## 10BASE-T

Model: `escmodels.eth`: `EthSource` drives `eth_rx`, and `EthTxMonitor` now judges `eth_tx` and `udp_tx`.

The code cited IEEE 802.3 without an edition. The audit reads IEEE Std 802.3-2012, Section One. The current 802.3-2022
edition is listed through the IEEE GET program. The download returned a browser challenge, so the limits here come
from the 2012 edition. The published 2022 errata were also checked.

The signaling rate in 7.3.2 is 10 Mb/s ±100 ppm. Table 4-2 gives the minimum 64-byte MAC frame with FCS and 96-bit
interpacket gap. Clause 14.2.1.1 calls for 8 to 24 ms of silence before a normal link pulse. The transmitters use a
100 ns pulse. They follow the last bit with 300 ns of positive TP_IDL from its boundary, which gives 300 ns from the
last rising edge for a final 0 and 350 ns for a final 1. The voltage templates for both signals are Figures 14-11 and
14-13. The digital judge verifies the programmed pulse width and the polarity and hold at TP_IDL. The templates
require an analogue measurement under load.

The earlier transmit cases decoded the Manchester data at two points per bit and compared the frame and FCS. The new
judge checks both cells throughout each bit, preamble and SFD, frame length and FCS, the positive idle tail, the gap
from the last FCS bit to the next frame, and the silence between bursts. Controls exercise the exact gap and
link-silence limits, a short or missing pulse, short and long tails, a runt, a bad SFD or FCS, and a burst still
active at the end of the capture.

**Both transmitters could stop maintaining the link while waiting for the host.** A 26 ms pause after the length word
left the old programs silent until the host resumed. The new programs keep their link-pulse counter running while the
input mailbox is empty or the status mailbox is full. Both wait for the line job to finish and leave a full MAC gap
before starting the next frame. `eth_tx` refuses lengths below 60 bytes before writing the tape, so a host sending a
short payload supplies its own padding. The previous image sent a 14-byte body and FCS. At 40 MHz the pulse is four
ticks wide, and the new images produce an extra pulse about 16 ms into the stalled transfer. Both certify with a
minimum lead of 13 ticks for frame transmission and 48 for a link pulse, with all sends on time.

On receive, the 50 MHz both-edge sampler receives consecutive 64-byte frames at the 96-bit gap with up to seven
initial preamble bits missing in the test. The 896-byte tape buffer is drained before the receiver rearms. At that gap
the second frame fails the FCS check in the 304- and 884-byte trials. Clause 14.3.1.3.1 includes ±13.5 ns input
crossing jitter in its electrical receiver test. In the ideal comparator model the three test frames pass with every
edge moved by up to 10 ns and fail at 13.5 ns across the four seeds. The simple fixed mask between accepted edges has
a limited timing window. The receive image is rated at 40 or 50 MHz and checks its FCS on buffered captures. Line-rate
capture at all frame sizes, the analogue templates and link integrity negotiation are outside that claim.

All three firmware cases match the RTL and pass with three ticks of pad delay each way. In the additional RTL cases
the link-pulse timer is shortened so the host pause fits in 7,000 cycles. Each transmitter sends a pulse during the
pause and delivers the frame when the data arrives. The simulator runs the full 26 ms pause at 40 MHz. Sigrok and
`tshark` read both transmitters' frames and reject their controls.

## USB Power Delivery

Model: `escmodels.usbpd`, the model that judges `usbpd_tx`.

The model cited USB PD 3.x, and the earlier timing check used Release 3.0 Version 1.1. The audit reads USB-IF Revision
3.3 Version 1.0, dated 16 October 2026, and checks the same limits in the bundled Release 3.2 Version 1.2. Sections
5.3.1.1 and 5.3.4 give the frame and BMC waveform. The rate is 270–330 kbit/s (Table 5.9). Section 5.3.4.8 measures it
over 32 bits and limits drift to below 0.25% relative to the last 32 preamble bits. The driver starts within 1 us of
the first preamble bit. The final bit has a trailing edge. If that edge rises, the line stays high for one bit before
falling. The minimum low hold is 1 us, release is within 23 us of the trailing edge, and the next preamble starts at
least 25 us after that edge (Figures 5.7–5.11 and Table 5.10).

The old judge accepted a high opening bit and flagged a correct low opening as a short preamble when the idle level
hid its first edge. It used a single mean rate per message and could infer a final zero even when no trailing edge
arrived. The transmitter judge now checks the preamble, the rate and drift, the midpoint crossings on ideal pins, the
final edge and both release sequences. It measures the gap from that edge to the next preamble. The board supplies
output enable along with the CC level, so the judge can tell when the chip drives low and when it releases. The
separate capture decoder still recovers messages from logic-analyser traces with a missing first edge or threshold
skew.

**The transmitter drove the first preamble bit high and could omit the last edge.** The first preamble bit now stays
low. The firmware toggles the line at the end of EOP and holds it high for one bit if the edge rises. It then holds
low for at least 1 us and releases. A timed wait enforces the inter-frame gap even when the host queues messages. The
program still emits SOP packets with host-supplied headers and data and computes their CRC-32. The audit covers
digital CC signalling. The analogue masks, termination, receive PHY, GoodCRC response timing and power negotiation are
outside that scope.

An independent pin script runs zero-, one- and seven-object packets at 20, 25, 33.333 and 50 MHz. All 12 waveforms now
pass, against none from the old image. At the four clocks, the low hold measures 1.02–1.05 us and the shortest
measured gap is 137 us. The model controls bracket the rate, drift, midpoint, enable, release and gap limits. Four
firmware controls exercise inverted polarity, a forced-low ending, a short high tail and a short low hold. The
192-word image is CHECKED with lead 9 at 25 MHz. Both EOP polarities match on the RTL. The program passes the pad
audit with three ticks each way. Sigrok decodes the transmitted packets and detects the flipped pulse in its control.
The audited bundle also passed digest and lead checks in the [13 December FPGA
regression](../../fpga/results/2026-12-13-v341-regression/RUNLOG.md).

## MIL-STD-1553B

Model: `escmodels.mil1553`, the controller and transceiver model that judges `mil1553_rt`.

The held-out program cited Revision B of 21 September 1978. The audit reads that revision with Notices 1, 2 and 4. DLA
lists Revision C of 28 February 2018 as active. Its corresponding clauses give the same timing limits used here.

A word has a three-bit sync, 16 bits and odd parity at 1 Mbit/s (4.3.3.2–5). The bit rate allowance is 1000 ppm. The
transmitted zero-crossing interval can deviate by up to 25 ns (4.5.2.1.1.2). The receiver test allows that interval to
deviate from ideal by up to 150 ns (4.5.2.1.2.1). In Figure 8 the 4 us minimum intermessage gap and the 4–12 us reply
window run from the preceding word's parity midpoint to the next sync midpoint (4.3.3.7–8). With ideal edges, a 4 us
gap leaves 2 us of bus idle. The controller must wait at least 14 us before declaring no response (4.3.3.9).

The model now measures that gap on request, including a prior reply when there is one. It checks the status address
and reserved bits and distinguishes the controller's configurable time-out from the terminal's 12 us deadline. Its
existing waveform checks cover Manchester coding, parity, contiguous output, unasked transmissions and the 800 us
maximum burst. Controls straddle the 4 us and 12 us reply bounds, the controller gap and the crossing tolerance, and
check status words with an incorrect address or reserved bit set.

**The terminal accepted an overlong command sync and missed commands at the minimum gap after a silent receive.** The
idle-bus sync hunt now limits the positive half of the sync. The firmware checks for the next word earlier and
prepares the host notice while data is arriving. It publishes the notice after validation and rearms promptly after a
broadcast or a receive deliberately aborted before its first data word. The old image accepted a sync with 500 ns
added to its first half and missed the tested 4 us successors. The new image rejects that sync and receives both
successors at all six supported clocks in all four scheduler phases. It uses 487 words. The 50 MHz image is CHECKED
with lead 14 and measures lead 16 on RTL. The RTL case includes both minimum-gap paths, and the model passes with
three ticks of pad delay each way.

The input sampler still times a word from one sync. In 32-word tests with a +1000 ppm controller, all four seeds
passed at 90 ns crossing distortion and all four failed at 150 ns, at both 40 and 50 MHz. At 40 MHz both images
accepted a 0.5 us interword gap in a nominal one-word receive. Addressed synchronize and reset commands without data
return status only. The audit covers the digital transceiver pins of one bus. Analogue waveform qualification,
redundant buses and the standard's hardware fail-safe are outside that scope.

## SD card in SPI mode

Model: `escmodels.sdcard`, the SDHC model that judges `sd_spi`.

The model cited the Physical Layer Simplified Specification without an edition. The audit reads SD Association Part 1
v9.10 of 1 December 2023 and checks the earlier v3.01. The public revisions omit the detailed SPI timing table.
SanDisk's SD Card Product Manual rev. 2.2, section 5.23.1 and Table 5-5, defines Ncr as up to eight byte times between
the command and the response. The response itself can occupy the ninth byte.

Part 1 section 6.4.1 requires 74 start-up clocks with CS and MOSI high before CMD0. Identification uses a ceiling of
400 kHz (4.3 and 4.4). In SPI mode, CMD8 verifies voltage and the check pattern, the first ACMD41 supplies HCS, and
CMD58 reports CCS after readiness (7.2.1). CMD0 for SPI entry and CMD8 require valid CRC7. CMD59 controls CRC
verification in SPI mode, and 7.2.2 recommends enabling it before ACMD41. Section 4.2.3.1 gives a one-second
initialization budget for SD mode, which the firmware now uses for SPI polling as well. Section 4.6.2.1 gives a
minimum host read timeout of 100 ms for SDHC and SDXC.

The old model started accepting commands without counting the initial clocks, applied command CRC checking even while
SPI CRC was disabled, and lifted the 400 kHz limit when it queued the ready reply. The new check waits until the host
clocks the last bit of that reply. The model follows CMD59, samples HCS with the first ACMD41, and discards a partial
command or pending single-block data when CS goes high. Controls bracket 74 clocks and 400 kHz and exercise CRC mode
changes, HCS and deselection.

**The host missed the latest R1 and could give up on a card that was still within its initialization or read timing.**
The firmware now allows eight fill bytes before R1, enables CRC with CMD59 and derives the two polling budgets from
the minimum time each transfer takes. By default the first-to-last ACMD41 attempts span more than one second at the
fastest possible cadence. The read-token poll lasts at least 100 ms. The old image failed with eight fill bytes, timed
out on a token that the new image reads at 81.5 ms, and stopped initialization after 795 ms in the slow-card test. The
new image reads readiness after 971 ms. It is 254 words with certified lead 21 at 25 MHz.

The RTL case exercises the eight-fill-byte response and a single-block read and the pad audit passes with three ticks
each way. Sigrok checks the command transcript and all 512 payload bytes. The flipped-pulse control fails. The
demonstration covers digital, read-only SPI on a CMD8-capable card. Card write responses, write-busy release, analogue
power-up and legacy initialization are outside this scope.

## STM8 SWIM

Model: `escmodels.swim`, the target that judges `swim_host`.

The model cited ST's UM0470 revision 4. The audit reads that edition (August 2016), which ST still lists for the STM8
family.

Section 3.2 and Figure 5 give an initial 16 us low and eight high-low periods. The first four are 1 ms and the last
four are 500 us. The target sends 128 SWIM clocks low, nominally 16 us at 8 MHz, and the host leaves at least 300 ns
high before its first command. Low-speed bits take 22 clocks (3.3.2). A one is low for two clocks and a zero is low
for 20. The receiver distinguishes eight low samples from nine. Following the header and parity (3.4), a zero ACK slot
is a NACK. The target repeats a read byte when the host NACKs it (3.5.2). Table 3 allows zero interframe time and
lists electrical timing at its stated 10 MHz HSI condition. The 8 MHz digital checks use the cycles in 3.3.2. The
table leaves its generic electrical formulas open.

The old target model checked three periods within each frequency group and could miss a malformed transition. It
checked low widths and classified bits without checking their spacing. The model now checks all eight high-low pairs,
the spacing within a frame to one tick, and the 300 ns guard after sync. Its entry detector uses a 20% window around
each half-period as a model setting. The target can start its ACK or next packet on the next bit boundary. Synthetic
controls check the first fast half, 280 and 300 ns of post-sync idle, and early and nominal bit starts.

**The host used the slow half-period at the change to 2 kHz and accepted malformed synchronization pulses.** It now
uses the fast half for both parts of the first fast period. At 33.333 MHz it rounds the initial low up from 15.990 to
16.020 us. It checks the sync width against a host window of 12–20 us around the nominal 16 us and reports failure
before the first command on the 2 us and 30 us controls. The old firmware read successfully with either pulse. At 33
MHz the original receive setup missed the first data header when the target started immediately after its ACK.
Preparing the buffer earlier and removing the extra wait after sampling the ACK allow that handoff. The 220-word
program remains CHECKED with lead 9.

Pin traces cover the immediate handoff at 33, 33.333, 40 and 50 MHz, with the target reply shifted by up to three host
ticks. RTL lockstep covers the 50 MHz session, the 33 MHz handoff and the short-sync rejection. The standard case
passes with three ticks of pad delay each way. Sigrok identifies the entry sequence and decodes the control-register
write and all four read bytes. Its flipped-pulse control fails.

The scope is a low-speed session with an already calibrated, nominal 8 MHz target. The host uses the synchronization
pulse as a check before sending fixed-rate bits. NRST wiring, clock calibration, high-speed switching and analogue
rise and fall times are outside this test. WOTF sets the control register for the demonstration, which then reads up
to eight bytes per request.

## BiSS C

Model: `escmodels.biss`, the point-to-point slave that judges `biss_c`.

The held-out round used the BiSS C Protocol Description rev. D2 and AN3 rev. E3. The audit reads the editions linked
by the BiSS Association and checks the CRC examples in AN21 rev. A1. The default 6-bit CRC is the inverted result of
polynomial 0x43 with seed zero, over the data bits only, most significant first.

Table 10 gives a clock range of 80 kHz to 10 MHz, subject to the slave's own minimum period. Both MAI phases are at
least 40% of that minimum. Static timeout is 12.5–40 us. The adaptive base runs from the first falling edge to the
second rising edge, with up to three slave sampling ticks added. The ACK falling edge can trail the second MA rise by
40 us. LAT to STR, including up to eight additional start-delay clocks, is at most 40 us. The master leaves 40 us idle
at power-up and after an error. Figure 22 shows INIT with two clock pulses and a timeout before process traffic.

The old model enforced the global period range and the per-slave phase widths. It could still accept a clock faster
than the selected slave's minimum period, and it allowed 40 us of processing plus eight more clocks. It now checks the
slave's full period and the combined LAT-to-STR budget. The tests bracket both limits and use both ends of the
adaptive timeout allowance. The model keeps separate records for INIT and process data.

**The host skipped INIT, rounded a requested 80 kHz below the permitted floor and could restart less than 40 us after
an invalid stop bit.** It now sends two INIT clocks after the power-up break and lets their response time out. An 80
kHz request at 25 MHz now produces a 12.480 us period. The old image produced 12.560 us. A missing stop with a correct
CRC now holds MA high for the recovery break. The measured gap grew from 31.24 to 72.92 us at 50 MHz with a queued
request. The master checks for SL high before starting a frame and reports a timeout while leaving MA high if the line
stays low.

The 138-word image is CHECKED with lead 15 and measures 16 in RTL. The standard case and missing-stop recovery match
in lockstep. The standard case passes three ticks of pad delay each way. The held-out bench judge still checks missing
ACK through the simulated Pico. The audit exercises stable line delays from the model's zero-delay setting to 40 us,
with 1–31 data bits and both timeout types.

The master compensates whole clocks of line delay. Its fixed sampling phase limits the fractional delay and jitter it
can tolerate. At 250 kHz, delaying rising data edges by 1 us with nominal line delays of 3.6 or 3.8 us corrupts the
sampled payload. The CRC flags both measured errors. The 1 us shift is within Table 10's ±25% jitter limit. The host
sets the request rate for the selected sensor. Register access, multi-slave chains, BiSS Safety and the analogue
RS-422 link are outside this scope.

## JTAG

Model: `escmodels.jtag`, the TAP that judges `jtag_idcode` and the JTAG part of `combo_two_banks`.

The model cited IEEE 1149.1 without an edition. IEEE lists the published 2013 edition as inactive-reserved, with
purchase or subscription access. This audit uses TI's SSYA002D primer and LM3S2678 datasheet, and AMD's UG570 TAP
state descriptions. The IEEE text is an access gap.

TI's Figure 3-3 gives the 16-state TAP and five TMS-high rising edges for reset. TMS and TDI are sampled on rising
TCK. UG570 describes capture and shift on rising TCK and instruction update on falling TCK. TDO drives the selected
scan register on falling TCK while shifting. TI LM3S2678 Table 20-12 supplies a device example. It sets a 100 ns
minimum TCK period, TMS setup and hold of 20 ns each, TDI setup and hold of 25 ns each, and up to 35 ns from falling
TCK to valid TDO.

The old model loaded the capture register as it entered Capture-IR or Capture-DR, and latched the instruction on the
rising edge entering Update-IR. The model now captures and updates on the documented edges. During shifts it drives a
high bit from the TAP itself. It releases TDO on the falling edge after leaving Shift-IR or Shift-DR. Synthetic TAP
tests check capture, shift, release, update and a BYPASS scan.

**The assembler allowed half-periods at which the scan could fault.** A 13-tick half-period assembled and faulted. The
seven instructions per shift need at least 28 ticks per TCK cycle. The assembler now enforces the 14-tick half-period,
and the firmware changes TMS with falling TCK during the scan. It sets up TMS during idle-low TCK at the start of each
request. At 625 kHz TCK and 25 MHz core clock the measured setup and hold are both 800 ns. The pin checks exercise a
35 ns target TDO delay rounded up to the model tick, and the firmware resets from all 16 initial states.

The 53-word image is CHECKED with lead 3. It matches RTL alone and beside the other protocols in `combo_two_banks`.
Both cases tolerate three ticks of delay each way. The two-bank pin test and the JTAG playground pass. Sigrok decodes
both IDCODE reads and rejects the flipped-clock control. This is a digital, single-TAP IDCODE demonstration. The
public timing table is for one device. Boundary scan, multi-TAP chains and analogue rise and fall times are outside
the audit.

## DCF77

Model: `escmodels.dcf77`, the receiver that judges `dcf77_tx`.

PTB's time-code description and Figure 5 of its 2009 special issue give the ordinary-minute format. A mark starts each
second, lasts 100 ms for a zero or 200 ms for a one, and is omitted in second 59. The BCD time and date apply to the
following minute. Bits 0 and 20 are fixed, exactly one of the CET/CEST bits is set, and the minute, hour and date
groups each have even parity.

The old digital judge accepted 120 and 220 ms marks and seconds 1005 ms apart. It also accepted parity-valid frames
with an invalid BCD digit or both time-zone bits set. The model now allows one sample of deviation from the nominal
mark widths and spacing, flags a low longer than 200 ms even when it begins before the trace, and checks the BCD
digits, field ranges and zone bits. The off-air receiver uses its own timing windows and decodes 17 minutes across two
recordings.

Independent pin traces at 10 and 11 kHz show all 59 marks at the specified widths and times, including the two-second
gap from the last mark to the next minute. The transmitter sets the fixed bits and recomputes parity even when the
host supplies incorrect values for them. The 153-word image is CHECKED with lead 9, matches RTL, and passes with up to
three ticks of pad delay each way. Sigrok decodes the emitted time and rejects a flipped-pulse control. The host
supplies the time and announcement bits. If its next frame is late, the transmitter repeats the previous one and
raises an IRQ. The audit covers ordinary minutes at the digital pin. Leap-second insertion, carrier modulation and
alignment to a UTC reference are outside that scope.

## DHT22

Model: `escmodels.dht22`, the AM2302 sensor that judges `dht22`.

The original model used Table 6 of the Aosong product manual. Table 7 of Aosong's AM2302 Technical Manual V1.0 (March
2019) specifies a 0.8–20 ms start low and a 10–200 us delay to the sensor's response. Its low and high halves are
75–85 us each. Every data bit starts with 48–55 us low, then stays high for 22–30 us for a zero or 68–75 us for a one.
After the 40th bit the sensor holds low for 45–55 us before releasing SDA. Sections 4.3 and 5.4 give the two-second
sampling interval and power-up wait.

The old model started its response delay at 20 us and checked read spacing and power-up against the ends of the host
pulses. The model now generates the 10 us corner and checks both intervals from the falling edges. A longer second
pulse can no longer hide an early request, and a start pulse that begins before the power-up wait expires gets no
answer.

**Fractional clocks could make the host reject a valid reply.** At 4.999 MHz the old image sent 800.16 us for a
nominal 1 ms start and rejected legal responses at both timing extremes. The host now rounds the start pulse up to a
tick and calculates receive limits using the selected clock. The same 1 ms request measures 1 ms at 4.999 MHz, and
both replies decode. The host waits for SDA to rise after release before looking for the response. It checks the final
low and reports a bit-timing error for a 100 us tail that previously passed the checksum and returned data. The
receive windows retain margins around the sensor's timing ranges.

The 138-word image is CHECKED with lead 20 at six clocks from 4 to 50 MHz. RTL matches at 4 MHz with the slow sensor
and at 4.999 MHz with the earliest response. The stock case passes with three pad-delay ticks each way. Sigrok decodes
the positive and negative temperature readings and rejects the flipped-pulse control. The simulated bench checks the
start pulse and no-response result. The audit covers the digital exchange through the final release.

## 93C46 Microwire

Model: `escmodels.eeprom93`, the EEPROM that judges `microwire_93c46`.

The held-out round used Microchip DS21749H. The current product page links DS20001749L (July 2022). Table 1-2 and
Figure 1-1 give a 2 MHz ceiling for the ordinary rows from 2.5 V, 250 ns high and 200 ns low minimums, 100 ns DI setup
and hold, and 250 ns of CS low between instructions. Table 1-2 gives up to 250 ns for DO after rising CLK and 300 ns
for status after CS rises in the 2.5 V to below 4.5 V range. It also gives separate limits for other supply bands and
the ORG-pin parts.

The old model skipped the final clock-high and DI hold checks when the corresponding pins fell with CS. The model now
rejects a 20 ns final high and 20 ns hold, while accepting a simultaneous CLK and CS fall after a legal 260 ns high.
Figure 1-1 and Table 1-2 allow zero hold between falling CLK and falling CS.

**The fastest builds could silently read the previous bit.** With a 50 MHz core, a 16-tick half-period and the 2.5 V
model, the old sampling point could return `0x552A` after writing `0xAA55`. The firmware now schedules its sample 600
ns after rising CLK at that clock, during the low half and before the next rising edge. Both x8 and x16 reads pass at
2.5 and 5 V with up to three ticks of pad delay each way at this corner.

Figures 2-1, 2-2, 2-8 and 2-9 locate programming start at falling CS for 93AA and 93LC parts, and at the last rising
CLK for 93C parts. A queued read waits through the 6 ms AA write, 2 ms C write, 6 ms erase-all and 15 ms write-all
maxima. Erase-all and write-all use the datasheet's 4.5 V minimum. The host issues a separate command per word.
Sequential reads are exercised in the EEPROM model. The programming reply reports the DO ready level, including when
write protection prevents programming.

Both organizations fit in 133 words and are CHECKED at the tested clocks from 16 to 50 MHz, with lead 28 in the stock
build. The stock case and both fastest cases match RTL. The stock pad run, simulated bench and sigrok decoders pass.
The latter reject their flipped-pulse control. This checks the digital bus with distinct DI and DO pins.

## EM4100

Model: `escmodels.em4100`, the reader that judges `em4100_tag`.

The 2004 EM4100 datasheet gives the A6 option's 64 RF periods per bit and Figure 6 gives its Manchester polarity. The
modulator control is low then high for one, and high then low for zero. The 64-bit frame has nine header ones, ten
four-bit rows with even row parity, four even column parity bits and a stop zero. A powered tag repeats the frame
continuously. EM Microelectronic lists the EM4100 as obsolete in AN428. The EM4200 datasheet v3.2 documents the
compatible Manchester 64 format.

**A partial host update could stop the stream.** The old firmware waited at the frame boundary if the first
replacement word arrived alone. In a split-update test at 1 MHz, the modulator control stayed low for 82.316 ms. The
tag now stages the first word while repeating the current frame and installs the pair on a frame boundary. The same
test sends four old frames and two new ones with every edge on the half-bit grid. Its longest complete run is 512 us
at a 125 kHz reference.

The digital judge now allows one input tick of timing error. At a nominal half-bit of 100 ticks, a 101-tick run passes
and a 108-tick run fails. The off-air judge still uses a wider window and treats a run shorter than a quarter of a bit
as invalid. Tests check a hand-built frame and reject separately corrupted row parity, column parity and stop bits.
The off-air judge decodes all eleven existing captures.

The 46-word firmware is CHECKED with lead 9 at the tested clocks. The standard case and the split update match RTL.
The standard case passes with up to three ticks of pad delay each way, and sigrok decodes the waveform and rejects its
flipped-pulse control. The simulated Stage 5 bundle matches its digest and lead certificate. The audit covers the
RF/64 logic-level envelope from the configured clock, with the period quantized to whole ticks. The coil, field
recovery and other coding options are outside that scope.

## SPI flash

Model: `escmodels.spiflash`, the W25Q80DV model that judges `spi_flash`.

The audit uses Winbond's W25Q80DV/DL Revision H (2 October 2015). Section 9.6 gives the DV part a 50 MHz ceiling and 6
ns minimum high and low phases for Read Data (03h). The other implemented opcodes use the 104 MHz and 4 ns limits.
Section 9.6 also gives 50 ns minimum deselect time, 2 ns DI setup, 3 ns hold, and up to 6 ns from falling CLK to valid
DO. The model uses the shared W25Q80DV pin checker and applies the 03h profile to the opcode as well as the address
and data. In the 62.5 MHz opcode control, Read Data fails and Read Status Register passes.

The model now refreshes each status byte while CS stays low, so a single status read can observe BUSY and WEL clear.
An opcode decoded while busy stays ignored even if programming ends before CS rises. Read Data streams from the array,
and a 515-byte test reads through the end of the array and over the old 512-byte limit. Page Program writes the last
byte loaded for each page-buffer slot when the host sends more than 256 bytes, as section 8.5.13 specifies. It then
programs those bytes into the existing flash contents. The Macronix flashrom captures check the common transaction
behavior. Synthetic Winbond waveforms check the AC limits.

**The programmer could report a false success after a timeout.** In the control, a second write began while the first
was still busy and WEL was still set. The second Page Program was ignored, but the firmware reported success when the
first one finished. The programmer now checks BUSY before sending Write Enable for either program or erase. It returns
status 2 and consumes the programming payload when busy. The control now reports two BUSY results and issues only one
Page Program. The default poll budget covers the 3 ms Page Program and 300 ms Sector Erase limits, both exercised in
simulation. After a timeout, the host can query status before issuing a read.

At a 50 MHz core clock and an 18-tick SCK half-period, the measured minimum SCK high and low phases are 360 ns each.
The minimum DI setup and hold are 340 and 380 ns, and CS remains high for at least 1280 ns between instructions. The
156-word image is CHECKED with lead 28 at its stock clock. Both RTL cases, stock pad delay through three ticks each
way, the simulated Stage 5 bundle and sigrok with its negative control pass. The programmer uses SPI mode 0 on a
powered-up part with host-managed page boundaries. The model also exercises mode 3.

## AVR ISP

Model: `escmodels.avr`, the ATmega328P that judges `avr_isp`.

The audit uses Microchip DS40002061B (August 2020), section 28.8. The programmer waits at least 20 ms before starting
Programming Enable, checks the `53h` echo in the third byte, and sends all four bytes on each attempt. Section 28.8
calls for a positive RESET pulse of at least two target cycles when resynchronizing. It requires SCK high and low to
exceed two target cycles below 12 MHz, and to last at least three cycles at 12 MHz and above. Table 29-13 gives 10 ns
of MOSI setup and one target cycle of hold.

**Re-entry sent the first enable command with RESET high.** The old program clocked 32 edges while the target was out
of programming mode, then recovered on a retry. It now asserts RESET before each entry wait and holds RESET high for
at least 100 us on leave, including when the next entry is already queued. The same enter, leave, enter control
completes both entries by 46 ms without clocking SCK with RESET high. The assembler checks the chosen SCK against the
configured target clock. The stock 1 MHz target sees 4 us SCK phases.

The model measures the 20 ms wait from the first SCK edge of Programming Enable. It rejects an enable that begins
early and ends after the deadline, a short RESET pulse, and 150 ns SCK phases at a 16 MHz target. The 188 ns control
passes. The model also checks MOSI setup and hold, requires the low byte before the high byte of each page-buffer
word, and flags and ignores a new frame started while a page write is busy. Table 28-18 gives a 4.5 ms wait for a
flash page and 9 ms for chip erase.

The 167-word firmware is CHECKED at the tested clocks, with lead 21 at 25 MHz. The stock exchange and queued re-entry
match RTL. The full 64-word write and readback, timeout, sigrok control, pad delays and simulated Stage 5 cover the
digital ISP session. The target clock and power supply are assumed valid. The firmware's page programmer uses word
addresses and the ATmega328P's 64-word pages.

## Models outside this specification audit

For `sbus`, the model uses open implementations of Futaba's proprietary interface. For `snes`, the timing comes from
the CD4021B datasheet and the behaviour from Nintendo's patent and development manual. `oregon` uses a
reverse-engineered Oregon Scientific v2.1 description, `dshot` uses the community DShot handbook, and `xy2` uses
SCANLAB and Raylase interface notes. Those sources describe implementations and observed behaviour, so the audit
leaves interface-level conformance open. `stepper` checks the A4988's STEP and DIR limits and the motion ramp, and
`pwm_audio` checks the project's own sample and carrier schedule. Both have timing tied to the chosen device or
program. A second timing review was a lower priority for `morse`, whose listener already checks ITU-R M.1677-1's dot
and spacing ratios, and for `ws2801`, `max7219`, and `nrf24`, whose models already cover the device-specific clocked
interfaces from the Worldsemi and Maxim datasheets and Nordic's nRF24L01+ Product Specification. (`nrf24` checked its
commands, chip select and CE only; since 23 December it also holds SCK to 10 MHz, 40 ns high and low, and MOSI to its
edge.) The pass left comparisons against the sold standards open for `sent` (NXP and Microchip notes for SAE J2716),
`spdif` (EBU Tech 3250 for digital framing, with IEC 60958-3 deferred), `flexray` (the consortium protocol
specification, with ISO 17458-2 deferred), `j1850` (Motorola/Freescale and TI VPW notes for SAE J1850), `mbus` (the
M-Bus Usergroup's Rev. 4.8 guide, with EN 13757 deferred), and `wiegand` (vendor timing limits from SIA AC-01). `qi`
models the v1.3 Baseline Protocol. WPC reserves v2.3 for members, and the public 2.x editions were outside this pass.
`nec` uses Vishay and SB-Projects, and `ir` collects individual formats from vendor and community descriptions
alongside NMRA DCC. Those formats have separate references, so the coverage table reports the evidence by format. [IEC
60958-3](https://webstore.iec.ch/en/publication/62827), [ISO 17458-2](https://www.iso.org/standard/59806.html), [SIA
AC-01](https://www.securityindustry.org/industry-standards/sia-ac-01-1996-10/), [WPC Qi
specifications](https://www.wirelesspowerconsortium.com/knowledge-base/qi-specification/).
