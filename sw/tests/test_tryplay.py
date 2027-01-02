"""The site's "Try a peripheral" (site/py/tryplay.py), in the file layout and with the YAML module that the browser has."""
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from escapement import TEMPLATES, Project, identity
from escapement import bundle as B

REPO = Path(__file__).resolve().parents[2]
ASK = "import sys; import tryplay; f = getattr(tryplay, sys.argv[1]); sys.stdout.write(f(sys.stdin.read()))"


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    """Python as the page's worker sets it up: only the files of the bundle, and no PyYAML."""
    root = tmp_path_factory.mktemp("esc")
    code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import pybundle as P, pathlib; P.PUB = pathlib.Path(sys.argv[2]); P.bundle()")
    subprocess.run([sys.executable, "-c", code, str(REPO / "site" / "tools"), str(root / "pub")], check=True)
    for name, text in json.loads((root / "pub" / "py" / "bundle.json").read_text(encoding="utf-8")).items():
        out = root / "esc" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(text.encode("utf-8"))
    at = root / "esc"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(str(at / p) for p in ("shim", "sw", "site/py")), "PYTHONUTF8": "1"}      # as Pyodide

    def ask(name, text):
        r = subprocess.run([sys.executable, "-c", ASK, name], input=text, capture_output=True, text=True, encoding="utf-8", env=env, cwd=at)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)
    ask.env, ask.at = env, at
    return ask


def files(browser, template="i2c-eeprom", **edits):
    out = browser("new", template)["files"]
    for name, (a, b) in edits.items():
        name = name.replace("_", ".")
        assert a in out[name]
        out[name] = out[name].replace(a, b)
    return out


def test_it_has_no_pyyaml_and_the_same_tools(browser):
    code = "import yaml, escapement, json; print(json.dumps([yaml.__file__, escapement.identity()['digest']]))"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=browser.env, cwd=browser.at)
    where, digest = json.loads(r.stdout)
    assert Path(where).parent.name == "shim" and digest == identity()["digest"]


@pytest.mark.parametrize("template", list(TEMPLATES))
def test_its_file_is_the_command_s_file_to_the_byte(browser, template):
    first = files(browser, template)
    first = {k: json.dumps(json.loads(v)) if k.endswith(".json") else v.lower().replace(" ", "") for k, v in first.items()}   # as a page may write them
    r = browser("pack", json.dumps(first))
    assert r["ok"] and base64.b64decode(r["data"]) == B.pack(Project.new(template))[0]


def test_a_moved_target_is_reported_as_the_command_reports_it(browser):
    r = browser("run", json.dumps(files(browser, project_json=('"address": 81', '"address": 82'))))
    here = Project.new("i2c-eeprom").changed(address=0x52)
    from escapement import Simulator
    there = Simulator().run(here).report()
    assert r["ok"] and {**r["report"], "project": {**r["report"]["project"], "name": here.name}} == json.loads(json.dumps(there))
    m = r["report"]["peer"]["first_mismatch"]
    assert (m["step"], m["expected"], m["actual"]) == (2, "A", "N") and "0x52" in m["next"]


@pytest.mark.parametrize("edit, code", [
    ({"project_json": ('"address": 81', '"address": "0x51"')}, "project.type"), ({"contents_bin": ("4A", "4")}, "project.hex"),
    ({"project_json": ('"address": 81', '"address": 130')}, "project.out-of-range"), ({"peer_json": ('"schema": 1,', "")}, "project.missing-field"),
    ({"project_json": ("{", "")}, "project.syntax")])
def test_what_is_not_right_comes_back_with_its_name(browser, edit, code):
    r = browser("run", json.dumps(files(browser, **edit)))
    assert not r["ok"] and r["problem"]["code"] == code


def test_a_name_given_twice_in_a_definition_is_refused_here_too(browser):
    r = browser("run", json.dumps(files(browser, "own-signal", table_json=('"pins":', '"name": "another", "pins":'))))
    assert not r["ok"] and r["problem"]["code"] == "project.duplicate-field"


def test_a_file_from_the_command_opens_and_a_damaged_one_does_not(browser):
    data = B.pack(Project.new("i2c-eeprom").changed(and_peer=True, address=0x60))[0]
    r = browser("open_", base64.b64encode(data).decode())
    assert r["ok"] and r["same_tools"] and '"address": 96' in r["files"]["project.json"] and r["files"]["contents.bin"].endswith("4A 41 4E 45")
    r = browser("open_", base64.b64encode(data[:-50]).decode())
    assert not r["ok"] and r["problem"]["code"] == "bundle.malformed"
    assert browser("open_", "")["problem"]["code"] == "bundle.malformed"
