"""A small chip's Verilog, as an Escapement program that does the same on the pins."""

from __future__ import annotations

import gzip
import json
import tempfile
from pathlib import Path

import yaml

from .build import Program, compile_chip, fastest, image_of
from .netlist import Chip, Unsupported, read_chip, run_yosys

__all__ = ["Chip", "Program", "Unsupported", "compile_chip", "fastest", "image_of", "keep", "load", "read_chip", "refresh"]


def _spec(folder: Path) -> dict:
    return yaml.safe_load((folder / "chip.yaml").read_text(encoding="utf-8"))


def load(folder: Path) -> Chip:
    """The chip of a folder, from its kept netlist."""
    folder = Path(folder)
    with gzip.open(folder / "netlist.json.gz", "rt", encoding="utf-8") as f:
        return read_chip(json.load(f), _spec(folder), folder.name)


def refresh(folder: Path, yosys: str) -> None:
    """Read the Verilog with Yosys and keep what it says."""
    folder = Path(folder).resolve()
    with tempfile.TemporaryDirectory() as t:
        keep(folder, run_yosys(folder, _spec(folder), Path(t) / "netlist.json", yosys))


def keep(folder: Path, data: dict) -> None:
    """Write netlist.json.gz."""
    for m in data["modules"].values():                  # of the attributes only the power-on values are read
        for part in ("cells", "netnames", "memories"):
            for x in m.get(part, {}).values():
                a = x.pop("attributes", {})
                if part == "netnames" and "init" in a:
                    x["attributes"] = {"init": a["init"]}
    blob = json.dumps({"creator": data["creator"], "modules": data["modules"]}, separators=(",", ":"), sort_keys=True)
    (Path(folder) / "netlist.json.gz").write_bytes(gzip.compress(blob.encode(), mtime=0))
