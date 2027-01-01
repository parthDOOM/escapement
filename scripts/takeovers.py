"""Every program that can have an understudy, its driver stopped at every tick: python scripts/takeovers.py [NAME ...] [--json FILE]

The programs run as they do in the software tests, against the same bus models and hosts (test/cosim/fw_cases.py), but as
a pair. At each tick the driving copy is stopped, as a crash or CTX_STOP does, once with the lead copy driving and once
with the understudy.

The run with the stop goes on until nothing distinguishes it from the run without: the surviving copy's registers, queue
and mailboxes, the tape, the line unit and the inputs' synchronisers are the same on some tick, and until then the board
saw the same levels and output enables. If that has not happened SETTLE ticks after the stop, the stop is counted as
seen. The simulator is deterministic, so with the same peer the
rest of the run is the same too, and no run has to go on to its end. Some do, with the peer free to react and the case's
own judgement at the end: four stops in each case and direction.

--wrap puts the wrap of the 32-bit tick counter in the middle of each case. The whole case has to look to the peer as it
does without, and the driver is stopped at each of the 600 ticks around it.

The control stops the same program without an understudy at the same ticks. Of a program's cases the shortest is taken."""
from __future__ import annotations

import argparse
import copy
import json
import random
import sys
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "sw"), str(REPO / "test" / "cosim")]
from escasm import understudy  # noqa: E402
from esciss import Machine  # noqa: E402
from esciss.machine import no_board_b  # noqa: E402
from eschost.live import with_understudy  # noqa: E402
from fw_cases import FIRMWARE_CASES, fw_image  # noqa: E402

FW = REPO / "firmware"
SETTLE = 24
# what a stop changes and what nobody can see on the pins: who drives, the stopped copy, the pair's own notes about the
# two, and the counters that only a report reads
APART = {"board", "board_b", "image", "imem", "ctx", "driver", "live", "differ", "commits", "pins", "tape_log", "_dg_prev",
         "dg", "_ld_dg", "_stopped", "_ctx_stop", "_ctx_swap", "swap", "swap_go", "image_tape"}

# the pin registers and unit requests of the stopped copy, the lead's and the understudy's: the pins no longer take them
ITS_OWN = ({"kval", "koe", "_k_ev"}, {"uval", "uoe"})


class Host:
    """The case's host, which knows the program by its own context, in front of a pair. It notes what the host did."""

    def __init__(self, m, ctx, pair):
        self.m, self.c, self.pair, self.log = m, ctx, pair, []

    def _of(self, ctx):
        return ctx & 2 if self.pair and ctx == self.c else ctx

    def host_rx_push(self, ctx, word):
        self.log.append(("host_rx_push", (self._of(ctx), word), None))
        self.m.host_rx_push(self._of(ctx), word)

    def host_tx_pop(self, ctx):
        got = self.m.host_tx_pop(self._of(ctx))
        self.log.append(("host_tx_pop", (self._of(ctx),), got))
        return got

    @property
    def ctx(self):
        """Some hosts look into the mailbox itself for room. STATUS shows them the driver's."""
        return [self.m.front(k & 2) if self.pair and k == self.c else x for k, x in enumerate(self.m.ctx)]

    def __getattr__(self, name):
        what = getattr(self.m, name)
        if not name.startswith("host_"):
            return what

        def do(*a):
            self.log.append((name, a, None))
            return what(*a)
        return do


def middle(name):
    """A tick near the middle of the case, a multiple of a slot of 4,096 where it is long enough for one."""
    half = FIRMWARE_CASES[name][1] // 2
    return half & -4096 or half & -4


class Run:
    """The case with nothing stopped, tick by tick, with what the board saw and answered on each."""

    def __init__(self, name, driver, pair=True, wrap=False):
        fw, self.ticks, factory = FIRMWARE_CASES[name]
        image = fw_image(name, fw, FW)
        self.c = image.ctx_enable.index(True)
        self.p = self.c >> 1
        self.board, self.host, self.check, *bb = factory()
        self.bb, self.pair, self.base = bb[0] if bb else no_board_b, pair, 0
        self.seen, self.proxy = deque(maxlen=2 * SETTLE), Host(None, self.c, pair)      # (tick, levels, enables, answer, the host's acts, bank B)
        self.m = self.proxy.m = Machine(understudy(image) if pair else image, board=self.see, board_b=self.see_b, record=False)
        self.m.log_tape = False
        if hasattr(self.board, "half"):                          # the pins at the falling edge, where a case has them
            self.half, self.m.half = self.board.half, self.see_half
        if self.host is not None:
            self.host.machine = self.proxy
        if wrap:                                                 # the tick counter wraps `middle` ticks into the case
            self.base = self.m.now = (1 << 32) - middle(name)
            for x in self.m.ctx:
                x.tmr = self.base
            if fw == "dht22.asm":                                # its tape has the tick of the power-up, 0
                self.m.tape[0] = self.base
        if driver:
            self.m.driver[self.p] = 1                            # as after a swap before the first tick

    def see(self, t, out, oe):
        self.proxy.log = []
        v = self.board(t - self.base, out, oe)
        self.seen.append([t - self.base, out & oe, oe, v, self.proxy.log, 0, 0])
        return v

    def see_half(self, t, before, now):
        return self.half(t - self.base, before, now)

    def see_b(self, t, ob):
        v = self.bb(t - self.base, ob)
        self.seen[-1][5:] = ob, v
        return v


class Replay:
    """The same peer for a run with a stop: its answers, as long as it sees the same."""

    def __init__(self, m, seen, base):
        self.m, self.seen, self.base, self.same = m, seen, base, True
        m.board, m.board_b = self.see, self.see_b

    def see(self, t, out, oe):
        at, level, enable, v, acts, *_ = self.now = self.seen[-1]
        self.same &= (t - self.base, out & oe, oe) == (at, level, enable)
        for name, a, got in acts:
            r = getattr(self.m, name)(*a)
            self.same &= r == got if name == "host_tx_pop" else True
        return v

    def see_b(self, t, ob):
        self.same &= ob == self.now[5]
        return self.now[6]


def snapshot(m):
    memo = {id(x): x for x in (m.image, m.imem, m.board, m.board_b, m.image_tape, m.commits, m.pins, m.tape_log)}
    for b in (m.board, m.board_b, m.half):
        memo[id(getattr(b, "__self__", b))] = getattr(b, "__self__", b)
    return copy.deepcopy(m, memo)


def differences(a, b, driver, survivor):
    """The names of what is not the same in two machines and could matter later."""
    out = [k for k, v in vars(a).items() if k not in APART | ITS_OWN[driver] and v != getattr(b, k)]
    return out + [f"ctx.{k}" for k, v in vars(a.ctx[survivor]).items() if v != getattr(b.ctx[survivor], k)]


def sweep(job):
    """Ticks `first` to `last` of a case, the driver `driver` stopped at each."""
    name, driver, first, last, pair, wrap = job
    r = Run(name, driver, pair, wrap)
    m, p = r.m, r.p
    m.run(first, stop_when_idle=False)
    open_, stops, bad, who = [], 0, [], 2 * p + driver if pair else r.c
    for t in range(first, last + SETTLE):
        c = snapshot(m) if t < last and m.ctx[who].state == 1 else None       # (it can have ended by itself)
        m.run(1, stop_when_idle=False)
        if c is not None:
            c.host_ctx_stop(1 << who)
            open_.append((t, c, Replay(c, r.seen, r.base)))
            stops += 1
        still = []
        for at, c, play in open_:
            c.run(1, stop_when_idle=False)
            d = differences(c, m, driver, who ^ 1) if pair and play.same else []
            if play.same and not d and (pair or t - at + 1 >= SETTLE):
                continue
            if not play.same or t - at + 1 >= SETTLE:
                bad.append((at, "" if play.same else "pins or host", d[:4]))
            else:
                still.append((at, c, play))
        open_ = still
    return {"case": name, "driver": driver, "stops": stops, "bad": len(bad), "pins": sum(not b[2] for b in bad),
            "only_a_store": sum(b[2] == ["tape"] for b in bad), "bad_at": [b[0] for b in bad], "what": sorted({k for b in bad for k in b[2]})}


def errors(name, pair, found):
    """What the case complains of. The pins of a pair move a tick later than the program's alone (docs/32), which only
    `usb_hid`'s case asks for to the tick: 99 ticks from a packet to its answer."""
    if pair and name.startswith("usb_hid"):
        found = [e for e in found if e != "turnarounds [100]"]
    return [str(e)[:120] for e in found][:2]


def to_the_end(job):
    """The case played to its end after a stop at tick `at`, the peer and the host free to react."""
    name, driver, at, pair, wrap = job
    r = Run(name, driver, pair, wrap)
    trace = []
    see = r.board
    r.board = lambda t, out, oe: (trace.append((out & oe, oe)), see(t, out, oe))[1]
    gave_up = []
    try:
        if at is None:
            r.m.run(r.ticks, stop_when_idle=False)
        else:
            r.m.run(at, stop_when_idle=False)
            r.m.host_ctx_stop(1 << (2 * r.p + driver if pair else r.c))
            r.m.run(r.ticks - at, stop_when_idle=False)
        gave_up = r.check(see, r.host)
    except Exception as e:                                       # the peer or the check could not go on
        if at is None:
            raise
        gave_up = [f"{type(e).__name__}: {e}"]
    return {"case": name, "driver": driver, "at": at, "pair": pair, "errors": errors(name, pair, gave_up),
            "trace": hash(tuple(trace)), "moves": [t for t in range(1, len(trace)) if trace[t] != trace[t - 1]] if at is None else []}


def eligible():
    """{program: its shortest case} of those that can have an understudy, and why each other program cannot be here."""
    cases, why = {}, {}
    for name, (fw, ticks, _) in FIRMWARE_CASES.items():
        if isinstance(fw, dict):
            continue
        try:
            image = fw_image(name, fw, FW)
            if sum(image.ctx_enable) != 1:
                raise ValueError("uses more than one context")
            with_understudy(image, 1)
        except ValueError as e:
            why.setdefault(fw, str(e))
            continue
        if fw not in cases or ticks < FIRMWARE_CASES[cases[fw]][1]:
            cases[fw] = name
    return cases, {fw: w for fw, w in why.items() if fw not in cases}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name", nargs="*", help="a program, such as spi_tx; every one without")
    ap.add_argument("--ticks", type=int, default=1 << 40, help="sweep no more than this many of each case")
    ap.add_argument("--wrap", action="store_true", help="only around a wrap of the tick counter")
    ap.add_argument("--jobs", type=int)
    ap.add_argument("--json")
    a = ap.parse_args()
    cases, why = eligible()
    if a.name:
        cases = {f"{n}.asm": cases[f"{n}.asm"] for n in a.name}
    rows, part = {}, 20_000
    with ProcessPoolExecutor(a.jobs) as pool:
        plain = {fw: pool.submit(to_the_end, (n, 0, None, True, False)) for fw, n in cases.items()}
        jobs, ends = [], []
        for fw, n in cases.items():
            ref = plain[fw].result()
            ticks = min(a.ticks, FIRMWARE_CASES[n][1])
            rows[fw] = {"case": n, "ticks": FIRMWARE_CASES[n][1], "swept": ticks, "errors_undisturbed": ref["errors"], "stops": [0, 0],
                        "seen": [0, 0], "only_a_store": 0, "what": [], "at": [], "to_the_end": 0, "seen_at_the_end": 0, "control": 0, "control_seen": 0}
            if a.wrap:
                first, last = max(0, middle(n) - 300), min(ticks, middle(n) + 300)
                rows[fw]["swept"] = last - first
                jobs += [(fw, pool.submit(sweep, (n, d, first, last, True, True))) for d in (0, 1)]
                ends.append((fw, ref["trace"], pool.submit(to_the_end, (n, 0, None, True, True))))
                continue
            jobs += [(fw, pool.submit(sweep, (n, d, t, min(t + part, ticks), True, False))) for d in (0, 1) for t in range(0, ticks, part)]
            rng, moves = random.Random(n), ref["moves"] or [1, FIRMWARE_CASES[n][1] - 1]
            places = [rng.randrange(moves[0], moves[-1] + 1) for _ in range(4)]
            ends += [(fw, ref["trace"], pool.submit(to_the_end, (n, d, at, pair, False))) for at in places for d, pair in ((0, True), (1, True), (0, False))]
        for i, (fw, j) in enumerate(jobs):
            r = j.result()
            x = rows[fw]
            x["stops"][r["driver"]] += r["stops"]
            x["seen"][r["driver"]] += r["bad"]
            x["only_a_store"] += r["only_a_store"]
            x["what"] = sorted({*x["what"], *r["what"], *(["pins"] if r["pins"] else [])})
            x["at"] += [(r["driver"], at) for at in r["bad_at"]]
            if i % 100 == 99:
                print(f"  {i + 1} of {len(jobs)} parts, {sum(sum(x['stops']) for x in rows.values())} stops, "
                      f"{sum(sum(x['seen']) for x in rows.values())} seen", file=sys.stderr, flush=True)
        if a.json:                                               # an hour's work, kept before the rest
            Path(a.json + ".part").write_text(json.dumps(rows) + "\n", encoding="utf-8", newline="\n")
        after = [(fw, plain[fw].result()["trace"], pool.submit(to_the_end, (x["case"], d, at, True, a.wrap)))      # what became of it
                 for fw, x in rows.items() for d, at in random.Random(fw).sample(x["at"], min(16, len(x["at"])))]
        for fw, trace, j in ends:
            r = j.result()
            what = ("to_the_end", "seen_at_the_end") if r["pair"] else ("control", "control_seen")
            rows[fw][what[0]] += 1
            rows[fw][what[1]] += bool(r["errors"]) or (r["pair"] and r["trace"] != trace)
        for x in rows.values():
            x["followed"], x["harm"] = 0, 0
        for fw, trace, j in after:
            r = j.result()
            rows[fw]["followed"] += 1
            rows[fw]["harm"] += bool(r["errors"]) or r["trace"] != trace
    for fw, r in sorted(rows.items()):
        print(f"{fw:24s} {r['swept']:7d} of {r['ticks']:7d} ticks  seen {r['seen'][0]} and {r['seen'][1]}  {', '.join(r['what'])}"
              + (f"  {r['harm']} of {r['followed']} followed to the end did harm" if r["followed"] else "")
              + f"  ends {r['seen_at_the_end']}/{r['to_the_end']}  alone {r['control_seen']}/{r['control']}  {r['errors_undisturbed'] or ''}")
    t = {k: sum(r[k] for r in rows.values()) for k in ("to_the_end", "seen_at_the_end", "control", "control_seen", "swept", "ticks", "only_a_store", "followed", "harm")}
    t["stops"], t["seen"] = ([sum(r[k][d] for r in rows.values()) for d in (0, 1)] for k in ("stops", "seen"))
    print(f"{len(rows)} programs. The lead copy stopped at {t['stops'][0]} ticks: {t['seen'][0]} not as without a stop. The understudy stopped "
          f"at {t['stops'][1]}: {t['seen'][1]}, {t['only_a_store']} of them by a store that was not made")
    print(f"{t['followed']} of those followed to the end: {t['harm']} did harm. {t['to_the_end']} other runs to the end, {t['seen_at_the_end']} not "
          f"as without a stop; without an understudy {t['control_seen']} of {t['control']} runs failed")
    for fw, w in sorted(why.items()):
        print(f"  not here: {fw}: {w}")
    if a.json:
        Path(a.json).write_text(json.dumps({"programs": rows, "not_here": why, "total": t}, indent=1) + "\n", encoding="utf-8", newline="\n")
    return bool(t["seen"][0] or t["seen"][1] != t["only_a_store"] or t["seen_at_the_end"] or any(r["errors_undisturbed"] for r in rows.values()))


if __name__ == "__main__":
    sys.exit(main())
