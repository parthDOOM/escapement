"""A 16-state JTAG TAP with a 4-bit IR (IDCODE 0001 after reset, BYPASS 1111).

The TI SSYA002D primer and AMD UG570 describe the state graph and edge behaviour.
Capture and shift occur on rising TCK in their respective states. Instruction updates
and TDO changes occur on falling TCK. TDO drives both logic levels during shift and
is released otherwise. TMS and TDI must be stable one tick before rising TCK.
This example implements the 32-bit IDCODE and one-bit BYPASS data paths.
"""

from __future__ import annotations

from .board import Device

# state -> (next if TMS=0, next if TMS=1)
NEXT = {
    "TLR": ("RTI", "TLR"), "RTI": ("RTI", "SDR"),
    "SDR": ("CDR", "SIR"), "CDR": ("SHDR", "E1DR"), "SHDR": ("SHDR", "E1DR"),
    "E1DR": ("PDR", "UDR"), "PDR": ("PDR", "E2DR"), "E2DR": ("SHDR", "UDR"),
    "UDR": ("RTI", "SDR"),
    "SIR": ("CIR", "TLR"), "CIR": ("SHIR", "E1IR"), "SHIR": ("SHIR", "E1IR"),
    "E1IR": ("PIR", "UIR"), "PIR": ("PIR", "E2IR"), "E2IR": ("SHIR", "UIR"),
    "UIR": ("RTI", "SDR"),
}
IDCODE, BYPASS = 0b0001, 0b1111


class JtagTap(Device):
    def __init__(self, tck: int, tms: int, tdi: int, tdo: int, idcode: int = 0x4BA00477):
        self.tck, self.tms, self.tdi, self.tdo = tck, tms, tdi, tdo
        self.idcode = idcode | 1                 # bit 0 of an IDCODE is always 1
        self.state = "TLR"
        self.ir = IDCODE
        self.sr = 0
        self.tdo_val = 1
        self._tdo_enabled = False
        self.states: list[str] = []
        self.violations: list[str] = []
        self.dr_out: list[int] = []              # values shifted in through Shift-DR
        self._ptck = None
        self._last_in_change = -10**9
        self._pin = 0

    def step(self, t, bus):
        tck = (bus >> self.tck) & 1
        ins = (bus >> self.tms) & 1 | (((bus >> self.tdi) & 1) << 1)
        if self._ptck is None:                    # first observation: initial levels
            self._ptck, self._pin = tck, ins
            return 0, 0
        if ins != self._pin:
            self._last_in_change = t
            self._pin = ins
        if tck and not self._ptck:                                   # rising edge
            if t - self._last_in_change < 1:
                self.violations.append(f"t={t}: TMS/TDI changed at the rising TCK edge")
            tms, tdi = ins & 1, ins >> 1
            st = self.state
            if st == "CDR":
                self.sr = self.idcode if self.ir == IDCODE else 0
            elif st == "CIR":
                self.sr = 0b0001                                     # capture pattern xx01
            elif st == "SHDR":
                n = 32 if self.ir == IDCODE else 1
                self.sr = (self.sr >> 1) | (tdi << (n - 1))
            elif st == "SHIR":
                self.sr = (self.sr >> 1) | (tdi << 3)
            nxt = NEXT[st][tms]
            if nxt == "TLR":
                self.ir = IDCODE
            self.state = nxt
            self.states.append(nxt)
        elif self._ptck and not tck:                                 # falling edge
            if self.state == "UIR":
                self.ir = self.sr & 0xF
            elif self.state == "UDR":
                self.dr_out.append(self.sr)
            self._tdo_enabled = self.state in ("SHDR", "SHIR")
            self.tdo_val = (self.sr & 1) if self._tdo_enabled else 1
        self._ptck = tck
        mask = 1 << self.tdo
        if not self._tdo_enabled:
            return 0, 0
        return (0, mask) if self.tdo_val else (mask, 0)

    def errors(self):
        return list(self.violations[:5])
