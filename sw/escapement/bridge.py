# The Pico's half of `esc deploy`, in MicroPython. It is sent over USB and lives in the Pico's memory until a reset or a
# loss of power: nothing is written to the Pico's flash. Making a Bridge touches no pin, and look() only reads, so a board that
# is in use can be looked at. open() takes the pins, starts the clock and resets the chip. Every wait has a limit.
import time
from binascii import hexlify, unhexlify

import machine

GPIO_IN, GPIO_OUT = 0xD0000004, 0xD0000010        # the same on the RP2040 and the RP2350


class Bridge:
    def __init__(self, clk, rst, ui, uo, uio):
        self.clk, self.rst, self.ui, self.uo, self.uio = clk, rst, ui, uo, uio
        self.hz, self.note, self.p, self.u, self.w = 0, None, None, None, None

    def look(self):
        """The levels of the chip's RUN and reset lines."""
        g = machine.mem32[GPIO_IN]
        return (g >> (self.uo + 2)) & 1, (g >> self.rst) & 1

    def open(self, hz, sys_hz):
        """Clock and reset. Returns the clock that the divider really makes."""
        P = machine.Pin
        self.shut()
        self.hz, self.note = 0, None
        r = P(self.rst, P.OUT, value=0)
        if self.p:
            self.p.deinit()
        for k in range(8):
            P(self.ui + k, P.OUT, value=int(k == 0))       # CS_n high, the rest low
            P(self.uo + k, P.IN)
            P(self.uio[k], P.IN, P.PULL_UP)
        machine.freq(sys_hz)
        self.p = machine.PWM(P(self.clk))
        self.p.freq(hz)
        self.p.duty_u16(32768)
        time.sleep_ms(2)
        r.value(1)
        time.sleep_ms(2)
        self.hz = int(self.p.freq())
        return self.hz

    def frame(self, data):
        """One frame of the host port: SPI mode 0, MISO read before each rising edge."""
        m, s, uo = machine.mem32, self.ui, self.uo
        rest = m[GPIO_OUT] & 0x3FFFFFFF & ~(7 << s)
        out = bytearray(len(data))
        m[GPIO_OUT] = rest
        for n in range(len(data)):
            b, v = data[n], 0
            for i in range(7, -1, -1):
                w = rest | ((b >> i) & 1) << (s + 2)
                m[GPIO_OUT] = w
                v = v << 1 | (m[GPIO_IN] >> uo) & 1
                m[GPIO_OUT] = w | 2 << s
                m[GPIO_OUT] = w
            out[n] = v
        m[GPIO_OUT] = rest | 1 << s
        return out

    def x(self, text):
        print(hexlify(self.frame(unhexlify(text))).decode())

    def listen(self, uart, rx, tx, baud):
        """The Pico's own UART on the chip's line, 8N1. MicroPython wants a transmit pin as well."""
        P = machine.Pin
        self.shut()
        self.u, self.ends = machine.UART(uart, baudrate=baud, bits=8, parity=None, stop=1, rx=P(rx), tx=P(tx), rxbuf=1024), (rx, tx)
        while self.u.any():
            self.u.read()

    def shut(self):
        P = machine.Pin
        if self.u:
            self.u.deinit()
            self.u = None
            P(self.ends[0], P.IN, P.PULL_UP)
            P(self.ends[1], P.OUT, value=0)
        if self.w:
            self.w = None
            for g in self.ends:
                P(g, P.IN, P.PULL_UP)

    def bus(self, scl, sda, hz):
        """MicroPython's I2C controller on two of the chip's open-drain pins. A clock held low for 5 ms is given up."""
        P = machine.Pin
        self.shut()
        self.w, self.ends = machine.SoftI2C(scl=P(scl), sda=P(sda), freq=hz, timeout=5000), (scl, sda)

    def ask(self, address, text, count):
        """One transaction: the bytes are written, if there are any or nothing is to be read, and then `count` are read
        after a repeated start. Prints A or N for each byte that the controller sent, or T for a clock that stayed low."""
        data, acks, got = unhexlify(text), "", b""
        try:
            if data or not count:
                n = self.w.writeto(address, data, not count)
                acks = "A" * (n + 1) + ("N" if n < len(data) else "")
            if count and "N" in acks:
                self.w.stop()
            elif count:
                got = self.w.readfrom(address, count)
                acks += "A"
        except OSError as e:
            acks += "N" if e.args[0] == 19 else "T"
        print(acks, hexlify(got).decode() or "-")

    def send(self, ctx, text, quiet_ms, limit_ms):
        """Each byte as a word for a context, when its mailbox has room. Then listen until the line has been quiet for
        quiet_ms. Prints how many words were taken, the chip's last status byte and what was received."""
        data, got, n, status = unhexlify(text), bytearray(), 0, 0
        began = last = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), began) < limit_ms and len(got) < 1024:
            if n < len(data):
                s = self.frame(bytes(4))
                status = s[0]
                if status & 0x10 or not status & 0x80:     # refused, or not running
                    break
                if not (s[2] >> (4 + ctx)) & 1:
                    self.frame(bytes((0x40, ctx, 0, 0, 0, data[n])))
                    n += 1
                last = time.ticks_ms()
            if self.u.any():
                got.extend(self.u.read())
                last = time.ticks_ms()
            if n == len(data) and time.ticks_diff(time.ticks_ms(), last) > quiet_ms:
                break
        print(n, status, hexlify(got).decode() or "-")
