# A web server in frames: Ethernet frames in, Ethernet frames out, for the page bench (ethweb.py). MicroPython and CPython.
# It keeps to what eth_trx.asm and the Pico's slow link allow: a sent frame has at most 448 bytes and a received one 512 with its
# FCS, and a frame that comes while another is read or sent is lost. So it asks for segments of 400 bytes and offers a window of
# one, and has one segment of its own on the way at a time. When no acknowledgement comes it asks the other end what it has (an
# empty segment from just before the window, as a keep-alive) and sends the segment again only if that end is without it: the
# acknowledgement may be what was lost.
import random

FRAME_MAX = 448                      # eth_trx.asm's transmit buffer
SEG = FRAME_MAX - 54                 # bytes of the page in a full frame
MSS = 400                            # what the other end may send at once: 454 bytes and the FCS
RTO_MS = 1500
TRIES = 8
IDLE_MS = 30000
CONNS = 4
FIN, SYN, RST, PSH, ACK = 1, 2, 4, 8, 16


def csum(b, s=0):
    for i in range(0, len(b) - 1, 2):
        s += (b[i] << 8) | b[i + 1]
    if len(b) & 1:
        s += b[-1] << 8
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def u32(b, i):
    return (b[i] << 24) | (b[i + 1] << 16) | (b[i + 2] << 8) | b[i + 3]


class Out:
    """A frame to send and what it is: kind (arp, synack, ack, ask, page, other, rst), and for a segment of a response its number
    from 0, its connection's stop plan for it, and how often it was sent before."""
    def __init__(self, frame, kind, seg=None, plan=None, again=0):
        self.frame, self.kind, self.seg, self.plan, self.again = frame, kind, seg, plan, again


class Conn:
    def __init__(self, mac, now):
        self.mac, self.iss = mac, random.getrandbits(31) | 1
        self.rcv = 0                 # the next byte expected from the other end
        self.una = 0                 # bytes of the response acknowledged
        self.segs = None             # the response, once the request is complete
        self.plans = None
        self.at = 0                  # the segment on the way
        self.t = now
        self.tries = 0               # times it has waited in vain for this segment's acknowledgement
        self.again = 0               # times this segment was sent again
        self.asked = False
        self.first = b""             # how the request begins
        self.done = False


class Web:
    """page(path) -> (list of byte strings of at most SEG bytes, list of plans): the whole HTTP response, a frame each."""
    def __init__(self, ip, mac, page):
        self.ip, self.mac, self.page = ip, mac, page
        self.conns = {}
        self.ident = 0
        self.n = {"connections": 0, "requests": 0, "resent": 0, "asked": 0, "refused": 0, "dropped": 0}
        self.finished = 0            # responses acknowledged to their end

    # -- making frames
    def _ip(self, mac, ip, seg):
        self.ident = (self.ident + 1) & 0xFFFF
        h = bytearray(b"\x45\x00\x00\x00\x00\x00\x40\x00\x40\x06\x00\x00") + self.ip + ip
        n = 20 + len(seg)
        h[2], h[3], h[4], h[5] = n >> 8, n & 255, self.ident >> 8, self.ident & 255
        c = csum(h)
        h[10], h[11] = c >> 8, c & 255
        f = mac + self.mac + b"\x08\x00" + bytes(h) + bytes(seg)
        return f + bytes(60 - len(f)) if len(f) < 60 else f

    def _tcp(self, mac, key, port, seq, ack, flags, data=b"", opt=b""):
        ip, sport = key
        t = bytearray(20) + opt + data
        t[0], t[1], t[2], t[3] = port >> 8, port & 255, sport >> 8, sport & 255
        for i in range(4):
            t[4 + i] = (seq >> (24 - 8 * i)) & 255
            t[8 + i] = (ack >> (24 - 8 * i)) & 255
        t[12], t[13], t[14], t[15] = (20 + len(opt)) << 2, flags, MSS >> 8, MSS & 255
        p = self.ip + ip
        s = 6 + len(t)
        for i in range(0, 8, 2):
            s += (p[i] << 8) | p[i + 1]
        c = csum(t, s)
        t[16], t[17] = c >> 8, c & 255
        return self._ip(mac, ip, t)

    def _segment(self, key, c):
        """The segment of the response that is on the way; the last one also closes."""
        d = c.segs[c.at]
        last = c.at == len(c.segs) - 1
        off = sum(len(x) for x in c.segs[:c.at])
        return Out(self._tcp(c.mac, key, 80, (c.iss + 1 + off) & 0xFFFFFFFF, c.rcv, ACK | PSH | (FIN if last else 0), d),
                   "page", c.at, c.plans[c.at] if c.plans else None, c.again)

    def _resend(self, key, c, now):
        c.t, c.asked = now, False
        c.again += 1
        self.n["resent"] += 1
        return self._segment(key, c)

    # -- the other end's frames
    def wants(self, head):
        """Whether a frame that begins with `head` (at least 42 bytes) is for this server."""
        et = (head[12] << 8) | head[13]
        if et == 0x0806:
            return bytes(head[20:22]) == b"\x00\x01" and bytes(head[38:42]) == self.ip
        return et == 0x0800 and head[14] == 0x45 and head[23] == 6 and bytes(head[30:34]) == self.ip and \
            bytes(head[0:6]) == self.mac and not (head[20] & 0x3F or head[21])

    def rx(self, head, tail, now):
        """A frame whose FCS was good: its first 64 bytes (or all of it), and the last four bytes of its IP packet.
        Returns the Out to send, or None."""
        if not self.wants(head):
            return None
        if head[13] == 6:
            return Out(bytes(head[22:28]) + self.mac + b"\x08\x06\x00\x01\x08\x00\x06\x04\x00\x02" + self.mac + self.ip +
                       bytes(head[22:28]) + bytes(head[28:32]) + bytes(18), "arp")
        mac, key = bytes(head[6:12]), (bytes(head[26:30]), (head[34] << 8) | head[35])
        port, seq, ack, flags = (head[36] << 8) | head[37], u32(head, 38), u32(head, 42), head[47]
        off = 34 + (head[46] >> 4) * 4
        size = 14 + ((head[16] << 8) | head[17]) - off           # bytes of data
        if flags & RST:
            self.conns.pop(key, None)
            return None
        c = self.conns.get(key)
        if port != 80 or (c is None and not flags & SYN):
            self.n["refused"] += 1
            if flags & ACK:
                return Out(self._tcp(mac, key, port, ack, 0, RST), "rst")
            return Out(self._tcp(mac, key, port, 0, (seq + size + (1 if flags & (SYN | FIN) else 0)) & 0xFFFFFFFF, RST | ACK), "rst")
        if flags & SYN:
            if c is None or c.rcv != (seq + 1) & 0xFFFFFFFF:
                if c is None and len(self.conns) >= CONNS:       # the one that has been quiet longest gives way
                    k = min(self.conns, key=lambda k: (self.conns[k].segs is not None, self.conns[k].t))
                    del self.conns[k]
                    self.n["dropped"] += 1
                c = self.conns[key] = Conn(mac, now)
                c.rcv = (seq + 1) & 0xFFFFFFFF
                self.n["connections"] += 1
            c.t = now
            return Out(self._tcp(mac, key, 80, c.iss, c.rcv, SYN | ACK, b"", bytes((2, 4, MSS >> 8, MSS & 255))), "synack")
        c.t = now if size or flags & FIN or c.segs is None else c.t
        fresh = False
        if size > 0 or flags & FIN:
            if seq != c.rcv:                                     # seen before, or one was missed: say what is expected
                if c.segs is None:
                    return Out(self._tcp(mac, key, 80, (c.iss + 1) & 0xFFFFFFFF, c.rcv, ACK), "ack")
                fresh = True
            else:
                c.rcv = (c.rcv + size + (1 if flags & FIN else 0)) & 0xFFFFFFFF
                fresh = True
                if size > 0 and c.segs is None:
                    if not c.first:
                        c.first = bytes(head[off:64])
                    if tail != b"\r\n\r\n":                      # the request goes on in another frame
                        return Out(self._tcp(mac, key, 80, (c.iss + 1) & 0xFFFFFFFF, c.rcv, ACK), "ack")
                    self.n["requests"] += 1
                    p = c.first.split(b" ")
                    c.segs, c.plans = self.page(p[1] if len(p) > 1 and p[0] == b"GET" else b"")
                    c.t, c.tries = now, 0
                    return self._segment(key, c)
        if c.segs is None:
            if flags & FIN:                                      # it gives up before asking
                r = self._tcp(mac, key, 80, (c.iss + 1) & 0xFFFFFFFF, c.rcv, ACK | FIN)
                del self.conns[key]
                return Out(r, "ack")
            return None
        # how far the response has arrived
        got = (ack - c.iss - 1) & 0xFFFFFFFF
        end = sum(len(x) for x in c.segs[:c.at + 1])
        last = c.at == len(c.segs) - 1
        if not c.done and c.asked and got == end - len(c.segs[c.at]):    # it answers, and is without this segment
            return self._resend(key, c, now)
        if not c.done and end <= got <= end + 1:
            c.t, c.tries, c.again, c.asked = now, 0, 0, False
            if not last:
                c.at += 1
                return self._segment(key, c)
            if got == end + 1:
                c.done = True
                self.finished += 1
        if c.done and flags & FIN:
            r = self._tcp(mac, key, 80, (c.iss + 1 + end + 1) & 0xFFFFFFFF, c.rcv, ACK)
            del self.conns[key]
            return Out(r, "ack")
        if fresh and not c.done and c.at > 0 and size > 0:       # the request again, late: its answer has arrived since
            return None
        if fresh and not c.done:                                 # the request again: its answer was lost
            return self._resend(key, c, now)
        if fresh:
            return Out(self._tcp(mac, key, 80, (c.iss + 1 + end + 1) & 0xFFFFFFFF, c.rcv, ACK), "ack")
        return None

    def tick(self, now, since):
        """Call when nothing has arrived. since(a, b): milliseconds from b to a. Returns the Out that asks, or None."""
        for key in list(self.conns):
            c = self.conns[key]
            age = since(now, c.t)
            if c.segs is not None and not c.done and age >= RTO_MS:
                c.t = now
                c.tries += 1
                if c.tries > TRIES:
                    del self.conns[key]
                    self.n["dropped"] += 1
                    continue
                self.n["asked"] += 1
                c.asked = True
                off = sum(len(x) for x in c.segs[:c.at])
                return Out(self._tcp(c.mac, key, 80, (c.iss + off) & 0xFFFFFFFF, c.rcv, ACK), "ask")
            if age >= IDLE_MS:
                del self.conns[key]
        return None


# ---- the page ----------------------------------------------------------------------------------

FACTS = (
    "A program books each pin change for an exact clock tick.",
    "If the tick has passed, the chip refuses the change and stops the program.",
    "The chip has no Ethernet block. This frame is the work of a program.",
    "A second copy of the program runs one tick behind the first.",
    "When the copy that drives stops, the other has the pins from the same edge.",
    "The line unit adds the preamble and the CRC-32, and makes the Manchester code.",
    "Four programs share one core, one instruction each in turn.",
    "Before a program runs, a checker follows every path through it.",
    "The host can write a new program while the others go on.",
    "The same chip has been a USB keyboard and a CAN node.",
    "Every protocol is a program, loaded over SPI.",
    "This is the last frame of the page.",
)
CSS = ("body{background:#0c1018;color:#e7e9ef;font:19px/1.4 system-ui;max-width:44em;margin:2em auto}"
       "i,u{display:block;height:7px;background:#7cb8ee}u{background:#d9a441}"
       "small{color:#9aa3b5}")
HEAD = ("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: %d\r\nConnection: close\r\n"
        "Cache-Control: no-store\r\n\r\n")


def frame_us(n):
    """How long a frame of n bytes (without its FCS) is on the wire, from its preamble to its last bit."""
    return (max(n, 60) + 12) * 8 // 10


def make_page(stops, single, rows=len(FACTS)):
    """The response as one byte string a frame, and the plan of each: (microseconds into the frame, copy to stop) or None.
    A row for a frame stands in that frame; the first three carry the head too, so their rows come with the third at the latest."""
    total = rows * SEG
    plans = []
    for k in range(rows):
        us = frame_us(FRAME_MAX)
        plans.append((random.randrange(us * 2 // 10, us * 8 // 10), random.randrange(2)) if stops else None)

    def row(k):
        s = "<p>" + FACTS[k if k < rows - 1 else len(FACTS) - 1]
        if single or plans[k] is None:
            return s + "<br><small>Frame %d of %d</small>\n" % (k + 1, rows)
        d, who = plans[k]
        return s + "<i><u style=width:%d%%></u></i><small>Frame %d of %d. The %s copy was stopped %d &micro;s in, the %s sent the rest." \
            "</small>\n" % (100 * d // frame_us(FRAME_MAX), k + 1, rows, ("first", "second")[who], d, ("second", "first")[who])
    text = (HEAD % (total - len(HEAD % total)) + "<!doctype html><title>Escapement</title><link rel=icon href=data:,><style>" + CSS +
            "</style><h1>" + ("One copy of the program" if single else "This page is sent by a program that keeps being stopped") + "</h1>\n")
    out = bytearray(text.encode())
    segs = []
    for k in range(3):
        out += row(k).encode()
    if len(out) > 3 * SEG:
        raise ValueError("the head and three rows take %d bytes" % len(out))
    out += b" " * (3 * SEG - len(out))
    for k in range(3):
        segs.append(bytes(out[k * SEG:(k + 1) * SEG]))
    for k in range(3, rows):
        r = row(k).encode()
        segs.append(r + b" " * (SEG - len(r)))
    if sum(len(s) for s in segs) != total or max(len(s) for s in segs) != SEG:
        raise ValueError("the page's frames have the wrong length")
    return segs, plans


NOT_FOUND = b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
