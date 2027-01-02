"""Boards. A profile, which comes with the package, says how a kind of board is wired and what it can do. A record, which
the user makes and keeps, says what is loaded into one board. The chip's port does not tell one design from another, so a
project goes only to a board whose record names the design that its image was made and checked for."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path

from . import _ready  # noqa: F401
from ._home import HERE
from .build import target
from .problems import Problem
from .project import pretty
from .reading import fields, load, text, whole

SCHEMA = 1
TESTED, SAID = "one of the images that we ran", "the owner of the board says so"


def profiles():
    return sorted(p.stem for p in (HERE / "boards").glob("*.json"))


def profile(name):
    """A board that the package knows."""
    if name not in profiles():
        raise Problem("target.unknown-board", "no such board", field="board", actual=name, expected=", ".join(profiles()), next="esc board")
    p = json.loads((HERE / "boards" / f"{name}.json").read_text(encoding="utf-8"))
    if p["schema"] != SCHEMA or p["id"] != name:
        raise Problem("install.damaged", f"boards/{name}.json is not a profile of this version", next="install the package again")
    return p


def record(board, image, is_=None, pico=None):
    """The record of one board that has the FPGA image in the file `image` loaded. An image that we ran is known by its
    hash. Of any other, the user says which version of the chip it holds."""
    p = profile(board)
    try:
        sha = hashlib.sha256(Path(image).read_bytes()).hexdigest()
    except OSError as e:
        raise Problem("project.unreadable", e.strerror or str(e), field=str(image)) from None
    known = next((i for i in p["images"] if i["sha256"] == sha), None)
    if known:
        if is_ and is_ != known["isa"]:
            raise Problem("target.mismatch", "this image is known, and is another version", field="--is", expected=known["isa"], actual=is_)
        says = {"design": known["design"], "isa": known["isa"], "isa_sha256": known["isa_sha256"], "known_by": TESTED}
    elif is_ is None:
        raise Problem("target.unknown-image", "the board's profile does not know this image", field=str(image), actual=sha[:16],
                      next="if you built it yourself, say what it holds, as --is 4.0")
    else:
        now = target()
        says = {"design": f"Escapement {is_}", "isa": is_, "isa_sha256": now["isa_sha256"] if is_ == now["isa"] else "", "known_by": SAID}
    return {"schema": SCHEMA, "board": board, "image_sha256": sha, **says, "since": date.today().isoformat(), **({"pico": pico} if pico else {})}


def read(path):
    """(record, profile) from a user's file."""
    try:
        raw = Path(path).read_bytes()
    except OSError as e:
        hint = f"esc board {path} --loaded chip.fs --record my-board.json" if str(path) in profiles() else "esc board"
        raise Problem("project.unreadable", e.strerror or str(e), field=str(path), next=hint) from None
    r = load(raw, str(path))
    fields(r, "board", ["schema", "board", "image_sha256", "design", "isa", "isa_sha256", "known_by", "since"], ["pico"])
    whole(r["schema"], "board.schema", one_of=(SCHEMA,))
    for k in r.keys() - {"schema"}:
        text(r[k], f"board.{k}")
    if not re.fullmatch("[0-9a-f]{64}", r["image_sha256"]):
        raise Problem("project.type", "has to be a SHA-256", field="board.image_sha256", actual=r["image_sha256"])
    text(r["known_by"], "board.known_by", one_of=(TESTED, SAID))
    p = profile(r["board"])
    known = next((i for i in p["images"] if i["sha256"] == r["image_sha256"]), None)
    if r["known_by"] == TESTED and (known is None or any(known[k] != r[k] for k in ("design", "isa", "isa_sha256"))):
        raise Problem("target.unknown-image", "the record says that this image is known, and the profile does not have it so", field="board.image_sha256",
                      next="make the record again")
    if known and r["known_by"] != TESTED:
        raise Problem("target.mismatch", "this image is known, and the record says something of its own", field="board.known_by", next="make the record again")
    return r, p


def fits(checked, rec, prof):
    """Everything that can be refused before the board is touched. Returns the profile's other end for this project."""
    made_for, project = checked.record["target"], checked.project
    for k, what in (("design", "the board holds another design than the image is for"), ("isa", "the board has another instruction set"),
                    ("isa_sha256", "the board's record is of another instruction table")):
        if rec[k] != made_for[k]:
            raise Problem("target.mismatch", what, field=f"board.{k}", expected=made_for[k][:24], actual=rec[k][:24] or "not known",
                          next="load the design that this version is for, and make a new record")
    known = next((i for i in prof["images"] if i["sha256"] == rec["image_sha256"]), None)
    clocks = known["clock_hz"] if known else prof["clock"]["hz"]
    if project.clock_hz not in clocks:
        raise Problem("target.clock", "this board does not run at this clock", field="project.clock_hz", expected=" or ".join(f"{c:,}" for c in clocks),
                      actual=f"{project.clock_hz:,}", next="esc set FOLDER clock_hz=" + str(clocks[0]))
    kind = project.template.device.KIND
    peer = prof["peers"].get(kind)
    if peer is None:
        raise Problem("target.no-peer", "this board has nothing at the other end for it", field="project.template", actual=kind,
                      expected=", ".join(prof["peers"]))
    for pin, at in peer["pins"].items():
        if project.pins[pin] != at:
            raise Problem("target.pin", f"{peer['what']} is on another pin", field=f"project.pins.{pin}", expected=at, actual=project.pins[pin],
                          next=f"esc set FOLDER {pin}={at}")
    mode = project.scenario.get("mode")
    if "modes" in peer and mode not in peer["modes"]:
        raise Problem("target.mode", "the controller on this board is slower", field="peer.mode", expected=" or ".join(peer["modes"]), actual=mode,
                      next=f"write \"mode\": \"{peer['modes'][0]}\" in {project.scenario_file}")
    return peer


GROUPS = (("ui_in", "-->"), ("uo_out", "<--"), ("uio", "<->"), ("clk", "-->"), ("rst_n", "-->"))


def drawing(p):
    """The wiring, by groups and then wire by wire."""
    left = max(len(_runs([w["gpio"] for w in p["wires"] if w["signal"].startswith(s)])) for s, _ in GROUPS) + 2
    out = [f"{p['title']}", "", f"{p['host']['board']:{left}}        {p['chip']}"]
    for sig, arrow in GROUPS:
        ws = [w for w in p["wires"] if w["signal"].split("[")[0] == sig]
        name = sig if len(ws) == 1 else f"{sig}[0..{len(ws) - 1}]"
        out.append(f"{_runs([w['gpio'] for w in ws]):{left}} {arrow}   {name:13} {ws[0]['at'].split()[0]}")
    for kind, x in p["peers"].items():
        out.append(f"{_runs(x['gpio']):{left}} {'<--' if len(x['gpio']) == 1 else '<->'}   {'uio[' + ', '.join(map(str, x['pins'].values())) + ']':13} {kind}: {x['what']}")
    out += ["", f"{'Pico':12}{'signal':17}board"]
    out += [f"{'pin ' + str(w['pico_pin']):7}{'GP' + str(w['gpio']) if 'gpio' in w else '':5}{w['signal'] + ' ' + w.get('is', ''):17}{w['at']}" for w in p["wires"]]
    return "\n".join([*out, "", *p["notes"], f"More about it: {p['guide']}"])


def _runs(pins):
    """GP9, GP18..GP22, GP26..GP27"""
    out = []
    for g in sorted(pins):
        if out and out[-1][1] == g - 1:
            out[-1][1] = g
        else:
            out.append([g, g])
    return ", ".join(f"GP{a}" if a == b else f"GP{a}..GP{b}" for a, b in out)


__all__ = ["drawing", "fits", "pretty", "profile", "profiles", "read", "record"]
