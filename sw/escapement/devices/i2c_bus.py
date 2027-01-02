"""An I2C bus between other devices, clock pulse by clock pulse. The chip only listens, and reports what is too short."""
from __future__ import annotations

from .. import _ready  # noqa: F401
from ..problems import Problem
from ..reading import fields, sequence, text, whole
from .common import World, no_conflict, pass_time

from esciss import Machine  # noqa: E402

KIND = "i2c-bus"
STEPS, RULES = 64, ("high", "low", "setup", "period")


def sample(template):
    ok = {"do": "clock", "low_ns": 6500, "setup_ns": 1000, "high_ns": 4200}
    return {"schema": 1, "peer": KIND, "steps": [{**ok, "expect": ""}, {**ok, "high_ns": 4000, "expect": ""}, {**ok, "high_ns": 3980, "expect": "high"},
                                                 {**ok, "expect": ""}, {**ok, "setup_ns": 220, "expect": "setup"}, {**ok, "expect": ""}]}, None


def parse(raw, project):
    """{"steps": [{"do", "low_ns", "setup_ns", "high_ns", "expect"}]}. Each step is one bit: SCL is low for low_ns, with SDA
    changing setup_ns before it rises, and then high for high_ns. "expect" names the limits that this breaks: high, low, setup
    and period, or "" for none."""
    fields(raw, "peer", ["schema", "peer", "steps"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    steps = []
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        fields(s, at, ["do", "low_ns", "setup_ns", "high_ns", "expect"])
        text(s["do"], f"{at}.do", ("clock",))
        want = text(s["expect"], f"{at}.expect").split()
        if [w for w in RULES if w in want] != sorted(want, key=lambda w: RULES.index(w) if w in RULES else 9) or len(set(want)) != len(want):
            raise Problem("project.type", "the limits that are broken", field=f"{at}.expect", expected="some of " + ", ".join(RULES) + ', or "" for none', actual=s["expect"])
        low = whole(s["low_ns"], f"{at}.low_ns", 200, 500_000)
        steps.append({"low": low, "setup": whole(s["setup_ns"], f"{at}.setup_ns", 20, low - 100), "high": whole(s["high_ns"], f"{at}.high_ns", 100, 500_000),
                      "want": [w for w in RULES if w in want]})
    return {"steps": steps}


def run(image, project, leaps=True):
    from ..scenarios import fault
    hz, scl, sda, plan = project.clock_hz, project.pins["scl"], project.pins["sda"], project.scenario
    us, ticks, tick_ns = lambda t: round(t * 1e6 / hz, 3), lambda ns: round(ns * hz / 1e9), 1e9 / hz
    world = World({scl: [(0, 1)], sda: [(0, 1)]}, {"scl": scl, "sda": sda})
    m, steps, data, owned = Machine(image, board=world), [], 1, False
    pass_time(m, world, ticks(20_000), leaps=leaps)
    fall, spans = m.now + 8, []
    for s in plan["steps"]:
        rise, data = fall + ticks(s["low"]), 1 - data
        world.add(scl, [(fall, 0), (rise, 1)])
        world.add(sda, [(rise - ticks(s["setup"]), data)])
        spans.append((fall, rise + ticks(s["high"])))
        fall = spans[-1][1]
    world.add(scl, [(fall, 0), (fall + ticks(6000), 1)])     # the last pulse ends as the others do
    words, until = [], fall + ticks(6000) + 200
    while m.now < until and not m.ff.valid:
        pass_time(m, world, m.now + 8, leaps=leaps)
        owned |= bool(m.outputs()[1])
        word = m.host_tx_pop(0)
        if word is not None:
            words.append(word)
    reports = [(w[1], w[0] >> 16 & 3, w[0] & 0xFFFF, [w[2] >> 8 * k & 0xFF for k in range(4)]) for w in zip(*[iter(words)] * 3)]
    for i, (s, (began, end)) in enumerate(zip(plan["steps"], spans), 1):
        mine = [r for r in reports if began + 4 < r[0] <= end + 4]           # the chip sees a pin two ticks late
        names = [n for k, n in enumerate(RULES) if any(r[3][k] for r in mine)]
        measured = {RULES[k]: round(v * tick_ns) for _, k, v, _ in mine}
        step = {"step": i, "do": "clock", "low_ns": s["low"], "setup_ns": s["setup"], "high_ns": s["high"], "expected": " ".join(s["want"]), "received": " ".join(names),
                **({"measured_ns": measured} if measured else {}), "from_us": us(began), "to_us": us(end)}
        if names != s["want"]:
            step["mismatch"] = {"step": i, "what": "the report", "expected": step["expected"] or "nothing", "actual": step["received"] or "nothing", "us": us(end)}
        steps.append(step)
    out = {"other_end": "an I2C bus between other devices, one clock pulse a step", "steps": steps, "ticks": m.now, "fault": fault(m, image), "edges": world.edges}
    if owned:
        out["mismatch"] = {"what": "the chip's pins", "expected": "never driven", "actual": "driven"}
    return no_conflict(world, out)


def line(s):
    """A step for a person to read."""
    found = ", ".join(k + (f" {s['measured_ns'][k]:,} ns" if k in s["measured_ns"] else "") for k in s["received"].split())
    return (f"{s['step']}. low {s['low_ns']:,} ns, setup {s['setup_ns']:,}, high {s['high_ns']:,}: " + (f"reported {found}" if found else "nothing reported")
            + (f"; expected {s['expected'] or 'nothing'}" if "mismatch" in s else ""))
