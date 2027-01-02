"""A sender on a UART line, which the chip listens to. What the program gives its host is what counts."""
from __future__ import annotations

import re

from .. import _ready  # noqa: F401
from ..problems import Problem
from ..reading import fields, hexbytes, sequence, spell, text, whole
from .common import World, first_wrong, no_conflict, pass_time

from esciss import Machine  # noqa: E402

KIND = "uart-sender"
STEPS, BYTES, CONTEXT = 16, 256, 1


def sample(template):
    return {"schema": 1, "peer": KIND, "baud": template.settings["baud"].default, "host_reads_every_us": 20,
            "steps": [{"do": "send", "data": "48 69 21", "expect": "48 69 21"}, {"do": "send-without-stop", "data": "41", "expect": "41! FF"},
                      {"do": "send", "data": "00 FF 80 A5", "expect": "00 FF 80 A5"}]}, None


def follow(raw, settings):
    return {**raw, "baud": settings["baud"]}


def parse(raw, project):
    """{"baud", "host_reads_every_us", "steps": [{"do", "data", "expect"}]}. `send-without-stop` leaves the line low where the
    stop bit of each byte belongs. In "expect" a byte has a ! if the program has to flag it."""
    fields(raw, "peer", ["schema", "peer", "baud", "host_reads_every_us", "steps"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    steps = []
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        fields(s, at, ["do", "data", "expect"])
        steps.append({"do": text(s["do"], f"{at}.do", ("send", "send-without-stop")), "data": hexbytes(s["data"], f"{at}.data", 1, BYTES),
                      "want": flagged(s["expect"], f"{at}.expect")})
    whole(sum(len(s["data"]) for s in steps), "peer.steps: bytes to send in all", 1, BYTES)
    return {"baud": whole(raw["baud"], "peer.baud", 300, 1_000_000), "steps": steps,
            "every": whole(raw["host_reads_every_us"], "peer.host_reads_every_us", 10, 100_000)}


def flagged(v, where):
    """"48 41!" as [0x48, 0x141]: the words that the program gives its host."""
    out = []
    for p in text(v, where).split():
        if not re.fullmatch(r"[0-9A-Fa-f]{2}!?", p):
            raise Problem("project.hex", "bytes are pairs of hexadecimal digits, with a ! after one that has to be flagged", field=where, actual=p)
        out.append(int(p[:2], 16) | (0x100 if p.endswith("!") else 0))
    return out


def show(word):
    return f"{word & 0xFF:02X}" + ("!" if word & 0x100 else "") if word < 0x200 else f"0x{word:08X}"


def run(image, project, leaps=True):
    from ..scenarios import fault
    hz, pin, plan = project.clock_hz, project.pins["rx"], project.scenario
    bit, us = hz / plan["baud"], lambda t: t * 1e6 / hz
    world = World({pin: [(0, 1)]}, {"rx": pin})
    m = Machine(image, board=world)
    every = max(8, round(plan["every"] * hz / 1e6))
    steps, turn = [], every
    pass_time(m, world, int(4 * bit), leaps=leaps)
    for i, s in enumerate(plan["steps"], 1):
        began, t = m.now, m.now + 4.0
        for b in s["data"]:
            stop = s["do"] == "send"
            for level in [0, *(b >> n & 1 for n in range(8)), int(stop), *([] if stop else [1])]:
                world.add(pin, [(round(t), level)])
                t += bit
        end, got, at = round(t + 12 * bit) + 2 * every, [], []
        while m.now < end and not m.ff.valid:                # the host looks into the mailbox at its own pace
            turn = max(turn, m.now + 1)
            pass_time(m, world, min(turn, end), leaps=leaps)
            if m.now >= turn:
                turn += every
                word = m.host_tx_pop(CONTEXT)
                if word is not None:
                    got.append(word)
                    at.append(us(m.now))
        step = {"step": i, "do": s["do"], "sent": spell(s["data"]), "expected": " ".join(map(show, s["want"])), "received": " ".join(map(show, got)),
                "from_us": round(us(began), 3), "to_us": round(us(m.now), 3)}
        bad = first_wrong(s["want"], got, show=show, at=at, us=us(m.now))
        if bad:
            step["mismatch"] = {"step": i, **bad}
        steps.append(step)
        if m.ff.valid:
            break
    return no_conflict(world, {"other_end": f"a model of a UART sender, 8N1 at {plan['baud']:,} baud, and a host that reads every {plan['every']} us", "steps": steps,
                               "ticks": m.now, "fault": fault(m, image), "edges": world.edges})


def line(s):
    """A step for a person to read."""
    return (f"{s['step']}. sent {s['sent']}{' without stop bits' if s['do'] != 'send' else ''}, the host got {s['received'] or 'nothing'}"
            + (f"; expected {s['expected'] or 'nothing'}" if "mismatch" in s else ""))
