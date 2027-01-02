"""Eight wires whose levels change at given times, and the chip's record of them, which its host reads after stopping it."""
from __future__ import annotations

from .. import _ready  # noqa: F401
from ..reading import fields, hexbytes, sequence, text, whole
from .common import World, no_conflict, pass_time

from esciss import Machine  # noqa: E402

KIND = "signals"
STEPS, LAG = 64, 6                       # a record is a few ticks after its change, always the same number


def sample(template):
    return {"schema": 1, "peer": KIND, "levels_at_first": "0F", "steps": [
        {"do": "set", "after_us": 10, "levels": "0E", "expect": "0E"}, {"do": "set", "after_us": 2, "levels": "0C", "expect": "0C"},
        {"do": "set", "after_us": 5, "levels": "8C", "expect": ""}, {"do": "set", "after_us": 700_000, "levels": "8F", "expect": "8F"}]}, None


def parse(raw, project):
    """{"levels_at_first", "steps": [{"do", "after_us", "levels", "expect"}]}. Levels are two hexadecimal digits, pin 0 lowest.
    "expect" is the record that the change leaves, or "" if it leaves none: no watched pin changed, or the memory was full."""
    fields(raw, "peer", ["schema", "peer", "levels_at_first", "steps"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    steps = []
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        fields(s, at, ["do", "after_us", "levels", "expect"])
        text(s["do"], f"{at}.do", ("set",))
        steps.append({"after": whole(s["after_us"], f"{at}.after_us", 1, 5_000_000), "levels": hexbytes(s["levels"], f"{at}.levels", 1, 1)[0],
                      "want": hexbytes(s["expect"], f"{at}.expect", 0, 1)})
    return {"first": hexbytes(raw["levels_at_first"], "peer.levels_at_first", 1, 1)[0], "steps": steps}


def records(words):
    """[(tick, levels)] of a capture: the time in a word has 24 bits, and a word of its own marks each time it starts again."""
    out, epoch = [], 0
    for i, w in enumerate(words):
        epoch += bool(i and not w & 0xFFFFFF)
        out.append((epoch << 24 | w & 0xFFFFFF, w >> 24))
    return out


def run(image, project, leaps=True):
    from ..scenarios import fault
    hz, plan, room = project.clock_hz, project.scenario, project.settings["records"]
    us, t, at, now = lambda x: round(x * 1e6 / hz, 3), round(20 * hz / 1e6), [], plan["first"]
    drives, used = {p: [(0, now >> p & 1)] for p in range(8)}, 0
    for s in plan["steps"]:
        t += round(s["after"] * hz / 1e6)
        for p in range(8):
            if (now ^ s["levels"]) >> p & 1:
                drives[p].append((t, s["levels"] >> p & 1))
                used |= 1 << p
        now = s["levels"]
        at.append(t)
    world = World(drives, {f"pin {p}": p for p in range(8) if used >> p & 1})
    m = Machine(image, board=world)
    pass_time(m, world, t + round(5 * hz / 1e6), leaps=leaps)
    m.stop()
    m.run(8, stop_when_idle=False)
    full = m.cap.full
    seen = records(m.tape[:room if full else m.cap.ptr])
    changes = [(x, v) for (_, before), (x, v) in zip(seen, seen[1:]) if v != before]
    steps, lags = [], set()
    for i, (s, when) in enumerate(zip(plan["steps"], at), 1):
        hit = next(((x, v) for x, v in changes if 0 <= x - when <= LAG), None)
        got = "" if hit is None else f"{hit[1]:02X}"
        step = {"step": i, "do": "set", "levels": f"{s['levels']:02X}", "after_us": s["after"], "expected": s["want"].hex().upper(), "received": got,
                "from_us": us(at[i - 2] if i > 1 else 0), "to_us": us(when + hz // 500_000)}
        if hit:
            lags.add(hit[0] - when)
            step["recorded_at_us"] = us(hit[0])
        if got != step["expected"]:
            step["mismatch"] = {"step": i, "what": "the record", "expected": step["expected"] or "none", "actual": got or "none", "us": us(when)}
        steps.append(step)
    out = {"other_end": "eight wires whose levels change at the times given", "steps": steps, "ticks": m.now, "fault": fault(m, image), "edges": world.edges,
           "capture": {"records": len(seen), "room": room, "full": full, "trace": [[us(x), f"{v:02X}"] for x, v in seen]}}
    if len(lags) > 1:
        out["mismatch"] = {"what": "the times", "expected": "every record the same number of ticks after its change", "actual": ", ".join(map(str, sorted(lags)))}
    stray = [x for x, _ in changes if x & 0xFFFFFF and not any(0 <= x - when <= LAG for when in at)]      # (a wrap's record is no change)
    if stray:
        out.setdefault("mismatch", {"what": "the records", "expected": "one for each change", "actual": f"another at {us(stray[0]):,.2f} us"})
    return no_conflict(world, out)


def line(s):
    """A step for a person to read."""
    return (f"{s['step']}. {s['after_us']:,} us later {s['levels']}: " + (f"recorded {s['received']} at {s['recorded_at_us']:,.2f} us" if s["received"] else "no record")
            + (f"; expected {s['expected'] or 'none'}" if "mismatch" in s else ""))
