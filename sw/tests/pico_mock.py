"""A simulated Pico with MicroPython on a serial port, wired to the simulated chip of demoboard_mock.py. It takes the same
bytes as the real prompt does (shared/runtime/pyexec.c, MicroPython 1.24.1): Ctrl-A for the raw prompt, Ctrl-B for the friendly one
with its banner, code ended by Ctrl-D. The code it gets is run as it is, with `machine` and `time` simulated.

`chip.commands` has the first byte of every frame that reached the chip, counted there and not by the host. What can go wrong is set
on purpose: `busy`, `cut` (the cable is pulled at the n-th piece of code), `stall` (no answer to it), `garble` (half an answer)."""
import builtins
import contextlib
import io
import sys
import traceback
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in (HERE, HERE.parents[1] / "fpga" / "tangprimer25k", HERE.parents[1] / "sw" / "rp2350"):
    if str(p) not in sys.path:
        sys.path.append(str(p))
from demoboard_mock import RUNNING, MockBoard, MockTime, SimChip  # noqa: E402
from escasm import load_isa  # noqa: E402
from test_barepico import UIO, GpioMachine  # noqa: E402

POP = next(o.op for o in load_isa().by_op.values() if o.name == "POP")
BANNER = "MicroPython v1.24.1 on 2024-11-29; Raspberry Pi Pico W with RP2040"


class Chip(SimChip):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.commands = []
        self.resets = self.skipped = 0

    def _byte(self, rx):
        if self.idx == 0:
            self.commands.append(rx)
        super()._byte(rx)

    def set_reset(self, hold):
        self.resets += bool(hold) and not self.in_reset
        super().set_reset(hold)

    exact = False                       # True: no tick is left out

    def _core(self, n):
        """As SimChip, but while every context waits at a POP for a word that is not there, and the line and the receiver
        are at rest, nothing changes except the time. Then whole rounds of four slots are left out."""
        if n > 64 and not self.exact:
            super()._core(16)            # let what the last frame began come to an end
            n -= 16
            if self._waits():
                self.m.now += n - n % 4
                self.skipped += n - n % 4
                n %= 4
        super()._core(n)

    def _waits(self):
        m = self.m
        return self.running and all(u._start is None and u._prev for u in self.uarts) and all(
            x.state != RUNNING or (not x.fifo and not x.rx and self.mem[0][x.pc] >> 24 == POP) for x in m.ctx)

    def count(self, *commands):
        return sum(c in commands for c in self.commands)


class Machine(GpioMachine):
    def UART(self, uart_id, baudrate, rx, tx, timeout=0, bits=8, parity=None, stop=1, rxbuf=256):
        assert (bits, parity, stop) == (8, None, 1)
        return super().UART(uart_id, baudrate, rx, tx)


    def SoftI2C(self, scl, sda, freq, timeout):
        return SoftI2C(self, scl.gpio, sda.gpio, 500_000 // freq, timeout)


class SoftI2C:
    """MicroPython's software controller, step by step from extmod/machine_i2c.c, v1.24.1. Lines rise on the Pico's pull-ups,
    `rise` ns after they are let go."""
    step_ns, rise = 100, 800

    def __init__(self, machine, scl, sda, delay, timeout):
        self.m, self.scl, self.sda, self.delay, self.timeout = machine, UIO.index(scl), UIO.index(sda), delay * 1000, timeout
        self.up = {self.scl: 0, self.sda: 0}                 # when each was let go
        with contextlib.suppress(OSError):                   # its result is not looked at there either
            self.stop()

    def _put(self, line, level):
        pads, b = self.m.board.chip.pads, self.m.board
        b.cost(self.step_ns)
        if level:
            self.up[line] = b.time.ns + self.rise if pads.oe >> line & 1 else self.up[line]
            pads.oe &= ~(1 << line)
        else:
            pads.value &= ~(1 << line)
            pads.oe |= 1 << line

    def _read(self, line):
        self.m.board.cost(self.step_ns)
        return self.m.board.chip.uio() >> line & 1 if self.m.board.time.ns >= self.up[line] else 0

    def _wait(self):
        self.m.board.cost(self.delay)

    def _clock_up(self):
        self._put(self.scl, 1)
        self._wait()
        for us in [1] * 100 + [100] * (self.timeout // 100 - 1):        # (a long wait in longer steps)
            if self._read(self.scl):
                return
            self.m.board.cost(1000 * us)
        raise OSError(110)

    def start(self):
        self._put(self.sda, 1)
        self._wait()
        self._clock_up()
        self._put(self.sda, 0)
        self._wait()

    def stop(self):
        self._wait()
        self._put(self.sda, 0)
        self._wait()
        try:
            self._clock_up()
        finally:
            self._put(self.sda, 1)
            self._wait()

    def _write(self, v):
        self._wait()
        self._put(self.scl, 0)
        for i in range(7, -1, -1):
            self._put(self.sda, v >> i & 1)
            self._wait()
            self._clock_up()
            self._put(self.scl, 0)
        self._put(self.sda, 1)
        self._wait()
        self._clock_up()
        nack = self._read(self.sda)
        self._wait()
        self._put(self.scl, 0)
        return nack

    def _byte(self, nack):
        self._wait()
        self._put(self.scl, 0)
        self._wait()
        v = 0
        for _ in range(8):
            self._clock_up()
            v = v << 1 | self._read(self.sda)
            self._put(self.scl, 0)
            self._wait()
        if not nack:
            self._put(self.sda, 0)
        self._wait()
        self._clock_up()
        self._put(self.scl, 0)
        self._put(self.sda, 1)
        return v

    def _address(self, a):
        self.start()
        if self._write(a):
            self.stop()
            raise OSError(19)

    def writeto(self, address, data, stop=True):
        self._address(address << 1)
        n = 0
        for b in data:
            if self._write(b):
                break
            n += 1
        if stop:
            self.stop()
        return n

    def readfrom(self, address, count, stop=True):
        self._address(address << 1 | 1)
        out = bytes([self._byte(i == count - 1) for i in range(count)])
        if stop:
            self.stop()
        return out


class Time(MockTime):
    def ticks_ms(self):
        self.board.cost(50_000)          # a slower Pico than the real one, so that waiting takes few steps
        return self.board.time.ns // 1_000_000


class PicoPort:
    simulated = True

    def __init__(self, chip=None, busy=False, cut=None, stall=None, garble=None, banner=BANNER, hears=None):
        self.chip = chip or Chip()
        self.board = MockBoard(self.chip, op_ns=400)
        self.machine, self.time = Machine(self.board), Time(self.board)
        self.busy, self.cut, self.stall, self.garble, self.banner = busy, cut, stall, garble, banner
        self.out, self.line, self.raw, self.closed, self.pieces, self.got = bytearray(), bytearray(), False, False, [], bytearray()
        self.scope = {"__name__": "__main__", "__builtins__": {**vars(builtins), "__import__": self._import}}
        if hears:                                           # the receiver gets this instead of what was sent: {byte: byte}
            self.hears(hears)

    def hears(self, change):
        uart = self.machine.UART

        def changed(*a, **k):
            u = uart(*a, **k)
            read = u.read
            u.read = lambda: bytes(change.get(b, b) for b in read() or b"") or None
            return u
        self.machine.UART = changed

    def _import(self, name, *a, **k):
        return {"machine": self.machine, "time": self.time}.get(name) or builtins.__import__(name, *a, **k)

    # ---- as pyserial's Serial

    @property
    def in_waiting(self):
        return len(self.out)

    def read(self, n=1):
        if self.cut is not None and len(self.pieces) > self.cut:
            raise OSError("the device is gone")
        out = bytes(self.out[:n])
        del self.out[:n]
        return out

    def write(self, data):
        assert not self.closed
        self.got += data
        for c in data:
            if self.busy:
                continue
            if self.raw:
                self._raw(c)
            elif c == 1:
                self.raw, self.line = True, bytearray()
                self.out += b"\r\nraw REPL; CTRL-B to exit\r\n>"
            elif c == 2:
                self._hello()
            else:
                self.line.append(c)
        return len(data)

    def close(self):
        self.closed = True

    def again(self, **change):
        """The same board at the next visit."""
        self.closed = False
        for k, v in {"cut": None, "stall": None, "garble": None, **change}.items():
            setattr(self, k, v)
        self.pieces = []
        self.out.clear()
        return self

    # ---- the prompt

    def _hello(self):
        self.out += f"\r\n{self.banner}\r\nType \"help()\" for more information.\r\n>>> ".encode()

    def _raw(self, c):
        if c == 2:
            self.raw = False
            self._hello()
        elif c == 4:
            code, self.line = self.line.decode(), bytearray()
            self.pieces.append(code)
            said, error = io.StringIO(), ""
            with contextlib.redirect_stdout(said):
                try:
                    exec(compile(code, "<stdin>", "exec"), self.scope)
                except Exception:
                    error = traceback.format_exc()
            said, n = said.getvalue(), len(self.pieces) - 1
            if n == self.stall:
                return
            if n == self.garble:
                said = said[:len(said) // 2]
            self.out += b"OK" + said.replace("\n", "\r\n").encode() + b"\x04" + error.encode() + b"\x04>"
        else:
            self.line.append(c)


def listed(name="COM8", usb=(0x2E8A, 0x0005), serial="E6000000000000"):
    """One line of link.ports()."""
    return (name, usb, serial, "USB Serial Device")


__all__ = ["BANNER", "UIO", "Chip", "PicoPort", "listed", "types"]
