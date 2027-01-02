# Protocols

The chip has no UART, I²C or CAN block. Each protocol here is a program, the longest 487 instructions, that the host
loads over SPI. This page lists them, says what each was tested against, and what those tests leave out.

[What they cover](#what-they-cover) · [The library](#the-library) · [How they are tested](#how-they-are-tested) ·
[Live devices](#live-devices) · [Recordings](#recordings-of-real-devices) · [Outside decoders](#outside-decoders) ·
[Bus models](#bus-models) · [Slower pins](#slower-pins) · [Limits](#limits)

## What they cover

| | Programs |
| --- | --- |
| Both ends of the wire | A program for each end of UART, SPI, I²C, CAN, 10BASE-T, 1-Wire, PS/2, LIN, MIDI, DMX512, NEC infrared and Wiegand |
| Listening between two devices | SPI at up to 10 MHz (`spi_sniff`), and I²C, whose clock it checks against the timing limits (`i2c_timing`) |
| Several protocols at once | PS/2, JTAG, SPI and UART, one in each context (`combo_two_banks`); UART both ways beside I²C (`combo_uart_i2c`). On the bench also a USB keyboard and an I²C display, each with an [understudy](32-UNDERSTUDY.md) |
| Rates | 10 Mbit/s for Ethernet and the SPI writer, 2.5 for FlexRay, 1.5 for USB, 1 for CAN and MIL-STD-1553B, down to DCF77's one bit a second. A bench program also types as a [full-speed USB keyboard](../fpga/tangprimer25k/README.md#full-speed), at 12 Mbit/s |
| Line codes handled on the chip | Manchester (Ethernet, MIL-STD-1553B, DALI), NRZI with bit stuffing (USB), bit stuffing (CAN, HDLC), biphase mark (S/PDIF, USB Power Delivery with its 4b5b code) |
| Checks computed on the chip | CRC-32 (Ethernet, USB Power Delivery), CRC-24 and CRC-11 (FlexRay), CRC-16 (USB, HDLC, Modbus, SD card), CRC-15 (CAN), CRC-8 (1-Wire, SMBus, J1850), CRC-6 (BiSS C) and shorter ones |
| Clock recovered from the line | Ethernet, USB and CAN receivers, by the [line unit](19-LINE-UNIT.md) |
| Protocols from a list fixed beforehand | 24 programs in two [held-out rounds](../heldout/README.md). None of them had been written when the list was fixed, and none needed a change to the chip. Eight were drawn at random (`mil1553_rt`, `spdif_tx`, `microwire_93c46`, `dht22`, `biss_c`, `ps2_host`, `snes_pad`, `mbus_slave`), and the second round took the other sixteen |
| Protocols drawn from a public pool | Six programs in a [third round](../heldout/round3/RESULTS.md), after the hardware was final: Apple Desktop Bus, DS1302, Silicon Labs C2, UNI/O, ZX Spectrum tape and an NFC reader's transmitter. None needed a change to the chip |

## The library

<!-- scripts/protocols.py writes from here -->

The 107 programs of the library, in [`firmware/`](../firmware/), implement **61 protocols**. The table has 68 rows:
the count leaves out the 7 marked †.

A protocol counts once, however many programs implement it and in whatever role or direction. A device's command set
over a generic bus counts as that bus: the MAX7219, the nRF24L01+, SPI flash, the SD card and the programming of an
AVR are SPI, and the SSD1306 display is I²C. A chip whose lines follow rules of their own counts on its own, as the
TM1637 and the WS2801 do. A standard on top of another bus counts on its own if it frames its messages itself, as
Modbus RTU does. SMBus and UDP/IPv4 travel in ordinary I²C transfers and Ethernet frames, so they are marked †, as are
five signalling conventions: Morse code, VGA timing, RC servo pulses, STEP/DIR and quadrature. 96 programs implement a
row of the table. The other 11 are listed below it, with the bench's replay player, which is not one of the 107.

The last column has the strongest partner that any program of the row was tested with: a [live device](#live-devices)
in 9 rows, a [recording](#recordings-of-real-devices) of one in 6, and a [model](#bus-models) in 53. Of those models,
7 have themselves been checked on recordings. Another program or role of the same row may have met only a model.

| Protocol | Programs | Tested with |
| --- | --- | --- |
| 1-Wire | [`onewire`](../firmware/onewire.asm), [`onewire_dev`](../firmware/onewire_dev.asm) | **Recorded:** an STM32 reading two DS18B20s |
| 10BASE-T Ethernet | [`eth_rx`](../firmware/eth_rx.asm), [`eth_tx`](../firmware/eth_tx.asm) | **Live:** a laptop's Ethernet port |
| ARM Serial Wire Debug | [`swd_idcode`](../firmware/swd_idcode.asm) | **Live:** RP2040 |
| BiSS C | [`biss_c`](../firmware/biss_c.asm) | Model |
| CAN | [`can_rx`](../firmware/can_rx.asm), [`can_tx`](../firmware/can_tx.asm), [`can_tx_lu`](../firmware/can_tx_lu.asm) | **Live:** ESP32 |
| DALI | [`dali`](../firmware/dali.asm) | **Recorded:** a Rako controller and a ballast |
| DCF77 time code | [`dcf77_tx`](../firmware/dcf77_tx.asm) | Model, checked on a receiver off the air |
| DHT22 single wire | [`dht22`](../firmware/dht22.asm) | Model |
| DMX512 | [`dmx512_rx`](../firmware/dmx512_rx.asm), [`dmx512_tx`](../firmware/dmx512_tx.asm) | Model |
| DShot | [`dshot_tx`](../firmware/dshot_tx.asm) | Model |
| EM4100 RFID | [`em4100_tag`](../firmware/em4100_tag.asm) | Model, checked on eleven tags |
| EV1527 remote (433 MHz) | [`ev1527_tx`](../firmware/ev1527_tx.asm) | Model |
| FlexRay | [`flexray_tx`](../firmware/flexray_tx.asm) | Model |
| HD44780 LCD bus | [`hd44780`](../firmware/hd44780.asm) | Model |
| HDLC | [`hdlc`](../firmware/hdlc.asm) | Model |
| HDMI-CEC | [`cec`](../firmware/cec.asm) | **Recorded:** a Sony TV with two amplifiers |
| I²C | [`i2c_burst`](../firmware/i2c_burst.asm), [`i2c_ctrl`](../firmware/i2c_ctrl.asm), [`i2c_eeprom`](../firmware/i2c_eeprom.asm), [`i2c_timing`](../firmware/i2c_timing.asm), [`oled_disp`](../firmware/oled_disp.asm) | **Live:** ESP32 (chip as target), SSD1306 display and 24C256 EEPROM (chip as controller) |
| I²S | [`i2s_tx`](../firmware/i2s_tx.asm) | Model |
| IO-Link | [`iolink_device`](../firmware/iolink_device.asm) | Model |
| ISO 7816-3 smart card | [`iso7816_reader`](../firmware/iso7816_reader.asm) | Model |
| Joybus | [`joybus_console`](../firmware/joybus_console.asm) | Model |
| JTAG | [`jtag_idcode`](../firmware/jtag_idcode.asm) | Model |
| JVC infrared | [`jvc_tx`](../firmware/jvc_tx.asm) | Model |
| KNX TP1 | [`knx_tx`](../firmware/knx_tx.asm) | Model |
| LIN | [`lin_resp`](../firmware/lin_resp.asm), [`lin_tx`](../firmware/lin_tx.asm) | Model |
| M-Bus | [`mbus_slave`](../firmware/mbus_slave.asm) | Model |
| MDIO | [`mdio_manager`](../firmware/mdio_manager.asm) | Model |
| Microwire | [`microwire_93c46`](../firmware/microwire_93c46.asm) | Model |
| MIDI | [`midi_rx`](../firmware/midi_rx.asm), [`midi_tx`](../firmware/midi_tx.asm) | **Live:** a Pico W's UART |
| MIL-STD-1553B | [`mil1553_rt`](../firmware/mil1553_rt.asm) | Model |
| Modbus RTU | [`modbus_full`](../firmware/modbus_full.asm), [`modbus_rtu`](../firmware/modbus_rtu.asm) | **Recorded:** a PC polling a Brainchild IO-16DO |
| Morse code † | [`morse`](../firmware/morse.asm) | Model |
| NEC infrared | [`nec_rx`](../firmware/nec_rx.asm), [`nec_tx`](../firmware/nec_tx.asm), [`nec_tx_gen`](../firmware/nec_tx_gen.asm) | **Live:** ESP32 |
| NMRA DCC | [`dcc_tx`](../firmware/dcc_tx.asm) | Model, checked on a tams command station |
| Oregon Scientific v2.1 | [`oregon_tx`](../firmware/oregon_tx.asm) | Model |
| Panasonic (Kaseikyo) infrared | [`panasonic_tx`](../firmware/panasonic_tx.asm) | Model |
| PROFIBUS DP data link | [`profibus_master`](../firmware/profibus_master.asm) | Model |
| PS/2 | [`ps2_device`](../firmware/ps2_device.asm), [`ps2_host`](../firmware/ps2_host.asm) | **Recorded:** a keyboard on a PC |
| Qi communications | [`qi_rx`](../firmware/qi_rx.asm) | Model, checked on a Nexus 5 |
| Quadrature encoder † | [`quadrature`](../firmware/quadrature.asm) | Model |
| RC servo pulses † | [`servo`](../firmware/servo.asm) | Model |
| RC-MM infrared | [`rcmm_tx`](../firmware/rcmm_tx.asm) | Model |
| RC5 infrared | [`rc5_tx`](../firmware/rc5_tx.asm) | Model |
| RC6 infrared | [`rc6_tx`](../firmware/rc6_tx.asm) | Model |
| S.BUS | [`sbus_rx`](../firmware/sbus_rx.asm) | Model |
| S/PDIF | [`spdif_tx`](../firmware/spdif_tx.asm) | Model |
| SAE J1850 VPW | [`j1850_vpw`](../firmware/j1850_vpw.asm) | Model |
| Samsung infrared | [`samsung_tx`](../firmware/samsung_tx.asm) | Model |
| SDI-12 | [`sdi12_sensor`](../firmware/sdi12_sensor.asm) | Model |
| SENT | [`sent_tx`](../firmware/sent_tx.asm) | Model, checked on a position sensor |
| Sharp infrared | [`sharp_tx`](../firmware/sharp_tx.asm) | Model |
| SMBus † | [`smbus_host`](../firmware/smbus_host.asm) | Model |
| SNES controller | [`snes_pad`](../firmware/snes_pad.asm) | Model |
| Sony SIRC infrared | [`sirc_tx`](../firmware/sirc_tx.asm) | Model |
| SPI | [`avr_isp`](../firmware/avr_isp.asm), [`max7219`](../firmware/max7219.asm), [`nrf24_tx`](../firmware/nrf24_tx.asm), [`sd_spi`](../firmware/sd_spi.asm), [`spi_ctrl`](../firmware/spi_ctrl.asm), [`spi_flash`](../firmware/spi_flash.asm), [`spi_sniff`](../firmware/spi_sniff.asm), [`spi_target`](../firmware/spi_target.asm), [`spi_tx`](../firmware/spi_tx.asm) | **Live:** W25Q32 flash (chip as controller), ESP32 (chip listening) |
| SSI | [`ssi_master`](../firmware/ssi_master.asm) | Model |
| STEP/DIR † | [`stepper`](../firmware/stepper.asm) | Model, checked on Smoothieware and GRBL |
| STM8 SWIM | [`swim_host`](../firmware/swim_host.asm) | Model |
| TM1637 two-wire | [`tm1637`](../firmware/tm1637.asm) | Model |
| UART | [`uart_rx`](../firmware/uart_rx.asm), [`uart_tx`](../firmware/uart_tx.asm), [`uart_tx_gen`](../firmware/uart_tx_gen.asm) | **Live:** ESP32 |
| UDP/IPv4 † | [`udp_tx`](../firmware/udp_tx.asm) | Model |
| USB (low speed) | [`usb_hid`](../firmware/usb_hid.asm) | **Live:** a Windows laptop |
| USB Power Delivery | [`usbpd_tx`](../firmware/usbpd_tx.asm) | Model, checked on laptops and a phone with their chargers |
| VGA timing † | [`vga_pong`](../firmware/vga_pong.asm) | Model |
| Wiegand | [`wiegand_rx`](../firmware/wiegand_rx.asm), [`wiegand_tx`](../firmware/wiegand_tx.asm) | **Recorded:** a 13.56 MHz reader |
| WS2801 | [`ws2801_tx`](../firmware/ws2801_tx.asm) | Model |
| WS2812 | [`ws2812`](../firmware/ws2812.asm), [`ws2812_gen`](../firmware/ws2812_gen.asm), [`ws2812_lu`](../firmware/ws2812_lu.asm) | Model |
| XY2-100 | [`xy2_100`](../firmware/xy2_100.asm) | Model |

Not counted as protocols:

- Instruments: [`freq_meter`](../firmware/freq_meter.asm), [`logic_analyzer`](../firmware/logic_analyzer.asm)
- Applications and demos: [`oled_menu`](../firmware/oled_menu.asm), [`oled_pong`](../firmware/oled_pong.asm),
  [`oled_text`](../firmware/oled_text.asm), [`pwm_audio`](../firmware/pwm_audio.asm),
  [`seven_seg`](../firmware/seven_seg.asm), [`westminster`](../firmware/westminster.asm)
- Library programs combined into one image: [`combo_two_banks`](../firmware/combo_two_banks.asm),
  [`combo_uart_i2c`](../firmware/combo_uart_i2c.asm)
- The puzzle chip's emulation: [`puzzle_chip`](../firmware/puzzle_chip.asm)
- The bench's replay player, outside the library: [`replay`](../firmware/replay.asm)

[Held-out round 3](../heldout/round3/RESULTS.md) adds 6 protocols, drawn from a public pool after the hardware was
final: Apple Desktop Bus device ([`adb`](../firmware/adb.asm)), DS1302 clock and RAM chip
([`ds1302`](../firmware/ds1302.asm)), Silicon Labs C2 programmer ([`c2`](../firmware/c2.asm)), UNI/O EEPROM master
([`unio`](../firmware/unio.asm)), ZX Spectrum tape ([`zxtape`](../firmware/zxtape.asm)), NFC reader, transmitter (106
kbit/s) ([`nfca`](../firmware/nfca.asm)). With them it is 113 programs and 67 protocols.

<!-- to here -->

The four programs [made from a chip's Verilog](34-CHIPS-FROM-VERILOG.md) and those of [a link of our own](35-PALLET.md)
are in neither count.

## How they are tested

A [certificate](33-CERTIFICATES.md) says that a program's edges leave on time. Whether they are the right edges is a
separate question, and it has a trap: if the program and the thing that tests it are written from the same reading of
a specification, they can agree on a mistake. The programs are therefore tested against four kinds of partner, in
rising order of independence.

| Partner | What it is | Covers |
| --- | --- | --- |
| Bus models | Models of the device at the other end, in `sw/escmodels`, written from the published specification and enforcing its timing limits | All 107 programs |
| Outside decoders | Protocol decoders written by other people, reading the pins | 86 of the 107 programs |
| Recordings | Logic-analyser captures of real devices, from sigrok-dumps, in 21 entries | 10 programs directly, and 12 models |
| Live devices | An FPGA build of the chip wired to real equipment | 9 protocols |

All 107 programs also ran on an FPGA build of version 4 on 27 December 2026 and [matched the
simulator](16-BRING-UP.md), most of them [with nothing connected](16-BRING-UP.md#what-a-pass-does-not-show).

## Live devices

Benches of 27 December 2026 to 2 January 2027, version 4.0. The device at the other end runs its own hardware controller
or its own firmware. Many of these runs also stopped or swapped the program while it worked. What its understudy did
then is in [measurements](32-UNDERSTUDY.md#measurements).

| Protocol | Programs | At the other end | Result |
| --- | --- | --- | --- |
| UART | `uart_tx_gen`, `uart_rx` | ESP32's UART | every byte at eight rates from 9,600 to 921,600 baud |
| I²C target | `i2c_eeprom` | ESP32's I²C controller, 100 and 400 kHz | 146,196 transfers without an error; then 91.8 million in [one night of stops and swaps](../fpga/results/2026-12-31-endurance/RUNLOG.md), one byte wrong |
| I²C controller | `oled_disp`, `i2c_burst` | SSD1306 display | Pong and DOOM played on it, no NACK |
| I²C controller | `i2c_burst`, `i2c_ctrl` | a [24C256 EEPROM](../fpga/esp32/README.md#an-eeprom-1-january-2027), written and read by the ESP32 as well | 32 KB written and 32 KB read by the chip at 400 kHz, none wrong |
| I²C between two others | `i2c_timing` | an ESP32 writing to the SSD1306, 100 and 400 kHz | 99.9% of the clocks at 400 kHz reported as too short for Standard-mode; nothing at 100 kHz or against Fast-mode |
| SPI controller | `spi_flash` | Winbond W25Q32, read back by the ESP32 | 40 KB erased, written and read, none wrong |
| SPI between two others | `spi_sniff` | an ESP32 and the W25Q32, 1, 5 and 10 MHz | 746 of 746 frames at each clock, and a write of 4 KB |
| CAN | `can_tx`, `can_tx_lu`, `can_rx` | ESP32's CAN controller, 250 kbit/s to 1 Mbit/s; a second one, [can2040](https://github.com/KevinOConnor/can2040) on a Pico, for the shared bus | 13,000 frames sent and 9,000 received, all right. On a bus shared with both, 14,000 of 14,000 |
| NEC infrared | `nec_tx`, `nec_rx` | ESP32's pulse and capture units | 40 of 40 frames each way |
| USB, low speed | `usb_hid` | a Windows laptop | enumerated and typed exactly in 12 of 12 runs, and in two more beside a display |
| 10BASE-T | `eth_tx`, `eth_rx`; the bench's `eth_trx` for the pings and the web page | the laptop's Ethernet port | 200 of 200 frames sent, 69 of 69 received, 29 of 30 pings and 20 of 20 UDP datagrams answered; [web pages](../fpga/tangprimer25k/README.md#a-web-page) loaded in Chrome |
| UART, MIDI, I²C target | `uart_tx_gen`, `midi_tx` and `i2c_eeprom`, [as projects](36-PROJECTS.md#on-a-board) | the Pico W's UART and MicroPython's I²C controller | every answer as in the simulator |
| SWD | `swd_idcode` | an RP2040's debug port | both cores halted, stepped and stopped at a breakpoint; the exchange that identifies them read off the wire by sigrok |

CAN ran on one open-drain wire in place of a bus with transceivers. In the 13,000 frames the chip was the only sender.
In the 14,000 it shared the wire with the ESP32, which always had its next frame waiting, and in two of the seven runs
with the second controller as well.

The programs of the first held-out round ran on the FPGA with no real device at the other end. A separate logic
analyser recorded the pins of seven of the eight, and each recording was judged; for the M-Bus slave a Pico played the
master. The eighth, the MIL-STD-1553B terminal, stays silent without a bus controller and was compared with the
simulator only. For the six of the [third round](../heldout/round3/RESULTS.md#on-the-fpga) a Pico W played the other
end of each and recorded the pins.

## Recordings of real devices

[`sw/tests/test_real_devices.py`](../sw/tests/test_real_devices.py) plays each recording onto the pins at the chip's
tick. Recordings start in the middle of a session and carry noise, edges moved by demodulators and, now and then, a
device outside its own specification. [`sw/tests/data/sigrok`](../sw/tests/data/sigrok/README.md) lists the files and
their sources.

| Device | Chip side | Compared |
| --- | --- | --- |
| STM32F103 (Olimex STM32-H103), "Hello World!" at 1,200 to 921,600 baud | `uart_rx`, 1 to 50 MHz | Every byte, no framing error |
| MTK3339 GPS module, NMEA at 9,600 baud | `uart_rx` | Every sentence's checksum; the same bytes as the receiver model |
| PC (minimalmodbus) polling a Brainchild IO-16DO, Modbus RTU 19,200 8E1 | `modbus_rtu` in the module's place | Replies to functions 3, 6 and 16 byte for byte the module's; exception 01 to the other five |
| Cypress FX2 booting from a 24LC02B (Hantek 6022BE) | `i2c_eeprom` in the EEPROM's place | Every byte but the first, which the FX2 reads at an address the data sheet leaves undefined at power-up; SCL never stretched past the FX2's |
| Tektronix TDS 744A internal bus, two X24C02 EEPROMs | `i2c_eeprom` as 0x50, beside the real 0x51 | All 14 transactions bit for bit, at 500 kHz |
| An STM32F103 1-Wire master with two DS18B20s | `onewire_dev` as one sensor, beside the real other | Its presence at every reset, its half of four Search ROMs, both its scratchpad reads with the CRC-8 the chip computes; silent while the other is read (a run without the chip fails the same checks) |
| Microchip MCP2515DM-BM, CAN at 125 kbit/s, 25% and 100% bus load | `can_rx` | Every frame, standard and extended, each passing its CRC-15 |
| NEC remotes (Joy-IT, a ceiling light's 16-bit address, Hama as Matsui) | `nec_rx` | The frames and repeat codes esclearn reads from the same recording |
| 13.56 MHz Wiegand reader | `wiegand_rx` | Both 34-bit frames and their parities |
| Sony TV with Denon and Yamaha amplifiers, HDMI-CEC | `cec` | The 13 frames as the CEC model reads them |
| Rako RSR-DALI controller and a ballast | `dali` | Its 9 forward frames |
| Nexus 5 and a no-name receiver on Qi transmitters | Qi transmitter model | 24 packets, every timing rule (Nexus 5); every packet refused for the no-name one, which keys its bits at 545 µs, outside 2 kHz ±4% |
| MacBook, Pixel, ThinkPad and a ZY12PDS sink with chargers and adapters, USB PD | CC receiver model | 492 messages, every CRC-32 and EOP; sigrok's decoder reads the same, but for one GoodCRC whose edges are skewed |
| An xmore 512 MB SD card and another card read over SPI | SD card model | Its CRC7 on CMD0 and on the CSD, and the CRC-16 of the CSD and of four 512-byte blocks |
| flashrom reading, writing and erasing a Macronix MX25L1605D (FT2232H) | W25Q80DV flash model | All 168 pages read, byte for byte; every status read during 84 page programs and 4 sector erases; the programmed pages and the erased sectors |
| A PS/2 keyboard typing into a PC, passive and inhibiting after every frame | `ps2_device` before a host inhibiting as that PC does; PS/2 host model | The 18 make and break codes, every timing rule (the model); the firmware's frames, each begun at least 50 µs after CLK is let go |
| An Arduino UNO driving four cascaded MAX7219s with a published test sketch | MAX7219 chain model | Every packet latched into the chip it is for, and exactly the sketch's three intentional errors flagged |
| OpenOCD through an ST-Link and an FTDI adapter initialising a Nordic nRF51822, and writing 20 words into its RAM | SW-DP target model (which judges `swd_idcode`) | The JTAG-to-SWD select, the line reset and every one of 416 requests: each ACK and the DPIDR as the real part's, every real read parity good; no contention but in reads whose data the model, having no memory, cannot know |
| Eleven EM4100 tags, ten on an RDM630 reader and one on a reader coil | Reader model | Every tag's number and parities; for the ten, the number the RDM630 reports on its own UART |
| Pollin DCF1 receiver off the air, 2 and 30 minutes | DCF77 receiver model | Every minute's time and parities |
| Smoothieware and GRBL step/direction, a tams EasyControl DCC command station, a SENT position sensor | Step, DCC and SENT models | 32,000 steps on each of Smoothieware's axes and back to the start, GRBL's 56,903, each within the A4988's timing; accessory and loco packets with their check bytes; 11 frames with their CRCs |

Ten of the 12 models checked here stand behind 8 rows of the library, since the SD card, the flash chip and the
MAX7219 are all SPI. The PS/2 host and the SWD target are the other two, and their rows show a stronger partner.

The recordings found three faults in programs and one in a model, each now covered by a test that fails on the old
code:

- `uart_rx` lost a byte sent straight after a stop bit, at rates below about 100 ticks a bit. The STM32 leaves no gap,
  and the program pushed one byte before it looked for the next.
- `i2c_eeprom` faulted below 20 MHz, where its data setup time no longer had room for two instructions.
- `ps2_device` began a frame 2 µs after the PC stopped inhibiting the clock, where IBM's timing asks for 50 µs.
- The flash model cleared its write-enable latch when a program or erase began. The real part clears it at the end.

## Outside decoders

`make judges` runs each co-simulation case on the simulator, writes every pin's level in every tick to a waveform
file, and gives it to a decoder. What comes back must equal what the case's host asked for. The comparison never uses
a bus model's own decoding.

| Decoder | Reads |
| --- | --- |
| [sigrok](https://sigrok.org) 0.7.2, and newer decoders of libsigrokdecode | most protocols: UART and what runs on it, I²C, SPI, CAN, USB, SWD, JTAG, PS/2, 1-Wire, DALI, CEC and others |
| [IRMP](https://www.mikrocontroller.net/articles/IRMP) | SIRC, JVC, Samsung, Sharp and Panasonic infrared |
| [Wireshark](https://www.wireshark.org) | 10BASE-T frames, their FCS, and the IPv4 header checksum |
| [rtl_433](https://github.com/merbanan/rtl_433) | Oregon Scientific |
| [rc-switch](https://github.com/sui77/rc-switch)'s receiver code | EV1527 |
| Two community decoders, for [DCC](https://github.com/FrightRisk/sigrok-DCC-Protocoll) and [SENT](https://github.com/enp6s0/sent-decoder) | NMRA DCC and SENT |
| Three decoders proposed to sigrok and not merged: [MIL-STD-1553](https://github.com/sigrokproject/libsigrokdecode/pull/28), [WS281x](https://github.com/sigrokproject/libsigrokdecode/pull/142), [CAN](https://github.com/sigrokproject/libsigrokdecode/pull/139) | `mil1553_rt`, `ws2812_lu` and `can_rx` |

A decoder that accepts anything proves nothing, so each judge also reads the same waveform with one pulse inverted,
and must reject it. All 89 judges, 69 in the co-simulation suite and 20 in the software tests, agree with the chip and
reject their damaged waveform. They cover 86 programs: some programs have two, and one judge of an image with several
programs covers them all. The controls caught two judges, for 1-Wire and the MAX7219, that had compared too little.

The proposed decoders are fetched at fixed commits. sigrok's released WS281x decoder calls a pulse a 1 only if it is
high for more than half the bit. The current WS2812 table allows half, which is what the line unit's equal cells give,
and the proposed one takes the table's own limit, 580 ns. The released CAN decoder shows data bytes in a remote frame,
which has none. The MIL-STD-1553 decoder reads one line, high while the bus is driven positive, so it cannot see a
missing negative half. The bus model checks both.

The other 21 programs have none. In the second held-out round five have a decoder: `i2s_tx`, `mdio_manager`,
`smbus_host`, `dmx512_rx` and `midi_rx`. The other eleven were judged by our bus models alone. The remaining ten are:

- `biss_c`: sigrok has none for the protocol.
- `dshot_tx`: the only decoder we found carries no licence.
- `eth_rx`: its line is made hard on purpose, with a fast sender and moved edges, and the decoder cannot follow it.
- `modbus_full`: every test of `modbus_rtu`, which is judged, runs on it too.
- `i2c_timing`, `logic_analyzer`: they report timing faults and raw edges, which no decoder gives back as a message.
  The tests compare them with the driven line itself.
- `vga_pong`, `westminster`, `seven_seg`: nothing for a protocol decoder to read.
- `puzzle_chip`: judged by the puzzle's own published waveform and by the netlist recovered from its layout ([the
  puzzle chip](26-PUZZLE-CHIP.md)).

## Bus models

A model plays the other device, enforces the limits its specification gives, and reports each violation. The programs
run against it on the simulator, and nearly all of them again with the RTL in lockstep: 85 cases, and 97 more for the
second held-out round.

A model is only as good as its reading of the specification, so each of the first 28 was compared with the published
timing tables limit by limit. [The audit](history/PROTOCOL-AUDIT.md) tightened fifteen models, and the stricter models
exposed faults in the programs, their host side and the assembler, all since fixed. It gives the edition and clause
behind each limit, and names the models it left out and what they are written from. The second round's models were
reviewed [after that round](../heldout/round2/RESULTS.md#after-the-round), and each of its programs has a [second
judge](../heldout/judges/README.md) that shares nothing with its model.

A model that cannot fail would pass a broken program. `test/mutation/judge_probe.py` instruments every comparison in
the models and records how close each case came to it, which shows the checks that no test has tripped and the limits
that no case approaches. Between them the tests trip 230 of the models' 238 protocol checks. The mutation campaign of
the [certificates](33-CERTIFICATES.md#how-far-to-trust-it) is the other half: 230 programs with a planted bug that
kept their timing were caught by a model because the protocol broke. Reading the ones that no model caught showed gaps
in four models, and closing them exposed two faulty programs. `usbpd_tx` drove its line 3.3 µs before the preamble,
where the standard allows 1 µs, and `onewire_dev` missed read slots at the shortest times a master may use. Both are
fixed.

<details>
<summary>What checks each program outside the second held-out round</summary>

| Protocol | Firmware | Checked against |
| --- | --- | --- |
| UART 8N1 at 115,200 baud (the rate is one constant) | `uart_tx`, `uart_rx` | Receiver and transmitter models held to ITU-T V.14: `uart_tx`'s rate inside the basic range (+1% to -2.5%) at every clock it builds at, every edge at a whole element, full stop elements; `uart_rx` reading the basic range's corners (fast with the stop 12.5% short, slow, nominal) at every gap from its 30-tick floor, and the extended range from 71 ticks; all 256 byte values, back-to-back frames, ±2% peer baud error; `uart_rx` on a real STM32's output at 1,200 to 921,600 baud (`test_real_devices.py`) |
| SPI controller, modes 0 to 3 | `spi_ctrl` | SPI target model held to a 3.3 V 25AA020A's AC table (clock, chip select, MOSI setup and hold; all four modes on the simulator at 19 to 50 MHz, mode 3 on the RTL) |
| I²C controller, Fast mode and Standard mode (`I2C_KHZ` 100), clock stretching, address NACK | `i2c_ctrl` | I²C target model that flags Fast-mode, or Standard-mode, timing violations against UM10204 rev. 7's Table 11, fSCL and the data valid times among them; the Fast-mode image must fail the Standard-mode check |
| I²C bulk writer, Fast mode, clock stretching | `i2c_burst` | SSD1306 display model written from the datasheet, with the UM10204 Fast-mode timing checks |
| I²C bulk writer's stream mode: a frame taken from the mailbox while the chip runs | `i2c_burst` | The same model; a host slower than the bus (SCL held low, never a short phase), a stream of no words, a NACK mid-stream with the next command still served |
| PWM sound: 8-bit samples at 11,025 a second, eight periods of an 88 kHz carrier each | `pwm_audio` | A receiver written from the format that decodes every sample and checks every rise against its schedule; the extremes 0 and 255; a ring that runs dry plays silence and counts it |
| I²C 24C02 EEPROM target, Standard and Fast mode | `i2c_eeprom` | Scripted controller that checks the target's timing against UM10204 rev. 7's Table 11 (set-up, and data valid time unless the target stretches the clock); page roll-over; other pins of the bank changing at random while the clock runs |
| I²C bus timing checker on the bus monitor ([bus monitor](22-BUS-MONITOR.md)) | `i2c_timing` | A bus model that plants timing faults at chosen clock pulses: every report must be a violation by the waveform's own edges, with its rule, kind and interval, and pulses exactly at each limit pass |
| WS2812, WorldSemi's current table (V5 to V6) | `ws2812` | LED chain model: each high and low against the table, a frame only after the 280 µs reset; sigrok's `rgb_led_ws281x` |
| 1-Wire, open-drain with timed sampling | `onewire` | 1-Wire device model (ROM read; the master's side of the DS18B20 timing table: slot, recovery, write and reset lows, a 0 valid only tRDV) |
| CAN 2.0A transmitter, 250 kbit/s | `can_tx` | Receiving node held to Bosch CAN 2.0 part B: it resynchronises with the one bit timing that Bosch writes out, the one for SLIO nodes, destuffs, checks CRC-15 and acknowledges, and measures the sender's rate (within 0.05% at five clocks from the 8.75 MHz floor, 43.5-tick bits among them) |
| PS/2 device | `ps2_device` | PS/2 host model against IBM's Figure 8 (T1 to T5): back-to-back scancodes, a host that inhibits after every frame as a real PC does (50 µs of CLK high before each frame), one that terminates a byte after any of the first ten clocks (the byte comes again whole), and one that asks to send |
| JTAG IDCODE read | `jtag_idcode` | TI SSYA002D and LM3S2678 Table 20-12, and AMD UG570. Tests cover reset from all 16 TAP states, capture and shift edges, the 14-tick TCK half-period floor and back-to-back reads. Sigrok decodes both IDCODEs. IEEE 1149.1-2013 requires purchase or subscription |
| SPI target: a 256-byte 25xx-style memory (READ, WRITE) in the tape, modes 0 and 3 up to 416 kHz, and modes 1 and 2 (`MODE`) up to 328 kHz, at 25 MHz; the limits scale with the clock | `spi_target` | SPI controller model that checks MISO setup and hold at every sampling edge (at the rated period in modes 0 and 3, the source's own bound: set up period - 51 ticks, held 36); every edge alignment at the rated period, CS_n rising after every bit, back-to-back frames, in all four modes; the default build on a mode 1 bus must fail |
| NEC infrared transmitter with 38 kHz carrier (repeat codes, extended address) and receiver | `nec_tx`, `nec_rx` | Receiver model that demodulates the carrier and checks frequency, duty and the Linux decoder's timing windows; remote-control model with ±10% clock error; transmitter → IR receiver module model → receiver loopback |
| ARM Serial Wire Debug host: JTAG-to-SWD switch, wake from dormant and TARGETSEL (SWD protocol version 2, multi-drop), DPIDR read, DP and AP reads and writes | `swd_idcode` | SW-DP target model from ADIv5.2 (IHI 0031G): WAIT retries, FAULT and ABORT, read parity errors, no-response back-off, turnaround contention, 8 idle cycles after each transaction; dormant state and multi-drop selection, with RP2040's three DPs on one bus (each selected in turn, and no answer without the wake or with a TARGETSEL that names none) |
| UART and I²C concurrently | `combo_uart_i2c` | Both models at once, on separate contexts |
| PS/2 and JTAG on bank A, SPI and UART on bank B, concurrently | `combo_two_banks` | All four models at once; the bank B ones see only the split pins |
| Westminster Quarters, the hour chime of Big Ben, on a buzzer on bank B | `westminster` | Note decoder at a hundredth of real time: all 17 notes in order, each at its pitch (within 0.2%) and length, and every silence to the tick |
| Logic analyser and replay | `logic_analyzer`, `replay` | Tick-exact replay of a captured UART trace; a too-dense trace is refused; streaming capture past the tape's size on the simulator, the RTL (with a host reading during the run) and through the chip's pins |
| UART and MIDI OUT from timing tables | `uart_tx_gen`, `midi_tx` | UART receiver model at 115,200 and 31,250 baud, holding `uart_tx_gen` to V.14's basic range; asserts keep `uart_tx_gen` inside that range and `midi_tx` inside MIDI's ±1% at every clock either builds at |
| DMX512 from a timing table | `dmx512_tx` | DMX receiver model held to ANSI E1.11's transmitter limits (Table 6): start code and 511 slots, the bit time from every edge, break, mark after break, break to break, at most 513 slots, stop bits high |
| WS2812 from a timing table, colours in the tape | `ws2812_gen` | LED chain model: each high and low against WorldSemi's current table (V5 to V6) |
| NEC infrared from a timing table | `nec_tx_gen` | NEC receiver model: carrier, pulse counts, every burst position |
| Seven-segment animation on the demo board's display | `seven_seg` | Every frame on bank B, in order, to the tick |
| VGA Pong, 640x480 at 59.5 Hz with a 25 MHz core clock, on bank B ([Pong](21-PONG.md)) | `vga_pong` | A monitor's view of the pins: VESA sync timing, every pixel of two frames against a model of the game, black blanking, 14 game steps against the model and stated outcomes; the first frame through the chip's pins on the RTL and the final netlist, with the telemetry equal to the certificate |
| Pong on a 128x64 SSD1306 OLED over I²C, four contexts with one program page each: display engine, game, text and menu | `oled_disp`, `oled_pong`, `oled_text`, `oled_menu` | SSD1306 model with the Fast-mode timing checks; every picture, the whole display RAM, against a model that draws the screens from the firmware's rules and plays the game |
| CAN 2.0A and 2.0B receiver on the line unit: standard, extended and remote frames, CRC-15 checked from the line unit's CRC register | `can_rx` | Bus model playing frames back to back at Bosch's three bits of intermission from nodes 0.5% and 1.58% slow or fast, at 250 kbit/s, 500 kbit/s and 1 Mbit/s, and at the 12-tick floor; bad CRCs, frames cut by an error flag, DLC over 8 |
| DShot600 for four ESCs from one context, 600 kbit/s exactly at the default 25 MHz (bits of 42, 42 and 41 ticks), and bidirectional DShot | `dshot_tx` | ESC models that check every pulse width, bit period and CRC; frame period to the tick through host updates; also at 24 MHz, where every bit is 40 ticks |
| SENT (SAE J2716) sensor, with or without a pause pulse | `sent_tx` | Receiver model that calibrates from the sync pulse and checks the recommended CRC-4 (and the CRC against polynomial division); frames back to back to the tick, values changing mid-run never mixing frames; the community `sae_j2716_sent` decoder, with a pause pulse |
| HDMI-CEC adapter: follower and initiator | `cec` | CEC device model held to HDMI 1.3's CEC supplement: every bit in its windows, acknowledgement of its own address only, broadcast never driven, line errors notified with a 3.6 ms low, sending with arbitration (the loser follows and acknowledges the winning frame, then retries), retransmission after a refusal or a notified error, Table 4's signal free time before every frame (7 to 10 bit periods after its own, 5 to 7 as a new initiator, 3 to 5 for a retry), a host-set logical address; a real Sony TV and Denon amplifier read block for block as the model reads them |
| DALI control gear (IEC 62386-102 commands and queries) | `dali` | Controller model held to IEC 62386-101 edition 2's tables as Renesas reproduces them: the gear driven at nominal and ±10% bit timing and at the receiver's corners (every half bit 333.3 or 500 µs, alternating, or at random between); levels, OFF, RECALL, queries answered 7.5 ms after the forward frame's last edge, every backward-frame interval inside the transmitter's half and double half bit; no frame taken before its stop condition; other addresses, groups, broadcast |
| USB 1.1 low-speed HID keyboard on the line unit | `usb_hid` | USB 2.0 rev. 2.0, 7.1, Table 7-10 and 8.4: device symbol timing, EOP, packet framing and turnaround. Minimum host gaps, receiver EOP down to 17 ticks, reset, keep-alive, dribble, clock stress and planted controls. Sigrok decodes the packets, and Linux enumerates the simulated chip over USB/IP and receives typed text |
| CAN 2.0A at 1 Mbit/s on the line unit | `can_tx_lu` | CAN bus model held to Bosch CAN 2.0 part B (resynchronises, destuffs, checks the CRC-15, acknowledges, measures the rate) at 40 MHz. On a bus shared with a second sending node, back to back and with pauses, at 250, 500 and 1,000 kbit/s: no frame of either disturbed or lost, and the lower identifier first when both start in one bit. A frame that a node rejects, up to the last bit of its end, is sent again |
| 10BASE-T Ethernet transmitter: link pulses, preamble, SFD, the CRC-32 frame check sequence | `eth_tx` | IEEE 802.3-2012 clauses 4, 7 and 14. Digital Manchester, minimum frame and gap, TP_IDL and normal link pulses during host pauses, with sigrok's `ook` decoder and `tshark` as outside judges |
| 10BASE-T Ethernet receiver on the line unit's cell decoder, with both-edge sampling | `eth_rx` | At 50 MHz the test frames decode byte for byte with relative clock offsets of 100 or 200 ppm either way and up to 10 ns of jitter per edge. The tests check the FCS against zlib |
| UDP over IPv4 over 10BASE-T | `udp_tx` | The same line checks as `eth_tx`, plus the IPv4 header and checksum, UDP header and payload, and `tshark` |
| LIN commander frames at 19,200 baud | `lin_tx` | Responder-side model held to LIN 2.2A: break and delimiter of at least 13 and 1 nominal bits, sync, identifier parity, enhanced and classic checksums, header and response maxima, the commander's rate within 0.5%; every edge within half a tick of its place at five clocks from the 653 kHz floor |
| Modbus RTU server: functions 03, 06 and 16, exceptions 01 to 03 | `modbus_rtu` | Client bus model from Modbus over Serial Line V1.02: reads and writes, broadcast, the longest frames, bad frames dropped, gaps between characters (a frame with more than t1.5 inside it dropped, at 19200 and 115200 baud), each reply t3.5 after its request and without gaps over t1.5, parity modes, a slow baud rate and clock error |
| Modbus RTU server with the whole data model: functions 01 to 06, 15, 16 and 23, exceptions 01 to 03 | `modbus_full` | Every test of `modbus_rtu`, and its own for the coils, the input tables and function 23 |
| S.BUS receiver: 16 channels, two digital channels, frame-lost and failsafe, decoded into the tape | `sbus_rx` | S.BUS sender model: the flags and the S.BUS2 footer, bad frames dropped, not inverted, back to back |
| Eight RC servo pulses per 22 ms frame, widths from the host in microseconds | `servo` | Every width and the frame period, at 8 and 25 MHz |
| Write-only SPI at line rate on the line unit, every mode, 10 Mbit/s at 40 MHz | `spi_tx` | SPI target model held to a W25Q80DV's AC table: SCK's idle level at CS_n edges, its period and phases, CS_n's setup, hold and high time, MOSI set up before and held after each sampling edge |
| SPI sniffer on the line unit's external-clock receiver, the chip only listening | `spi_sniff` | SPI controller model writing to a target, in every mode: each frame bit for bit from MOSI, frames that open with a 1, a clock of 2 ticks a bit, pauses inside a frame, a long quiet |
| WS2812 from one line-unit SEND | `ws2812_lu` | LED chain model: every pulse against WorldSemi's current table (V5 to V6) |
| Frequency, period and duty by reciprocal counting on the capture unit | `freq_meter` | Exact to one tick per gate; resolution below one tick, a gate across an epoch boundary, a signal too fast for it flagged |
| Quadrature encoder, x4, from capture records | `quadrature` | Forward and back, bursts and the sustained rate, an illegal step and an overrun flagged |
| Sony SIRC, RC5, JVC and EV1527 remotes, NMRA DCC and Wiegand 26 output, from timing tables ([Protocols as data](18-PROTOCOLS-AS-DATA.md)) | `sirc_tx`, `rc5_tx`, `jvc_tx`, `ev1527_tx`, `dcc_tx`, `wiegand_tx` | A receiver model for each; lockstep |
| Philips RC-6 mode 0 infrared from a timing table | `rc6_tx` | RC-6 receiver model and sigrok's `ir_rc6` decoder; lockstep at 8 MHz |
| LIN 2.x responder: break and sync, identifier parity, published IDs answered with the enhanced or classic checksum computed on the chip | `lin_resp` | Commander and frame receiver models (LIN 2.x worked values, a 10-bit break and a bad parity not answered, a commander 2% fast or slow, the response space and its rate within a responder's 1.5%, headers at LIN 2.2A's longest, a break where the identifier is expected, and the sample window at the 1.335 MHz floor) and sigrok's `lin` decoder |
| EM4100 logic-level Manchester waveform at RF/64 | `em4100_tag` | EM4100 Figure 6 and EM4200's compatible mode. Tests cover the header, row and column parity, stop bit and uninterrupted repetition during a split host update. Sigrok's `em4100` decoder and eleven off-air captures check decoding |
| Wiegand panel receiver, up to 64 bits | `wiegand_rx` | Reader model at the interface's limits (20 and 100 µs pulses, 200 µs and 20 ms intervals), a stuck line flagged, and the chip's own `wiegand_tx` on another context |
| USB Power Delivery transmitter: BMC, 4b5b, the CRC-32 computed on the chip | `usbpd_tx` | USB PD 3.3 v1.0 chapter 5. The digital CC judge checks rate and drift, preamble polarity, both EOP tails, drive and release, and the 25 µs minimum frame gap. Zlib checks the CRC and sigrok decodes the packets independently |
| DCF77 ordinary-minute time code | `dcf77_tx` | PTB time code and Figure 5. Checks 100/200 ms marks, one-second cadence, the omitted second 59, fixed bits, BCD, zone bits and parity. Firmware computes parity and repeats a missing frame with an IRQ. Sigrok and two off-air recordings check decoding |
| SD card host in SPI mode: CMD0, CMD8, CMD59, ACMD41, CMD58, CMD17, CRC7 and CRC-16 on the chip | `sd_spi` | SD Part 1 v9.10 and SanDisk's SPI timing table. Initial clocks, rate through readiness, eight fill bytes before R1, slow initialization, delayed and corrupted data blocks, and sigrok's `sdcard_spi` decoder |
| 1-Wire device in the DS18B20 role: presence, Read, Match, Skip and Search ROM, scratchpad, both CRC-8s on the chip | `onewire_dev` | Bus master model at AN126 timing and at the device's limits, with AN187's search; sigrok's `onewire_link` and `onewire_network` decoders |
| AVR in-system programmer (ATmega328P serial downloading) | `avr_isp` | Microchip DS40002061B section 28.8 and Table 29-13. Checks RESET, the enable wait and echo, clock and MOSI timing, low/high page loads, RDY/BSY polling and re-entry. Sigrok's `avr_isp` checks the exchange |
| Qi power receiver communications (Baseline Protocol): differential bi-phase, SIG, ID, CFG, CE, RP8, EPT | `qi_rx` | Power Transmitter model written from Qi v1.3: every bit, parity and checksum, tWake, tStart, CE interval, the spacing after a CE, loss of the Power Signal; sigrok's `qi` decoder |
| SPI NOR flash programmer: JEDEC ID, Read Data, Page Program and Sector Erase | `spi_flash` | W25Q80DV Revision H sections 8.5 and 9.6. Checks per-opcode timing, continuous reads and status, page-buffer wrap, and write refusal after a BUSY timeout. Flashrom replay and sigrok check command behavior |
| MAX7219 LED display driver, chains of up to 8, numbers divided into decimal on the chip | `max7219` | MAX7219 chain model written from the datasheet (packet alignment, tCH, tCL, tCP, tDS, tCSW, tLDCK, code B) and sigrok's `max7219` decoder |
| Stepper motion: STEP and DIR with a linear speed ramp (AVR446) computed on the chip | `stepper` | Step/direction model with the A4988's logic timing; the ramp checked against physics (the acceleration from v² = 2As, to 2%); sigrok's `stepper_motor` decoder |
| nRF24L01+ transmitter (Enhanced ShockBurst: auto-acknowledge, retransmits, MAX_RT) | `nrf24_tx` | Radio model written from the Product Specification (SPI commands, registers, Thce, Tpd2stby, Tpece2csn, time on air, ARD and ARC) and sigrok's `nrf24l01` decoder |
| Morse code keyer (ITU-R M.1677-1) | `morse` | Listener written from the Recommendation: every key-down and gap in dots, to 1%; sigrok's `morse` decoder |
| Samsung32, Sharp and Panasonic (Kaseikyo) infrared from timing tables; Sharp's frame and its inverted partner 40 ms later; Panasonic's vendor code and its parity nibble written in the table, the host word holding the rest | `samsung_tx`, `sharp_tx`, `panasonic_tx` | A receiver model for each, written from the datasheet or the IRMP and IRremote figures: carrier, every burst and space, the data byte's complement, Sharp's pair, both Kaseikyo parities; a planted wrong vendor bit seen; IRMP; lockstep at 2 MHz |
| WS2801 LED chain, clock and data, from a timing table | `ws2801_tx` | Chain model: every bit sampled on CKI's rising edge, 24 bits an LED, the 500 µs latch; at 25, 33 and 50 MHz; sigrok's `spi` and `rgb_led_spi` |
| XY2-100 galvo scanner: clock and sync, the X and Y streams and a frame builder in four contexts, parity on the chip | `xy2_100` | Scanner model from the protocol's timing: every 20-bit frame of both axes and its parity; a host figure with every parity; planted parity and late-data bugs caught; sigrok's `xy2-100`; at every clock from 40 to 50 MHz in 2 MHz steps |
| SAE J1850 VPW (the GM OBD-II bus): pulse widths, start and end of frame, the CRC-8 computed on the chip from a nibble table | `j1850_vpw` | Receiver model from Motorola/Freescale and TI VPW application notes: every pulse's width and polarity, SOF, EOD, the 11-byte limit, the full interframe space before a waiting frame, the CRC against the catalogue's CRC-8/SAE-J1850; planted CRC, pulse and spacing bugs caught; sigrok's `sae_j1850_vpw`; lockstep at 4 MHz |
| Oregon Scientific v2.1 sensor (THGR122NX): Manchester with doubled bits, the reading in BCD, the checksum computed on the chip, the message sent twice | `oregon_tx` | Weather-station model: preamble, sync, every doubled bit, the checksum, negative temperatures and low battery; planted checksum and doubling bugs caught; rtl_433 and sigrok's `ook_oregon`; lockstep at 200 kHz |
| FlexRay static frame at 2.5 Mbit/s: TSS, FSS, a BSS before every byte, header CRC-11 and frame CRC-24 computed on the chip | `flexray_tx` | Receiver model with the specification's bit strobing: both CRCs (checked against the specification's examples), the sync and startup indicators, payload lengths; planted CRC, FSS and BSS bugs caught; sigrok's `flexray`; at every clock from 25 to 50 MHz in 2.5 MHz steps |
| STM8 SWIM host: entry, synchronisation, SWIM_CSR write and reads of up to eight bytes | `swim_host` | ST UM0470 rev. 4, sections 3.2–3.6. Checks the 16 µs entry low, both pulse rates, sync width and the 300 ns quiet time. Tests cover immediate ACK and data handoff, parity and missing targets. Sigrok's `swim` checks entry and the byte transcript |
| MIL-STD-1553B remote terminal (held-out round): Manchester II at 1 Mbit/s, receive and transmit of 1 to 32 words, broadcast and selected mode replies | `mil1553_rt` | Revision B clauses 4.3.3–4.5.2. The controller model checks crossings, parity, status fields and the 4–12 µs response window. The 4 µs command gap is tested after silent receive paths at 40–50 MHz in 2 MHz steps |
| S/PDIF transmitter (held-out round): biphase mark on the line unit, preambles, validity, channel status with its CRCC | `spdif_tx` | Receiver model from EBU Tech 3250 (preambles, parity, the block of 192 frames, validity on underrun); sigrok's `spdif` |
| 93xx46 Microwire EEPROM host (held-out round), x8 and x16 | `microwire_93c46` | Microchip DS20001749L Table 1-2. Tests cover READ, WRITE, ERASE, ERAL, WRAL, EWEN and EWDS, clock and DI timing at deselection, data sampling at the 16-tick half-period and the busy poll. Sigrok's `microwire` and `eeprom93xx` check the transcript |
| DHT22 (AM2302) sensor host (held-out round) | `dht22` | Aosong V1.0 Table 7. Tests cover the start and retry spacing, 10–200 µs response delay, 40 data bits, checksum and final release at minimum, typical, maximum and random timing. Sigrok's `am230x` checks decoded readings |
| BiSS C encoder master, point to point (held-out round): INIT, process data, CDS, CRC-6 and timeouts | `biss_c` | BiSS C rev. D2 and AN3 rev. E3. Tests cover INIT and error recovery, 80 kHz clock floor, stable line delays up to 40 µs, both timeout types and 1–31 data bits. It samples at a fixed phase of its clock, so the jitter it takes depends on the delay of the line |
| PS/2 host on the keyboard port (held-out round): request to send, both directions, parity, the slow host holding CLK low | `ps2_host` | Keyboard model from IBM's PS/2 references, 84F9735 and the 101/102-key keyboard's of October 1990 (T1 to T9 at minimum, typical, maximum and random timing; Echo, Reset, Read ID, Set indicators; a keyboard that looks for a request only every 10 ms and answers 20 ms later); sigrok's `ps2` |
| SNES controller reader (held-out round): latch and 16 clocked bits plus the 17th-bit connection test | `snes_pad` | Pad model from the CD4021B data sheet's 5 V limits (the pad's shift register); sigrok's `spi` |
| M-Bus slave, data link layer (held-out round): SND_NKE, SND_UD, REQ_UD2 with RSP_UD, addresses 254 and 255, 8E1 at 300 to 38400 baud | `mbus_slave` | Master model from "The M-Bus: A Documentation" (telegram formats, check sum, no reply sooner than 11 bit times, faulty telegrams unanswered); sigrok's `uart` |
| The [puzzle chip](26-PUZZLE-CHIP.md)'s emulation | `puzzle_chip` | The puzzle's published waveform, and the netlist recovered from its layout |

</details>

The [second round's results](../heldout/round2/RESULTS.md) list the same for its sixteen protocols, and the [third's
briefs](../heldout/round3/briefs) for its six.

## Slower pins

The simulations give the pins no delay. A chip adds its pads and a board, on the way out and again on the way back,
and a protocol that drives a pin and then samples the answer pays for both. `make pad-audit` therefore repeats every
case with each pin delayed by one, two and three ticks in each direction, and `COSIM_CASES=round2 make pad-audit`
those of the second round.

Of the 182 cases 180 pass with three ticks each way. One is `ssi_master` at 893 kHz with an encoder whose data comes
500 ns after the clock edge: half a period is 560 ns, and the 60 ns left are less than one tick each way at 25 MHz.
The other is `usb_hid`: it answers 6.2 bit times after the host's packet where USB allows 6.5, which leaves two ticks,
83 ns at its 24 MHz clock, in each direction. With an understudy it answers a tick later, and two ticks each way then
reach the 6.5 exactly. The delay of this process's pads is not characterised, so these are margins and not a claim
about the pads.

## Limits

- For 53 of the table's 68 rows the strongest partner is a bus model, so no device of that kind has been at the other
  end. Seven of those models were checked on recordings of one.
- `i2c_eeprom` stretches the clock before each acknowledge and each bit of a read. I²C allows it, but a real 24C02
  does not do it, and a controller that forbids stretching will not work with it.
- The second held-out round's programs and their tests were drafted in one AI session, under the authors' supervision
  and review, so a program and its test can share a misreading. A review the next day found faults in thirteen of the
  sixteen that their cases had missed ([the list](../heldout/round2/RESULTS.md#after-the-round)). All are fixed. The
  [second judges](../heldout/judges/README.md), written after that review, catch every one of the thirteen.
- Levels, edge rates and noise are outside every test here. They belong to the board.
