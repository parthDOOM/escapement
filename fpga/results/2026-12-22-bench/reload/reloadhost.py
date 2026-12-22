# Live reload on the bench (item 13, 22 December 2026): the Pico W's side. MicroPython, no f-strings.
# The deployment: context 0 the I2C controller compiled from contracts/i2c-measured-50mhz.yaml
# (uio[2] SCL, uio[3] SDA), context 1 the measured bench's I2C target (uio[6], uio[7], joined to
# the controller's pins by the two J6 bridges), context 2 the SPI READ target compiled from the
# SPI contracts (bank B: SCK pin 0, MOSI 1, MISO 2, CS 3), in mode 0 or mode 3. The laptop
# (reload_bench.py) drives these functions through mpremote and captures the I2C pins.
import gc
import json

import barepico
import bringup
import struct

CMD = 0x42405A03                    # escprobe.controller.LIMIT_COMMAND
SPI_CTX = 2
SCK, MOSI, CS = 1 << 3, 1 << 4, 1 << 6     # bank B inputs pin 0, 1, 3 = ui[3], ui[4], ui[6]
MISO_UO = 5                                 # bank B output pin 2 = uo[5]


class R:
    def __init__(self):
        self.io = barepico.open_io(sys_hz=100000000)
        self.b = bringup.Bringup(self.io, proof=None)
        self.h = None
        self.mode = 0

    def setup(self):
        io = self.io
        io.select()
        hz = io.set_clock(50000000)
        io.reset(True)
        io.sleep_ms(2)
        io.reset(False)
        io.sleep_ms(2)
        self.b.connect()
        self.h = self.b.host
        io.uio_drive(0, 0)
        io.uio_pullups()
        self.ui(CS)
        return [hz, self.h.status()]

    def ui(self, hi):
        """Bank B inputs ui[7:3]; the host link keeps them (Link.hi) through its frames."""
        self.b.link.hi = hi
        self.io.write_ui(bringup.CS | hi)

    def load(self, path, tape):
        """deploy-modeN.bin: WRITE_CFG's nine words, then pages 0..2 (768 words). Each page in
        32-word blocks, every block read back; then the tape, read back; then the configuration."""
        h = self.h
        h.stop()
        n = 0
        with open(path, "rb") as f:
            cfg = struct.unpack("<9I", f.read(36))
            for page in range(3):
                h.imem_page(page)
                for a in range(0, 256, 32):
                    block = list(struct.unpack("<32I", f.read(128)))
                    h.write_imem(a, block)
                    if h.read_imem(a, 32) != block:
                        raise IOError("program page %d word %d: read-back differs" % (page, a))
                    n += 32
            if f.read(1):
                raise IOError("deploy file longer than three pages")
        h.imem_page(0)
        h.write_tape(0, tape)
        ok = h.read_tape(0, 256) == tape
        h.write_cfg(*cfg)
        h.clear_err()
        gc.collect()
        return [n, ok]

    def i2c(self):
        """One register command: (reply, the target's two report words, IRQ word). The bench
        target (context 1) serves one transaction and halts, or halts after waiting FAR ticks
        (about 168 ms) for a START, so it is restarted (CTX_START) just before each command."""
        h, io = self.h, self.io
        h.ctx_start(1 << 1)
        h.mbx_push(0, CMD)
        reply, target, irq = None, [], 0
        t0 = io.ticks_us()
        while io.ticks_diff(io.ticks_us(), t0) < 50000:
            w = h.mbx_pop(0)
            if w is not None:
                reply = w
            w = h.mbx_pop(1)
            if w is not None:
                target.append(w)
            irq = h.read_dbg(0, 13)
            if irq or (reply is not None and len(target) == 2):
                break
        return [reply, target, irq]

    def spi_read(self, mode, addr, n):
        """A 25xx READ (0x03, address, n bytes) as an SPI controller in `mode`, bit-banged far
        slower than the contract's minimum phases. MISO is read after each falling edge and
        before the rise; the target moves it only at falling edges in both modes."""
        ui, uo = self.ui, self.io.uo_bit
        idle = CS | (SCK if mode == 3 else 0)
        ui(idle)
        ui(idle & ~CS)
        for byte in (0x03, addr & 0xFF):
            for i in range(7, -1, -1):
                m = MOSI if (byte >> i) & 1 else 0
                ui(m)
                ui(m | SCK)
        out = []
        for k in range(n):
            v = 0
            for i in range(8):
                ui(0)
                v = (v << 1) | uo(MISO_UO)
                ui(SCK)
            out.append(v)
        ui(SCK if mode == 3 else 0)
        ui(idle)
        return out

    def where(self, k):
        """Context k: (PC, state, FIFO count) from READ_DBG selects 7 and 10."""
        v7, v10 = self.h.read_dbg(k, 7), self.h.read_dbg(k, 10)
        return [(v7 >> 8) & 0xFF | ((v7 >> 24) & 1) << 8, (v7 >> 2) & 3, (v10 >> 4) & 7]

    def reload(self, runs):
        """host.reload of the SPI context, timed on the Pico's microsecond counter."""
        io = self.io
        gc.collect()
        t0 = io.ticks_us()
        self.h.reload(SPI_CTX, runs, paged=True)
        dt = io.ticks_diff(io.ticks_us(), t0)
        return [dt, self.h.status()]

    def finish(self):
        h = self.h
        st = h.status()
        out = [h.read_dbg(0, 14), h.tripwires(), st, [self.where(k) for k in range(4)]]
        h.stop()
        self.ui(CS)
        return out
