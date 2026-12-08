"""The planted timing bugs' aimed benches (test/mutation/fw_mutants.py, AIMED).

Each aimed bench drives a path the co-simulation benches leave alone. Most were added for
mutants that escert flags while no search reached their fault; one (`onewire_dev_edges`)
for certified mutants whose broken protocol only it shows. Here the
unmutated program must pass the bench (so a protocol failure the campaign records for a
certified mutant is the mutant's doing); each mutant of the first kind must fault on it at
an instruction escert flags, for the reason escert gives, and each of the second kind,
certified, must fail the bench's check. (LONG_AIMED, minutes on the ISS, is
exercised by the campaign itself.)
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "test" / "mutation"), str(REPO / "test" / "cosim")]

import fw_mutants as M  # noqa: E402
from escasm import assemble  # noqa: E402
from escert import certify  # noqa: E402

# bench: the mutants it was made for, each (operator, line, the line's source before it)
MADE_FOR = {
    "avr_isp_no_target": [("addt", 83, "ADDT  CLK_KHZ // 10"), ("waitt", 219, "WAITT")],
    "swim_host_nack": [("addt", 229, "ADDT  LONG")],
    "cec_other_address": [("addt", 195, "ADDT  T_SA")],
    "dali_query": [("addt", 204, "ADDT  TE")],
    "westminster_250k": [("addt", 138, "ADDT  HB3")],
    "morse_long_spaces": [("waitt", 179, "WAITT")],
    "swim_host_glitch": [("waitt", 282, "WAITT")],
    "modbus_rtu_noise": [("waitt", 319, "WAITT")],
}
# bench: certified mutants whose protocol only it judges broken (its check, not a fault)
PROTOCOL_FOR = {
    # sampling the master's write slot about 8 us after the edge, inside a 15 us write-1 low.
    # (The same cut in the slot where the device sends a 0 only releases it about 23 us
    # after the edge, past the 15 us the datasheet promises a master: legal, and it passes.)
    "onewire_dev_edges": [("short", 282, "ADDT  30 * US - 12")],
}
SUBCODE = {"PAST": 3, "ORDER": 4}


def test_every_aimed_bench_names_its_mutant():
    assert set(MADE_FOR) | set(PROTOCOL_FOR) == set(M.AIMED)
    assert not set(MADE_FOR) & set(PROTOCOL_FOR)


def _image(fw: str, src: str, equ):
    pre = "".join(f".equ {k}, {v}\n" for k, v in (equ or {}).items())
    return assemble(pre + src, base_dir=M.FW, name=fw)


@pytest.mark.parametrize("name", sorted(M.AIMED))
def test_aimed_bench_passes_unmutated(name):
    fw, ticks, factory, equ = M.AIMED[name]
    w, problems = M.bench_witness_one(_image(fw, (M.FW / fw).read_text(), equ), name, ticks,
                                      factory)
    assert w is None and problems == [], (w, problems)


def _mutated(fw: str, mutant) -> str:
    op, line, was = mutant
    src = (M.FW / fw).read_text()
    assert src.split("\n")[line - 1].split(";")[0].strip() == was, "the firmware moved"
    lines = src.split("\n")
    lines[line - 1] = next(n for o, ln, n in M.mutants(src) if o == op and ln == line)
    return "\n".join(lines)


@pytest.mark.parametrize("name,mutant", [(n, m) for n in sorted(PROTOCOL_FOR) for m in PROTOCOL_FOR[n]])
def test_aimed_bench_judges_its_mutant(name, mutant):
    fw, ticks, factory, equ = M.AIMED[name]
    image = _image(fw, _mutated(fw, mutant), equ)
    assert [c.status for c in certify(image)] == ["CHECKED"], "escert should certify it"
    w, problems = M.bench_witness_one(image, name, ticks, factory)
    assert w is None and problems, (w, problems)


@pytest.mark.parametrize("name,mutant", [(n, m) for n in sorted(MADE_FOR) for m in MADE_FOR[n]])
def test_aimed_bench_faults_its_mutant(name, mutant):
    fw, ticks, factory, equ = M.AIMED[name]
    image = _image(fw, _mutated(fw, mutant), equ)
    flagged = [(c.ctx, f.pc, f.kind) for c in certify(image) if c.status != "CHECKED"
               for f in c.findings]
    w, _ = M.bench_witness_one(image, name, ticks, factory)
    assert w is not None, "the mutant runs the bench without a fault"
    assert (w["ctx"], w["pc"], next(k for k, v in SUBCODE.items() if v == w["subcode"])) in flagged


VARIANT_BENCHES = [(v, n) for v, (_, _, benches) in M.VARIANTS.items() for n in benches]


def _variant_bench(var, name, build):
    fw, _, benches = M.VARIANTS[var]
    ticks, factory, prep = benches[name]
    image = M.build(fw, (M.FW / fw).read_text(), build)
    if prep:
        prep(image)
    return M.bench_witness_one(image, name, ticks, factory)


@pytest.mark.parametrize("var,name", VARIANT_BENCHES)
def test_variant_bench_passes_its_build_unmutated(var, name):
    """A build of VARIANTS passes each of its benches unmutated, so a protocol failure the
    campaign records there is the mutant's doing."""
    w, problems = _variant_bench(var, name, var)
    assert w is None and problems == [], (w, problems)


@pytest.mark.parametrize("var,name", VARIANT_BENCHES)
def test_variant_bench_fails_the_default_build(var, name):
    """The control: the default build (rising-edge polls; Fast-mode timing) on a variant's
    bench fails, so the bench checks what the variant changes."""
    w, problems = _variant_bench(var, name, None)
    assert w is not None or problems


def test_a_site_that_plants_nothing_is_not_drawn():
    """A delay of one tick cut to a quarter is still one tick: no mutant, so not a site."""
    src = (M.FW / "midi_tx.asm").read_text()
    assert src.split("\n")[18].split(";")[0].strip() == "ADDT  1", "the firmware moved"
    assert ("short", 19) in {(op, ln) for op, ln, _ in M.mutants(src)}
    assert ("short", 19) not in {(op, ln) for op, ln, _ in M.sites("midi_tx.asm", src)}


def test_each_build_draws_from_the_lines_it_assembles():
    """spi_target: lines inside `.if FALL` are sites of the MODE 1 build only, lines inside
    its `.else` of the default build only, and the lines outside of both."""
    src = (M.FW / "spi_target.asm").read_text()
    branch, where = {}, None
    for n, line in enumerate(src.split("\n"), 1):
        word = line.split(";")[0].strip()
        if word == ".if FALL":
            where = "fall"
        elif word == ".else" and where == "fall":
            where = "rise"
        elif word == ".endif" and where:
            where = None
        elif where:
            branch[n] = where
    default = {ln for _, ln, _ in M.sites("spi_target.asm", src)}
    fall = {ln for _, ln, _ in M.sites("spi_target.asm", src, "MODE 1")}
    assert fall - default and all(branch.get(ln) == "fall" for ln in fall - default)
    assert default - fall and all(branch.get(ln) == "rise" for ln in default - fall)
    assert default & fall and all(ln not in branch for ln in default & fall)
