# Timing certificates

The chip refuses a late event, so a program that cannot keep its schedule fails where the host can see it. `escert`
answers the question earlier: whether any input can bring that about. It analyses the assembled image and its
configuration, and for each context returns one of these:

| Result | Meaning |
| --- | --- |
| `CHECKED, min_lead >= n` | On every path and for every input, the chip admits what the program asks: no event is late or out of order, or drives a pin the context does not own, and every line-unit request finds the unit owned and validly configured. Each event is queued at least *n* ticks before its deadline |
| `REFUTED` | The program can fault, with inputs that make the simulator do it |
| `NOT_PROVEN` | A fault could not be excluded, and the search found none. It is never treated as safe |

A `SEND` that is late is dropped instead of refused. Where `escert` cannot exclude that, it marks the launch MAY DROP
and still certifies that nothing faults. The [tutorial](30-TUTORIAL.md#10-ask-for-too-much) gets all three answers from
one small program by asking it for more and more speed.

[Method](#method) · [Certified leads](#certified-leads) · [Bounds against measurements](#bounds-against-measurements) ·
[Every clock](#every-clock-from-4-to-50-mhz) · [How far to trust it](#how-far-to-trust-it) ·
[Its own mistakes](#mistakes-found-in-escert-all-fixed) · [Bugs it has found](#bugs-it-has-found)

A certificate covers the image, its configuration and one clock. It says when edges are queued, not whether they are
the right edges; [the protocol tests](31-PROTOCOLS.md#how-they-are-tested) judge that. Every program in the library is
`CHECKED`: 107 programs, 123 contexts. The replay player is the exception, because its deadlines come from the
recording it plays. The script that packs a program for [a board](16-BRING-UP.md#building-the-bundles) takes only
programs that are `CHECKED`.

```text
$ make cert                                  # the whole library
$ cd sw
$ python -m escert ../firmware/uart_tx.asm
ctx 0: CHECKED, min_lead >= 9 (41 event sites, 140 states)
```

## Method

The firmware of one context is a timed automaton. `escert` explores it with
[zones](09-REFERENCES.md#proof-and-certificates), the difference-bound matrices that model checkers such as UPPAAL use,
over the commit tick, the deadline register, the deadlines in the queue and every register that holds a time. Each
commit moves time by four ticks, or in [pair mode](01-ARCHITECTURE.md#pair-mode) by two, and four after a tape load.
Waits move it as the specification says: `WAITT` to the first slot at or after the timer, `WAITP` to a match at any
moment or to its timeout, `POP` for as long as the host likes. Pins, tape and mailbox words are unknown inputs, and a
branch on one is followed both ways. Admission is then an entailment on the zone: the deadline is ahead of now, and
ahead of the queue's tail.

A loop with a known count is followed round by round. For any other loop the zone is widened until another round adds
nothing to it, so the result holds for a program that runs for ever. Widening can lose a bound that the program in fact
keeps, and that is one way to a `NOT_PROVEN`. The [firmware guide](14-FIRMWARE-GUIDE.md#idioms) shows how to write such
code so that the bound can be found.

Contexts are analysed one at a time. That is sound because barrel slots are fixed by the configuration, so another
context can reach this one only through data that is already unknown. Certified programs can therefore be loaded side
by side without a new analysis, provided they own different pins, do not write tape words another one relies on as
constant, and do not claim the same shared unit. In one image a pin has one owner by construction, and `escert` counts
the stores of every context and reports two that claim one unit. Both copies of a pair with an
[understudy](32-UNDERSTUDY.md) get the bound of the program alone.

For the line unit the zone also tracks when the current job ends, when the receiver was armed and the end tick `GETL`
returned, so replies are certified against the packet they answer:

```text
$ python -m escert ../firmware/usb_hid.asm
ctx 0: CHECKED, min_lead >= 1 (61 event sites, 23735 states)
  SEND pc 58: deadline = ge + 96, lead >= 16: on time; may be dropped if the line was busy unwaited
  SEND pc 247: deadline = ge + 96, lead >= 4: on time; may be dropped if the line was busy unwaited
  ...
```

Every reply of the keyboard is due 96 ticks after `ge`, the end of the host's packet, on every path. The lead on each
line holds if the program was waiting when the packet ended. If it was busy, the reply can be too late and is dropped,
which is what the end of the line says; one that is not dropped has a lead of at least 1, the bound at the top. MAY
DROP is the stronger warning: the launch can be late even though the program was waiting.

Tape words that hold a line-unit configuration are read as constants if no store and no receive buffer can reach them.
The host cannot write the tape during a run.

## Certified leads

| Lead ≥ | Contexts | Programs |
| ---: | ---: | --- |
| 1 | 9 | `can_tx_lu`, `mdio_manager`, `puzzle_chip` (both contexts), `spdif_tx`, `spi_target`, `spi_tx`, `usb_hid`, `ws2812_lu` |
| 2 | 5 | `combo_uart_i2c` (context 0), `i2c_burst`, `i2c_ctrl`, `i2c_eeprom`, `oled_disp` |
| 3 | 3 | `can_tx`, `jtag_idcode`, `swd_idcode` |
| 4 | 10 | `cec`, `combo_two_banks` (contexts 0 and 1), `onewire`, `onewire_dev`, `profibus_master`, `ps2_device`, `sent_tx` (context 0), `tm1637`, `ws2812` |
| 5 | 3 | `hd44780`, `xy2_100` (contexts 1 and 2) |
| 6 | 2 | `combo_two_banks` (context 3), `ws2812_gen` |
| 7 | 4 | `combo_two_banks` (context 2), `combo_uart_i2c` (context 2), `pwm_audio`, `spi_ctrl` |
| 8 | 3 | `dshot_tx` (context 0), `sdi12_sensor`, `vga_pong` (context 1) |
| 9 | 29 | `dcc_tx`, `dcf77_tx`, `dmx512_tx`, `em4100_tag`, `ev1527_tx`, `flexray_tx`, `j1850_vpw`, `jvc_tx`, `lin_tx`, `midi_tx`, `modbus_full`, `modbus_rtu`, `nec_tx`, `nec_tx_gen`, `oregon_tx`, `panasonic_tx`, `rc5_tx`, `rc6_tx`, `samsung_tx`, `seven_seg`, `sharp_tx`, `sirc_tx`, `swim_host`, `uart_tx`, `uart_tx_gen`, `usbpd_tx`, `wiegand_tx`, `ws2801_tx`, `xy2_100` (context 0) |
| 12 | 6 | `i2s_tx`, `iso7816_reader` (context 0), `joybus_console`, `mbus_slave`, `ps2_host`, `smbus_host` |
| 13 | 5 | `dali`, `eth_tx`, `lin_resp`, `qi_rx`, `udp_tx` |
| 14 | 1 | `mil1553_rt` (context 0) |
| 15 | 1 | `biss_c` |
| 16 | 1 | `iolink_device` |
| 20 | 1 | `dht22` |
| 21 | 2 | `avr_isp`, `sd_spi` |
| 24 | 1 | `rcmm_tx` |
| 26 | 1 | `dmx512_rx` |
| 28 | 5 | `max7219`, `microwire_93c46`, `nrf24_tx`, `snes_pad`, `spi_flash` |
| 29 | 1 | `ssi_master` (context 0) |
| 32 | 1 | `iso7816_reader` (context 1) |
| 33 | 2 | `hdlc` (context 0), `knx_tx` |
| 40 | 1 | `stepper` |
| 57 | 2 | `servo`, `westminster` |
| 177 | 2 | `combo_uart_i2c` (context 1), `uart_rx` |
| 349 | 1 | `sbus_rx` |
| 376 | 1 | `midi_rx` |
| 692 | 1 | `morse` |
| 1,597 | 1 | `vga_pong` (context 0) |
| no events queued | 18 | `can_rx`, `dshot_tx` (context 1), `eth_rx`, `freq_meter`, `hdlc` (context 1), `i2c_timing`, `logic_analyzer`, `mil1553_rt` (context 1), `nec_rx`, `oled_menu`, `oled_pong`, `oled_text`, `quadrature`, `sent_tx` (context 1), `spi_sniff`, `ssi_master` (context 1), `wiegand_rx`, `xy2_100` (context 3) |

A lead of 1 is enough, because an event admitted one tick ahead still retires on its tick. Four of the programs with a
bound of 1, `can_tx_lu`, `spdif_tx`, `spi_tx` and `ws2812_lu`, have a launch marked MAY DROP. For those the bound
describes the launches that are not dropped.

`escert` marks the four because it cannot follow time across the end of a packet, and the mark stays. In the library's
settings none of them was late in any of its test cases, and the code says why. In `spi_tx` and `ws2812_lu` a fixed run
of instructions lies between reading the tick and the `SEND`, which is queued 16 and 20 ticks early. In `can_tx_lu` it
follows a timed `WAITP` and is 1 to 4 ticks early, depending on where the deadline falls in a slot. `spdif_tx` starts
each packet from the end of the one before. It never waits for the host, and its longest pass, the one that also begins
a new block, is done 528 of the 1,024 ticks of a packet early at the shortest cell that it accepts. That is a reading of
the code and a measurement, not a certificate. The mark does mean something: with the lead in `spi_tx` cut from 32 ticks
to 16 the program is still `CHECKED` and still marked, and not one of its packets goes out.

## Bounds against measurements

The chip keeps the smallest lead of each context, so every certificate can be contradicted by a run. `make
proof-table` puts each bound beside what the simulator and the RTL measure and fails if a measurement is below it.

| Version 4.0, on the RTL | Library cases | Round 2 cases |
| --- | ---: | ---: |
| Contexts with a measured lead, counted in each case | 86 | 105 |
| Equal to the bound, to the tick | 69 | 99 |
| Above it | 17 | 6 |
| Below it | 0 | 0 |

Where the bound is met exactly, an analysis wrong by a single tick in the unsafe direction would show. The FPGA bench
makes the same comparison for all 107 programs, and none measured a lead below its bound.

## Every clock from 4 to 50 MHz

98 programs take their timing from the parameter `CLK_KHZ`; the other nine count in ticks. Each of the 98 was
certified at every integer kHz from 4,000 to 50,000. Of the 4,508,098 pairs of program and clock, the assembler
accepts 3,617,447, all of them `CHECKED`, and refuses 890,651, where an assertion in the program says that a bit time
or a loop does not fit. 52 programs accept every clock in the range, and 89 certify at all four of 33, 33.333, 40 and
50 MHz.

Checking each image separately would be wasteful, since neighbouring clocks usually differ only in a few immediates.
`escert.band` lets those immediates range over a run of clocks and certifies the run at once; a run that fails is
halved, down to single clocks. This is behavioural cartography ([André and Fribourg,
2010](https://doi.org/10.1007/978-3-642-15349-5_5)) over one integer parameter. The programs are not shown to have the
monotone form for which only the edge of the range needs checking ([Hune et al.,
2002](https://doi.org/10.1016/S1567-8326(02)00037-1)), so no clock is inferred from another.

```sh
cd sw && python -m escert.band i2c_eeprom --lo 4000 --hi 50000 --json eeprom.json
```

<details>
<summary>Accepted and refused clocks by program</summary>

Some programs have gaps between their first and last clock.

| Program | First CHECKED (kHz) | Last CHECKED (kHz) | CHECKED | Refused |
| --- | ---: | ---: | ---: | ---: |
| `avr_isp` | 4,251 | 50,000 | 45,750 | 251 |
| `biss_c` | 17,501 | 50,000 | 32,500 | 13,501 |
| `can_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `can_tx` | 8,750 | 50,000 | 41,251 | 4,750 |
| `can_tx_lu` | 22,000 | 50,000 | 28,001 | 18,000 |
| `cec` | 4,000 | 50,000 | 46,001 | 0 |
| `combo_two_banks` | 19,001 | 50,000 | 31,000 | 15,001 |
| `combo_uart_i2c` | 23,000 | 50,000 | 27,001 | 19,000 |
| `dali` | 4,000 | 50,000 | 46,001 | 0 |
| `dcc_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `dcf77_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `dht22` | 4,000 | 50,000 | 46,001 | 0 |
| `dmx512_rx` | 20,000 | 50,000 | 30,001 | 16,000 |
| `dmx512_tx` | 4,000 | 50,000 | 45,596 | 405 |
| `dshot_tx` | 18,200 | 50,000 | 31,801 | 14,200 |
| `em4100_tag` | 4,000 | 50,000 | 23,185 | 22,816 |
| `eth_rx` | 40,000 | 50,000 | 2 | 45,999 |
| `eth_tx` | 40,000 | 40,000 | 1 | 46,000 |
| `ev1527_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `flexray_tx` | 25,000 | 50,000 | 11 | 45,990 |
| `hd44780` | 4,000 | 50,000 | 46,001 | 0 |
| `hdlc` | 12,800 | 50,000 | 37,201 | 8,800 |
| `i2c_burst` | 23,000 | 50,000 | 27,001 | 19,000 |
| `i2c_ctrl` | 23,000 | 50,000 | 27,001 | 19,000 |
| `i2c_eeprom` | 4,000 | 50,000 | 46,001 | 0 |
| `i2c_timing` | 4,000 | 50,000 | 46,001 | 0 |
| `i2s_tx` | 14,848 | 50,000 | 35,153 | 10,848 |
| `iolink_device` | 7,661 | 50,000 | 42,340 | 3,661 |
| `iso7816_reader` | 20,000 | 50,000 | 30,001 | 16,000 |
| `j1850_vpw` | 4,000 | 50,000 | 46,001 | 0 |
| `joybus_console` | 20,000 | 50,000 | 30,001 | 16,000 |
| `jtag_idcode` | 16,251 | 50,000 | 33,750 | 12,251 |
| `jvc_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `knx_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `lin_resp` | 4,000 | 50,000 | 46,001 | 0 |
| `lin_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `max7219` | 15,001 | 50,000 | 35,000 | 11,001 |
| `mbus_slave` | 4,000 | 50,000 | 46,001 | 0 |
| `mdio_manager` | 20,801 | 50,000 | 29,200 | 16,801 |
| `microwire_93c46` | 15,001 | 50,000 | 35,000 | 11,001 |
| `midi_rx` | 8,000 | 50,000 | 42,001 | 4,000 |
| `midi_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `mil1553_rt` | 40,000 | 50,000 | 6 | 45,995 |
| `modbus_full` | 4,000 | 50,000 | 46,001 | 0 |
| `modbus_rtu` | 4,000 | 50,000 | 46,001 | 0 |
| `morse` | 4,000 | 50,000 | 46,001 | 0 |
| `nec_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `nec_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `nec_tx_gen` | 4,000 | 50,000 | 46,001 | 0 |
| `nrf24_tx` | 17,001 | 50,000 | 33,000 | 13,001 |
| `oled_disp` | 23,000 | 50,000 | 27,001 | 19,000 |
| `oled_menu` | 4,000 | 50,000 | 46,001 | 0 |
| `oled_pong` | 4,000 | 50,000 | 46,001 | 0 |
| `onewire` | 4,000 | 50,000 | 46,001 | 0 |
| `onewire_dev` | 4,000 | 50,000 | 46,001 | 0 |
| `oregon_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `panasonic_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `profibus_master` | 23,881 | 50,000 | 19,360 | 26,641 |
| `ps2_device` | 4,000 | 50,000 | 46,001 | 0 |
| `ps2_host` | 4,000 | 50,000 | 46,001 | 0 |
| `pwm_audio` | 23,897 | 50,000 | 26,104 | 19,897 |
| `qi_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `rc5_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `rc6_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `rcmm_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `samsung_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `sbus_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `sd_spi` | 13,601 | 50,000 | 36,400 | 9,601 |
| `sdi12_sensor` | 4,000 | 50,000 | 46,001 | 0 |
| `sent_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `servo` | 4,000 | 50,000 | 46,001 | 0 |
| `seven_seg` | 4,000 | 50,000 | 46,001 | 0 |
| `sharp_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `sirc_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `smbus_host` | 4,000 | 50,000 | 46,001 | 0 |
| `snes_pad` | 4,000 | 50,000 | 46,001 | 0 |
| `spi_ctrl` | 19,001 | 50,000 | 31,000 | 15,001 |
| `spi_flash` | 17,001 | 50,000 | 33,000 | 13,001 |
| `ssi_master` | 13,001 | 50,000 | 37,000 | 9,001 |
| `stepper` | 5,000 | 50,000 | 45,001 | 1,000 |
| `swd_idcode` | 20,313 | 50,000 | 29,688 | 16,313 |
| `swim_host` | 33,000 | 50,000 | 17,001 | 29,000 |
| `tm1637` | 4,000 | 50,000 | 46,001 | 0 |
| `uart_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `uart_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `uart_tx_gen` | 4,000 | 50,000 | 46,001 | 0 |
| `udp_tx` | 40,000 | 40,000 | 1 | 46,000 |
| `usb_hid` | 24,000 | 24,000 | 1 | 46,000 |
| `usbpd_tx` | 20,000 | 50,000 | 30,001 | 16,000 |
| `vga_pong` | 25,000 | 25,175 | 176 | 45,825 |
| `westminster` | 4,000 | 50,000 | 46,001 | 0 |
| `wiegand_rx` | 4,000 | 50,000 | 46,001 | 0 |
| `wiegand_tx` | 4,000 | 50,000 | 46,001 | 0 |
| `ws2801_tx` | 15,000 | 50,000 | 35,001 | 11,000 |
| `ws2812` | 22,052 | 50,000 | 27,949 | 18,052 |
| `ws2812_gen` | 22,052 | 50,000 | 27,949 | 18,052 |
| `ws2812_lu` | 20,000 | 50,000 | 30,001 | 16,000 |
| `xy2_100` | 40,000 | 50,000 | 6 | 45,995 |

</details>

Fourteen slow protocols were also certified at every integer kHz from 1 to 4,000: 42,388 builds accepted, all
`CHECKED`, and 13,612 refused.

<details>
<summary>Clocks below 4 MHz by program</summary>

`dmx512_tx` and `ps2_device` have gaps above their first clock.

| Program | First CHECKED (kHz) | CHECKED | Refused |
| --- | ---: | ---: | ---: |
| `cec` | 152 | 3,849 | 151 |
| `dcc_tx` | 268 | 3,733 | 267 |
| `dmx512_tx` | 2,942 | 619 | 3,381 |
| `j1850_vpw` | 360 | 3,641 | 359 |
| `jvc_tx` | 741 | 3,260 | 740 |
| `nec_tx_gen` | 741 | 3,260 | 740 |
| `onewire` | 867 | 3,134 | 866 |
| `panasonic_tx` | 722 | 3,279 | 721 |
| `ps2_device` | 1,738 | 2,237 | 1,763 |
| `rc5_tx` | 738 | 3,263 | 737 |
| `samsung_tx` | 741 | 3,260 | 740 |
| `sent_tx` | 1,667 | 2,334 | 1,666 |
| `sharp_tx` | 703 | 3,298 | 702 |
| `sirc_tx` | 780 | 3,221 | 779 |

</details>

## How far to trust it

The chip checks every event itself, so a mistake in `escert` means a refused program and never a late edge. `escert` is
2,600 lines of Python, tested and not proved. Its bounds are compared with measurements on every run, and it is attacked
on purpose, in two ways. It reasons about the [specification](11-SEMANTICS.md); that the RTL is the specified machine is
[checked separately](04-VERIFICATION.md#two-implementations-of-one-specification).

**Random programs.** A generator writes programs, `escert` certifies them, and every `CHECKED` context runs on the
simulator, where a fault or a lead below the bound is a bug in `escert`. For version 3.4, 15,174 programs from 11
generators found bugs 8 to 13 below: the old `escert` broke its word on 279 contexts, and the corrected one on none of
7,852. Two generators added since write what those had left out, such as second configurations, `OFF`, higher pages
and silent hosts. On version 4.0, 2,194 certified contexts of new programs kept their word (jobs
[1](https://github.com/parthDOOM/escapement-lab/actions/runs/51812779508/job/160181432403),
[2](https://github.com/parthDOOM/escapement-lab/actions/runs/51812779508/job/160181432308),
[3](https://github.com/parthDOOM/escapement-lab/actions/runs/51812779508/job/160181432347),
[4](https://github.com/parthDOOM/escapement-lab/actions/runs/51812779508/job/160181432427), in our second repository).

**Planted timing bugs.** `make fw-mutants` plants the mistakes firmware authors make, one at a time, in the library's
programs: a wait deleted, a delay deleted or cut to a quarter, a branch inverted. Each mutant is certified and then
attacked on the simulator, with random pins and host words, with the program's own bus models, and with benches aimed
at paths the others miss.

| `escert`'s answer | Mutants |
| --- | ---: |
| `REFUTED`, with a reproducer | 233 |
| `NOT_PROVEN` | 33 |
| `CHECKED` | 757 |
| `CHECKED`, and then faulted | 0 |

The [results](../test/mutation/results-2026-12-28/fw-mutants.json) are those of
[this run](https://github.com/parthDOOM/escapement/actions/runs/52241310476), and `fw_mutants.py --merge` prints
them as tables. A certificate is about timing alone, and the campaign shows it: 445 of the certified mutants also
ran against their program's bus models, and 230 of them break the protocol. The rest have no such run: their program
has no case of its own, or its case sets parameters or tape words and so runs another image than the certified one.

A smaller checker is available to a host that does not want to rely on `escert` at all. The [admission
kernel](28-CONTRACTS.md#admission-certificates) is 334 lines, checks a certificate against the image at load time, and
accepts 39 of the programs.

### Mistakes found in `escert`, all fixed

Each of these made `escert` certify something it should not have. Each has a test that fails on the old code, and the
library was certified again after every fix. One of them, bug 8, had hidden a real fault in two library programs.

| # | What was wrong | Found by |
| ---: | --- | --- |
| 1, 2 | two bugs before the first release; no description of them was kept | random co-simulation programs |
| 3 | one more, likewise | the chip's telemetry, on its first run |
| 4 | a `SEND`, `RECV` or CRC before the context's first CONFIG completes was taken to wait; the chip checks ownership first and faults | planted timing bugs |
| 5 | `GETI` kept the Z known before it, so the branch after it was followed one way only | planted timing bugs (a mutant of `dali` reported as unfinished) |
| 6 | `GETM` had no case, so its register kept the value known before | reading every instruction's case after bug 5 |
| 7 | the two faults a completing CONFIG raises, for a pin not owned and for an invalid block, were not modelled ([D-70](history/DECISIONS.md#the-held-out-round)) | the held-out round: a draft S/PDIF transmitter was certified |
| 8 | a configuration block it could not read as constant was checked at its image value. This hid real faults in `eth_tx` and `udp_tx`, which stored a frame of any length the host sent, over their own configuration; both now refuse such a length | the random programs of version 3.4 |
| 9 | the buffer of a `RECV` whose command is built in registers was not counted as written | the same |
| 10 | with 3.4's receive fix ([D-80](06-DECISIONS.md#version-34)) a `GETL` can complete up to 12 ticks after the packet ends, not 8 | the same |
| 11 | a `GETI` at its last `SAMPLE`'s deadline waits for that `SAMPLE` to retire | the same |
| 12 | tape words read as constants again, inside a loop, after a store at an unknown address | the same |
| 13 | `GETM` writes Z ([D-78](06-DECISIONS.md#earlier-decisions)) | the same |
| 14 | a `SUB` of two times kept as a plain number, not the 32-bit value the register holds | a review after 3.4 |
| 15 | a `LINE` whose operand is unknown may be a `RECV` into any tape word | the same |
| 16 | after `RXREADY`, `GETM` did not end the reading of Z as `RXREADY`'s answer | the same |
| 17 | after `RXREADY`, a `POP` takes the word that Z spoke of | the same |
| 18 | an extended CONFIG after the first makes an `LDT` wait 16 ticks, not 8 | the review of 23 December 2026 |
| 19 | a `GETL` after `LINE OFF` used the cancelled job's end tick | the same |
| 20 | a `WAITT` or `WAITP` on a timer 2^31 ticks or more away, ahead or behind | the same (and see [D-88](06-DECISIONS.md#version-342)) |
| 21 | 130 long `ADDT`s in a row wrapped the distance to the queue's tail | the same |
| 22 | a paired context's `LDT` straight after its first CONFIG | the same |
| 23 | a program in page 1 to 3 whose store can change its own configuration: the check read page 0 | the same |
| 24 | a `RET` with no `CALL` goes to address 0 | the same |
| 25 | a second `EXPECT` (removed in 4.0) after 2^31 idle ticks | the same |
| 26 | with its state limits reached, a `POP` that may block was certified as if it never waits | the same |
| 27 | a `RECV` the unit refuses ends at its own commit tick, one earlier than assumed | a random generator written for bugs 18 to 25 |
| 28 | a `SEND` during a CONFIG that gives the unit its pins was taken to wait; until the CONFIG completes the old configuration counts, and the chip faults | [our own link](35-PALLET.md), whose first far end was certified and stopped on the simulator |

### Bugs it has found

`escert` refuted the I²C controller's stuck-bus timeout, which released the bus with a lead of −4, and a PS/2 frame
that could start under the last one's queued events. No test had reached either. Run at other clocks it showed that
`i2c_eeprom` could fault below 20 MHz, as [a recording of a real bus](31-PROTOCOLS.md#recordings-of-real-devices) did
too, and converting programs to `CLK_KHZ` exposed half periods in the JTAG and SWD programs that were rounded the fast
way. All are fixed.
