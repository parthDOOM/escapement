"""A definition in a project: a protocol of the user's own, from which the program is made. Two kinds. A timing table says what a
transmitter sends (sw/escgen), and a contract says what each side of an I2C bus owes the other (sw/esccontract). Both are JSON,
and what they cannot express is refused here by name."""
from __future__ import annotations

import json
from types import SimpleNamespace

from . import _ready  # noqa: F401
from ._home import HERE
from .problems import Problem
from .reading import fields, text, whole

import escgen  # noqa: E402
from esccontract import ContractError, from_dict  # noqa: E402
from esccontract.i2c import compile_contract  # noqa: E402

BEYOND = "a table says what is sent, at which times, for a word from the host; what depends on an answer needs a contract or a program of its own"


def _table(raw, project):
    try:
        fields(raw, "table", ["name", "title", "pins", "constants", "symbols", "frame"], ["asserts", "carrier", "packet"])
    except Problem as e:
        e.next = BEYOND
        raise
    if not text(raw["name"], "table.name").isidentifier() or len(raw["name"]) > 40:
        raise Problem("project.type", "has to be a plain name, as my_remote", field="table.name", actual=raw["name"])
    if not isinstance(raw["pins"], dict) or len(raw["pins"]) != 1:
        raise Problem("project.pin", "this template has one wire", field="table.pins", next="sw/escgen takes more, without a model of the other end")
    (name, pin), = raw["pins"].items()
    fields(pin, f"table.pins.{name}", ["pin", "idle"])
    whole(pin["pin"], f"table.pins.{name}.pin", 0, 7)
    whole(pin["idle"], f"table.pins.{name}.idle", 0, 1)
    return {**raw, "source": {"kind": "mailbox"}, "context": 0, "source_file": "table.json"}


def _table_source(project):
    t = project.definition
    try:
        made = escgen.generate(t)
    except (escgen.TableError, TypeError, AttributeError, KeyError, ValueError) as e:
        raise Problem("project.table", "the generator does not take this table", field=project.definition_file, actual=str(e), next=BEYOND) from None
    own = ".default CLK_KHZ, 25000"                            # (the source is one file, so its own default is what there is to set)
    if made.count(own) != 1:
        raise Problem("tool.generator", "the generated program has no clock to set", field=project.definition_file)
    return made.replace(own, f".default CLK_KHZ, {project.clock_hz // 1000}")


BLINDS = {"name": "my_remote", "title": "A remote for window blinds, 16 bits, one word a frame", "pins": {"TX": {"pin": 0, "idle": 0}},
          "constants": {"T": "CLK_KHZ * 3 // 10"},
          "symbols": {"start": [[{"TX": 1}, "12 * T"], [{"TX": 0}, "4 * T"]], "zero": [[{"TX": 1}, "T"], [{"TX": 0}, "3 * T"]],
                      "one": [[{"TX": 1}, "3 * T"], [{"TX": 0}, "T"]], "end": [[{"TX": 1}, "T"], [{"TX": 0}, "40 * T"]]},
          "frame": ["start", {"bits": 16, "order": "msb", "choose": ["zero", "one"]}, "end"]}


def _contract(raw, project):
    fields(raw, "contract", ["title", "controller", "peer", "timeout", "analog"])
    fixed = json.loads((HERE / "i2c-contract.json").read_text(encoding="utf-8"))["fixed"]
    try:
        return from_dict({**fixed, **raw, "clock_hz": project.clock_hz, "pins": {"SCL": project.pins["scl"], "SDA": project.pins["sda"]}})
    except (ContractError, TypeError, AttributeError, ValueError) as e:
        where, _, why = str(e).partition(": ")
        raise Problem("project.contract", why or where, field=f"{project.definition_file}: {where}" if why else project.definition_file,
                      next="docs/28-CONTRACTS.md has the rules that a contract can have") from None


def _contract_source(project):
    r = compile_contract(project.definition)
    if r.verdict != "PASS":
        raise Problem("build.refused", "no program of this kind keeps the contract", field=project.definition_file, actual=r.reason,
                      next="loosen the rule that it names, or take a faster clock")
    return r.source


def _contract_sample():
    return json.loads((HERE / "i2c-contract.json").read_text(encoding="utf-8"))["sample"]


TABLE = SimpleNamespace(file="table.json", parse=_table, source=_table_source, sample=lambda: BLINDS)
CONTRACT = SimpleNamespace(file="contract.json", parse=_contract, source=_contract_source, sample=_contract_sample)
