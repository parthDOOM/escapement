"""A controller on an I2C bus with one target on it, the chip. Each step is one transaction, and the scenario says what
has to be acknowledged and read. What the chip's own host finds in the memory afterwards is a separate question."""
from __future__ import annotations

from .. import _ready  # noqa: F401
from ..problems import Problem
from ..reading import fields, hexbytes, sequence, spell, text, whole
from .common import edges, memory_after, memory_read

from esciss import Machine  # noqa: E402
from escmodels import Board, I2cController  # noqa: E402

KIND = "i2c-controller"
STEPS, BYTES = 32, 256
PERIOD_US = {"standard": 10.1, "fast": 2.6}


def sample(template):
    a = template.settings["address"].default
    steps = [{"do": "probe", "address": a - 1, "expect": {"acks": "N"}},
             {"do": "read", "address": a, "offset": 16, "count": 4, "expect": {"acks": "AAA", "data": "4A 41 4E 45"}},
             {"do": "write", "address": a, "offset": 16, "data": "01 02", "expect": {"acks": "AAAA"}},
             {"do": "read", "address": a, "offset": 16, "count": 4, "expect": {"acks": "AAA", "data": "01 02 4E 45"}},
             {"do": "write", "address": a, "offset": 30, "data": "01 02 03", "expect": {"acks": "AAAAA"}},
             {"do": "read", "address": a, "offset": 24, "count": 1, "expect": {"acks": "AAA", "data": "03"}}]
    return {"schema": 1, "peer": KIND, "mode": "fast", "steps": steps,
            "memory_after": [{"offset": 16, "data": "01 02 4E 45"}, {"offset": 30, "data": "01 02"}]}, b"\0" * 16 + b"JANE"


def parse(raw, project):
    """{"mode", "steps": [...], "memory_after": [{"offset", "data"}]}. Steps: probe, write, read, and read-next, which goes on
    where the last one ended. "acks" has an A or an N for each byte that the controller sends; it stops after an N."""
    fields(raw, "peer", ["schema", "peer", "mode", "steps"], ["memory_after"])
    whole(raw["schema"], "peer.schema", one_of=(1,))
    text(raw["peer"], "peer.peer", one_of=(KIND,))
    steps = []
    for i, s in enumerate(sequence(raw["steps"], "peer.steps", 1, STEPS), 1):
        at = f"peer.steps[{i}]"
        what = text(s.get("do") if isinstance(s, dict) else None, f"{at}.do", ("probe", "write", "read", "read-next"))
        more = {"probe": [], "write": ["offset", "data"], "read": ["offset", "count"], "read-next": ["count"]}[what]
        fields(s, at, ["do", "address", *more, "expect"])
        step = {"do": what, "address": whole(s["address"], f"{at}.address", 0, 127)}
        if "offset" in more:
            step["offset"] = whole(s["offset"], f"{at}.offset", 0, 255)
        if "count" in more:
            step["count"] = whole(s["count"], f"{at}.count", 1, BYTES)
        if "data" in more:
            step["data"] = hexbytes(s["data"], f"{at}.data", 1, BYTES)
        reads = "count" in step
        fields(s["expect"], f"{at}.expect", ["acks"], ["data"] if reads else [])
        sent = {"probe": 1, "write": 2 + len(step.get("data", b"")), "read": 3, "read-next": 1}[what]
        step["acks"] = _acks(s["expect"]["acks"], f"{at}.expect.acks", sent)
        step["want"] = hexbytes(s["expect"].get("data", ""), f"{at}.expect.data", 0, BYTES)
        whole(len(step["want"]), f"{at}.expect.data: bytes", one_of=(step["count"] if reads and "N" not in step["acks"] else 0,))
        steps.append(step)
    return {"mode": text(raw["mode"], "peer.mode", tuple(PERIOD_US)), "steps": steps, "memory_after": memory_after(raw)}


def _acks(v, where, sent):
    """One letter for each byte sent: all A, or A's and a last N."""
    text(v, where)
    if v.strip("AN") or not v or "N" in v[:-1] or len(v) > sent or v[-1] == "A" and len(v) != sent:
        raise Problem("project.acks", "one letter for each byte the controller sends, A or N, and nothing after an N",
                      field=where, actual=v, expected=f"{'A' * sent}, or an N where it stops")
    return v


def follow(raw, settings):
    """The scenario for a target at this address: every step that expects an answer goes there. One that expects none
    stays where it is, and so does all that is expected."""
    return {**raw, "steps": [{**s, "address": settings["address"]} if s["expect"]["acks"][:1] == "A" else s for s in raw["steps"]]}


class Controller(I2cController):
    """The steps one after the other, with the tick at which each acknowledgement and each byte was there."""

    def _run(self):
        self.seen = []
        while self.t < self.start_at:
            yield
        for s in self.script:
            r = {"acks": "", "data": [], "ack_at": [], "data_at": [], "from": self.t, "to": None}
            self.seen.append(r)
            yield from self._start()
            w, rd = s["address"] << 1, s["address"] << 1 | 1
            first = [rd] if s["do"] == "read-next" else [w, *([s["offset"]] if "offset" in s else []), *s.get("data", b"")]
            ok = yield from self._send(r, first)
            if ok and s["do"] == "read":
                yield from self._rstart()
                ok = yield from self._send(r, [rd])
            if ok and "count" in s:
                for i in range(s["count"]):
                    v = yield from self._byte_in(ack=i < s["count"] - 1)
                    r["data"].append(v)
                    r["data_at"].append(self.t)
            yield from self._stop()
            r["to"] = self.t
        self._scl_lo = self._sda_lo = False

    def _send(self, r, data):
        for b in data:
            ok = yield from self._byte_out(b)
            r["acks"] += "A" if ok else "N"
            r["ack_at"].append(self.t)
            if not ok:
                return False
        return True


def will(project, peer):
    return f"make {len(project.scenario['steps'])} transactions at {peer['hz'] // 1000} kHz and compare the answers; then read the memory back"


def on_board(project, peer, board):
    """The same transactions on a board, by a controller there."""
    plan, steps = project.scenario, []
    board.call(f"bus({peer['gpio'][0]}, {peer['gpio'][1]}, {peer['hz']})")
    for i, s in enumerate(plan["steps"], 1):
        sent = bytes([s["offset"]] if "offset" in s else []) + s.get("data", b"")
        acks, got = board.call(f"ask({s['address']}, '{sent.hex()}', {s.get('count', 0)})", 30).split()
        r = {"acks": acks, "data": bytes.fromhex(got.strip("-"))}
        step = _told(i, s, r)
        bad = {"what": "the clock", "expected": "released within 5 ms", "actual": "held low"} if "T" in acks else _difference(s, r)
        if bad:
            step["mismatch"] = {"step": i, **bad, **_elsewhere(project, s, bad)}
        steps.append(step)
        if "T" in acks:
            break
    out = {"other_end": f"{peer['what']}, at {peer['hz'] // 1000} kHz", "steps": steps}
    return out | (memory_read(plan, board.tape(0, 256)) if plan["memory_after"] else {})


def _told(i, s, r):
    """A step as its record has it."""
    step = {"step": i, "do": s["do"], "address": s["address"], **{k: s[k] for k in ("offset", "count") if k in s},
            **({"sent": spell(s["data"])} if "data" in s else {}), "expected_acks": s["acks"], "acks": r["acks"]}
    return step | ({"expected": spell(s["want"]), "received": spell(r["data"])} if "count" in s else {})


def _elsewhere(project, s, bad):
    here = project.settings["address"]
    if bad["what"] != "acknowledgement 1" or bad["actual"] != "N" or s["address"] == here:
        return {}
    return {"next": f"this step asks 0x{s['address']:02X} and the project's target is at 0x{here:02X}: change one of the "
                    "two (esc set ... --and-peer sends the steps that expect an answer to the target)"}


def run(image, project):
    from ..scenarios import fault
    hz, plan, scl, sda = project.clock_hz, project.scenario, project.pins["scl"], project.pins["sda"]
    us = lambda t: round(t * 1e6 / hz, 3)
    ctl = Controller(scl, sda, plan["steps"], mode=plan["mode"], start_at=hz // 100_000, tick_ns=1e9 / hz)
    board = Board(ctl)
    m = Machine(image, board=board)
    # each byte takes nine bits, and a target that stretches the clock less than three more
    size = lambda s: 4 + len(s.get("data", b"")) + s.get("count", 0)
    budget = sum(40 + 12 * size(s) * PERIOD_US[plan["mode"]] for s in plan["steps"])
    while not ctl.done and m.now * 1e6 / hz < budget and not m.ff.valid:
        m.run(hz // 50_000, stop_when_idle=False)
    steps, late = [], [str(e) for e in ctl.violations]
    for i, (s, r) in enumerate(zip(plan["steps"], ctl.seen), 1):
        step = _told(i, s, r) | {"from_us": us(r["from"]), "to_us": us(r["to"] if r["to"] is not None else m.now)}
        bad = _difference(s, r) or ({"what": "the STOP", "expected": "a free bus", "actual": "the bus stalled"} if r["to"] is None else None)
        if bad:
            at = r["ack_at" if bad["what"].startswith("ack") else "data_at"] if "index" in bad else []
            step["mismatch"] = {"step": i, **bad, "us": us(at[bad["index"]] if bad.get("index", 0) < len(at) else m.now), **_elsewhere(project, s, bad)}
        steps.append(step)
    out = {"other_end": f"a model of an I2C controller in {plan['mode'].capitalize()} mode, which also checks the bus's timing",
           "steps": steps, "ticks": m.now, "fault": fault(m, image),
           "edges": {n: edges([h >> p & 1 for h in board.history]) for n, p in (("scl", scl), ("sda", sda))}}
    out |= memory_read(plan, m.tape)
    if late:
        out["bus_errors"] = late[:5]
        out["mismatch"] = {"what": "the bus's timing", "expected": "within UM10204's limits", "actual": late[0]}
    return out


def _difference(s, r):
    """The first thing that differs, in the order in which it happens on the bus."""
    for j, want in enumerate(s["acks"]):
        got = r["acks"][j:j + 1]
        if got != want:
            return {"what": f"acknowledgement {j + 1}", "index": j, "expected": want, "actual": got or "the bus stalled"}
    if len(r["acks"]) > len(s["acks"]):
        return {"what": f"acknowledgement {len(s['acks']) + 1}", "index": len(s["acks"]), "expected": "no more bytes", "actual": r["acks"][len(s["acks"])]}
    for j, want in enumerate(s["want"]):
        got = r["data"][j] if j < len(r["data"]) else None
        if got != want:
            return {"what": f"byte {j + 1}", "index": j, "expected": f"{want:02X}", "actual": "the bus stalled" if got is None else f"{got:02X}"}
    return None


def line(s):
    """A step for a person to read."""
    what = {"probe": "probe", "write": f"write {s.get('sent', '')} at {s.get('offset')}", "read": f"read {s.get('count')} at {s.get('offset')}",
            "read-next": f"read {s.get('count')} more"}[s["do"]]
    out = f"{s['step']}. 0x{s['address']:02X} {what}: {' '.join(s['acks']) or 'nothing'}"
    if s.get("received"):
        out += f", {s['received']}"
    if "mismatch" in s:
        out += f"; expected {' '.join(s['expected_acks'])}" + (f", {s['expected']}" if s.get("expected") else "")
    return out
