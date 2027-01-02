"""A project: what the user decided, in a folder or in memory. What is made from it is never kept here."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from . import _ready  # noqa: F401
from .catalog import template
from .problems import Problem
from .reading import LIMIT, fields, load, text, whole

SCHEMA = 1
FILE = "project.json"


class Project:
    """`files` are the user's files by name. Everything else is read from them, and refused if it is not exactly right."""

    def __init__(self, files, name="project"):
        self.files, self.name = {k: bytes(v) for k, v in files.items()}, name
        if FILE not in self.files:
            raise Problem("project.missing-file", "not there", field=FILE)
        raw = load(self.files[FILE], FILE)
        whole(raw.get("schema"), "project.schema") if "schema" in raw else fields(raw, "project", ["schema"])
        if raw["schema"] != SCHEMA:
            raise Problem("project.schema", "another version of the format", field="project.schema", expected=SCHEMA,
                          actual=raw["schema"], next="use the version of escapement that wrote it")
        t = self.template = template(text(raw.get("template", ""), "project.template"))
        fields(raw, "project", ["schema", "template", "clock_hz", "pins", "settings", "scenario",
                                *(["initial_data"] if t.data else []), *(["definition"] if t.definition else [])])
        self.clock_hz = self._clock(raw["clock_hz"])
        self.pins = self._pins(raw["pins"])
        fields(raw["settings"], "project.settings", list(t.settings))
        self.settings = {k: whole(raw["settings"][k], f"project.settings.{k}", s.lo, s.hi, s.one_of)
                         for k, s in t.settings.items()}
        self.scenario_file = text(raw["scenario"], "project.scenario")
        self.data_file = text(raw["initial_data"], "project.initial_data") if t.data else None
        self.definition_file = text(raw["definition"], "project.definition") if t.definition else None
        self.raw = raw
        if len(set(self.mine)) != len(self.mine):
            raise Problem("project.same-file", "two of the project's files have one name", field="project.scenario")
        self.data = self._data()
        self.definition = t.definition.parse(load(self._file(self.definition_file, "project.definition"), self.definition_file), self) if t.definition else None
        self.scenario = t.device.parse(load(self._file(self.scenario_file, "project.scenario"), self.scenario_file), self)

    @property
    def mine(self):
        """The names of the project's own files."""
        return [f for f in (FILE, self.scenario_file, self.data_file, self.definition_file) if f]

    def _clock(self, hz):
        lo, hi, _ = self.template.clock
        whole(hz, "project.clock_hz", lo, hi)
        if hz % 1000:
            raise Problem("project.clock", "the programs take whole kilohertz", field="project.clock_hz", actual=f"{hz:,}",
                          expected=f"a multiple of 1,000, as {round(hz, -3):,}")
        return hz

    def _pins(self, pins):
        known, used = self.template.pins, {}
        fields(pins, "project.pins", list(known))
        for k, spec in known.items():
            p = whole(pins[k], f"project.pins.{k}")
            if p not in spec.allowed:
                raise Problem("project.pin", "this pin cannot do it", field=f"project.pins.{k}", actual=p,
                              expected="one of " + ", ".join(map(str, spec.allowed)))
            if p in used:
                raise Problem("project.pin-conflict", f"pin {p} is already `{used[p]}`", field=f"project.pins.{k}")
            used[p] = k
        return {k: pins[k] for k in known}

    def _file(self, name, where):
        if name not in self.files:
            raise Problem("project.missing-file", "no such file in the project", field=where, actual=name)
        return self.files[name]

    def _data(self):
        """The initial data, filled up to the template's size."""
        if not self.template.data:
            return None
        size, fill = self.template.data
        data = self._file(self.data_file, "project.initial_data")
        if len(data) > size:
            raise Problem("project.too-large", "more than the device holds", field="project.initial_data",
                          expected=f"at most {size} bytes", actual=f"{len(data)} bytes")
        return data + bytes([fill]) * (size - len(data))

    @property
    def digest(self):
        """One SHA-256 over the decisions, not over how the files are laid out."""
        body = {"project": {k: v for k, v in self.raw.items() if k not in ("scenario", "initial_data", "definition")},
                "scenario": load(self.files[self.scenario_file], self.scenario_file),
                "data": self.data.hex() if self.data is not None else None,
                **({"definition": load(self.files[self.definition_file], self.definition_file)} if self.definition_file else {})}
        return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    # ---- from and to a folder

    @classmethod
    def open(cls, path):
        """Read a project folder. The files it names have to be in it."""
        root = Path(path)
        if not root.is_dir():
            raise Problem("project.missing", "no such folder", field=str(path), next="esc new uart-send " + str(path))
        main = cls._read(root, FILE, FILE)
        raw, files = load(main, FILE), {FILE: main}
        for key in ("scenario", "initial_data", "definition"):
            if isinstance(raw.get(key), str):
                files[raw[key]] = cls._read(root, raw[key], f"project.{key}")
        return cls(files, name=root.resolve().name)

    @staticmethod
    def _read(root, name, where):
        plain_name(name, where)
        path = root / name
        try:
            if path.is_symlink() or not path.is_file():
                raise Problem("project.missing-file", "no such file in the project", field=where, actual=name)
            if path.stat().st_size > LIMIT:
                raise Problem("project.too-large", f"larger than {LIMIT:,} bytes", field=where)
            return path.read_bytes()
        except OSError as e:
            raise Problem("project.unreadable", e.strerror or str(e), field=where, actual=name) from None

    @classmethod
    def new(cls, template_id, name="project"):
        """A working project of this template."""
        t = template(template_id, "template")
        raw = {"schema": SCHEMA, "template": t.id, "clock_hz": t.clock[2], "pins": {k: p.default for k, p in t.pins.items()},
               "settings": {k: s.default for k, s in t.settings.items()}}
        scenario, data = t.device.sample(t)
        if t.data:
            raw["initial_data"] = "contents.bin"
        if t.definition:
            raw["definition"] = t.definition.file
        raw["scenario"] = "peer.json"
        files = {FILE: pretty(raw), "peer.json": pretty(scenario)}
        if t.data:
            files["contents.bin"] = data
        if t.definition:
            files[t.definition.file] = pretty(t.definition.sample())
        return cls(files, name)

    def changed(self, and_peer=False, **values):
        """A copy with some settings, pins or the clock changed, as `address=0x52`. The other end stays as it was, unless
        `and_peer` points it at the chip as it is now. What the scenario expects is never touched."""
        raw = json.loads(json.dumps(self.raw))
        for k, v in values.items():
            place = raw if k == "clock_hz" else next((raw[g] for g in ("settings", "pins") if k in raw[g]), None)
            if place is None:
                raise Problem("project.unknown-field", "no such value", field=k,
                              expected="one of " + ", ".join(["clock_hz", *raw["pins"], *raw["settings"]]))
            place[k] = v
        files = {**self.files, FILE: pretty(raw)}
        new = Project(files, self.name)
        if and_peer:
            peer = self.template.device.follow(load(self.files[self.scenario_file], self.scenario_file), new.settings)
            new = Project({**files, self.scenario_file: pretty(peer)}, self.name)
        return new

    def save(self, path):
        """Write the files over those of the project at `path`, which has to be of the same template."""
        root, there = Path(path), Project.open(path)
        if there.template.id != self.template.id:
            raise Problem("project.exists", "another template's project is there", field=str(path))
        for name, data in self.files.items():
            plain_name(name, "project")
            if there.files.get(name) != data:            # whole or not at all
                (root / f"{name}.new").write_bytes(data)
                os.replace(root / f"{name}.new", root / name)

    def write(self, path):
        """Write the files into a new or empty folder."""
        root = Path(path)
        if root.exists() and (not root.is_dir() or any(root.iterdir())):
            raise Problem("project.exists", "there is something there already", field=str(path), next="choose another name")
        root.mkdir(parents=True, exist_ok=True)
        for name, data in self.files.items():
            (root / name).write_bytes(data)
        return root

    # ---- what can be done with it

    def check(self):
        """Build the image and check the timing of every context. Nothing is taken from an earlier check."""
        from .build import check
        return check(self)


def plain_name(name, where):
    """A file's own name, without a folder."""
    bad = name in ("", ".", "..") or any(c in name for c in '/\\:*?"<>|') or any(ord(c) < 32 for c in name)
    if bad or name != name.strip() or name.endswith(".") or len(name) > 100:
        raise Problem("project.file-name", "has to be the name of a file in the project's folder", field=where, actual=repr(name))


def pretty(obj):
    """JSON with short lists and objects on one line."""
    def put(v, pad):
        flat = json.dumps(v, ensure_ascii=False)
        if not isinstance(v, (dict, list)) or len(flat) <= 100 - len(pad) and pad:
            return flat
        deeper = pad + "  "
        if isinstance(v, dict):
            return "{\n" + ",\n".join(f"{deeper}{json.dumps(k)}: {put(x, deeper)}" for k, x in v.items()) + f"\n{pad}}}"
        return "[\n" + ",\n".join(deeper + put(x, deeper) for x in v) + f"\n{pad}]"
    return (put(obj, "") + "\n").encode("utf-8")
