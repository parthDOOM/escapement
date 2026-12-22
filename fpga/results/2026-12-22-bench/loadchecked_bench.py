"""load_checked over the real host link (bench item 4, 22 December 2026).

    python loadchecked_bench.py [--port COM8] [--out loadchecked.json]

escproof.load_checked runs here on the laptop, unchanged, with a protocol.Host whose every
frame crosses the real SPI host link: the frame goes to the Pico W over its raw REPL, the
Pico's bringup.Link clocks it into the chip, and the reply comes back. The Pico runs its own
bringup.py and barepico.py from flash (checked byte-identical to stage/ by SHA-256 before the
run; a mount leaves too little RAM). The proxy counts the
frames, so a refusal can be shown to send none.

Cases, in order, on the release bitstream at 25 MHz:
  1. uart_tx.asm, certificate for 25 MHz: admitted; loaded with read-back of the program
     words and the tape; then START, 200 ms, the context running or halted with no fault and
     the proof tripwires 0, STOP.
  2. biss_c.asm (escert CHECKED; the certificate producer refuses it, PC 4): loaded with no
     certificate: refused, 0 frames.
  2b. uart_tx.asm with its certificate missing one state: refused by the kernel, 0 frames.
  3. uart_tx.asm with nec_rx.asm's certificate: refused (bound to another image), 0 frames.
  4. uart_tx.asm with its 25 MHz certificate, board declared at 50 MHz: refused, 0 frames.
  5. After the refusals, READ_IMEM of uart_tx's extent equals uart_tx's words: nothing the
     refused loads named reached the chip.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent / "wt-i2c-contract"
sys.path[:0] = [str(REPO / "sw")]

from mpremote.transport_serial import SerialTransport  # noqa: E402

from escasm import assemble_file  # noqa: E402
from escproof import Rejected, certify, load_checked  # noqa: E402
from eschost import protocol as P  # noqa: E402

CLOCK = 25_000_000
SETUP = """
import sys, gc, os
os.chdir('/')
import bringup
gc.collect()
import barepico
gc.collect()
print(barepico.__file__, bringup.__file__)
io = barepico.open_io(sys_hz=125000000)
io.select()
hz = io.set_clock(25000000)
io.reset(True); io.sleep_ms(2); io.reset(False); io.sleep_ms(2)
L = bringup.Link(io, fast=True)
print('clock', hz)
"""


class PicoLink:
    """One host frame per call, through the Pico's bringup.Link; counts the frames."""

    def __init__(self, transport):
        self.t = transport
        self.frames = 0

    def xfer(self, frame: bytes) -> bytes:
        self.frames += 1
        out = self.t.exec("print(L.xfer(bytes.fromhex('%s')).hex())" % bytes(frame).hex())
        return bytes.fromhex(out.decode().strip())


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def refused(name, host, link, image, cert, clock, log):
    before = link.frames
    try:
        load_checked(host, image, cert, clock)
    except Rejected as error:
        sent = link.frames - before
        ok = sent == 0
        log(f"{name}: refused ({error}); frames sent {sent}: {'PASS' if ok else 'FAIL'}")
        return {"case": name, "refused": True, "reason": str(error), "frames_sent": sent, "pass": ok}
    log(f"{name}: ADMITTED, expected a refusal: FAIL")
    return {"case": name, "refused": False, "frames_sent": link.frames - before, "pass": False}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM8")
    ap.add_argument("--out", default=str(HERE / "loadchecked.json"))
    args = ap.parse_args()
    lines = []

    def log(text):
        stamp = time.strftime("%H:%M:%S")
        print(f"{stamp} {text}", flush=True)
        lines.append(f"{stamp} {text}")

    fw = REPO / "firmware"
    uart, biss, nec = (assemble_file(fw / f) for f in ("uart_tx.asm", "biss_c.asm", "nec_rx.asm"))
    record = {"clock_hz": CLOCK, "repo": str(REPO), "inputs": {f: sha(fw / f) for f in
              ("uart_tx.asm", "biss_c.asm", "nec_rx.asm")}, "cases": []}
    for f in ("escproof/__init__.py", "escproof/kernel.py", "eschost/protocol.py"):
        record["inputs"][f] = sha(REPO / "sw" / f)
    cert_uart = certify(uart, CLOCK)
    cert_nec = certify(nec, CLOCK)
    try:
        certify(biss, CLOCK)
        raise SystemExit("the producer certified biss_c; pick another refused program")
    except Rejected as error:
        record["biss_c_producer"] = f"refused: {error}"
    cert_tampered = json.loads(json.dumps(cert_uart))
    dropped = sorted(cert_tampered["contexts"]["0"], key=int)[len(cert_tampered["contexts"]["0"]) // 2]
    del cert_tampered["contexts"]["0"][dropped]
    record["tampered"] = f"uart_tx's certificate with the state at PC {dropped} removed"

    t = SerialTransport(args.port, baudrate=115200)
    t.enter_raw_repl()
    try:
        log("pico: " + t.exec(SETUP).decode().strip())
        link = PicoLink(t)
        host = P.Host(link.xfer)
        st = host.status()
        log(f"status after reset: {st}")
        if st["running"]:
            raise SystemExit("chip running after reset")

        # 1. admitted
        n0 = link.frames
        summary = load_checked(host, uart, cert_uart, CLOCK)
        log(f"uart_tx admitted: {summary['words_loaded']} words loaded and read back, "
            f"image {summary['image_sha256'][:16]}..., {link.frames - n0} frames")
        host.clear_err()
        host.start()
        time.sleep(0.2)
        st = host.status()
        ff, tick, tw = host.read_dbg(0, 14), host.read_dbg(0, 15), host.read_dbg(0, P.TRIPWIRE_SEL)
        host.stop()
        states = [(st["ctx_state"] >> (2 * k)) & 3 for k in range(4)]
        ok1 = ff == 0 and tw == 0 and states[0] in (1, 2)
        log(f"uart_tx run 200 ms: context states {states}, first fault 0x{ff:08x} (tick {tick}), "
            f"tripwires 0x{tw:x}: {'PASS' if ok1 else 'FAIL'}")
        record["cases"].append({"case": "uart_tx admitted", "summary": summary,
                                "frames_sent": link.frames - n0, "ctx_states": states,
                                "first_fault": ff, "tripwires": tw, "pass": ok1})

        # 2-4. refusals: nothing crosses the link
        record["cases"].append(refused("biss_c, no certificate (the producer refused it)", host, link, biss, None, CLOCK, log))
        record["cases"].append(refused("uart_tx, certificate with one state removed", host, link, uart, cert_tampered, CLOCK, log))
        record["cases"].append(refused("uart_tx with nec_rx's certificate", host, link, uart, cert_nec, CLOCK, log))
        record["cases"].append(refused("uart_tx declared 25 MHz, board 50 MHz", host, link, uart, cert_uart, 50_000_000, log))

        # 5. the chip still holds uart_tx
        n = max(i for i, w in enumerate(uart.words) if w) + 1
        host.stop()
        got = host.read_imem(0, n)
        ok5 = list(got) == list(uart.words[:n])
        log(f"after the refusals, READ_IMEM 0..{n - 1} equals uart_tx's words: {'PASS' if ok5 else 'FAIL'}")
        record["cases"].append({"case": "memory unchanged after refusals", "words_compared": n, "pass": ok5})
        record["frames_total"] = link.frames
    finally:
        t.exit_raw_repl()
        t.close()
    record["pass"] = all(c["pass"] for c in record["cases"])
    record["log"] = lines
    Path(args.out).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")
    log(f"load_checked bench: {'PASS' if record['pass'] else 'FAIL'} -> {args.out}")
    return 0 if record["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
