"""Disassembler (encoding only)."""

from __future__ import annotations

from .asm import SYNTAX, REG_FIELDS
from .isa import ISA, fields, load_isa


def disassemble(word: int, isa: ISA | None = None) -> str:
    isa = isa or load_isa()
    opc = isa.by_op.get((word >> 24) & 0xFF)
    f = fields(isa, word)
    if opc is None or f is None:
        return f".word 0x{word:08x}  ; ILLEGAL"
    parts = []
    for name in SYNTAX[opc.format]:
        v = f[name]
        if name in REG_FIELDS:
            parts.append(f"r{v}")
        elif name == "dir":
            parts.append("MSB" if v else "LSB")
        elif name in ("mask", "value", "oe"):
            parts.append(f"0x{v:02x}")
        else:
            parts.append(str(v))
    return f"{opc.name} {', '.join(parts)}".strip()
