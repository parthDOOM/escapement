"""A controller on an SPI bus with one device on it, the chip. The device is a small serial memory: 03 reads, 02 writes."""
from __future__ import annotations

from .. import _ready  # noqa: F401
from ..reading import fields, hexbytes, sequence, spell, text, whole
from .common import World, first_wrong, memory_after, memory_read, no_conflict, pass_time

from esciss import Machine  # noqa: E402
from escmodels.spi import SpiController  # noqa: E402

KIND = "spi-controller"
STEPS, BYTES = 32, 256
SETUP_NS, APART_NS, RELEASE_NS = 1000, 5000, 4000        # CS_n to the first edge, CS_n high, CS_n high to a free MISO
WORDS = {"read": "read", "write": "write", "write-cut": "write, its last byte cut off", "send": "send"}


def sample(template):
    return {"schema": 1, "peer": KIND, "sck_hz": 400_000, "mode": 0, "steps": [
        {"do": "read", "offset": 16, "count": 4, "expect": "4A 41 4E 45"},
        {"do": "write", "offset": 255, "data": "11 22"},
        {"do": "read", "offset": 255, "count": 2, "expect": "11 22"},
        {"do": "write-cut", "offset": 32, "data": "33 44", "bits": 5},
        {"do": "send", "data": "9F 00 00", "expect": "FF FF FF"}],
        "memory_after": [{"offset": 0, "data": "22"}, {"offset": 32, "data": "33 00"}, {"offset": 255, "data": "11"}]}, b"\0" * 16 + b"JANE"


def parse(raw, project):
    """{"sck_hz", "mode", "steps", "memory_after"}. Steps: read, write, write-cut, whose last byte ends after so many bits, and
    send, any bytes with what comes back for each: a line that nobody drives reads as FF."""
    fields(raw, "peer", ["schema", "peer", "sck_hz", "mode", "steps"], ["memory_after"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    steps, more = [], {"read": ["offset", "count", "expect"], "write": ["offset", "data"], "write-cut": ["offset", "data", "bits"], "send": ["data", "expect"]}
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        what = text(s.get("do") if isinstance(s, dict) else None, f"{at}.do", tuple(more))
        fields(s, at, ["do", *more[what]])
        step = {"do": what, "want": b""}
        if "offset" in s:
            step["offset"] = whole(s["offset"], f"{at}.offset", 0, 255)
        if "data" in s:
            step["data"] = hexbytes(s["data"], f"{at}.data", 1, BYTES)
        if "bits" in s:
            step["bits"] = whole(s["bits"], f"{at}.bits", 1, 7)
        n = whole(s["count"], f"{at}.count", 1, BYTES) if what == "read" else len(step.get("data", b"")) if what == "send" else 0
        if "expect" in s:
            step["want"] = hexbytes(s["expect"], f"{at}.expect", n, n)
        steps.append(step)
    return {"sck_hz": whole(raw["sck_hz"], "peer.sck_hz", 1000, 20_000_000), "mode": whole(raw["mode"], "peer.mode", 0, 3), "steps": steps,
            "memory_after": memory_after(raw)}


def frame(s):
    """The bytes on MOSI, how many bits of them, and how many of the bytes that come back are of no interest."""
    if s["do"] == "send":
        return s["data"], None, 0
    if s["do"] == "read":
        return bytes([3, s["offset"]]) + bytes(len(s["want"])), None, 2
    out = bytes([2, s["offset"]]) + s["data"]
    return out, 8 * (len(out) - 1) + s["bits"] if "bits" in s else None, len(out)


def run(image, project, leaps=True):
    from ..scenarios import fault
    hz, pins, plan = project.clock_hz, project.pins, project.scenario
    us, ticks = lambda t: round(t * 1e6 / hz, 3), lambda ns: -(-ns * hz // 1_000_000_000)
    period = max(2, -(-hz // plan["sck_hz"]))
    frames = [(out, None, bits) if bits else (out, None) for out, bits, _ in map(frame, plan["steps"])]
    ctl = SpiController(pins["sck"], pins["mosi"], pins["miso"], pins["cs"], frames, mode=plan["mode"], t_high=period - period // 2, t_low=period // 2,
                        t_css=ticks(SETUP_NS), t_csh=ticks(SETUP_NS), t_idle=ticks(APART_NS), start_at=ticks(10_000))
    world = World(watch={n: pins[n] for n in ("cs", "sck", "mosi", "miso")}, devices=[ctl])
    m, steps = Machine(image, board=world), []
    for i, (s, (out, bits, skip)) in enumerate(zip(plan["steps"], map(frame, plan["steps"])), 1):
        began, late = m.now, m.now + ticks(50_000) + (8 * len(out) + 4) * period
        pass_time(m, world, late, lambda n=i: len(ctl.cs_rise) >= n, leaps)
        if len(ctl.cs_rise) < i:
            break
        pass_time(m, world, ctl.cs_rise[i - 1] + ticks(RELEASE_NS), leaps=leaps)
        got = [] if s["do"].startswith("write") else ctl.rx[i - 1][skip:]
        step = {"step": i, "do": s["do"], **{k: s[k] for k in ("offset", "bits") if k in s}, **({"sent": spell(s["data"])} if "data" in s else {}),
                **({"expected": spell(s["want"]), "received": spell(got)} if s["want"] else {}), "from_us": us(began), "to_us": us(m.now)}
        first = ctl.samples[sum((b or 8 * len(f)) for f, b, _ in map(frame, plan["steps"][:i - 1])) + 8 * skip:]
        bad = first_wrong(list(s["want"]), list(got), at=[us(t) for t in first[7::8]], us=us(m.now))
        if not bad and m.outputs()[1] >> pins["miso"] & 1:
            bad = {"what": "MISO after the frame", "expected": "released 4 us after CS_n rises", "actual": "still driven"}
        if bad:
            step["mismatch"] = {"step": i, **bad}
        steps.append(step)
    out = {"other_end": f"a model of an SPI controller in mode {plan['mode']} at {hz / period / 1000:,.0f} kHz, which also checks MISO's timing", "steps": steps,
           "ticks": m.now, "fault": fault(m, image), "edges": world.edges, **memory_read(plan, m.tape)}
    if ctl.violations:
        out["bus_errors"] = ctl.violations[:5]
        out.setdefault("mismatch", {"what": "MISO's timing", "expected": "one level from before each sampling edge to after it", "actual": ctl.violations[0]})
    return no_conflict(world, out)


def line(s):
    """A step for a person to read."""
    what = WORDS[s["do"]] + (f" {s['sent']}" if "sent" in s else "") + (f" from {s['offset']}" if "offset" in s else "")
    what += f", {s['bits']} bits of the last byte" if "bits" in s else ""
    return f"{s['step']}. {what}" + (f": {s['received'] or 'nothing'}" if "received" in s else "") + (f"; expected {s['expected']}" if "mismatch" in s and "expected" in s else "")
