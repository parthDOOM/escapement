"""Pallet's bench without the boards: the far end's own state machines and loop against the simulated chip, the stops the Pico W makes,
and its files.

    python -m pytest -q test_palletbench.py"""
import json
import sys
from types import SimpleNamespace

import pallet_bundles
import palletrehearse
import pytest


def test_the_far_end_passes_the_pairs_and_fails_a_lone_program():
    out = palletrehearse.main(30)
    calm, stops, alone = out["calm"], out["stops"], out[palletrehearse.ALONE]
    assert calm["PASS"] and stops["PASS"] and calm["beats"] == stops["beats"] == 30
    assert not alone["PASS"] and alone["silent"] and alone["beats"] < 25


@pytest.mark.parametrize("name,old,new,shows", [("law", ".default KI, 6", ".default KI, 7", "wrong_drive"), ("controller", ".equ BEAT, 750", ".equ BEAT, 751", "beat_ns")])
def test_the_far_end_sees_a_changed_program(monkeypatch, name, old, new, shows):
    from escasm import assemble, paged, understudy
    src = {n: (palletrehearse.FW / f"{n}.asm").read_text(encoding="utf-8") for n in ("controller", "law")}
    assert old in src[name]
    src[name] = src[name].replace(old, new)
    monkeypatch.setattr(palletrehearse, "chip", lambda pairs=True: paged({p: understudy(assemble(src[n])) for p, n in enumerate(src)}))
    monkeypatch.setattr(palletrehearse.FAR, "print", lambda *a: None, raising=False)
    d = palletrehearse.FAR.report(palletrehearse.play(20)[1])
    assert not d["PASS"] and (d[shows] if shows != "beat_ns" else d["beat_ns"][1] > 15015)


@pytest.mark.parametrize("skew", [-12000, 12000])
def test_the_far_end_reads_uneven_edges(skew):
    """On the bench of 31 December its first version looked at bit 32 only 10 ns before an edge, and one frame in a hundred came out damaged."""
    s = dict(zip(palletrehearse.FAR.OUT, palletrehearse.play(24, skew_ps=skew)[1]))
    assert s["beats"] == 24 and not s["damaged"] and not s["wrong_drive"]


class Host:
    """Keeps what is asked of it, and lets no pair lose both its copies."""
    def __init__(self, lost=0):
        self.on, self.stops, self.pushed, self.lost, self.started = 0b1111, 0, [], lost, 0

    def ctx_stop(self, mask):
        self.on &= ~mask
        self.stops += 1
        assert self.on & 0b0011 and self.on & 0b1100

    def ctx_start(self, mask):
        self.on |= mask

    def pair_state(self, p):
        return {"driver": 0}

    def mbx_push(self, ctx, v):
        self.pushed.append((ctx, v))

    def read_tape(self, a, n):
        return [self.lost]

    def read_dbg(self, a, b):
        return 0

    def tripwires(self):
        return 0

    def status(self):
        return {"host_err": 0}


@pytest.mark.parametrize("lost", [0, 12345])
def test_the_pico_stops_one_copy_at_a_time_and_reports_a_lost_beat(tmp_path, monkeypatch, capsys, lost):
    pallet_bundles.write(tmp_path)
    monkeypatch.setitem(sys.modules, "chipbench", SimpleNamespace(Board=None))
    monkeypatch.delitem(sys.modules, "palletbench", raising=False)
    import palletbench
    clock = [0]
    monkeypatch.setattr(palletbench, "time", SimpleNamespace(ticks_ms=lambda: clock[0] // 1000, ticks_diff=lambda a, b: a - b,
                                                             sleep_us=lambda n: clock.__setitem__(0, clock[0] + n + 100), sleep_ms=lambda n: clock.__setitem__(0, clock[0] + 1000 * n)))
    real = open
    monkeypatch.setattr(palletbench, "open", lambda p: real(tmp_path / p.split("/")[-1], encoding="utf-8"), raising=False)
    h, loaded = Host(lost), []
    board = SimpleNamespace(b=SimpleNamespace(host=h), load=lambda d: loaded.append(d["kind"]), stop=lambda: None)
    assert palletbench.go("pairs", 2, 3, bench=palletbench.Bench(board)) == (lost == 0)
    r = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert loaded == ["pallet"] and h.pushed == [(2, 30000)] and r["stops"] == h.stops > 300 and min(r["by_context"]) > 50
    assert r["PASS"] == (lost == 0) and r["last_lost_beat"] == lost
