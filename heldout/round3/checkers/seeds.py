"""Where a checker's 20 random exchanges come from: the drawn number and the hash of the hand-in (the round's README).

ROUND3_HANDIN names a later hand-in, such as adb-2. Before there is a hand-in, the controls of a checker use a seed of
their own, and no program is scored with it."""
import hashlib
import json
import os
from pathlib import Path

ROUND = Path(__file__).resolve().parents[1]


def seed(name):
    name = os.environ.get("ROUND3_HANDIN") or name
    p = ROUND / "handins" / f"{name}.json"
    if not p.exists():
        return f"controls of {name}"
    randomness = json.loads((ROUND / "pulse.json").read_text(encoding="utf-8"))["randomness"]
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashlib.sha256(f"escapement-eval-v1\n{randomness}\n{name}\n{h}".encode()).hexdigest()
