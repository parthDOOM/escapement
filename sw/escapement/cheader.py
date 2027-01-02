"""A project's image as a C header for the host in sw/chost. Only an image whose timing is CHECKED and which the independent
checker admits is written: the C code cannot repeat that proof."""
from __future__ import annotations

import re
import struct
import zlib

from . import _ready  # noqa: F401
from .problems import Problem

from eschost import protocol as P  # noqa: E402


def parts(image, clock_hz):
    """(words of all pages one after the other, count of each page, first tape word, tape words, configuration bytes)."""
    loads = {0 if p is None else p: words for p, _, words in P.page_loads(image)}
    count = [len(loads.get(p, ())) for p in range(4)]
    first, n = P.tape_extent(image)
    config = P.plan_write_cfg(image.ctx_enable_mask, image.entry_pcs_packed, image.pin_owned_mask, image.pin_owner_packed, image.pin_od_mask,
                              image.ctx_bank_mask, image.ctx_pair_mask, image.ctx_page_packed, image.ctx_span_mask, image.ctx_under_mask)[0][1:]
    return [w for p in range(4) for w in loads.get(p, ())], count, first, image.tape[first:first + n], config


def checksum(words, count, first, tape, config, clock_hz):
    """CRC-32 over the numbers in the order of the C structure, lowest byte first."""
    body = struct.pack("<4H", *count) + struct.pack(f"<{len(words)}I", *words) + struct.pack("<2H", first, len(tape))
    return zlib.crc32(body + struct.pack(f"<{len(tape)}I", *tape) + config + struct.pack("<I", clock_hz))


def header(project, name):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,60}", name):
        raise Problem("project.type", "has to be a name that C takes", field="--name", actual=name)
    checked = project.check()
    checked.require_checked().require_admitted()
    words, count, first, tape, config = parts(checked.image, project.clock_hz)
    sha, t = checked.build["image_sha256"], checked.record["target"]
    rows = lambda v, n, f: ",\n".join("    " + ", ".join(f(x) for x in v[i:i + n]) for i in range(0, len(v), n))
    hexa = "0x{:08X}".format
    out = [f"/* {project.template.title} at {project.clock_hz:,} Hz, from a project of `esc` (docs/36-PROJECTS.md). Do not edit: change the project.",
           f" * Timing CHECKED and admitted for {t['design']}, instruction set {t['isa']}. */", "#pragma once", '#include "escapement.h"', "",
           f"static const uint32_t {name}_words[{len(words)}] = {{", rows(words, 8, hexa), "};"]
    if tape:
        out += [f"static const uint32_t {name}_tape[{len(tape)}] = {{", rows(tape, 8, hexa), "};"]
    out += [f"static const esc_image {name} = {{", f"    {name}_words, {{{', '.join(map(str, count))}}}, {name + '_tape' if tape else 'NULL'}, {first}, {len(tape)},",
            f"    {{{', '.join(f'0x{b:02X}' for b in config)}}},", f"    {project.clock_hz}u, {hexa(checksum(words, count, first, tape, config, project.clock_hz))}u,", f'    "{sha}"', "};"]
    return "\n".join(out) + "\n"
