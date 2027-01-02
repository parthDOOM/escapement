"""A project on a board: look, load, run the same steps, and watch. What can be refused is refused before the board is touched.
An image goes to a board only if its timing is CHECKED and the independent checker admits it, and only if the board's record
names the design it was made for. Nothing that failed half way is tried again by itself."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from types import SimpleNamespace

from . import _ready  # noqa: F401
from ._home import HERE
from .board import fits
from .link import Prompt, ports
from .problems import Problem
from .scenarios import Run, Simulator, fault

import escproof  # noqa: E402
from eschost import protocol as P  # noqa: E402

NAMES = {getattr(P, n): n for n in ("STATUS", "WRITE_IMEM", "READ_IMEM", "WRITE_CFG", "WRITE_TAPE", "READ_TAPE", "START", "STOP", "READ_DBG",
                                    "MBX_PUSH", "IMEM_PAGE", "CLEAR_ERR")}
AFTER = {"STOP": "the chip is stopped", "WRITE_IMEM": "the chip is stopped, and its program is written but not yet compared",
         "WRITE_TAPE": "the chip is stopped, and its tape is written but not yet compared",
         "WRITE_CFG": "the chip is stopped, with the program and the tape read back right and the settings written", "START": "the chip was started"}
AGAIN = "esc deploy again: it resets the chip and loads everything anew"
GIVEN = ("the board holds the design that its record names: the chip's port does not say", "the chip's clock is what the Pico's divider makes of its crystal: it is not measured",
         "the settings are as they were sent: the chip does not give them back")
LOOK = "import machine\n_g = machine.mem32[0xD0000004]\nprint((_g >> {run}) & 1, (_g >> {rst}) & 1)\ntry:\n print(_esc.hz, _esc.note)\nexcept NameError:\n print(0, None)\n"


def bridge():
    """The Pico's half, and its hash, by which a later visit knows that it speaks to the same."""
    text = (HERE / "bridge.py").read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()[:16]


class Session:
    """One visit to a board through its Pico's prompt."""

    def __init__(self, port, prof):
        self.prompt, self.prof, self.frames = Prompt(port), prof, Counter()
        self.simulated = bool(getattr(port, "simulated", False))
        self.confirmed = "nothing on the board was changed"
        self.host = P.Host(self.frame)

    def look(self):
        """Who is there, and whether the chip runs. Nothing is changed: no pin, no file, no program."""
        version, machine = self.prompt.greet()
        if machine != self.prof["host"]["machine"]:
            raise Problem("target.host", "another board than the profile's answers", expected=self.prof["host"]["machine"], actual=machine)
        gpio = {w["signal"]: w.get("gpio") for w in self.prof["wires"]}
        lines = self.prompt.run(LOOK.format(run=gpio["uo_out[2]"], rst=gpio["rst_n"])).split("\n")
        run, rst = lines[0].split()
        hz, _, note = lines[1].strip().partition(" ")
        try:
            note = json.loads(note) if note != "None" else None
        except ValueError:
            note = None
        return {"micropython": version, "machine": machine, "running": run == "1" and rst == "1", "clock_hz": int(hz), "deployed": note}

    def open(self, hz):
        """Take the pins, clock and reset the chip, and see that it answers as the design does."""
        gpio = {w["signal"]: w.get("gpio") for w in self.prof["wires"]}
        pins = (gpio["clk"], gpio["rst_n"], gpio["ui_in[0]"], gpio["uo_out[0]"], tuple(gpio[f"uio[{k}]"] for k in range(8)))
        self.prompt.run("try:\n _esc.shut()\nexcept (NameError, AttributeError):\n pass\n" + bridge()[0] + f"\n_esc = Bridge{pins!r}\n")
        self.confirmed = "the chip was to be reset; its clock may be off"
        made = int(self.prompt.run(f"print(_esc.open({hz}, {self.prof['clock']['system_hz']}))\n"))
        self.confirmed = "the chip was reset, and runs nothing"
        if made != hz:
            raise Problem("board.clock", "the Pico cannot make this clock", expected=f"{hz:,} Hz", actual=f"{made:,} Hz")
        st = self.host.status()
        if st["version"] != self.prof["protocol"] or st["running"] or st["fault"] or st["host_err"]:
            raise Problem("target.protocol", "the chip's port does not answer as this design does after a reset", expected=f"version {self.prof['protocol']}, stopped",
                          actual=f"version {st['version']}, {'running' if st['running'] else 'stopped'}{', a fault' if st['fault'] else ''}",
                          next="load the image into the board, and look at the wires: esc board " + self.prof["id"])

    def frame(self, data):
        name = NAMES.get(data[0], f"0x{data[0]:02X}")
        self.frames[name] += 1
        said = self.prompt.run(f"_esc.x('{bytes(data).hex()}')\n").strip()
        try:
            out = bytes.fromhex(said)
        except ValueError:
            out = b""
        if len(out) != len(data):
            raise Problem("board.garbled", f"the answer to {name} is not one", actual=repr(said[:40]))
        self.confirmed = AFTER.get(name, self.confirmed)
        return out

    def load(self, image, cert, hz):
        """Through the independent checker, then read back. Nothing is started here."""
        try:
            return escproof.load_checked(self.host, image, cert, hz)
        except escproof.Rejected as e:
            raise Problem("admission.refused", "the independent checker does not admit this image", actual=str(e)) from None
        except OSError as e:
            raise Problem("board.readback", "what the chip holds is not what was written; it was not started", actual=str(e)) from None

    def start(self, note):
        """`note` stays in the Pico's memory and says what was started."""
        self.prompt.run(f"_esc.note = {json.dumps(note, sort_keys=True)!r}\n")
        st = self.host.status()
        if st["host_err"] or st["running"]:
            raise Problem("board.refused", "the chip refused a part of the load; it was not started", actual=repr(st))
        self.host.start()
        st = self.host.status()
        if st["host_err"] or not (st["running"] or st["fault"]):
            raise Problem("board.refused", "the chip did not start", actual=repr(st))

    def call(self, what, seconds=5.0):
        """One method of the bridge, and what it prints."""
        return self.prompt.run(f"_esc.{what}\n", seconds)

    def tape(self, first, count):
        """Words of the tape while the chip runs. A word that it could not fetch in time is read again."""
        for _ in range(3):
            words = self.host.read_tape(first, count)
            if not self.host.clear_err()["host_err"]:
                return words
        raise Problem("board.refused", "the chip's memory could not be read while it runs")

    def steps(self, project, peer):
        """The project's steps, with what the board has at the other end."""
        try:
            return project.template.device.on_board(project, peer, self)
        finally:
            if not self.prompt.dead:
                self.prompt.run("_esc.shut()\n")

    def health(self, contexts):
        """The chip's own account of itself, which can be read while it runs."""
        st, ff, tick = self.host.status(), self.host.read_dbg(0, 14), self.host.read_dbg(0, 15)
        states = ("idle", "running", "halted", "stopped by a fault")
        return {"running": st["running"], "host_error": st["host_err"], "contexts": {str(k): states[st["ctx_state"] >> 2 * k & 3] for k in contexts},
                "first_fault": ff if ff >> 31 else None, "first_fault_tick": tick if ff >> 31 else None, "tripwires": self.host.tripwires(),
                "least_lead_ticks": {str(k): self.host.read_dbg(k, 9) >> 16 for k in contexts}}

    def close(self):
        self.prompt.close()


def _fault(h, image):
    w = h["first_fault"]
    if w is None:
        return None
    f = SimpleNamespace(valid=True, cause=w >> 24 & 15, subcode=w >> 20 & 15, ctx=w >> 16 & 3, pc=w & 0x1FF, tick=h["first_fault_tick"])
    return fault(SimpleNamespace(ff=f), image)


def prepare(project, rec, prof):
    """(checked, the board's other end, the simulator's run), or the reason why this project does not go to this board."""
    checked = project.check()
    checked.require_checked().require_admitted()
    peer = fits(checked, rec, prof)
    return checked, peer, Simulator().run(project, checked)


def plan(checked, rec, prof, peer, now):
    """What is about to happen, for the user to agree to."""
    b, p = checked.build, checked.project
    t0, tape = P.tape_extent(checked.image)
    return [("image", f"{b['words']} words, {b['image_sha256'][:16]}, CHECKED and ADMITTED at {p.clock_hz / 1e6:g} MHz"),
            ("board", f"{prof['title']}, holding {rec['design']} ({rec['image_sha256'][:16]}): {rec['known_by']}, recorded {rec['since']}"),
            ("now", "the chip runs a program, which ends" if now["running"] else "the chip runs nothing"),
            ("then", f"reset and stop the chip; write {b['words']} program words{f', {tape} tape words' if tape else ''} and the settings; read the words back; start"),
            ("and", p.template.device.will(p, peer)),
            *zip(("taken as given", "", ""), GIVEN)]


def deploy(project, rec, prof, open_port, agree):
    """Load a project into a board, start it, and run its steps there. `open_port()` is called once everything else is in
    order; `agree(plan)` has to be true before anything on the board is changed. The chip is left running."""
    checked, peer, model = prepare(project, rec, prof)
    s = Session(open_port(), prof)
    try:
        now = s.look()
        if not agree(plan(checked, rec, prof, peer, now)):
            raise Problem("board.not-agreed", "not agreed to", next="answer y, or give --yes")
        s.open(project.clock_hz)
        loaded = s.load(checked.image, escproof.certify(checked.image, project.clock_hz), project.clock_hz)
        s.start({"bridge": bridge()[1], "template": project.template.id, "project_sha256": checked.digest, "image_sha256": checked.build["image_sha256"],
                 "contexts": list(project.template.contexts)})
        seen = s.steps(project, peer)
        h = s.health(project.template.contexts)
    except Problem as e:
        e.confirmed = s.confirmed if e.confirmed is None else e.confirmed
        if e.next is None:
            e.next = AGAIN
        raise
    finally:
        s.close()
    answers = lambda steps: [(x.get("acks"), x.get("received")) for x in steps]
    seen |= {"fault": _fault(h, checked.image),
             "simulator": {"status": model.record["status"], "received_the_same": answers(seen["steps"]) == answers(model.transactions)}}
    less = {k: v for k, v in h["least_lead_ticks"].items() if v < next(c["min_lead_ticks"] for c in checked.timing["contexts"] if str(c["context"]) == k)}
    if less or h["tripwires"] or h["host_error"]:
        seen["mismatch"] = {"what": "the chip's own account", "expected": "its certified lead, no broken invariant and no host error",
                            "actual": f"lead {less}" if less else f"tripwires 0x{h['tripwires']:X}" if h["tripwires"] else "a host error"}
    hardware = {"status": "SIMULATED" if s.simulated else "RUN", "board": prof["title"], "profile": prof["id"],
                "image_sha256": rec["image_sha256"], "design": rec["design"], "known_by": rec["known_by"], "since": rec["since"],
                "host": f"MicroPython {now['micropython']}, {now['machine']}", "clock_hz": project.clock_hz,
                "read_back": {"program_words": loaded["words_loaded"], "tape_words": P.tape_extent(checked.image)[1]},
                "frames": dict(sorted(s.frames.items())), "chip": h, "taken_as_given": list(GIVEN)}
    return Run(checked, "simulated board" if s.simulated else "board", seen, hardware)


def monitor(prof, open_port):
    """How a deployed project is doing. Only reads, and only through the bridge that the deploy left in the Pico."""
    s = Session(open_port(), prof)
    try:
        now = s.look()
        note = now["deployed"]
        if not now["clock_hz"]:
            raise Problem("board.nothing-deployed", "nothing was deployed here since the Pico was last reset", next="esc deploy")
        if note is None or note.get("bridge") != bridge()[1]:
            raise Problem("board.unfinished", "the last deploy did not get as far as the start, or another version made it", next=AGAIN)
        return {"deployed": {k: v for k, v in note.items() if k != "bridge"}, "clock_hz": now["clock_hz"], "chip": s.health(note["contexts"]),
                "simulated": s.simulated}
    finally:
        s.close()


def doctor(port=None, rec=None, prof=None, open_port=None, known=None):
    """[(what, "ok" or "no" or "-", says)]. Looks and changes nothing: no program is interrupted, no pin is taken, nothing is
    installed."""
    from .board import profile, profiles
    from .build import target
    out, t = [], target()
    out.append(("installation", "ok", f"complete; its tools are for {t['design']}"))
    try:
        there = ports() if known is None else known
    except Problem as e:
        return [*out, ("serial ports", "no", f"{e.message}: {e.next}")]
    usb = {tuple(profile(n)["host"]["usb"]) for n in profiles()}
    picos = [p[0] for p in there if p[1] in usb]
    out.append(("serial ports", "ok" if picos else "no", (f"MicroPython boards on {', '.join(picos)}" if picos else "no MicroPython board is plugged in")
                + (f"; something else on {', '.join(p[0] for p in there if p[1] not in usb)}" if len(there) > len(picos) else "")))
    if rec:
        same = all(rec[k] == t[k] for k in ("design", "isa", "isa_sha256"))
        out.append(("the board's record", "ok" if same else "no", f"{prof['title']}, {rec['design']} ({rec['image_sha256'][:16]}): {rec['known_by']}, recorded {rec['since']}"
                    + ("" if same else f". These tools are for {t['design']}, so nothing goes to it")))
    if open_port is None:
        return [*out, ("the Pico", "-", "not looked at: name its port with --port")]
    prof = prof or profile(profiles()[0])
    try:
        s = Session(open_port(), prof)
    except Problem as e:
        return [*out, ("the Pico", "no", str(e))]
    try:
        now = s.look()
    except Problem as e:
        return [*out, ("the Pico", "no", str(e))]
    finally:
        s.close()
    out.append(("the Pico", "ok", f"{now['machine']}, MicroPython {now['micropython']}, idle"))
    note = now["deployed"]
    out.append(("the chip", "ok" if now["running"] else "-", ("runs" if now["running"] else "runs nothing, or is not connected")
                + (f"; last deployed: {note['template']}, image {note['image_sha256'][:16]}" if note else "; nothing was deployed since the Pico's last reset")))
    return out
