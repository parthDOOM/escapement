"""Change every page of the program store while two serial streams go on: python scripts/four_pages.py [--json FILE]

Two pairs run the transmitter of firmware/pairs/uart-slots.md, each sending a stream of its own. All four pages hold
program A at the start and program B, another program for the same rules, at the end. One copy at a time is replaced,
the one that does not drive, and takes the pins before the other is touched: AAAA, ABAA, BBAA, BBAB, BBBB by context. A
receiver per stream checks every byte, and measures the time from one start bit to the next.

The rules let no word in during the two slots after a copy starts, so an update holds its stream back for a moment. The
other run, `the same pauses`, holds the streams back just as long and changes nothing. The host has one SPI link for
everything, and writes the new page eight words at a time between the bytes. The chip is the simulator;
test/test_four_pages.py runs this on the chip's Verilog."""
from __future__ import annotations

import argparse
import json
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repair  # noqa: E402
from escasm import assemble, paged, understudy  # noqa: E402
from escert import certify  # noqa: E402
from escmodels import UartRx  # noqa: E402
from eschost import Host  # noqa: E402
from eschost.live import plan_update  # noqa: E402
from eschost.protocol import READ_DBG  # noqa: E402

SLOT, BIT = 4096, 217
PINS = {0: 0, 2: 2}                  # the pin of each pair, by its lead copy; the FPGA bench has the second on 1
WRITING = 16 * SLOT                  # by then the new page is written
SRC = {v: (repair.REPO / "firmware" / "pairs" / f"uart_slots_{v}.asm").read_text(encoding="utf-8") for v in "ab"}


OFF_BY_ONE = SRC["b"].replace(".equ START, 128 ", ".equ START, 129 ")     # keeps every deadline, a tick too late
TOO_LATE = SRC["b"].replace(".equ AHEAD, 192 ", ".equ AHEAD, 0 ")         # its first deadline has passed
assert SRC["b"] not in (OFF_BY_ONE, TOO_LATE)


class Line(UartRx):
    """A receiver that keeps the tick of every start bit."""

    def __init__(self, pin):
        super().__init__(pin, BIT)
        self.starts = []

    def step(self, t, bus):
        was = self._start
        out = super().step(t, bus)
        if was is None and self._start is not None:
            self.starts.append(t)
        return out


def program(ctx, version, extra="", source=None):
    return assemble(f".equ CTX, {ctx}\n.equ PIN_TX, {PINS[ctx]}\n{extra}" + (source or SRC[version]))


def image(versions, programs=None):
    """Contexts 0 and 1 a pair, 2 and 3 another, each in the page of its number."""
    p = programs or {(k, v): program(k, v) for k in (0, 2) for v in "ab"}
    im = paged({k: understudy(p[k, "a"]) for k in (0, 2)})
    im.ctx_page, im.used_words = [0, 1, 2, 3], 0
    for k, v in enumerate(versions):
        one = p[k & 2, v]
        im.words[256 * k:256 * (k + 1)] = one.words
        im.used_words += one.used_words
    im = im.check()
    assert [c.status for c in certify(im)] == ["CHECKED"] * 4, versions
    return im


class Chip(repair.Chip):
    def __init__(self, image, *devices):
        super().__init__(image, *devices, sck=3)

    def pages(self, host):
        return [list(self.m.imem[256 * p:256 * (p + 1)]) for p in range(4)]


class Streams:
    """The host's work: a byte for each pair whenever there is room, but for one that is held back."""

    def __init__(self, host, chip, seed):
        self.host, self.chip = host, chip
        self.data = {0: random.Random(seed), 2: random.Random(seed + 1)}
        self.sent, self.held = {0: [], 2: []}, set()

    def serve(self, until=0):
        """One look at both mailboxes, and more until tick `until`."""
        while True:
            full = self.host.status()["rx_full"]
            for k in (0, 2):
                if k not in self.held and not full >> k & 1:
                    b = self.data[k].randrange(256)
                    self.host.mbx_push(k, b)
                    self.sent[k].append(b)
            if self.chip.now >= until:
                return


def run(versions_after, seed=7, make=Chip, say=print):
    """`versions_after`: False to keep to the pauses and change nothing."""
    order = [("aaaa", None), ("abaa", 1), ("bbaa", 0), ("bbab", 3), ("bbbb", 2)]
    programs = {(k, v): program(k, v) for k in (0, 2) for v in "ab"}
    images = {v: image(v, programs) for v, _ in order}
    lines = {k: Line(k) for k in (0, 2)}
    chip = make(images["aaaa"], *lines.values())
    host = Host(chip)
    chip.begin(host)
    s = Streams(host, chip, seed)
    s.held = {0, 2}
    s.serve(3 * SLOT)                    # nothing in the two slots after the start
    s.held = set()
    for p in (0, 1):
        host.pair_watch(p)
    s.serve(chip.now + 12 * SLOT)
    steps = []
    for (was, _), (now, ctx) in zip(order, order[1:]):
        pair, lead, t0 = ctx >> 1, ctx & 2, chip.now
        end = (t0 // SLOT + 1) * SLOT + WRITING
        if host.pair_state(pair)["driver"] == ctx:             # the copy to be replaced must be the silent one
            assert host.pair_swap(pair, 1024, driver=ctx) == ctx ^ 1
        writes = plan_update(images[was], images[now], ctx)
        if versions_after:
            host.ctx_stop(1 << ctx)
            host.imem_page(ctx)
            for a, words in writes:
                assert a >> 8 == ctx
                for i in range(0, len(words), 8):
                    host.write_imem((a & 255) + i, words[i:i + 8])
                    s.serve()
            host.imem_page(0)
            assert chip.now < end
        s.serve(end)
        s.held = {lead}                  # let the pair send what it has, start the copy, and wait two slots
        s.serve(end + 2 * SLOT)
        if versions_after:
            host.ctx_start(1 << ctx)
        s.serve(end + 4 * SLOT + SLOT // 2)
        s.held = set()
        host.pair_watch(pair)
        s.serve(chip.now + 6 * SLOT)
        st = host.pair_state(pair)
        assert len(st["live"]) == 2 and not st["differ"], (now, st)
        if versions_after:
            assert host.pair_swap(pair, 1024, driver=ctx ^ 1) == ctx
        s.serve(chip.now + 6 * SLOT)
        st = host.pair_state(pair)
        steps.append({"pages": now.upper(), "driver": st["driver"], "ms": repair.ms(chip.now - t0),
                      "words": sum(len(w) for _, w in writes) if versions_after else 0})
        say(f"  {now.upper()}: context {st['driver']} drives pin {lead}, {steps[-1]['words']} words written, "
            f"{steps[-1]['ms']} ms, {len(lines[0].bytes) + len(lines[2].bytes)} bytes received so far")
    s.held = {0, 2}
    s.serve(chip.now + 4 * SLOT)
    assert all(host.read_dbg(k, 14) >> 31 == 0 for k in range(4)) and not host.status()["host_err"]
    pages = chip.pages(host)
    want = images["bbbb" if versions_after else "aaaa"].words
    out = {"steps": steps, "pages_as_wanted": [p == list(want[256 * k:256 * k + 256]) for k, p in enumerate(pages)],
           "ms": repair.ms(chip.now)}
    for k, rx in lines.items():
        starts = rx.starts
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        out[f"pin {k}"] = {"sent": len(s.sent[k]), "right": sum(a == b for a, b in zip(s.sent[k], rx.bytes)),
                           "received": len(rx.bytes), "faults": len(rx.errors()),
                           "longest_gap_us": round(max(gaps) / 25, 1), "longest_gap_slots": max(gaps) / SLOT,
                           "gaps_over_one_slot": sum(g > SLOT for g in gaps)}
    return out


def replaced(im, ctx, one):
    """`im` with the page of `ctx` taken from `one`."""
    new = replace(im, words=list(im.words))
    new.words[256 * ctx:256 * (ctx + 1)] = one.words
    return new


def refusals(make=Chip, say=print):
    """What the host must not let through, and that the streams go on meanwhile."""
    a, out = image("aaaa"), {"an image that is new in both pages": ""}
    if {at >> 8 for at, _ in plan_update(a, image("bbaa"), 1)} == {1}:
        out["an image that is new in both pages"] = "only the page of the copy that does not drive is written"
    try:
        plan_update(a, replaced(a, 1, program(0, "b", source=TOO_LATE)), 1)
        out["a program that can miss a deadline"] = ""
    except ValueError as e:
        out["a program that can miss a deadline"] = str(e)
    lines = {k: Line(k) for k in (0, 2)}
    chip = make(a, *lines.values())
    host = Host(chip)
    chip.begin(host)
    s = Streams(host, chip, 3)
    s.held = {0, 2}
    s.serve(3 * SLOT)
    s.held = set()
    host.pair_watch(0)

    def busy(tx):                        # the streams go on while the swap waits for its quiet moment
        if tx[0] == READ_DBG:
            host.xfer = chip
            s.serve()
            host.xfer = busy
        return chip(tx)

    host.xfer = busy
    try:
        host.pair_swap(0, 4 * SLOT, tries=60)
        out["a swap without a quiet moment"] = ""
    except OSError as e:
        out["a swap without a quiet moment"] = str(e)
    host.xfer = chip

    new = replaced(a, 1, program(0, "b", source=OFF_BY_ONE))
    host.ctx_stop(2)
    host.imem_page(1)
    for at, words in plan_update(a, new, 1):          # certified, but it does not follow the rules
        for i in range(0, len(words), 8):
            host.write_imem((at & 255) + i, words[i:i + 8])
            s.serve()
    host.imem_page(0)
    s.held = {0}
    s.serve(chip.now + 2 * SLOT)
    host.ctx_start(2)
    s.serve(chip.now + 2 * SLOT + SLOT // 2)
    s.held = set()
    host.pair_watch(0)
    s.serve(chip.now + 6 * SLOT)
    st = host.pair_state(0)
    out["a program that is one tick late"] = "the copies differ, so it is not given the pins" if st["differ"] else ""
    s.held = {0, 2}
    s.serve(chip.now + 4 * SLOT)
    out["the first copy still drives"] = st["driver"] == 0 and not st["swapping"]
    out["every byte right meanwhile"] = all(lines[k].bytes == s.sent[k] and not lines[k].errors() for k in (0, 2))
    out["bytes"] = sum(len(v) for v in s.sent.values())
    for what, why in out.items():
        say(f"  {what}: {why or 'NOT REFUSED'}")
    return out


def good(new, ref, refused):
    runs = [r[f"pin {k}"] for r in (new, ref) for k in (0, 2)]
    return (all(new["pages_as_wanted"]) and all(ref["pages_as_wanted"]) and all(refused.values())
            and all(x["sent"] == x["received"] == x["right"] and not x["faults"] for x in runs)
            and [s["driver"] for s in new["steps"]] == [1, 0, 3, 2])


def quiet(*_):
    pass


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json")
    a = ap.parse_args()
    with ProcessPoolExecutor(3) as pool:
        jobs = pool.submit(run, True, say=quiet), pool.submit(run, False, say=quiet), pool.submit(refusals, say=quiet)
        new, ref, refused = (j.result() for j in jobs)
    for step in new["steps"]:
        print("  {pages}: context {driver} took over, {words} words written, {ms} ms".format(**step))
    for name, r in (("the update", new), ("the same pauses", ref)):
        for k in (0, 2):
            x = r[f"pin {k}"]
            print(f"  {name}, pin {k}: {x['right']} of {x['sent']} bytes right, longest {x['longest_gap_us']} us "
                  f"from start to start, {x['longest_gap_slots']:g} slots, {x['gaps_over_one_slot']} gaps over one slot")
    for what, why in refused.items():
        print(f"  {what}: {why or 'NO'}")
    ok = good(new, ref, refused)
    if a.json:
        Path(a.json).write_text(json.dumps({"update": new, "pauses": ref, "refused": refused}, indent=1) + "\n",
                                encoding="utf-8", newline="\n")
    print("PASS" if ok else "FAIL")
    return not ok


if __name__ == "__main__":
    sys.exit(main())
