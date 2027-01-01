"""Assembler tests: encodings checked against hand-computed words (not via the ISA tables)."""

import re

import pytest

from escasm import AsmError, assemble, disassemble
from escasm import paged


def word(src: str) -> int:
    return assemble(src).words[0]


@pytest.mark.parametrize("src,expected", [
    ("NOP", 0x01000000),
    ("HALT", 0x02000000),
    ("IRQ 0x5A", 0x0300005A),
    ("MOV r2, r1", 0x08000000 | (2 << 22) | (1 << 20)),
    ("MOVI r3, 0xBEEF", 0x09000000 | (3 << 22) | 0xBEEF),
    ("SHR r1, 31", 0x13000000 | (1 << 22) | 31),
    ("JMP 200", 0x180000C8),
    ("ADDT 0xFFFFFF", 0x22FFFFFF),
    ("EMIT 0x81, 0x01, 0x80", 0x28810180),
    ("EMITR 0x0F, r3, 0x0F", 0x290FC00F),
    ("EMITX 0x02, MSB, 0x02", 0x2A028002),
    ("SAMPLE 5, MSB", 0x2C058000),
    ("WAITP 0x02, 0x00", 0x31020000),
    ("RDTIME r1", 0x20400000),
    ("SETT r2", 0x21200000),
    ("POP r3", 0x38C00000),
])
def test_encodings(src, expected):
    assert word(src) == expected


def test_labels_forward_and_backward():
    img = assemble("""
        .entry 1, top
        JMP end
    top: NOP
    end: JMP top
    """)
    assert img.words[0] == 0x18000002 and img.words[2] == 0x18000001
    assert img.entry_pcs[1] == 1 and img.ctx_enable == [False, True, False, False]


def test_equ_expressions_and_config():
    img = assemble("""
        .equ BIT, 217
        .equ PIN, 3
        .own PIN, 2
        .od  PIN
        ADDT BIT*2 + 1
        EMIT 1<<PIN, 0, 1<<PIN
    """)
    assert img.words[0] == 0x22000000 | 435
    assert img.words[1] == 0x28080008
    assert img.pin_owned_mask == 0x08 and img.pin_owner_packed == 2 << 6
    assert img.pin_od_mask == 0x08


def test_unused_memory_is_illegal_zero():
    img = assemble("NOP")
    assert img.words[1:] == [0] * 255 and img.used_words == 1


@pytest.mark.parametrize("src", [
    "MOVI r6, 1", "EMIT 0x100, 0, 0", "SHR r0, 32", "FOO r1", "JMP nowhere",
    "MOV r1", ".own 8, 0",
])
def test_errors(src):
    with pytest.raises(AsmError):
        assemble(src)


def test_disassemble_round_trip():
    for src in ["EMITX 0x02, MSB, 0x02", "SAMPLE 5, LSB", "MOV r2, r1"]:
        assert disassemble(word(src)) == src.replace("0x02", "0x02")
    assert "ILLEGAL" in disassemble(0x00000000)
    assert "ILLEGAL" in disassemble(0x01000001)  # NOP with a reserved bit set


def test_uart_firmware_assembles():
    from pathlib import Path
    img = assemble((Path(__file__).resolve().parents[2] / "firmware" / "uart_tx.asm").read_text())
    assert img.used_words < 40 and img.entry_pcs[0] == 0


@pytest.mark.parametrize("src", [".default LSB, 240\nHALT", ".equ msb, 3\nHALT", "Lsb:\nHALT"])
def test_keyword_is_not_a_name(src):
    """Keywords are read as their values in every expression, so a constant or label named
    one would silently read as 0 or 1 (`.default LSB, 240` as 0): refused."""
    with pytest.raises(AsmError, match="keyword"):
        assemble(src)


@pytest.mark.parametrize("mode, expected", [(0, [0x01000000, 0x02000000]),
                                            (1, [0x03000001, 0x02000000]),
                                            (2, [0x03000002, 0x03000003, 0x02000000])])
def test_if_else_endif_takes_one_branch_and_nests(mode, expected):
    src = (f".equ MODE, {mode}\n"
           ".if MODE == 0\n    NOP\n"
           ".else\n"
           "  .if MODE == 1\n    IRQ 1\n  .else\n    IRQ 2\n    IRQ 3\n  .endif\n"
           ".endif\nHALT\n")
    img = assemble(src)
    assert img.words[:len(expected)] == expected and img.used_words == len(expected)


def test_lines_not_taken_define_nothing():
    """A label or constant inside a block not taken does not exist, so a later use of it
    fails, and a name defined in both branches is defined once."""
    src = ".equ F, 0\n.if F\nskip:\n.equ K, 1\n.else\n.equ K, 2\n.endif\nIRQ K\n"
    assert assemble(src).words[0] == 0x03000002
    with pytest.raises(AsmError, match="undefined symbol 'skip'"):
        assemble(".if 0\nskip: NOP\n.endif\nJMP skip\n")


def test_if_overrides_a_module_default(tmp_path):
    (tmp_path / "mod.asm").write_text(".default FALL, 0\n.entry 0, top\ntop:\n"
                                      ".if FALL\n    IRQ 0xF\n.else\n    IRQ 0xA\n.endif\n")
    (tmp_path / "main.asm").write_text('.equ mod.FALL, 1\n.include "mod.asm"\n')
    from escasm import assemble_file
    assert assemble_file(tmp_path / "main.asm").words[0] == 0x0300000F


def test_a_name_defined_further_down_may_divide_or_shift():
    """The pass before the last reads a name defined further down as 0; a division or a
    shift by it then waits for the last pass instead of stopping the assembly (3.4.1)."""
    assert assemble(".equ B, 100 // A\n.equ A, 5\nADDT B\n").words[0] == assemble("ADDT 20\n").words[0]
    assert assemble(".equ B, 1 << (A - 3)\n.equ A, 5\nADDT B\n").words[0] == assemble("ADDT 4\n").words[0]
    img = assemble("m: ADDT 100 // (e - m)\n    NOP\ne:  HALT\n")
    assert img.words[0] == assemble("ADDT 50\n").words[0]


@pytest.mark.parametrize("src, msg", [      # Python 3.14 says "division by zero" for all three
    (".equ A, 0\nIRQ 100 // A\n", r"2: (integer )?division (or modulo )?by zero in '100 // A'"),
    ("IRQ 7 % 0\n", r"1: .*by zero in '7 % 0'"),
    (".equ A, 0 - 1\nIRQ 1 << A\n", "negative shift count"),
    (".assert 1 // 0, never\n", r"1: (integer )?division (or modulo )?by zero in '1 // 0'"),
])
def test_an_arithmetic_error_is_an_asm_error_with_its_line(src, msg):
    with pytest.raises(AsmError, match=msg):
        assemble(src)


def test_an_assert_message_may_hold_commas():
    """The message is split from the expression at the first comma only (held-out round 2:
    iolink_device's message could not say "COM2, COM3")."""
    assert assemble('.assert 1, "COM2 from 7.68 MHz, COM3 from 46.08 MHz"\nHALT\n').words
    assert assemble(".assert 1, a, b, c\nHALT\n").words
    with pytest.raises(AsmError, match="assertion failed: one, two, three"):
        assemble('.assert 0, "one, two, three"\n')
    with pytest.raises(AsmError, match=r"\.assert EXPR\[, message\]"):
        assemble(".assert , message\n")


@pytest.mark.parametrize("src, msg", [
    (".if 1\nNOP\n", ".if without .endif"),
    ("NOP\n.endif\n", ".endif without .if"),
    ("NOP\n.else\n", ".else without .if"),
    (".if 1\n.else\n.else\n.endif\n", "a second .else"),
    (".if LATER\nNOP\n.endif\nLATER: HALT\n", "undefined symbol 'LATER'"),
    (".if\n.endif\n", ".if EXPR"),
])
def test_if_errors(src, msg):
    with pytest.raises(AsmError, match=msg):
        assemble(src)


def test_org_from_names_above_and_below():
    """Where the first pass reads a name defined further down as 0, the passes go on until every
    name keeps its value. (Two passes only: an .org from such a name put the code elsewhere in
    the last one, silently until 3.4.1 and refused in it.) An .org that depends on a label it
    moves never settles, and is refused."""
    img = assemble(".equ BASE, 16\n.entry 0, start\n.org BASE\nstart: NOP\n    JMP start\n")
    assert img.entry_pcs[0] == img.symbols["start"] == 16 and img.words[17] == 0x18000010
    below = assemble(".entry 0, start\n.org BASE\nstart: NOP\n    JMP start\n.equ BASE, 16\n")
    assert below.words == img.words and below.entry_pcs == img.entry_pcs
    with pytest.raises(AsmError, match="did not settle"):
        assemble(".org after + 1\nNOP\nafter: NOP\n")
    with pytest.raises(AsmError, match="word addresses start at 0"):
        assemble(".org 0 - 1\nNOP\n")


def test_default_takes_its_final_value_like_equ():
    """A .default naming a label further down gets the label's address, as .equ does: the
    first pass reads the forward reference as 0, and the final pass evaluates it again.
    A .default after a definition of the same name still leaves it alone."""
    src = ".default K, L + 1\n.equ J, L + 1\nNOP\nNOP\nL: IRQ K\nIRQ J\n"
    img = assemble(src)
    assert img.symbols["K"] == img.symbols["J"] == 3
    assert img.words[2:4] == [0x03000003, 0x03000003]
    assert assemble(".equ K, 5\n.default K, L\nL: IRQ K\n").words[0] == 0x03000005


def test_include_namespaces_and_defaults(tmp_path):
    (tmp_path / "mod.asm").write_text(
        ".default CTX, 1\n.default PIN, 4\n.equ M, 1 << PIN\n.entry CTX, top\n"
        "top: EMIT M, M, M\n     JMP top\n")
    (tmp_path / "other.asm").write_text(".entry 3, top\ntop: JMP top\n")   # same label name
    (tmp_path / "main.asm").write_text(
        '.equ mod.PIN, 6\n.include "mod.asm"\n.include "other.asm"\n')
    from escasm import assemble_file
    img = assemble_file(tmp_path / "main.asm")
    assert img.words[0] == 0x28404040          # EMIT 1<<6 with the overridden PIN
    assert img.words[1] == 0x18000000          # mod's own `top` (address 0)
    assert img.words[2] == 0x18000002          # other's `top` (address 2), no clash
    assert img.entry_pcs[1] == 0 and img.entry_pcs[3] == 2


def test_include_rejects_context_and_pin_conflicts(tmp_path):
    (tmp_path / "a.asm").write_text(".entry 0, s\n.own 2, 0\ns: HALT\n")
    (tmp_path / "b.asm").write_text(".entry 1, s\n.own 2, 1\ns: HALT\n")
    (tmp_path / "main.asm").write_text('.include "a.asm"\n.include "b.asm"\n')
    from escasm import assemble_file
    with pytest.raises(AsmError, match="already owned"):
        assemble_file(tmp_path / "main.asm")


# --------------------------------------------------------------------------- review, 23 December 2026:
# source that was assembled into something else without a word, or that crashed the assembler


def test_constants_settle_through_any_chain():
    img = assemble(".equ A, B + 1\n.equ B, C + 1\n.equ C, D\n.equ D, 3\n.word A\n")
    assert img.words[0] == 5                                     # was 0
    img = assemble(".span CTX\n.entry CTX, m\nm: HALT\n.equ CTX, 1\n")
    assert img.ctx_span == [False, True, False, False]           # was context 0
    img = assemble(".own 0, 0\n.bank C\n.own 0, 1\n.equ C, 1\n.entry 1, z\nz: HALT\n")
    assert img.ctx_bank == [False, True, False, False]           # was refused


@pytest.mark.parametrize("src, why", [
    (".word 1\n.org 0\n.word 2\n", "address 0 written twice"),
    ("NOP\n.org 0\n.word 2\n", "address 0 written twice"),
    (".if 0\n.word 1\n.elif 1\n.word 2\n.endif\n", "no .elif"),
    (".if 1\n.word 1\n.else if\n.endif\n", ".else takes nothing"),
    (".word 3.9\n", "not a whole number"),
    (".word None\n", "not a whole number"),
    (".word 1, 2, 3\n", ".word VALUE"),
    (".own 0, 0\n.od 0, 1\n", ".od pin"),
    (".entry 0, a, b\na: HALT\nb: HALT\n", ".entry ctx, label"),
    (".word 0x1FFFFFFFF\n", "32 bits"),
    (".tape 0, 1 << 32\n", "32 bits"),
    (".word 1 << (1 << 70)\n", "shift count"),
    (".word 'a'\n", "not a whole number"),
    (".bank 1\n.equ B1, 3\n.own B1, 1\n.entry 1, z\nz: HALT\n", "bank B pin 1 here, and also"),
    (".equ mod.NAME, 5\nHALT\n", "presets nothing"),
    *((f"{d}\n", f"{d} ") for d in (".org", ".word", ".entry", ".own", ".od", ".bank", ".pair", ".span")),
    (".entry 0\n", ".entry ctx, label"),
])
def test_wrong_source_is_refused_with_its_line(src, why):
    with pytest.raises(AsmError, match=re.escape(why)) as e:
        assemble(src)
    assert "<source>:" in str(e.value)


def test_a_tab_separates_and_negative_words_are_kept():
    assert assemble("MOVI\tr1, 5\n.word\t-1\n").words[:2] == [assemble("MOVI r1, 5\n").words[0], 0xFFFFFFFF]


def test_includes_are_opened_when_they_are_reached(tmp_path):
    (tmp_path / "m.asm").write_text("; a \u201cquote\u201d\n.default N, 1\n.word N\n", encoding="utf-8")
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "m.asm").write_text(".default N, 2\n.word N\n")

    def build(src):
        return assemble(src, base_dir=tmp_path)
    assert build('.equ m.N, 5\n.include "m.asm"\n').words[0] == 5
    assert build('.if 0\n.include "absent.asm"\n.endif\n.word 1\n').words[0] == 1
    for src, why in (('.include "m.asm"\n.equ m.N, 5\n', "presets nothing"),
                     ('.equ m.NN, 5\n.include "m.asm"\n', "presets nothing"),
                     ('.include "m.asm"\n.include "x/m.asm"\n', "module name"),
                     ('.include "absent.asm"\n', "cannot include"),
                     ('.include absent.asm\n', '.include "file"')):
        with pytest.raises(AsmError, match=re.escape(why)):
            build(src)


def test_paged_keeps_a_pair_or_refuses_it():
    a = assemble(".pair 0\n.entry 0, m\nm: HALT\n")
    b = assemble(".entry 2, m\nm: HALT\n")
    with pytest.raises(ValueError, match="context 0 is paired"):
        paged({0: a, 1: b})
    assert paged({0: a}).ctx_pair[0]


def test_the_command_line_reports_and_exits_1(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    good = tmp_path / "g.asm"
    good.write_text(".entry 0, m\nm: HALT\n")
    for args in (["nope.asm"], [str(good), "-o", str(tmp_path / "no" / "out.json")]):
        r = subprocess.run([sys.executable, "-m", "escasm", *args], capture_output=True, text=True,
                           cwd=str(tmp_path), env=env)
        assert r.returncode == 1 and "Traceback" not in r.stderr and args[0] in r.stderr, r.stderr
