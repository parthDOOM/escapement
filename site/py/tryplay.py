"""The site's "Try a peripheral": the package sw/escapement, in the browser. The page holds the project's files and sends
them whole; everything that is decided is decided by the package, so a project means the same here and on a desk.

Files travel as {name: text}, and the initial data as hexadecimal digits. What is refused comes back as the package says
it, with the field's name."""
from __future__ import annotations

import base64
import json

from escapement import Problem, Project, Simulator, __version__, identity
from escapement import bundle as B
from escapement.project import pretty
from escapement.reading import load

_last = {}                               # the files of the last run, and that run


def _project(files):
    out = {}
    for name, v in files.items():
        if name.endswith(".json"):
            out[name] = v.encode("utf-8")
            try:                         # laid out as the command lays them out, so that the file is the same file
                out[name] = pretty(load(out[name], name))
            except Problem:
                pass                     # (the package says what is wrong with it, in its own order)
        else:
            try:
                out[name] = bytes.fromhex(v)
            except ValueError:
                raise Problem("project.hex", "bytes are pairs of hexadecimal digits, as 4A 41", field="project.initial_data") from None
    return Project(out)


def _plain(files):
    return {n: v.decode("utf-8") if n.endswith(".json") else v.hex(" ").upper() for n, v in files.items()}


def _answer(f, *args):
    try:
        return json.dumps({"ok": True, **f(*args)})
    except Problem as e:
        return json.dumps({"ok": False, "problem": e.record()})


def _run(files):
    p = _project(files)
    run = Simulator().run(p)
    _last.clear()
    _last.update(files=files, run=run)
    t = p.template
    return {"template": t.id, "files": _plain(p.files), "report": run.report(), "ticks": run.ticks, "clock_hz": p.clock_hz,
            "lines": [{"name": n, "pin": p.pins.get(n), "edges": run.edges[n]} for n in run.edges], "source": run.checked.source,
            "steps": [t.device.line(s) for s in run.transactions], "limits": list(t.limits), "about": {k: x.help for k, x in {**t.settings, **t.pins}.items()}, "title": t.title, "summary": t.summary,
            "tools": {"version": __version__, "digest": identity()["digest"]}}


def _pack(files):
    run = _last.get("run") if _last.get("files") == files else None
    p = run.checked.project if run else _project(files)
    data, run = B.pack(p, run=run)
    return {"data": base64.b64encode(data).decode(), "bytes": len(data), "peer": run.record["status"]}


def _open(data):
    files, manifest = B.read(base64.b64decode(data))
    p = B.project_in(files, manifest)
    return {"template": p.template.id, "files": _plain(p.files), "same_tools": manifest["tools"] == identity()["digest"],
            "version": manifest["escapement"]}


def new(template):
    return json.dumps({"ok": True, "template": template, "files": _plain(Project.new(template).files)})


def run(files):
    return _answer(_run, json.loads(files))


def pack(files):
    return _answer(_pack, json.loads(files))


def open_(data):
    return _answer(_open, data)


__all__ = ["new", "open_", "pack", "run"]
