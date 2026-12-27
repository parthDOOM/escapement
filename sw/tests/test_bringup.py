"""sw/rp2350/bringup.py under CPython: every stage on a simulated demo board.

The board is demoboard_mock.MockBoard (tt-micropython-firmware's API surface, with RP
time) and the chip is demoboard_mock.SimChip: the host interface modelled cycle by cycle
after src/escapement_host.v, the ISS as the core, and both SRAMs. A correct chip must
pass every stage; each injected fault must make the stage that is meant to catch it
FAIL, with the diagnosis that points at it. test/bringup/test_bringup_rtl.py runs the same
script against the RTL.
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sw" / "rp2350"))

import bringup  # noqa: E402
import make_bundle  # noqa: E402
from demoboard_mock import Logic, MockBoard, SimChip  # noqa: E402
from escasm import assemble  # noqa: E402

SQUARE_SRC = """
.equ HALF, 12500
.entry 0, start
""" + "".join(f".own {i}, 0\n" for i in range(8)) + """
start:
    ADDT  64
    EMIT  0xFF, 0x55, 0xFF
loop:
    ADDT  HALF
    EMIT  0xFF, 0xAA, 0xFF
    ADDT  HALF
    EMIT  0xFF, 0x55, 0xFF
    JMP   loop
"""
GETP_SRC = """
.entry 0, start
start:
    GETP  r0
    JMP   start
"""
BSQUARE_SRC = ".bank 0\n" + SQUARE_SRC.replace(
    "".join(f".own {i}, 0\n" for i in range(8)), "".join(f".own {i}, 0\n" for i in range(5))
).replace("0xFF, 0x55, 0xFF", "0x1F, 0x15, 0x1F").replace("0xFF, 0xAA, 0xFF", "0x1F, 0x0A, 0x1F")


@pytest.fixture(scope="module")
def bundles(tmp_path_factory):
    d = tmp_path_factory.mktemp("bundles")
    make_bundle.REPLAY_TICKS = 40_000         # the bench's 1,000,000, shortened for the simulator
    for fw in sorted((ROOT / "firmware").glob("*.asm")):
        if fw.name not in make_bundle.SKIP:
            (d / (fw.stem + ".json")).write_text(json.dumps(make_bundle.bundle(fw)))
    return d


def subset(src, tmp_path, names, edit=None):
    d = tmp_path / "subset"
    d.mkdir(exist_ok=True)
    for n in names:
        b = json.loads((src / n).read_text())
        if edit:
            edit(b)
        (d / n).write_text(json.dumps(b))
    return d


def run_on(chip, bundle_dir, *, stages=None, optional=False, quick=True, keep_going=False,
           proof=None, fast=True, **board_kw):
    board = MockBoard(chip, **board_kw)
    lines = []
    ok = bringup.run(bundles=str(bundle_dir), stages=stages, optional=optional, quick=quick,
                     keep_going=keep_going, io=board.io(bringup), out=lines.append,
                     proof=proof, fast=fast)
    return ok, bringup.LAST.results, "\n".join(lines)


def test_stage4_programs_are_the_assembled_sources():
    for src, words, cfg in ((SQUARE_SRC, bringup.SQUARE, bringup.SQUARE_CFG),
                            (GETP_SRC, bringup.GETP, bringup.GETP_CFG),
                            (BSQUARE_SRC, bringup.BSQUARE, bringup.BSQUARE_CFG),
                            (".bank 0\n" + GETP_SRC, bringup.GETP, bringup.GETP_B_CFG)):
        im = assemble(src)
        assert im.words[:len(words)] == words and not any(im.words[len(words):])
        assert (im.ctx_enable_mask, im.entry_pcs_packed, im.pin_owned_mask,
                im.pin_owner_packed, im.pin_od_mask, im.ctx_bank_mask)[:len(cfg)] == cfg
        assert len(cfg) == 5 or cfg[5] == im.ctx_bank_mask
    assert assemble(SQUARE_SRC).symbols.get("HALF", bringup.SQUARE_HALF) == bringup.SQUARE_HALF
    storm = """.entry 0, s
s:  MOVI  r2, 0x10
loop:
    STT   r1, r2, 0
    LDT   r3, r2, 1
    JMP   loop
"""
    la = f""".equ logic_analyzer.STREAM, 1
.equ logic_analyzer.MASK, 0x01
.equ logic_analyzer.BASE, {bringup.STREAM_BASE}
.equ logic_analyzer.LIM, {bringup.STREAM_LIM}
.include "logic_analyzer.asm"
"""
    for im, words, cfg in ((assemble(storm), bringup.STORM, bringup.STORM_CFG),
                           (assemble(la, base_dir=ROOT / "firmware"), bringup.STREAM_LA,
                            bringup.STREAM_LA_CFG)):
        assert im.words[:len(words)] == words and not any(im.words[len(words):])
        assert (im.ctx_enable_mask, im.entry_pcs_packed, im.pin_owned_mask,
                im.pin_owner_packed, im.pin_od_mask) == cfg


def test_mock_logic_is_as_strict_as_microcotb():
    with pytest.raises(TypeError):
        Logic(1) & 1                                   # the bug escapement_demo.py had
    assert int(Logic(1)) == 1 and not Logic(0)


def test_every_bundle_has_a_prediction(bundles):
    kinds = {}
    for f in bundles.glob("*.json"):
        b = json.loads(f.read_text())
        kinds[b["name"]] = b["expect"]["kind"]
    assert kinds["uart_tx.asm"] == "halt" and kinds["i2c_ctrl.asm"] == "steady"
    # A firmware that neither halts nor settles is judged after the run (replay_check.py):
    # only those listed as such.
    assert sorted(n for n, k in kinds.items() if k == "replay") == sorted(make_bundle.NO_PREDICT), kinds


def test_correct_chip_passes_every_stage(bundles):
    chip = SimChip()
    ok, results, log = run_on(chip, bundles, optional=True, quick=False)
    assert ok, log
    assert [n for n, passed, _ in results] == [0, 1, 2, 3, 4, 5, 6], log
    assert all(passed for _, passed, _ in results), log
    n = len(list(bundles.glob("*.json")))
    r = sum(1 for f in bundles.glob("*.json") if json.loads(f.read_text())["expect"]["kind"] == "replay")
    assert r == len(make_bundle.NO_PREDICT), r
    # the replay firmware are recorded on the board and judged afterwards (replay_check.py)
    assert (f"{n - r} of {n} firmware match the model and their certificates; {r} more "
            "within their certificates, recorded for replay_check.py") in log, log
    assert not chip.contention, chip.contention[:4]    # the RP never fought the chip
    assert chip.timing_violations == 0                 # SCK phases always >= 4 clocks


FAULTS = [
    # id, chip kwargs, board kwargs, stage that must fail, words in the diagnosis
    ("not in shuttle", {}, {"in_shuttle": False}, 0, "not in this board's shuttle"),
    ("DIP switch on ui[1]", {}, {"dip_high": 0b010}, 0, "DIP switch"),
    ("PWM overridden", {}, {"pwm_report": 10_000_000}, 1, "reports 10000000 Hz"),
    ("MISO stuck high", {"miso_stuck": 1}, {}, 1, "Bits 0 differ"),
    ("uio3 held low", {"uio_ext_low": 0x08}, {}, 1, "uio pins 3 read 0"),
    ("no project clock", {"clock_dead": True}, {}, 2, "MISO is always 0"),
    ("MISO stuck low", {"miso_stuck": 0}, {}, 2, "MISO is always 0"),
    ("MOSI stuck low", {"mosi_stuck": 0}, {}, 2, "unknown command (0x99) did not set host error"),
    ("MOSI stuck high", {"mosi_stuck": 1}, {}, 2, "MOSI (ui[2]) is stuck high"),
    ("v1.0 chip", {"version": 5}, {}, 2, "protocol version 5"),
    ("v1.1 chip", {"version": 6}, {}, 2, "protocol version 6"),
    ("v1.6 chip", {"version": 8}, {}, 2, "protocol version 8"),
    ("v1.7 chip, no pages", {"version": 9}, {}, 2, "protocol version 9: an Escapement v1.7"),
    ("v3.0 chip, no span", {"version": 10}, {}, 2, "protocol version 10: an Escapement v2 or v3.0"),
    ("v3.4 chip, no understudies", {"version": 11}, {}, 2, "protocol version 11: an Escapement v3.1 to v3.4.2"),
    ("bit-bang too fast", {}, {"op_ns": 100}, 2, "one pin write takes 100 ns"),
    ("program SRAM address bit 3 stuck", {"mem_faults": {0: {"addr_stuck": (3, 0)}}}, {}, 3,
     "program SRAM page 0, address in data pattern: 128 of 256 words wrong; address bit(s) "
     "3 have no effect"),
    ("program page select bit 1 stuck at 0", {"mem_faults": {0: {"page_stuck": (1, 0)}}}, {},
     3, "program SRAM page 0, address in data pattern: 256 of 256 words wrong; it reads page "
     "2's words: page select bit(s) 1 have no effect"),
    ("tape SRAM data bit 17 stuck at 1", {"mem_faults": {1: {"data_stuck": (17, 1)}}}, {}, 3,
     "tape SRAM: data bits 17 never read 0 (stuck at 1)"),
    ("program SRAM data bits 4 and 9 shorted", {"mem_faults": {0: {"data_short": (4, 9)}}},
     {}, 3, "program SRAM page 0: data bits always equal (shorted): 4=9"),
    ("tape SRAM address lines 5 and 6 shorted", {"mem_faults": {1: {"addr_short": (5, 6)}}},
     {}, 3, "shorted address lines"),
    ("uio4 output driver dead", {"uio_out_dead": 0x10}, {}, 4,
     "Pins 4 never read 0"),
    ("chip clock at half rate", {"clock_scale": 0.5}, {}, 4, "the chip runs at 12.500 MHz"),
    ("uio2 input stuck at 0", {"uio_in_stuck": (2, 0)}, {}, 4, "Input 2 stuck at 0"),
    ("bank B output 1 stuck low", {"ob_stuck": (1, 0)}, {}, 1, "Bits 4 differ"),
    ("bank B output 1 stuck high", {"ob_stuck": (1, 1)}, {}, 4,
     "Outputs B1 (uo[4]) never read 0"),
    ("bank B input 3 stuck high", {"ib_stuck": (3, 1)}, {}, 4, "Input B3 stuck at 1"),
    ("tripwire 8 set (v2)", {"tripwire": 1 << 8}, {}, 2,
     "tripwires set after stage 2 (0x100): bit 8: S3 a commit on a restart edge"),
]


@pytest.mark.parametrize("name,chip_kw,board_kw,stage,diag", FAULTS, ids=[f[0] for f in FAULTS])
def test_fault_fails_the_right_stage(bundles, tmp_path, name, chip_kw, board_kw, stage, diag):
    small = subset(bundles, tmp_path, ["uart_tx.json"])
    ok, results, log = run_on(SimChip(**chip_kw), small, **board_kw)
    assert not ok, log
    failed = [(n, d) for n, passed, d in results if not passed]
    assert failed[0][0] == stage, log
    assert diag in failed[0][1], log
    assert all(passed for n, passed, _ in results if n < stage), log


def test_the_script_at_50_mhz(bundles, tmp_path, monkeypatch):
    """docs/16, Measuring delay and speed: bringup.F_CLK set at the REPL, the same bundles."""
    monkeypatch.setattr(bringup, "F_CLK", 50_000_000)
    chip = SimChip()
    ok, results, log = run_on(chip, subset(bundles, tmp_path, ["uart_tx.json", "i2c_ctrl.json"]), stages=(4, 5))
    assert ok and "chip clock 50.0000 MHz" in log and "2 of 2 firmware match" in log, log
    assert chip.timing_violations == 0


def test_address_fault_names_the_bit(bundles, tmp_path):
    ok, results, log = run_on(SimChip(mem_faults={0: {"addr_stuck": (3, 1)}}),
                              subset(bundles, tmp_path, ["uart_tx.json"]))
    assert "address bit(s) 3 have no effect" in results[-1][2], log


def test_execution_fault_changes_state(bundles, tmp_path):
    small = subset(bundles, tmp_path, ["uart_tx.json", "i2c_ctrl.json"])
    ok, results, log = run_on(SimChip(exec_fault="r0bit31"), small)
    n, passed, diag = results[-1]
    assert (n, passed) == (5, False), log
    assert "uart_tx.asm" in diag and "chip and model differ at the end" in log, log
    assert "ctx 0 r0 0x80" in log and ", model 0x00000000" in log, log


def test_every_register_is_compared(bundles, tmp_path):
    ok, results, log = run_on(SimChip(exec_fault="r5bit0"), subset(bundles, tmp_path, ["uart_tx.json"]), stages=(5,))
    assert not ok and "ctx 0 r5 0x00000001, model 0x00000000" in log, log


def test_the_slow_link_runs_where_the_fast_one_is_too_fast(bundles, tmp_path):
    """A board whose byte write takes 100 ns fails stage 2 (above); its port API does not."""
    chip = SimChip()
    ok, results, log = run_on(chip, subset(bundles, tmp_path, ["uart_tx.json"]), stages=(5,), fast=False, op_ns=100)
    assert ok and chip.timing_violations == 0, log


def test_digest_only_fault_is_caught(bundles, tmp_path):
    small = subset(bundles, tmp_path, ["uart_tx.json"])
    ok, results, log = run_on(SimChip(exec_fault="digest"), small)
    assert results[-1][:2] == (5, False), log
    assert "same end state, different history" in log, log


@pytest.mark.parametrize("cert, diagnostic", [
    (None, "expected a CHECKED certificate for every enabled context"),
    ([[0, "POSSIBLE", None]], "ctx 0 certificate POSSIBLE; expected CHECKED"),
    ([[1, "CHECKED", 1]], "unexpected certificate for context 1"),
    ([[0, "CHECKED", 1], [0, "CHECKED", 1]], "unexpected certificate for context 0"),
])
def test_bundle_requires_one_checked_certificate_per_enabled_context(tmp_path, cert, diagnostic):
    bundle = make_bundle.bundle(ROOT / "firmware" / "uart_tx.asm")
    bundle.pop("cert")
    if cert is not None:
        bundle["cert"] = cert
    (tmp_path / "uart_tx.json").write_text(json.dumps(bundle))
    ok, results, log = run_on(SimChip(), tmp_path)
    assert results[-1][:2] == (5, False), log
    assert "CERTIFICATE REQUIRED" in log and diagnostic in log, log
    assert "model orbit" not in log and "a bug in escert" not in log, log


def test_a_stray_file_is_named_not_a_crash(bundles, tmp_path):
    """A JSON file in the bundle folder that is not a bundle (an image from a bench
    experiment, without expect) fails stage 5 by name; the bundles after it still run."""
    d = subset(bundles, tmp_path, ["uart_tx.json", "wiegand_tx.json"])
    (d / "rxcap.json").write_text(json.dumps({"name": "rxcap", "words": [0], "tape": {}, "cfg": [1]}))
    ok, results, log = run_on(SimChip(), d)
    assert results[-1][:2] == (5, False) and "rxcap.json" in results[-1][2], log
    assert "not a bundle" in log and "wiegand_tx.asm" in log, log


def test_phases_and_folds_beside_the_bundle(bundles, tmp_path):
    """Long phase and fold lists (XY2-100's 1,204 of each) go to <name>.phases and
    <name>.folds, and the bench reads only what it needs; quadrature's are moved too
    (inline=0), to cover short files. The same chip passes; with the phase file's lines out
    of order, or one fold changed, it fails."""
    d = tmp_path / "side"
    d.mkdir()
    (d / "uart_tx.json").write_text((bundles / "uart_tx.json").read_text())
    for stem, inline in (("xy2_100", make_bundle.PHASES_INLINE), ("quadrature", 0)):
        make_bundle.write_bundle(d, stem, json.loads((bundles / (stem + ".json")).read_text()), inline)
        e = json.loads((d / (stem + ".json")).read_text())["expect"]
        assert "phases" not in e and (d / e["phases_file"]).exists()
        assert "folds" not in e and (d / e["folds_file"]).stat().st_size == 4 * e["folds_n"]
    assert len((d / "xy2_100.json").read_text()) < 4_000
    ok, results, log = run_on(SimChip(), d)
    assert ok and results[-1][:2] == (5, True), log
    good = {n: (d / n).read_bytes() for n in ("quadrature.phases", "quadrature.folds")}
    lines = good["quadrature.phases"].decode().splitlines(keepends=True)
    (d / "quadrature.phases").write_bytes("".join(lines[1:] + lines[:1]).encode())
    ok, results, log = run_on(SimChip(), d)
    assert not ok and "quadrature.asm" in results[-1][2], log
    (d / "quadrature.phases").write_bytes(good["quadrature.phases"])
    f = bytearray(good["quadrature.folds"])
    f[0] ^= 1
    (d / "quadrature.folds").write_bytes(bytes(f))
    ok, results, log = run_on(SimChip(), d)
    assert not ok and "quadrature.asm" in results[-1][2] and "not on the model orbit" in log, log


def test_stale_bundles_are_caught(bundles, tmp_path):
    def corrupt(b):
        if b["expect"]["kind"] == "halt":
            b["expect"]["digest"] ^= 1
        else:
            b["expect"]["dg0"] ^= 1
    small = subset(bundles, tmp_path, ["uart_tx.json", "can_tx.json"], corrupt)
    ok, results, log = run_on(SimChip(), small, stages=(5,))
    assert results[-1][:2] == (5, False), log
    assert "2 of 2 firmware differ" in results[-1][2], log
    assert "not on the model orbit" in log, log


def test_a_run_past_a_parked_wait_is_not_judged(bundles, tmp_path):
    """qi_rx's steady pattern holds only inside its 40 ms tWake wait, so its prediction
    carries until; the bench stops well before it and passes. A run that went past until
    (here: until moved to just after t0) fails, naming it, instead of judging the chip."""
    b = json.loads((bundles / "qi_rx.json").read_text())["expect"]
    assert b["kind"] == "steady" and b["until"] - b["t0"] > 900000, b.get("until")
    ok, results, log = run_on(SimChip(), subset(bundles, tmp_path, ["qi_rx.json"]), stages=(5,))
    assert ok, log

    def early(b):
        b["expect"]["until"] = b["expect"]["t0"] + 1
    ok, results, log = run_on(SimChip(), subset(bundles, tmp_path, ["qi_rx.json"], early), stages=(5,))
    assert results[-1][:2] == (5, False), log
    assert "past the prediction's end" in log, log


def test_sd_bundle_predicts_the_halt_after_startup(tmp_path):
    fw = ROOT / "firmware" / "sd_spi.asm"
    b = make_bundle.bundle(fw)
    assert b["expect"]["kind"] == "halt", b["expect"]
    make_bundle.write_bundle(tmp_path, fw.stem, b)
    ok, _, log = run_on(SimChip(), tmp_path, stages=(5,))
    assert ok, log


def test_chip_telemetry_is_checked_against_the_certificates(bundles, tmp_path):
    small = subset(bundles, tmp_path, ["uart_tx.json"])
    proof = tmp_path / "proof.json"
    ok, results, log = run_on(SimChip(), small, stages=(5,), proof=str(proof))
    assert ok, log
    assert "min lead 0:9 (cert 9)" in log, log     # uart_tx: the bound is met exactly
    tele = json.loads(proof.read_text())["uart_tx.asm"]
    assert tele["digest_ok"] and tele["tele"][0] >> 16 == 9, tele


def test_a_lead_counter_stuck_at_none_fails(bundles, tmp_path):
    """0xFFFF is "no event queued": a chip that shows it for a program that queued events in
    the model has a dead counter, not a certificate met."""
    small = subset(bundles, tmp_path, ["uart_tx.json"])
    ok, results, log = run_on(SimChip(exec_fault="lead"), small, stages=(5,))
    assert not ok and "ctx 0 queued no event, the model's lead is 9" in log, log


def test_a_lead_below_the_certificate_fails(bundles, tmp_path):
    def tighten(b):
        b["cert"] = [[0, "CHECKED", 10]]            # a bound the chip cannot meet: 9 < 10
    small = subset(bundles, tmp_path, ["uart_tx.json"], tighten)
    ok, results, log = run_on(SimChip(), small, stages=(5,))
    assert results[-1][:2] == (5, False), log
    assert "ctx 0 min_lead 9 below the certified 10" in log and "bug in escert" in log, log


def test_keep_going_reports_later_stages(bundles, tmp_path):
    small = subset(bundles, tmp_path, ["uart_tx.json"])
    ok, results, log = run_on(SimChip(mem_faults={1: {"data_stuck": (17, 1)}}), small,
                              keep_going=True)
    # v1.3: stage 4's streaming check stores its records in the tape, so it fails too and
    # says why; its pin checks before that still run and pass.
    assert [(n, p) for n, p, _ in results][3:] == [(3, False), (4, False), (5, False)], log
    assert "records are stored in the tape" in log, log
    assert "LOAD FAILED" in log and "tape readback differs" in log, log


def test_escapement_demo_runs_one_bundle(bundles, monkeypatch, capsys):
    import escapement_demo
    board = MockBoard(SimChip())
    monkeypatch.setattr(bringup.DemoBoardIO, "open", classmethod(lambda cls: board.io(bringup)))
    assert escapement_demo.run(str(bundles / "uart_tx.json"))
    assert "THE CHIP MATCHES THE MODEL" in capsys.readouterr().out


def test_orbit_search_matches_the_iss(bundles):
    b = json.loads((bundles / "combo_uart_i2c.json").read_text())
    e = b["expect"]
    from esciss import Machine
    from escasm import assemble_file
    m = Machine(assemble_file(ROOT / "firmware" / "combo_uart_i2c.asm"))
    m.run(e["t0"] + 12345, stop_when_idle=False)
    hit = bringup.find_on_orbit(e["dg0"], e["folds"], m.dg, 20000)
    assert hit is not None and hit == make_bundle.find_on_orbit(e["dg0"], e["folds"], m.dg, 20000)


def test_escapement_demo_streams_past_the_tape(tmp_path, monkeypatch, capsys):
    """v1.3: escapement_demo.stream() on the simulated board. A square wave on uio[1]
    gives far more records than the 64-word ring; every one arrives, evenly spaced, and
    the capture file decodes with the PC tools. (The bit-banged link reads about one
    word per 2,000 ticks here, so the wave toggles every 6,000.)"""
    import escapement_demo
    from esctape import decode_records, edges
    from esctape.export import load_capture
    fw = ROOT / "firmware" / "logic_analyzer.asm"
    name, (f, overrides) = next(iter(make_bundle.VARIANTS.items()))
    (tmp_path / "la.json").write_text(json.dumps(make_bundle.bundle(fw, name, overrides)))
    chip = SimChip()
    chip.sources.append(lambda t: (0x02, 0x02 * ((t // 6000) & 1)))
    board = MockBoard(chip)
    monkeypatch.setattr(bringup.DemoBoardIO, "open", classmethod(lambda cls: board.io(bringup)))
    words = escapement_demo.stream(seconds=0.03, path=str(tmp_path / "cap.json"),
                                   bundle_file=str(tmp_path / "la.json"))
    out = capsys.readouterr().out
    assert "OVERFLOW" not in out, out
    e = edges(decode_records(load_capture(tmp_path / "cap.json")["words"]), 1)[1:]
    assert len(words) > 100 and len(e) > 100
    assert all(b[0] - a[0] == 6000 and a[1] != b[1] for a, b in zip(e, e[1:]))


def test_escapement_demo_capture_records_the_boards_clock(tmp_path, monkeypatch, capsys):
    """A board clocking the chip at 33 MHz (a config.ini clock_frequency; the rating is up
    to 33 MHz, D-5): the capture file says 33 MHz, so the PC tools read the same wave as
    6,000 ticks of 30.3 ns, or 4,545 ticks of 40 ns, not 6,000 ticks of 40 ns."""
    import escapement_demo
    from esctape import edges
    from esctape.export import load_capture, read_trace
    fw = ROOT / "firmware" / "logic_analyzer.asm"
    name, (f, overrides) = next(iter(make_bundle.VARIANTS.items()))
    (tmp_path / "la.json").write_text(json.dumps(make_bundle.bundle(fw, name, overrides)))
    chip = SimChip()
    chip.sources.append(lambda t: (0x02, 0x02 * ((t // 6000) & 1)))
    board = MockBoard(chip, clock_hz=33_000_000)
    monkeypatch.setattr(bringup.DemoBoardIO, "open", classmethod(lambda cls: board.io(bringup)))
    escapement_demo.stream(seconds=0.02, path=str(tmp_path / "cap.json"),
                           bundle_file=str(tmp_path / "la.json"))
    assert "OVERFLOW" not in capsys.readouterr().out
    assert load_capture(tmp_path / "cap.json")["clock_hz"] == 33_000_000
    e33 = edges(read_trace(tmp_path / "cap.json", clock_hz=33e6)[0], 1)[1:]
    e25 = edges(read_trace(tmp_path / "cap.json")[0], 1)[1:]
    assert len(e33) > 50 and all(b[0] - a[0] == 6000 for a, b in zip(e33, e33[1:]))
    assert all(abs(b[0] - a[0] - 6000 * 25 / 33) <= 1 for a, b in zip(e25, e25[1:]))


def test_demo_menu_show_keeps_the_animation_running(tmp_path, monkeypatch):
    """The menu's display entry loads the animation and leaves it running: bank B
    (segments d, e, f, g, dp) steps through its frames. Built at CLK_KHZ 25 here, so a
    frame is 4000 ticks (160 us at 25 MHz) instead of 160 ms."""
    import escapement_demo
    fw = ROOT / "firmware" / "seven_seg.asm"
    (tmp_path / "seven_seg.json").write_text(
        json.dumps(make_bundle.bundle(fw, "seven_seg.json", {"CLK_KHZ": 25})))
    chip = SimChip()
    board = MockBoard(chip)
    monkeypatch.setattr(bringup.DemoBoardIO, "open", classmethod(lambda cls: board.io(bringup)))
    b = escapement_demo.menu(2, bundles=str(tmp_path))
    seen = []
    for _ in range(40):
        b.io.sleep_us(40)
        seen.append((int(chip.uo()) >> 3) & 0x1F)
    assert {0x04, 0x08, 0x02, 0x01, 0x10} <= set(seen), seen
    assert (int(chip.uo()) >> 2) & 1                     # segment c: RUN
    escapement_demo.stop()
    assert not (int(chip.uo()) >> 2) & 1


def test_shared_data_path_only_when_every_memory_has_the_fault(bundles, tmp_path):
    """Stage 3 blames the host's shared data path only when every memory (the four program
    pages and the tape) shows the same data fault; a short in the program store alone
    (which leaves no stuck bit) does not."""
    small = subset(bundles, tmp_path, ["uart_tx.json"])
    both = {0: {"data_stuck": (17, 1)}, 1: {"data_stuck": (17, 1)}}
    ok, results, log = run_on(SimChip(mem_faults=both), small)
    assert not ok and "suspect the shared host data path" in results[-1][2], log
    ok, results, log = run_on(SimChip(mem_faults={0: {"data_short": (4, 9)}}), small)
    assert not ok and results[-1][0] == 3, log
    assert "shared host data path" not in results[-1][2], log


def test_replay_bundles_are_judged_after_the_run(bundles, tmp_path):
    """A program with no prediction the Pico can hold is run, stopped and recorded on the
    bench; replay_check.py runs the model to the chip's digest and compares the record. A
    register or a digest the model never reaches must fail."""
    import replay_check
    names = ["seven_seg.json", "dmx512_tx.json"]
    small = subset(bundles, tmp_path, names)
    proof = tmp_path / "proof.json"
    ok, results, log = run_on(SimChip(), small, stages=(5,), proof=str(proof))
    assert ok, log
    assert "0 of 2 firmware match the model and their certificates; 2 more" in log, log
    assert log.count(" rec  ") == 2, log
    out = tmp_path / "replay.log"
    assert replay_check.main([str(proof), str(small), "--out", str(out)]) == 0, out.read_text()
    assert "2 of 2 recorded firmware match the model" in out.read_text()
    p = json.loads(proof.read_text())
    rec = p["seven_seg.asm"]["replay"]
    assert rec["ticks_lo"] <= 40_000 <= rec["ticks_hi"], rec
    rec["ctx"][0][2] ^= 1
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(p))
    assert replay_check.main([str(bad), str(small), "--out", str(out)]) == 1
    assert "seven_seg.asm" in out.read_text() and "ctx 0 r0" in out.read_text()
    rec["ctx"][0][2] ^= 1
    rec["ctx"][0][7] ^= 1                    # r5
    bad.write_text(json.dumps(p))
    assert replay_check.main([str(bad), str(small), "--out", str(out)]) == 1 and "ctx 0 r5" in out.read_text()
    rec["ctx"][0][7] ^= 1
    rec["digest"] ^= 1
    bad.write_text(json.dumps(p))
    assert replay_check.main([str(bad), str(small), "--out", str(out)]) == 1
    assert "not reached by the model" in out.read_text()


def test_replay_check_judges_the_stretch_inside_the_stop_window():
    """The bench's record of vga_pong on 3 December (run 2): the model's digest meets the
    chip's by chance for three ticks at tick 201,997, long before the STOP could have landed,
    and again from tick 1,055,605, inside the window, where every field matches. The check
    must judge the stretch inside the window (the first version took the first one and
    failed), and must still fail if no stretch inside it matches."""
    import replay_check
    from escasm import assemble_file
    image = assemble_file(make_bundle.ROOT / "firmware" / "vga_pong.asm")
    rec = {"ticks_lo": 990668, "ticks_hi": 1122768, "read_ticks": 45319,
           "digest": 3947568316, "uio": 255, "first_fault": 0, "fault_tick": 0,
           "ctx": [[2, 2, 0, 0, 0, 0], [2, 237, 536870913, 44, 4, 0],
                   [0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0]]}
    ok, detail = replay_check.check("vga_pong.asm", image, rec)
    assert ok, detail
    assert "at tick 1055605" in detail and "1 earlier stretch, from tick 201997" in detail, detail
    rec["ctx"][1][3] ^= 1
    ok, detail = replay_check.check("vga_pong.asm", image, rec)
    assert not ok and "ctx 1 r1" in detail, detail
