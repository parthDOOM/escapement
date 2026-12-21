"""A GDS file's layout identity, for pairing site data with the master harden it describes.

Every harden writes the time it ran into the GDSII stream: the BGNLIB record and each
BGNSTR record carry twelve 16-bit date fields (GDSII stream format, record types 0x01 and
0x05). Two hardens of the same layout therefore differ in their file SHA-256 but not in
anything drawn. `layout_sha256` hashes the stream with those date fields zeroed, so a block
map made from one harden still pairs with a re-harden of the same layout, and any change
to a shape, a cell or a name still breaks the pairing.
"""
import hashlib
from pathlib import Path

BGNLIB, BGNSTR = 0x01, 0x05
DATE_RECORD_BYTES = 4 + 24          # header, then twelve INT2 date fields


def layout_sha256(path) -> str:
    data = bytearray(Path(path).read_bytes())
    i = 0
    while i + 4 <= len(data):
        n = (data[i] << 8) | data[i + 1]
        if n == 0 and not any(data[i:]):
            del data[i:]                # zero padding after ENDLIB is not part of the layout
            break
        if n < 4:
            raise ValueError(f"{path}: GDSII record of length {n} at byte {i}")
        if data[i + 2] in (BGNLIB, BGNSTR):
            if n != DATE_RECORD_BYTES:
                raise ValueError(f"{path}: date record of length {n} at byte {i}")
            data[i + 4:i + n] = bytes(n - 4)
        i += n
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        print(layout_sha256(p), p)
