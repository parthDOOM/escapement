"""The command-line tools name what is wrong with a file and stop with status 1, and no Python traceback, when it is
missing, empty, not text, or has a mistake in it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SW = Path(__file__).resolve().parents[1]
FILES = {"typo.asm": b".entry 0, s\ns:\n    FROB r1\n", "empty.asm": b"", "cut.json": b"[1, 2", "other.json": b'{"a": 1}',
         "empty.yaml": b"", "noise.sr": b"\xe8\x9d\x00", "noise.vcd": b"\xe8\x9d\x00"}
CASES = [("escert", "typo.asm", "FROB"), ("escert", "empty.asm", "no context"), ("esciss --ticks 9", "typo.asm", "FROB"),
         ("esciss --ticks 9", "cut.json", "not an image"), ("escgen", "none.yaml", "No such file"), ("escgen", "empty.yaml", "not a timing table"),
         ("esclearn", "noise.sr", "not a zip"), ("esctape export -o x.vcd", "other.json", "capture"), ("esctape replay --pins 0 -o x.json", "noise.vcd", "refused"),
         ("esccontract rules", "none.yaml", "No such file"), ("esccontract rules", "empty.yaml", "not a contract")]


@pytest.mark.parametrize("tool,file,says", CASES, ids=lambda x: str(x).split()[0])
def test_bad_input_is_named(tmp_path, tool, file, says):
    if file in FILES:
        (tmp_path / file).write_bytes(FILES[file])
    module, *options = tool.split()
    sub = options[:1] if options and not options[0].startswith("-") else []
    r = subprocess.run([sys.executable, "-m", module, *sub, str(tmp_path / file), *options[len(sub):]], cwd=tmp_path, capture_output=True,
                       text=True, env={**os.environ, "PYTHONPATH": str(SW)})
    said = r.stdout + r.stderr
    assert r.returncode == 1 and "Traceback" not in said, said
    assert says in said and file in said, said


def test_options_out_of_range_are_refused():
    fw = str(SW.parent / "firmware" / "uart_tx.asm")
    for args, says in ((["--ticks", "0"], "1 or more"), (["--ticks", "9", "--stop", "7:1"], "0 to 3")):
        r = subprocess.run([sys.executable, "-m", "esciss", fw, *args], cwd=SW, capture_output=True, text=True)
        assert r.returncode == 2 and says in r.stderr and "Traceback" not in r.stderr
