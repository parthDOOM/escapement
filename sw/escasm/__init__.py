"""Escapement assembler / disassembler.

Encoding only: everything here is derived from isa/isa.yaml. Execution semantics
live in docs/11-SEMANTICS.md and are implemented independently by the ISS and RTL.
"""

from .isa import ISA, load_isa
from .asm import PAGE_WORDS, PAGES, AsmError, AssertFailed, Image, assemble, assemble_file, has_understudy, owns, page_view, paged, spans, understudy
from .disasm import disassemble

__all__ = ["ISA", "load_isa", "AsmError", "AssertFailed", "Image", "assemble", "assemble_file", "disassemble", "has_understudy", "owns", "understudy",
           "PAGE_WORDS", "PAGES", "page_view", "paged", "spans"]
