"""The harness of held-out round 2 (heldout/round2/harness.py), checked on programs of round 1
before any round-2 program exists. Each check must pass a good hand-in and each control must
fail: one bit wrong on the wire and the clock off by two, both caught by the case's check; a
hand-in that breaks the protocol caught by the simulator check; a late one refused by the
certificate. A cases file joins the co-simulation only once its program is in firmware/,
and the parallel runner finds the same cases; the stripped copies hold only what each
session may read."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "cosim"))
_spec = importlib.util.spec_from_file_location("round2_harness", REPO / "heldout" / "round2" / "harness.py")
H = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(H)

import fw_cases  # noqa: E402
import run_parallel  # noqa: E402


def test_no_round2_case_is_registered_before_the_round():
    assert run_parallel.round2_cases() == []
    assert not [n for n in fw_cases.FIRMWARE_CASES if fw_cases.FIRMWARE_CASES[n][2].__module__.startswith("heldout_round2")]


CASES_FILE = '''PROGRAM = "{prog}"


def _factory():
    import fw_cases
    return fw_cases.case_dht22()


CASES = {{
    "r2_demo": ({{"CLK_KHZ": 4000, "MIN_MS": 6}}, 90_000, _factory),
}}
'''


def test_a_cases_file_joins_once_its_program_exists(tmp_path):
    d = tmp_path / "heldout" / "round2" / "cases"
    d.mkdir(parents=True)
    (tmp_path / "firmware").mkdir()
    (d / "demo.py").write_text(CASES_FILE.format(prog="demo.asm"))
    before = dict(fw_cases.FIRMWARE_CASES)
    try:
        fw_cases._round2_cases(tmp_path)               # no program yet: nothing joins
        assert fw_cases.FIRMWARE_CASES == before
        assert run_parallel.round2_cases(tmp_path) == []
        (tmp_path / "firmware" / "demo.asm").write_text("; demo\n")
        fw_cases._round2_cases(tmp_path)
        assert fw_cases.FIRMWARE_CASES["r2_demo"][:2] == ("demo.asm", 90_000)
        assert fw_cases.FW_EQU["r2_demo"] == {"CLK_KHZ": 4000, "MIN_MS": 6}
        assert run_parallel.round2_cases(tmp_path) == ["r2_demo"]
        with pytest.raises(ValueError, match="already a case"):     # the control: no overwrite
            fw_cases._round2_cases(tmp_path)
    finally:
        fw_cases.FIRMWARE_CASES.pop("r2_demo", None)
        fw_cases.FW_EQU.pop("r2_demo", None)
    assert fw_cases.FIRMWARE_CASES == before


def test_the_wrappers():
    seen = []

    class Inner:
        pullups, bus, record = 0xFF, 0xFF, True

        def __init__(self):
            self.history = []

        def __call__(self, t, out, oe):
            seen.append(t)
            self.history.append(0xFF)
            return 0xFF
    s = H.Scaled(Inner(), 2, 1)
    s(0, 0, 0), s(1, 0, 0)
    assert seen == [0, 1, 2, 3]                        # half speed: the devices step twice a tick
    seen.clear()
    s = H.Scaled(Inner(), 1, 2)
    assert [s(t, 0, 0) for t in range(4)] == [0xFF] * 4 and seen == [0, 1]
    inner = Inner()
    f = H.Flip(inner, 3, 5, 7)
    assert [f(t, 0, 0) for t in range(8)] == [0xFF] * 5 + [0xF7] * 2 + [0xFF]
    assert inner.history[5:7] == [0xF7, 0xF7]
    assert H.busiest([0, 1, 0, 1, 0, 1, 0]) == (0, 4, 5)   # edges at 1..6: the middle pulse


def test_a_round1_program_passes_and_its_controls_are_caught():
    p = H.ROUND1["dht22"]
    res = H.check("dht22", dict(p, judges=[]), write=False)
    assert res["ok"], H.summary(res)
    row = res["iss"]["cases"][0]
    assert row["flip"]["caught"] and row["clock"]["half_speed"]["caught"] and row["clock"]["double_speed"]["caught"]
    want = [H.build(p["program"], equ).used_words for equ in p["builds"]]
    assert [b["words"] for b in res["cert"]["builds"]] == want and min(want) > 0


def test_a_broken_hand_in_fails():
    name, patch = H.BROKEN
    src = (H.FW / H.ROUND1[name]["program"]).read_text()
    for a, b in patch:
        src = src.replace(a, b)
    broken = H.build(H.ROUND1[name]["program"], fw_cases.FW_EQU[name], src=src)
    r = H.check_iss(H.ROUND1[name]["cases"], image_for=lambda case: broken)
    assert not r["ok"] and any("request to send" in e for e in r["cases"][0]["errors"])


def test_a_late_hand_in_is_refused():
    prog, a, b = H.LATE
    src = (H.FW / prog).read_text()
    assert src.count(a) == 1
    assert H.check_cert(prog, [{}])["ok"]
    late = H.check_cert(prog, [{}], src=src.replace(a, b))
    assert not late["ok"] and late["builds"][0]["certs"][0]["status"] == "REFUTED"


def test_the_stripped_copies(tmp_path):
    files = H.copy("model", "demo", tmp_path / "m", record=False)
    assert "sw/escmodels/dht22.py" in files and "sw/escmodels/board.py" in files
    assert not [f for f in files if f.startswith(("firmware/", "sw/tests/", "test/cosim/", "docs/"))]
    assert (tmp_path / "m" / "COPY-MANIFEST.txt").read_text().count("\n") == len(files) + 1
    with pytest.raises(SystemExit, match="sheets/demo.md"):   # the firmware session needs its sheet
        H.copy("firmware", "demo", tmp_path / "f", record=False)
    sheet = H.HERE / "sheets" / "selftest_demo.md"
    made = not sheet.parent.exists()
    sheet.parent.mkdir(exist_ok=True)
    sheet.write_text("# demo sheet\n")
    try:
        files = H.copy("firmware", "selftest_demo", tmp_path / "f", record=False)
    finally:
        sheet.unlink()
        if made:
            sheet.parent.rmdir()
    assert "sw/escasm/asm.py" in files and "isa/isa.yaml" in files
    assert "heldout/round2/sheets/selftest_demo.md" in files
    assert not [f for f in files if f.startswith(("firmware/", "sw/tests/", "test/", "heldout/RESULTS", "fpga/"))
                and f != "test/requirements.txt"]
    assert [f for f in files if f.startswith("sw/escmodels/")] == [
        "sw/escmodels/__init__.py", "sw/escmodels/board.py", "sw/escmodels/host.py"]
    # the copy's own toolchain runs on its own: a round-1 program assembles and is CHECKED
    import subprocess
    (tmp_path / "f" / "firmware").mkdir()
    (tmp_path / "f" / "firmware" / "dht22.asm").write_bytes((H.FW / "dht22.asm").read_bytes())
    env = {k: v for k, v in __import__("os").environ.items() if k != "PYTHONPATH"}
    sw = tmp_path / "f" / "sw"
    for cmd in (["escasm", "../firmware/dht22.asm", "-o", str(tmp_path / "dht22.json")],
                ["escert", "../firmware/dht22.asm"]):
        r = subprocess.run([sys.executable, "-m", *cmd], cwd=sw, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
    assert "CHECKED" in r.stdout
    r = subprocess.run([sys.executable, "-c", "import escmodels, esciss; escmodels.HostScript([])"],
                       cwd=sw, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    init = (tmp_path / "f" / "sw" / "escmodels" / "__init__.py").read_text()
    assert "Board" in init and "Dht22" not in init
