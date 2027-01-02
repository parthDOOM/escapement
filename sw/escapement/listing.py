"""The templates as a table. The command, the site and the documentation all show this one, so they cannot disagree."""
from __future__ import annotations

import json
import textwrap

from .board import profile, profiles
from .catalog import TEMPLATES
from .problems import Problem
from .project import Project, pretty
from .scenarios import Simulator


def boards(t):
    """The boards that have something for the other end of this template."""
    return [n for n in profiles() if t.device.KIND in profile(n)["peers"]]


def rows(checked=False):
    """Plain data, one entry for each template. With `checked`, what the two checkers say about its first image."""
    out = []
    for t in TEMPLATES.values():
        row = {"id": t.id, "title": t.title, "role": t.role, "summary": t.summary, "tasks": list(t.tasks),
               "clock_hz": dict(zip(("lowest", "highest", "default"), t.clock)), "pins": {k: {"default": p.default, "allowed": list(p.allowed), "drive": p.drive, "is": p.help} for k, p in t.pins.items()},
               "settings": {k: {"default": s.default, "is": s.help, "range": [s.lo, s.hi] if s.lo is not None else None, "one_of": list(s.one_of) if s.one_of else None}
                            for k, s in t.settings.items()},
               "data_bytes": t.data[0] if t.data else 0, "contexts": list(t.contexts), "other_end": t.device.KIND, "boards": boards(t), "limits": list(t.limits)}
        if checked:
            c = Project.new(t.id).check()
            row |= {"timing": c.timing["status"], "admission": c.admission["status"], "words": c.build["words"]}
        out.append(row)
    return out


def find(words=(), clock_hz=None, pins=None, on_board=False):
    """The templates that have every word somewhere, run at this clock, need no more pins than this, and have another end on
    a board."""
    def fits(r):
        text = " ".join([r["id"], r["title"], r["role"], r["summary"], *r["tasks"], *r["pins"]]).casefold()
        return (all(w.casefold() in text for w in words) and (clock_hz is None or r["clock_hz"]["lowest"] <= clock_hz <= r["clock_hz"]["highest"])
                and (pins is None or len(r["pins"]) <= pins) and (not on_board or r["boards"]))
    return [r for r in rows() if fits(r)]


def prose(s):
    return s.replace("I2C", "I\u00b2C")


SECOND = {"ADMITTED": "admitted", "UNSUPPORTED": "not covered", "NOT_PROVED": "no proof found"}


def markdown():
    """The table of docs/36-PROJECTS.md."""
    mhz = lambda v: f"{v / 1e6:g}"
    out = ["| Template | The chip | Pins | Clock, MHz | Second checker | `esc deploy` |", "| --- | --- | --- | --- | --- | --- |"]
    for r in rows(checked=True):
        c = r["clock_hz"]
        pins = ", ".join(f"{k} {p['default']}" for k, p in r["pins"].items()) or ("listens to all eight" if r["role"] == "listens" else "one, in its table")
        out.append(f"| `{r['id']}` | {prose(r['summary'])} | {pins} | {mhz(c['default'])} ({mhz(c['lowest'])} to {mhz(c['highest'])}) | {SECOND[r['admission']]} | "
                   f"{', '.join(r['boards']) or 'no'} |")
    return "\n".join(out) + "\n"


# One mistake for each template, as people make them: what it is, what it changes in the other end or (with an @) in the definition
# and in the project, and how to put it right.
MISTAKES = {
    "uart-send": ("The project expects a space where the program sends an exclamation mark.", {"steps.0.expect": "48 69 20"}, {}, "correct `expect`, or `send`."),
    "i2c-eeprom": ("The EEPROM gets another address, and the controller goes on asking at the old one.", {}, {"address": 0x52}, "`esc set FOLDER --and-peer`"),
    "uart-receive": ("The sender is set to half the rate.", {"baud": 57600}, {}, "one rate for both: `esc set FOLDER baud=57600`, or the sender's `baud`."),
    "midi-send": ("An ordinary serial port at 38,400 baud stands where MIDI gear belongs.", {"baud": 38400}, {}, "MIDI is 31,250 baud, which not every serial port can be set to."),
    "spi-memory": ("The controller's clock is set to 600 kHz. The program's own edges are still on time, and the answer comes too late.", {"sck_hz": 600_000}, {},
                   "416 kHz at most, or `esc set FOLDER clock_hz=50000000`, which allows 833 kHz."),
    "i2c-controller": ("The device is a Standard-mode part, and the controller runs in Fast mode.", {"mode": "standard"}, {}, "`esc set FOLDER speed_khz=100`"),
    "ir-receive": ("The remote's clock is 20% fast.", {"speed_percent": 120}, {}, "nothing on the chip's side: this is outside what receivers of this code accept, and the program drops it as they do."),
    "led-chain": ("The colours are expected as red, green, blue.", {"steps.0.expect": "FF0010 FF0011 FF0012"}, {}, "these LEDs take green first."),
    "logic-analyser": ("Only pin 0 is watched, and a change of pin 1 is expected in the record.", {}, {"watch": 1}, "`esc set FOLDER watch=3`"),
    "own-signal": ("The table sends the lowest bit first, and the receiver is built for the highest.", {"@frame.1.order": "lsb"}, {}, "`\"order\": \"msb\"` in `table.json`, or the receiver's `order`."),
    "i2c-contract": ("The contract asks for the reply within 100 ns of the STOP. The program is made and is on time at its pins, and the host gets its word later.",
                     {"@controller.reply.max": "100 ns"}, {}, "a reply time that the judge has seen kept, as 2 us."),
    "i2c-monitor": ("A clock pulse of 3,980 ns is expected to pass. Standard mode asks for 4,000.", {"steps.2.expect": ""}, {}, "the bus has to change."),
}


DEFINES = {"table.json": "the signal: its pulses, and the order in which a word becomes them ([what a table can say](18-PROTOCOLS-AS-DATA.md#what-a-table-can-say))",
           "contract.json": "what each side of the bus owes the other, each rule with its bound and source ([contracts](28-CONTRACTS.md))"}


def mistaken(name):
    """The new project with its mistake."""
    _, peer, change, _ = MISTAKES[name]
    p = Project.new(name).changed(**change)
    files = {n: json.loads(p.files[n]) for n in ("peer.json", p.definition_file) if n}
    for where, v in peer.items():
        at, keys = files[p.definition_file if where[0] == "@" else "peer.json"], [int(k) if k.isdigit() else k for k in where.lstrip("@").split(".")]
        for k in keys[:-1]:
            at = at[k]
        at[keys[-1]] = v
    return Project({**p.files, **{n: pretty(v) for n, v in files.items()}})


def guide():
    """docs/37-TEMPLATES.md: each template with its first run and with its mistake, from runs made here."""
    shown, typed = lambda s, v: s.show.format(v), lambda t, k, v: t.settings[k].show.format(v) if t.settings[k].show.startswith("0x") else v
    out = ["# Templates", "", "Each section is one template of [`esc`](36-PROJECTS.md): what it makes of the chip, its first run as `esc simulate` prints it, "
           "one mistake with the message it gets, and what it does not do. `scripts/sdk.py guide` writes this page from runs of its own.", "",
           " · ".join(f"[{t.title}](#{t.title.lower().replace(' ', '-')})" for t in TEMPLATES.values())]
    for t in TEMPLATES.values():
        run = Simulator().run(Project.new(t.id)).require_expected()
        out += ["", f"## {t.title}", "", f"{prose(t.summary)} To {prose(', '.join(t.tasks[:-1]) + ' or ' + t.tasks[-1] if len(t.tasks) > 1 else t.tasks[0])}.", "",
                f"```sh\nesc new {t.id} my-project\nesc simulate my-project\n```", "", "```text", f"other end: {run.record['other_end']}",
                *["  " + t.device.line(s) for s in run.transactions], *[f"  the chip's memory from {x['offset']}: {x['read']}" for x in run.record.get("host_reads", ())], "```", "",
                "| To set | At first | |", "| --- | --- | --- |", f"| `clock_hz` | {t.clock[2]:,} | the chip's clock, {t.clock[0]:,} to {t.clock[1]:,} |",
                *[f"| `{k}` | {p.default} | pin: {p.help}; {p.drive} |" for k, p in t.pins.items()],
                *[f"| `{k}` | {shown(s, s.default)} | {s.help}" + (f", {shown(s, s.lo)} to {shown(s, s.hi)} |" if s.lo is not None else f"; {' or '.join(shown(s, v) for v in s.one_of)} |")
                  for k, s in t.settings.items()], *([f"| `contents.bin` | | its first {t.data[0]} bytes |"] if t.data else []),
                *([f"| `{t.definition.file}` | | {DEFINES[t.definition.file]} |"] if t.definition else []), ""]
        why, _, change, fix = MISTAKES[t.id]
        bad = Simulator().run(mistaken(t.id))
        try:
            bad.require_expected()
        except Problem as e:
            text = f"{e.code}: {e}".split("\n  next:")[0]
        out += [f"**A mistake.** {why}", "", "```text", *([f"$ esc set my-project {' '.join(f'{k}={typed(t, k, v)}' for k, v in change.items())}", "$ esc simulate my-project"] if change else []), text, "```", "",
                f"The timing is `{bad.checked.timing['status']}` in both runs. To put it right: {fix}", "", *[f"- {prose(x)}" for x in t.limits]]
    fold = lambda x: textwrap.wrap(x, 118, subsequent_indent="  " * x.startswith("- "), break_long_words=False, break_on_hyphens=False)
    return "\n".join(y for x in out for y in (fold(x) if len(x) > 118 and "\n" not in x and x[0] not in "|# `$" else [x])) + "\n"
