"""The protocol count (scripts/protocols.py, docs/31-PROTOCOLS.md): every program in firmware/
is in exactly one group, and the page is what the script makes. A program added to firmware/
without a group fails here, so the count cannot fall behind the library."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("protocols", REPO / "scripts" / "protocols.py")
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)


def test_every_program_is_in_one_group():
    assert P.problems() == []


def test_the_page_is_current():
    assert P.PAGE.read_text(encoding="utf-8") == P.page(), "run scripts/protocols.py --write"


def test_a_program_in_no_group_or_in_two_is_caught(tmp_path, monkeypatch):
    for n in P.programs():
        (tmp_path / f"{n}.asm").write_text("; copy\n")
    assert P.problems(tmp_path) == []
    (tmp_path / "new_bus.asm").write_text("; a program nobody grouped\n")     # the controls
    assert P.problems(tmp_path) == ["firmware/new_bus.asm is in no group"]
    (tmp_path / "new_bus.asm").unlink()
    monkeypatch.setitem(P.PROTOCOLS, "UART", P.PROTOCOLS["UART"] + ("spi_tx",))
    assert P.problems(tmp_path) == ["spi_tx is in both 'SPI' and 'UART'"]


def programs_in(section: str, column: int) -> set[str]:
    """The library programs named in one column of the first table of a section of 31-PROTOCOLS."""
    page = (REPO / "docs" / "31-PROTOCOLS.md").read_text(encoding="utf-8")
    table = re.search(r"^\|.*?(?=\n\n)", page.split(f"\n## {section}\n")[1], re.M | re.S)[0]
    return {n for row in table.splitlines()[2:] for n in re.findall(r"`(\w+)`", row.split("|")[column])} & set(P.programs())


def test_the_partners_are_those_of_the_protocol_tests():
    of = {n: p for p, ns in P.PROTOCOLS.items() for n in ns}
    live = {of[n] for n in programs_in("Live devices", 2)}
    assert live == set(P.LIVE)
    assert {of[n] for n in programs_in("Recordings of real devices", 2)} - live == set(P.RECORDED)
