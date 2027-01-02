"""Reading a user's JSON: everything that could mean two things is refused, with the field's name."""
from __future__ import annotations

import json
import re

from .problems import Problem

LIMIT = 256 * 1024                       # bytes of a JSON file
DIGITS = 20                              # of a number: none here needs as many, and Python refuses to read very long ones


def load(raw, name, fractions=False):
    """The object in a JSON file. No duplicate fields, no NaN, and no fractions except in a record of a run."""
    if len(raw) > LIMIT:
        raise Problem("project.too-large", f"larger than {LIMIT:,} bytes", field=name)

    def once(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise Problem("project.duplicate-field", "given twice", field=f"{name}: {k}")
            out[k] = v
        return out

    def integer(s):
        if len(s) > DIGITS:
            raise Problem("project.out-of-range", "a number is too long", field=name, expected=f"at most {DIGITS} digits", actual=f"{len(s):,}")
        return int(s)

    def number(s):
        raise Problem("project.not-whole", "numbers here are whole", field=name, actual=s)

    try:
        out = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=once, parse_int=integer, parse_float=float if fractions else number, parse_constant=number)
    except UnicodeDecodeError:
        raise Problem("project.encoding", "not UTF-8", field=name) from None
    except json.JSONDecodeError as e:
        raise Problem("project.syntax", f"{e.msg}, line {e.lineno} column {e.colno}", field=name) from None
    except RecursionError:
        raise Problem("project.syntax", "nested too deeply", field=name) from None
    if not isinstance(out, dict):
        raise Problem("project.type", "has to be an object", field=name)
    return out


def fields(obj, where, required, optional=()):
    """Only the named fields, and all that are required."""
    if not isinstance(obj, dict):
        raise Problem("project.type", "has to be an object", field=where)
    names = [*required, *optional]
    for k in obj:
        if k not in names:
            raise Problem("project.unknown-field", "no such field", field=f"{where}.{k}",
                          expected="one of " + ", ".join(names))
    for k in required:
        if k not in obj:
            raise Problem("project.missing-field", "missing", field=f"{where}.{k}")


def whole(v, where, lo=None, hi=None, one_of=None):
    if isinstance(v, bool) or not isinstance(v, int):
        raise Problem("project.type", "has to be a whole number", field=where, actual=json.dumps(v))
    if one_of is not None and v not in one_of:
        raise Problem("project.unsupported-value", "not supported", field=where, actual=f"{v:,}",
                      expected=", ".join(f"{x:,}" for x in one_of))
    if lo is not None and not lo <= v <= hi:
        raise Problem("project.out-of-range", "out of range", field=where, expected=f"{lo:,} to {hi:,}", actual=f"{v:,}")
    return v


def text(v, where, one_of=None):
    if not isinstance(v, str):
        raise Problem("project.type", "has to be a string", field=where, actual=json.dumps(v))
    if one_of is not None and v not in one_of:
        raise Problem("project.unsupported-value", "not supported", field=where, actual=v, expected=", ".join(one_of))
    return v


def hexbytes(v, where, lo=0, hi=256):
    """"48 69 21": pairs of hexadecimal digits."""
    text(v, where)
    parts = v.split()
    for p in parts:
        if not re.fullmatch(r"[0-9A-Fa-f]{2}", p):
            raise Problem("project.hex", "bytes are pairs of hexadecimal digits, as 48 69 21", field=where, actual=p)
    if not lo <= len(parts) <= hi:
        raise Problem("project.out-of-range", "number of bytes", field=where, expected=f"{lo} to {hi}", actual=len(parts))
    return bytes(int(p, 16) for p in parts)


def spell(data):
    return bytes(data).hex(" ").upper()


def sequence(v, where, lo, hi):
    if not isinstance(v, list):
        raise Problem("project.type", "has to be a list", field=where)
    if not lo <= len(v) <= hi:
        raise Problem("project.out-of-range", "number of entries", field=where, expected=f"{lo} to {hi}", actual=len(v))
    return v
