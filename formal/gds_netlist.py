#!/usr/bin/env python3
"""The chip's netlist read back from its GDS, with cells known by their geometry (make gds-equiv).

LVS checks the layout inside the flow that made it (Magic's extraction and Netgen). This is a
second reading that shares no tool with it (the cells' reference geometry still comes from the
PDK): KLayout extracts the nets of the GDS that is submitted, every cell is identified by its
shapes rather than by its name, and the result is compared with the sign-off netlist and then
proved equal to the RTL with formal/equiv.sh.

    gds_netlist.py extract GDS --stdcells LIB.gds --macro M.gds ... -o EXTRACTED.json
                   [--control via|short|power]
    gds_netlist.py compare EXTRACTED.json --def DEF --netlist NETLIST.v
    gds_netlist.py verilog EXTRACTED.json -o NETLIST.v

extract
  1. Every cell the top cell places is matched to a reference cell by a hash of its shapes
     and of its sub-cells' hashes and placements; names and texts take no part. References:
     the PDK's standard-cell GDS and the SRAM macros' GDS (macro/). Cells with no match (the
     router's via cells) stay as drawn and take part in the extraction as geometry.
  2. Each matched cell becomes an abstract: for a standard cell its Metal1 (drawing and
     pin), for a macro the pin shapes of its top cell; no lower layers, no sub-cells; and the
     reference cell's pin labels, never the GDS's own. Every other text in the GDS is dropped,
     except the top cell's Metal4 labels, which name the chip's ports.
  3. KLayout's LayoutToNetlist connects Metal1, Via1, Metal2, Via2, Metal3, Via3, Metal4.
  4. Written: every placed cell with its reference, its placement boundary's lower-left
     corner and its pins' nets, and how many of its shapes without a pin label the wiring
     outside it reaches (none in a sound layout).
  Controls (`--control`, each must make compare fail and name the place): `via` deletes one
  Via1 from the top cell (a net split), `short` draws a Metal2 bar between two neighbouring
  Via1 landings on distinct nets with standard-cell drivers (a short), `power` draws a
  Metal1 bar from a Via1 landing on a net with one standard-cell driver to the power rail at
  the nearest row boundary, touching nothing else on Metal1 (a short to power).

compare (exit status 1 on any difference)
  - Cells are paired by placement (the DEF's component corner equals the cell's boundary
    corner), never by name; every DEF component must have a cell there and the reverse.
  - The cell the geometry found must be the netlist's cell.
  - Every net of the netlist must meet exactly one extracted net on its pins, and every
    extracted net exactly one netlist net (the netlist's `assign` aliases are one net).
  - Every shape of a pin is on one net: one name can label several shapes (36 of each SRAM's
    are VDD!). A rail shape the wiring does not reach counts as an open unless the macro's own
    metal joins it to one that is reached, which extract works out from the macro's GDS; it
    prints how many are reached.
  - Every power pin is on VPWR or VGND, and no other pin is on a net a power pin is on (the
    net matching above leaves power pins out, so a signal shorted to a rail alone would
    otherwise match: found in the 3.4.1 review, F041); every port label names the netlist
    net of that name.
  - No cell's unlabelled shapes are reached from outside it (a short into the cell, which
    the pin matching cannot see).

verilog
  Refused first: a net with two outputs on it (a short), an input on a net with no output,
  SRAM data output or port (an open), a pin other than a power pin on a power net (a short
  to power) and wiring that reaches a cell's unlabelled shapes (a short into the cell),
  none of which a netlist could state. Then the extracted
  netlist as gate-level Verilog for formal/equiv.sh: cells named by position, nets by
  extraction id, ports by their labels, power pins left out. Three names come from
  structure, because equiv.sh cuts there: rst_n_s, the output of the reset synchroniser's
  second flip-flop (the only flip-flop reset from rst_n through buffers whose D comes,
  through buffers, from the Q of the other one, whose D is tied high), and the two SRAM
  macros, each the only cell of its type (u_tape.sram, u_sram.g_whole.u0.sram, as the RTL).

Needs the klayout Python module (pip install klayout).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict

CONDUCTORS = [((8, 0), (8, 2)), ((19, 0),), ((10, 0), (10, 2)), ((29, 0),), ((30, 0), (30, 2)),
              ((49, 0),), ((50, 0), (50, 2))]          # Metal1, Via1, ... Metal4 (drawing, pin)
TEXT = {(8, 25): 0, (10, 25): 2, (30, 25): 4, (50, 25): 6}  # label layer -> conductor index
STD_KEEP = [(8, 0), (8, 2)]                         # a standard cell's abstract: its Metal1
MACRO_KEEP = [(8, 2), (10, 2), (30, 2), (50, 2)]    # a macro's abstract: its pin shapes
PORT_TEXT = (50, 25)                                # the top cell's port labels
BOUNDARY = (189, 4)                                 # prBoundary: the placement boundary
POWER_PINS = {"VDD": "VPWR", "VSS": "VGND", "VDD!": "VPWR", "VDDARRAY!": "VPWR", "VSS!": "VGND"}
MACRO_RTL = {"RM_IHPSG13_1P_256x32_c2_bm_bist": "u_tape.sram",
             "RM_IHPSG13_1P_1024x32_c2_bm_bist": "u_sram.g_whole.u0.sram"}
OUT_PINS = {"X", "Y", "Q", "Q_N", "L_HI", "L_LO"}
BUFFER = re.compile(r"^sg13cmos5l_(buf_\d+|dlygate\w+)$")


# ---- extract ---------------------------------------------------------------------------------

class GeometryHash:
    """A cell's hash: its shapes (texts left out) and its instances' hashes and placements."""

    def __init__(self, layout):
        self.ly, self.memo = layout, {}

    def __call__(self, cell) -> str:
        if cell.cell_index() in self.memo:
            return self.memo[cell.cell_index()]
        items = []
        for li in self.ly.layer_indexes():
            info = self.ly.get_info(li)
            for s in cell.shapes(li).each():
                if not s.is_text():
                    items.append(f"{info.layer}/{info.datatype}:{s.polygon}")
        for inst in cell.each_inst():
            arr = f"x{inst.na},{inst.nb},{inst.da},{inst.db}" if inst.is_regular_array() else ""
            items.append(f"i:{self(inst.cell)}@{inst.cplx_trans}{arr}")
        h = hashlib.sha256("\n".join(sorted(items)).encode()).hexdigest()[:24]
        self.memo[cell.cell_index()] = h
        return h


def labels(layout, cell, layers):
    out = []
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        if (info.layer, info.datatype) in layers:
            for s in cell.shapes(li).each():
                if s.is_text():
                    out.append((s.text.string, (info.layer, info.datatype),
                                s.text.trans.disp.x, s.text.trans.disp.y))
    return out


def references(stdcells: str, macros: list[str]):
    import klayout.db as kdb
    refs, joined = {}, {}
    lib = kdb.Layout()
    lib.read(stdcells)
    h = GeometryHash(lib)
    for c in lib.each_cell():
        refs[h(c)] = ("std", c.name, labels(lib, c, [(8, 25)]))
    for path in macros:
        m = kdb.Layout()
        m.read(path)
        top = m.top_cells()[0]
        labs = labels(m, top, list(TEXT))
        refs[GeometryHash(m)(top)] = ("macro", top.name, labs)
        joined[top.name] = joined_inside(m, top, labs)
    return refs, joined


def joined_inside(ly, top, labs) -> set[str]:
    """The power pins whose labelled shapes the macro itself puts on one net, by its own metal
    (the same layers as the chip's): wiring any one of them wires them all."""
    import klayout.db as kdb
    top.flatten(True)
    l2n, cond = connect_layout(ly, top)
    nets = defaultdict(set)
    for text, layer, x, y in labs:
        n = l2n.probe_net(cond[TEXT[layer]], kdb.Point(x, y))
        nets[text].add(n.cluster_id if n else None)
    return {p for p, ns in nets.items() if p in POWER_PINS and len(ns) == 1 and None not in ns}


def via_landings(top):
    vias = [((inst.dcplx_trans.disp.x, inst.dcplx_trans.disp.y), inst)
            for inst in top.each_inst() if inst.cell.name == "VIA_Via1_YY"]
    vias.sort(key=lambda entry: entry[0])
    if not vias:
        raise SystemExit("control: no Via1 cells in the top cell")
    return vias


def add_short(ly, top, vias, l2n, metal2, cells, ports):
    import klayout.db as kdb
    # The writer must see two drivers on the joined net. Probe the clean
    # extraction before inserting metal: neighbouring vias can share a net.
    drivers = Counter(n for c in cells if c["kind"] == "std"
                      for p, n in c["pins"].items() if p in OUT_PINS and n is not None)
    rows = defaultdict(list)
    for (x, y), _ in vias:
        rows[round(y, 3)].append(x)
    for y in sorted(rows)[len(rows) // 2:]:
        xs = sorted(rows[y])
        for a, b in zip(xs, xs[1:]):
            if not 0.5 <= b - a <= 1.5:
                continue
            nets = [l2n.probe_net(metal2, kdb.DPoint(x, y).to_itype(ly.dbu)) for x in (a, b)]
            if None in nets:
                continue
            first, second = (net.expanded_name() for net in nets)
            if first == second or first in ports or second in ports:
                continue
            if drivers[first] != 1 or drivers[second] != 1:
                continue
            box = kdb.DBox(a, y - 0.1, b, y + 0.1)
            top.shapes(ly.layer(10, 0)).insert(box)
            return (f"control short: Metal2 bar {box} joins {first} and {second} "
                    f"at Via1 landings ({a:.3f}, {y:.3f}) and ({b:.3f}, {y:.3f}) um")
    raise SystemExit("control: no neighbouring Via1 landings on distinct driven nets")


def add_power(ly, top, vias, l2n, metal1, metal2, cells, ports):
    import klayout.db as kdb
    # A net with one standard-cell driver, joined to the power rail at the nearest row
    # boundary (the rows are the standard cells' boundary corners) by a Metal1 bar that
    # touches only two Metal1 shapes, the landing's and the rail, so nothing else joins.
    drivers = Counter(n for c in cells if c["kind"] == "std"
                      for p, n in c["pins"].items() if p in OUT_PINS and n is not None)
    rows = sorted({c["ll"][1] for c in cells if c["kind"] == "std"})
    height = min(b - a for a, b in zip(rows, rows[1:]) if b - a > 0)
    bounds = rows + [rows[-1] + height]
    for (x, y), _ in vias[len(vias) // 2:]:
        net = l2n.probe_net(metal2, kdb.DPoint(x, y).to_itype(ly.dbu))
        if net is None:
            continue
        name = net.expanded_name()
        if name in ports or drivers[name] != 1:
            continue
        for rail in (max((b for b in bounds if b < y), default=None),
                     min((b for b in bounds if b > y), default=None)):
            if rail is None:
                continue
            box = kdb.DBox(x - 0.08, min(y, rail), x + 0.08, max(y, rail))
            if metal1.interacting(kdb.Region(box.to_itype(ly.dbu))).merged().count() != 2:
                continue
            top.shapes(ly.layer(8, 0)).insert(box)
            return (f"control power: Metal1 bar {box} joins {name} to the rail at y = {rail:.3f} "
                    f"from its Via1 landing ({x:.3f}, {y:.3f}) um")
    raise SystemExit("control: no Via1 landing on a driven net with a clear path to a rail")


def extract(args) -> int:
    import klayout.db as kdb
    ly = kdb.Layout()
    ly.read(args.gds)
    top = ly.top_cells()[0]
    refs, joined = references(args.stdcells, args.macro)
    gh = GeometryHash(ly)
    placed = Counter(inst.cell.name for inst in top.each_inst())
    match = {}
    for name in placed:
        r = refs.get(gh(ly.cell(name)))
        if r:
            match[name] = r
    geometry = sorted(set(placed) - set(match))
    print(f"{len(placed)} cell types placed: {len(match)} matched by geometry "
          f"({sum(n == r[1] for n, r in match.items())} under the reference's name); "
          f"kept as geometry: {geometry}")
    if args.control == "via":
        vias = via_landings(top)
        (x, y), inst = vias[len(vias) // 2]
        inst.delete()
        print(f"control via: Via1 deleted at ({x:.3f}, {y:.3f}) um")

    prb = ly.find_layer(*BOUNDARY)
    corner = {}
    for name in placed:
        c = ly.cell(name)
        corner[name] = (c.bbox_per_layer(prb).to_dtype(ly.dbu)
                        if prb is not None and not c.shapes(prb).is_empty() else c.dbbox())
    for c in ly.each_cell():                        # every text out (the port labels below)
        for li in ly.layer_indexes():
            sh = c.shapes(li)
            texts = [s for s in sh.each() if s.is_text()]
            if c.cell_index() == top.cell_index() and \
                    (ly.get_info(li).layer, ly.get_info(li).datatype) == PORT_TEXT:
                continue
            for s in texts:
                sh.erase(s)
    for name, (kind, ref, labs) in match.items():
        c = ly.cell(name)
        keep = {ly.layer(*l) for l in (STD_KEEP if kind == "std" else MACRO_KEEP)}
        for li in ly.layer_indexes():
            if li not in keep:
                c.shapes(li).clear()
        c.clear_insts()
        for text, layer, x, y in labs:
            c.shapes(ly.layer(*layer)).insert(kdb.Text(text, kdb.Trans(x, y)))
    ly.cleanup()

    l2n, cond = connect_layout(ly, top)
    tc = l2n.netlist().circuit_by_name(top.name)
    cells = placed_cells(tc, match, corner, joined)
    for c in cells:
        if c["kind"] == "macro":
            print(f"{c['ref']}: rail shapes wired from outside: "
                  + ", ".join(f"{p} {a} of {b}" for p, (a, b) in sorted(c["rails"].items())))
    if args.control in ("short", "power"):
        ports = {n.expanded_name() for n in tc.each_net() if not n.expanded_name().startswith("$")}
        if args.control == "short":
            print(add_short(ly, top, via_landings(top), l2n, cond[2], cells, ports))
        else:
            print(add_power(ly, top, via_landings(top), l2n, cond[0], cond[2], cells, ports))
        del tc, cond, l2n
        l2n, _ = connect_layout(ly, top)
        tc = l2n.netlist().circuit_by_name(top.name)
        cells = placed_cells(tc, match, corner, joined)

    named = sorted(n.expanded_name() for n in tc.each_net() if not n.expanded_name().startswith("$"))
    with open(args.output, "w") as f:
        json.dump({"gds": args.gds, "control": args.control, "cells": cells, "ports": named}, f)
    print(f"extracted {len(cells)} cells, {sum(1 for _ in tc.each_net())} nets, "
          f"{len(named)} port labels -> {args.output}")
    return 0


def connect_layout(ly, top):
    import klayout.db as kdb
    l2n = kdb.LayoutToNetlist(kdb.RecursiveShapeIterator(ly, top, []))
    cond = []
    for k, group in enumerate(CONDUCTORS):
        regs = [l2n.make_polygon_layer(ly.layer(*l), f"c{k}_{i}") for i, l in enumerate(group)]
        r = regs[0]
        if len(regs) > 1:
            for extra in regs[1:]:
                r = r + extra
            l2n.register(r, f"c{k}")
        cond.append(r)
    for r in cond:
        l2n.connect(r)
    for a, b in zip(cond, cond[1:]):
        l2n.connect(a, b)
    for (layer, dt), k in TEXT.items():
        l2n.connect(cond[k], l2n.make_text_layer(ly.layer(layer, dt), f"t{layer}"))
    l2n.extract_netlist()
    return l2n, cond


def placed_cells(tc, match, corner, joined=None):
    cells, inside = [], {}
    for sc in tc.each_subcircuit():
        name = sc.circuit_ref().name
        if name not in match:
            continue                                 # via cells: geometry only
        shapes, inner = defaultdict(list), 0
        for p in sc.circuit_ref().each_pin():
            n = sc.net_for_pin(p.id())
            if p.name():                             # one name can label several shapes (an SRAM's
                shapes[p.name()].append(n.expanded_name() if n else None)   # rails): keep them all
            else:
                inner += 1                           # a shape with no pin label, reached from outside
        if name not in inside:
            # KLayout makes a pin only of a shape something outside reaches, so an unwired one is
            # missing, not None: count the cell's own nets of each name too
            inside[name] = Counter(n.name for n in sc.circuit_ref().each_net() if n.name)
        rails = {}
        for p, k in inside[name].items():
            if p in POWER_PINS:                      # (a signal pin may be unused, a rail may not)
                rails[p] = (len(shapes[p]), k)
                if not shapes[p] or p not in (joined or {}).get(match[name][1], ()):
                    shapes[p] += [None] * (k - len(shapes[p]))   # (else the macro joins them inside)
        pins = {p: next((n for n in ns if n), None) for p, ns in shapes.items()}
        apart = {p: sorted({n or "nothing" for n in ns}) for p, ns in shapes.items() if len(set(ns)) > 1}
        bb = corner[name].transformed(sc.trans)
        cells.append({"kind": match[name][0], "ref": match[name][1],
                      "ll": [round(bb.left, 4), round(bb.bottom, 4)], "pins": pins, "inner": inner, "apart": apart, "rails": rails})
    return cells


# ---- compare ---------------------------------------------------------------------------------

def read_netlist(path):
    """{instance: (cell, {pin: net})} and the `assign` aliases of a flat gate-level netlist."""
    src = open(path).read()
    alias = {rhs: lhs for lhs, rhs in
             re.findall(r"^\s*assign\s+(\\\S+|[\w$\[\]]+)\s*=\s*(\\\S+|[\w$\[\]]+)\s*;", src, re.M)}
    cells = {}
    for m in re.finditer(r"^\s*([A-Za-z_][\w$]*)\s+(\\\S+|[A-Za-z_][\w$\[\]]*)\s*\((.*?)\);",
                         src, re.M | re.S):
        cell, inst, body = m.groups()
        if cell in ("module", "input", "output", "inout", "wire", "assign"):
            continue
        pins = {}
        for p, val in re.findall(r"\.(\w+)\s*\(\s*(\{[^}]*\}|\\\S+|[^\s(){}]+)?\s*\)", body):
            if not val:
                continue
            if val.startswith("{"):                 # a bus, most significant bit first
                for k, b in enumerate(reversed([b.strip() for b in val[1:-1].split(",")])):
                    pins[f"{p}<{k}>"] = b
            else:
                pins[p] = val.strip()
        for p, n in pins.items():
            if re.match(r"\d+'[bhd]", n):
                raise SystemExit(f"{inst}.{p}: a constant in the netlist ({n}) is not handled")
            pins[p] = alias.get(n, n)
        cells[inst.lstrip("\\").strip()] = (cell, pins)
    return cells, alias


def read_def(path):
    text = open(path).read()
    units = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", text).group(1))
    sec = text[text.index("\nCOMPONENTS"):text.index("END COMPONENTS")]
    comps = {}
    for m in re.finditer(r"-\s+(\S+)\s+(\S+)\s+[^;]*?\+\s+(?:PLACED|FIXED)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)",
                         sec):
        name, cell, x, y = m.groups()
        name = name.replace("\\", "")              # DEF escapes [ ] in names, the netlist does not
        comps[name] = (cell, round(int(x) * 1000 / units), round(int(y) * 1000 / units))
    return comps


def compare(args) -> int:
    ext = json.load(open(args.extracted))
    at = {}
    for c in ext["cells"]:
        key = (round(c["ll"][0] * 1000), round(c["ll"][1] * 1000))
        at[key] = None if key in at else c         # two cells at one corner: ambiguous
    comps = read_def(args.def_)
    nl, alias = read_netlist(args.netlist)
    problems = []
    paired = {}
    for name, (cell, x, y) in comps.items():
        c = at.get((x, y))
        if c is None:
            what = "two GDS cells" if (x, y) in at else "no GDS cell"
            problems.append(f"{what} at ({x / 1000:.3f}, {y / 1000:.3f}) um for {name} ({cell})")
            continue
        paired[name] = c
        if c["ref"] != cell:
            problems.append(f"{name} at ({x / 1000:.3f}, {y / 1000:.3f}) um: the geometry is "
                            f"{c['ref']}, the netlist says {cell}")
    used = {id(c) for c in paired.values()}
    for c in ext["cells"]:
        if id(c) not in used:
            problems.append(f"GDS cell {c['ref']} at ({c['ll'][0]:.3f}, {c['ll'][1]:.3f}) um "
                            f"is no DEF component")
    s2e, e2s, where = defaultdict(set), defaultdict(set), {}
    npins = 0
    power = {n for c in paired.values() for p, n in c["pins"].items() if p in POWER_PINS and n}
    for name, (cell, pins) in nl.items():
        c = paired.get(name)
        if c is None:
            if name not in comps:
                problems.append(f"netlist instance {name} is not in the DEF")
            continue
        for p, net in pins.items():
            if p in POWER_PINS:
                continue
            if p not in c["pins"]:
                problems.append(f"{name}.{p}: no such pin in the GDS cell {c['ref']}")
                continue
            e = c["pins"][p]
            if e in power:
                problems.append(f"{name}.{p} at ({c['ll'][0]:.2f}, {c['ll'][1]:.2f}) um is on the "
                                f"power net {e}: a short to power (the netlist net is {net})")
            npins += 1
            s2e[net].add(e)
            e2s[e].add(net)
            where.setdefault((net, e), f"{name}.{p} at ({c['ll'][0]:.2f}, {c['ll'][1]:.2f}) um")
    for n, es in s2e.items():
        if len(es) > 1:
            problems.append(f"net {n} is split in the GDS: "
                            + "; ".join(where[(n, e)] for e in sorted(es)[:4]))
    for e, ns in e2s.items():
        if len(ns) > 1:
            problems.append(f"the GDS joins nets {', '.join(sorted(ns)[:4])}: "
                            + "; ".join(where[(n, e)] for n in sorted(ns)[:4]))
    for c in paired.values():
        for p, want in POWER_PINS.items():
            if p in c["pins"] and c["pins"][p] != want:
                problems.append(f"{c['ref']} at {c['ll']}: {p} on {c['pins'][p]}, not {want}")
        for p, ns in c.get("apart", {}).items():
            problems.append(f"{c['ref']} at {c['ll']}: the shapes labelled {p} are not on one net: {', '.join(ns[:4])}")
        if c.get("inner", 0):
            problems.append(f"{c['ref']} at {c['ll']}: wiring reaches {c['inner']} of its shapes "
                            f"that carry no pin label (a short into the cell)")
    for port in ext["ports"]:
        if port in ("VPWR", "VGND"):
            continue
        if (port in e2s and e2s[port] != {port}) or (port in s2e and s2e[port] != {port}):
            problems.append(f"port {port}: the label's net is {sorted(e2s.get(port, ()))}, "
                            f"the netlist's {sorted(s2e.get(port, ()))}")
    print(f"cells: {len(ext['cells'])} in the GDS, {len(comps)} in the DEF, {len(nl)} in the "
          f"netlist, {len(paired)} paired by placement; pins compared {npins}; nets "
          f"{len(s2e)} netlist, {len(e2s)} extracted; aliases {len(alias)}; port labels "
          f"{len(ext['ports'])}")
    for p in problems[:20]:
        print("  " + p)
    if len(problems) > 20:
        print(f"  ... {len(problems) - 20} more")
    print("SAME" if not problems else f"DIFFERENT ({len(problems)} differences)")
    return 0 if not problems else 1


# ---- verilog ---------------------------------------------------------------------------------

def verilog(args) -> int:
    ext = json.load(open(args.extracted))
    cells = ext["cells"]
    drivers, loads = {}, defaultdict(list)
    clash = []
    for k, c in enumerate(cells):
        for p, n in c["pins"].items():
            if p in POWER_PINS or n is None:
                continue
            if p not in OUT_PINS:
                loads[n].append((k, p))
            elif n in drivers:
                clash.append(f"{n}: {cells[drivers[n][0]]['ref']} at {cells[drivers[n][0]]['ll']} "
                             f"and {c['ref']} at {c['ll']} um")
            else:
                drivers[n] = (k, p)
    # Two outputs on one net is a short in the layout, and an input with no output, SRAM data
    # output or port on its net is an open: no netlist can say what either computes, so both
    # are refused here rather than resolved (one driver kept, or the input left free).
    if clash:
        raise SystemExit(f"{len(clash)} extra outputs on a driven net (a short): "
                         + "; ".join(clash[:5]))
    fed = set(drivers) | set(ext["ports"]) | {
        n for c in cells for p, n in c["pins"].items() if "DOUT" in p}
    opens = [f"{n}: {cells[k]['ref']}.{p} at {cells[k]['ll']} um"
             for n, ls in loads.items() if n not in fed for k, p in ls]
    if opens:
        raise SystemExit(f"{len(opens)} inputs on a net with no driver (an open): "
                         + "; ".join(opens[:5]))
    power = {n for c in cells for p, n in c["pins"].items() if p in POWER_PINS and n}
    tied = [f"{n}: {c['ref']}.{p} at {c['ll']} um" for c in cells
            for p, n in c["pins"].items() if p not in POWER_PINS and n in power]
    if tied:
        raise SystemExit(f"{len(tied)} pins on a power net (a short to power): " + "; ".join(tied[:5]))
    apart = [f"{c['ref']}.{p} at {c['ll']} um: {', '.join(ns[:4])}" for c in cells
             for p, ns in c.get("apart", {}).items()]
    if apart:
        raise SystemExit(f"{len(apart)} pins whose shapes are on different nets (an open): " + "; ".join(apart[:5]))
    inner = [f"{c['ref']} at {c['ll']} um ({c['inner']})" for c in cells if c.get("inner", 0)]
    if inner:
        raise SystemExit(f"{len(inner)} cells whose unlabelled shapes the wiring reaches "
                         "(a short into the cell): " + "; ".join(inner[:5]))
    is_buf = lambda k: bool(BUFFER.match(cells[k]["ref"]))       # noqa: E731

    def forward(net):
        seen, todo = set(), [net]
        while todo:
            n = todo.pop()
            if n not in seen:
                seen.add(n)
                todo += [cells[k]["pins"]["X"] for k, p in loads.get(n, ()) if is_buf(k) and p == "A"]
        return seen

    def source(net):
        while net in drivers:
            k, p = drivers[net]
            if not is_buf(k):
                return k, p
            net = cells[k]["pins"]["A"]
        return None

    reset = forward("rst_n")
    flops = [k for k, c in enumerate(cells) if c["ref"].startswith("sg13cmos5l_dfr")
             and c["pins"].get("RESET_B") in reset]
    first = [k for k in flops if (s := source(cells[k]["pins"]["D"]))
             and cells[s[0]]["ref"] == "sg13cmos5l_tiehi"]
    second = [k for k in flops if first and k != first[0]
              and source(cells[k]["pins"]["D"]) == (first[0], "Q")]
    if len(flops) != 2 or len(first) != 1 or len(second) != 1:
        raise SystemExit(f"reset synchroniser not found: {len(flops)} flip-flops reset from "
                         f"rst_n, {len(first)} fed high, {len(second)} fed from that one")
    rst = cells[second[0]]["pins"]["Q"]
    print(f"reset synchroniser: flip-flops at {cells[first[0]]['ll']} and "
          f"{cells[second[0]]['ll']} um; the second's Q is rst_n_s")
    ports = set(ext["ports"])
    name = lambda n: "rst_n_s" if n == rst else n if n in ports else "n" + re.sub(r"\W", "_", n)  # noqa: E731
    wires, body = set(), []
    for c in cells:
        conns, buses = [], defaultdict(dict)
        for p, n in sorted(c["pins"].items()):
            if p in POWER_PINS or n is None:
                continue
            v = name(n)
            if v not in ports:
                wires.add(v)
            m = re.match(r"(\w+)<(\d+)>$", p)
            if m:
                buses[m.group(1)][int(m.group(2))] = v
            else:
                conns.append(f".{p}({v})")
        for b, bits in sorted(buses.items()):
            if sorted(bits) != list(range(len(bits))):
                raise SystemExit(f"{c['ref']}.{b}: bits {sorted(bits)}")
            conns.append(f".{b}({{{', '.join(bits[k] for k in reversed(range(len(bits))))}}})")
        inst = "c_{}_{}".format(*(round(v * 1000) for v in c["ll"]))
        if c["kind"] == "macro":
            if sum(d["ref"] == c["ref"] for d in cells) != 1:
                raise SystemExit(f"{c['ref']} is placed more than once")
            inst = "\\" + MACRO_RTL[c["ref"]] + " "
        body.append(f" {c['ref']} {inst} ({', '.join(conns)});")
    decl = [" input clk;", " input ena;", " input rst_n;", " input [7:0] ui_in;",
            " input [7:0] uio_in;", " output [7:0] uio_oe;", " output [7:0] uio_out;",
            " output [7:0] uo_out;"]
    with open(args.output, "w", newline="\n") as f:
        f.write(f"// read back from {ext['gds']} by formal/gds_netlist.py: cells by geometry\n"
                "module tt_um_escapement (clk, ena, rst_n, ui_in, uio_in, uio_oe, uio_out, uo_out);\n"
                + "\n".join(decl) + "\n" + "".join(f" wire {w};\n" for w in sorted(wires))
                + "\n".join(body) + "\nendmodule\n")
    print(f"wrote {len(cells)} cells, {len(wires)} wires -> {args.output}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("gds")
    e.add_argument("--stdcells", required=True, help="the PDK's standard-cell GDS")
    e.add_argument("--macro", action="append", default=[], help="a macro's GDS (repeat)")
    e.add_argument("--control", choices=("none", "via", "short", "power"), default="none")
    e.add_argument("-o", "--output", required=True)
    c = sub.add_parser("compare")
    c.add_argument("extracted")
    c.add_argument("--def", dest="def_", required=True)
    c.add_argument("--netlist", required=True)
    v = sub.add_parser("verilog")
    v.add_argument("extracted")
    v.add_argument("-o", "--output", required=True)
    args = ap.parse_args()
    return {"extract": extract, "compare": compare, "verilog": verilog}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
