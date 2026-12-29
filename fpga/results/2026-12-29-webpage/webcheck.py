"""The page bench's verdict, from the Pico's log and the laptop's capture:  python webcheck.py PICO.log CAPTURE.pcapng

With two copies every frame the Pico logged has to be in the capture, byte for byte (its CRC-32 over the whole frame), although the
copy that sent it was stopped inside it, no part of the page may have been sent twice, and the page put together from the capture
has to be the one the Pico made. With one copy no stopped frame may be there, and each had to be sent again.
"""
import collections, json, struct, sys, zlib
from pathlib import Path

CHIP = bytes.fromhex("020000000001")


def frames(path):
    """Every captured frame (time in microseconds, bytes) of a pcapng file."""
    b, o = Path(path).read_bytes(), 0
    while o + 12 <= len(b):
        t, n = struct.unpack_from("<II", b, o)
        if n < 12:
            break
        if t == 6:
            hi, lo, c, orig = struct.unpack_from("<IIII", b, o + 12)
            assert c == orig, "the capture cut a frame short"
            yield (hi << 32) | lo, b[o + 28:o + 28 + c]
        o += n


def once(captured):
    """Windows' capture (pktmon) lists a frame at each layer it passes, microseconds apart: the same bytes within a millisecond are
    one frame. No two frames of the chip's come that close."""
    seen = {}
    for t, f in captured:
        if f not in seen or not 0 <= t - seen[f] < 1000:
            yield t, f
        seen[f] = t


def frame_us(n):
    return (max(n, 60) + 12) * 0.8


def judge(log, capture, out=print):
    sent, pages, end = [], [], None
    for ln in Path(log).read_text(encoding="utf-8", errors="replace").splitlines():
        for tag, to in (("tx ", sent), ("page ", pages)):
            if ln.startswith(tag + "{"):
                to.append(json.loads(ln[len(tag):]))
        if ln.startswith("end {"):
            end = json.loads(ln[4:])
    bad = []

    def need(ok, text):
        out(("  ok    " if ok else "  FAIL  ") + text)
        if not ok:
            bad.append(text)
    need(end is not None and end["frames"] == len(sent), "the Pico's log is whole: %d frames sent" % len(sent))
    cap = collections.Counter()
    stream, first = {}, {}
    for t, f in once(frames(capture)):
        if f[6:12] != CHIP:
            continue
        cap[zlib.crc32(f)] += 1
        if f[12:14] == b"\x08\x00" and f[23] == 6 and f[34:36] == b"\x00\x50":
            total = struct.unpack_from(">H", f, 16)[0]
            seq, off, port = struct.unpack_from(">I", f, 38)[0], 34 + (f[46] >> 4) * 4, f[36:38]
            if f[47] & 2:
                first[port] = seq + 1
            elif 14 + total > off and port in first:
                stream.setdefault(port, []).append(((seq - first[port]) & 0xFFFFFFFF, f[off:14 + total]))
    stopped = [s for s in sent if s["stop_us"] is not None]
    two = all(s["reported"] for s in sent)
    left = collections.Counter(int(s["crc"], 16) for s in sent)
    strange = sum((cap - left).values())
    need(strange == 0, "the capture has %d frames of the chip's, none that was not sent" % sum(cap.values()) if not strange else
         "%d captured frames match nothing the Pico sent" % strange)

    def found(group):
        c, n = collections.Counter(cap), 0
        for s in group:
            k = int(s["crc"], 16)
            if c[k] > 0:
                c[k] -= 1
                n += 1
        return n
    inside = [s for s in stopped if 0 < s["stop_us"] < frame_us(s["len"])]
    data = [s for s in stopped if s["kind"] == "page"]
    if stopped:
        need(len(inside) == len(stopped), "%d of %d stops fell inside their frame, %d to %d us after its first bit" % (
            len(inside), len(stopped), min(s["stop_us"] for s in stopped), max(s["stop_us"] for s in stopped)))
    if two:
        n = found(sent)
        need(n == len(sent), "%d of %d frames arrived, every byte as sent%s" % (
            n, len(sent), ", each with its sender stopped on the way" if len(stopped) == len(sent) else ""))
        again = [s for s in sent if s["kind"] == "page" and s["again"]]
        need(not again, "no frame of the page was sent twice" if not again else "%d frames of the page were sent again" % len(again))
        if stopped:
            who = collections.Counter(s["copy"] for s in stopped)
            need(len(who) == 2, "the first copy was stopped %d times, the second %d" % (who[0], who[1]))
    else:
        n = found(stopped)
        need(n == 0 and stopped, "to compare, one copy: %d of %d stopped frames arrived" % (n, len(stopped)))
        rest = [s for s in sent if s["stop_us"] is None]
        need(found(rest) == len(rest), "%d of %d frames that were not stopped arrived" % (found(rest), len(rest)))
        segs = {s["seg"] for s in data}
        need(segs == {s["seg"] for s in sent if s["kind"] == "page" and s["again"] and s["reported"]},
             "each of the %d cut frames of the page had to be sent again" % len(segs))
    whole = 0
    for port, parts in stream.items():
        b = b""
        for off, d in sorted(set(parts)):
            if off <= len(b):
                b = b[:off] + d
        whole += any(len(b) == p["bytes"] and zlib.crc32(b) == int(p["crc"], 16) for p in pages)
    need(whole >= 1, "%d page%s put together from the capture, byte for byte the Pico's" % (whole, "" if whole == 1 else "s"))
    out("PASS" if not bad else "FAIL: " + "; ".join(bad))
    return not bad


if __name__ == "__main__":
    sys.exit(0 if judge(sys.argv[1], sys.argv[2]) else 1)
