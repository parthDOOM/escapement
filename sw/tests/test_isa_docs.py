"""The documents, the paper and the site name the instructions isa/isa.yaml has, and the protocol
version the host library speaks: a count or a table left behind by a change fails here."""

import re
from pathlib import Path

import pytest
import yaml

from eschost import protocol

ROOT = Path(__file__).resolve().parents[2]
OPS = yaml.safe_load((ROOT / "isa" / "isa.yaml").read_text(encoding="utf-8"))["opcodes"]


def text(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_the_instruction_table_is_isa_yaml():
    rows = {}
    for line in text("docs/02-ISA.md").splitlines():
        m = re.match(r"\| ([0-9A-F]{2}(?:(?: / | to )[0-9A-F]{2})*) \| (.*?) \| ([A-Z0-9]+) \|", line)
        if m:
            codes = [int(c, 16) for c in re.findall(r"[0-9A-F]{2}", m[1])]
            codes = list(range(codes[0], codes[1] + 1)) if " to " in m[1] else codes
            names = re.findall(r"`([A-Z]+)", m[2])
            assert len(codes) == len(names), line
            rows.update({n: (c, m[3], "**W**" in m[2]) for n, c in zip(names, codes)})
    assert rows == {n: (o["op"], o["format"], bool(o.get("wait_class"))) for n, o in OPS.items()}


def test_the_papers_table_is_isa_yaml():
    table = text("paper/escapement.tex").split(r"\label{tab:isa}")[1].split(r"\end{table}")[0]
    groups = re.findall(r"\((\d+)\) &\s*\\ins\{([A-Z ]+)\}", table)
    assert all(int(n) == len(names.split()) for n, names in groups)
    assert sorted(" ".join(names for _, names in groups).split()) == sorted(OPS)


@pytest.mark.parametrize("name", ["README.md", "docs/00-WRITEUP.md", "docs/04-VERIFICATION.md", "docs/29-AI-USE.md",
                                  "paper/escapement.tex", "site/isa/index.html", "site/py/lateplay.py",
                                  "site/src/components/Proof.tsx"])
def test_every_count_of_the_instructions(name):
    counts = re.findall(r"(?:\b(?:all|the|chip's) |content=\"|^; )(\d+) instructions\b", text(name), re.I | re.M)
    assert counts and {int(n) for n in counts} == {len(OPS)}, counts


def test_the_protocol_version_the_documents_give():
    doc = text("docs/12-HOST-PROTOCOL.md")
    assert re.search(r"reports \*\*protocol version (\d+)\*\*", doc)[1] == str(protocol.VERSION)
    assert max(int(v) for v in re.findall(r"^\| (\d+) \| \d", doc, re.M)) == protocol.VERSION


def test_the_example_receiver():
    """docs/02's example: the certificate it quotes, and bytes read at every slot phase."""
    from escasm import assemble
    from escert import certify
    from esciss import Machine
    doc = text("docs/02-ISA.md")
    image = assemble(re.search(r"```asm\n(.*?)```", doc, re.S)[1])
    assert certify(image)[0].min_lead == int(re.search(r"min_lead >= (\d+)", doc)[1])
    sent = [0x55, 0x00, 0xFF, 0xA3]
    bits = [b for v in sent for b in (0, *(v >> i & 1 for i in range(8)), 1)]
    for start in range(300, 304):
        m = Machine(image, board=lambda t, out, oe: 0xFF if not 0 <= t - start < 217 * len(bits)
                    else 0xFD | bits[(t - start) // 217] << 1)
        got = []
        for _ in range(len(bits) + 4):
            m.run(217, stop_when_idle=False)
            word = m.host_tx_pop(0)
            got += [] if word is None else [word]
        assert got == sent
