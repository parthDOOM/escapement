"""A device with registers on an I2C bus, which the chip asks. The chip's host gives the program a command for each step."""
from __future__ import annotations

from .. import _ready  # noqa: F401
from ..problems import Problem
from ..reading import fields, hexbytes, sequence, text, whole
from .common import World, no_conflict, pass_time

from esciss import Machine  # noqa: E402
from escmodels import I2cTarget  # noqa: E402

KIND = "i2c-registers"
STEPS, GIVES_UP = 32, 0xEE


def sample(template):
    return {"schema": 1, "peer": KIND, "mode": "fast", "address": 0x42, "registers": "10 11 12 13 14 5A", "stretch_us": 0, "steps": [
        {"do": "read", "address": 0x42, "register": 5, "expect": {"acks": "AAA", "data": "5A"}},
        {"do": "write", "address": 0x42, "register": 2, "value": "C3", "expect": {"acks": "AAA"}},
        {"do": "read", "address": 0x42, "register": 2, "expect": {"acks": "AAA", "data": "C3"}},
        {"do": "read", "address": 0x43, "register": 5, "expect": {"acks": "NNN", "data": "FF"}},
        {"do": "read", "address": 0x42, "register": 0, "expect": {"acks": "AAA", "data": "10"}}],
        "registers_after": [{"register": 2, "data": "C3"}]}, None


def parse(raw, project):
    """{"mode", "address", "registers", "stretch_us", "steps", "registers_after"}. The registers are numbered from 0. Steps:
    read, write, and hold-clock, in which something holds SCL low during a read: the program has to give up. This program
    sends every byte whether it is acknowledged or not, so "acks" has a letter for each."""
    fields(raw, "peer", ["schema", "peer", "mode", "address", "registers", "stretch_us", "steps"], ["registers_after"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    steps = []
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        what = text(s.get("do") if isinstance(s, dict) else None, f"{at}.do", ("read", "write", "hold-clock"))
        fields(s, at, ["do", "address", "register", *(["value"] if what == "write" else []), "expect"])
        step = {"do": what, "address": whole(s["address"], f"{at}.address", 0, 127), "register": whole(s["register"], f"{at}.register", 0, 255)}
        if what == "write":
            step["value"] = hexbytes(s["value"], f"{at}.value", 1, 1)[0]
        if what == "hold-clock":
            step["want"] = text(s["expect"], f"{at}.expect", one_of=("gives up",))
            if i != len(raw["steps"]):
                raise Problem("project.order", "the program stops after this, so it has to be the last step", field=f"{at}.do")
        else:
            fields(s["expect"], f"{at}.expect", ["acks", *(["data"] if what == "read" else [])])
            step["acks"] = _acks(s["expect"]["acks"], f"{at}.expect.acks")
            step["want"] = hexbytes(s["expect"]["data"], f"{at}.expect.data", 1, 1) if what == "read" else b""
        steps.append(step)
    after = []
    for i, x in enumerate(sequence(raw.get("registers_after", []), "peer.registers_after", 0, STEPS), 1):
        fields(x, f"peer.registers_after[{i}]", ["register", "data"])
        after.append({"offset": whole(x["register"], f"peer.registers_after[{i}].register", 0, 255), "want": hexbytes(x["data"], f"peer.registers_after[{i}].data", 1, 16)})
    return {"mode": text(raw["mode"], "peer.mode", ("fast", "standard")), "address": whole(raw["address"], "peer.address", 0x08, 0x77),
            "registers": hexbytes(raw["registers"], "peer.registers", 1, 256), "stretch": whole(raw["stretch_us"], "peer.stretch_us", 0, 90),
            "steps": steps, "after": after}


def _acks(v, where):
    if len(text(v, where)) != 3 or v.strip("AN"):
        raise Problem("project.acks", "one letter for each byte that the program sends, A or N", field=where, actual=v, expected="three letters, as AAA")
    return v


class Bus(I2cTarget):
    """The target, and something that can hold the clock low."""
    held = False

    def step(self, t, bus):
        low, high = super().step(t, bus)
        return low | (1 << self.scl if self.held else 0), high


def run(image, project, leaps=True):
    from ..scenarios import fault
    hz, pins, plan = project.clock_hz, project.pins, project.scenario
    us, ticks = lambda t: round(t * 1e6 / hz, 3), lambda u: round(u * hz / 1e6)
    dev = Bus(pins["scl"], pins["sda"], plan["address"], dict(enumerate(plan["registers"])), mode=plan["mode"], tick_ns=1e9 / hz, stretch_ticks=ticks(plan["stretch"]))
    world = World(watch={n: pins[n] for n in ("scl", "sda")}, devices=[dev])
    m, steps = Machine(image, board=world), []
    pass_time(m, world, ticks(10))
    for i, s in enumerate(plan["steps"], 1):
        began, dev.held = m.now, s["do"] == "hold-clock"
        m.host_rx_push(0, s["address"] << 24 | s["register"] << 16 | s.get("value", 0) << 8 | (1 if s["do"] == "write" else 2))
        pass_time(m, world, m.now + ticks(40 * (12 + plan["stretch"]) + 300), lambda: m.ctx[0].tx or m.ctx[0].state != 1, leaps)
        word, gave_up = m.host_tx_pop(0), m.ctx[0].state != 1 and m.ctx[0].irq_code == GIVES_UP
        pass_time(m, world, m.now + ticks(3))
        step = {"step": i, "do": s["do"], "address": s["address"], "register": s["register"], **({"value": f"{s['value']:02X}"} if "value" in s else {})}
        if s["do"] == "hold-clock":
            step |= {"expected": s["want"], "received": "gives up" if gave_up else "goes on"}
            bad = None if gave_up else {"what": "the program", "expected": "gives up after 100 us", "actual": "goes on"}
        elif word is None:
            step |= {"expected_acks": s["acks"], "acks": "", "expected": s["want"].hex().upper(), "received": ""}
            bad = {"what": "the reply", "expected": "a word for the host", "actual": "the program gave up: the clock stayed low" if gave_up else "nothing"}
        else:
            acks, data = "".join("N" if word >> 8 + n & 1 else "A" for n in (2, 1, 0)), word & 0xFF
            step |= {"expected_acks": s["acks"], "acks": acks, **({"expected": s["want"].hex().upper(), "received": f"{data:02X}"} if s["want"] else {})}
            j = next((j for j in range(3) if acks[j] != s["acks"][j]), None)
            bad = ({"what": f"acknowledgement {j + 1}", "expected": s["acks"][j], "actual": acks[j]} if j is not None
                   else {"what": "the byte read", "expected": f"{s['want'][0]:02X}", "actual": f"{data:02X}"} if s["want"] and data != s["want"][0] else None)
        step |= {"from_us": us(began), "to_us": us(m.now)}
        if bad:
            step["mismatch"] = {"step": i, **bad, "us": us(m.now)}
        steps.append(step)
        if word is None:
            break
    found = [{"offset": x["offset"], "expected": x["want"].hex(" ").upper(), "read": " ".join(f"{dev.regs.get(x['offset'] + j, 0):02X}" for j in range(len(x["want"])))}
             for x in plan["after"]]
    wrong = next((x for x in found if x["read"] != x["expected"]), None)
    out = {"other_end": f"a model of an I2C device at 0x{plan['address']:02X}, which holds the controller to {plan['mode'].capitalize()} mode's timing", "steps": steps,
           "ticks": m.now, "fault": fault(m, image), "edges": world.edges, **({"registers": found} if found else {})}
    if wrong:
        out["mismatch"] = {"what": f"the device's register {wrong['offset']}", "expected": wrong["expected"], "actual": wrong["read"]}
    if dev.violations:
        out["bus_errors"] = dev.violations[:5]
        out["mismatch"] = {"what": "the bus's timing", "expected": "within UM10204's limits", "actual": dev.violations[0]}
    return no_conflict(world, out)


def line(s):
    """A step for a person to read."""
    what = f"write {s['value']} to register {s['register']}" if s["do"] == "write" else f"read register {s['register']}" + (", SCL held low" if s["do"] == "hold-clock" else "")
    out = f"{s['step']}. 0x{s['address']:02X} {what}: {' '.join(s['acks']) if 'acks' in s else ''}"
    out += (", " if s.get("acks") else "") + s["received"] if s.get("received") else ""
    return out + (f"; expected {' '.join(s.get('expected_acks', ''))} {s.get('expected', '')}".rstrip() if "mismatch" in s else "")
