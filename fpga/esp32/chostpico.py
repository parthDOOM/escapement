# The Pico W beside an ESP32 that is the chip's host (chostrun.py): clock, reset and the other end of the chip's pins. It never drives
# CS_n, SCK or MOSI, GP1 to GP3, which are the ESP32's. Sent over USB, and it lives in the Pico's memory.
import time
from binascii import hexlify, unhexlify

import machine


class Aside:
    def __init__(self):
        P = machine.Pin
        for g in (1, 2, 3, 10, 11, 12, 13, 14, 15, 16, 17):
            P(g, P.IN, P.PULL_UP if g == 1 else None)
        for g in range(4, 9):
            P(g, P.OUT, value=0)
        self.r, self.u, self.p = P(28, P.OUT, value=0), None, None
        self.quiet()

    def quiet(self):
        """The chip's eight pins are left alone, with pull-ups."""
        P = machine.Pin
        if self.u:
            self.u.deinit()
            self.u = None
        for g in (9, 18, 19, 20, 21, 22, 26, 27):
            P(g, P.IN, P.PULL_UP)

    def clock(self, hz):
        machine.freq(100_000_000)
        self.p = machine.PWM(machine.Pin(0))
        self.p.freq(hz)
        self.p.duty_u16(32768)
        print(self.p.freq())

    def reset(self, held):
        self.r.value(not held)
        time.sleep_ms(2)

    def uart(self, baud):
        """Listens on uio[0] and talks on uio[3]."""
        P = machine.Pin
        self.quiet()
        self.u = machine.UART(1, baudrate=baud, bits=8, parity=None, stop=1, rx=P(9), tx=P(20), rxbuf=1024)
        time.sleep_ms(2)
        self.u.read()

    def heard(self):
        print(hexlify(self.u.read() or b"").decode() or "-")

    def say(self, text):
        self.u.write(unhexlify(text))

    def bus(self, hz):
        self.quiet()
        self.w = machine.SoftI2C(scl=machine.Pin(19), sda=machine.Pin(20), freq=hz, timeout=5000)

    def write(self, address, text):
        try:
            print(self.w.writeto(address, unhexlify(text)))
        except OSError:
            print("N")

    def read(self, address, offset, n):
        try:
            self.w.writeto(address, bytes([offset]), False)
            print(hexlify(self.w.readfrom(address, n)).decode())
        except OSError:
            print("N")
