"""Held-out round 2, pool 10: DMX512 receiver. The cases the program is judged by
(heldout/round2/README.md). Each drives the program's pin with the DMX512 sender model
(sw/escmodels/dmx_source.py) and checks the packets the program reports and the universe it
keeps in the tape, worked out from the script: every slot of a NULL START Code packet up to a
framing error, in dmx512_tx.asm's layout. Every script ends with a BREAK, which ends its last
packet.

The program's parameters are the sheet's: CTX, CLK_KHZ, PIN_RX, TAPE.
"""

from escmodels import Board, HostScript
from escmodels.dmx_source import DmxSource

PROGRAM = "dmx512_rx.asm"


def expect(script, tape_base=0):
    """The reports and the tape the script should leave: each packet with a good BREAK (88 us)
    and MAB (8 us) is reported at the next BREAK, its slots taken up to a framing error (513
    at most), and a NULL START Code packet's taken slots written to the tape."""
    reports, tape = [], {}
    pend = None                                # the packet a BREAK will end
    for item in script:
        if item[0] == "low":
            if pend is not None and item[1] < 88:
                pend["cut"] = True             # an invalid break: a framing error
            elif item[1] >= 88:                # a BREAK: the packet is over
                if pend is not None:
                    reports.append(pend)
                pend = None
            continue
        if item[0] != "packet":
            continue
        _, start, slots, *rest = item
        o = rest[0] if rest else {}
        if pend is not None:
            reports.append(pend)
        if o.get("brk", 100.0) < 88 or o.get("mab", 12.0) < 8:
            pend = None                        # not a BREAK, or the MAB too short: no packet
            continue
        allslots = [start] + list(slots)
        cut = o.get("stop_low")
        taken = allslots[:cut] if cut is not None else allslots
        taken = taken[:513]
        pend = {"start": start, "n": len(taken), "cut": cut is not None}
        if start == 0:
            for i, b in enumerate(taken):
                w = (tape_base + i // 4) % 256    # the tape's 8-bit address wraps
                old = tape.get(w, 0)
                tape[w] = (old & ~(0xFF << 8 * (i % 4))) | b << 8 * (i % 4)
            if len(taken) % 4:                 # the last word: its slots, zeros above
                w = (tape_base + len(taken) // 4) % 256
                k = len(taken) % 4
                tape[w] &= (1 << 8 * k) - 1
    words = [(1 << 31 if r["cut"] else 0) | r["n"] << 16 | r["start"] for r in reports]
    return words, tape


def _case(clk_khz, script, pin=0, ctx=0, tape_base=0, poll=1000):
    words, tape = expect(script, tape_base)

    def factory():
        src = DmxSource(pin, 1e6 / clk_khz, script)
        h = HostScript([], drain=[ctx], poll=poll)

        def check(board, hh):
            errs = []
            got = hh.received[ctx]
            if got != words:
                errs.append(f"reports {[hex(w) for w in got]}, want {[hex(w) for w in words]}")
            if hh.machine is not None:
                bad = {w: (hh.machine.tape[w], v) for w, v in tape.items() if hh.machine.tape[w] != v}
                if bad:
                    errs.append(f"tape words (got, want): {dict(list({hex(k): (hex(a), hex(b)) for k, (a, b) in bad.items()}.items())[:6])}")
            return errs + board.errors()
        return Board(src, h), h, check
    return factory


def us_of(script):
    t = 20.0
    for item in script:
        if item[0] in ("mark", "low"):
            t += item[1]
        else:
            o = item[3] if len(item) > 3 else {}
            t += o.get("brk", 100) + o.get("mab", 12) + (len(item[2]) + 1) * (11 * o.get("bit", 4.0) + o.get("mark", 0))
    return t


def ticks(clk_khz, script):
    return int(us_of(script) * clk_khz / 1000) + 2000


FULL = [(7 * i + 3) & 0xFF for i in range(512)]
SHORT = [0x10, 0x20, 0x30, 0x40, 0x50, 0x60, 0x70]
END = [("mark", 1200), ("low", 100), ("mark", 20)]   # a BREAK ends the last packet
DEFAULT = [("packet", 0, FULL), ("mark", 30), ("packet", 0, SHORT), ("mark", 1000), ("packet", 0, [0xEE])] + END
TIMING = [("packet", 0, SHORT, {"brk": 88.0, "mab": 8.0, "bit": 3.92}), ("mark", 1000),
          ("packet", 0, SHORT[::-1], {"bit": 4.08, "mark": 13}), ("mark", 1000),
          ("packet", 0, list(range(100, 140)), {"brk": 300, "mab": 500, "mark": 1.5}), ("mark", 1200),
          ("packet", 0, [1])] + END
ERRORS = [("packet", 0, SHORT), ("mark", 1000),
          ("packet", 0, list(range(40)), {"stop_low": 9}), ("mark", 400),
          ("packet", 0xCC, [1, 2, 3, 4, 5]), ("mark", 1000),
          ("packet", 0, [9, 9, 9], {"mab": 6}), ("mark", 1000),
          ("packet", 0, [5, 6, 7]), ("mark", 200), ("low", 60), ("mark", 1000),
          ("packet", 0, list(range(1, 200)) * 3), ("mark", 1000),
          ("packet", 0, [0x77])] + END

CASES = {
    # the defaults: a full universe, slots back to back, then a short packet and a one-slot
    # packet over it
    "dmx512_rx_universe": ({}, ticks(25000, DEFAULT), _case(25000, DEFAULT)),
    # what a receiver must take: the shortest BREAK and MAB with 3.92 us bits, 4.08 us bits with
    # marks between slots, a long BREAK and MAB with short marks
    "dmx512_rx_timing": ({}, ticks(25000, TIMING), _case(25000, TIMING)),
    # a framing error (the rest of the packet discarded), another START Code (counted, not
    # stored), a MAB of 6 us (no packet), a low of 60 us (no BREAK: a framing error), a packet
    # of 598 slots (513 taken)
    "dmx512_rx_errors": ({}, ticks(25000, ERRORS), _case(25000, ERRORS)),
    # 20 MHz, the slowest clock the program takes: slots back to back at 3.92 and 4.08 us bits
    "dmx512_rx_20mhz": ({"CLK_KHZ": 20000}, ticks(20000, TIMING[:4] + END), _case(20000, TIMING[:4] + END)),
    # 50 MHz, context 3, pin 7, the universe at tape word 0x80
    "dmx512_rx_50mhz_ctx3": ({"CLK_KHZ": 50000, "CTX": 3, "PIN_RX": 7, "TAPE": 0x80},
                             ticks(50000, DEFAULT), _case(50000, DEFAULT, pin=7, ctx=3, tape_base=0x80)),
}


def _judges():
    """sigrok's uart decoder (250 kbit/s, 8N2) reads the first case's line: every slot of the
    whole universe, of the short packet and of the one-slot packet, the START Code first, in
    order. (libsigrokdecode 0.5.3's
    dmx512 decoder misreads slots sent back to back, so the uart decoder reads them, as
    test/cosim/judges.py does for dmx512_tx.)"""
    from judges import Judge, hexes, text

    def ok(lines):
        t = [x for x in text(lines) if len(x) == 2]
        found = 0
        for want in (hexes([0] + SHORT), hexes([0, 0xEE]), hexes([0] + FULL)):
            if any(t[i:i + len(want)] == want for i in range(len(t) - len(want) + 1)):
                found += 1
        return found == 3
    return [Judge("dmx512_rx_universe", ["uart:rx=dmx:baudrate=250000:stop_bits=2"], {"dmx": 0}, ok, "dmx",
                  "uart=rx-data:rx-warnings", "sigrok uart, 8N2 at 250 kbit/s: the packets' slots in order")]


def __getattr__(name):
    if name == "JUDGES":
        return _judges()
    raise AttributeError(name)
