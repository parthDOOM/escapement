# The protocols in the library

The 107 library programs in [`firmware/`](../firmware/) implement **62 protocols**, and 69 with the 7 signalling standards below that a reader may not call protocols. Each is a program, certified by `escert` and run against a model of the device at the other end ([04-VERIFICATION](04-VERIFICATION.md)).

A protocol counts once however many programs implement it, in whatever role (controller, target, sniffer) or direction. A device's command set over a generic bus counts as that bus: the MAX7219, the nRF24L01+, SPI flash and the SD card over SPI, the SSD1306 display over I2C. A standard with its own specification on top of another counts on its own: SMBus, Modbus RTU, UDP/IPv4. 96 programs implement a protocol; the other 11 are instruments, applications, demos, or library programs combined into one image, listed at the end, as is the bench's replay player.

This page is made by [`scripts/protocols.py`](../scripts/protocols.py), and `sw/tests/test_protocols.py` fails if a program in `firmware/` is in no group, or in two, or if this page is out of date.

| Protocol | Programs |
| --- | --- |
| 1-Wire | [`onewire`](../firmware/onewire.asm), [`onewire_dev`](../firmware/onewire_dev.asm) |
| 10BASE-T Ethernet | [`eth_rx`](../firmware/eth_rx.asm), [`eth_tx`](../firmware/eth_tx.asm) |
| ARM Serial Wire Debug | [`swd_idcode`](../firmware/swd_idcode.asm) |
| AVR serial programming | [`avr_isp`](../firmware/avr_isp.asm) |
| BiSS C | [`biss_c`](../firmware/biss_c.asm) |
| CAN | [`can_rx`](../firmware/can_rx.asm), [`can_tx`](../firmware/can_tx.asm), [`can_tx_lu`](../firmware/can_tx_lu.asm) |
| DALI | [`dali`](../firmware/dali.asm) |
| DCF77 time code | [`dcf77_tx`](../firmware/dcf77_tx.asm) |
| DHT22 single wire | [`dht22`](../firmware/dht22.asm) |
| DMX512 | [`dmx512_rx`](../firmware/dmx512_rx.asm), [`dmx512_tx`](../firmware/dmx512_tx.asm) |
| DShot | [`dshot_tx`](../firmware/dshot_tx.asm) |
| EM4100 RFID | [`em4100_tag`](../firmware/em4100_tag.asm) |
| EV1527 remote (433 MHz) | [`ev1527_tx`](../firmware/ev1527_tx.asm) |
| FlexRay | [`flexray_tx`](../firmware/flexray_tx.asm) |
| HD44780 LCD bus | [`hd44780`](../firmware/hd44780.asm) |
| HDLC | [`hdlc`](../firmware/hdlc.asm) |
| HDMI-CEC | [`cec`](../firmware/cec.asm) |
| I2C | [`i2c_burst`](../firmware/i2c_burst.asm), [`i2c_ctrl`](../firmware/i2c_ctrl.asm), [`i2c_eeprom`](../firmware/i2c_eeprom.asm), [`i2c_timing`](../firmware/i2c_timing.asm), [`oled_disp`](../firmware/oled_disp.asm) |
| I2S | [`i2s_tx`](../firmware/i2s_tx.asm) |
| IO-Link | [`iolink_device`](../firmware/iolink_device.asm) |
| ISO 7816-3 smart card | [`iso7816_reader`](../firmware/iso7816_reader.asm) |
| Joybus | [`joybus_console`](../firmware/joybus_console.asm) |
| JTAG | [`jtag_idcode`](../firmware/jtag_idcode.asm) |
| JVC infrared | [`jvc_tx`](../firmware/jvc_tx.asm) |
| KNX TP1 | [`knx_tx`](../firmware/knx_tx.asm) |
| LIN | [`lin_resp`](../firmware/lin_resp.asm), [`lin_tx`](../firmware/lin_tx.asm) |
| M-Bus | [`mbus_slave`](../firmware/mbus_slave.asm) |
| MDIO | [`mdio_manager`](../firmware/mdio_manager.asm) |
| Microwire | [`microwire_93c46`](../firmware/microwire_93c46.asm) |
| MIDI | [`midi_rx`](../firmware/midi_rx.asm), [`midi_tx`](../firmware/midi_tx.asm) |
| MIL-STD-1553B | [`mil1553_rt`](../firmware/mil1553_rt.asm) |
| Modbus RTU | [`modbus_full`](../firmware/modbus_full.asm), [`modbus_rtu`](../firmware/modbus_rtu.asm) |
| Morse code (signalling standard) | [`morse`](../firmware/morse.asm) |
| NEC infrared | [`nec_rx`](../firmware/nec_rx.asm), [`nec_tx`](../firmware/nec_tx.asm), [`nec_tx_gen`](../firmware/nec_tx_gen.asm) |
| NMRA DCC | [`dcc_tx`](../firmware/dcc_tx.asm) |
| Oregon Scientific v2.1 | [`oregon_tx`](../firmware/oregon_tx.asm) |
| Panasonic (Kaseikyo) infrared | [`panasonic_tx`](../firmware/panasonic_tx.asm) |
| PROFIBUS DP data link | [`profibus_master`](../firmware/profibus_master.asm) |
| PS/2 | [`ps2_device`](../firmware/ps2_device.asm), [`ps2_host`](../firmware/ps2_host.asm) |
| Qi communications | [`qi_rx`](../firmware/qi_rx.asm) |
| Quadrature encoder (signalling standard) | [`quadrature`](../firmware/quadrature.asm) |
| RC servo pulses (signalling standard) | [`servo`](../firmware/servo.asm) |
| RC-MM infrared | [`rcmm_tx`](../firmware/rcmm_tx.asm) |
| RC5 infrared | [`rc5_tx`](../firmware/rc5_tx.asm) |
| RC6 infrared | [`rc6_tx`](../firmware/rc6_tx.asm) |
| S.BUS | [`sbus_rx`](../firmware/sbus_rx.asm) |
| S/PDIF | [`spdif_tx`](../firmware/spdif_tx.asm) |
| SAE J1850 VPW | [`j1850_vpw`](../firmware/j1850_vpw.asm) |
| Samsung infrared | [`samsung_tx`](../firmware/samsung_tx.asm) |
| SDI-12 | [`sdi12_sensor`](../firmware/sdi12_sensor.asm) |
| SENT | [`sent_tx`](../firmware/sent_tx.asm) |
| Sharp infrared | [`sharp_tx`](../firmware/sharp_tx.asm) |
| SMBus (signalling standard) | [`smbus_host`](../firmware/smbus_host.asm) |
| SNES controller | [`snes_pad`](../firmware/snes_pad.asm) |
| Sony SIRC infrared | [`sirc_tx`](../firmware/sirc_tx.asm) |
| SPI | [`max7219`](../firmware/max7219.asm), [`nrf24_tx`](../firmware/nrf24_tx.asm), [`sd_spi`](../firmware/sd_spi.asm), [`spi_ctrl`](../firmware/spi_ctrl.asm), [`spi_flash`](../firmware/spi_flash.asm), [`spi_sniff`](../firmware/spi_sniff.asm), [`spi_target`](../firmware/spi_target.asm), [`spi_tx`](../firmware/spi_tx.asm) |
| SSI | [`ssi_master`](../firmware/ssi_master.asm) |
| STEP/DIR (signalling standard) | [`stepper`](../firmware/stepper.asm) |
| STM8 SWIM | [`swim_host`](../firmware/swim_host.asm) |
| TM1637 two-wire | [`tm1637`](../firmware/tm1637.asm) |
| UART | [`uart_rx`](../firmware/uart_rx.asm), [`uart_tx`](../firmware/uart_tx.asm), [`uart_tx_gen`](../firmware/uart_tx_gen.asm) |
| UDP/IPv4 (signalling standard) | [`udp_tx`](../firmware/udp_tx.asm) |
| USB (low speed) | [`usb_hid`](../firmware/usb_hid.asm) |
| USB Power Delivery | [`usbpd_tx`](../firmware/usbpd_tx.asm) |
| VGA timing (signalling standard) | [`vga_pong`](../firmware/vga_pong.asm) |
| Wiegand | [`wiegand_rx`](../firmware/wiegand_rx.asm), [`wiegand_tx`](../firmware/wiegand_tx.asm) |
| WS2801 | [`ws2801_tx`](../firmware/ws2801_tx.asm) |
| WS2812 | [`ws2812`](../firmware/ws2812.asm), [`ws2812_gen`](../firmware/ws2812_gen.asm), [`ws2812_lu`](../firmware/ws2812_lu.asm) |
| XY2-100 | [`xy2_100`](../firmware/xy2_100.asm) |

## Not counted as protocols

- Instruments: [`freq_meter`](../firmware/freq_meter.asm), [`logic_analyzer`](../firmware/logic_analyzer.asm)
- Applications and demos: [`oled_menu`](../firmware/oled_menu.asm), [`oled_pong`](../firmware/oled_pong.asm), [`oled_text`](../firmware/oled_text.asm), [`pwm_audio`](../firmware/pwm_audio.asm), [`seven_seg`](../firmware/seven_seg.asm), [`westminster`](../firmware/westminster.asm)
- Library programs combined into one image: [`combo_two_banks`](../firmware/combo_two_banks.asm), [`combo_uart_i2c`](../firmware/combo_uart_i2c.asm)
- The puzzle chip's emulation: [`puzzle_chip`](../firmware/puzzle_chip.asm)
- The bench's replay player: [`replay`](../firmware/replay.asm)
