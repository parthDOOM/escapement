"""The chip in gatesim, driven through its pins as test/test.py drives the RTL: the SPI host
port on ui_in[2:0] / uo_out[0] (docs/12-HOST-PROTOCOL.md) under eschost.Host, which is the
same library the bench and the gate-level test use.

Every lane gets the same pin inputs, as both copies in the non-interference proof get the
same pins; a lane differs from the others only in what was put in it (program words, through
`load_program`). Host replies are read from lane 0; while `strict` is set (until the
caller clears it, once the lanes may rightly differ), `xfer` checks that every lane answered
the same, so a difference between lanes cannot hide behind lane 0.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "sw"))

from eschost.protocol import Host, page_loads  # noqa: E402
from gatesim import PROGRAM_STORE, TAPE, GateSim  # noqa: E402

HALF = 4          # SCK half period in clocks: the protocol's minimum (test/common/spi_master.py)


class Chip:
    def __init__(self, sim: GateSim):
        self.sim, self.M = sim, sim.M
        self.ins = {p: 0 for p in sim.inputs}
        self.ins.update({"ena": self.M, "ui_in[0]": self.M})       # CS_n high
        self.cycles = 0
        self.outs = {}
        self.strict = True      # every lane must answer the host alike (cleared once lanes may differ)
        self.host = Host(self.xfer)

    def run(self, n: int, watch=None):
        for _ in range(n):
            self.outs = self.sim.cycle(self.ins)
            self.cycles += 1
            if watch:
                watch(self)
        return self.outs

    def reset(self):
        self.ins["rst_n"] = 0
        self.run(10)
        self.ins["rst_n"] = self.M
        self.run(5)

    def _pin(self, name, bit):
        self.ins[name] = self.M if bit else 0

    def xfer(self, frame: bytes) -> bytes:
        """One CS_n-low SPI mode-0 frame, as SpiMaster.xfer with half = HALF."""
        self._pin("ui_in[0]", 0)
        self.run(HALF)
        out = bytearray()
        for byte in frame:
            rx = 0
            for i in range(7, -1, -1):
                self._pin("ui_in[2]", (byte >> i) & 1)
                o = self.run(HALF)["uo_out[0]"]
                if self.strict and o not in (0, self.M):
                    raise AssertionError(f"lanes answer differently: {o:x}")
                rx = (rx << 1) | (o & 1)
                self._pin("ui_in[1]", 1)
                self.run(HALF)
                self._pin("ui_in[1]", 0)
            out.append(rx)
        self.run(HALF)
        self._pin("ui_in[0]", 1)
        self.run(HALF)
        return bytes(out)

    def load_program(self, image, lanes=None):
        """The image's program and tape words put straight into the SRAMs (in `lanes`, default
        all): the host's write path is tested by test/test.py, and this is 30,000 cycles
        shorter. The configuration still goes over SPI (load_config)."""
        store = self.sim.sram(PROGRAM_STORE)
        for page, base, words in page_loads(image):
            for i, w in enumerate(words):
                store.load((page or 0) * 256 + i, w, lanes)
        tape = self.sim.sram(TAPE)
        for a in image.tape_used:
            tape.load(a, image.tape[a], lanes)

    def load_config(self, image):
        h = self.host
        st = h.stop()
        h.write_cfg(image.ctx_enable_mask, image.entry_pcs_packed, image.pin_owned_mask,
                    image.pin_owner_packed, image.pin_od_mask, image.ctx_bank_mask,
                    image.ctx_pair_mask, image.ctx_page_packed, image.ctx_span_mask)
        return st
