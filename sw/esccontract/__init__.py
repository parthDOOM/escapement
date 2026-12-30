"""Timed protocol contracts: what a peer may do, what the chip must do in return.

A contract (YAML, `contracts/*.yaml`) states one operation as rules on the wire. Each rule
has a bound (`min` or `max`, a time with a unit), its source and, where it matters, the
modelling assumption behind it. `load()` reads it and converts every time to core ticks
at the contract's clock: a minimum rounds up, a maximum down. That is the strict side for the
chip's own rules. For the peer's it is the lenient side, by less than a tick: a peer time that is
no whole number of ticks is judged up to a tick inside what the contract allows
(docs/28-CONTRACTS.md). Three parties use the result, and none of them reads the others' code:

  oracle   (esccontract.oracle)   checks rules on pin observations, knowing nothing of
                                  the program that produced them;
  compiler (esccontract.i2c)      writes firmware for the contract, and refuses with a
                                  reason when no program in its search space fits;
  checker  (esccontract.structure) reads the decoded instruction words and checks the
                                  conditions under which one bounded run covers every
                                  peer choice.

A contract rule table for the documentation comes from `rule_rows()`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / "contracts"
UNITS = {"s": Fraction(1), "ms": Fraction(1, 10**3), "us": Fraction(1, 10**6), "ns": Fraction(1, 10**9)}
SECTIONS = ("controller", "peer", "timeout", "analog")
# The rules each protocol's oracle and compiler read (oracle.py and i2c.py; spi_oracle.py and
# spi.py), by the clock pin's name. A rule of another name would be carried and never checked,
# so from_dict refuses it. The analog section's are free: no digital check reads them.
RULES = {
    "SCL": {"controller": {"reply", "t_buf", "t_hd_dat", "t_hd_sta", "t_high", "t_low", "t_period",
                           "t_period_max", "t_su_dat", "t_su_sta", "t_su_sto"},
            "peer": {"data_valid", "hold", "release"},
            "timeout": {"after", "irq_within", "release_within"}},
    "SCK": {"controller": {"t_hold", "t_release", "t_setup"},
            "peer": {"t_idle", "t_lag", "t_lead", "t_sck_high", "t_sck_low"}, "timeout": set()},
}
KEYS = {"contract", "title", "clock_hz", "context", "pins", "command", "reply", "reference", "bank",
        "mode", "memory", *SECTIONS}


class ContractError(ValueError):
    pass


@dataclass(frozen=True)
class Rule:
    section: str
    name: str
    kind: str                       # "min" or "max"
    text: str                       # as written, e.g. "1760 ns"
    seconds: Fraction
    ticks: int                      # a minimum rounded up, a maximum down
    source: str
    assumption: str = ""


@dataclass
class Contract:
    name: str
    title: str
    clock_hz: int
    context: int
    pins: dict
    command: dict
    reply: str
    rules: dict = field(default_factory=dict)       # "section.name" -> Rule
    irq: int = 0
    path: str = ""
    reference: dict = field(default_factory=dict)
    options: dict = field(default_factory=dict)      # protocol-specific keys (bank, mode, ...)

    def ticks(self, key: str) -> int:
        return self.rules[key].ticks

    @property
    def tick_ns(self) -> Fraction:
        return Fraction(10**9, self.clock_hz)


def parse_time(text) -> Fraction:
    """'1760 ns' -> seconds, exactly. A bare number is refused: every time needs a unit."""
    parts = str(text).split()
    if len(parts) != 2 or parts[1] not in UNITS:
        raise ContractError(f"time {text!r} needs a value and one of {', '.join(UNITS)}")
    return Fraction(parts[0]) * UNITS[parts[1]]


def to_ticks(seconds: Fraction, clock_hz: int, kind: str) -> int:
    exact = seconds * clock_hz
    return math.ceil(exact) if kind == "min" else math.floor(exact)


def _rule(section, name, spec, clock_hz) -> Rule:
    if not isinstance(spec, dict):
        raise ContractError(f"{section}.{name}: a rule is a mapping with min or max")
    kinds = [k for k in ("min", "max") if k in spec]
    if len(kinds) != 1 or not spec.get("source"):
        raise ContractError(f"{section}.{name}: give exactly one of min or max, and a source")
    kind = kinds[0]
    unknown = set(spec) - {kind, "source", "assumption"}
    if unknown:
        raise ContractError(f"{section}.{name}: unknown keys {sorted(unknown)}")
    seconds = parse_time(spec[kind])
    if seconds < 0:
        raise ContractError(f"{section}.{name}: negative time")
    return Rule(section, name, kind, str(spec[kind]), seconds, to_ticks(seconds, clock_hz, kind),
                spec["source"], spec.get("assumption", ""))


def from_dict(data: dict, path: str = "") -> Contract:
    for key in ("contract", "title", "clock_hz", "pins", "controller", "peer"):
        if key not in data:
            raise ContractError(f"contract needs {key!r}")
    if unknown := set(data) - KEYS:
        raise ContractError(f"unknown sections {sorted(unknown)}")
    known = next((RULES[p] for p in RULES if p in data["pins"]), None)
    if known is None:
        raise ContractError(f"pins name neither {' nor '.join(RULES)}: no protocol to check")
    clock = int(data["clock_hz"])
    if clock <= 0:
        raise ContractError("clock_hz must be positive")
    rules = {}
    irq = None
    for section in SECTIONS:
        for name, spec in (data.get(section) or {}).items():
            if section == "timeout" and name == "irq":
                irq = int(spec)
                continue
            if section != "analog" and name not in known[section]:
                raise ContractError(f"{section}.{name}: no check reads a rule of this name "
                                    f"({', '.join(sorted(known[section])) or 'none here'})")
            rule = _rule(section, name, spec, clock)
            rules[f"{section}.{name}"] = rule
    if "timeout" in data and (irq is None or not 0 <= irq <= 0xFF):
        raise ContractError("timeout.irq must be an 8-bit IRQ code")
    contract = Contract(data["contract"], data["title"], clock, int(data.get("context", 0)), dict(data["pins"]),
                        dict(data.get("command") or {}), str(data.get("reply", "")), rules, irq or 0, str(path),
                        dict(data.get("reference") or {}))
    contract.options = {k: data[k] for k in ("bank", "mode", "memory") if k in data}
    return contract


def load(path) -> Contract:
    path = Path(path)
    try:
        d = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise ContractError(str(e)) from e
    if not isinstance(d, dict):
        raise ContractError("not a contract")
    return from_dict(d, path.as_posix())


def edited(contract: Contract, **times) -> Contract:
    """A copy with some rule bounds replaced, e.g. edited(c, **{"controller.t_low": "1.3 us"})."""
    rules = dict(contract.rules)
    for key, text in times.items():
        old = rules[key]
        seconds = parse_time(text)
        rules[key] = Rule(old.section, old.name, old.kind, text, seconds,
                          to_ticks(seconds, contract.clock_hz, old.kind), "edited: " + old.source, old.assumption)
    return Contract(contract.name, contract.title, contract.clock_hz, contract.context, contract.pins,
                    contract.command, contract.reply, rules, contract.irq, contract.path, contract.reference,
                    dict(contract.options))


def rule_rows(contract: Contract) -> list[dict]:
    """One row per rule: the requirements table of the documentation."""
    return [{"rule": key, "bound": f"{r.kind} {r.text}", "ticks": r.ticks,
             "source": r.source, "assumption": r.assumption,
             "checked_by": "carried (analog)" if r.section == "analog" else "oracle"}
            for key, r in contract.rules.items()]


def reference_image(contract):
    """Assemble the contract's hand-written reference firmware with its defines."""
    from escasm import assemble
    ref = contract.reference
    if not ref:
        raise ContractError("the contract names no reference firmware")
    src = ROOT / ref["source"]
    module = src.stem
    text = "".join(f".equ {module}.{k}, {v}\n" for k, v in ref.get("defines", {}).items())
    return assemble(text + f'.include "{src.name}"\n', base_dir=src.parent, name=f"{module}_reference.asm")
