"""Writes chip.yaml for a design: which ports it really uses, its clock, its reset, and a pin for each.

The files and the top module come from a Tiny Tapeout `info.yaml` in the folder, if there is one,
or else from the Verilog files themselves. Everything written can be changed by hand afterwards.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from .netlist import Unsupported, run_yosys

FFS = ("$dff", "$adff", "$dffe", "$sdff", "$sdffe", "$sdffce", "$adffe", "$dffsr", "$dffsre", "$aldff", "$aldffe")
CLOCK = re.compile(r"clk|clock|sck|sclk|scl\b", re.I)
RESET = re.compile(r"rst|reset|clr|clear", re.I)


def sources(folder: Path, top: str | None = None) -> tuple[list[str], str | None, dict]:
    """The Verilog files, the top module if somebody names it, and what info.yaml says."""
    folder = Path(folder)
    info = {}
    for f in (folder / "info.yaml", folder.parent / "info.yaml"):
        if f.exists():
            info = yaml.safe_load(f.read_text(encoding="utf-8", errors="replace").replace("\t", "  ")) or {}
            break
    proj = info.get("project", {}) or {}
    base = folder / "src" if (folder / "src").is_dir() else folder
    names = [str(x) for x in proj.get("source_files") or () if str(x).endswith((".v", ".sv"))]
    files = [base / x for x in names if (base / x).exists()]
    if not files:
        files = [f for p in ("*.v", "*.sv") for f in sorted(base.glob(p)) if not re.search(r"(^|_)(tb|test)", f.stem)]
    if not files:
        raise Unsupported("no Verilog files")
    return [f.relative_to(folder).as_posix() for f in files], top or proj.get("top_module") or None, info


def key_of(port: str, width: int, i: int) -> str:
    return port if width == 1 else f"{port}[{i}]"


def top_of(data: dict) -> str:
    return next(n for n, m in data["modules"].items() if int(m.get("attributes", {}).get("top", "0"), 2))


class Ports:
    """What the netlist of a design says about its port bits."""

    def __init__(self, data: dict):
        self.m = data["modules"][top_of(data)]
        self.inputs: dict[int, str] = {}         # net -> input port bit
        self.outputs: dict[str, object] = {}     # output port bit -> net or constant
        for p, d in self.m["ports"].items():
            if d["direction"] == "inout":
                raise Unsupported(f"an inout port ({p}): value and enable have to be ports of their own")
            for i, b in enumerate(d["bits"]):
                k = key_of(p, len(d["bits"]), i)
                if d["direction"] == "input":
                    self.inputs[b] = k
                else:
                    self.outputs[k] = b
        self.by: dict[int, str] = {}             # net -> the cell that drives it
        for cn, c in self.m["cells"].items():
            for p, bits in c["connections"].items():
                if c["port_directions"][p] == "output":
                    for b in bits:
                        self.by[b] = cn

    def cone(self, nets) -> tuple[set[str], set[int]]:
        """The cells and the input nets that some nets depend on, through registers too."""
        cells, ins, seen, todo = set(), set(), set(), [b for b in nets if isinstance(b, int)]
        while todo:
            b = todo.pop()
            if b in seen:
                continue
            seen.add(b)
            if b in self.inputs:
                ins.add(b)
            cn = self.by.get(b)
            if cn and cn not in cells:
                cells.add(cn)
                c = self.m["cells"][cn]
                for p, bits in c["connections"].items():
                    if c["port_directions"][p] == "input":
                        todo += [x for x in bits if isinstance(x, int)]
        return cells, ins

    def clocks(self, cells) -> set[tuple[object, bool]]:
        out = set()
        for cn in cells:
            c = self.m["cells"][cn]
            P, con = c["parameters"], c["connections"]
            if c["type"] in FFS:
                out.add((con["CLK"][0], bool(int(P["CLK_POLARITY"], 2))))
            elif c["type"] == "$mem_v2":
                for i, b in enumerate(con["WR_CLK"]):
                    out.add((b, bool(int(P["WR_CLK_POLARITY"], 2) >> i & 1)))
        return out

    def resets(self, cells) -> dict[object, bool]:
        """Nets that reset registers directly, and whether they do it high."""
        return {c["connections"]["ARST"][0]: bool(int(c["parameters"]["ARST_POLARITY"], 2))
                for c in (self.m["cells"][cn] for cn in cells) if "ARST" in c["connections"]}


def reset_level(name: str, resets: dict[str, bool]) -> int:
    """The level of a reset input that resets."""
    if name in resets:
        return int(resets[name])
    return 0 if re.search(r"(_n|_ni|n|_b|_l)(\[\d+\])?$", name, re.I) and not name.lower().endswith("in") else 1


TOO_MANY = ("{} pins wanted ({} in, {} out, {} two-way), and there are eight that go both ways, five inputs and five "
            "outputs: leave some outputs out (--drop), or tie inputs in chip.yaml")


def place(ins: list[str], outs: list[str], both: list[str]) -> dict[str, str]:
    """A pin for every signal. Bank A has eight two-way pins, bank B five inputs and, on other
    package pins, five outputs."""
    a, b = [f"A{i}" for i in range(8)], [f"B{i}" for i in range(5)]
    n = len(ins) + len(outs) + len(both)
    if n <= 8:
        return dict(zip([*both, *outs, *ins], a))
    if len(both) > 8 or len(ins) + len(outs) + len(both) > 18:
        raise Unsupported(TOO_MANY.format(n, len(ins), len(outs), len(both)))
    if not both and len(ins) <= 5 and len(outs) <= 8:
        return {**dict(zip(outs, a)), **dict(zip(ins, b))}
    left = a[len(both):]
    if len(ins) <= 5 and len(outs) <= len(left):
        return {**dict(zip([*both, *outs], a)), **dict(zip(ins, b))}
    if len(outs) <= 5 and len(ins) <= len(left):
        return {**dict(zip([*both, *ins], a)), **dict(zip(outs, b))}
    if max(0, len(ins) - 5) + max(0, len(outs) - 5) > len(left):
        raise Unsupported(TOO_MANY.format(n, len(ins), len(outs), len(both)))
    r = dict(zip(both, a))
    r.update(zip(ins[:5], b))
    r.update(zip(outs[:5], b))
    r.update(zip([*ins[5:], *outs[5:]], left))
    return r


def natural(k: str):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", k)]


def draft(folder: Path, yosys: str, out: Path, top: str | None = None, clock: str | None = None,
          drop: tuple[str, ...] = ()) -> tuple[dict, dict]:
    """(spec, netlist)."""
    folder = Path(folder)
    files, top, info = sources(folder, top)
    spec: dict = {"files": files, "top": top}
    if (folder / "src").is_dir():
        spec["include"] = ["src"]
    data = run_yosys(folder, spec, out, yosys)
    if not top:
        spec["top"] = top_of(data)
    ports = Ports(data)

    # an output that never changes needs no pin, nor one whose enable is constantly off
    oe_of: dict[str, str] = {}
    for k in ports.outputs:
        m = re.fullmatch(r"(\w*?)_?(oe|en|oeb)(\[\d+\])?", k)
        if m:
            for v in (f"{m[1]}_out{m[3] or ''}", f"{m[1]}_o{m[3] or ''}"):
                if v in ports.outputs:
                    oe_of[v] = k
    on = lambda b: isinstance(b, int)      # noqa: E731
    keep_out, keep_two, enables = [], [], {}
    twin_of = lambda k: re.sub(r"_(out|o)(\[\d+\])?$", lambda m: f"_{'in' if m[1] == 'out' else 'i'}{m[2] or ''}", k)      # noqa: E731
    for k, b in ports.outputs.items():
        if k in oe_of.values() or k in drop or k.split("[")[0] in drop:
            continue
        e = ports.outputs.get(oe_of.get(k, ""), "1")
        if on(e):
            keep_two.append(k)
            enables[k] = oe_of[k]
        elif e == "1" and on(b):
            keep_out.append(k)
    if not keep_out and not keep_two:
        raise Unsupported("no output ever changes")
    cells, nets = ports.cone([ports.outputs[k] for k in keep_out + keep_two] + [ports.outputs[e] for e in enables.values()])
    used = {ports.inputs[b] for b in nets}
    title = (info.get("project", {}) or {}).get("title") or (info.get("documentation", {}) or {}).get("title")
    if title:
        spec["title"] = str(title).strip()

    # clocks
    cs = ports.clocks(cells)
    names = {ports.inputs[b] for b, _ in cs if b in ports.inputs}
    primary = None
    if clock is None:
        if not cs:
            clock = "pins"                       # no register: the outputs follow the pins
        elif len({c for c in cs if c[0] in ports.inputs}) == 1:
            clock = "timer"
        else:
            clock = "pins"
    spec["clock"] = clock
    if clock == "timer":
        primary = next((n for n in sorted(names, key=lambda n: (n not in ("clk", "ena"), not CLOCK.search(n), n))), None)
        if primary is None:
            raise Unsupported("no clock input")
        spec["clk"] = primary
        used.discard(primary)

    # the reset: applied by the program itself when it starts
    rs = {ports.inputs[b]: hi for b, hi in ports.resets(cells).items() if b in ports.inputs}
    cand = sorted((n for n in used if RESET.search(n) or n in rs), key=lambda n: (n not in rs, n))
    tie = {"ena": 1} if "ena" in used else {}
    used.discard("ena")
    if clock == "timer" and cand:
        r = cand[0]
        spec["reset"] = {r: reset_level(r, rs)}
        used.discard(r)
    if tie:
        spec["tie"] = tie

    # two-way pins: an input and an output of the same package pin, which the design may also read back
    keep_two += [k for k in keep_out if k in oe_of and twin_of(k) in used]
    keep_out = [k for k in keep_out if k not in keep_two]
    twin = {k: twin_of(k) for k in keep_two}
    both = sorted(keep_two, key=natural)
    ins = sorted(used - set(twin.values()), key=natural)
    at = place(ins, sorted(keep_out, key=natural), both)
    pins = {}
    for k in both:
        if twin[k] in used:
            pins[twin[k]] = at[k]
        pins[k] = at[k]
        if k in enables:
            pins[enables[k]] = at[k] + ".oe"
    for k in ins + sorted(keep_out, key=natural):
        pins[k] = at[k]
    spec["pins"] = pins
    od = sorted(at[k] for k in both if k in enables and ports.outputs[k] == "0")
    if od:
        spec["open_drain"] = od
    # unnamed output bits: all of a port, or the bits that are left
    unused = []
    for p, d in ports.m["ports"].items():
        if d["direction"] == "output":
            ks = [key_of(p, len(d["bits"]), i) for i in range(len(d["bits"]))]
            if any(k not in pins for k in ks):
                unused.append(p)
    if unused:
        spec["unused"] = unused
    return spec, data


def text(spec: dict, origin: dict | None = None) -> str:
    """The spec as a page a person can edit."""
    head = {k: v for k, v in (origin or {}).items() if v}
    notes = {"clock": {"timer": "the chip's own time: one step every PERIOD ticks", "pin": "one clock pin",
                       "pins": "any change of the pins is a step"}[spec["clock"]],
             "reset": "this level at the start, the other one from then on",
             "unused": "bits without a pin above: constant, or not wanted"}
    L = []
    for k, v in {**head, **spec}.items():
        if k == "pins":
            L.append("pins:")
            L += [f"  {yaml.safe_dump(a, default_style=chr(34) if '[' in a else None).strip().removesuffix('...').strip()}: {b}" for a, b in v.items()]
            continue
        s = f"{k}: " + yaml.safe_dump(v, default_flow_style=True, sort_keys=False, width=1000).strip().removesuffix("...").strip()
        L.append(f"{s:<27} # {notes[k]}" if k in notes else s)
    return "\n".join(L) + "\n"


def summary(spec: dict) -> str:
    """One line on what was decided."""
    pins = [v for v in spec["pins"].values() if not v.endswith(".oe")]
    clock = {"timer": f"its own clock ({spec.get('clk')})", "pin": "one clock pin", "pins": "any change of its pins is a step"}[spec["clock"]]
    reset = f", reset by the program at the start ({next(iter(spec['reset']))})" if spec.get("reset") else ""
    return f"{len(set(pins))} pins, {clock}{reset}"
