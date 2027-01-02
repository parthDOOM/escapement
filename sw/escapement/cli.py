"""The command `esc`. It only calls the library: every check is made there. Results go to stdout, the rest to stderr."""
from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from ._home import INSTALLED, identity
from .problems import BROKEN, MISMATCH, OK, Problem, exit_status

EPILOG = ("exit status: 0 as expected, 1 the other end saw something else, 2 the project is not valid, "
          "3 the timing or the board's design is not established, 4 the installation, a tool or the board failed")


def parser():
    ap = argparse.ArgumentParser(prog="esc", description="Escapement: a peripheral as a project.", epilog=EPILOG)
    ap.add_argument("--version", action="store_true", help="the versions of the package, its instruction set and its tools")
    sub = ap.add_subparsers(dest="command", metavar="COMMAND")

    def command(name, what, *args):
        p = sub.add_parser(name, help=what, description=what, epilog=EPILOG)
        for a in args:
            p.add_argument(a, metavar=a.upper())
        p.add_argument("--json", action="store_true", help="the whole record as JSON")
        return p

    p = command("list", "the templates, or those that fit")
    p.add_argument("words", nargs="*", metavar="WORD", help="only those with each word in their name, task or description, as `i2c driver`")
    p.add_argument("--clock", type=int, metavar="HZ", help="only those that run at this clock")
    p.add_argument("--pins", type=int, metavar="N", help="only those that need no more pins")
    p.add_argument("--on-board", action="store_true", help="only those that esc deploy takes to a board")
    command("new", "a working project in a new folder", "template", "folder")
    p = command("check", "build a project's image and check its timing", "folder")
    p.add_argument("--against", metavar="RECORD", help="an earlier `esc check --json`: fail if anything in it is no longer so")
    p = command("set", "change values of a project: esc set my-eeprom address=0x52", "folder")
    p.add_argument("values", nargs="*", metavar="NAME=VALUE")
    p.add_argument("--and-peer", action="store_true", help="point the other end at the chip as it is now, as at its address; what it expects stays")
    command("simulate", "check a project, then run it against a model of the other end", "folder")
    p = command("export", "a project, all that was made from it and its result in one file", "folder")
    p.add_argument("--out", required=True, metavar="FILE.esc")
    p.add_argument("--without-data", action="store_true", help="leave out the initial data and everything that shows it")
    command("verify", "make, check and run everything in such a file again", "file")
    p = command("header", "a project's image as a C header for the host in sw/chost, if it is admitted", "folder")
    p.add_argument("--out", required=True, metavar="FILE.h")
    p.add_argument("--name", default="project", help="the C name of the image")
    command("import", "the project in such a file as a new folder", "file", "folder")
    p = command("board", "the boards that the package knows, the wiring of one, or the record of yours")
    p.add_argument("name", nargs="?", metavar="NAME")
    p.add_argument("--loaded", metavar="FILE", help="the FPGA image that is in your board")
    p.add_argument("--record", metavar="FILE.json", help="write down which board it is and what is in it")
    p.add_argument("--is", dest="is_", metavar="VERSION", help="for an image that you built: the version of the chip in it, as 4.0")
    p.add_argument("--pico", metavar="SERIAL", help="the USB serial number of its Pico, to tell it from others")
    p = command("doctor", "look at the installation, the ports and a board, and change nothing")
    p.add_argument("--board", metavar="RECORD"), p.add_argument("--port")
    p = command("deploy", "a project into a board: load, compare, start, and run its steps there", "folder")
    p.add_argument("--board", required=True, metavar="RECORD", help="your board's record, from esc board")
    p.add_argument("--port", required=True, help="its Pico's serial port, as COM8 or /dev/ttyACM0")
    p.add_argument("--yes", action="store_true", help="do it without asking")
    p = command("monitor", "how a deployed project is doing; only reads")
    p.add_argument("--board", required=True, metavar="RECORD"), p.add_argument("--port", required=True)
    p.add_argument("--seconds", type=int, default=0, metavar="N", help="look again every second for so long")
    return ap


def run(argv=None):
    ap = parser()
    a = ap.parse_args(argv)
    a.said = {}                          # the record of a command that can still end in a Problem: one JSON object holds both
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        if a.version:
            print(version())
            return OK
        if not a.command:
            ap.print_help()
            return 2
        return {"list": list_, "new": new, "set": set_, "check": check, "simulate": simulate,
                "export": export, "verify": verify, "import": import_, "header": header, "board": board, "doctor": doctor, "deploy": deploy,
                "monitor": monitor}[a.command](a)
    except Problem as e:
        if getattr(a, "json", False):
            emit({**a.said, "problem": e.record()})
        print(f"{e.code}: {e}", file=sys.stderr)
        return exit_status(e)
    except OSError as e:
        print(f"system: {e}", file=sys.stderr)
        return BROKEN


def emit(record):
    print(json.dumps(record, indent=2, ensure_ascii=False))


def _done(a):
    if a.json:
        emit(a.said)
    return OK


def version():
    from .build import target
    t = target()
    return (f"escapement {__version__}, instruction set {t['isa']}, tools {identity()['digest'][:16]}"
            f" ({'installed' if INSTALLED else 'from a checkout'})")


def list_(a):
    from .listing import find, rows
    found = find(a.words, a.clock, a.pins, a.on_board)
    if not found:
        raise Problem("project.unknown-template", "no template fits", next="esc list shows all of them")
    if a.json:
        known = {r["id"] for r in found}
        emit([r for r in rows(checked=True) if r["id"] in known])
        return OK
    for r in found:
        print(f"{r['id']:15} {r['title']}. {r['summary']}")
    return OK


def new(a):
    from .project import Project
    p = Project.new(a.template)
    root = p.write(a.folder)
    if a.json:
        emit({"folder": str(root), "template": p.template.id, "files": sorted(p.files)})
    else:
        print(f"{root}: {p.template.title}, {', '.join(sorted(p.files))}\nnext: esc simulate {root}")
    return OK


def set_(a):
    values = {}
    for x in a.values:
        k, eq, v = x.partition("=")
        try:
            values[k] = int(v, 16 if v.lower().startswith("0x") else 10)
        except ValueError:
            raise Problem("project.type", "has to be NAME=NUMBER, as address=0x52", field=x) from None
    if not values and not a.and_peer:
        raise Problem("project.type", "nothing to change", next="esc set FOLDER NAME=VALUE, or --and-peer")
    p = _open(a)
    new_ = p.changed(a.and_peer, **values)
    new_.save(a.folder)
    if a.json:
        emit({"folder": a.folder, "changed": sorted(n for n in new_.files if new_.files[n] != p.files[n])})
    else:
        print(f"{a.folder}: " + ", ".join([*a.values, *(["the other end with it"] if a.and_peer else [])]))
    return OK


def _open(a):
    from .project import Project
    return Project.open(a.folder)


def headline(record):
    """The checks, a line each."""
    b, t, m = record["build"], record["timing"], record["admission"]
    print(f"{record['project']['name']}: {record['project']['template']} at {record['clock_hz'] / 1e6:g} MHz")
    print(f"  build      {b['words']} words, image {b['image_sha256'][:16]}")
    leads = "; ".join(f"context {c['context']} {c['status']}"
                      + (f", every event {c['min_lead_ticks']} ticks ahead or more" if c.get("min_lead_ticks") is not None else "")
                      + (f", {c['reason']}" if c.get("reason") else "") for c in t["contexts"]) or t.get("reason", "")
    print(f"  timing     {t['status']}: {leads}")
    for c in t["contexts"]:
        for n in c.get("notes", ()):
            print(f"             note: {n}")
    print(f"  admission  {m['status']}" + (f": {m['reason']}" if m.get("reason") else ""))


def check(a):
    checked = _open(a).check()
    if a.against:
        from .build import outdated
        from .reading import load
        try:
            with open(a.against, "rb") as f:
                old = load(f.read(), a.against, fractions=True)
        except OSError as e:
            raise Problem("project.unreadable", e.strerror, field=a.against) from None
        gone = outdated(old, checked)
        if gone:
            name, then, now = gone[0]
            raise Problem("timing.stale", "the record is of something else: " + ", ".join(n for n, *_ in gone), field=name,
                          expected=then, actual=now, next="check the project again and keep the new record")
    if a.json:
        a.said = checked.record
    else:
        headline(checked.record)
    checked.require_checked()
    return _done(a)


def simulate(a):
    from .scenarios import Simulator
    r = Simulator().run(_open(a))
    record = r.report()
    if a.json:
        a.said = record
    else:
        headline(record)
        print(f"  other end  {record['peer']['status']}: {record['peer']['other_end']}")
        _steps(r)
        for x in record["peer"].get("host_reads", ()):
            print(f"    the chip's memory from {x['offset']}: {x['read']}" + ("" if x["read"] == x["expected"] else f"; expected {x['expected']}"))
    r.require_expected()
    return _done(a)


def export(a):
    from pathlib import Path

    from .bundle import pack
    data, run_ = pack(_open(a), a.without_data)
    out = Path(a.out)
    try:
        with open(out, "xb") as f:
            f.write(data)
    except FileExistsError:
        raise Problem("project.exists", "there is a file already", field=a.out, next="choose another name") from None
    if a.json:
        emit({"file": str(out), "bytes": len(data), "complete": not a.without_data, "peer": run_.record["status"]})
    else:
        print(f"{out}: {len(data):,} bytes, the other end {run_.record['status']}" + (", without its data" if a.without_data else ""))
    return OK


def verify(a):
    from .bundle import verify as again
    steps, run_ = again(a.file)
    if a.json:
        a.said = {"verified": steps, **run_.report()}
    else:
        for s in steps:
            print(f"  {s}")
    run_.require_expected()              # a file can be what it says it is, a run that failed
    return _done(a)


def header(a):
    from .cheader import header as text
    data = text(_open(a), a.name)
    try:
        with open(a.out, "x", encoding="ascii", newline="\n") as f:
            f.write(data)
    except FileExistsError:
        raise Problem("project.exists", "there is a file already", field=a.out, next="choose another name, or delete it") from None
    if a.json:
        emit({"file": a.out, "name": a.name})
    else:
        print(f"{a.out}: `{a.name}`, for esc_load() of sw/chost")
    return OK


def import_(a):
    from .bundle import unpack
    root = unpack(a.file, a.folder)
    if a.json:
        emit({"folder": str(root)})
    else:
        print(f"{root}\nnext: esc simulate {root}")
    return OK


def _steps(r):
    for s in r.record["steps"]:
        print("    " + r.checked.project.template.device.line(s))


def board(a):
    from pathlib import Path

    from . import board as B
    if a.record or a.loaded:
        if not (a.record and a.loaded and a.name):
            raise Problem("project.missing-field", "a record needs the board's name, --loaded and --record", next="esc board NAME --loaded chip.fs --record my-board.json")
        r = B.record(a.name, a.loaded, a.is_, a.pico)
        try:
            with open(a.record, "xb") as f:
                f.write(B.pretty(r))
        except FileExistsError:
            raise Problem("project.exists", "there is a file already", field=a.record, next="choose another name, or delete it if the board was loaded anew") from None
        if a.json:
            emit(r)
        else:
            print(f"{a.record}: {r['board']}, holding {r['design']} ({r['image_sha256'][:16]}), {r['known_by']}\nnext: esc doctor --board {Path(a.record)}")
    elif a.name:
        p = B.profile(a.name)
        emit(p) if a.json else print(B.drawing(p))
    elif a.json:
        emit([B.profile(n) for n in B.profiles()])
    else:
        for n in B.profiles():
            print(f"{n}   {B.profile(n)['title']}")
    return OK


def _port(a):
    """(record, profile, a function that opens the port)."""
    from . import board as B
    from .link import open_port
    rec, prof = B.read(a.board) if a.board else (None, B.profile(B.profiles()[0]))
    return rec, prof, lambda: open_port(a.port, prof["host"]["usb"], rec.get("pico") if rec else None)


def doctor(a):
    from .deploy import doctor as look
    rec, prof, opener = _port(a)
    seen = look(a.port, rec, prof, opener if a.port else None)
    good = all(s != "no" for _, s, _ in seen)
    if a.json:
        emit({"good": good, "checks": [{"what": w, "status": s, "says": x} for w, s, x in seen]})
    else:
        for w, s, x in seen:
            print(f"  {s:3} {w}: {x}")
    return OK if good else BROKEN


def deploy(a):
    from .deploy import deploy as load
    rec, prof, opener = _port(a)

    def agree(plan):
        for k, v in plan:
            print(f"  {k:15} {v}", file=sys.stderr)
        if a.yes:
            return True
        if not sys.stdin or not sys.stdin.isatty():
            return False
        print("go on? [y/N] ", end="", file=sys.stderr, flush=True)
        return sys.stdin.readline().strip().lower() in ("y", "yes")
    r = load(_open(a), rec, prof, opener, agree)
    record = r.report()
    if a.json:
        a.said = record
    else:
        h = record["hardware"]
        print(f"  loaded     {h['read_back']['program_words']} words and {h['read_back']['tape_words']} tape words read back, {sum(h['frames'].values())} frames")
        print(f"  other end  {r.record['status']}: {r.record['other_end']}")
        _steps(r)
        sim = r.record["simulator"]
        print(f"  simulator  {sim['status']}, received {'the same' if sim['received_the_same'] else 'something else'}")
        _chip(h["chip"])
        if h["status"] != "RUN":
            print("  this was a simulated board")
    r.require_expected()
    return _done(a)


def _chip(c):
    leads = ", ".join(f"context {k} {v}, {c['least_lead_ticks'][k]} ticks ahead at the least" for k, v in c["contexts"].items())
    print(f"  chip       {'running' if c['running'] else 'stopped'}, {leads}, {'no fault' if c['first_fault'] is None else 'a fault: 0x%08X at tick %d' % (c['first_fault'], c['first_fault_tick'])}"
          + (f", tripwires 0x{c['tripwires']:X}" if c["tripwires"] else "") + (", a host error" if c["host_error"] else ""))


def monitor(a):
    import time

    from .deploy import monitor as look
    _, prof, opener = _port(a)
    until, last = time.monotonic() + a.seconds, None
    while True:
        m = look(prof, opener)
        if not a.json and m != last:
            d = m["deployed"]
            if last is None:
                print(f"  deployed   {d['template']}, image {d['image_sha256'][:16]}, {m['clock_hz'] / 1e6:g} MHz")
            _chip(m["chip"])
        last = m
        if time.monotonic() >= until:
            break
        time.sleep(1)
    if a.json:
        emit(last)
    c = last["chip"]
    return OK if c["running"] and c["first_fault"] is None and not c["tripwires"] else MISMATCH

