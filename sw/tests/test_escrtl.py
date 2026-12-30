"""Chips translated from their Verilog (sw/escrtl, test/chips, firmware/chips).

The judge is the original: vectors/ holds what each chip's own source did under Icarus on the
lists of test/chips/chip_stimuli.py. Here the first part of every list runs on the simulator;
test/chips/run.py plays all of it on the RTL of the whole chip, with every alignment of the clocks
and a few hundred planted changes.
"""

from __future__ import annotations

import copy
import gzip
import json
import random
import sys
from pathlib import Path

import pytest

from escasm import assemble
from escert import certify
from esciss import Machine
from escmodels.rtlchip import Player, differences
from escrtl import Unsupported, compile_chip, image_of, ir, load, read_chip
from escrtl.check import certified
from escrtl.explore import explore
from escrtl.model import Model
from sigrok_judge import SIGROK, decode, vcd

REPO = Path(__file__).resolve().parents[2]
CHIPS = REPO / "test" / "chips"
sys.path.insert(0, str(CHIPS))
from chip_stimuli import LISTS, i2c_transfer, rc5_frame, spi_transfer  # noqa: E402

NAMES = ("hc595", "rc5", "spi_pwm", "i2c_regs")
STEPS = {"hc595": 1800, "rc5": 1200, "spi_pwm": 900, "i2c_regs": 700}        # about ten seconds each


def source(name: str) -> str:
    return (REPO / "firmware" / "chips" / f"{name}.asm").read_text(encoding="utf-8")


def netlist(name: str) -> dict:
    return json.loads(gzip.decompress((CHIPS / name / "netlist.json.gz").read_bytes()))


def expected(name: str) -> tuple[list[int], list[str]]:
    v = json.loads(gzip.decompress((CHIPS / "vectors" / f"{name}.json.gz").read_bytes()))
    words = LISTS[name](v["seed"], v["steps"])
    assert len(words) == len(v["outputs"])
    return words, v["outputs"]


def play(name: str, words, text: str | None = None, record: bool = False):
    """The words on the pins of the program, at the shortest period it states."""
    return on_pins(load(CHIPS / name), assemble(text or source(name)), words, record)


def on_pins(chip, image, words, record: bool = False):
    p = Player(chip, image, words)
    a, history = p.bank_a, []
    if record:
        def a(t, out, oe):      # noqa: E306
            v = p.bank_a(t, out, oe)
            if t >= 0:
                history.append((v, p.drive(t, 1)))
            return v
    m = Machine(image, board=a, board_b=p.bank_b, record=False)
    m.run(p.end(), stop_when_idle=False)
    assert not m.ff.valid, m.ff
    return (p.seen, history, p.period) if record else p.seen


# ---- against the original

@pytest.mark.parametrize("name", NAMES)
def test_program_is_what_the_compiler_writes(name):
    p = compile_chip(load(CHIPS / name), two=False, seconds=1e9)
    assert p.text == source(name)
    assert p.words == p.image().used_words <= 512 and not p.more


@pytest.mark.parametrize("name", NAMES)
def test_netlist_is_read_like_the_original(name):
    words, want = expected(name)
    m = Model(load(CHIPS / name))
    assert differences([m.step(w) for w in words], want) == []


@pytest.mark.parametrize("name", NAMES)
def test_program_does_what_the_original_does(name):
    words, want = expected(name)
    n = STEPS[name]
    assert len(set(want[:n])) > 1                 # the outputs move
    assert differences(play(name, words[:n]), want[:n]) == []


@pytest.mark.parametrize("name", NAMES)
def test_no_output_can_be_late(name):
    certs = certify(assemble(source(name)), witness_trials=0)
    assert certs and all(c.status == "CHECKED" for c in certs), [str(c) for c in certs]


@pytest.mark.parametrize("name,cell,port", [("hc595", "$adff", "D"), ("rc5", "$sub", "B"), ("spi_pwm", "$eq", "B"), ("i2c_regs", "$eq", "B")])
def test_a_changed_netlist_is_told_apart(name, cell, port):
    """The control: one bit of the netlist changed, translated the same way, and the outputs differ."""
    data = netlist(name)
    cells = next(iter(data["modules"].values()))["cells"]
    spec, (words, want) = load(CHIPS / name).spec, expected(name)
    n, told = STEPS[name], 0
    for k in sorted(cells):
        if cells[k]["type"] != cell or told:
            continue
        d = copy.deepcopy(data)
        b = next(iter(d["modules"].values()))["cells"][k]["connections"][port]
        if cell == "$adff":
            b[0], b[1] = b[1], b[0]
        elif b[0] in ("0", "1"):
            b[0] = "10"[int(b[0])]
        else:
            continue
        chip = read_chip(d, spec, name)
        m = Model(chip)
        if differences([m.step(w) for w in words[:n]], want[:n]):
            assert differences(play(name, words[:n], compile_chip(chip, two=False, trials=30).text), want[:n])
            told += 1
    assert told


# ---- the chips at work

SEVEN = {0: 0x3F, 1: 0x06, 2: 0x5B, 3: 0x4F}


def byte(s: str) -> int:
    """The level of A7 .. A0 from a step's outputs, a pin that does not drive as 0."""
    return int("".join(v if e == "1" else "0" for v, e in zip(s[::2], s[1::2])), 2)


def test_hc595_shifts_latches_and_lets_go():
    words = [0, 1]
    for b in f"{0xA5:08b}":                       # the last bit in is Q0
        ser = 2 if b == "1" else 0
        words += [1 | ser, 1 | ser | 8, 1 | ser]
    before = len(words)
    words += [1 | 4, 1, 1 | 16, 1]                # RCK up, down (this copy latches here), G up, down
    s = play("hc595", words)
    assert byte(s[before - 1]) == 0 and byte(s[before + 1]) == 0xA5
    assert s[before + 2][1::2] == "00000000"      # G high: nobody drives Q
    assert s[before + 3] == "".join(b + "1" for b in f"{0xA5:08b}")


def test_rc5_counts_the_volume_keys():
    words, shown = [2, 2, 0], []
    control = 0
    for command in (16, 16, 16, 17, 35):          # up, up, up, down, another key
        control ^= 1
        words += [b << 2 for b in rc5_frame(control, 0, command)] + [0] * 4
        shown.append(len(words) - 1)
    s = play("rc5", words)
    assert [int(s[k][::2], 2) for k in shown] == [SEVEN[n] for n in (1, 2, 3, 2, 2)]


def test_spi_pwm_sets_a_level_and_reads_it_back():
    """The original answers one bit late: it loads the level at the first falling edge of the
    answer's byte, so a controller reads 64 as 32. The translation has to do the same."""
    head = [2 | 8] * 2 + spi_transfer([0x80 | 2, 64], 2) + spi_transfer([0x80 | 5, 200], 2) + spi_transfer([2, 0], 2)
    s, history, period = play("spi_pwm", head + [8] * 256, record=True)
    pwm = [byte(x) for x in s[len(head):len(head) + 255]]
    assert [sum(v >> ch & 1 for v in pwm) for ch in range(7)] == [0, 0, 64, 0, 0, 200, 0]
    if SIGROK:
        ch = {"sck": [b >> 2 & 1 for _, b in history], "cs": [b >> 3 & 1 for _, b in history],
              "mosi": [b >> 4 & 1 for _, b in history], "miso": [a >> 7 & 1 for a, _ in history]}
        spi = "spi:clk=sck:mosi=mosi:miso=miso:cs=cs"
        assert decode(vcd(ch, 20), spi, ["-A", "spi=mosi-data"]) == ["82", "40", "85", "C8", "02", "00"]
        assert decode(vcd(ch, 20), spi, ["-A", "spi=miso-data"])[-1] == "20"


def i2c_bytes(seen: list[str], words: list[int]) -> list[int]:
    """The bits on SDA in the middle of every SCL high phase, wired-AND."""
    bits, k = [], 0
    while k < len(words):
        if words[k] & 4:
            j = k
            while j < len(words) and words[j] & 4:
                j += 1
            if j - k < 12:
                m = k + 2
                bits.append(int(bool(words[m] & 2) and seen[m - 1][1] == "0"))
            k = j
        else:
            k += 1
    return bits


def test_i2c_regs_keeps_what_it_is_given():
    words = [6] * 3 + [39] * 10 + i2c_transfer(0x70, [2, 0x12, 0x34]) + i2c_transfer(0x70, [2], read=2) + i2c_transfer(0x21, [0])
    s, history, period = play("i2c_regs", words, record=True)
    assert all(x[0::2][0] == "0" for x in s)
    pulls = [k for k in range(1, len(s)) if s[k][1] == "1" and s[k - 1][1] == "0"]
    assert pulls and max(pulls) < len(words) - 200        # nothing for 0x21
    if SIGROK:
        ch = {"scl": [a >> 2 & 1 for a, _ in history], "sda": [a >> 1 & 1 for a, _ in history]}
        ann = decode(vcd(ch, 20), "i2c:scl=scl:sda=sda", ["-A", "i2c=address-read:address-write:data-read:data-write:ack:nack"])
        assert [a for a in ann if a not in ("Read", "Write")] == ["Address write: 70", "ACK", "Data write: 02", "ACK", "Data write: 12", "ACK", "Data write: 34", "ACK",
                       "Address write: 70", "ACK", "Data write: 02", "ACK",
                       "Address read: 70", "ACK", "Data read: 12", "ACK", "Data read: 34", "NACK",
                       "Address write: 21", "NACK", "Data write: 00", "NACK"]


# ---- what is refused

def test_refusals_name_the_reason():
    data, spec = netlist("hc595"), load(CHIPS / "hc595").spec
    with pytest.raises(Unsupported, match="two clocks"):
        read_chip(data, {**spec, "clock": "pin"}, "x")
    with pytest.raises(Unsupported, match="ui_in.*no pin and no tie"):
        read_chip(data, {**spec, "pins": {k: v for k, v in spec["pins"].items() if v != "B1"}}, "x")
    with pytest.raises(Unsupported, match="output uo_out"):
        read_chip(data, {**spec, "unused": []}, "x")
    d = copy.deepcopy(data)
    next(iter(next(iter(d["modules"].values()))["cells"].values()))["type"] = "$lut"
    with pytest.raises(Unsupported, match=r"\$lut"):
        read_chip(d, spec, "x")


# ---- designs nobody chose

RANDOM = json.loads(gzip.decompress((CHIPS / "random.json.gz").read_bytes()))


@pytest.mark.parametrize("k", range(len(RANDOM)))
def test_random_designs(k):
    """Random Verilog (test/chips/fuzz.py), held to what Icarus made of its netlist."""
    d = RANDOM[k]
    chip = read_chip(d["netlist"], d["spec"], d["name"])
    m = Model(chip)
    assert differences([m.step(w) for w in d["words"]], d["outputs"]) == []
    for two, trials in ((False, 0), (False, 20), *(((True, 0), (True, 20)) if chip.clock == "timer" else ())):
        p = compile_chip(chip, two=two, trials=trials, seconds=1e9)
        assert bool(p.more) == two
        image = p.image()
        assert certified(image) == ""
        assert differences(on_pins(chip, image, d["words"]), d["outputs"]) == []


@pytest.mark.parametrize("kept", (True, False))
def test_two_programs_are_faster(kept):
    """The largest chip as two programs, those kept in firmware/chips and new ones: shorter steps, and the same outputs."""
    chip = load(CHIPS / "i2c_regs")
    image = (image_of(source("i2c_regs_pair"), source("i2c_regs_pair_2")) if kept else
             compile_chip(chip, two=True, trials=60, seconds=1e9).image())
    assert certified(image) == ""
    assert image.symbols["PERIOD"] < (0.6 if kept else 0.85) * assemble(source("i2c_regs")).symbols["PERIOD"]
    words, want = expected("i2c_regs")
    assert differences(on_pins(chip, image, words[:500]), want[:500]) == []


def test_explore_reaches_the_decisions():
    """The search for inputs finds the I2C chip's address by itself."""
    words, covered, decisions = explore(load(CHIPS / "i2c_regs"), 6000, range(16, 24))
    assert covered >= 0.9 * decisions


# ---- the expressions

def test_simplified_expressions_keep_their_value():
    """Random expressions: what the constructors build equals the operators worked out directly."""
    r = random.Random(7)
    names = {"a": 4, "b": 4, "c": 1, "d": 8}

    def grow(w: int, depth: int):
        """(expression, function of the registers) of width w."""
        m = (1 << w) - 1
        kind = r.choice(("var", "const") if depth == 0 else
                        ("slice", "cat", "not", "and", "or", "xor", "add", "sub", "mul", "div", "mod", "shl", "shr", "mux", "mux", "eq", "lt", "var", "const"))
        if kind == "var":
            n = r.choice(list(names))
            return ir.zext(ir.var(n, names[n]), w), lambda v, n=n: v[n] & m
        if kind == "const" or kind in ("eq", "lt") and w > 1 or kind == "cat" and w == 1:
            k = r.getrandbits(w)
            return ir.const(k, w), lambda v: k
        if kind == "slice":
            lo = r.randrange(3)
            e, f = grow(w + lo + r.randrange(3), depth - 1)
            return ir.slice_(e, lo, w), lambda v: f(v) >> lo & m
        if kind == "cat":
            k = r.randrange(1, w)
            (e, f), (g, h) = grow(k, depth - 1), grow(w - k, depth - 1)
            return ir.cat(e, g), lambda v: f(v) | h(v) << k
        if kind == "not":
            e, f = grow(w, depth - 1)
            return ir.not_(e), lambda v: ~f(v) & m
        if kind in ("eq", "lt"):
            u = r.randrange(1, 6)
            (e, f), (g, h) = grow(u, depth - 1), grow(u, depth - 1)
            return (ir.eq(e, g), lambda v: int(f(v) == h(v))) if kind == "eq" else (ir.lt(e, g), lambda v: int(f(v) < h(v)))
        if kind in ("shl", "shr"):
            (e, f), (g, h) = grow(w, depth - 1), grow(r.randrange(1, 5), depth - 1)
            return ir.shift(kind, e, g), (lambda v: f(v) << h(v) & m) if kind == "shl" else (lambda v: f(v) >> h(v))
        (e, f), (g, h) = grow(w, depth - 1), grow(w, depth - 1)
        if kind in ("div", "mod"):               # by a number that is not 0
            k = r.randrange(1, m + 1)
            return ir.divide(kind, e, ir.const(k, w)), (lambda v: f(v) // k) if kind == "div" else (lambda v: f(v) % k)
        if kind == "mux":
            s, t = grow(1, depth - 1)
            return ir.mux(s, e, g), lambda v: h(v) if t(v) else f(v)
        op = {"and": lambda x, y: x & y, "or": lambda x, y: x | y, "xor": lambda x, y: x ^ y,
              "mul": lambda x, y: x * y & m, "add": lambda x, y: x + y & m, "sub": lambda x, y: x - y & m}[kind]
        return ir.mul(e, g) if kind == "mul" else (ir.arith if kind in ("add", "sub") else ir.bitop)(kind, e, g), lambda v: op(f(v), h(v))
    for _ in range(4000):
        e, f = grow(r.randrange(1, 9), 4)
        for _ in range(4):
            v = {n: r.getrandbits(w) for n, w in names.items()}
            assert ir.evaluate(e, v, 0) == f(v), (e, v)
