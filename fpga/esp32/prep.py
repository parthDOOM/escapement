"""prep.py: the software the ESP32 bench needs on its boards; run.py comes after it.

    python prep.py esp32      builds escbench and writes it to the ESP32, which then tests itself with nothing connected to its pins
    python prep.py pico       assembles and certifies the programs, compiles the Pico's modules, copies both and compares their SHA-256
    python prep.py more       as pico, but only what the steps with a flash or a display need
    python prep.py build      the same without a board: builds everything into build/

The ESP32 needs arduino-cli with the esp32 core 4.0.0 (ARDUINO_CLI names it if it is not on the PATH). The Pico W runs MicroPython 1.24.1; its
modules are compiled with `pip install mpy-cross==1.24.1.post3`, or they would not fit in memory beside the bench's recording. The FPGA is loaded
as for every other bench (../tangprimer25k/README.md)."""
import hashlib, os, re, subprocess, sys, time
from pathlib import Path
H = Path(__file__).resolve().parent; R = H.parents[1]; OUT = H / "build"; sys.dont_write_bytecode = True; sys.path.insert(0, str(H))
import run
from espdata import byte_at, frame, rnd

CLI, BOARD = os.environ.get("ARDUINO_CLI", "arduino-cli"), "esp32:esp32:esp32"
MODULES = [R / "sw/rp2350/bringup.py", R / "sw/eschost/protocol.py", R / "fpga/tangprimer25k/barepico.py", H / "espdata.py", H / "espside.py", H / "esprepair.py", H / "espfour.py"]
MORE = [R / "sw/rp2350/escapement_demo.py", H / "espmore.py"]; NEW = ("eeread", "eewrite", "flash", "mon_std", "mon_fast", "sniff", "usboled", "usboled1")


def sketch(port=None):
    more = ["--upload", "--port", port] if port else []
    return subprocess.run([CLI, "compile", "-b", BOARD, "--build-path", str(OUT / "escbench"), *more, str(H / "escbench")]).returncode == 0


def programs():
    if subprocess.run([sys.executable, str(H / "bundles.py")]).returncode: return False
    (OUT / "mpy").mkdir(parents=True, exist_ok=True)
    return all(subprocess.run([sys.executable, "-m", "mpy_cross", "-march=armv6m", "-o", str(OUT / f"mpy/{m.stem}.mpy"), "-s", m.name, str(m)]).returncode == 0 for m in MODULES + MORE)


def esp32():
    from serial.tools import list_ports
    e = [x.device for x in list_ports.comports() if x.vid in (0x10C4, 0x1A86)]
    if len(e) != 1: raise SystemExit(f"ESP32 boards found: {e}. Plug in the ESP32 with a data cable")
    if not sketch(e[0]): return False
    (OUT / "logs").mkdir(parents=True, exist_ok=True); run.log = (OUT / "logs/selftest.txt").open("a", encoding="utf-8", newline="\n"); d = run.Esp(e[0])
    got = []; d.s.write(b"selftest\n"); end = time.time() + 20
    while time.time() < end and not any(r.get("self") == "done" for r in got): got += d.drain(0.1)
    f = frame(1, 5, True); by = lambda k, v: next((r for r in got if r.get(k) == v), {}); data, can, uart, ir = by("self", "data"), by("job", "can"), by("job", "uart"), by("job", "ir"); nec = [r for r in got if r.get("ev") == "nec"]
    ok = run.want(data.get("rnd") == f"{rnd(1, 0):08x}" and data["byte"] == byte_at(9, 7) and data["id"] == f"{f[0]:x}" and data["dlc"] == f[2], "test data as on the laptop")
    ok &= run.want(can.get("sent") == 50 and not can["send_failed"] and not can["bus_errors"], f"CAN: {can.get('sent')} of 50 frames sent on its own pin, {can.get('bus_errors')} errors")
    ok &= run.want(uart.get("good") == 20000 and not uart["wrong"], f"UART: {uart.get('good')} of 20,000 bytes at 921,600 baud inside itself")
    words = [r.get("word", "repeat") for r in nec]; shape = all(r["lead"] == 342 and r["pulses"] == 22 and 25800 < r["period_ns"][0] and r["period_ns"][1] < 26900 for r in nec); edges = 2 * (30 * (342 + 33 * 22) + 342 + 22)
    ok &= run.want(words == ["cb34ed12"] * 30 + ["repeat"] and shape and ir["edges"] == edges and not ir["lost_edges"] and not ir["bad_shape"] and ir["late_ns"] < 8000,
                   f"infrared: {words.count('cb34ed12')} of 30 frames and {words.count('repeat')} of 1 repeat code decoded from their 38 kHz carrier, {ir.get('edges')} of {edges} edges, {ir.get('lost_edges')} lost")
    return ok


def pico(more=False):
    from serial.tools import list_ports
    if not programs(): return False
    port = os.environ.get("ESC_PICO") or next((x.device for x in list_ports.comports() if x.vid == 0x2E8A and x.pid == 5), None)
    if not port: raise SystemExit("no MicroPython Pico found")
    mp = lambda *a: subprocess.run(["mpremote", "connect", port, *a], capture_output=True, text=True)
    files = {f"pb/{p.name}": p for p in sorted((OUT / "mpy").glob("*.mpy"))}; files.update({f"bundles/{p.name}": p for p in sorted((OUT / "bundles").glob("*.json"))})
    if more: files = {r: p for r, p in files.items() if p.suffix == ".mpy" or p.stem in NEW}
    mp("exec", "import os\nfor d in ('pb','bundles'):\n try: os.mkdir(d)\n except OSError: pass"); have = sums(mp); todo = {r: l for r, l in files.items() if have.get(r) != sha(l)}; print(f"{len(files)} files, {len(todo)} to copy", flush=True)
    for r, l in todo.items():
        p = mp("fs", "--no-verbose", "cp", str(l), ":" + r)
        if p.returncode: print(p.stderr.strip()[-300:]); return False
    have = sums(mp); bad = [r for r, l in files.items() if have.get(r) != sha(l)]; print(f"{len(files) - len(bad)} of {len(files)} right on the Pico {bad}"); return not bad


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def sums(mp):
    o = mp("exec", "import os, hashlib, binascii\nfor d in ('pb','bundles'):\n for n in os.listdir(d):\n  h=hashlib.sha256()\n  with open(d+'/'+n,'rb') as f:\n   while True:\n    b=f.read(512)\n    if not b: break\n    h.update(b)\n  print(d+'/'+n, binascii.hexlify(h.digest()).decode())").stdout
    return dict(re.findall(r"^(\S+) ([0-9a-f]{64})\s*$", o, re.M))


def build(): return sketch() and programs()


if __name__ == "__main__":
    for n in sys.argv[1:] or ["esp32", "pico"]:
        print("==", n, flush=True)
        if not {"esp32": esp32, "pico": pico, "more": lambda: pico(True), "build": build}[n](): print(f"{n}: FAIL"); sys.exit(1)
    print("ready")
