"""Which sources a run on the page comes from.

`revision()` gives a hash over everything that decides what a run shows (the simulator, the assembler, the device
models, the playground's modules, the programs and the instruction table) and the commit, if those files are as
committed. runs.py writes it into each stopped run and pybundle.py beside the Python bundle. The page names it under
the figures and says so when a run and the tools in the browser are from different sources.
"""
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PARTS = ["sw/escasm", "sw/esciss", "sw/escert", "sw/eschost", "sw/escmodels", "sw/escproof", "sw/escgen", "sw/esccontract", "sw/escapement", "site/py", "firmware", "isa/isa.yaml"]
KINDS = {".py", ".asm", ".json", ".txt"}          # with those in folders of their own, as sw/escapement/devices


def _commit():
    def git(*a):
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    try:
        return None if git("status", "--porcelain", "--", *PARTS) else git("rev-parse", "HEAD")
    except (OSError, subprocess.CalledProcessError):     # a source export has no git
        return None


def revision() -> dict:
    h = hashlib.sha256()
    for part in PARTS:
        at = ROOT / part
        found = [f for f in at.rglob("*") if f.suffix in KINDS and "__pycache__" not in f.parts] if at.is_dir() else [at]
        for name, f in sorted((f.relative_to(ROOT).as_posix(), f) for f in found):
            text = f.read_bytes().replace(b"\r\n", b"\n")
            h.update(f"{name} {len(text)}\n".encode() + text)
    return {"sources": h.hexdigest()[:12], "commit": _commit()}


if __name__ == "__main__":
    print(json.dumps(revision()))
