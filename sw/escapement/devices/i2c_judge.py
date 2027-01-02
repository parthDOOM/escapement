"""The other side of an I2C contract, and its judge (sw/esccontract/oracle.py). The device drives its bits as late and lets go as late
as the contract allows, and every rule is measured on the wires in each step. The judge knows nothing of the program."""
from __future__ import annotations

from .. import _ready  # noqa: F401
from ..problems import Problem
from ..reading import fields, hexbytes, sequence, text, whole

from esccontract import oracle  # noqa: E402

KIND = "i2c-contract-peer"
STEPS = 16


def sample(template):
    return {"schema": 1, "peer": KIND, "steps": [
        {"do": "read", "address": 0x42, "register": 5, "answers": "AAA", "gives": "5A", "hold_us": 0, "expect": {"acks": "AAA", "data": "5A"}},
        {"do": "write", "address": 0x42, "register": 2, "value": "C3", "answers": "AAA", "hold_us": 0, "expect": {"acks": "AAA"}},
        {"do": "read", "address": 0x42, "register": 5, "answers": "AAA", "gives": "A7", "hold_us": 5, "expect": {"acks": "AAA", "data": "A7"}},
        {"do": "read", "address": 0x43, "register": 5, "answers": "NNN", "gives": "FF", "hold_us": 0, "expect": {"acks": "NNN", "data": "FF"}},
        {"do": "read-stuck", "address": 0x42, "register": 5, "expect": "gives up"}]}, None


def parse(raw, project):
    """{"steps": [{"do", "address", "register", "value" or "gives", "answers", "hold_us", "expect"}]}. "answers" are the device's
    acknowledgements, "gives" the byte it sends, and "hold_us" how long it holds every clock low. In read-stuck it never lets go."""
    fields(raw, "peer", ["schema", "peer", "steps"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    steps, longest = [], float(project.definition.rules["peer.hold"].seconds) * 1e6
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        what = text(s.get("do") if isinstance(s, dict) else None, f"{at}.do", ("read", "write", "read-stuck"))
        fields(s, at, ["do", "address", "register", *{"read": ["answers", "gives", "hold_us"], "write": ["value", "answers", "hold_us"], "read-stuck": []}[what], "expect"])
        step = {"do": what, "address": whole(s["address"], f"{at}.address", 0, 127), "register": whole(s["register"], f"{at}.register", 0, 255), "hold": None}
        if what == "read-stuck":
            text(s["expect"], f"{at}.expect", one_of=("gives up",))
            steps.append(step | {"answers": "AAA", "gives": 0})
            continue
        fields(s["expect"], f"{at}.expect", ["acks", *(["data"] if what == "read" else [])])
        for k, v in (("answers", s["answers"]), ("expect.acks", s["expect"]["acks"])):
            if len(text(v, f"{at}.{k}")) != 3 or v.strip("AN"):
                raise Problem("project.acks", "one letter for each byte that the program sends, A or N", field=f"{at}.{k}", actual=v, expected="three letters, as AAA")
        step |= {"answers": s["answers"], "acks": s["expect"]["acks"], "hold": whole(s["hold_us"], f"{at}.hold_us", 0, int(longest))}
        if what == "read":
            step |= {"gives": hexbytes(s["gives"], f"{at}.gives", 1, 1)[0], "want": hexbytes(s["expect"]["data"], f"{at}.expect.data", 1, 1)}
        else:
            step |= {"value": hexbytes(s["value"], f"{at}.value", 1, 1)[0], "gives": 0}
        steps.append(step)
    return {"steps": steps}


def _broken(contract, found, ns):
    """A rule that the wires break, in words."""
    v, rule = found[0], found[0]["rule"]
    have = contract.rules.get(rule)
    bound = f"{have.kind} {have.text}" if have is not None else "kept"
    seen = v["tick"] - v["stop"] if "stop" in v else v.get("observed")
    return {"what": f"the rule {rule}", "expected": bound, "actual": f"{seen} ticks, {round(seen * ns):,} ns" if isinstance(seen, int) else "broken" if seen is None else str(seen)}


def run(image, project, leaps=True):
    hz, contract, steps, offset, trace, broken = project.clock_hz, project.definition, [], 0, [], None
    us, ns, scl, sda = lambda t: round(t * 1e6 / hz, 3), 1e9 / hz, 1 << contract.pins["SCL"], 1 << contract.pins["SDA"]
    for i, s in enumerate(project.scenario["steps"], 1):
        tx = oracle.Transaction(s["address"] << 24 | s["register"] << 16 | s.get("value", 0) << 8 | (1 if s["do"] == "write" else 2),
                                sum((a == "N") << n for n, a in enumerate(s["answers"])), s["gives"])
        choices = oracle.peer_choices(contract, [tx], hold=None if s["hold"] is None else int(s["hold"] * hz / 1e6))
        seen = oracle.observe(image, contract, [tx], [200], choices)
        found = oracle.judge(contract, [tx], seen)
        trace += [[offset + t, level] for t, _, _, level in seen["line_transitions"]]
        step = {"step": i, "do": s["do"], "address": s["address"], "register": s["register"], **({"value": f"{s['value']:02X}"} if "value" in s else {}), "hold_us": s["hold"]}
        word, bad = seen["replies"][0][1] if seen["replies"] else None, None
        if s["do"] == "read-stuck":
            step |= {"expected": "gives up", "received": "gives up" if seen["irq"] else "goes on"}
            bad = None if seen["irq"] else {"what": "the program", "expected": "gives up", "actual": "goes on"}
        else:
            acks = "" if word is None else "".join("N" if word >> 8 + n & 1 else "A" for n in (2, 1, 0))
            step |= {"expected_acks": s["acks"], "acks": acks, **({"expected": s["want"].hex().upper(), "received": "" if word is None else f"{word & 0xFF:02X}"} if "want" in s else {})}
            j = next((j for j in range(3) if acks[j:j + 1] != s["acks"][j]), None)
            bad = ({"what": f"acknowledgement {j + 1}", "expected": s["acks"][j], "actual": acks[j:j + 1] or "no reply"} if j is not None
                   else {"what": "the byte read", "expected": step["expected"], "actual": step["received"]} if "want" in s and step["received"] != step["expected"] else None)
        bad = _broken(contract, found, ns) if found else bad
        step |= {"from_us": us(offset), "to_us": us(offset + seen["end_tick"]), "rules": "broken" if found else "kept"}
        if bad:
            step["mismatch"] = {"step": i, **bad, "us": us(offset + (found[0]["tick"] if found else seen["end_tick"]))}
        steps.append(step)
        offset += seen["end_tick"]
        if seen["fault"]:
            broken = "the chip stopped with a fault"
            break
    line = {n: [[t, int(bool(v & m))] for (t, v), (_, p) in zip(trace, [(0, None)] + trace) if p is None or (v ^ p) & m] for n, m in (("scl", scl), ("sda", sda))}
    return {"other_end": "the device of the contract, as slow as it may be, and a judge of every rule", "steps": steps, "ticks": offset, "fault": broken, "edges": line}


def line(s):
    """A step for a person to read."""
    what = f"write {s['value']} to register {s['register']}" if s["do"] == "write" else f"read register {s['register']}"
    what += ", the clock never let go" if s["hold_us"] is None else f", each clock held {s['hold_us']} us" if s["hold_us"] else ""
    got = s["received"] if "acks" not in s else " ".join(s["acks"]) + (f", {s['received']}" if "received" in s else "")
    return f"{s['step']}. 0x{s['address']:02X} {what}: {got}; rules {s['rules']}" + (
        f"; expected {' '.join(s.get('expected_acks', ''))} {s.get('expected', '')}".rstrip() if "mismatch" in s and s["rules"] == "kept" else "")
