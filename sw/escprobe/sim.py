"""The probe on the instruction-set simulator (the tests, and a dry run before the bench):
`SimProbe` runs it against Board devices, among them a simulated target
(escprobe.target), a second chip (`ChipDevice`, which runs the emulator) and the bench's
wire from the emulator's acknowledge pin to SDA (`Jumper`)."""

from __future__ import annotations

from escmodels import Board
from escmodels.board import Device
from esciss import Machine

from . import i2c


class SimProbe:
    """One trial program on the ISS with `devices` on its bus (bank A, pull-ups). `image`
    replaces the trial program with another that holds it on context 0 and more besides
    (escprobe.emulate.with_probe: the probe and the emulator on one chip)."""

    def __init__(self, mode: str, *devices, bits: int = i2c.BITS, image=None):
        self.mode, self.bits = mode, bits
        self.board = Board(*devices, record=False)
        self.m = Machine(image or i2c.image(mode, bits), board=self.board)
        self.m.run(200, stop_when_idle=False)
        self.limit = 60 * i2c.long_phase(bits) + 4 * (1 << bits)    # one transaction, with room

    def ack(self, addr7: int, v: int) -> bool:
        """One transaction: True if the address byte was acknowledged."""
        m = self.m
        m.host_rx_push(0, i2c.command(addr7, v, bits=self.bits))
        for _ in range(self.limit // 100):
            m.run(100, stop_when_idle=False)
            r = m.host_tx_pop(0)
            if r is not None:
                m.run(1, stop_when_idle=False)
                return r == 0
        raise RuntimeError(f"no result within {self.limit} ticks (fault: {m.ff})")

    def errors(self) -> list[str]:
        errs = list(self.board.errors())
        if self.m.ff.valid:
            errs.append(f"fault {self.m.ff}")
        return errs


class Jumper(Device):
    """A wire from pin `src` to pin `dst`, one way: while `src` is low, `dst` is pulled low
    (a cycle late, as every device). The bench's jumper from the emulator's acknowledge pin
    to SDA (escprobe.emulate.with_probe); the other way does not matter, since nothing
    reads the acknowledge pin."""

    def __init__(self, src: int, dst: int):
        self.src, self.dst = src, dst

    def step(self, t, bus):
        return (0 if (bus >> self.src) & 1 else 1 << self.dst), 0


class ChipDevice(Device):
    """A second chip on the bus, as a Board device: its own ISS, stepped one tick per bus
    cycle (both chips on one clock), seeing the bus as every device does, a cycle late. Its
    open-drain pins in `pins` pull the bus low where it drives them low. The emulator
    (escprobe.emulate) runs on it, so the probe can measure the stand-in as it measured
    the part."""

    def __init__(self, image, pins: int):
        self.pins, self.bus_in, self.low = pins, 0xFF, 0
        self.m = Machine(image, board=self._board, record=False)

    def _board(self, t, out, oe):
        self.low = oe & ~out & 0xFF
        return self.bus_in

    def step(self, t, bus):
        self.bus_in = bus
        self.m.run(1, stop_when_idle=False)
        return self.low & self.pins, 0

    def errors(self) -> list[str]:
        return [f"emulator fault {self.m.ff}"] if self.m.ff.valid else []
