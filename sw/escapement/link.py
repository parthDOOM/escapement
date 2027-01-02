"""A MicroPython board on a serial port, spoken to at its prompt. It is never interrupted: Ctrl-C and Ctrl-D, which would
end a program or restart the board, are not sent. A board whose prompt does not answer is in use, and is left alone."""
from __future__ import annotations

import re
import time

from .problems import Problem

PROMPT, RAW = b">>> ", b"raw REPL; CTRL-B to exit\r\n>"
BANNER = re.compile(rb"MicroPython (\S+)[^\r\n;]*; ([^\r\n]+)")
TEXT = 65536                             # the most that one answer may have


def ports():
    """[(name, usb vendor and product or None, usb serial number, what the system calls it)]."""
    try:
        from serial.tools import list_ports
    except ImportError:
        raise Problem("install.dependency", "pyserial is not installed", next='pip install "escapement-sdk[board]"') from None
    return [(p.device, (p.vid, p.pid) if p.vid is not None else None, p.serial_number, p.description) for p in sorted(list_ports.comports())]


def open_port(name, usb, pico=None, known=None):
    """The serial port, opened only if what is plugged in there is the board that is meant. Opening the port of another
    board could restart it."""
    there = {p[0].casefold(): p for p in (ports() if known is None else known)}
    if name.casefold() not in there:
        raise Problem("board.no-port", "there is no such port", field=name, expected="one of " + ", ".join(p[0] for p in there.values()) if there else None,
                      next=None if there else "plug the board's Pico in")
    _, ids, serial_number, what = there[name.casefold()]
    if ids != tuple(usb):
        raise Problem("board.wrong-port", "another device is on this port; it was not opened", field=name, expected=_id(usb), actual=f"{_id(ids)} {what}",
                      next="esc doctor lists the ports")
    if pico and serial_number != pico:
        raise Problem("board.wrong-port", "another Pico than the board's record names; it was not opened", field=name,
                      next="choose the other port, or write a new record for this board")
    import serial
    try:
        return serial.Serial(name, 115200, timeout=0.05, write_timeout=5)
    except (OSError, ValueError) as e:
        raise Problem("board.port-in-use", "the port cannot be opened", field=name, actual=str(e), next="close whatever else uses it") from None


def _id(ids):
    return f"USB {ids[0]:04X}:{ids[1]:04X}" if ids else "no USB device"


class Prompt:
    """`port` has read(n), write(data), close() and in_waiting, as pyserial's has."""

    def __init__(self, port):
        self.port, self.dead, self.raw, self.came = port, None, False, b""

    def _io(self, act, *args):
        if self.dead:
            raise Problem(*self.dead)
        try:
            return act(*args)
        except OSError as e:             # pyserial's own are OSErrors too
            self.dead = ("board.disconnected", f"the connection to the board was lost ({type(e).__name__})")
            raise Problem(*self.dead) from None

    def _until(self, end, seconds):
        """What comes up to and with `end`, or None if it does not come in time."""
        stop = time.monotonic() + seconds
        while end not in self.came:
            self.came += self._io(lambda: self.port.read(max(1, self.port.in_waiting)))
            if len(self.came) > TEXT or time.monotonic() > stop:
                return None
        n = self.came.index(end) + len(end)
        out, self.came = self.came[:n], self.came[n:]
        return out

    def greet(self, seconds=2.0):
        """(version, machine). Ctrl-B makes an idle prompt say who it is; a program that is running does not see it."""
        self._io(self.port.write, b"\x02")
        stop = time.monotonic() + seconds
        while (said := self._until(PROMPT, stop - time.monotonic())) is not None:
            who = BANNER.search(said)
            if who:
                return tuple(x.decode("utf-8", "replace").strip() for x in who.groups())
        self.dead = ("board.busy", "no MicroPython prompt answers: a program is running on the Pico, or it has no MicroPython")
        raise Problem(*self.dead, next="end that program yourself, or put MicroPython on the Pico; nothing was interrupted")

    def enter(self):
        self._io(self.port.write, b"\x01")
        if self._until(RAW, 2.0) is None:
            self._stalled()
        self.raw = True

    def _stalled(self):
        self.dead = ("board.stalled", "the board stopped answering")
        raise Problem(*self.dead)

    def run(self, code, seconds=5.0):
        """What a piece of code prints. It has to end by itself within its time."""
        if not self.raw:
            self.enter()
        data = code.encode("utf-8")
        for i in range(0, len(data), 256):
            self._io(self.port.write, data[i:i + 256])
            time.sleep(0.005 if len(data) > 256 else 0)
        self._io(self.port.write, b"\x04")
        if self._until(b"OK", 2.0) is None:
            self._stalled()
        said, error = self._until(b"\x04", seconds), None
        if said is not None:
            error = self._until(b"\x04", 2.0)
        if said is None or error is None or self._until(b">", 2.0) is None:
            self._stalled()
        if error != b"\x04":
            last = error[:-1].decode("utf-8", "replace").strip().splitlines()[-1]
            raise Problem("board.refused", "the code on the Pico failed", actual=last)
        return said[:-1].decode("utf-8", "replace")

    def close(self):
        """Back to the ordinary prompt, and what is in the Pico's memory stays."""
        try:
            if not self.dead:
                self.port.write(b"\x02")
            self.port.close()
        except OSError:
            pass
