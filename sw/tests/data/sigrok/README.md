# Recordings of real devices

Logic analyser recordings from [sigrok-dumps](https://github.com/sigrokproject/sigrok-dumps), whose README says:
"Unless noted otherwise, all dump files are hereby released into the public domain by their authors." We use them for
two things. The [learning tools](../../../../docs/20-LEARN.md) have to understand transmitters nobody here built, and
the [bus models](../../../../docs/31-PROTOCOLS.md#recordings-of-real-devices) that judge our programs have to accept
devices that work.

Paths are those in sigrok-dumps. A `*` stands for several files of one folder.

## Remote controls

[`test_esclearn.py`](../../test_esclearn.py) learns each one, decodes it, and compares the result with sigrok's own
decoder where sigrok has one that reads the file.

| File | From | What it is |
| --- | --- | --- |
| `nec_enter.sr` | `ir/nec/joy-it_sbc-irc01/joy_it_sbc_irc01_enter_no_repeat.sr` | NEC remote, one button pressed 5 times. Probe 0 demodulated, probe 1 with the 38 kHz carrier |
| `nec_all.sr` | `ir/nec/joy-it_sbc-irc01/joy_it_sbc_irc01_all.sr` | The same remote, every button, with repeat codes |
| `nec_extended.sr` | `ir/nec/extended/unknown_ceiling_light.sr` | Extended NEC with a 16-bit address, a ceiling light's remote |
| `nec_matsui.sr` | `ir/nec/hama_8in1/tv_matsui_0001/tv_matsui_0001_button_power_hold_3x.sr` | Matsui TV standby, held 3 times. Probe 6 demodulated, probe 7 raw |
| `rc5_button1.sr`, `rc5_button2.sr`, `rc5_standby.sr` | `ir/rc-5/hama_8in1/vcr_philips_0082_button*_hold.sr` | Philips RC-5, a video recorder's buttons 1, 2 and standby, held. Probe 0 raw, probe 1 demodulated |
| `rc5_bogus.sr` | `ir/rc-5/hama_8in1/vcr_philips_0082_button1_hold_one_bogus_packet.sr` | Button 1 with one bad packet at the receiver. Probe 0 demodulated, probe 1 raw |
| `sirc1.sr`, `sirc2.sr` | `ir/sirc/sirc-1.sr`, `sirc-2.sr` | Sony SIRC, 20-bit frames |
| `pt2262_three_a.sr`, `pt2262_abcd.sr` | `rc/pt2262/maplin_l95ar/maplin_l95ar_three_a.sr`, `…_a_b_c_d_on.sr` | PT2262 remote of a 433 MHz socket through an RR3 receiver: button A three times, and buttons A to D |

The Joy-IT remote's timing is outside the 5% that sigrok's `ir_nec` allows, as the recording's own README says, and
sigrok-cli 0.7.2 misreads it. For that one the test uses NEC's redundancy: the address and its complement, and every
command byte and its complement.

## Devices against the bus models

[`test_real_devices.py`](../../test_real_devices.py) plays each onto the pins of the simulated chip or into the model
that judges our programs. The four NEC recordings above are played to `nec_rx` there as well.

| File | From | What it is |
| --- | --- | --- |
| `can_mcp2515_125k_*.sr` | `can/microchip_mcp2515dm-bm/` | CAN: a Microchip MCP2515DM-BM board at 125 kbit/s, on the controller's CAN_RX pin. One standard message, one extended, 25% and 100% bus load. 4 MHz |
| `cec_sony_denon_off.sr`, `cec_sony_yamaha_arc.sr` | `cec/tv_sony_amp_*.sr` | HDMI-CEC: a Sony TV with a Denon amplifier, switched off, and with a Yamaha one on ARC. 1 MHz |
| `dali_rako_query_ballast.sr` | `dali/rako_rsrdali/rako_rsrdali_query_ballast.sr` | DALI: a Rako RSR-DALI controller asking a ballast, with its answers. 100 kHz |
| `dcc_easycontrol_*.sr` | `dcc/easycontrol/decoder_*.sr` | NMRA DCC: a tams EasyControl station through a B-2 booster. Locomotive 2's light, and accessory decoders 120 and 121, 133, 140 and 310. 1 MHz |
| `dcf77_pollin_120s.sr`, `dcf77_pollin_1800s.sr` | `dcf77/pollin_dcf1_module/` | DCF77: a Pollin DCF1 receiver off the air in January 2012, 2 and 30 minutes. 1 MHz |
| `em4100_*_card.sr`, `*_keyfob.sr`, `*_glass.sr` | `rfid/em4100/rdm630/` | EM4100: ten tags read by an RDM630 module, its RFID pin and its serial output at 9600 baud. 1 MHz |
| `em4100_0200f5ed8d_coil.sr` | `rfid/em4100/rfid_copier/em4100_0200f5ed8d.sr` | EM4100: one tag at a reader's coil. 2 MHz |
| `i2c_24lc02b_fx2_hantek6022be.sr` | `i2c/eeprom_24xx/microchip_24lc02b/hantek_6022be_powerup.sr` | I²C: the Cypress FX2 in a Hantek 6022BE reading its 24LC02B at power-up. 8 MHz |
| `i2c_x24c02_dual_tds744a.sr` | `i2c/eeprom_24xx/xicor_x24c02/x24c02_dual.sr` | I²C: inside a Tektronix TDS 744A, two X24C02 EEPROMs at 0x50 and 0x51 and probes of 0x52. 2 MHz |
| `max7219_arduino_4x_cascaded.sr` | `spi/max7219/max7219_4x_cascaded_chips.sr` | MAX7219: an Arduino UNO driving four in a chain with the sketch of Sebski123/MAX72xx-Sigrok, three deliberate errors included. 2 MHz |
| `modbus_brainchild_io16do.sr` | `uart/modbus_rtu/brainchild_io_16do/brainchild-io-16do.sr` | Modbus RTU: a PC with minimalmodbus polling a Brainchild IO-16DO module at 19,200 baud 8E1, functions 1 to 6, 15 and 16, on the inverted RS-232 side. 1 MHz |
| `onewire_2xds18b20_stm32.sr` | `onewire/ds18b20/2xds18b20.sr` | 1-Wire: an STM32F103 with two DS18B20s. Search, match, scratchpad reads, writes and copies, conversions. 1 MHz |
| `pd_apple_*.sr` | `usb_power_delivery/macbook_2015/` | USB PD: a 2015 MacBook with Apple's AV adapter and with its power brick. 2.4 MHz |
| `pd_hdmi_dongle.sr`, `pd_power_supply_20V.sr` | `usb_power_delivery/pixel_2015/` | USB PD: a 2015 Pixel with an HDMI dongle and with a 20 V supply. 2.4 MHz |
| `pd_thinkpad_*.sr` | `usb_power_delivery/thinkpad_yoga_370/` | USB PD: a ThinkPad Yoga 370 with an Anker power bank, its plug turned during the capture, with an Aukey 45 W supply, and through a dongle. 4 and 6 MHz |
| `pd_zy12pds_*.sr` | `usb_power_delivery/zy12pds_sink_module/` | USB PD: a ZY12PDS trigger module with an unbranded 65 W supply and with an Anker power bank. 4 and 6 MHz |
| `ps2_keyboard_asdfgh_pc_inhibits.sr` | `ps2/keyboard/ps2_keyboard_asdfgh.sr` | PS/2: a keyboard typing a s d f g h into a PC that inhibits after every frame. 24 MHz |
| `ps2_keyboard_asdfgh_no_inhibit.sr` | `ps2/keyboard/ps2_keyboard_asdfgh_no_inhibit.sr` | PS/2: the same keys with a passive PC. Its README lists a to g, and h is there too. 24 MHz |
| `qi_nexus5.sr` | `qi/gpmq8005a-nexus5/gpmq8005a-nexus5.sr` | Qi: a Nexus 5 on a GPMQ8005A transmitter, demodulated. 1 MHz |
| `qi_noname_samsung5.sr` | `qi/noname-samsung5/noname-samsung5.sr` | Qi: an unbranded receiver for a Samsung phone. Its bits last 545 µs, outside the specification. 250 kHz |
| `sd_spi_cmd17_sigrok_rocks.sr` | `sdcard/spi_mode/cmds/cmd17.sr` | SD card in SPI mode: CMD17 reading a block that starts "Sigrok rocks". 24 MHz |
| `sd_spi_xmore_512mb_read_3blocks.sr` | `sdcard/spi_mode/xmore_512mb/xmore_512mb_read_3blocks_A.sr` | SD card in SPI mode: an xmore 512 MB card, initialisation, CSD and three blocks. 4 MHz |
| `sent_motor_position_3us.sr` | `sent/SENT2010_03p0us_6dn_pp_nsp_A6.sr` | SENT: a motor position sensor with 3 µs ticks, six data nibbles and a pause pulse. 100 MHz |
| `spiflash_mx25l1605d_flashrom_*.sr` | `spi/mx25l1605d/mx25l1605d_*.sr` | SPI flash: flashrom on an FT2232H reading, writing and erasing a Macronix MX25L1605D. 25 MHz |
| `stepper_grbl_3.sr` | `stepper_motor/grbl_cnc/grbl_cnc_3.sr` | Step pulses: GRBL on the Y axis of a CNC machine. 2 MHz |
| `stepper_smoothieware.sr` | `stepper_motor/smoothieware/smoothieware.sr` | Step and direction: Smoothieware running the `test.gcode` of that folder, X and Y. 12 MHz |
| `swd_nrf51822_stlink_*.sr` | `swd/stlink_openocd/` | SWD: OpenOCD 0.9.0 through an ST-Link V2 starting up a Nordic nRF51822, and then also writing 20 words of 0xABBABEEB into its RAM. 8 MHz |
| `swd_nrf51822_ftdi_*.sr` | `swd/ftdi_openocd/` | SWD: the same two sessions through an FTDI adapter with OpenOCD's resistor hack. The captures begin on a rising SWCLK edge. 4 MHz |
| `uart_gps_mtk3339_9600.sr` | `uart/gps/mtk3339/mtk3339_8n1_9600.sr` | UART: an MTK3339 GPS module sending NMEA at 9600 baud 8N1. 200 kHz |
| `uart_stm32_8n1_*.sr` | `uart/hello_world/8n1/hello_world_8n1_*.sr` | UART: an Olimex STM32-H103 sending "Hello World!\r\n" at eleven rates from 1200 to 921,600 baud. 625 kHz to 5 MHz |
| `wiegand36_8a640910.sr` | `wiegand/36bit/wiegand-8a640910.sr` | Wiegand: a 13.56 MHz card reader's D0 and D1. Its notes say 36 bits, and the frames have 34. 20 kHz |
