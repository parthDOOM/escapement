"""SDHC card in SPI mode (SD Physical Layer Simplified Specification v9.10, chapter 7).

In mode 0 the card samples MOSI on the rising SCK edge, changes MISO after the falling
edge and releases MISO with CS_n high. CMD0 enters SPI mode after the startup clocks.
CMD8 always checks CRC7. The other SPI commands follow the CRC setting from CMD59.
CMD55 + ACMD41 polls a high-capacity card after CMD8 and with HCS set on the first
attempt. CMD58 returns the OCR. CMD17 returns R1, Nac fill bytes, 0xFE, a 512-byte
block and its big-endian CRC-16. Deselecting ends the command or single-block transfer;
inside a command's six bytes, or inside a byte, that is a violation.

The model counts the 74 startup clocks with CS_n and MOSI high (6.4.1). With tick_ns
set, it checks the 400 kHz ceiling during identification through the last bit of the
ready response (4.3, 4.4). The `ncr` option counts fill bytes before the response.
SanDisk's product manual rev. 2.2 Table 5-5 gives an Ncr maximum of eight bytes.
The model allows a zero-byte delay and supports larger delays as test controls.
"""

from __future__ import annotations

import binascii
from collections import deque

from .board import Device

OCR_READY = 0x80000000 | 0x40000000 | 0x00FF8000      # powered up, CCS (SDHC), 2.7-3.6 V
INIT_CLOCKS = 74
INIT_PERIOD_NS = 2500


def crc7(data: bytes) -> int:
    crc = 0
    for byte in data:
        for k in range(7, -1, -1):
            fb = ((crc >> 6) & 1) ^ ((byte >> k) & 1)
            crc = (crc << 1) & 0x7F
            if fb:
                crc ^= 0x09
    return crc


def block_bytes(addr: int) -> bytes:
    """The card's contents: block `addr`, a pattern no two blocks share."""
    return bytes(((addr * 131 + i * 7 + (i >> 8) * 3) ^ (addr >> 3)) & 0xFF for i in range(512))


class SdCardSpi(Device):
    def __init__(self, sck: int, mosi: int, miso: int, cs: int, busy: int = 3, ncr: int = 2,
                 nac: int = 5, bad_crc: bool = False, tick_ns: float | None = None):
        self.sck, self.mosi, self.miso, self.cs = sck, mosi, miso, cs
        self.tick_ns = tick_ns
        self._t_sck_rise = None
        self._fast = False
        self._power_clocks = 0
        self._clock_limited = True
        self._ready_bytes = 0
        self.busy, self.ncr, self.nac, self.bad_crc = busy, ncr, nac, bad_crc
        self.spi_mode = False
        self.crc_on = False
        self.idle = True
        self.app = False
        self._cmd8_ok = False
        self._hcs = False
        self.acmd41s = 0
        self.commands: list[tuple[int, int]] = []          # (index, argument) as received
        self.violations: list[str] = []
        self._p = None
        self._cs = 1
        self._cmd: list[int] = []
        self._out: deque[int] = deque()                    # bytes queued for MISO
        self._rx = 0
        self._nbit = 0
        self._tx = 0xFF
        self._txbits = 0
        self._miso = 1
        self._t_mosi = -10 ** 9
        self._prev_mosi = 1

    # -- bytes
    def _byte(self, b: int):
        if self._cmd or (not self._out and b & 0xC0 == 0x40):
            self._cmd.append(b)
            if len(self._cmd) == 6:
                self._command(bytes(self._cmd))
                self._cmd = []

    def _queue(self, *bs, wait=None):
        self._out.extend([0xFF] * (self.ncr if wait is None else wait))
        self._out.extend(bs)

    def _command(self, c: bytes):
        idx, arg = c[0] & 0x3F, int.from_bytes(c[1:5], "big")
        self.commands.append((idx, arg))
        app, self.app = self.app, False
        r1 = 0x01 if self.idle else 0x00
        if self.crc_on or idx == 8 or (idx == 0 and not self.spi_mode):
            want = crc7(c[:5]) << 1 | 1
            if c[5] != want:
                self.violations.append(f"CMD{idx} CRC byte {c[5]:#04x}, want {want:#04x}")
                self._queue(r1 | 0x08)                            # COM CRC error
                return
        if idx == 0:
            if not self.spi_mode and self._power_clocks < INIT_CLOCKS:
                self.violations.append(f"CMD0 after {self._power_clocks} startup clocks, need 74")
            self.spi_mode, self.idle = True, True
            self._clock_limited = True
            self._cmd8_ok = False
            self.acmd41s = 0
            self._queue(0x01)
        elif not self.spi_mode:
            self.violations.append(f"CMD{idx} before CMD0")
        elif idx == 8:
            self._cmd8_ok = (arg >> 8) & 0x0F == 1
            self._queue(r1, 0, 0, int(self._cmd8_ok), arg & 0xFF)
        elif idx == 59:
            self.crc_on = bool(arg & 1)
            self._queue(r1)
        elif idx == 55:
            self.app = True
            self._queue(r1)
        elif idx == 41 and app:
            if self.acmd41s == 0:
                self._hcs = bool(arg & 0x40000000)
            self.acmd41s += 1
            if self.acmd41s > self.busy and self._cmd8_ok and self._hcs:
                self.idle = False
                self._ready_bytes = self.ncr + 1
            self._queue(0x01 if self.idle else 0x00)
        elif idx == 58:
            ocr = OCR_READY if not self.idle else 0x00FF8000
            self._queue(r1, *ocr.to_bytes(4, "big"))
        elif idx == 17 and not self.idle:
            data = block_bytes(arg)
            crc = binascii.crc_hqx(data, 0) ^ (0x0101 if self.bad_crc else 0)
            self._queue(0x00)
            self._queue(0xFE, *data, crc >> 8, crc & 0xFF, wait=self.nac)
        else:
            self._queue(r1 | 0x04)                                  # illegal command

    # -- bits (mode 0)
    def step(self, t, bus):
        sck, mosi, cs = (bus >> self.sck) & 1, (bus >> self.mosi) & 1, (bus >> self.cs) & 1
        if mosi != self._prev_mosi:
            self._t_mosi = t
        self._prev_mosi = mosi
        rising = self._p == 0 and sck == 1
        if rising:
            if not self.spi_mode and cs:
                self._power_clocks = self._power_clocks + 1 if mosi else 0
            if (self._clock_limited and self.tick_ns is not None
                    and self._t_sck_rise is not None and not self._fast
                    and (t - self._t_sck_rise) * self.tick_ns < INIT_PERIOD_NS - 1e-9):
                self._fast = True             # reported once
                self.violations.append(f"t={t}: SCK period {(t - self._t_sck_rise) * self.tick_ns:.0f} ns "
                                       "before the card is ready (400 kHz at most)")
            self._t_sck_rise = t
        if cs:
            if not self._cs:
                if self._nbit:
                    self.violations.append(f"t={t}: CS_n rose after {self._nbit} bits of a byte")
                elif self._cmd:
                    self.violations.append(f"t={t}: CS_n rose after {len(self._cmd)} of a command's 6 bytes")
                self._nbit, self._rx, self._txbits = 0, 0, 0
                self._miso = 1
                self._cmd.clear()
                self._out.clear()
                self._ready_bytes = 0
            self._cs = cs
            self._p = sck
            return 0, 0
        if self._txbits == 0:                 # load the next byte to send at a byte start
            self._tx = self._out.popleft() if self._out else 0xFF
            self._txbits = 8
            self._miso = (self._tx >> 7) & 1
        if rising:
            if t - self._t_mosi < 1:
                self.violations.append(f"t={t}: MOSI changed at the sampling edge")
            self._rx = (self._rx << 1) | mosi
            self._nbit += 1
            if self._nbit == 8:
                if self._ready_bytes:
                    self._ready_bytes -= 1
                    if not self._ready_bytes:
                        self._clock_limited = False
                self._byte(self._rx)
                self._nbit, self._rx = 0, 0
        elif self._p == 1 and sck == 0:       # falling: next MISO bit
            self._txbits -= 1
            if self._txbits:
                self._miso = (self._tx >> (self._txbits - 1)) & 1
        self._cs, self._p = cs, sck
        return (0 if self._miso else 1 << self.miso), 0

    def errors(self):
        return list(self.violations)
