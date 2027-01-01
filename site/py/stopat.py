"""The playground's "stop it here": the program on the page, as the visitor left it, stopped at a tick they choose, once
with an understudy (docs/32-UNDERSTUDY.md) and once without.

The runs are those of the playground (escplay.py), with the same devices on the pins, the same host and the same
length. Each stopped run is compared with its own run in which nothing is stopped: the level and the output enable of
every pin on every tick, and what the device or the host at the other end received.
"""
from __future__ import annotations

import json

import escplay
from escasm import AsmError
from esciss import Machine
from esciss.machine import RUNNING
from eschost.live import with_understudy

BASE = {}                                # the undisturbed runs of the program that was stopped last


class _Enough(Exception):
    """The run is as long as the one it is compared with."""


class _Machine(Machine):
    """Stops the contexts of `mask` at tick `at`, and ends at tick `limit`."""

    def __init__(self, *a, at=None, mask=0, limit=None, **k):
        self.at, self.mask, self.limit, self.was = at, mask, limit, None
        super().__init__(*a, **k)

    def _cycle(self):
        if self.now == self.limit:
            raise _Enough
        if self.now == self.at:
            self.was = any(self.mask >> k & 1 and (x.state == RUNNING or x.fifo) for k, x in enumerate(self.ctx))
            self.host_ctx_stop(self.mask)
        return super()._cycle()


class _Host:
    """The scenario's host knows the program by its own context. The chip has a pair addressed as its lead copy."""

    def __init__(self, m, ctx):
        self.m, self.c = m, ctx

    def _of(self, k):
        return k & 2 if k == self.c else k

    def host_rx_push(self, k, word):
        self.m.host_rx_push(self._of(k), word)

    def host_tx_pop(self, k):
        return self.m.host_tx_pop(self._of(k))

    @property
    def ctx(self):
        return [self.m.front(k & 2) if k == self.c else x for k, x in enumerate(self.m.ctx)]

    def __getattr__(self, name):
        return getattr(self.m, name)


def _play(image, sid: str, params: dict, ctx: int, pair: bool, at=None, limit=None) -> dict:
    """One run: what each side drove on every tick, the levels on the pins, and what arrived."""
    w = escplay.BY_ID[sid]["fn"](params)
    drove = []

    def bank_a(t, out, oe):
        if t >= 0:
            drove.append([out & oe, oe, 0])
        return w.board(t, out, oe)

    def bank_b(t, ob):
        if t >= 0:
            drove[-1][2] = ob
        return w.board_b(t, ob) if w.board_b else 0

    m = _Machine(image, board=bank_a, board_b=bank_b, record=False, at=at, limit=limit,
                 mask=1 << (ctx & 2 if pair else ctx))
    host = _Host(m, ctx) if pair else m
    if w.script is not None:
        w.script.machine = host
    try:
        if w.steps:
            w.steps(host)
        else:
            m.run(min(w.ticks, escplay.MAX_TICKS), stop_when_idle=False)
        while limit is not None:
            m.run(1 << 20, stop_when_idle=False)
    except _Enough:
        pass
    except Exception as e:                           # a device model gave up on the chip: that is the outcome
        if limit is None:
            raise
        gave_up = f"The device model gave up: {e}"
        w.result = lambda m: gave_up
    return {"drove": drove, "a": w.board.history, "b": w.board_b.history if w.board_b else [], "result": w.result(m),
            "was": m.was, "faulted": m.ff.valid, "board_b": w.board_b is not None}


def _edges(rows) -> list:
    out, last = [], None
    for t, v in enumerate(rows):
        if v != last:
            out.append([t, v])
            last = v
    return out


def _side(run: dict, whole: dict, pins: list, models: bool) -> dict:
    """What the page shows of a stopped run, beside the same run undisturbed."""
    off = [t for t, (x, y) in enumerate(zip(run["drove"], whole["drove"])) if x != y]
    if not models:                                   # nobody listens: the pins are the outcome
        run["result"] = "Pins %s without the stop" % ("not as" if off else "as")
        whole["result"] = "Pins as without the stop"
    return {"result": run["result"], "ok": run["result"] == whole["result"], "whole": whole["result"],
            "differ": len(off), "first": off[0] if off else None, "ticks": len(run["drove"]),
            "w": [_edges(h >> pin & 1 for h in (run["a"] if bank == "A" else run["b"])) for _, _, bank, pin in pins],
            "oe": [_edges(d[1] >> pin & 1 for d in run["drove"]) if bank == "A" else [[0, 1]]
                   for _, _, bank, pin in pins]}


def _refuse(why: str) -> str:
    return json.dumps({"ok": False, "why": why})


def prepare(source: str, sid: str, params_json: str = "{}") -> str:
    """The two runs in which nothing is stopped, kept for `stop`. {"ok": True}, or why the program has no understudy."""
    s, params = escplay.BY_ID[sid], json.loads(params_json or "{}")
    key = (source, sid, json.dumps(params, sort_keys=True))
    if BASE.get("key") == key:
        return json.dumps({"ok": True})
    BASE.clear()
    try:
        image, _ = escplay._assemble(source, s["firmware"] or "main.asm")
        on = [k for k in range(4) if image.ctx_enable[k]]
        if len(on) != 1:
            return _refuse(f"This program runs in {len(on)} contexts. An understudy is the second copy of a program "
                           "that runs in one.")
        pair, c = with_understudy(image, None), on[0]
        runs = {"pair": (pair, _play(pair, sid, params, c, True)), "one": (image, _play(image, sid, params, c, False))}
    except (AsmError, escplay.ParamError) as e:
        return _refuse(str(e))
    except ValueError as e:                          # with_understudy: the capture unit, the bus monitor, two pages
        return _refuse(str(e)[:1].upper() + str(e)[1:] + ".")
    BASE.update(key=key, ctx=c, runs=runs, pins=escplay.plotted(s, image, runs["one"][1]["board_b"]))
    return json.dumps({"ok": True})


def stop(source: str, sid: str, params_json: str, at: int) -> str:
    """The program stopped at tick `at`, as a pair and alone, each beside its undisturbed run."""
    ready = prepare(source, sid, params_json)
    if not json.loads(ready)["ok"]:
        return ready
    params, out = json.loads(params_json or "{}"), {}
    for side, (image, whole) in BASE["runs"].items():
        n = len(whole["drove"])
        r = _play(image, sid, params, BASE["ctx"], side == "pair", max(0, min(int(at), n - 1)), n)
        out[side] = {**_side(r, whole, BASE["pins"], sid != "blank"), "was": bool(r["was"])}
    return json.dumps({"ok": True, "scenario": sid, "at": int(at), "span": len(BASE["runs"]["one"][1]["drove"]),
                       "signals": [{"name": n, "pin": label} for n, label, *_ in BASE["pins"]], **out},
                      separators=(",", ":"))


def stock(sid: str) -> dict:
    """The stock program, stopped where a stop hurts one copy: the first such of a few places in its traffic. The page
    shows this before Python has loaded."""
    source = escplay.source_of(sid)
    first = json.loads(prepare(source, sid))
    if not first["ok"]:
        return first
    moves = [t for _, _, bank, pin in BASE["pins"]
             for t, _ in _edges(h >> pin & 1 for h in BASE["runs"]["one"][1]["a" if bank == "A" else "b"])[1:]]
    a, b = min(moves), max(moves)
    for part in (45, 30, 60, 20, 75, 10):
        r = json.loads(stop(source, sid, "{}", a + (b - a) * part // 100))
        if not r["one"]["ok"]:
            return r
    return r
