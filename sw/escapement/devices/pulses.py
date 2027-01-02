"""A receiver of pulses, as someone's own protocol has it. What a start, a 0 and a 1 look like is written down for it apart from
the table that the program is made from, so a mistake in the table does not agree with itself."""
from __future__ import annotations

import re

from .. import _ready  # noqa: F401
from ..problems import Problem
from ..reading import fields, sequence, text, whole
from .common import World, no_conflict, pass_time

from esciss import Machine  # noqa: E402
from esciss.decode import decode as decode_word  # noqa: E402

KIND = "pulse-receiver"
STEPS = 16


def sample(template):
    return {"schema": 1, "peer": KIND, "pulse_level": 1, "start_us": [3600, 1200], "zero_us": [300, 900], "one_us": [900, 300], "bits": 16, "order": "msb",
            "tolerance_percent": 20, "steps": [{"do": "send", "word": "A53C", "expect": "A53C"}, {"do": "send", "word": "0001", "expect": "0001"}]}, None


def parse(raw, project):
    """{"pulse_level", "start_us", "zero_us", "one_us", "bits", "order", "tolerance_percent", "steps": [{"do", "word", "expect"}]}.
    Each of the three is a pulse and the gap after it; [] for a start that the protocol does not have. A word is hexadecimal."""
    fields(raw, "peer", ["schema", "peer", "pulse_level", "start_us", "zero_us", "one_us", "bits", "order", "tolerance_percent", "steps"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    out = {"level": whole(raw["pulse_level"], "peer.pulse_level", 0, 1), "bits": whole(raw["bits"], "peer.bits", 1, 32), "order": text(raw["order"], "peer.order", ("msb", "lsb")),
           "tolerance": whole(raw["tolerance_percent"], "peer.tolerance_percent", 1, 45)}
    for k in ("start", "zero", "one"):
        pair = sequence(raw[f"{k}_us"], f"peer.{k}_us", 0 if k == "start" else 2, 2)
        if len(pair) == 1:
            raise Problem("project.type", "a pulse and the gap after it, or nothing", field=f"peer.{k}_us")
        out[k] = [whole(v, f"peer.{k}_us[{j}]", 1, 100_000) for j, v in enumerate(pair, 1)]
    near = lambda a, b: abs(a - b) <= out["tolerance"] / 100 * (a + b)
    if near(out["zero"][0], out["one"][0]) and near(out["zero"][1], out["one"][1]):
        raise Problem("project.ambiguous", "within this tolerance a 0 can pass for a 1", field="peer.tolerance_percent", next="a smaller tolerance, or pulses further apart")
    word = re.compile(f"[0-9A-Fa-f]{{{-(-out['bits'] // 4)}}}")
    steps = []
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        fields(s, at, ["do", "word", "expect"])
        text(s["do"], f"{at}.do", ("send",))
        for k in ("word", "expect"):
            if not word.fullmatch(text(s[k], f"{at}.{k}")) or int(s[k], 16) >> out["bits"]:
                raise Problem("project.hex", f"a word of {out['bits']} bits in hexadecimal digits", field=f"{at}.{k}", actual=s[k])
        steps.append({"word": int(s["word"], 16), "want": int(s["expect"], 16)})
    return out | {"steps": steps}


def decode(edges, plan, us):
    """(word, None), or (None, what is wrong) of the edges of one frame, [(tick, level)]. The gap after the last bit has no end of
    its own: it may be any length that is not too short."""
    spans = [(level == plan["level"], us(b - a), us(a)) for (a, level), (b, _) in zip(edges, edges[1:] + [(float("inf"), 0)])]
    while spans and not spans[0][0]:
        spans.pop(0)
    close = lambda got, want, last: got >= want * (1 - plan["tolerance"] / 100) and (last or got <= want * (1 + plan["tolerance"] / 100))
    names = [*(["the start"] if plan["start"] else []), *[f"bit {n + 1}" for n in range(plan["bits"])]]
    word = 0
    for n, name in enumerate(names):
        pair, last = spans[2 * n:2 * n + 2], n == len(names) - 1
        kinds = ["start"] if name == "the start" else ["zero", "one"]
        hit = next((k for k in kinds if len(pair) == 2 and close(pair[0][1], plan[k][0], False) and close(pair[1][1], plan[k][1], last)), None)
        if hit is None:
            shown = " then ".join(f"{v:,.1f} us" if v != float("inf") else "no more" for _, v, _ in pair) or "nothing"
            return None, {"what": name, "expected": " or ".join(f"{plan[k][0]:,} then {plan[k][1]:,} us" for k in kinds), "actual": shown, **({"us": round(pair[0][2], 3)} if pair else {})}
        if name != "the start":
            bit = n - (len(names) - plan["bits"])
            word |= (hit == "one") << (plan["bits"] - 1 - bit if plan["order"] == "msb" else bit)
    return word, None


def run(image, project, leaps=True):
    from ..scenarios import fault
    hz, plan = project.clock_hz, project.scenario
    (pin,), us = [p["pin"] for p in project.definition["pins"].values()], lambda t: t * 1e6 / hz
    silent = 2 * max([*plan["start"], *plan["zero"], *plan["one"]])      # after this much nothing more belongs to a frame
    most, digits = int((sum(plan["start"]) + plan["bits"] * max(sum(plan["zero"]), sum(plan["one"])) + silent) * 3 * hz / 1e6) + hz // 100, -(-plan["bits"] // 4)
    world = World(watch={"signal": pin})
    m, steps = Machine(image, board=world), []
    pass_time(m, world, hz // 1000, leaps=leaps)
    for i, s in enumerate(plan["steps"], 1):
        began, seen = m.now, len(world.edges["signal"])
        m.host_rx_push(0, s["word"])
        gap = int(silent * hz / 1e6)
        pass_time(m, world, began + most, lambda: m.now - max(world.moved, began) > gap and m.now - began > hz // 1000, leaps)
        frame = world.edges["signal"][seen:]
        word, bad = decode(frame, plan, us)
        got = "" if word is None else f"{word:0{digits}X}"
        pass_time(m, world, m.now + most, lambda: m.ctx[0].state != 1 or not m.ctx[0].fifo and decode_word(m.imem[m.ctx[0].pc]).name == "POP", leaps)      # its own last gap
        step = {"step": i, "do": "send", "word": f"{s['word']:0{digits}X}", "expected": f"{s['want']:0{digits}X}", "received": got, "from_us": round(us(began), 3), "to_us": round(us(m.now), 3)}
        if bad or word != s["want"]:
            step["mismatch"] = {"step": i, **(bad or {"what": "the word", "expected": step["expected"], "actual": got})}
        steps.append(step)
    return no_conflict(world, {"other_end": f"a receiver of {plan['bits']} bits, each a pulse and a gap, {plan['tolerance']}% either way", "steps": steps, "ticks": m.now,
                               "fault": fault(m, image), "edges": world.edges})


def line(s):
    """A step for a person to read."""
    return f"{s['step']}. sent {s['word']}, received {s['received'] or 'no frame'}" + (f"; expected {s['expected']}" if "mismatch" in s else "")
