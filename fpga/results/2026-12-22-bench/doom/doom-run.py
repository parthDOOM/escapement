import re
import sys
import time
from pathlib import Path

import serial
from serial.tools import list_ports

sys.path.insert(0, r"<doom-console>\laptop")
from doom_input import MSG_ALL_UP, MSG_HELLO, msg_key

log_path = Path(__file__).with_name("doom-console.log")
telemetry = re.compile(r"(\d+) words to the chip \(queue \d+, dropped (\d+)\); uio\[6\] high (\d+)%, (\d+) edges/ms \| panel: (\d+) frames, (\d+) bursts, (\d+) errors, lost (\d+)")
deadline = time.monotonic() + 35
while True:
    ports = [p for p in list_ports.comports() if p.vid == 0x2e8a and p.pid == 0x000a]
    if len(ports) == 1:
        break
    if time.monotonic() >= deadline:
        raise SystemExit(f"DOOM serial port unavailable: {list(list_ports.comports())}")
    time.sleep(0.25)
print(f"DOOM serial on {ports[0].device}", flush=True)

# Enter a game, then exercise movement and the fire input.
inputs = [
    (10 + i * 0.65 + (0 if down else 0.15), 0x28, down)
    for i in range(4) for down in (True, False)
]
inputs += [(15, 0x52, True), (16.5, 0xE0, True), (19, 0x52, False),
           (22, 0xE0, False), (26, 0x50, True), (26.75, 0x50, False),
           (31, 0xE0, True), (34, 0xE0, False)]
checks = []
bad = []
with serial.Serial(ports[0].device, 115200, timeout=0.1, write_timeout=0.3) as port, log_path.open("x", encoding="utf-8") as log:
    start = time.monotonic()
    next_hello = start
    pending = b""
    try:
        while (now := time.monotonic()) - start < 65:
            if now >= next_hello:
                port.write(MSG_HELLO)
                next_hello = now + 0.5
            while inputs and inputs[0][0] <= now - start:
                at, usage, pressed = inputs.pop(0)
                port.write(msg_key(usage, pressed))
                print(f"input t={at:.2f}s usage=0x{usage:02x} down={int(pressed)}", file=log, flush=True)
            pending += port.read(port.in_waiting or 1)
            while b"\n" in pending:
                raw, pending = pending.split(b"\n", 1)
                line = raw.decode("ascii", errors="replace").strip()
                if not line:
                    continue
                print(line, file=log, flush=True)
                match = telemetry.search(line)
                if match:
                    values = tuple(int(field) for field in match.groups())
                    checks.append(values)
                    if len(checks) == 1:
                        print("DOOM telemetry received", flush=True)
                if re.search(r"panic|hardfault|loading the chip failed|host error", line, re.I):
                    bad.append(line)
    finally:
        port.write(MSG_ALL_UP)
    if checks:
        print("Final:", checks[-1], flush=True)
    if len(checks) < 15 or bad:
        raise SystemExit(f"Missing or failed telemetry: {len(checks)} status lines, {bad}")
    assert all(drops == errors == lost == 0 for _, drops, _, _, _, _, errors, lost in checks), checks[-1]
    assert checks[-1][0] - checks[0][0] > 100_000, checks
    assert checks[-1][4] - checks[0][4] > 500, checks
    assert all(150 <= edges <= 185 for _, _, _, edges, _, _, _, _ in checks), checks
    assert any(low != high for low, high in re.findall(r"samples (\d+)\.\.(\d+)", log_path.read_text()))
    print(f"DOOM CONSOLE BENCH PASS ({len(checks)} status lines)", file=log, flush=True)
    print(f"DOOM CONSOLE BENCH PASS ({len(checks)} status lines)", flush=True)

