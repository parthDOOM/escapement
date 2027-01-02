"""A remote control of the NEC kind, seen through an infrared receiver module: the line is low during a burst."""
from __future__ import annotations

import re

from .. import _ready  # noqa: F401
from ..problems import Problem
from ..reading import fields, sequence, text, whole
from .common import World, no_conflict, pass_time

from esciss import Machine  # noqa: E402
from escmodels.nec import NecSource, nec_raw  # noqa: E402

KIND = "ir-remote"
STEPS, CONTEXT = 16, 1
APART_US = 12_000                        # a silence long enough to end whatever came before


def sample(template):
    return {"schema": 1, "peer": KIND, "speed_percent": 100, "steps": [
        {"do": "frame", "address": 0x04, "command": 0x08, "expect": "0x04: 0x08"}, {"do": "repeat", "expect": "repeat"},
        {"do": "frame-damaged", "address": 0x04, "command": 0x09, "expect": ""}, {"do": "frame", "address": 0x1234, "command": 0xC3, "expect": "0x1234: 0xC3"}]}, None


def parse(raw, project):
    """{"speed_percent", "steps": [{"do", "address", "command", "expect"}]}. An address above 255 is one of 16 bits. A damaged
    frame has one bit of the command's check turned over. "expect" is as "0x04: 0x08", "repeat", or "" for nothing."""
    fields(raw, "peer", ["schema", "peer", "speed_percent", "steps"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    steps = []
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        what = text(s.get("do") if isinstance(s, dict) else None, f"{at}.do", ("frame", "frame-damaged", "repeat"))
        fields(s, at, ["do", *(["address", "command"] if what != "repeat" else []), "expect"])
        want = text(s["expect"], f"{at}.expect")
        if not re.fullmatch(r"|repeat|0x[0-9A-F]{2}([0-9A-F]{2})?: 0x[0-9A-F]{2}", want):
            raise Problem("project.type", "what the program has to report", field=f"{at}.expect", expected='"0x04: 0x08", "repeat", or "" for nothing', actual=want)
        step = {"do": what, "want": want}
        if what != "repeat":
            step |= {"address": whole(s["address"], f"{at}.address", 0, 0xFFFF), "command": whole(s["command"], f"{at}.command", 0, 255)}
        steps.append(step)
    return {"speed": whole(raw["speed_percent"], "peer.speed_percent", 50, 200), "steps": steps}


def bits(s):
    """The 32 bits of a frame, the first sent lowest, or None for a repeat code."""
    if s["do"] == "repeat":
        return None
    a = s["address"]
    raw = nec_raw(a & 0xFF, s["command"]) if a < 256 else a | (nec_raw(0, s["command"]) & 0xFFFF0000)
    return raw ^ (1 << 27 if s["do"] == "frame-damaged" else 0)


def show(word):
    """What the program's word says."""
    if word >> 31:
        return "repeat"
    wide = word >> 24 & 1
    return f"0x{word & 0xFFFF:04X}: 0x{word >> 16 & 0xFF:02X}" if wide else f"0x{word & 0xFF:02X}: 0x{word >> 16 & 0xFF:02X}"


def run(image, project, leaps=True):
    from ..scenarios import fault
    hz, pin, plan = project.clock_hz, project.pins["ir"], project.scenario
    us, ticks = lambda t: round(t * 1e6 / hz, 3), lambda u: round(u * hz / 1e6)
    world = World({pin: [(0, 1)]}, {"ir": pin})
    m, steps = Machine(image, board=world), []
    pass_time(m, world, ticks(1000), leaps=leaps)
    for i, s in enumerate(plan["steps"], 1):
        began = m.now
        marks = NecSource(pin, [(began + 8, bits(s))], tick_ns=1e9 / hz, scale=100 / plan["speed"]).marks
        world.add(pin, [e for a, b in marks for e in ((round(a), 0), (round(b), 1))])
        got, end = [], round(marks[-1][1]) + ticks(APART_US)
        while m.now < end and not m.ff.valid:
            pass_time(m, world, end, lambda: m.ctx[CONTEXT].tx, leaps)
            word = m.host_tx_pop(CONTEXT)
            if word is not None:
                got.append(show(word))
            pass_time(m, world, min(end, m.now + 8))
        step = {"step": i, "do": s["do"], **{k: s[k] for k in ("address", "command") if k in s}, "expected": s["want"], "received": ", ".join(got),
                "from_us": us(began), "to_us": us(m.now)}
        if step["received"] != s["want"]:
            step["mismatch"] = {"step": i, "what": "the report", "expected": s["want"] or "nothing", "actual": step["received"] or "nothing", "us": us(m.now)}
        steps.append(step)
    return no_conflict(world, {"other_end": f"a model of an NEC remote at {plan['speed']}% of its speed, through a receiver module", "steps": steps, "ticks": m.now,
                               "fault": fault(m, image), "edges": world.edges})


def line(s):
    """A step for a person to read."""
    what = "a repeat code" if s["do"] == "repeat" else f"{'a damaged frame' if 'damaged' in s['do'] else 'a frame'}, address 0x{s['address']:02X}, command 0x{s['command']:02X}"
    return f"{s['step']}. {what}: {s['received'] or 'nothing reported'}" + (f"; expected {s['expected'] or 'nothing'}" if "mismatch" in s else "")
