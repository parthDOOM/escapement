"""Which copy of a pair may end, for one exact image: python -m eschost.takeover PROGRAM.asm [--json] [--require lead|either]

A pair has an understudy so that one copy can end, by a stop or a fault, without the far device noticing. What has been
proved about that has conditions, and the two copies are not alike (docs/32-UNDERSTUDY.md, Proof):

  the lead copy ends         nothing it did reaches the understudy, which makes each store too, a tick later
  the understudy ends        nothing it did reaches the lead copy. A store is not made if the understudy drives and ends
                             on the very tick of its own STT: the lead copy's, a tick before, had no effect

This module looks whether an image meets the conditions, and finds each STT that such an end can take. It answers
`proved`, `hazard` or `unknown`, each with its reason, and for three things apart: the pins and the words for the host,
the tape, and a copy that was started alone. It knows a program by its words and never by its name, and it does not
count tests. `unknown` means that no proof covers the image, not that it fails.

A store is covered by its twin if the program makes the same store again, of the same registers, on every path, with
nothing between the two that waits, reads the tape, writes it or changes those registers. Whichever of the two the end
falls on, the other is made (`_covered`). Until then the word is the old one, or whatever somebody else has put there, so
a twin counts only if nobody else can use the word: no other context, and not the pair's own line unit.

The other contexts are part of the answer: `pins_and_host_words` are all pins and all words for the host, theirs too. The
tape has one port, and in the tick of the lead copy and the next, the understudy's, no instruction and no line unit of
another context has it (`inv_port` in esc_ni_env.v). So a store that is made a tick later or earlier, or twice, is the same
to them, and only one that is lost can show. The capture unit takes the port whenever it is free, and that changes with
the end of a copy: beside one, a pair that uses the tape is `unknown`. Addresses are followed through the registers
(`_addresses`), and one that is not known is any.

Timing is another question. `escert` answers it, and a program it does not certify can end in both copies at once.

    report(image)                   the whole answer, as a dictionary that json.dumps writes the same way each time
    require(image, "either")        raises Refused if the image does not have what is asked for
    load_protected(host, image, "either", clock_hz)     the same before the first word is written
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from escasm import assemble_file, disassemble, has_understudy, page_view, understudy
from escert import NREG, _decode, _reach, _succ_pcs, _writes, certify
from escproof import binding

from .live import CAPTURE_OPS, MON_OPS, TAPE_READ_OPS, TAPE_WRITE_OPS

SCHEMA = "escapement.takeover-report.v1"
PROOFS = {"lead": "esc_under.sby (kind2), esc_under_ni.sby (kind, lu)",
          "understudy": "esc_under.sby (kind2), esc_under_rev.sby (lu)"}
OBLIGATIONS = [
    "both copies were started together by one CTX_START or run start, and neither has been restarted alone since",
    "one copy ends, once; the other goes on for as long as it is needed",
    "the host pushes and pops only when the pair's port shows room or a word, as eschost.Host does",
    "a host that reads the tape during the run may find a word that the end took until its twin is made",
    "the chip holds the words and the configuration of this image (READ_IMEM can confirm the words while stopped; "
    "the configuration has no read-back)",
]
CLAIMS = {"lead": ("lead",), "either": ("lead", "understudy")}
# what an instruction between two equal stores may not do: wait, end, leave the straight path of a caller, or touch the
# tape or a unit
_BARS = frozenset({"WAITT", "WAITP", "POP", "PUSH", "EMIT", "EMITR", "EMITX", "SAMPLE", "SEND", "LINE", "GETL", "MON",
                   "GETM", "CAPT", "GETC", "GETI", "LDT", "STT", "HALT", "IRQ", "RET", "CALL"})


class Refused(ValueError):
    """The image does not have the protection that was asked for."""


ANY = (1 << 256) - 1                                       # a set of tape addresses, or of a register's low bytes: a bit each


def _ops(view, reached):
    return {pc: _decode(view.words[pc], len(view.words) - 1) for pc in sorted(reached)}


def _turn(s, n):
    """The set `s` with n added to each member, modulo 256."""
    n &= 255
    return (s << n | s >> 256 - n) & ANY


def _pairs(a, b, f):
    """{f(x, y)} modulo 256 for x in `a` and y in `b`, or ANY where that would take long."""
    if len(_list(a)) * len(_list(b)) > 1024:
        return ANY
    out = 0
    for x in _list(a):
        for y in _list(b):
            out |= 1 << (f(x, y) & 255)
    return out


def _list(s):
    return [i for i in range(256) if s >> i & 1]


def _addresses(view, ctx, ops) -> dict:
    """{pc of an LDT or STT: the tape words it can address}. A register is known by the set of values its low byte can
    have, which is what an address takes of it. All start at 0, and what is loaded, received, read or shifted right is
    any. The sets only grow, along every path of `_reach`, until nothing changes."""
    def after(regs, name, f):
        reg = _writes(name, f)
        if reg is None:
            return regs
        a = regs[reg]
        b = 1 << (f["imm"] & 255) if name in ("MOVI", "ADDI") else regs[f["rs"]] if "rs" in f else ANY
        if name in ("MOVI", "MOV"):
            new = b
        elif name == "MOVHI":                              # the low half stays
            new = a
        elif name in ("ADD", "ADDI"):
            new = 0
            for n in _list(b):
                new |= _turn(a, n)
        elif name in ("SUB", "AND", "OR", "XOR"):
            new = _pairs(a, b, {"SUB": int.__sub__, "AND": int.__and__, "OR": int.__or__, "XOR": int.__xor__}[name])
        elif name == "SHL":
            new = _pairs(a, 1, lambda x, _: x << f["n"])
        else:
            new = ANY
        return regs[:reg] + (new,) + regs[reg + 1:]

    entry = view.entry_pcs[ctx]
    at, todo = {entry: (1,) * NREG}, [entry]
    while todo:
        pc = todo.pop()
        out = after(at[pc], *ops[pc])
        for q in _succ_pcs(view, pc, ctx):
            if q in ops:
                new = tuple(x | y for x, y in zip(at.get(q, (0,) * NREG), out))
                if new != at.get(q):
                    at[q] = new
                    todo.append(q)
    return {pc: _turn(at[pc][f["rb"]], f["imm"]) for pc, (name, f) in ops.items() if name in ("LDT", "STT") and pc in at}


def _uses(image, c) -> dict:
    """What context c can do to the tape: the words it can read and write, and the instructions that take them. The line
    unit's (its configuration, what it sends, a CRC, what it receives) and the capture unit's can be any."""
    view = page_view(image, c)
    ops = _ops(view, _reach(image, c))
    at = _addresses(view, c, ops)
    names = {name for name, _ in ops.values() if name}
    return {"view": view, "ops": ops, "at": at, "names": names,
            "reads": ANY if names & (TAPE_READ_OPS - {"LDT"}) else _all(at[pc] for pc in at if ops[pc][0] == "LDT"),
            "writes": ANY if names & (TAPE_WRITE_OPS - {"STT"}) else _all(at[pc] for pc in at if ops[pc][0] == "STT")}


def _all(sets):
    out = 0
    for s in sets:
        out |= s
    return out


def _covered(view, ctx, ops) -> dict:
    """{pc of an STT: pc of its twin}. Two passes over the reachable code. Forward: the stores that every path to an
    instruction has just made. Backward: those that every path from it is about to make."""
    stores = {pc: view.words[pc] for pc, (name, _) in ops.items() if name == "STT"}
    succ = {pc: [q for q in _succ_pcs(view, pc, ctx) if q in ops] for pc in ops}
    pred = {pc: [] for pc in ops}
    for pc, qs in succ.items():
        for q in qs:
            pred[q].append(pc)

    def through(pc, held):
        """What of `held` ({store word: where}) is left on the other side of the instruction at `pc`."""
        name, f = ops[pc]
        if name == "STT":
            return {view.words[pc]: pc}
        if name is None or name in _BARS:
            return {}
        reg = _writes(name, f)
        uses = {w: {_decode(w)[1]["ra"], _decode(w)[1]["rb"]} for w in held}
        return {w: at for w, at in held.items() if reg is None or reg not in uses[w]}

    def both(sides):
        return {w: at for w, at in sides[0].items() if all(w in s for s in sides)} if sides else {}

    # just made: true at the entry of nothing, and then whatever all ways in agree on, so start from "anything" (None)
    made = {pc: None for pc in ops}
    made[view.entry_pcs[ctx]] = {}
    todo = list(ops)
    while todo:
        pc = todo.pop()
        if pc == view.entry_pcs[ctx]:
            continue
        new = both([through(q, made[q]) for q in pred[pc] if made[q] is not None])
        if any(made[q] is not None for q in pred[pc]) and (made[pc] is None or set(new) != set(made[pc])):
            made[pc] = new
            todo += succ[pc]
    # about to be made: it has to come, so start from nothing. A loop that could go on for ever keeps it out
    due = {pc: {} for pc in ops}
    todo = list(ops)
    while todo:
        pc = todo.pop()
        new = both([through(q, due[q]) for q in succ[pc]])
        if set(new) != set(due[pc]):
            due[pc] = new
            todo += pred[pc]
    out = {}
    for pc, word in stores.items():
        for side in (made, due):
            if side[pc] and word in side[pc]:
                out[pc] = side[pc][word]
                break
    return out


def _why_not(image, pair, others) -> tuple[list, bool]:
    """Why no proof covers this pair beside `others` ({context: _uses}), and whether the pair uses the line unit."""
    k, u = 2 * pair, 2 * pair + 1
    views = [page_view(image, c) for c in (k, u)]
    why = []
    if views[0].words != views[1].words or image.entry_pcs[k] != image.entry_pcs[u]:
        why.append("the two copies hold different programs: how such a pair behaves is tested, not proved")
    names = {name for c, v in zip((k, u), views) for name, _ in _ops(v, _reach(image, c)).values()}
    if None in names:
        why.append("the program can reach a word that is no instruction")
    for what, ops in (("capture unit", CAPTURE_OPS), ("bus monitor", MON_OPS)):
        if names & ops:
            why.append(f"the program can use the {what} ({', '.join(sorted(names & ops))})")
    line = bool(names & {"SEND", "LINE", "GETL"})
    for c, x in others.items():
        if line and "LINE" in x["names"]:
            why.append(f"context {c} can claim the line unit that the pair uses")
        if names & (TAPE_READ_OPS | TAPE_WRITE_OPS) and x["names"] & CAPTURE_OPS:
            why.append(f"context {c} can use the capture unit ({', '.join(sorted(x['names'] & CAPTURE_OPS))}), which writes the tape in "
                       "the ticks that the pair leaves free")
    return why, line


def _pair(image, pair, certs) -> dict:
    k = 2 * pair
    others = {c: _uses(image, c) for c in range(4) if c >> 1 != pair and image.ctx_enable[c]}
    why, line = _why_not(image, pair, others)
    mine = _uses(image, k)
    view, ops = mine["view"], mine["ops"]
    covered = _covered(view, k, ops) if not why else {}
    lines = {pc: disassemble(view.words[pc]) for pc, (name, _) in ops.items() if name == "STT"}
    stores = [{"pc": pc, "word": f"{view.words[pc]:08x}", "instruction": text, "twin": covered.get(pc),
               "read_by": [c for c, x in others.items() if x["reads"] & mine["at"][pc]],
               "written_by": [c for c, x in others.items() if x["writes"] & mine["at"][pc]]} for pc, text in sorted(lines.items())]
    open_ = [s for s in stores if s["twin"] is None]
    shared = [s for s in stores if s["twin"] is not None and (s["read_by"] or s["written_by"] or line)]
    reads = sorted(mine["names"] & TAPE_READ_OPS)
    both = sorted({c.status for c in certs if c.ctx >> 1 == pair})

    def says(verdict, because):
        return {"verdict": verdict, "because": because}

    def seen(some):
        """Who can read a word of these stores"""
        who = [f"the program reads the tape ({', '.join(reads)})"] if reads and some else []
        return who + [f"context {c} can read such a word" for c in sorted({c for s in some for c in s["read_by"]})]
    if why:
        unknown = says("unknown", why)
        ends = {"lead": {"pins_and_host_words": unknown, "tape": unknown},
                "understudy": {"pins_and_host_words": unknown, "tape": unknown}}
    else:
        ends = {"lead": {"pins_and_host_words": says("proved", [PROOFS["lead"]]), "tape": says("proved", [PROOFS["lead"]])}}
        lost = [("the store" if len(open_) == 1 else "one of the stores") + f" at pc {', '.join(str(s['pc']) for s in open_)} is not made if "
                "the understudy drives and ends on its tick"] if open_ else []
        doubt = [f"the store at pc {s['pc']} is made twice, but " + " and ".join(
                 [f"context {c} can read" for c in s["read_by"]] + [f"context {c} can write" for c in s["written_by"]]
                 + ["the line unit can use"] * line) + " the word between the two" for s in shared]
        proved = [PROOFS["understudy"], "the program makes no store" if not stores else
                  "each store that the end can take is made again by its twin, and nobody else uses the word"]
        show, may = seen(open_), seen(shared)
        ends["understudy"] = {
            "pins_and_host_words": says("hazard", lost + ["and " + x for x in show]) if show else says("unknown", doubt + ["and " + x for x in may]) if may
            else says("proved", proved if not open_ and not shared else [PROOFS["understudy"], "nobody reads a word that can be missing, so it does not show"]),
            "tape": says("hazard", lost + doubt) if open_ else says("unknown", doubt) if shared else says("proved", proved)}
    return {"contexts": [k, k + 1], "line_unit": line, "timing": both, "stores": stores, "ends": ends,
            "swap": says("unknown", why) if why else says("proved", [
                "esc_under.sby (kind2): a swap of two copies in step shows on no pin and takes no store"]),
            "a_copy_started_alone": says("unknown", ["it can settle up to four ticks beside the other, and no proof covers "
                                                     "that; a swap waits for a quiet window, a stop does not"])}


def report(image, clock_hz: int | None = None) -> dict:
    """What can be said about every pair of `image` that has an understudy. ValueError if there is none."""
    image.check()
    pairs = [p for p in (0, 1) if has_understudy(image, 2 * p)]
    if not pairs:
        raise ValueError("the image has no pair with an understudy")
    certs = certify(image)
    bound = binding(image, clock_hz or 0)
    bound["clock_hz"] = clock_hz
    return {"schema": SCHEMA, "image": bound, "pairs": {str(p): _pair(image, p, certs) for p in pairs},
            "assumed": OBLIGATIONS, "not_said": "whether the program does what its protocol asks"}


def require(image, ends: str, clock_hz: int | None = None) -> dict:
    """The report, if the far device is proved not to notice the end of the `lead` copy, or of `either`, in every pair,
    and no store is lost by it. Refused otherwise, with every reason."""
    if ends not in CLAIMS:
        raise ValueError(f"ends is one of {', '.join(CLAIMS)}")
    r = report(image, clock_hz)
    bad = []
    for p, x in r["pairs"].items():
        if x["timing"] != ["CHECKED"]:
            bad.append(f"pair {p}: escert says {' and '.join(x['timing'])}: both copies can fault")
        for who in CLAIMS[ends]:
            for what, v in x["ends"][who].items():
                if v["verdict"] != "proved":
                    bad += [f"pair {p}, {who} ends, {what.replace('_', ' ')}: {v['verdict']}: {b}" for b in v["because"]]
    if bad:
        raise Refused("; ".join(dict.fromkeys(bad)))
    return r


def load_protected(host, image, ends: str, clock_hz: int) -> dict:
    """`host.load(image)` if `require` lets it pass. Nothing is sent to the chip otherwise."""
    r = require(image, ends, clock_hz)
    host.load(image)
    return r


def text(r) -> str:
    out = [f"image {r['image']['image_sha256'][:16]}" + (f" at {r['image']['clock_hz'] / 1e6:g} MHz" if r["image"]["clock_hz"] else "")]
    for p, x in r["pairs"].items():
        out.append(f"pair {p}, contexts {x['contexts'][0]} and {x['contexts'][1]}: timing {' and '.join(x['timing'])}"
                   + (", on the line unit" if x["line_unit"] else ""))
        for who, title in (("lead", "the lead copy ends"), ("understudy", "the understudy ends")):
            for what, v in x["ends"][who].items():
                out.append(f"  {title + ', ' + what.replace('_', ' '):48s} {v['verdict']}")
                out += [f"      {b}" for b in v["because"]] if v["verdict"] != "proved" else []
        for s in x["stores"]:
            if s["twin"] is not None:
                out.append(f"  store at pc {s['pc']}, {s['instruction']}: made again at pc {s['twin']}"
                           if s["twin"] > s["pc"] else f"  store at pc {s['pc']}, {s['instruction']}: made already at pc {s['twin']}")
        out.append(f"  {'a swap of the two in step':48s} {x['swap']['verdict']}")
        out.append(f"  {'a copy started alone beside the other':48s} {x['a_copy_started_alone']['verdict']}")
    return "\n".join(out + ["assuming:"] + [f"  {a}" for a in r["assumed"]])


def _row(path) -> tuple:
    """(name, [verdicts], stores, of them with a twin) of a library program, or (name, why it cannot be a pair)."""
    image = assemble_file(Path(path))
    try:
        pair = understudy(image)
    except ValueError as e:
        return Path(path).stem, str(e)
    x = next(iter(report(pair)["pairs"].values()))
    return (Path(path).stem, [x["ends"][w][o]["verdict"] for w in ("lead", "understudy") for o in ("pins_and_host_words", "tape")],
            len(x["stores"]), sum(s["twin"] is not None for s in x["stores"]), x["timing"],
            [b for b in x["ends"]["lead"]["tape"]["because"] if x["ends"]["lead"]["tape"]["verdict"] != "proved"])


def library(folder) -> dict:
    """{program: _row} of every program in `folder`, several at a time."""
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor() as pool:
        return {r[0]: r[1:] for r in pool.map(_row, sorted(map(str, Path(folder).glob("*.asm"))))}


def table(rows) -> str:
    """Counted by what is known of the end of each copy."""
    out, alone = [], {n: r for n, r in rows.items() if isinstance(r[0], str)}
    pairs = {n: r for n, r in rows.items() if n not in alone}
    for n, (v, stores, twins, timing, why) in pairs.items():
        out.append(f"{n:20s} lead {v[0]:8s} understudy: pins {v[2]:8s} tape {v[3]:8s} stores {stores:2d}"
                   + (f", {twins} with a twin" if twins else "") + (f"  {'; '.join(why)}" if why else ""))
    lead = sum(v[0] == v[1] == "proved" for v, *_ in pairs.values())
    each = [sum(v[2] == a and v[3] == b for v, *_ in pairs.values())
            for a, b in (("proved", "proved"), ("proved", "hazard"), ("hazard", "hazard"), ("unknown", "unknown"))]
    out.append(f"{len(rows)} programs, {lead} can have an understudy, and the end of the lead copy is proved for all of them. The end of the understudy: "
               f"{each[0]} proved, {each[1]} proved for the pins with a word of the tape at risk, {each[2]} with a store at risk that "
               f"can show on the pins. {each[3]} more use a unit that no pair may")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="eschost.takeover", description=__doc__.split("\n")[0])
    ap.add_argument("program", help="a program of one context, which is looked at as a pair; a folder: each in it, as a table")
    ap.add_argument("--clock", type=int, help="Hz; the program's CLK_KHZ without it")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--require", choices=sorted(CLAIMS), help="exit 1 unless this end is proved not to be noticed")
    a = ap.parse_args(argv)
    if Path(a.program).is_dir():
        print(table(library(a.program)))
        return 0
    image = assemble_file(Path(a.program))
    try:
        pair = image if any(image.ctx_under) else understudy(image)
    except ValueError as e:
        print(f"REFUSED: {a.program}: {e}", file=sys.stderr)
        return 2
    khz = image.symbols.get("CLK_KHZ") if isinstance(image.symbols, dict) else None
    clock = a.clock or (1000 * khz if khz else None)
    r = report(pair, clock)
    print(json.dumps(r, indent=1) if a.json else text(r))
    if a.require:
        try:
            require(pair, a.require, clock)
        except Refused as e:
            print(f"REFUSED: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
