"""Package what the browser needs to run the real toolchain, and the data the page reads.

    python site/tools/pybundle.py

Writes, under site/public/ (all generated, git-ignored):
  py/bundle.json  sw/ packages, the playground modules, firmware sources, the ISA
                  table and the sample recordings (base64), as {path: text} laid out as
                  in the repository, for the worker to write into Pyodide's file system
  py/revision.json  which sources those are (revision.py)
  pyodide/        the Pyodide runtime, copied from node_modules (self-hosted)
  paper/          the paper, so that the page's link opens it in the browser
  data/isa.json   the instruction table for the explorer: isa/isa.yaml (encodings)
                  joined with the tables in docs/02-ISA.md (what each one does)

Pyodide has no PyYAML without a download, so the bundle has a small yaml module of its own.
It reads JSON, which is YAML, and knows the one other text there is, isa.yaml, by its
contents, with what PyYAML made of it here. isa.yaml itself is in the bundle as it is,
because the package `escapement` names the files it works with by their hashes.
"""
import base64
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

from revision import revision

SITE = Path(__file__).resolve().parents[1]
ROOT = SITE.parent
PUB = SITE / "public"
PACKAGES = ["escasm", "esciss", "escert", "eschost", "escmodels", "escgen", "esclearn", "esctape", "escproof", "esccontract", "escapement"]
SKIP_FW = {"westminster.asm", "seven_seg.asm"}
SHIM = '''"""PyYAML's place in the browser (site/tools/pybundle.py)."""
import json

TABLE, PARSED = {table!r}, {parsed!r}


def safe_load(s):
    return json.loads(PARSED if s == TABLE else s)
'''
RUNTIME = ["pyodide.mjs", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip",
           "pyodide-lock.json"]


def bundle():
    isa = yaml.safe_load((ROOT / "isa" / "isa.yaml").read_text(encoding="utf-8"))
    files = {}
    for pkg in PACKAGES:
        for f in sorted((ROOT / "sw" / pkg).rglob("*.py")):
            files[f.relative_to(ROOT).as_posix()] = f.read_text(encoding="utf-8")
    for name in ("packaged.txt", "i2c-contract.json"):
        files[f"sw/escapement/{name}"] = (ROOT / "sw" / "escapement" / name).read_text(encoding="utf-8")
    for f in sorted((SITE / "py").glob("*.py")):
        files[f"site/py/{f.name}"] = f.read_text(encoding="utf-8")
    sys.path[:0] = [str(ROOT / "sw"), str(SITE / "py")]
    import learnplay
    for s in learnplay.SAMPLES:
        data = (learnplay.DATA / s["file"]).read_bytes()
        files[f"sw/tests/data/sigrok/{s['file']}.b64"] = base64.b64encode(data).decode()
    for f in sorted((ROOT / "firmware").glob("*.asm")):
        if f.name not in SKIP_FW:
            files[f"firmware/{f.name}"] = f.read_text(encoding="utf-8")
    table = (ROOT / "isa" / "isa.yaml").read_text(encoding="utf-8")
    files["isa/isa.yaml"] = table
    files["shim/yaml.py"] = SHIM.format(table=table, parsed=json.dumps(isa))
    (PUB / "py").mkdir(parents=True, exist_ok=True)
    text = json.dumps(files, separators=(",", ":"))
    (PUB / "py" / "bundle.json").write_text(text, encoding="utf-8")
    (PUB / "py" / "revision.json").write_text(json.dumps(revision()), encoding="utf-8")
    return len(text)


def runtime():
    src = SITE / "node_modules" / "pyodide"
    dst = PUB / "pyodide"
    dst.mkdir(parents=True, exist_ok=True)
    for name in RUNTIME:
        shutil.copy2(src / name, dst / name)


def paper():
    (PUB / "paper").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "paper" / "escapement.pdf", PUB / "paper" / "escapement.pdf")


def isa_table():
    sys.path.insert(0, str(ROOT / "sw"))
    from escasm.asm import SYNTAX
    isa = yaml.safe_load((ROOT / "isa" / "isa.yaml").read_text(encoding="utf-8"))
    doc = (ROOT / "docs" / "02-ISA.md").read_text(encoding="utf-8")
    rows, group = {}, None
    for line in doc.splitlines():
        if line.startswith("### "):
            group = line[4:].strip()
            continue
        # an opcode, a range ("19 to 1C", or with a dash) or a list ("0A / 0B")
        m = re.match(r"^\| ([0-9A-F]{2}(?:\s*(?:[–/-]|to)\s*[0-9A-F]{2})*) \|(.*)\|\s*$", line)
        if not m or group is None:
            continue
        cells = [c.strip() for c in m.group(2).split("|")]
        ops = m.group(1)
        if re.search(r"[–-]|to", ops):
            a, b = re.split(r"\s*(?:[–-]|to)\s*", ops)
            codes = range(int(a, 16), int(b, 16) + 1)
        else:
            codes = [int(x, 16) for x in re.split(r"\s*/\s*", ops)]
        for c in codes:
            if c in rows:
                raise SystemExit(f"duplicate opcode {c:02X} in docs/02-ISA.md")
            rows[c] = {"group": group,
                       "effect": cells[2] if len(cells) > 2 else "",
                       "flags": cells[3] if len(cells) > 3 else ""}
    out = []
    for name, spec in isa["opcodes"].items():
        op = int(spec["op"])
        r = rows.get(op, {})
        out.append({"name": name, "op": op, "format": spec["format"],
                    "wait": bool(spec.get("wait_class", False)),
                    "fields": isa["formats"][spec["format"]] or {},
                    "group": r.get("group", "Other"),
                    "syntax": (name + " " + ", ".join(SYNTAX[spec["format"]])).strip(),
                    "operands": SYNTAX[spec["format"]],
                    "effect": r.get("effect", ""), "flags": r.get("flags", "")})
    missing = [o["name"] for o in out if not o["effect"]]
    if missing:
        raise SystemExit(f"no description in docs/02-ISA.md for {', '.join(missing)}")
    (PUB / "data").mkdir(parents=True, exist_ok=True)
    (PUB / "data" / "isa.json").write_text(json.dumps(
        {"version": isa["version"], "opcodes": sorted(out, key=lambda o: o["op"]),
         "fault_causes": isa["fault_causes"], "admit_subcodes": isa["admit_subcodes"]},
        separators=(",", ":")))
    return len(out)


if __name__ == "__main__":
    n = bundle()
    runtime()
    paper()
    k = isa_table()
    print(f"bundle {n // 1024} KiB, runtime copied, {k} opcodes")
