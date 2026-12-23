"""escert.band: one certificate for a band of clocks (every clock a program's asserts admit).

A band certificate analyses one image with each varying immediate widened to a range. Its
soundness is tested like escert's: whenever a range certificate is CHECKED, images with the
immediates drawn from their ranges must run on the ISS without an ADMIT fault and with
min_lead at least the bound.
"""

from __future__ import annotations

import json
import os
import random
import sys
from pathlib import Path

import pytest

from escasm import AsmError, assemble
from escert import ISA, RANGE_OPS, _decode, _uses_line, band, certify

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "test" / "cosim"))
from progen import gen_program, make_board  # noqa: E402
from fault_log import FaultLog  # noqa: E402


def test_a_band_above_the_floor_is_one_analysis():
    """ws2812_gen just above its 22,052 kHz floor: one run, one analysis, every clock
    CHECKED; the clocks below the floor are refused by its assert, not certified."""
    r = band.every_clock("ws2812_gen", 22008, 22258)
    assert r["refused"] == 44 and r["admitted"] == 207, r
    assert r["runs"] == 1 and r["analyses"] == 1 and not r["not_checked"], r


def test_loaded_and_compared_constants_widen_too():
    """nec_tx loads its "previous leader" start (minus 108 ms in ticks) with MOVI and MOVHI
    and compares the slot length with CMPI, so its image differs at every kHz; with those
    immediates widened, 2,001 clocks are one analysis (one per kHz before)."""
    r = band.every_clock("nec_tx", 24000, 26000)
    assert r["admitted"] == 2001 and r["runs"] == 1 and r["analyses"] == 1, r
    assert not r["not_checked"], r


FRAME_ADD = """\
.default CLK_KHZ, 25000
.equ H, CLK_KHZ // 10                       ; 100 us high
.equ P, CLK_KHZ * 3 // 20 - 500             ; frame start to frame start: 150 us less 500 ticks
.entry 0, main
.own   0, 0
main:
    ADDT  64
    EMIT  1, 0, 1
    RDTIME r0
    ADDI  r0, 96
    SETT  r0
loop:
    EMIT  1, 1, 1
    ADDT  H
    EMIT  1, 0, 1
    WAITT
    MOVI  r1, P & 0xFFFF                    ; the frame, loaded and added to a time
    MOVHI r1, P >> 16
    ADD   r0, r1
    SETT  r0
    JMP   loop
"""


def test_a_loaded_constant_added_to_a_time_matches_clock_by_clock(tmp_path):
    """A frame loaded with MOVI/MOVHI and added to a time (ADD), as servo does, too short
    for its pulse below about 10.55 MHz. Around that floor the band finds exactly the
    clocks that do not certify one by one; above it, a thousand clocks take 9 analyses.
    (Near the floor the proved bands are a few clocks wide: the ranges of H and P
    are taken apart, though both come from the one clock, so P - H is bounded by
    min P - max H.)"""
    (tmp_path / "frame_add.asm").write_text(FRAME_ADD, encoding="utf-8")
    lo, hi = 10450, 10650
    r = band.every_clock("frame_add", lo, hi, base_dir=tmp_path)
    alone = [k for k in range(lo, hi + 1)
             if any(c.status != "CHECKED" for c in certify(band.build("frame_add", k, tmp_path)))]
    assert alone and len(alone) < hi - lo + 1, alone          # both kinds occur
    assert [nc["lo"] for nc in r["not_checked"]] == alone, (r["not_checked"][:3], alone[:3])
    r = band.every_clock("frame_add", 11000, 12000, base_dir=tmp_path)
    assert r["admitted"] == 1001 and r["analyses"] <= 10 and not r["not_checked"], r


def test_a_missing_floor_is_found_clock_by_clock(tmp_path):
    """The same program without its floor assert: the band is halved down to the single
    builds that do not certify, which are exactly the clocks below 22,052 kHz."""
    src = (REPO / "firmware" / "ws2812_gen.asm").read_text(encoding="utf-8")
    src = "".join(line for line in src.splitlines(keepends=True) if not line.startswith(".assert"))
    (tmp_path / "ws2812_gen.asm").write_text(src, encoding="utf-8")
    r = band.every_clock("ws2812_gen", 22008, 22108, base_dir=tmp_path)
    assert r["refused"] == 0 and r["admitted"] == 101
    assert [nc["lo"] for nc in r["not_checked"]] == list(range(22008, 22052)), r["not_checked"]
    assert all(nc["status"] != "CHECKED" for nc in r["not_checked"])
    assert sum(n for _, _, n in r["bands"]) == 57


def test_a_state_limit_sends_the_rest_one_by_one(monkeypatch):
    """lin_tx's ranged analysis ends at escert's state limit at every width (about 15 s a
    try) while one clock certifies in 0.1 s; halving would go down to single clocks one
    try at a time. Past INCONCLUSIVE_RUN such tries (1 here, 8 in a sweep) the clocks go one
    by one: the same verdict as each clock alone, and the analyses are counted."""
    monkeypatch.setattr(band, "INCONCLUSIVE_RUN", 1)
    lo, hi = 4000, 4040
    r = band.every_clock("lin_tx", lo, hi)
    assert r["admitted"] == 41 and r["runs"] == 1, r
    assert r["one_by_one"] == 41 and r["analyses"] == 42, r
    assert not r["not_checked"] and sum(n for _, _, n in r["bands"]) == 41, r
    assert all(c.status == "CHECKED" for k in range(lo, hi + 1) for c in certify(band.build("lin_tx", k)))


SEEDS = int(os.environ.get("ESCERT_BAND_SEEDS", "150"))


def _with_imm(word: int, v: int) -> int:
    msb, lsb = ISA.by_op[(word >> 24) & 0xFF].fields["imm"]
    mask = ((1 << (msb - lsb + 1)) - 1) << lsb
    return (word & ~mask) | ((v << lsb) & mask)


def test_random_programs_band_checked_implies_no_admit_fault():
    proved, widened = 0, {n: 0 for n in RANGE_OPS[1:]}
    for seed in range(1, SEEDS + 1):
        try:
            image = assemble(gen_program(seed))
        except AsmError:
            continue
        rng = random.Random(seed)
        line = any(en and _uses_line(image, k) for k, en in enumerate(image.ctx_enable))
        wide = ("ADDT",) if line else RANGE_OPS
        ranges = {}
        for pc, w in enumerate(image.words):
            name, f = _decode(w, len(image.words) - 1)
            if name in wide and f["imm"] < 1 << 14:
                lo = max(0, f["imm"] - rng.randint(0, 6))
                # a loaded or compared constant also gets ranges with 0 in them, and wide ones
                top = 40 if name in ("ADDT", "ADDI") else rng.choice((3, 40, 3000))
                ranges[pc] = (0 if name != "ADDT" and rng.random() < 0.2 else lo, f["imm"] + rng.randint(0, top))
        if not ranges:
            continue
        per_ctx = {k: ranges for k, en in enumerate(image.ctx_enable) if en}
        certs = [c for c in certify(image, ranges=per_ctx) if c.status == "CHECKED" and c.events]
        if not certs:
            continue
        proved += 1
        for n in widened:
            widened[n] += any(_decode(image.words[pc])[0] == n for pc in ranges)
        for trial in range(4):
            im = assemble(gen_program(seed))
            for pc, (lo, hi) in ranges.items():          # trial 0: every immediate at its smallest
                im.words[pc] = _with_imm(im.words[pc], lo if trial == 0 else hi if trial == 1
                                         else rng.randint(lo, hi))
            m = FaultLog(im, board=make_board(seed))      # every fault, not only the first
            m.run(4000)
            for c in certs:
                assert not m.admit_faults(c.ctx), (seed, trial, str(c), m.admit_faults(c.ctx))
                if m.ctx[c.ctx].min_lead != 0xFFFF:
                    assert m.ctx[c.ctx].min_lead >= c.min_lead, (seed, trial, str(c), m.ctx[c.ctx].min_lead)
    # not vacuous (150 seeds: 26 proved; ADDI widened in 22, MOVI 20, MOVHI 19, CMPI 15.
    # 1,000 seeds: 168 proved; 127, 110, 111, 78)
    assert proved > 20 and min(widened.values()) > 10, (proved, widened)


def test_cli_reports_a_clean_band(capsys):
    assert band.main(["uart_tx", "--lo", "24000", "--hi", "24100"]) == 0
    assert "not CHECKED 0" in capsys.readouterr().out


def test_cli_reports_progress_on_stderr_and_keeps_partial_results(tmp_path, capsys, monkeypatch):
    """A long sweep must be watchable: progress lines go to stderr (here forced every call),
    and --json is written after each program, not only at the end."""
    monkeypatch.setattr(band.Progress, "EVERY", 0.0)
    out = tmp_path / "r.json"
    assert band.main(["uart_tx", "--lo", "24000", "--hi", "24010", "--json", str(out)]) == 0
    err = capsys.readouterr().err
    assert "uart_tx: built" in err and "clocks admitted" in err and "clocks certified" in err
    assert json.loads(out.read_text(encoding="utf-8"))[0]["stem"] == "uart_tx"
    assert band.main(["uart_tx", "--lo", "24000", "--hi", "24010", "--quiet"]) == 0
    assert capsys.readouterr().err == ""


def test_a_sweep_that_certified_nothing_does_not_pass(capsys):
    """A misspelt program used to look like one that refuses every clock, and exited 0."""
    from escasm import AsmError
    from escert.band import main
    with pytest.raises((AsmError, OSError)):
        main(["no_such_program", "--quiet"])
    assert main(["eth_tx", "--lo", "20000", "--hi", "20010", "--quiet"]) == 1     # 40 MHz only
    assert "no clock in" in capsys.readouterr().out
    assert main(["eth_tx", "--lo", "40000", "--hi", "40000", "--quiet"]) == 0
