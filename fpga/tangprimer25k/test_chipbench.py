"""chipbench.py without the boards: its input words, its state machines, its judge, and a control for each.

    python -m pytest -q test_chipbench.py

The translations run on the simulator and the originals under Icarus Verilog, each fed at the times at which the
Pico's PIO would. chiprehearse.py does the same with the whole lists and the complete chip's RTL.
"""
import json
import shutil
from types import SimpleNamespace

import chip_bundles
import chiprehearse
import pytest
from chiprehearse import CB, Iss, Original
from escrtl import load
from escrtl.model import Model
from chip_stimuli import i2c_transfer

ADDI = 0x14
STEPS = {"hc595": 600, "rc5": 700, "spi_pwm": 500, "i2c_regs": 320, "i2c_regs_2": 320}


@pytest.fixture(scope="module")
def chips(tmp_path_factory):
    d = tmp_path_factory.mktemp("chips")
    for name in chip_bundles.NAMES:              # each with lists as long as the test plays
        chip_bundles.write(d / name, None, STEPS[name], 2, only=(name,))
        for f in (d / name).iterdir():
            shutil.copy(f, d / f.name)
    return d


@pytest.fixture
def bench(chips, monkeypatch):
    def make(name, board):
        monkeypatch.setattr(CB, "DIR", str(chips))
        monkeypatch.setattr(CB, "STEPS", STEPS[name])
        return CB.Bench(board)
    return make


@pytest.mark.parametrize("name", CB.NAMES)
@pytest.mark.parametrize("phase", [0, 1])
def test_translations_are_what_the_lists_say(name, phase, bench):
    board = Iss()
    board.phase = phase
    assert CB.lists((name,), bench(name, board))


@pytest.mark.skipif(not shutil.which("iverilog"), reason="needs Icarus Verilog")
@pytest.mark.parametrize("name", CB.NAMES[:4])
def test_originals_are_what_the_lists_say(name, bench):
    board = Original()
    board.rise = 120
    assert CB.lists((name,), bench(name, board))


@pytest.mark.parametrize("name", ["hc595", "rc5", "spi_pwm"])
def test_too_fast_is_seen(name, bench):
    """limits() finds the period from which the pins are wrong, below the one that the program states."""
    b = bench(name, Iss())
    d = b.chip(name)
    assert b.digest(b.lists[0], d["period"])[:2] == list(d["digests"][0])
    assert any(b.digest(b.lists[0], p)[:2] != list(d["digests"][0]) for p in (d["period"] // 2, d["period"] // 3))


def test_a_changed_program_is_seen(bench, chips, capsys):
    """lists() and blocks() fail on a program with one word changed, and blocks() says where."""
    b = bench("hc595", Iss())
    b.board.original = True                      # a right chip stands in for the original
    assert CB.blocks(2, ("hc595",), b)
    b.board.original = False
    assert CB.blocks(2, ("hc595",), b)
    b.board.start = lambda: None
    good = b.board.load

    def wrong(d):
        w = list(d["words"])
        k = next(i for i, x in enumerate(w) if x >> 24 == ADDI and x & 0xFFFF)
        w[k] ^= 1
        good({**d, "words": w})
    b.board.load = wrong
    assert not CB.lists(("hc595",), b)
    assert not CB.blocks(2, ("hc595",), b)
    said = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert said[-1]["wrong"] and not said[-1]["PASS"] and said[0]["PASS"]
    with pytest.raises(RuntimeError, match="the original played"):
        CB.blocks(3, ("hc595",), b)


def test_changed_originals(bench, chips, capsys):
    """bugs(): a change that shows in the netlist shows on the pins, and a program that hides one is named."""
    b = bench("rc5", Iss())
    chip = load(chip_bundles.CHIPS / "rc5")
    ws = [chip_bundles.words_of(chip, 700 + k, STEPS["rc5"]) for k in range(2)]
    want = [chip_bundles.run_model(chip, w) for w in ws]
    some = list(chip_bundles.bugs("rc5", ws, want, trials=3, every=15))
    assert {any(e["shows"]) for e in some} == {True, False}
    (chips / "rc5.bugs").write_text("".join(json.dumps(e) + "\n" for e in some))
    assert CB.bugs(str(chips), ("rc5",), b)
    lie = next(e for e in some if any(e["shows"]))
    lie["shows"] = [False, False]
    (chips / "rc5.bugs").write_text(json.dumps(lie) + "\n")
    assert not CB.bugs(str(chips), ("rc5",), b)
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["odd"] == [lie["what"]]


def test_blocks_change_one_pin_at_a_time(chips):
    """hc595 has two clocks and a clear: pins that change together would be a race in any chip."""
    d = json.loads((chips / "hc595.json").read_text())
    b, n = (chips / "hc595.bin").read_bytes(), STEPS["hc595"]
    lists = [b[i:i + n] for i in range(0, len(b), n)]
    seen = set()
    for seed in range(40):
        w = bytearray(n)
        CB.splice(d, lists, seed, w)
        assert all(bin((x ^ y) & 31).count("1") <= 1 for x, y in zip(w, w[1:]))
        off = 0
        for x, y in zip(w, w[1:]):               # Q let go: nobody looks for some steps
            off = d["settle"] if y & 16 and not x & 16 else off - 1
            assert off <= 0 or y & 128 or not y & 16
        seen.add(bytes(w))
    assert len(seen) == 40
    again = bytearray(n)
    CB.splice(d, lists, 39, again)
    assert again == w


class Bus:
    """The Pico's I2C controller on the model of the chip's netlist."""
    def __init__(self, lost=False):
        self.m, self.high, self.lost = Model(load(chip_bundles.CHIPS / "i2c_regs")), 0, lost
        self.play([7, 7, 7] + [39] * 20)

    def play(self, words):
        seen, out = [], "0" * 4
        for w in words:
            out = self.m.step(w & (~2 if out[1] == "1" else 63))
            seen.append(bool(w & 2) and out[1] == "0")
        bits, k = [], 0
        while k < len(words):                    # SDA in the middle of every high of SCL
            j = k
            while j < len(words) and words[j] & 4:
                j += 1
            if 0 < j - k < 12:
                bits.append(seen[(j + k) // 2])
            k = max(j, k + 1)
        return bits

    def writeto(self, a, v):
        if a % 8 == 0 and self.play(i2c_transfer(a, list(v), low=12, high=8) + [39] * 20)[8] or a % 8:      # (a few, for the time it takes)
            raise OSError

    def writeto_mem(self, a, r, v):
        self.play(i2c_transfer(a, [r, *v]) + [39] * 20)

    def readfrom_mem(self, a, r, n):
        b = self.play(i2c_transfer(a, [r], read=n) + [39] * 20)[-9 * n:]
        v = [sum(x << 7 - i for i, x in enumerate(b[9 * k:9 * k + 8])) for k in range(n)]
        return bytes([v[0] ^ self.lost, *v[1:]])


class Idle(Iss):
    def start(self):
        pass

    def fault(self):
        return 0


@pytest.mark.parametrize("lost", [False, True])
def test_the_controllers_transfers(lost, chips, monkeypatch, capsys):
    monkeypatch.setattr(CB, "DIR", str(chips))
    bus, board = Bus(lost), Idle()
    board.high = lambda pin: sum(bus.m.step(39)[2] == "1" for _ in range(256)) * 1000 // 256
    assert CB.i2c(40, names=("i2c_regs",), bench=SimpleNamespace(board=board), bus=bus) == (not lost)
    said = json.loads(capsys.readouterr().out)
    assert said["scan"] == [0x70] and [a for a, _ in said["level_and_duty_permille"]] == [0, 32, 64, 100, 127, 128]
    assert bool(said["wrong"]) == lost


@pytest.mark.parametrize("original", [False, True])
def test_the_wires_are_let_go_before_the_next_chip(original, monkeypatch, chips):
    """A state machine keeps the pins it had, low ones too, and the next chip may drive them."""
    done = []
    monkeypatch.setattr(CB, "machine", SimpleNamespace(Pin=type("Pin", (), {"IN": 0, "PULL_UP": 1, "__init__": lambda self, g, *a: done.append(g)})))
    host = SimpleNamespace(**{n: lambda *a, n=n: done.append(n) for n in ("write_cfg", "write_tape", "start", "stop")})
    board = CB.Board.__new__(CB.Board)
    board.original = original
    board.b = SimpleNamespace(host=host, load=lambda *a, **k: done.append("load"))
    board.io = SimpleNamespace(reset=lambda on: done.append("stop" if on else "start"), write_ui=lambda v: done.append("load"))
    board.load(json.loads((chips / "hc595.json").read_text()))
    assert done[:9] == ["stop", 9, 18, 19, 20, 21, 22, 26, 27] and done[9] in ("load", "stop") and done[-1] == "start"


def test_the_controllers_timing():
    """The waveform that chiprehearse plays to the RTL: SDA holds after SCL's fall, and nothing moves while SCL is high but a
    start and a stop."""
    ev = chiprehearse.controller([([0xE0, 1, 2], 0), ([0xE0, 1], 1)], 10000)
    sda, scl, falls, conditions = 1, 1, [], 0
    for t, k, m, v in ev:
        if k == 1 and m == 1 << 19:
            if scl and v:
                falls.append(t)
            scl = int(not v)
        elif k == 1 and m == 1 << 18 and sda != int(not v):
            sda = int(not v)
            conditions += scl
            assert scl or t - falls[-1] == CB.HOLD * 50
    assert conditions == 5                       # two starts, a repeated one, two stops
    assert len([e for e in ev if e[1] == 2]) == 9 * 7
