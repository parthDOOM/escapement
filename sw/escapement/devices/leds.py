"""A chain of WS2812B LEDs at the end of a wire. Each step is one picture: what colours the LEDs latch."""
from __future__ import annotations

import re

from .. import _ready  # noqa: F401
from ..problems import Problem
from ..reading import fields, hexbytes, sequence, text, whole
from .common import World, first_wrong, no_conflict, pass_time

from esciss import Machine  # noqa: E402
from escmodels import Ws2812Decoder  # noqa: E402

KIND = "led-chain"
STEPS, LEDS, CONTEXT = 16, 64, 3


def sample(template):
    return {"schema": 1, "peer": KIND, "steps": [{"do": "show", "colour": "00 FF 10", "add": "00 00 01", "leds": 3, "expect": "00FF10 00FF11 00FF12"},
                                                 {"do": "show", "colour": "80 00 00", "add": "00 00 00", "leds": 1, "expect": "800000"},
                                                 {"do": "show", "colour": "FF FF FF", "add": "00 00 00", "leds": 0, "expect": ""}]}, None


def parse(raw, project):
    """{"steps": [{"do", "colour", "add", "leds", "expect"}]}. Colours are green, red, blue. The first LED gets "colour", and
    each after it the one before plus "add". "expect" has six digits for each LED."""
    fields(raw, "peer", ["schema", "peer", "steps"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    steps = []
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        fields(s, at, ["do", "colour", "add", "leds", "expect"])
        text(s["do"], f"{at}.do", ("show",))
        want = text(s["expect"], f"{at}.expect").split()
        for w in want:
            if not re.fullmatch(r"[0-9A-Fa-f]{6}", w):
                raise Problem("project.hex", "a colour is six hexadecimal digits: green, red, blue", field=f"{at}.expect", actual=w)
        steps.append({"colour": hexbytes(s["colour"], f"{at}.colour", 3, 3), "add": hexbytes(s["add"], f"{at}.add", 3, 3),
                      "leds": whole(s["leds"], f"{at}.leds", 0, LEDS), "want": [int(w, 16) for w in want]})
    return {"steps": steps}


class Chain(Ws2812Decoder):
    """It acts on edges alone, so the ticks between them can be left out."""

    def next(self, t):
        return None


def run(image, project, leaps=True):
    from ..scenarios import fault
    hz, pin, plan = project.clock_hz, project.pins["data"], project.scenario
    us, ticks = lambda t: round(t * 1e6 / hz, 3), lambda u: round(u * hz / 1e6)
    chain = Chain(pin, tick_ns=1e9 / hz)
    world = World(watch={"data": pin}, devices=[chain])
    m, steps = Machine(image, board=world), []
    pass_time(m, world, ticks(10), leaps=leaps)
    for i, s in enumerate(plan["steps"], 1):
        began, seen = m.now, len(chain.frames)
        for word in (int.from_bytes(s["colour"], "big"), int.from_bytes(s["add"], "big"), s["leds"]):
            pass_time(m, world, m.now + ticks(100), lambda: len(m.ctx[CONTEXT].rx) < 2, leaps)
            m.host_rx_push(CONTEXT, word)
            pass_time(m, world, m.now + 8)
        pass_time(m, world, m.now + ticks(400 + 40 * s["leds"]), lambda: m.ctx[CONTEXT].tx, leaps)
        reply = m.host_tx_pop(CONTEXT)
        chain.finish()
        got = [w for f in chain.frames[seen:] for w in f]
        step = {"step": i, "do": "show", "colour": s["colour"].hex().upper(), "add": s["add"].hex().upper(), "leds": s["leds"],
                "expected": " ".join(f"{w:06X}" for w in s["want"]), "received": " ".join(f"{w:06X}" for w in got), "from_us": us(began), "to_us": us(m.now)}
        bad = first_wrong(s["want"], got, "LED", "{:06X}".format, us=us(m.now))
        if not bad and reply != 1:
            bad = {"what": "the reply", "expected": "1 when the picture is out", "actual": "nothing" if reply is None else str(reply)}
        if bad:
            step["mismatch"] = {"step": i, **bad}
        steps.append(step)
        if m.ff.valid:
            break
    out = {"other_end": "a model of a WS2812B chain, which also checks each pulse against the datasheet", "steps": steps, "ticks": m.now, "fault": fault(m, image), "edges": world.edges}
    if chain.violations:
        out["bus_errors"] = chain.violations[:5]
        out.setdefault("mismatch", {"what": "a pulse", "expected": "as WorldSemi's table has it", "actual": chain.violations[0]})
    return no_conflict(world, out)


def line(s):
    """A step for a person to read."""
    return (f"{s['step']}. {s['leds']} LED{'s' * (s['leds'] != 1)} from {s['colour']}, each {s['add']} more: {s['received'] or 'none lit anew'}"
            + (f"; expected {s['expected'] or 'none'}" if "mismatch" in s else ""))
