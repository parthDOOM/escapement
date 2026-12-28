"""Every byte of the captured frames against what the bench sent: python ethcap.py"""
import collections, struct, sys, types
from pathlib import Path
H = Path(__file__).resolve().parent
def frame(n, size=900):                                      # ethpair.py's
    f = b"\xff" * 6 + b"\x02\x00\x00\x00\x00\x01" + b"\x88\xb5" + b"escapement eth_pair %d " % n
    return f + bytes((7 * n + 31 * i) & 255 for i in range(size - len(f)))
def plain(n):                                                # ethbench.test_frame
    f = b"\xff" * 6 + b"\x02\x00\x00\x00\x00\x01" + b"\x88\xb5" + b"escapement eth_tx %d" % n
    return f + bytes(60 - len(f))
def frames(p):
    b, o = p.read_bytes(), 0
    while o + 12 <= len(b):
        t, n = struct.unpack_from("<II", b, o)
        if n < 12: break
        if t == 6:
            c = struct.unpack_from("<I", b, o + 20)[0]; d = b[o + 28:o + 28 + c]
            if d[12:14] == b"\x88\xb5": yield d
        o += n
def tell(name, kinds):
    got = list(frames(H / "eth/capture" / (name + ".pcapng"))); left = collections.Counter(got)
    for what, make, count in kinds:
        n = sum(left.pop(make(k), 0) > 0 for k in range(1, count + 1)); print(f"{what}: {n} of {count} captured, every byte as sent", flush=True)
    print(f"{name}: {len(got)} captured frames, {sum(left.values())} that match nothing sent", [(len(k), k[14:40]) for k in list(left)[:3]])
tell("frames", [("plain", plain, 20), ("with a takeover inside", frame, 40)]); tell("control", [("control, no understudy", frame, 10)])
