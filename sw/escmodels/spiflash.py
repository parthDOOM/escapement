"""A Winbond W25Q80DV serial flash on SPI, from the datasheet Revision H (2 October 2015).

Written from the datasheet, not from any firmware. Mode 0 or 3: the flash samples DI on
SCK's rising edge and shifts DO out on the falling edge, MSB first; /CS low starts an
instruction and its first byte is the instruction code. Implemented:
  9Fh Read JEDEC ID: EFh, 40h, 14h;  05h Read Status Register-1 (S0 BUSY, S1 WEL), repeated
  while /CS stays low;  06h / 04h Write Enable / Disable (8 bits, then /CS high);
  03h Read Data: a 24-bit address, then bytes from there on, wrapping at the end of the array;
  02h Page Program: needs WEL; a 24-bit address and at least one byte; within the 256-byte
  page the address wraps; programmed only if /CS goes high after the eighth bit of a byte
  (bits can only go from 1 to 0); BUSY for tPP;
  20h Sector Erase: needs WEL; the 4 KB sector of a 24-bit address to FFh, only if /CS goes
  high after the 32nd bit; BUSY for tSE.
WEL stays set during programming or erase and clears on completion (8.5.13 and 8.5.15).
Within the implemented instruction set, the flash ignores an opcode received while busy
except status read. The timing checks use section 9.6, including the slower 03h read row.
"""

from __future__ import annotations

from math import ceil

from .board import Device
from .spi import PARTS, SpiTarget

SIZE = 1 << 20                          # 8 Mbit
JEDEC = bytes([0xEF, 0x40, 0x14])
_AC = PARTS["W25Q80DV"]
_READ_AC = {**_AC, "SCK_period": 20, "tHI": 6, "tLO": 6}


class SpiFlashW25(Device):
    def __init__(self, sck, mosi, miso, cs, tick_ns, t_pp_ms=0.8, t_se_ms=45.0, *,
                 mode=0, check_timing=True):
        self.rests(tick_ns, cs=(cs, 1, 5000))
        if mode not in (0, 3):
            raise ValueError("W25Q80DV standard SPI supports modes 0 and 3")
        self.sck, self.mosi, self.miso, self.cs = sck, mosi, miso, cs
        self.tick = tick_ns
        self.t_pp, self.t_se = t_pp_ms * 1e6 / tick_ns, t_se_ms * 1e6 / tick_ns
        self.mem: dict[int, int] = {}
        self.wel = False
        self._wel_off = None                            # when a program or erase clears WEL
        self.busy_until = -1
        self.instructions: list[tuple[int, int]] = []   # (code, bits clocked)
        # Cross-part capture replay can keep the original CS-high check alone.
        self._timing = (SpiTarget(sck, mosi, miso, cs, mode, tick_ns=tick_ns, part="W25Q80DV")
                        if check_timing else None)
        self.violations: list[str] = self._timing.violations if self._timing is not None else []
        self._timing_prefix = None
        self._input_mask = (1 << sck) | (1 << mosi) | (1 << cs)
        self._cs = 1
        self._sck = mode >> 1
        self._t_cs_high = None
        self._bits = 0
        self._rx = 0
        self._obyte = 0
        self._obit = 0
        self._out_count = 0
        self._miso = self._miso_next = None              # None denotes High-Z
        self._miso_at = 0
        self._t_valid = ceil(6 / tick_ns)                # tCLQV, maximum
        self._t_disable = ceil(7 / tick_ns)              # tSHQZ, maximum
        self._code = None
        self._ignored = False
        self._addr = 0
        self._data: list[int] = []

    def _busy(self, t):
        return t < self.busy_until

    def _wel(self, t):
        if self._wel_off is not None and t >= self._wel_off:
            self.wel, self._wel_off = False, None
        return self.wel

    def read(self, a):
        return self.mem.get(a % SIZE, 0xFF)

    def step(self, t, bus):
        cs, sck, mosi = (bus >> self.cs) & 1, (bus >> self.sck) & 1, (bus >> self.mosi) & 1
        self._wel(t)
        if cs == 0 and self._cs == 1:                   # /CS falls: an instruction begins
            if self._timing is not None:
                self._timing_prefix = []
            elif self._t_cs_high is not None and (t - self._t_cs_high) * self.tick < _AC["tCSD"]:
                self.violations.append(f"t={t}: /CS high {(t - self._t_cs_high) * self.tick:.0f} ns (tSHSL 50)")
            self._bits, self._rx, self._code, self._data = 0, 0, None, []
            self._obit = self._out_count = 0
            self._ignored = False
        elif cs == 1 and self._cs == 0:                 # /CS rises: an instruction ends
            self._t_cs_high = t
            self._end(t)
            self._miso_next, self._miso_at = None, t - 1 + self._t_disable
        self._cs = cs
        if cs == 0:
            if sck and not self._sck:                   # rising: in
                self._rx = ((self._rx << 1) | mosi) & 0xFF
                self._bits += 1
                if self._bits % 8 == 0:
                    self._byte(t, self._rx)
            elif not sck and self._sck:                 # falling: out
                if not self._obit:
                    byte = self._next_byte(t)
                    if byte is not None:
                        self._obyte, self._obit = byte, 8
                next_bit = None
                if self._obit:
                    self._obit -= 1
                    next_bit = (self._obyte >> self._obit) & 1
                self._miso_next, self._miso_at = next_bit, t - 1 + self._t_valid
        self._sck = sck
        if self._timing is not None:
            self._check_timing(t, bus & self._input_mask, cs)
        if t >= self._miso_at:
            self._miso = self._miso_next
        if self._miso is None:
            return 0, 0
        mask = 1 << self.miso
        return (0, mask) if self._miso else (mask, 0)

    def _check_timing(self, t, inputs, cs):
        # Buffer the opcode's edges until its clock limits are known. The checker uses
        # absolute ticks, so constant levels need no replay samples.
        prefix = self._timing_prefix
        if prefix is not None:
            if self._code is None and not cs:
                if not prefix or prefix[-1][1] != inputs:
                    prefix.append((t, inputs))
                return
            self._timing.lim = _READ_AC if self._code == 0x03 else _AC
            for tick, levels in prefix:
                self._timing.step(tick, levels)
            self._timing_prefix = None
        self._timing.step(t, inputs)

    def _next_byte(self, t):
        if self._ignored:
            return None
        if self._code == 0x05:
            return self._sr(t)
        if self._code == 0x9F and self._out_count < len(JEDEC):
            value = JEDEC[self._out_count]
            self._out_count += 1
            return value
        if self._code == 0x03 and self._bits >= 32:
            value = self.read(self._addr)
            self._addr = (self._addr + 1) % SIZE
            return value
        return None

    def _byte(self, t, b):
        n = self._bits // 8
        if n == 1:
            self._code = b
            self.instructions.append((b, 0))
            self._ignored = self._busy(t) and b != 0x05
            if self._ignored:
                self.violations.append(f"t={t}: instruction {b:02X}h while BUSY")
            return
        c = self._code
        if c in (0x03, 0x02, 0x20) and n <= 4:
            self._addr = (self._addr << 8 | b) & 0xFFFFFF if n > 2 else b
            if n == 4:
                self._addr %= SIZE
            return
        if c == 0x02:
            i = (n - 5) & 0xFF
            if len(self._data) < 256:
                self._data.append(b)
            else:
                self._data[i] = b

    def _sr(self, t):
        return (1 if self._busy(t) else 0) | (2 if self._wel(t) else 0)

    def _end(self, t):
        c, bits = self._code, self._bits
        if c is None:
            return
        self.instructions[-1] = (c, bits)
        if self._ignored:
            return                                      # ignored when the opcode was received
        if c == 0x06 and bits == 8:
            self.wel, self._wel_off = True, None
        elif c == 0x04 and bits == 8:
            self.wel, self._wel_off = False, None
        elif c == 0x02:
            if not self._wel(t):
                self.violations.append(f"t={t}: Page Program with WEL 0 (ignored)")
            elif bits % 8 or bits < 40:
                self.violations.append(f"t={t}: Page Program ended after {bits} bits (not executed)")
            else:
                page, off = self._addr & ~0xFF, self._addr & 0xFF
                for k, v in enumerate(self._data):
                    a = page | (off + k) & 0xFF
                    self.mem[a] = self.read(a) & v
                self.busy_until = self._wel_off = t + self.t_pp
        elif c == 0x20:
            if not self._wel(t):
                self.violations.append(f"t={t}: Sector Erase with WEL 0 (ignored)")
            elif bits != 32:
                self.violations.append(f"t={t}: Sector Erase ended after {bits} bits (not executed)")
            else:
                base = self._addr & ~0xFFF
                for a in [a for a in self.mem if base <= a < base + 0x1000]:
                    del self.mem[a]
                self.busy_until = self._wel_off = t + self.t_se
