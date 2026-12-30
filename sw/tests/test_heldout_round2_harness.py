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

import case_scope  # noqa: E402
import fw_cases  # noqa: E402
import run_parallel  # noqa: E402


def test_the_parallel_runner_finds_the_cases_fw_cases_registers():
    """run_parallel reads the cases files without running them (it runs without sw/ on the
    path), and must find the round-2 cases fw_cases registers, no more and no fewer. Before
    the round this checked that none was registered; when the programs came in, it showed
    that the runner, matching quoted keys line by line, also took the parameter names of a
    case written over several lines for cases."""
    assert run_parallel.round2_cases() == fw_cases.ROUND2_CASES
    assert all(n in fw_cases.FIRMWARE_CASES for n in fw_cases.ROUND2_CASES)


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
        _forget(["r2_demo"])
    assert fw_cases.FIRMWARE_CASES == before


def _forget(names):
    for n in names:
        fw_cases.FIRMWARE_CASES.pop(n, None)
        fw_cases.FW_EQU.pop(n, None)
        if n in fw_cases.ROUND2_CASES:
            fw_cases.ROUND2_CASES.remove(n)
    fw_cases.ROUND2_MODULES[:] = [m for m in fw_cases.ROUND2_MODULES
                                  if not m.__name__ == "heldout_round2_demo"]


THREE_CASES_FILE = '''PROGRAM = "demo.asm"


def _factory():
    import fw_cases
    return fw_cases.case_dht22()


CASES = {
    "r2_a": ({"CLK_KHZ": 4000,
              "MIN_MS": 6}, 90_000, _factory),
    "r2_b": ({"CLK_KHZ": 4000, "MIN_MS": 6}, 90_000, _factory),
    "r2_c": ({"CLK_KHZ": 4000, "MIN_MS": 6}, 90_000, _factory),
}
'''


def test_cosim_cases_leaves_round2_out_or_shards_it(tmp_path, monkeypatch):
    """CI's verification job runs COSIM_CASES=main: no round-2 case. Its round-2 job runs
    COSIM_CASES=round2 with COSIM_SHARD=K/N: every N-th round-2 case from the K-th, the
    parallel runner choosing the same ones, and the shards together every case once. A
    parameter name on a line of its own is not a case."""
    d = tmp_path / "heldout" / "round2" / "cases"
    d.mkdir(parents=True)
    (tmp_path / "firmware").mkdir()
    (tmp_path / "firmware" / "demo.asm").write_text("; demo\n")
    (d / "demo.py").write_text(THREE_CASES_FILE)
    assert run_parallel.round2_cases(tmp_path) == ["r2_a", "r2_b", "r2_c"]
    before = dict(fw_cases.FIRMWARE_CASES)
    got = []
    try:
        monkeypatch.setenv("COSIM_CASES", "main")
        fw_cases._round2_cases(tmp_path)
        assert fw_cases.FIRMWARE_CASES == before
        monkeypatch.setenv("COSIM_CASES", "round2")
        for k in (1, 2):
            monkeypatch.setenv("COSIM_SHARD", f"{k}/2")
            n0 = len(fw_cases.ROUND2_CASES)
            fw_cases._round2_cases(tmp_path)
            mine = fw_cases.ROUND2_CASES[n0:]
            assert mine == case_scope.shard(run_parallel.round2_cases(tmp_path))
            got += mine
            _forget(mine)
        assert got == ["r2_a", "r2_c", "r2_b"]
        for env, val in (("COSIM_CASES", "some"), ("COSIM_SHARD", "3/2")):    # the controls
            monkeypatch.setenv("COSIM_CASES", "round2")
            monkeypatch.setenv(env, val)
            with pytest.raises(ValueError, match=env):
                fw_cases._round2_cases(tmp_path)
    finally:
        _forget(["r2_a", "r2_b", "r2_c"])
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
    assert H.busiest({"A": [0, 1, 0, 1, 0, 1, 0]}) == ("A", 0, 3, 4)   # edges at 1..6: the middle pulse
    burst = [0, 1] * 4
    lv = burst + [0] * 500 + burst + [0]                 # the middle is the idle between two messages
    bank, pin, a, b = H.busiest({"A": lv, "B": [0, 1, 0]})
    assert (bank, pin, b - a) == ("A", 0, 1)              # a bit is flipped, not the idle
    assert H.busiest({"A": [1] * 9, "B": [0, 8] * 4})[:2] == ("B", 3)
    assert H.busiest({"A": [0, 1, 0], "B": []}) is None


def test_a_flip_reaches_the_half_tick_view():
    class Inner:
        bus, history = 0xFF, []

        def __call__(self, t, *a):
            return 0xFF

        def half(self, t, before, during):
            return before
    f = H.Flip(Inner(), 0, 2, 3)
    got = [(f(t, 0, 0), f.half(t, 0xFF, f(t, 0, 0))) for t in range(4)]
    assert got == [(0xFF, 0xFF), (0xFF, 0xFF), (0xFE, 0xFE), (0xFF, 0xFF)]
    assert H.Scaled(Inner(), 2, 1).half is None


def test_a_misspelt_parameter_is_not_the_default_build():
    r = H.check_cert("dht22.asm", [{"CLK_KHZ": 25000, "CLOK": 1}])
    assert not r["ok"] and "no parameter CLOK" in r["builds"][0]["error"]


def test_a_case_run_on_another_image_is_certified_too(monkeypatch):
    p = H.ROUND1["dht22"]
    monkeypatch.setitem(fw_cases.FW_EQU, "dht22", {"CLK_KHZ": 25000})
    builds = [{"CLK_KHZ": 25000}, {"CLK_KHZ": 50000}]
    assert [b.get("case") for b in H.check_cert(p["program"], builds, cases=["dht22"])["builds"]] == [None, None]
    r = H.check_cert(p["program"], builds[1:], cases=["dht22"])
    assert [b.get("case") for b in r["builds"]] == [None, "dht22"] and r["ok"]
    monkeypatch.setitem(fw_cases.FW_EQU, "dht22", {"CLOK": 1})
    assert not H.check_cert(p["program"], builds[1:], cases=["dht22"])["ok"]


def test_nothing_to_check_is_no_pass():
    assert not H.check_cert("dht22.asm", [])["ok"]
    assert not H.check_iss([])["ok"] and not H.check_judges([])["ok"]


def test_an_exception_is_the_cases_error(monkeypatch):
    def broken():
        raise RuntimeError("no board")
    monkeypatch.setitem(fw_cases.FIRMWARE_CASES, "dht22", ("dht22.asm", 100, broken))
    r = H.check_iss(["dht22"])
    row = r["cases"][0]
    assert not r["ok"] and "no board" in row["errors"][0]
    assert not row["flip"]["caught"] and not row["clock"]["half_speed"]["caught"]   # not a catch


def test_a_round1_program_passes_and_its_controls_are_caught():
    p = H.ROUND1["dht22"]
    res = H.check("dht22", dict(p, judges=[]), write=False)
    assert res["ok"], H.summary(res)
    row = res["iss"]["cases"][0]
    assert row["flip"]["caught"] and row["clock"]["half_speed"]["caught"] and row["clock"]["double_speed"]["caught"]
    want = [H.build(p["program"], equ).used_words for equ in p["builds"]]
    assert [b["words"] for b in res["cert"]["builds"] if "case" not in b] == want and min(want) > 0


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


@pytest.mark.skipif(not (H.REPO / ".git").exists(), reason="the copies are made from a commit: this is no git checkout")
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


def _iss_host(case):
    """The case on the ISS: its host after the run, and a fresh twin from the same factory."""
    from esciss import Machine
    from esciss.machine import no_board_b
    fw, ticks, factory = fw_cases.FIRMWARE_CASES[case]
    board, host, _check, *bb = factory()
    m = Machine(fw_cases.fw_image(case, fw, REPO / "firmware"), board=board,
                board_b=bb[0] if bb else no_board_b, half=getattr(board, "half", None))
    host.machine = m
    m.run(ticks, stop_when_idle=False)
    return host, factory()[1]


def test_a_host_that_derives_results_from_its_reads_gets_them_from_the_rtls_words():
    """The RTL run records the words its host twin pops but never runs the twin's step, so a
    host that builds its results in step (SMBus's driver, ISO 7816's reader) had none on the
    RTL: every SMBus case failed its RTL check with the two runs equal word for word.
    Replay.rebuild runs the twin's step over the words it popped; the results are then the
    ISS's. The control: one word read differently gives different results."""
    iss, twin = _iss_host("smbus_4mhz")
    assert iss.results and twin.REBUILD
    twin.received = {k: list(v) for k, v in iss.received.items()}
    twin.rebuild()
    assert twin.results == iss.results
    assert twin.received == iss.received and twin.machine is None
    _, other = _iss_host("smbus_4mhz")
    words = {k: list(v) for k, v in iss.received.items()}
    k = next(k for k, v in words.items() if v)
    i = max(j for j, w in enumerate(words[k]) if w == 0x99)   # the byte read_byte read (the
    words[k][i] ^= 0x01                                         # first 0x99 is write_byte's echo)
    other.received = words
    other.rebuild()
    assert other.results != iss.results


def test_a_twin_that_follows_records_the_pushes_it_replays():
    """SSI's check counts the host's pushes (`log`), which the host records in its step: on
    the RTL, where the step does not run, its twin saw '9 replies to 0 requests' with the two
    runs equal. Replay.follow now makes the twin's record the schedule it replays, and SSI's
    check passes on a twin given the ISS's reads. The control: the same twin with one reply
    missing fails."""
    from esciss import Machine
    fw, ticks, factory = fw_cases.FIRMWARE_CASES["ssi_sync_4mhz"]
    board, iss, check, *_ = factory()
    m = Machine(fw_cases.fw_image("ssi_sync_4mhz", fw, REPO / "firmware"), board=board)
    iss.machine = m
    m.run(ticks, stop_when_idle=False)
    assert check(board, iss) == []
    twin = factory()[1]
    twin.follow(iss)
    assert twin.log == sorted(iss.log) and twin.log
    twin.received = {k: list(v) for k, v in iss.received.items()}
    assert check(board, twin) == []
    k = next(k for k, v in twin.received.items() if v)
    twin.received[k].pop()                                   # the control: a reply missing
    assert check(board, twin) != []
