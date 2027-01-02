"""A project in one file, and the test of such a file. `export` packs the user's files, the program made from them, the
sources it was made of, its certificate and what the other end saw. `verify` believes none of it: it makes the image again
with the tools at hand, checks it again, and runs the scenario again. Nothing in a bundle is executed.

The hashes show that a bundle is whole. They do not show who made it: whoever changes a file can also write a new
manifest, and then it is another project, which has to stand for itself."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import zipfile
import zlib
from pathlib import Path

from . import _ready  # noqa: F401
from ._home import ROOT, firmware, identity
from .build import check, outdated
from .problems import Problem
from .project import FILE, Project, plain_name
from .reading import fields, load
from .scenarios import Simulator

import escproof  # noqa: E402

FORMAT, SCHEMA = "escapement-bundle", 1
ENTRIES, ENTRY_BYTES, TOTAL_BYTES = 24, 1024 * 1024, 4 * 1024 * 1024
DATE = (1980, 1, 1, 0, 0, 0)
MADE = ("made/program.asm", "made/image.json", "made/certificate.json", "made/result.json")
NAMES = re.compile(r"manifest\.json|README\.txt|project/[^/\\:]+|made/[a-z]+\.(asm|json)|sources/isa/isa\.yaml|sources/firmware/[a-z0-9_]+\.asm")
README = """{title}, an Escapement project.

project/   the settings, the data and the other end's steps: all that the rest is made from
made/      the program, its image, its certificate if it has one, and the result of the run
sources/   the library's program and the instruction table (Apache-2.0, https://github.com/parthDOOM/escapement)

  esc verify FILE.esc            make and check everything again, and run the steps again
  esc import FILE.esc FOLDER     the project as a folder, to change it

{kind}"""
WHOLE = "The hashes in manifest.json show that the file is whole, not who made it.\n"
PART = "This file leaves out the initial data and everything that would show it, so it cannot be verified.\n"


def _json(obj):
    return (json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _made(checked, run):
    """What follows from the project, and from nothing else: no time, no folder, no name of a person or a machine."""
    record = {**run.report()}
    record["project"] = {k: v for k, v in record["project"].items() if k != "name"}
    out = {"made/program.asm": checked.source.encode("utf-8"), "made/image.json": (checked.image.to_json() + "\n").encode(),
           "made/result.json": _json(record)}
    if checked.admission["status"] == "ADMITTED":
        out["made/certificate.json"] = _json(escproof.certify(checked.image, checked.project.clock_hz))
    return out


def _sources(project):
    name = project.template.firmware
    isa = {"sources/isa/isa.yaml": (ROOT / "isa" / "isa.yaml").read_bytes()}
    return isa | ({f"sources/firmware/{name}": firmware(name).read_bytes()} if name else {})


def pack(project, without_data=False, run=None):
    """The bytes of a bundle, and the run that is in it. The same project gives the same bytes. A project whose other end
    sees something else than expected can be packed too: a failure to keep. `run` is a run of this very project, if there has just been one."""
    if run is None or run.checked.project is not project or run.checked.digest != project.digest:
        run = Simulator().run(project)
    files = {"README.txt": README.format(title=project.template.title, kind=PART if without_data else WHOLE).encode()}
    if without_data:
        files |= {f"project/{FILE}": project.files[FILE], **_sources(project)}
    else:
        files |= {f"project/{k}": project.files[k] for k in project.mine} | _made(run.checked, run) | _sources(project)
    manifest = {"format": FORMAT, "schema": SCHEMA, "complete": not without_data, "template": project.template.id,
                "escapement": run.checked.made_with["escapement"], "tools": identity()["digest"],
                "files": {k: {"sha256": _sha(v), "bytes": len(v)} for k, v in sorted(files.items())}}
    return archive({"manifest.json": _json(manifest), **files}), run


def archive(files):
    """A zip with one date, one order and no compression, so that every system writes the same bytes."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(files, key=lambda n: (n != "manifest.json", n)):
            info = zipfile.ZipInfo(name, DATE)
            info.create_system, info.external_attr = 3, 0o100644 << 16
            z.writestr(info, files[name])
    return out.getvalue()


def _bad(message, field=None, **kw):
    return Problem("bundle.malformed", message, field=field, **kw)


def read(source):
    """{name: bytes} and the manifest, from a path or bytes. Every limit is checked before anything is unpacked, and
    nothing is written anywhere."""
    if not isinstance(source, bytes):
        try:
            if os.path.getsize(source) > TOTAL_BYTES:
                raise _bad(f"larger than {TOTAL_BYTES:,} bytes", field=str(source))
            source = Path(source).read_bytes()
        except OSError as e:
            raise Problem("project.unreadable", e.strerror or str(e), field=str(source)) from None
    try:
        with zipfile.ZipFile(io.BytesIO(source)) as z:
            infos = z.infolist()
            if len(infos) > ENTRIES:
                raise _bad(f"more than {ENTRIES} files")
            seen = set()
            for i in infos:
                if not NAMES.fullmatch(i.filename) or i.filename != i.orig_filename:
                    raise _bad("a file that does not belong in a bundle", field=repr(i.orig_filename))
                if i.filename.casefold() in seen:
                    raise _bad("a name that is there twice", field=i.filename)
                seen.add(i.filename.casefold())
                mode = i.external_attr >> 16
                if stat.S_IFMT(mode) not in (0, stat.S_IFREG) or i.flag_bits & 1 or i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise _bad("not a plain file", field=i.filename)
                if i.file_size > ENTRY_BYTES:
                    raise _bad(f"larger than {ENTRY_BYTES:,} bytes", field=i.filename)
            if sum(i.file_size for i in infos) > TOTAL_BYTES:
                raise _bad(f"more than {TOTAL_BYTES:,} bytes in all")
            files = {}
            for i in infos:
                with z.open(i) as f:
                    files[i.filename] = f.read(i.file_size + 1)
                if len(files[i.filename]) != i.file_size:
                    raise _bad("longer than it says", field=i.filename)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, EOFError, RuntimeError, ValueError, OSError, zlib.error) as e:
        raise _bad(f"not a zip that can be read: {e}") from None
    return files, _manifest(files)


def _manifest(files):
    if "manifest.json" not in files:
        raise _bad("it has no manifest.json")
    m = load(files["manifest.json"], "manifest.json")
    if m.get("format") != FORMAT:
        raise _bad("another kind of file", field="manifest.format", expected=FORMAT, actual=m.get("format"))
    if m.get("schema") != SCHEMA:
        raise Problem("bundle.schema", "another version of the format", field="manifest.schema", expected=SCHEMA, actual=m.get("schema"),
                      next="use the version of escapement that wrote it")
    fields(m, "manifest", ["format", "schema", "complete", "template", "escapement", "tools", "files"])
    listed = m["files"]
    if not isinstance(listed, dict) or not isinstance(m["complete"], bool):
        raise _bad("the manifest has the wrong types")
    for name in sorted(listed.keys() | files.keys() - {"manifest.json"}):
        if name not in files:
            raise Problem("bundle.damaged", "listed, but not there", field=name)
        if name not in listed:
            raise Problem("bundle.damaged", "there, but not listed", field=name)
        if listed[name] != {"sha256": _sha(files[name]), "bytes": len(files[name])}:
            raise Problem("bundle.damaged", "its contents are not those that the manifest names", field=name)
    return m


def project_in(files, manifest):
    """The project, read as a folder would be."""
    mine = {n.removeprefix("project/"): v for n, v in files.items() if n.startswith("project/")}
    for n in mine:
        plain_name(n, f"project/{n}")
    if not manifest["complete"]:
        raise Problem("bundle.without-data", "this file was made without its data, so there is nothing to run",
                      next="ask for the data, or for a file made with it")
    p = Project(mine)
    extra = mine.keys() - set(p.mine)
    if extra:
        raise _bad("a file that the project does not name", field=f"project/{sorted(extra)[0]}")
    return p


def unpack(source, folder):
    """Write the project in a bundle into a new folder. It is checked anew before it is used."""
    files, manifest = read(source)
    p = project_in(files, manifest)
    return p.write(folder)


def verify(source):
    """Everything again, in order, each step named. A Problem at the first that does not hold, or the steps and the run."""
    files, manifest = read(source)
    steps = ["the file is whole, and has nothing in it that does not belong"]
    project = project_in(files, manifest)
    for name in MADE[:2] + MADE[3:]:
        if name not in files:
            raise _bad("missing", field=name)
    said = load(files["made/result.json"], "made/result.json", fractions=True)
    if manifest["tools"] != identity()["digest"]:
        raise Problem("bundle.other-tools", "made with other tools, so its results cannot be compared with these", field="manifest.tools",
                      expected=identity()["digest"][:16], actual=str(manifest["tools"])[:16],
                      next=f"verify it with escapement {manifest['escapement']}, or import the project and check it anew")
    steps.append(f"made with these tools, {identity()['digest'][:16]}")
    checked = check(project)
    gone = outdated(said, checked)
    if gone:
        name, then, now = gone[0]
        raise Problem("bundle.stale", "the results in it are of something else: " + ", ".join(n for n, *_ in gone), field=name, expected=now,
                      actual=then, next="import the project, check it and export it again")
    checked.require_checked()
    run = Simulator().run(project, checked)
    now = {**_made(checked, run), **_sources(project)}
    for name in sorted(k for k in files.keys() | now.keys() if not k.startswith(("project/", "manifest", "README"))):
        if name == "made/result.json":
            continue
        if files.get(name) != now.get(name):
            raise Problem("bundle.stale", "not what this project gives", field=name, next="import the project and export it again")
    steps.append(f"the image made again is the same, {checked.build['image_sha256'][:16]} at {project.clock_hz:,} Hz")
    steps.append("timing CHECKED again")
    if "made/certificate.json" in files:
        try:
            escproof.admit(checked.image, json.loads(files["made/certificate.json"]), project.clock_hz)
        except escproof.Rejected as e:
            raise Problem("bundle.stale", "its certificate is not accepted", field="made/certificate.json", actual=str(e)) from None
        steps.append("its certificate admitted again")
    if files["made/result.json"] != now["made/result.json"]:
        raise Problem("bundle.stale", "the run again gives another result", field="made/result.json", expected=run.record["status"],
                      actual=said.get("peer", {}).get("status") if isinstance(said.get("peer"), dict) else None)
    steps.append(f"the other end saw the same again: {run.record['status']}, {len(run.transactions)} of {run.record['steps_planned']} steps")
    return steps, run
