#!/usr/bin/env python3
"""The protocols the library implements, grouped from the programs in firmware/, and the page
docs/31-PROTOCOLS.md made from them.

    python3 scripts/protocols.py            # print the counts
    python3 scripts/protocols.py --write    # rewrite docs/31-PROTOCOLS.md
    python3 scripts/protocols.py --check    # exit 1 if the page or the grouping is out of date

A protocol counts once however many programs implement it, in whatever role (controller,
target, sniffer) or direction. A device's command set over a generic bus counts as that bus:
the MAX7219, the nRF24L01+, SPI flash and the SD card over SPI, the SSD1306 display over I2C.
A standard with its own specification on top of another counts on its own: SMBus, Modbus RTU,
UDP/IPv4. Seven are signalling standards a reader may not call protocols (Morse code, VGA
timing, RC servo pulses, STEP/DIR, quadrature, UDP/IPv4 above Ethernet, SMBus above I2C's
electricals); the page gives the count with and without them. Programs that are instruments,
applications, demos or tools are listed apart. sw/tests/test_protocols.py checks that every
program in firmware/ is in exactly one group here and that the page is current.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PAGE = REPO / "docs" / "31-PROTOCOLS.md"

# protocol -> its programs (file stems in firmware/)
PROTOCOLS: dict[str, tuple[str, ...]] = {
    "1-Wire": ("onewire", "onewire_dev"),
    "10BASE-T Ethernet": ("eth_rx", "eth_tx"),
    "ARM Serial Wire Debug": ("swd_idcode",),
    "AVR serial programming": ("avr_isp",),
    "BiSS C": ("biss_c",),
    "CAN": ("can_rx", "can_tx", "can_tx_lu"),
    "DALI": ("dali",),
    "DCF77 time code": ("dcf77_tx",),
    "DHT22 single wire": ("dht22",),
    "DMX512": ("dmx512_rx", "dmx512_tx"),
    "DShot": ("dshot_tx",),
    "EM4100 RFID": ("em4100_tag",),
    "EV1527 remote (433 MHz)": ("ev1527_tx",),
    "FlexRay": ("flexray_tx",),
    "HD44780 LCD bus": ("hd44780",),
    "HDLC": ("hdlc",),
    "HDMI-CEC": ("cec",),
    "I2C": ("i2c_burst", "i2c_ctrl", "i2c_eeprom", "i2c_timing", "oled_disp"),
    "I2S": ("i2s_tx",),
    "IO-Link": ("iolink_device",),
    "ISO 7816-3 smart card": ("iso7816_reader",),
    "JTAG": ("jtag_idcode",),
    "JVC infrared": ("jvc_tx",),
    "Joybus": ("joybus_console",),
    "KNX TP1": ("knx_tx",),
    "LIN": ("lin_resp", "lin_tx"),
    "M-Bus": ("mbus_slave",),
    "MDIO": ("mdio_manager",),
    "MIDI": ("midi_rx", "midi_tx"),
    "MIL-STD-1553B": ("mil1553_rt",),
    "Microwire": ("microwire_93c46",),
    "Modbus RTU": ("modbus_full", "modbus_rtu"),
    "Morse code": ("morse",),
    "NEC infrared": ("nec_rx", "nec_tx", "nec_tx_gen"),
    "NMRA DCC": ("dcc_tx",),
    "Oregon Scientific v2.1": ("oregon_tx",),
    "PROFIBUS DP data link": ("profibus_master",),
    "PS/2": ("ps2_device", "ps2_host"),
    "Panasonic (Kaseikyo) infrared": ("panasonic_tx",),
    "Qi communications": ("qi_rx",),
    "Quadrature encoder": ("quadrature",),
    "RC servo pulses": ("servo",),
    "RC-MM infrared": ("rcmm_tx",),
    "RC5 infrared": ("rc5_tx",),
    "RC6 infrared": ("rc6_tx",),
    "S.BUS": ("sbus_rx",),
    "S/PDIF": ("spdif_tx",),
    "SDI-12": ("sdi12_sensor",),
    "SENT": ("sent_tx",),
    "SMBus": ("smbus_host",),
    "SNES controller": ("snes_pad",),
    "SPI": ("max7219", "nrf24_tx", "sd_spi", "spi_ctrl", "spi_flash", "spi_sniff",
            "spi_target", "spi_tx"),
    "SSI": ("ssi_master",),
    "STEP/DIR": ("stepper",),
    "STM8 SWIM": ("swim_host",),
    "Samsung infrared": ("samsung_tx",),
    "Sharp infrared": ("sharp_tx",),
    "Sony SIRC infrared": ("sirc_tx",),
    "TM1637 two-wire": ("tm1637",),
    "UART": ("uart_rx", "uart_tx", "uart_tx_gen"),
    "UDP/IPv4": ("udp_tx",),
    "USB (low speed)": ("usb_hid",),
    "USB Power Delivery": ("usbpd_tx",),
    "VGA timing": ("vga_pong",),
    "WS2801": ("ws2801_tx",),
    "WS2812": ("ws2812", "ws2812_gen", "ws2812_lu"),
    "Wiegand": ("wiegand_rx", "wiegand_tx"),
    "XY2-100": ("xy2_100",),
    "SAE J1850 VPW": ("j1850_vpw",),
}
# counted above, but a reader may not call them protocols
SIGNALLING = ("Morse code", "VGA timing", "RC servo pulses", "STEP/DIR", "Quadrature encoder",
              "UDP/IPv4", "SMBus")
# programs that are not a protocol of their own
OTHER: dict[str, tuple[str, ...]] = {
    "instruments": ("freq_meter", "logic_analyzer"),
    "applications and demos": ("oled_menu", "oled_pong", "oled_text", "pwm_audio",
                               "seven_seg", "westminster"),
    "library programs combined into one image": ("combo_two_banks", "combo_uart_i2c"),
    "the puzzle chip's emulation": ("puzzle_chip",),
    "the bench's replay player": ("replay",),
}


def programs(fw: Path = REPO / "firmware") -> list[str]:
    return sorted(p.stem for p in fw.glob("*.asm"))


def problems(fw: Path = REPO / "firmware") -> list[str]:
    """Every program in exactly one group, and every group's programs present."""
    out = []
    groups = [(p, n) for p, ns in PROTOCOLS.items() for n in ns] + \
             [(k, n) for k, ns in OTHER.items() for n in ns]
    seen: dict[str, str] = {}
    for g, n in groups:
        if n in seen:
            out.append(f"{n} is in both {seen[n]!r} and {g!r}")
        seen[n] = g
    have = set(programs(fw))
    out += [f"firmware/{n}.asm is in no group" for n in sorted(have - set(seen))]
    out += [f"{n} ({seen[n]}) is not in firmware/" for n in sorted(set(seen) - have)]
    out += [f"{s} is not a protocol here" for s in SIGNALLING if s not in PROTOCOLS]
    return out


def page() -> str:
    n_prog = len(programs())
    n_other = sum(len(v) for v in OTHER.values())
    n_impl = n_prog - n_other
    strict = len(PROTOCOLS) - len(SIGNALLING)
    lib = n_prog - 1                                   # the replay player is the bench's
    lines = [
        "# The protocols in the library",
        "",
        f"The {lib} library programs in [`firmware/`](../firmware/) implement **{strict} protocols**, "
        f"and {len(PROTOCOLS)} with the {len(SIGNALLING)} signalling standards below that a reader "
        "may not call protocols. Each is a program, certified by `escert` and run against a "
        "model of the device at the other end ([04-VERIFICATION](04-VERIFICATION.md)).",
        "",
        "A protocol counts once however many programs implement it, in whatever role "
        "(controller, target, sniffer) or direction. A device's command set over a generic bus "
        "counts as that bus: the MAX7219, the nRF24L01+, SPI flash and the SD card over SPI, the "
        "SSD1306 display over I2C. A standard with its own specification on top of another "
        "counts on its own: SMBus, Modbus RTU, UDP/IPv4. "
        f"{n_impl} programs implement a protocol; the other {n_other - 1} are instruments, "
        "applications, demos, or library programs combined into one image, listed at the end, as "
        "is the bench's replay player.",
        "",
        "This page is made by [`scripts/protocols.py`](../scripts/protocols.py), and "
        "`sw/tests/test_protocols.py` fails if a program in `firmware/` is in no group, or in "
        "two, or if this page is out of date.",
        "",
        "| Protocol | Programs |",
        "| --- | --- |",
    ]
    for p in sorted(PROTOCOLS, key=str.lower):
        progs = ", ".join(f"[`{n}`](../firmware/{n}.asm)" for n in PROTOCOLS[p])
        lines.append(f"| {p}{' (signalling standard)' if p in SIGNALLING else ''} | {progs} |")
    lines += ["", "## Not counted as protocols", ""]
    for k, ns in OTHER.items():
        lines.append(f"- {k[0].upper() + k[1:]}: " + ", ".join(f"[`{n}`](../firmware/{n}.asm)" for n in ns))
    return "\n".join(lines) + "\n"


def main() -> int:
    bad = problems()
    for b in bad:
        print("protocols:", b)
    if "--write" in sys.argv:
        if bad:
            return 1
        PAGE.write_text(page(), encoding="utf-8", newline="\n")
        print(f"wrote {PAGE.relative_to(REPO)}")
        return 0
    if "--check" in sys.argv:
        stale = not PAGE.exists() or PAGE.read_text(encoding="utf-8") != page()
        if stale:
            print("protocols: docs/31-PROTOCOLS.md is out of date (scripts/protocols.py --write)")
        return 1 if bad or stale else 0
    strict = len(PROTOCOLS) - len(SIGNALLING)
    print(f"{len(programs()) - 1} library programs; {strict} protocols, {len(PROTOCOLS)} with "
          f"the signalling standards ({', '.join(SIGNALLING)})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
