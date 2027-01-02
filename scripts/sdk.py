"""The installable package `escapement`: what goes into it, its build, and a trial in an empty environment.

    python scripts/sdk.py list [--check]            write sw/escapement/packaged.txt, or only compare it
    python scripts/sdk.py table [--check]           write the templates' table into docs/36-PROJECTS.md, or only compare it
    python scripts/sdk.py guide [--check]           write docs/37-TEMPLATES.md from runs of every template, or only compare it
    python scripts/sdk.py build OUT                 a source distribution, and a wheel made from it alone
    python scripts/sdk.py try WHEEL [--python EXE]  install it where nothing else is, and use it from a folder with an
                                                    awkward name: what has to work works, what has to fail fails

`build` works on copies and leaves nothing in the repository."""
from __future__ import annotations

import argparse
import ast
import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIST = REPO / "sw" / "escapement" / "packaged.txt"
HEAD = "# The files of the repository that an installed package carries, one a line. Written by scripts/sdk.py list\n"
TOOLS = ("escasm", "escert", "esciss", "escmodels", "escproof", "escgen", "esccontract")
HOST = ("sw/eschost/__init__.py", "sw/eschost/protocol.py")          # of this folder, only what the package uses
OWN = ("LICENSE", "pyproject.toml", "setup.py")
EPOCH = "1767225600"                     # one date in every archive, so that a build can be repeated to the byte


def wanted():
    """The instruction table, the templates' programs and the tools' modules."""
    sys.path.insert(0, str(REPO / "sw"))
    from escapement.catalog import TEMPLATES
    files = ["isa/isa.yaml", *sorted({f"firmware/{t.firmware}" for t in TEMPLATES.values() if t.firmware})]
    for tool in TOOLS:
        files += sorted(p.relative_to(REPO).as_posix() for p in (REPO / "sw" / tool).glob("*.py"))
    return [*files, *HOST]


def list_(a):
    text = HEAD + "".join(f + "\n" for f in wanted())
    if a.check:
        same = LIST.read_text(encoding="utf-8") == text
        print("packaged.txt is right" if same else "packaged.txt is out of date: python scripts/sdk.py list")
        return not same
    LIST.write_bytes(text.encode())
    print(f"{LIST.relative_to(REPO)}: {len(wanted())} files")
    return 0


def table(a):
    """Between its two marks in the page."""
    sys.path.insert(0, str(REPO / "sw"))
    from escapement.listing import markdown
    page, (begin, end) = REPO / "docs" / "36-PROJECTS.md", ("<!-- templates: scripts/sdk.py table -->\n", "<!-- end of templates -->")
    text = page.read_text(encoding="utf-8")
    new = text[:text.index(begin) + len(begin)] + markdown() + text[text.index(end):]
    if a.check:
        print("the table is right" if new == text else "the table is out of date: python scripts/sdk.py table")
        return new != text
    page.write_bytes(new.encode())
    return 0


def guide(a):
    sys.path.insert(0, str(REPO / "sw"))
    from escapement.listing import guide as text
    page = REPO / "docs" / "37-TEMPLATES.md"
    if a.check:
        same = page.read_text(encoding="utf-8") == text()
        print("the guide is right" if same else "the guide is out of date: python scripts/sdk.py guide")
        return not same
    page.write_bytes(text().encode())
    return 0


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(*cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}: exit {r.returncode}\n{r.stdout[-3000:]}{r.stderr[-3000:]}")
    return r


def package_files():
    return [p.relative_to(REPO).as_posix() for p in sorted((REPO / "sw" / "escapement").rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts]


def build(a):
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    listed = [x for x in LIST.read_text(encoding="utf-8").splitlines() if x and not x.startswith("#")]
    env = {**os.environ, "SOURCE_DATE_EPOCH": EPOCH}
    with tempfile.TemporaryDirectory() as tmp:
        tree, unpacked = Path(tmp) / "tree", Path(tmp) / "sdist"
        for name in [*OWN, *listed, *package_files()]:
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / name, tree / name)
        backend = "import sys; import setuptools.build_meta as b; print(getattr(b, sys.argv[1])(sys.argv[2]))"
        source = out / run(sys.executable, "-c", backend, "build_sdist", out, cwd=tree, env=env).stdout.split()[-1]
        with tarfile.open(source) as t:
            names = t.getnames()
            if any(n.startswith(("/", "..")) or "/../" in n for n in names):
                sys.exit("the source distribution has a path outside itself")
            t.extractall(unpacked)
        same_bytes(source, unpacked)
        (root,) = unpacked.iterdir()
        wheel = out / run(sys.executable, "-c", backend, "build_wheel", out, cwd=root, env=env).stdout.split()[-1]
    problems = contents(wheel, listed)
    print(f"{source.name}  {sha(source)}\n{wheel.name}  {sha(wheel)}")
    for p in problems:
        print(p)
    return bool(problems)


def same_bytes(source, folder):
    """Write the archive again with one date and owner and in one order. (Setuptools does this for a wheel alone.)"""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as t:
        for p in sorted(x for x in folder.rglob("*") if x.is_file()):
            info = tarfile.TarInfo(p.relative_to(folder).as_posix())
            info.size, info.mtime, info.mode = p.stat().st_size, int(EPOCH), 0o644
            t.addfile(info, io.BytesIO(p.read_bytes()))
    with open(source, "wb") as f, gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=int(EPOCH)) as z:
        z.write(raw.getvalue())


def contents(wheel, listed):
    """What is in the wheel against what should be: the package, the listed files byte for byte, its metadata."""
    with zipfile.ZipFile(wheel) as z:
        names = set(z.namelist())
        info = {n for n in names if ".dist-info/" in n}
        want = {n.removeprefix("sw/"): REPO / n for n in package_files()}
        want |= {f"escapement/_tools/{n}": REPO / n for n in listed}
        out = [f"missing: {n}" for n in sorted(want.keys() - names)]
        out += [f"not on the list: {n}" for n in sorted(names - info - want.keys() - {"escapement/_built.json"})]
        out += [f"another content: {n}" for n in sorted(want.keys() & names) if z.read(n) != want[n].read_bytes()]
        if not any(n.endswith("LICENSE") for n in info):
            out.append("no licence")
    return out


class Trial:
    """Steps in a clean environment. Each says what it did; the first surprise ends it."""

    def __init__(self, wheel, python, keep):
        self.home = Path(tempfile.mkdtemp(prefix="escapement trial é "))
        self.keep, self.log = keep, []
        self.env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "PYTHONUTF8", "VIRTUAL_ENV")}
        if python:
            run(python, "-m", "venv", self.home / "venv")
        else:
            venv.create(self.home / "venv", with_pip=True)
        scripts = self.home / "venv" / ("Scripts" if os.name == "nt" else "bin")
        self.python, self.esc = scripts / ("python.exe" if os.name == "nt" else "python"), scripts / ("esc.exe" if os.name == "nt" else "esc")
        run(self.python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", wheel, env=self.env, cwd=self.home)
        self.work = self.home / "my work ü"
        self.work.mkdir()

    def step(self, what, cmd, status=0, says=(), never=()):
        r = subprocess.run([str(c) for c in cmd], cwd=self.work, env=self.env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        text = r.stdout + r.stderr
        ok = r.returncode == status and all(s in text for s in says) and not any(s in text for s in ("Traceback", *never))
        self.log.append(ok)
        print(f"{'ok  ' if ok else 'FAIL'} {what}: exit {r.returncode}")
        if not ok:
            print(f"     wanted exit {status} and {says}\n{text}")
        return r.stdout

    def package(self):
        return Path(ast.literal_eval(run(self.python, "-c", "import escapement; print(ascii(escapement.__path__[0]))",
                                         env=self.env, cwd=self.work).stdout))


def try_(a):
    t = Trial(a.wheel.resolve(), a.python, a.keep)
    esc, module = [t.esc], [t.python, "-m", "escapement"]
    print(f"{run(t.python, '--version').stdout.strip()} on {sys.platform}, in {t.home}")
    seen = t.step("its version", [*esc, "--version"], says=("installed", "instruction set"))
    here = run(sys.executable, "-m", "escapement", "--version", cwd=REPO / "sw").stdout
    same = seen.split("(")[0] == here.split("(")[0]
    print(f"{'ok  ' if same else 'FAIL'} the same tools as the checkout's: {seen.split('tools ')[-1].split()[0]}")
    t.log.append(same)
    t.step("the same, as a module", [*module, "--version"], says=("installed",))
    t.step("the templates", [*esc, "list"], says=("uart-send",))
    t.step("a new project", [*esc, "new", "uart-send", "my uart é"], says=("project.json",))
    t.step("its first run", [*esc, "simulate", "my uart é"], says=("CHECKED", "ADMITTED", "PASS", "received 48 69 21", "received 00 FF 80 A5"))
    record = json.loads(t.step("the record", [*module, "simulate", "my uart é", "--json"]))
    fields = [record[k]["status"] for k in ("build", "timing", "admission", "peer", "hardware", "replacement")]
    t.log.append(fields == ["BUILT", "CHECKED", "ADMITTED", "PASS", "NOT_RUN", "NOT_ASSESSED"])
    print(f"{'ok  ' if t.log[-1] else 'FAIL'} {fields}, image {record['build']['image_sha256'][:16]}")
    peer = t.work / "my uart é" / "peer.json"
    peer.write_text(peer.read_text(encoding="utf-8").replace('"expect": "48 69 21"', '"expect": "48 69 20"'), encoding="utf-8")
    t.step("a wrong expected byte, on the same CHECKED image", [*esc, "simulate", "my uart é"], 1,
           ("CHECKED", "FAIL", "step 1, byte 3", "expected 20", "found    21"))
    t.step("an EEPROM", [*esc, "new", "i2c-eeprom", "eeprom"], says=("contents.bin",))
    t.step("its first run", [*esc, "simulate", "eeprom"], says=("CHECKED", "ADMITTED", "PASS", "0x51 read 4 at 16: A A A, 4A 41 4E 45"))
    t.step("in one file", [*esc, "export", "eeprom", "--out", "eeprom.esc"], says=("PASS",))
    print(f"     sha256 {sha(t.work / 'eeprom.esc')}")
    t.step("the file, made and run again", [*esc, "verify", "eeprom.esc"], says=("is the same", "CHECKED again", "same again: PASS"))
    t.step("as a folder again", [*esc, "import", "eeprom.esc", "from the file"])
    damaged = bytearray((t.work / "eeprom.esc").read_bytes())
    damaged[damaged.index(b"JANE")] ^= 1
    (t.work / "damaged.esc").write_bytes(damaged)
    t.step("one changed byte in it", [*esc, "verify", "damaged.esc"], 2, ("bundle.",))
    for other in a.bundle or ():
        t.step(f"a file from elsewhere, {other.name}", [*esc, "verify", other.resolve()], says=("same again: PASS",))
    t.step("its address changed, and not the bus's", [*esc, "set", "eeprom", "address=0x52"])
    t.step("the old address finds nobody", [*esc, "simulate", "eeprom"], 1, ("CHECKED", "step 2, acknowledgement 1", "expected A", "found    N"))
    t.step("the bus's as well", [*esc, "set", "eeprom", "--and-peer"])
    (t.work / "eeprom" / "contents.bin").write_bytes(b"\0" * 16 + b"NEWS")
    t.step("new contents, and the old ones expected", [*esc, "simulate", "eeprom"], 1, ("step 2, byte 1", "expected 4A", "found    4E"))
    for of in ("uart-receive", "midi-send", "spi-memory", "i2c-controller", "ir-receive", "led-chain", "logic-analyser", "i2c-monitor", "own-signal", "i2c-contract"):
        t.step(f"{of}, new", [*esc, "new", of, of])
        t.step("  its first run", [*esc, "simulate", of], says=("CHECKED", "PASS"))
    t.step("an image as a C header", [*esc, "header", "i2c-contract", "--name", "bus", "--out", "bus.h"], says=("esc_load",))
    t.step("one that is not admitted", [*esc, "header", "logic-analyser", "--out", "no.h"], 3, ("admission.refused", "CAPT"))
    t.step("a board's wiring", [*esc, "board", "tang-primer-25k"], says=("ui_in[0] CS_n", "J4 top row, column 6"))
    (t.work / "chip.fs").write_bytes(b"an image of one's own")
    t.step("a board whose image nobody knows", [*esc, "board", "tang-primer-25k", "--loaded", "chip.fs", "--record", "board.json"], 3, ("target.unknown-image",))
    for version in ("4.0", "4.1"):
        t.step(f"the record of one that holds {version}", [*esc, "board", "tang-primer-25k", "--loaded", "chip.fs", "--record", f"{version}.json", "--is", version])
    to = ["--port", "none", "--yes", "--board"]
    t.step("a board with another design", [*esc, "deploy", "my uart é", *to, "4.1.json"], 3, ("target.mismatch", "expected Escapement 4.0"))
    t.step("a bus that this board's controller is too slow for", [*esc, "deploy", "eeprom", *to, "4.0.json"], 3, ("target.mode", "expected standard"))
    t.step("a board, without what talks to its port", [*esc, "deploy", "my uart é", *to, "4.0.json"], 4, ("install.dependency", "escapement-sdk[board]"))
    t.step("an unknown template", [*esc, "new", "toaster", "x"], 2, ("toaster", "uart-send"))
    t.step("no such project", [*esc, "check", "nothing here"], 2, ("nothing here",))
    # A file taken out of the installation is missed, also when a whole checkout is the folder one stands in
    victim, t.work = t.package() / "_tools" / "firmware" / "uart_tx_gen.asm", REPO
    kept = victim.read_bytes()
    victim.unlink()
    t.step("a missing file, from inside a checkout", [*esc, "simulate", peer.parent], 4, ("install.damaged", "uart_tx_gen.asm"))
    victim.write_bytes(kept.replace(b"ADDT  16 ", b"ADDT  17 "))
    t.step("a changed file", [*esc, "simulate", peer.parent], 4, ("install.damaged", "not the file that was packaged"))
    victim.write_bytes(kept)
    shutil.rmtree(t.package() / "_tools")
    t.step("no tools at all", [*esc, "simulate", peer.parent], 4, ("install.damaged",))
    good = all(t.log) and len(t.log) == 53 + len(a.bundle or ())
    print(f"{'PASS' if good else 'FAIL'}: {sum(t.log)} of {len(t.log)} as they have to be")
    if t.keep:
        print(f"kept: {t.home}")
    else:
        shutil.rmtree(t.home, ignore_errors=True)
    return not good


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="do", required=True)
    p = sub.add_parser("list")
    p.add_argument("--check", action="store_true")
    p = sub.add_parser("table")
    p.add_argument("--check", action="store_true")
    p = sub.add_parser("guide")
    p.add_argument("--check", action="store_true")
    p = sub.add_parser("build")
    p.add_argument("out", type=Path)
    p = sub.add_parser("try")
    p.add_argument("wheel", type=Path)
    p.add_argument("--python", help="the interpreter of the new environment; this one if left out")
    p.add_argument("--bundle", type=Path, action="append", help="a project file made somewhere else, to verify there too")
    p.add_argument("--keep", action="store_true", help="leave the environment in place")
    a = ap.parse_args()
    return {"list": list_, "table": table, "guide": guide, "build": build, "try": try_}[a.do](a)


if __name__ == "__main__":
    sys.exit(main())
