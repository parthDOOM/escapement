"""Where the assembler, the checkers, the simulator and the programs are.

In a checkout they are the repository's own `sw/`, `firmware/` and `isa/`. An installed package carries copies of the
files that packaged.txt lists, in the same layout under `_tools/`, with their SHA-256 in `_built.json`. An installed
package never looks outside itself: a file that is missing there is an error, whatever lies next to it."""
from __future__ import annotations

import hashlib
import json
import sys
from functools import lru_cache
from pathlib import Path

from .problems import Problem

HERE = Path(__file__).resolve().parent
TOOLS = ("escasm", "escert", "eschost", "esciss", "escmodels", "escproof", "escgen", "esccontract")


def _damaged(what):
    return Problem("install.damaged", f"this installation is incomplete: {what}", next="install the package again")


def _root():
    if (HERE / "_built.json").exists() or (HERE / "_tools").exists():
        return HERE / "_tools", True
    repo = HERE.parents[1]
    if HERE.parent.name == "sw" and (HERE / "packaged.txt").is_file() and (repo / "firmware").is_dir():
        return repo, False
    raise _damaged("its tools are missing")


ROOT, INSTALLED = _root()


def listed():
    """The repository paths that belong to the package, from packaged.txt."""
    lines = (HERE / "packaged.txt").read_text(encoding="utf-8").splitlines()
    return [x.strip() for x in lines if x.strip() and not x.startswith("#")]


@lru_cache(maxsize=None)
def identity():
    """{"digest", "files"}: the SHA-256 of every file the package works with, and one over all of them. The same sources
    give the same digest in a checkout and in an installed package."""
    files = {}
    for name in listed():
        try:
            files[name] = hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
        except OSError:
            raise _damaged(f"{name} is missing") from None
    if INSTALLED:
        try:
            built = json.loads((HERE / "_built.json").read_text(encoding="utf-8"))["files"]
        except (OSError, ValueError, KeyError):
            raise _damaged("_built.json cannot be read") from None
        for name in sorted(built.keys() | files.keys()):
            if built.get(name) != files.get(name):
                raise _damaged(f"{name} is not the file that was packaged")
    body = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    return {"digest": hashlib.sha256(body).hexdigest(), "files": files}


def use_tools():
    """Put the tools first on the import path, and refuse any that came from somewhere else."""
    sw = str(ROOT / "sw")
    if sw not in sys.path[:1]:
        sys.path.insert(0, sw)
    for name in TOOLS:
        try:
            module = __import__(name)
        except ModuleNotFoundError as e:
            if e.name == "yaml":
                raise Problem("install.dependency", "PyYAML is not installed", next="pip install PyYAML") from None
            raise _damaged(f"{e.name} cannot be imported") from None
        except FileNotFoundError as e:
            raise _damaged(f"{Path(str(e.filename)).name} is missing") from None
        if not Path(module.__file__).resolve().is_relative_to((ROOT / "sw").resolve()):
            raise Problem("install.mixed", f"`{name}` was already imported from {module.__file__}",
                          next="start Python without the other copy on its path")


def firmware(name):
    """The path of a packaged program."""
    path = ROOT / "firmware" / name
    if f"firmware/{name}" not in listed() or not path.is_file():
        raise _damaged(f"firmware/{name} is missing")
    return path
