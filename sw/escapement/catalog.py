"""The templates: what each can be set to, the source it becomes, and the files a new project starts with."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from . import tables
from .devices import i2c, i2c_bus, i2c_judge, i2c_regs, infrared, leds, pulses, signals, spi, uart, uart_in
from .problems import Problem


@dataclass(frozen=True)
class Pin:
    default: int
    allowed: tuple
    drive: str                           # "push-pull", "open-drain" or "input"
    help: str


@dataclass(frozen=True)
class Setting:
    default: int
    help: str
    lo: int | None = None
    hi: int | None = None
    one_of: tuple | None = None
    show: str = "{}"                     # how a person reads it


@dataclass(frozen=True)
class Template:
    id: str
    title: str
    role: str                            # what the chip is on the wire
    summary: str
    firmware: str | None                 # the library's program, or None if it is made from a definition
    contexts: tuple                      # the contexts its image runs
    clock: tuple                         # (lowest, highest, default) in Hz
    pins: dict
    source: Callable                     # (project) -> the assembly source
    device: object                       # the module of its other end: parse, sample, run
    settings: dict = field(default_factory=dict)
    data: tuple | None = None            # (size in bytes, fill) of its initial data
    limits: tuple = ()                   # what it does not do, one sentence each
    definition: object | None = None     # of a protocol of the user's own: its file, parse, source and sample
    tasks: tuple = ()                    # what someone wants who looks for it


def _uart_send(p):
    return (f".equ uart_tx_gen.CLK_KHZ, {p.clock_hz // 1000}\n.equ uart_tx_gen.PIN_TX, {p.pins['tx']}\n"
            '.include "uart_tx_gen.asm"\n')


def _i2c_eeprom(p):
    return (f".equ i2c_eeprom.CLK_KHZ, {p.clock_hz // 1000}\n.equ i2c_eeprom.DEV, {p.settings['address']}\n"
            f".equ i2c_eeprom.SCL_PIN, {p.pins['scl']}\n.equ i2c_eeprom.SDA_PIN, {p.pins['sda']}\n"
            '.include "i2c_eeprom.asm"\n')


def _program(name, pins=(), timed=True, **settings):
    """The source of a template that only sets its program's parameters: pins as (name, parameter), settings likewise, and the
    clock unless the program counts in ticks alone."""
    def source(p):
        equ = {**({"CLK_KHZ": p.clock_hz // 1000} if timed else {}), **{par: p.pins[n] for n, par in pins}, **{par: p.settings[n] for n, par in settings.items()}}
        return "".join(f".equ {name}.{k}, {v}\n" for k, v in equ.items()) + f'.include "{name}.asm"\n'
    return source


def _logic(p):
    return (f".equ logic_analyzer.MASK, {p.settings['watch']}\n.equ logic_analyzer.BASE, 0\n.equ logic_analyzer.LIM, {p.settings['records'] % 256}\n"
            '.include "logic_analyzer.asm"\n')


BANK_A = tuple(range(8))
TEMPLATES = {t.id: t for t in (
    Template(
        id="uart-send", title="UART transmitter", role="sends",
        tasks=("print text", "talk to a serial port", "replace a device that reports over serial"),
        summary="Sends the bytes that its host gives it, 8 data bits, no parity, one stop bit.",
        firmware="uart_tx_gen.asm", contexts=(0,), clock=(4_000_000, 50_000_000, 25_000_000),
        pins={"tx": Pin(0, BANK_A, "push-pull", "the line it sends on, high at rest")},
        settings={"baud": Setting(115200, "bits a second", one_of=(115200,), show="{:,} baud")},
        source=_uart_send, device=uart,
        limits=("115,200 baud only.", "No flow control: the receiver has to keep up.")),
    Template(
        id="i2c-eeprom", title="I2C EEPROM", role="answers",
        tasks=("test an EEPROM driver", "give a board its identification data", "replace a 24C02"),
        summary="A 24C02 on someone's I2C bus: 256 bytes of your data, pages of 8, at the address you give it.",
        firmware="i2c_eeprom.asm", contexts=(0,), clock=(20_000_000, 50_000_000, 25_000_000),
        pins={"scl": Pin(2, BANK_A, "open-drain", "the bus's clock, which the chip also holds low to gain time"),
              "sda": Pin(3, BANK_A, "open-drain", "the bus's data")},
        settings={"address": Setting(0x51, "the 7-bit address it answers to", lo=0x08, hi=0x77, show="0x{:02X}")},
        source=_i2c_eeprom, device=i2c, data=(256, 0),
        limits=("Standard and Fast mode, up to 400 kHz.",
                "It stretches the clock before each acknowledgement and each bit that it sends, which a real 24C02 does not.",
                "What is written is lost when the chip is stopped.",
                "It also uses the time slots of context 2, which stays off.")),
    Template(
        id="uart-receive", title="UART receiver", role="receives",
        tasks=("read a serial port", "log what a device prints"),
        summary="Gives its host each byte that arrives, 8 data bits, no parity, one stop bit, and flags one without a stop bit.",
        firmware="uart_rx.asm", contexts=(1,), clock=(4_000_000, 50_000_000, 25_000_000),
        pins={"rx": Pin(1, BANK_A, "input", "the line it listens to, high at rest")},
        settings={"baud": Setting(115200, "bits a second", lo=9600, hi=1_000_000, show="{:,} baud")},
        source=_program("uart_rx", [("rx", "RX_PIN")], baud="BAUD"), device=uart_in,
        limits=("At least 30 clock periods in a bit.", "The sender's rate may be 1% high to 2.5% low.",
                "The chip keeps two bytes for its host. If the host reads too slowly, bytes are lost.",
                "While the line stays low after a missing stop bit, the program takes it for the next start bit: an FF follows.")),
    Template(
        id="midi-send", title="MIDI output", role="sends",
        tasks=("play notes on a synthesiser", "test a MIDI input"),
        summary="Sends the MIDI bytes that its host gives it, at 31,250 baud.",
        firmware="midi_tx.asm", contexts=(0,), clock=(4_000_000, 50_000_000, 25_000_000),
        pins={"tx": Pin(0, BANK_A, "push-pull", "to the current loop's driver, high at rest")},
        settings={"baud": Setting(31250, "bits a second", one_of=(31250,), show="{:,} baud")},
        source=_program("midi_tx", [("tx", "PIN_OUT")]), device=uart,
        limits=("It sends bytes and knows no messages: running status is the host's business.",
                "A MIDI socket needs the two resistors and, for 3.3 V, the values of MIDI CA-033.")),
    Template(
        id="spi-memory", title="SPI memory", role="answers",
        tasks=("test an SPI memory driver", "preload data for another board"),
        summary="A serial memory on someone's SPI bus: 256 bytes of your data, read with 03 and written with 02, one address byte.",
        firmware="spi_target.asm", contexts=(2,), clock=(25_000_000, 50_000_000, 25_000_000),
        pins={"sck": Pin(4, BANK_A, "input", "the controller's clock"), "mosi": Pin(5, BANK_A, "input", "data from the controller"),
              "miso": Pin(6, BANK_A, "push-pull", "data to the controller, let go when CS_n is high"), "cs": Pin(7, BANK_A, "input", "CS_n, low during a frame")},
        settings={"mode": Setting(0, "the SPI mode; 0 and 3 are one program, 1 and 2 another", lo=0, hi=3)},
        source=_program("spi_target", [("sck", "SCK_PIN"), ("mosi", "MOSI_PIN"), ("miso", "MISO_PIN"), ("cs", "CS_PIN")], timed=False, mode="MODE"), device=spi,
        data=(256, 0),
        limits=("SCK up to a 60th of the chip's clock, 416 kHz at 25 MHz; in modes 1 and 2 a 76th.", "CS_n at least 1 us before the first edge, and high for 4 us between frames.",
                "No status register, no write enable, no identification: 05, 06 and 9F get no answer.", "What is written is lost when the chip is stopped.")),
    Template(
        id="i2c-controller", title="I2C controller", role="asks",
        tasks=("read a sensor", "write a device's registers", "find out whether a device answers"),
        summary="Reads and writes one register at a time in a device on an I2C bus, as its host tells it.",
        firmware="i2c_ctrl.asm", contexts=(0,), clock=(6_000_000, 50_000_000, 25_000_000),
        pins={"scl": Pin(2, BANK_A, "open-drain", "the bus's clock"), "sda": Pin(3, BANK_A, "open-drain", "the bus's data")},
        settings={"speed_khz": Setting(400, "the fastest the bus may be clocked", one_of=(400, 100), show="{} kHz")},
        source=_program("i2c_ctrl", [("scl", "SCL_PIN"), ("sda", "SDA_PIN")], speed_khz="I2C_KHZ"), device=i2c_regs,
        limits=("One byte a command.", "400 kHz needs a clock of 23 MHz or more.", "One controller on the bus: it does not arbitrate.",
                "If the clock stays low for 100 us it lets go, reports 0xEE and stops until its host starts it again.")),
    Template(
        id="ir-receive", title="Infrared receiver", role="receives",
        tasks=("read a remote control",),
        summary="Decodes the NEC code of a remote control behind a receiver module: address, command and repeat.",
        firmware="nec_rx.asm", contexts=(1,), clock=(1_000_000, 50_000_000, 25_000_000),
        pins={"ir": Pin(1, BANK_A, "input", "the module's output, low during a burst")},
        source=_program("nec_rx", [("ir", "PIN")]), device=infrared,
        limits=("NEC frames of 32 bits alone.", "It needs the module: it does not remove the 38 kHz carrier.", "A frame whose check does not fit is dropped without a word.")),
    Template(
        id="led-chain", title="LED chain", role="sends",
        tasks=("light an LED strip", "test a chain of NeoPixels"),
        summary="Drives a chain of WS2812B LEDs: a first colour, and a step that is added from LED to LED.",
        firmware="ws2812.asm", contexts=(3,), clock=(23_000_000, 50_000_000, 50_000_000),
        pins={"data": Pin(0, BANK_A, "push-pull", "to the first LED's data input")},
        source=_program("ws2812", [("data", "PIN")]), device=leds,
        limits=("A colour and a step, and no picture of single LEDs.", "3.3 V is below what an LED at 5 V is promised to read as high: put a level shifter between.",
                "The LEDs' supply is not the chip's.",
                "Below 44.75 MHz the second checker finds no proof for it.")),
    Template(
        id="logic-analyser", title="Logic analyser", role="listens",
        tasks=("record signals", "see what a bus does", "measure the time between edges"),
        summary="Records every change on the pins you choose, each with its tick, and drives nothing.",
        firmware="logic_analyzer.asm", contexts=(0,), clock=(1_000_000, 50_000_000, 25_000_000), pins={},
        settings={"watch": Setting(0x0F, "the pins whose changes are recorded, pin 0 lowest", lo=1, hi=255, show="0x{:02X}"),
                  "records": Setting(256, "how many records fit; then it stops", lo=2, hi=256)},
        source=_logic, device=signals,
        limits=("256 records at most: the first is the levels at the start, and one more is used every 2^24 ticks, 0.67 s at 25 MHz.",
                "A record has the levels of all eight pins, but only a change on a watched one makes it.", "Inputs are 3.3 V.")),
    Template(
        id="i2c-monitor", title="I2C timing monitor", role="listens",
        tasks=("check an I2C bus's timing", "find a clock pulse that is too short"),
        summary="Listens to an I2C bus between other devices and reports each pulse or data change that is too short.",
        firmware="i2c_timing.asm", contexts=(0,), clock=(20_000_000, 50_000_000, 50_000_000),
        pins={"scl": Pin(0, BANK_A, "input", "the bus's clock"), "sda": Pin(1, BANK_A, "input", "the bus's data")},
        settings={"high_ns": Setting(4000, "the least time that SCL has to be high", lo=100, hi=100_000, show="{:,} ns"),
                  "low_ns": Setting(4700, "the least time that SCL has to be low", lo=100, hi=100_000, show="{:,} ns"),
                  "setup_ns": Setting(250, "the least time from a change of SDA to SCL's rise", lo=20, hi=100_000, show="{:,} ns"),
                  "period_ns": Setting(10000, "the least time from one rise of SCL to the next", lo=100, hi=500_000, show="{:,} ns")},
        source=_program("i2c_timing", [("scl", "SCL"), ("sda", "SDA")], high_ns="THIGH_NS", low_ns="TLOW_NS", setup_ns="TSU_NS", period_ns="TPER_NS"), device=i2c_bus,
        limits=("It measures in whole ticks: what is short by less than one, 20 ns at 50 MHz, may pass.",
                "It reports four limits, and says nothing about what is sent.", "While its host is slow, violations are counted and only the first is described.")),
    Template(
        id="own-signal", title="A signal of your own", role="sends",
        tasks=("send a remote control's code that no library has", "make a one-wire signal from its timing"),
        summary="Sends words from its host as pulses on one wire, as a table of your own describes them.",
        firmware=None, definition=tables.TABLE, contexts=(0,), clock=(1_000_000, 50_000_000, 25_000_000), pins={},
        source=tables.TABLE.source, device=pulses,
        limits=("It sends on one wire and waits for nothing but its host: an answer is beyond a table.", "Three instructions, 12 ticks, are the least for a bit.",
                "The receiver in the project knows pulses that are followed by a gap, and not a Manchester code.")),
    Template(
        id="i2c-contract", title="I2C controller from a contract", role="asks",
        tasks=("talk to a device that is slower than the standard allows", "find out what an I2C bus can still do"),
        summary="Reads and writes one register at a time, with a program made for the timing that you write down for both sides of the bus.",
        firmware=None, definition=tables.CONTRACT, contexts=(0,), clock=(20_000_000, 50_000_000, 25_000_000),
        pins={"scl": Pin(2, BANK_A, "open-drain", "the bus's clock"), "sda": Pin(3, BANK_A, "open-drain", "the bus's data")},
        source=tables.CONTRACT.source, device=i2c_judge,
        limits=("One byte a command.", "One controller on the bus: it does not arbitrate.", "A contract that no such program can keep is refused with the rule that stands in the way.",
                "The steps show that the rules are kept in these transactions, and not in every one.")),
)}


def template(name, where="project.template"):
    if name not in TEMPLATES:
        raise Problem("project.unknown-template", "no such template", field=where, actual=name,
                      expected="one of " + ", ".join(TEMPLATES), next="esc list")
    return TEMPLATES[name]
