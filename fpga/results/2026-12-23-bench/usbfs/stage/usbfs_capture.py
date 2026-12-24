import machine
import rp2
import time
from uctypes import addressof


@rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_RIGHT, autopush=True, push_thresh=32, fifo_join=rp2.PIO.JOIN_RX)
def bus_pairs():
    in_(pins, 2)


class Capture:
    def __init__(self, buf):
        self.buf = buf
        self.dm = machine.Pin(18, machine.Pin.IN, pull=None)
        self.dp = machine.Pin(19, machine.Pin.IN, pull=None)
        self.sm = rp2.StateMachine(0)
        self.dma = rp2.DMA()
        self.ctrl = self.dma.pack_ctrl(size=2, inc_read=False, treq_sel=4)

    def start(self, hz):
        self.sm.active(0)
        self.sm.init(bus_pairs, freq=hz, in_base=self.dm)
        self.sm.restart()
        while self.sm.rx_fifo():
            self.sm.get()
        self.hz = hz
        self.started = time.ticks_us()
        self.dma.config(read=self.sm, write=self.buf, count=len(self.buf) // 4,
                        ctrl=self.ctrl, trigger=True)
        self.sm.active(1)

    def save(self, name):
        while self.dma.active():
            if time.ticks_diff(time.ticks_us(), self.started) > 300_000:
                self.sm.active(0)
                raise RuntimeError("USB capture DMA timed out")
        self.sm.active(0)
        view = memoryview(self.buf)
        with open("/remote/trace-" + name + ".bin", "wb") as f:
            for start in range(0, len(view), 1024):
                part = view[start:start + 1024]
                if f.write(bytes(part)) != len(part):
                    raise OSError("partial USB trace write")
        print("CAPTURE %s %d %d" % (name, self.hz, len(self.buf)))

    def close(self):
        self.sm.active(0)
        self.dma.close()


class RingCapture(Capture):
    SIZE = 32768
    WORDS = 0x20000000

    def __init__(self, buf):
        super().__init__(buf)
        addr = addressof(buf)
        self.origin = (addr + self.SIZE - 1) & ~(self.SIZE - 1)
        self.bias = self.origin - addr
        if self.bias + 2 * self.SIZE > len(self.buf):
            raise ValueError("two aligned DMA capture buffers do not fit")
        self.ring_ctrl = self.dma.pack_ctrl(default=self.ctrl, ring_size=15, ring_sel=True)
        self.ranges = []

    def arm(self, slot):
        self.sm.active(0)
        self.sm.init(bus_pairs, freq=48_000_000, in_base=self.dm)
        self.sm.restart()
        while self.sm.rx_fifo():
            self.sm.get()
        self.slot = slot
        self.base = self.origin + slot * self.SIZE
        self.dma.config(read=self.sm, write=self.base, count=self.WORDS,
                        ctrl=self.ring_ctrl, trigger=True)
        self.sm.active(1)

    def freeze(self):
        self.sm.active(0)
        self.dma.active(0)
        pos = self.dma.write - self.base
        total = (self.WORDS - self.dma.count) * 4
        if not 0 <= pos < self.SIZE or total < 0:
            raise RuntimeError("invalid DMA capture pointer")
        start = self.bias + self.slot * self.SIZE
        if total < self.SIZE:
            blocks = [(start, start + min(pos, total))]
        else:
            blocks = [(start + pos, start + self.SIZE), (start, start + pos)]
        self.ranges.append(blocks)

    def save_events(self, names=("press", "release")):
        view = memoryview(self.buf)
        for name, blocks in zip(names, self.ranges):
            size = 0
            with open("/remote/trace-" + name + "-48.bin", "wb") as f:
                for start, end in blocks:
                    for i in range(start, end, 1024):
                        chunk = view[i:min(i+1024, end)]
                        if f.write(bytes(chunk)) != len(chunk):
                            raise OSError("partial event capture write")
                        size += len(chunk)
            print("CAPTURE %s 48000000 %d" % (name, size))
