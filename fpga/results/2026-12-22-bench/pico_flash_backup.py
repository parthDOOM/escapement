"""Back up the bench Pico W's whole 2 MiB flash and build a UF2 that restores it.

    python pico_flash_backup.py COM8 doom/pico-flash-before.bin doom/pico-restore.uf2

Reads the flash through MicroPython (uctypes.bytearray_at at XIP 0x10000000) in base64
chunks, each checked by length and by the SHA-256 the Pico computes over it (retried on a
mismatch), checks the laptop copy against the SHA-256 the Pico computes over the same 2 MiB, and
writes a UF2 (RP2040 family 0xe48bff56, 256-byte payloads) of the whole image.
"""

import base64
import hashlib
import struct
import sys

from mpremote.transport_serial import SerialTransport

SIZE, BASE, CHUNK = 2 * 1024 * 1024, 0x10000000, 8192
FAMILY = 0xE48BFF56


def uf2(image: bytes) -> bytes:
    blocks = [image[i:i + 256] for i in range(0, len(image), 256)]
    out = bytearray()
    for n, payload in enumerate(blocks):
        head = struct.pack("<IIIIIIII", 0x0A324655, 0x9E5D5157, 0x00002000, BASE + 256 * n, 256, n,
                           len(blocks), FAMILY)
        out += head + payload + bytes(476 - len(payload)) + struct.pack("<I", 0x0AB16F30)
    return bytes(out)


def main(port, bin_out, uf2_out):
    t = SerialTransport(port, baudrate=115200)
    t.enter_raw_repl()
    try:
        t.exec("import uctypes, ubinascii, hashlib\nF = uctypes.bytearray_at(0x10000000, %d)" % SIZE)
        pico_sha = t.exec("print(ubinascii.hexlify(hashlib.sha256(F).digest()).decode())").decode().strip()
        data = bytearray()
        for a in range(0, SIZE, CHUNK):
            want = t.exec("print(ubinascii.hexlify(hashlib.sha256(F[%d:%d]).digest()).decode())" % (a, a + CHUNK)).decode().strip()
            for attempt in range(5):
                part = base64.b64decode(t.exec("print(ubinascii.b2a_base64(F[%d:%d]).decode().strip())" % (a, a + CHUNK)))
                if len(part) == CHUNK and hashlib.sha256(part).hexdigest() == want:
                    break
                print(f"chunk at {a:#x}: {len(part)} bytes, hash mismatch; retry {attempt + 1}", flush=True)
            else:
                raise SystemExit(f"chunk at {a:#x} never read back whole")
            data += part
            if a % (256 * 1024) == 0:
                print(f"read {a // 1024} KiB", flush=True)
    finally:
        t.exit_raw_repl()
        t.close()
    got = hashlib.sha256(data).hexdigest()
    assert len(data) == SIZE and got == pico_sha, (len(data), got, pico_sha)
    open(bin_out, "wb").write(data)
    open(uf2_out, "wb").write(uf2(bytes(data)))
    print(f"flash SHA-256 {got} (laptop copy = Pico's); {bin_out}; {uf2_out}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
