"""The C host of sw/chost on a real microcontroller: an ESP32 is the chip's host, the Pico W its clock, reset and other end.

    python chostrun.py build      the images with `esc header`, and the sketch, into build/chost
    python chostrun.py flash      the same, and writes it to the ESP32, which needs nothing on its pins for this
    python chostrun.py run        the bench: the chip on the FPGA, the ESP32 on its host port (README.md, "The C host")

ARDUINO_CLI names arduino-cli if it is not on the PATH. Every line to and from the ESP32 goes to build/logs/chost.txt."""
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

H = Path(__file__).resolve().parent
R, OUT = H.parents[1], H / "build"
HALF = 2                                 # SPI_MISO_DELAY_MODE: the SPI unit takes MISO half an SCK period earlier, at the rise
sys.dont_write_bytecode = True
sys.path[:0] = [str(R / "sw")]
from escapement import Project, Simulator  # noqa: E402
from escapement.cheader import header  # noqa: E402
from escapement.link import Prompt, open_port  # noqa: E402

CLI, BOARD, HZ = os.environ.get("ARDUINO_CLI", "arduino-cli"), "esp32:esp32:esp32", 25_000_000
OK, TRANSPORT, ARGUMENT, IMAGE, CLOCK, VERSION, READBACK = range(7)
PROJECTS = {"uart": Project.new("uart-send"), "memory": Project.new("i2c-eeprom"), "receive": Project.new("uart-receive").changed(rx=3)}


def esp32():
    from serial.tools import list_ports
    found = [x.device for x in list_ports.comports() if x.vid in (0x10C4, 0x1A86)]
    if len(found) != 1:
        raise SystemExit(f"ESP32 boards found: {found}. Plug in one, with a data cable")
    return found[0]


def build(port=None):
    at = OUT / "chost"
    shutil.rmtree(at, ignore_errors=True)
    at.mkdir(parents=True)
    for f in (H / "chost/chost.ino", R / "sw/chost/escapement.h", R / "sw/chost/escapement.c"):
        shutil.copyfile(f, at / f.name)
    for name, p in PROJECTS.items():
        (at / f"{name}.h").write_text(header(p, name), encoding="ascii", newline="\n")
    more = ["--upload", "--port", port] if port else []
    return subprocess.run([CLI, "compile", "-b", BOARD, "--warnings", "all", "--build-path", str(OUT / "chost-build"), *more, str(at)]).returncode == 0


class Esp:
    def __init__(self, port, log):
        import serial
        self.s, self.log = serial.Serial(), log
        self.s.port, self.s.baudrate, self.s.timeout = port, 115200, 0.1
        self.s.dtr = self.s.rts = False                          # its reset circuit hangs on them
        self.s.open()
        time.sleep(1)
        self.s.reset_input_buffer()

    def __call__(self, *words, seconds=5):
        """The fields of the answer, the first of them the library's result."""
        self.ask(*words)
        return self.answer(seconds)

    def ask(self, *words):
        self.text = " ".join(map(str, words))
        self.s.write(self.text.encode() + b"\n")

    def answer(self, seconds=5):
        end, got = time.monotonic() + seconds, b""
        while time.monotonic() < end and not got.endswith(b"\n"):
            got += self.s.readline()
        said = got.decode("ascii", "replace").strip()
        self.log.write(f"{self.text}\n  {said}\n")
        if not said.startswith("= "):
            raise SystemExit(f"the ESP32 does not answer to {self.text!r}: {said!r}")
        first, *rest = said[2:].split()
        return [int(first), *rest]


def bench():
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    log = (OUT / "logs/chost.txt").open("w", encoding="utf-8", newline="\n")
    good, rng = [], random.Random(1)

    def say(text):
        print(text, flush=True)
        log.write(f"# {text}\n")

    def want(ok, text):
        good.append(bool(ok))
        say(f"{'ok  ' if ok else 'FAIL'} {text}")

    from serial.tools import list_ports
    (name,) = [x.device for x in list_ports.comports() if (x.vid, x.pid) == (0x2E8A, 5)]
    pico = Prompt(open_port(name, (0x2E8A, 5)))
    pico.greet()
    esp, do = Esp(esp32(), log), lambda what: pico.run(f"_a.{what}\n", 10).strip()
    say(time.strftime("%Y-%m-%d %H:%M:%S"))
    try:
        say("the ESP32 has " + " ".join(esp("free")[1:]))
        pico.run((H / "chostpico.py").read_text(encoding="utf-8") + "\n_a = Aside()\n")
        want(do(f"clock({HZ})") == str(HZ), "the Pico makes the clock, 25 MHz, and holds the chip in reset")
        esp("take", 2_000_000, 67, HALF)
        r = esp("load", "uart", HZ, 0, 0)
        want(r[:2] == [VERSION, "1"], f"a chip in reset: {' '.join(r[3:])}, after {r[1]} frame")
        do("reset(False)")
        want(esp("status") == [OK, "12", "0", "0", "0", "0000"], "the chip answers with protocol version 12, stopped, no error")
        for name, hz, result in (("uart", 2 * HZ, CLOCK), ("changed", HZ, IMAGE)):
            r = esp("load", name, hz, 0, 0)
            want(r[:2] == [result, "0"], f"refused before any frame: {' '.join(r[3:])}")

        esp("take", 2_000_000, 67, 0)
        r = esp("load", "uart", HZ, 0, 0)
        want(r[:2] == [VERSION, "1"] and esp("status")[1] == "8", "the SPI unit without its delay reads each answer a bit late: version 8 in place of 12, and the library changes nothing")
        for how, sck, size in (("pins", 2_000_000, 67), (HALF, 2_000_000, 16), (HALF, 1_000_000, 67), (HALF, 2_000_000, 67), (HALF, 3_000_000, 67), (HALF, 3_000_000, 1027)):
            esp("take", sck, size, *([how] if how != "pins" else []))
            for name in ("uart", "memory"):
                r = esp("load", name, HZ, 0, 0)
                want(r[0] == OK and esp("status")[1:5] == ["12", "0", "0", "0"],
                     f"{name} loaded and read back: {r[1]} frames, {int(r[2]) / 1000:.2f} ms, buffer {size}, " + ("pin by pin" if how == "pins" else f"SCK {sck // 1_000_000} MHz"))
        esp("take", 2_000_000, 67, HALF)
        n = int(esp("load", "memory", HZ, 0, 0)[1])
        ends = [esp("load", "memory", HZ, k, 0)[:2] == [TRANSPORT, str(k)] and esp("status")[2] == "0" for k in range(1, n + 1)]
        want(all(ends), f"an exchange that fails, at each of the {n} frames: {sum(ends)} loads ended there, the chip stopped")
        reads = [k for k in range(1, n + 1) if esp("load", "memory", HZ, 0, k)[0] == READBACK]
        want(len(reads) > 10 and esp("status")[2] == "0", f"one bit turned over in an answer: {len(reads)} read-backs found it, the chip stopped")

        esp("load", "uart", HZ, 0, 0)
        want(esp("start")[0] == OK and esp("status")[2] == "1", "the UART program runs")
        do("uart(115200)")
        model = [s["received"] for s in Simulator().run(PROJECTS["uart"]).transactions]
        for k, text in enumerate(("48 69 21", "00 FF 80 A5")):
            r = esp("push", 0, text.replace(" ", "").lower())
            time.sleep(0.05)
            got = bytes.fromhex(do("heard()").strip("-")).hex(" ").upper()
            want(r[0] == OK and got == text == model[k], f"sent {text}, the Pico's UART received {got}, the simulator's receiver {model[k]}")
        total = right = full = 0
        for _ in range(20):
            data = rng.randbytes(200)
            r = esp("push", 0, data.hex())
            time.sleep(0.05)
            got = bytes.fromhex(do("heard()").strip("-"))
            total, right, full = total + len(data), right + sum(a == b for a, b in zip(data, got)) * (len(got) == len(data)), full + int(r[2])
        want(total == right == 4000 and full, f"random bytes: {right:,} of {total:,} received right; the mailbox was full {full:,} times and the word kept")
        esp("poke")
        refused = esp("status")[4]
        esp("clear")
        want((refused, esp("status")[2:5]) == ("1", ["1", "0", "0"]), "a tape word written during the run: refused, reported, cleared, and the program goes on")
        esp("push", 0, "5a")
        time.sleep(0.02)
        want(do("heard()") == "5a", "and sends the next byte right")
        want(esp("fault")[:2] == [OK, "0"], "no fault recorded")

        esp("load", "memory", HZ, 0, 0)
        esp("start")
        do("bus(100000)")
        want(do("read(0x51, 16, 4)") == "4a414e45", "the EEPROM, read by the Pico's I2C controller at 100 kHz: 4A 41 4E 45")
        want(do("write(0x51, '125a')") == "2" and do("read(0x51, 16, 4)") == "4a415a45", "written by it: 4A 41 5A 45")
        want(esp("tape", 16, 4) == [OK, "4a", "41", "5a", "45"], "and the C host finds the same in the chip's memory during the run")
        want(do("read(0x50, 0, 1)") == "N" and esp("status")[2:4] == ["1", "0"], "nobody answers at 0x50, and the program runs without a fault")

        esp("load", "receive", HZ, 0, 0)
        do("uart(115200)")
        esp("start")
        total = right = 0
        for _ in range(10):
            data = rng.randbytes(32)                            # as many as the Pico's UART takes at once
            esp.ask("pop", 1, 300)
            time.sleep(0.05)
            do(f"say('{data.hex()}')")
            log.write(f"# the Pico sends {data.hex()}\n")
            total, right = total + 32, right + 32 * (esp.answer() == [OK, *[f"{b:x}" for b in data]])
        want(total == right, f"the UART receiver: {right} of {total} bytes from the Pico's UART reached the C host")
        want(esp("stop")[0] == OK and esp("status")[2] == "0", "stopped")
    finally:
        esp("free")
        do("reset(True)")
        do("quiet()")
        pico.close()
    say(f"{'PASS' if all(good) else 'FAIL'}: {sum(good)} of {len(good)}")
    return all(good)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) == 2 else ""
    if what not in ("build", "flash", "run"):
        raise SystemExit(__doc__)
    sys.exit(not {"build": build, "flash": lambda: build(esp32()), "run": bench}[what]())
