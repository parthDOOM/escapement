"""The puzzle chip's gate netlist, rebuilt from the puzzle's own GDS (the solution's extraction).

    python test/puzzle/extract_puzzle.py PUZZLE.gds SKY130_FD_SC_HD OUT_DIR

Writes OUT_DIR/netlist_geometry.json (every standard-cell instance with the net of each pin)
and OUT_DIR/pin_nets_geometry.json (the top-level pin labels' nets), the files gatenet.py and
the puzzle tests read. The method is the solution repository's (scripts/extract_connectivity.py,
unchanged in what it computes): the routing layers li1 to met5 are flattened and merged, each
via joins the shapes it touches above and below, and each pin of each placed cell is put on
the net its LEF shapes touch (cell_pins.py, from the pinned Sky130 library, in place of the
pickle the solution carried). A pin that touches nothing is "1'bz". The undriven net_589 is
another case: its two gate inputs are joined to each other by metal and to no driver, so they
share a net with no output on it.

Neither the puzzle's files nor this netlist are kept in this repository: CI fetches the
puzzle's GDS at a pinned commit and runs this (test/puzzle/fetch.sh).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import klayout.db as kdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cell_pins import cell_pins  # noqa: E402

ROUTING = {
    "li1": (67, 20),
    "mcon": (67, 44),
    "met1": (68, 20),
    "via1": (68, 44),
    "met2": (69, 20),
    "via2": (69, 44),
    "met3": (70, 20),
    "via3": (70, 44),
    "met4": (71, 20),
    "via4": (71, 44),
    "met5": (72, 20),
}
VIA_STACKS = (
    ("li1", "mcon", "met1"),
    ("met1", "via1", "met2"),
    ("met2", "via2", "met3"),
    ("met3", "via3", "met4"),
    ("met4", "via4", "met5"),
)
PIN_LAYERS = {"li1": "li1", "met1": "met1"}
LABELS = (70, 5)                       # the top-level pin labels, on met3


class UnionFind:
    def __init__(self, size: int):
        self.parent = list(range(size))

    def find(self, item: int) -> int:
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, left: int, right: int) -> None:
        left, right = self.find(left), self.find(right)
        if left != right:
            self.parent[right] = left


@dataclass
class Components:
    polygons: list
    nodes: list
    grid: dict


class GeometryExtractor:
    def __init__(self, gds: Path, catalogue: dict):
        self.layout = kdb.Layout()
        self.layout.read(str(gds))
        self.top = self.layout.top_cell()
        self.pin_catalogue = catalogue
        self.components: dict[str, Components] = {}
        self.uf: UnionFind | None = None
        self.grid_size = 2_000

    def _flattened_polygons(self, layer):
        index = self.layout.find_layer(*layer)
        region = kdb.Region()
        iterator = self.top.begin_shapes_rec(index)
        while not iterator.at_end():
            shape = iterator.shape()
            if shape.is_box() or shape.is_polygon() or shape.is_path():
                region.insert(shape.polygon.transformed(iterator.itrans()))
            iterator.next()
        return list(region.merged().each())

    def _grid(self, polygons):
        grid = defaultdict(list)
        for index, polygon in enumerate(polygons):
            box = polygon.bbox()
            for x in range(box.left // self.grid_size, box.right // self.grid_size + 1):
                for y in range(box.bottom // self.grid_size, box.top // self.grid_size + 1):
                    grid[x, y].append(index)
        return grid

    def _candidates(self, components, box):
        candidates = set()
        for x in range(box.left // self.grid_size, box.right // self.grid_size + 1):
            for y in range(box.bottom // self.grid_size, box.top // self.grid_size + 1):
                candidates.update(components.grid.get((x, y), ()))
        return [index for index in candidates if components.polygons[index].bbox().touches(box)]

    @staticmethod
    def _intersects(polygon, box) -> bool:
        left = kdb.Region()
        left.insert(polygon)
        right = kdb.Region()
        right.insert(box)
        return not (left & right).is_empty()

    def _touching_nodes(self, layer, box):
        components = self.components[layer]
        return [components.nodes[index] for index in self._candidates(components, box)
                if self._intersects(components.polygons[index], box)]

    def build(self) -> None:
        all_polygons = {name: self._flattened_polygons(layer) for name, layer in ROUTING.items()}
        self.uf = UnionFind(sum(len(items) for items in all_polygons.values()))
        offset = 0
        for name in ROUTING:
            polygons = all_polygons[name]
            self.components[name] = Components(polygons, list(range(offset, offset + len(polygons))),
                                               self._grid(polygons))
            offset += len(polygons)
        for lower, via, upper in VIA_STACKS:
            for index, via_polygon in enumerate(self.components[via].polygons):
                via_node = self.components[via].nodes[index]
                box = via_polygon.bbox()
                for neighbor in (lower, upper):
                    for node in self._touching_nodes(neighbor, box):
                        self.uf.union(via_node, node)

    def _pin_nodes(self, instance, cell, pin):
        nodes = []
        for pin_layer, boxes in self.pin_catalogue.get(cell, {}).get(pin, {}).items():
            routing_layer = PIN_LAYERS.get(pin_layer)
            if not routing_layer:
                continue
            for coords in boxes:
                box = kdb.Box(*(round(value / self.layout.dbu) for value in coords))
                nodes.extend(self._touching_nodes(routing_layer, instance.trans * box))
        return nodes

    def netlist(self):
        if self.uf is None:
            raise RuntimeError("build() must run first")
        roots, next_id = {}, 0

        def net_name(nodes):
            nonlocal next_id
            if not nodes:
                return "1'bz"
            root = self.uf.find(nodes[0])
            for node in nodes[1:]:
                self.uf.union(root, node)
            root = self.uf.find(root)
            if root not in roots:
                roots[root] = next_id
                next_id += 1
            return f"net_{roots[root]}"

        instances = []
        for index, instance in enumerate(self.top.each_inst()):
            cell = self.layout.cell(instance.cell_index).name
            if cell not in self.pin_catalogue:
                continue
            pins = {pin: net_name(self._pin_nodes(instance, cell, pin)) for pin in self.pin_catalogue[cell]}
            instances.append({"cell": cell, "inst": f"inst_{index}", "pins": pins})
        labels = {}
        for shape in self.top.shapes(self.layout.find_layer(*LABELS)).each():
            if not shape.is_text():
                continue
            p = shape.text.trans.disp
            labels[shape.text.string] = net_name(self._touching_nodes("met3", kdb.Box(p.x - 10, p.y - 10,
                                                                                     p.x + 10, p.y + 10)))
        return instances, labels


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("gds", type=Path)
    ap.add_argument("lib", type=Path, help="the sky130_fd_sc_hd library (cells/*/*.lef)")
    ap.add_argument("out", type=Path)
    args = ap.parse_args(argv)
    ex = GeometryExtractor(args.gds, cell_pins(args.lib))
    ex.build()
    netlist, labels = ex.netlist()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "netlist_geometry.json").write_text(json.dumps(netlist, indent=2) + "\n", newline="\n")
    (args.out / "pin_nets_geometry.json").write_text(json.dumps(labels, indent=2, sort_keys=True) + "\n",
                                                     newline="\n")
    print(f"{len(netlist)} standard-cell instances, {len(labels)} pin labels -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
