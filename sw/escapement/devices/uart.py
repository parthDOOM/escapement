"""A receiver on a UART line. The chip's host gives the program bytes, and the receiver says what arrived."""
from __future__ import annotations

import math

from .. import _ready  # noqa: F401
from ..reading import fields, hexbytes, sequence, spell, text, whole
from .common import World, pass_time

from esciss import Machine  # noqa: E402
from escmodels import UartRx  # noqa: E402

KIND = "uart-receiver"
STEPS, BYTES = 16, 256                   # the most of a scenario, so that a run ends in seconds
HOST_TICKS = 1400                        # one word over the host's SPI port at 1 MHz and a clock of 25 MHz


def sample(template):
    """Two messages. For MIDI middle C on and off; for a UART the second has the bytes that a wrong bit order or a lost bit shows."""
    pair = ("90 3C 64", "80 3C 00") if template.id == "midi-send" else ("48 69 21", "00 FF 80 A5")
    return {"schema": 1, "peer": KIND, "baud": template.settings["baud"].default, "steps": [{"send": x, "expect": x} for x in pair]}, None


def follow(raw, settings):
    """The receiver at the sender's rate."""
    return {**raw, "baud": settings["baud"]}


def parse(raw, project):
    """{"baud", "steps": [{"send": bytes, "expect": bytes}]}. The receiver's rate is its own, not the project's."""
    fields(raw, "peer", ["schema", "peer", "baud", "steps"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    steps = []
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        fields(s, at, ["send", "expect"])
        steps.append({"send": hexbytes(s["send"], f"{at}.send", 1, BYTES), "expect": hexbytes(s["expect"], f"{at}.expect", 0, BYTES)})
    total = sum(len(s["send"]) for s in steps)
    whole(total, "peer.steps: bytes to send in all", 1, BYTES)
    return {"baud": whole(raw["baud"], "peer.baud", 300, 1_000_000), "steps": steps}


class Receiver(UartRx):
    """Also notes the tick at which it had each byte."""

    def __init__(self, pin, ticks_per_bit):
        super().__init__(pin, ticks_per_bit)
        self.at = []

    def step(self, t, bus):
        out = super().step(t, bus)
        self.at += [t] * (len(self.bytes) - len(self.at))
        return out

    def next(self, t):
        """The middle of the next bit, which is when it looks at the line."""
        if self._start is None:
            return None
        k = int((t - self._start) / self.tpb - 0.5)
        return next(c for j in (k - 1, k, k + 1, k + 2) if (c := math.ceil(self._start + (j + 0.5) * self.tpb)) >= t)


def run(image, project, leaps=True):
    """Step after step: the bytes go to the program as fast as it takes them, and the line has to fall silent before the
    next step begins. A step ends when nothing has come for three characters, or when its time is up."""
    from ..scenarios import fault
    hz, pin, plan = project.clock_hz, project.pins["tx"], project.scenario
    us = lambda t: t * 1e6 / hz
    char, gap = 10 * hz / project.settings["baud"], max(1, HOST_TICKS * hz // 25_000_000)
    rx = Receiver(pin, hz / plan["baud"])
    world = World(watch={"tx": pin}, devices=[rx])
    m = Machine(image, board=world)
    pass_time(m, world, int(2 * char), leaps=leaps)
    steps, lasting, free = [], lambda s: int((len(s["send"]) + 6) * (char + gap)), 0
    for i, s in enumerate(plan["steps"], 1):
        began, seen, wrong, queue = m.now, len(rx.bytes), len(rx.errors()), list(s["send"])
        quiet = m.now
        while m.now - began < lasting(s) and not m.ff.valid and m.now - quiet <= 3 * char:
            if queue and m.now >= free and len(m.ctx[0].rx) < 2:
                m.host_rx_push(0, queue.pop(0))
                free = m.now + gap
            pass_time(m, world, m.now + max(8, int(char / 16)), leaps=leaps)
            if queue or m.ctx[0].rx or m.ctx[0].fifo or world.moved > m.now - char / 16 or not world.bus >> pin & 1:
                quiet = m.now
        got = bytes(rx.bytes[seen:])
        step = {"step": i, "do": "send", "sent": spell(s["send"]), "expected": spell(s["expect"]), "received": spell(got),
                "from_us": round(us(began), 3), "to_us": round(us(m.now), 3)}
        line = [str(e) for e in rx.errors()[wrong:]]
        if line:
            step["line_errors"] = line[:5]
        bad = _first_wrong(i, s["expect"], got, [us(t) for t in rx.at[seen:]], line, us(m.now))
        if bad:
            step["mismatch"] = bad
        steps.append(step)
        if m.ff.valid:
            break
    return {"other_end": f"a model of a UART receiver, 8N1 at {plan['baud']:,} baud", "steps": steps, "ticks": m.now,
            "fault": fault(m, image), "edges": world.edges}


def will(project, peer):
    return f"send {sum(len(s['send']) for s in project.scenario['steps'])} bytes and compare what the board's receiver gets"


def on_board(project, peer, board):
    """The same steps on a board, whose receiver listens until the line is quiet again after each."""
    board.call(f"listen({peer['uart']}, {peer['gpio'][0]}, {peer['tx']}, {project.scenario['baud']})")

    def send(data, quiet_ms, limit_ms):
        taken, _, got = board.call(f"send(0, '{data.hex()}', {quiet_ms}, {limit_ms})", limit_ms / 1000 + 5).split()
        return int(taken), bytes.fromhex(got.strip("-"))
    char, steps = 10_000 / project.settings["baud"], []                                # milliseconds
    for i, s in enumerate(project.scenario["steps"], 1):
        taken, got = send(s["send"], int(3 * char) + 20, int((len(s["send"]) + 6) * (char + 3)) + 500)
        step = {"step": i, "do": "send", "sent": spell(s["send"][:taken]), "expected": spell(s["expect"]), "received": spell(got)}
        bad = _first_wrong(i, s["expect"], got)
        if taken < len(s["send"]):
            bad = {"step": i, "what": f"byte {taken + 1} to send", "expected": "taken by the program", "actual": "not taken"}
        if bad:
            step["mismatch"] = bad
        steps.append(step)
        if taken < len(s["send"]):
            break
    return {"other_end": f"{peer['what']}, 8N1 at {project.scenario['baud']:,} baud", "steps": steps}


def _first_wrong(step, want, got, at=None, line=(), end=None):
    bad = _difference(step, want, got, line)
    if bad and "index" in bad and at is not None:
        bad["us"] = round(at[bad["index"]] if bad["index"] < len(at) else end, 3)
    return bad


def _difference(step, want, got, line):
    for j, (a, b) in enumerate(zip(want, got)):
        if a != b:
            return {"step": step, "what": f"byte {j + 1}", "index": j, "expected": f"{a:02X}", "actual": f"{b:02X}"}
    if len(got) < len(want):
        return {"step": step, "what": f"byte {len(got) + 1}", "index": len(got), "expected": f"{want[len(got)]:02X}", "actual": "nothing more"}
    if len(got) > len(want):
        return {"step": step, "what": f"byte {len(want) + 1}", "index": len(want), "expected": "nothing more", "actual": f"{got[len(want)]:02X}"}
    if line:
        return {"step": step, "what": "the line", "expected": "whole characters at the receiver's rate", "actual": line[0]}
    return None


def line(s):
    """A step for a person to read."""
    out = f"{s['step']}. sent {s['sent']}, received {s['received'] or 'nothing'}"
    if "mismatch" in s:
        return out + f"; expected {s['expected'] or 'nothing'}"
    return out
