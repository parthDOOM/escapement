#!/usr/bin/env python3
"""The protocols the library implements, grouped from the programs in firmware/, and the list of them
in docs/31-PROTOCOLS.md. The rest of that page, how they are tested, is not generated.

    python3 scripts/protocols.py            # print the counts
    python3 scripts/protocols.py --write    # rewrite the list in docs/31-PROTOCOLS.md
    python3 scripts/protocols.py --check    # exit 1 if the list or the grouping is out of date

A protocol counts once however many programs implement it, in whatever role (controller,
target, sniffer) or direction. A device's command set over a generic bus counts as that bus:
the MAX7219, the nRF24L01+, SPI flash, the SD card and AVR serial programming over SPI, the SSD1306
display over I2C. A chip whose lines follow rules of their own counts on its own: TM1637, WS2801.
A standard on top of another bus counts on its own if it frames its messages itself, as Modbus RTU
does. Seven rows are left out of the count and marked: five signalling conventions (Morse code, VGA
timing, RC servo pulses, STEP/DIR, quadrature), and SMBus and UDP/IPv4, whose messages are ordinary
I2C transfers and Ethernet frames. The page gives the count with and without them. Programs that are instruments,
applications, demos or tools are listed apart. sw/tests/test_protocols.py checks that every
program in firmware/ is in exactly one group here and that the page is current.
"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PAGE = REPO / "docs" / "31-PROTOCOLS.md"
BEGIN, END = "<!-- scripts/protocols.py writes from here -->\n", "<!-- to here -->\n"

# protocol -> its programs (file stems in firmware/)
PROTOCOLS: dict[str, tuple[str, ...]] = {
    "1-Wire": ("onewire", "onewire_dev"),
    "10BASE-T Ethernet": ("eth_rx", "eth_tx"),
    "ARM Serial Wire Debug": ("swd_idcode",),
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
    "SPI": ("avr_isp", "max7219", "nrf24_tx", "sd_spi", "spi_ctrl", "spi_flash", "spi_sniff",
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
# rows the count leaves out (the rule is in the docstring)
SIGNALLING = ("Morse code", "VGA timing", "RC servo pulses", "STEP/DIR", "Quadrature encoder",
              "UDP/IPv4", "SMBus")
# What stood at the other end, from the tables further down the page; every other protocol has met a model only.
# LIVE: the chip on the FPGA bench, wired to the device. RECORDED: a program played against a recording of
# the device. MODEL_RECORDED: the model that judges the program, checked on a recording.
LIVE = {"UART": "ESP32", "I2C": "ESP32 (chip as target), SSD1306 display and 24C256 EEPROM (chip as controller)", "CAN": "ESP32", "NEC infrared": "ESP32",
        "USB (low speed)": "a Windows laptop", "10BASE-T Ethernet": "a laptop's Ethernet port",
        "ARM Serial Wire Debug": "RP2040", "MIDI": "a Pico W's UART", "SPI": "W25Q32 flash (chip as controller), ESP32 (chip listening)"}
RECORDED = {"1-Wire": "an STM32 reading two DS18B20s", "DALI": "a Rako controller and a ballast",
            "HDMI-CEC": "a Sony TV with two amplifiers", "Modbus RTU": "a PC polling a Brainchild IO-16DO",
            "PS/2": "a keyboard on a PC", "Wiegand": "a 13.56 MHz reader"}
MODEL_RECORDED = {"DCF77 time code": "a receiver off the air", "EM4100 RFID": "eleven tags",
                  "NMRA DCC": "a tams command station", "Qi communications": "a Nexus 5",
                  "SENT": "a position sensor",
                  "STEP/DIR": "Smoothieware and GRBL", "USB Power Delivery": "laptops and a phone with their chargers"}
# programs that are not a protocol of their own
OTHER: dict[str, tuple[str, ...]] = {
    "instruments": ("freq_meter", "logic_analyzer"),
    "applications and demos": ("oled_menu", "oled_pong", "oled_text", "pwm_audio",
                               "seven_seg", "westminster"),
    "library programs combined into one image": ("combo_two_banks", "combo_uart_i2c"),
    "the puzzle chip's emulation": ("puzzle_chip",),
    "the bench's replay player, outside the library": ("replay",),
}
# held-out round 3: counted by themselves, beside the library
ROUND3 = {"Apple Desktop Bus device": "adb", "DS1302 clock and RAM chip": "ds1302", "Silicon Labs C2 programmer": "c2",
          "UNI/O EEPROM master": "unio", "ZX Spectrum tape": "zxtape", "NFC reader, transmitter (106 kbit/s)": "nfca"}


def programs(fw: Path = REPO / "firmware") -> list[str]:
    return sorted(p.stem for p in fw.glob("*.asm"))


def problems(fw: Path = REPO / "firmware") -> list[str]:
    """Every program in exactly one group, and every group's programs present."""
    out = []
    groups = [(p, n) for p, ns in PROTOCOLS.items() for n in ns] + \
             [(k, n) for k, ns in OTHER.items() for n in ns] + list(ROUND3.items())
    seen: dict[str, str] = {}
    for g, n in groups:
        if n in seen:
            out.append(f"{n} is in both {seen[n]!r} and {g!r}")
        seen[n] = g
    have = set(programs(fw))
    out += [f"firmware/{n}.asm is in no group" for n in sorted(have - set(seen))]
    out += [f"{n} ({seen[n]}) is not in firmware/" for n in sorted(set(seen) - have)]
    out += [f"{s} is not a protocol here" for s in (*SIGNALLING, *LIVE, *RECORDED, *MODEL_RECORDED) if s not in PROTOCOLS]
    out += [f"{s} has two kinds of partner" for s in PROTOCOLS if sum(s in d for d in (LIVE, RECORDED, MODEL_RECORDED)) > 1]
    return out


def partner(p: str) -> str:
    if p in LIVE:
        return f"**Live:** {LIVE[p]}"
    if p in RECORDED:
        return f"**Recorded:** {RECORDED[p]}"
    return f"Model, checked on {MODEL_RECORDED[p]}" if p in MODEL_RECORDED else "Model"


def listing() -> str:
    n_prog = len(programs()) - len(ROUND3)
    n_other = sum(len(v) for v in OTHER.values())
    lib = n_prog - 1                                   # the replay player is the bench's
    paragraphs = [
        f"The {lib} programs of the library, in [`firmware/`](../firmware/), implement "
        f"**{len(PROTOCOLS) - len(SIGNALLING)} protocols**. The table has {len(PROTOCOLS)} rows: "
        f"the count leaves out the {len(SIGNALLING)} marked †.",
        "A protocol counts once, however many programs implement it and in whatever role or direction. A device's "
        "command set over a generic bus counts as that bus: the MAX7219, the nRF24L01+, SPI flash, the SD card and the "
        "programming of an AVR are SPI, and the SSD1306 display is I²C. A chip whose lines follow rules of their own "
        "counts on its own, as the TM1637 and the WS2801 do. A standard on top of another bus counts "
        "on its own if it frames its messages itself, as Modbus RTU does. SMBus and UDP/IPv4 travel in ordinary I²C "
        "transfers and Ethernet frames, so they are marked †, as are five signalling conventions: Morse code, VGA timing, RC "
        f"servo pulses, STEP/DIR and quadrature. {n_prog - n_other} programs implement a row of the table. The other "
        f"{n_other - 1} are listed below it, with the bench's replay player, which is not one of the {lib}.",
        f"The last column has the strongest partner that any program of the row was tested with: a [live "
        f"device](#live-devices) in {len(LIVE)} rows, a [recording](#recordings-of-real-devices) of one in "
        f"{len(RECORDED)}, and a [model](#bus-models) in {len(PROTOCOLS) - len(LIVE) - len(RECORDED)}. "
        f"Of those models, {len(MODEL_RECORDED)} have themselves been checked on recordings. Another program or role "
        "of the same row may have met only a model.",
    ]
    wrap = lambda s, **k: textwrap.fill(s, 118, break_long_words=False, break_on_hyphens=False, **k)
    lines = []
    for s in paragraphs:
        lines += [wrap(s), ""]
    lines += ["| Protocol | Programs | Tested with |", "| --- | --- | --- |"]
    for p in sorted(PROTOCOLS, key=str.lower):
        progs = ", ".join(f"[`{n}`](../firmware/{n}.asm)" for n in PROTOCOLS[p])
        name = p.replace("I2C", "I²C").replace("I2S", "I²S") + (" †" if p in SIGNALLING else "")
        lines.append(f"| {name} | {progs} | {partner(p)} |")
    lines += ["", "Not counted as protocols:", ""]
    for k, ns in OTHER.items():
        lines.append(wrap(f"- {k[0].upper() + k[1:]}: " + ", ".join(f"[`{n}`](../firmware/{n}.asm)" for n in ns),
                          subsequent_indent="  "))
    lines += ["", wrap(f"[Held-out round 3](../heldout/round3/RESULTS.md) adds {len(ROUND3)} protocols, drawn from a public pool after the hardware "
                       "was final: "
                       + ", ".join(f"{k} ([`{n}`](../firmware/{n}.asm))" for k, n in ROUND3.items())
                       + f". With them it is {n_prog - 1 + len(ROUND3)} programs and {len(PROTOCOLS) - len(SIGNALLING) + len(ROUND3)} protocols.")]
    return "\n".join(lines) + "\n"


def page() -> str:
    """The page with its list made again."""
    before, rest = PAGE.read_text(encoding="utf-8").split(BEGIN)
    return before + BEGIN + "\n" + listing() + "\n" + END + rest.split(END)[1]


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
        stale = PAGE.read_text(encoding="utf-8") != page()
        if stale:
            print("protocols: docs/31-PROTOCOLS.md is out of date (scripts/protocols.py --write)")
        return 1 if bad or stale else 0
    strict = len(PROTOCOLS) - len(SIGNALLING)
    print(f"{len(programs()) - 1 - len(ROUND3)} library programs, and {len(ROUND3)} of held-out round 3; {strict} protocols, {len(PROTOCOLS)} with "
          f"the rows left out ({', '.join(SIGNALLING)})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
