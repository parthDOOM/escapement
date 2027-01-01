"""Write checkers/NAME.json, the hashes of a checker, of what it uses and of each case: python .../hashes.py NAME

The random exchanges are not in it: they take their seed from the hand-in, which comes later."""
import hashlib
import importlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "judges")]


def sha(data):
    return hashlib.sha256(data).hexdigest()


name = sys.argv[1]
j = importlib.import_module(name)
files = {"checker": HERE / f"{name}.py", "seeds": HERE / "seeds.py", "bench": HERE.parents[1] / "judges" / "bench.py"}
out = {"checker": name, "sha256": {k: sha(p.read_bytes()) for k, p in files.items()},
       "cases": {c: sha(j.plan(c).encode()) for c in j.CASES if not c.startswith("random ")}}
(HERE / f"{name}.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
print(len(out["cases"]), "cases")
