"""Every program that can have an understudy, its driver stopped at every tick: python scripts/takeovers.py [NAME ...] [--json FILE]

    python scripts/takeovers.py --again        # only the stops that scripts/takeovers/seen.json lists; --ends: each to its end

The programs run as they do in the software tests, against the same bus models and hosts (test/cosim/fw_cases.py), but as
a pair. At each tick the driving copy is stopped, as a crash or CTX_STOP does, once with the lead copy driving and once
with the understudy.

The run with the stop goes on until nothing distinguishes it from the run without: the surviving copy's registers, queue
and mailboxes, the tape, the line unit and the inputs' synchronisers are the same on some tick, and until then the board
saw the same levels and output enables. If that has not happened SETTLE ticks after the stop, the stop is counted as
seen. The simulator is deterministic, so with the same peer the
rest of the run is the same too, and no run has to go on to its end. Some do, with the peer free to react and the case's
own judgement at the end: four stops in each case and direction.

For the second direction the understudy is made the driver before the first tick. `by_a_swap` checks that this is a state
the chip gets into: with the lead copy driving, a swap is asked for, and once it is done the two runs must be the same.

Of a stop that is seen the first difference is kept. It is a store that was not made if the driver's STT was due on the
tick of the stop, and after that tick the two runs differ in one word of the tape, which the run without the stop wrote,
and in nothing else. Whatever differs later then comes from that word. Any other first difference fails the sweep.

--wrap puts the wrap of the 32-bit tick counter in the middle of each case. The whole case has to look to the peer as it
does without, and the driver is stopped at each of the 600 ticks around it.

The control stops the same program without an understudy at the same ticks. Of a program's cases the shortest is taken."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import random
import sys
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "sw"), str(REPO / "test" / "cosim")]
from escasm import understudy  # noqa: E402
from esciss import Machine  # noqa: E402
from esciss.machine import OP_STT, no_board_b  # noqa: E402
from eschost.live import with_understudy  # noqa: E402
from fw_cases import FIRMWARE_CASES, fw_image  # noqa: E402

FW = REPO / "firmware"
SEEN = REPO / "scripts" / "takeovers" / "seen.json"
ENDS = ("pins same", "pins differ", "case fails")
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


def storing(m, ctx):
    """Does context `ctx` commit an STT on the tick to come?"""
    return any(f.commit_tick == m.now and f.insn >> 24 & 0xFF == OP_STT for f in m.ctx[ctx].inflight)


def first_difference(c, m, d, same, before):
    """What a tick that is not the same differs in: ["store", address, kept, written] or the names. `before` is the
    tape as it was when the tick began, or None if no store was due."""
    words = [i for i, (x, y) in enumerate(zip(c.tape, m.tape)) if x != y]
    if same and d == ["tape"] and len(words) == 1 and c.tape == before:
        return ["store", words[0], c.tape[words[0]], m.tape[words[0]]]
    return ["other", *d[:4], *([] if same else ["pins or host"])]


def sweep(job, only=None, change=lambda c: None):
    """Ticks `first` to `last` of a case, the driver `driver` stopped at each, or at those of `only`. `change` is for
    the test of this function: what else happens to the run with the stop."""
    name, driver, first, last, pair, wrap = job
    r = Run(name, driver, pair, wrap)
    m, p = r.m, r.p
    m.run(first, stop_when_idle=False)
    open_, stops, bad, who = [], 0, [], 2 * p + driver if pair else r.c
    why = {}
    for t in range(first, last + SETTLE):
        if only is not None and not open_ and t not in only:
            m.run(1, stop_when_idle=False)
            continue
        c = None
        if t < last and m.ctx[who].state == 1 and (only is None or t in only):       # (it can have ended by itself)
            c, before = snapshot(m), list(m.tape) if storing(m, who) else None
        m.run(1, stop_when_idle=False)
        if c is not None:
            c.host_ctx_stop(1 << who)
            change(c)
            open_.append((t, c, Replay(c, r.seen, r.base)))
            stops += 1
        still = []
        for at, c, play in open_:
            c.run(1, stop_when_idle=False)
            d = differences(c, m, driver, who ^ 1) if pair and play.same else []
            if pair and at not in why and (d or not play.same):
                why[at] = first_difference(c, m, d, play.same, before) if at == t else ["other", f"{t - at} ticks after", *d[:4]]
            if play.same and not d and (pair or t - at + 1 >= SETTLE):
                continue
            if not play.same or t - at + 1 >= SETTLE:
                bad.append((at, "" if play.same else "pins or host", d[:4]))
            else:
                still.append((at, c, play))
        open_ = still
    first = [why.get(b[0], ["other"]) for b in bad]
    return {"case": name, "driver": driver, "stops": stops, "bad": len(bad), "pins": sum(not b[2] for b in bad),
            "a_store": sum(w[0] == "store" for w in first), "bad_at": [[b[0], *w] for b, w in zip(bad, first)],
            "what": sorted({k for b in bad for k in b[2]})}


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
            "trace": hashlib.sha256(repr(trace).encode()).hexdigest(), "moves": [t for t in range(1, len(trace)) if trace[t] != trace[t - 1]] if at is None else []}


def by_a_swap(name):
    """The tick from which a run that a CTX_SWAP has given to the understudy is the run in which it drove from the start:
    None if the program never pauses for 16 ticks, -1 if the two are not the same."""
    a, b = Run(name, 0), Run(name, 1)
    a.m.host_ctx_swap(a.p, 0)
    for t in range(1, a.ticks + 1):
        for m in (a.m, b.m):
            m.run(1, stop_when_idle=False)
        if a.m.driver[a.p]:
            a.m.half = b.m.half                                  # (each run has its own board)
            same = not any(differences(a.m, b.m, 1, k) for k in (2 * a.p, 2 * a.p + 1)) and a.seen[-1] == b.seen[-1]
            return t if same else -1
    return None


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


def again(file, names, ends, jobs, out):
    """The stops in `file` once more: what each differs in first and, with `ends`, what becomes of the case. True if a
    first difference is not the one that the file has. Ends that `out` has already are kept, and new ones are added to it
    as they come, so a run that was cut short goes on."""
    load = lambda f: {(way, fw): x for way, rows in json.loads(Path(f).read_text(encoding="utf-8")).items()
                      for fw, x in rows.items() if not names or fw[:-4] in names}
    listed, done = load(file), load(out) if ends and out and Path(out).exists() else {}
    for k, x in listed.items():
        have = {s[0]: s[5] for s in done.get(k, {"stops": []})["stops"] if len(s) > 5}
        for s in x["stops"]:
            s[1:] = s[1:5] + ([have[s[0]]] if s[0] in have else [])
    bad, todo = 0, [(k, s) for k, x in listed.items() for s in x["stops"] if len(s) < 6] if ends else []
    with ProcessPoolExecutor(jobs) as pool:
        first = {pool.submit(sweep, (x["case"], 1, 0, max(s[0] for s in x["stops"]) + 1, True, k[0] == "wrap"),
                             {s[0] for s in x["stops"]}): k for k, x in listed.items()}
        for f in as_completed(first):
            got = {s[0]: s[1:] for s in f.result()["bad_at"]}
            for s in listed[first[f]]["stops"]:
                now = got.get(s[0], ["same"])
                bad += now != s[1:5] or now[0] != "store"
                s[1:5] = now
        plain = {k: pool.submit(to_the_end, (listed[k]["case"], 1, None, True, k[0] == "wrap")) for k in dict.fromkeys(k for k, _ in todo)}
        after = {pool.submit(to_the_end, (listed[k]["case"], 1, s[0], True, k[0] == "wrap")): (k, s) for k, s in todo}
        for i, f in enumerate(as_completed(after), 1):
            (k, s), r = after[f], f.result()
            s[5:] = ["case fails" if r["errors"] else "pins differ" if r["trace"] != plain[k].result()["trace"] else "pins same"]
            if i % 50 == 0 or i == len(after):
                print(f"  {i} of {len(after)} to their end", file=sys.stderr, flush=True)
                if out:
                    Path(out).write_text(seen_json(listed), encoding="utf-8", newline="\n")
    if out:
        Path(out).write_text(seen_json(listed), encoding="utf-8", newline="\n")
    for way in dict.fromkeys(w for w, _ in listed):
        total = Counter()
        for (w, fw), x in listed.items():
            if w != way:
                continue
            n = Counter(s[5] for s in x["stops"] if len(s) > 5)
            total += n + Counter(stops=len(x["stops"]), stores=sum(s[1] == "store" for s in x["stops"]))
            print(f"{way:5s} {fw:22s} {len(x['stops']):4d} stops, {sum(s[1] == 'store' for s in x['stops']):4d} a store that was not made"
                  + (f"; to the end: {', '.join(f'{k} {n[k]}' for k in ENDS)}" if n else ""))
        print(f"{way}: " + ", ".join(f"{k} {total[k]}" for k in ("stops", "stores", *ENDS) if total[k]))
    print("The first difference of each stop is the one in the file" if not bad else f"{bad} stops NOT AS IN THE FILE")
    return bool(bad)


def seen_json(listed):
    """{"sweep" or "wrap": {program: {"case", "ticks", "stops": [[tick, "store", address, kept, written, end], ...]}}}"""
    ways = {w: ",\n  ".join(f"{json.dumps(fw)}: {{\"case\": {json.dumps(x['case'])}, \"ticks\": {x['ticks']}, \"stops\": [\n   "
                            + ",\n   ".join(json.dumps(s) for s in x["stops"]) + "]}" for (v, fw), x in listed.items() if v == w)
            for w in dict.fromkeys(w for w, _ in listed)}
    return "{" + ",\n".join(f"{json.dumps(w)}: {{\n  {t}}}" for w, t in ways.items()) + "}\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name", nargs="*", help="a program, such as spi_tx; every one without")
    ap.add_argument("--ticks", type=int, default=1 << 40, help="sweep no more than this many of each case")
    ap.add_argument("--wrap", action="store_true", help="only around a wrap of the tick counter")
    ap.add_argument("--jobs", type=int)
    ap.add_argument("--json")
    ap.add_argument("--again", nargs="?", const=str(SEEN), metavar="FILE", help="only the stops listed in FILE")
    ap.add_argument("--ends", action="store_true", help="with --again: play each case to its end after its stop")
    a = ap.parse_args()
    if a.again:
        return again(a.again, a.name, a.ends, a.jobs, a.json)
    cases, why = eligible()
    if a.name:
        cases = {f"{n}.asm": cases[f"{n}.asm"] for n in a.name}
    rows, part = {}, 20_000
    with ProcessPoolExecutor(a.jobs) as pool:
        plain = {fw: pool.submit(to_the_end, (n, 0, None, True, False)) for fw, n in cases.items()}
        swapped = dict(zip(cases, pool.map(by_a_swap, cases.values())))
        jobs, ends = [], []
        for fw, n in cases.items():
            ref = plain[fw].result()
            ticks = min(a.ticks, FIRMWARE_CASES[n][1])
            rows[fw] = {"case": n, "swapped_at": swapped[fw], "ticks": FIRMWARE_CASES[n][1], "swept": ticks, "errors_undisturbed": ref["errors"], "stops": [0, 0],
                        "seen": [0, 0], "a_store": 0, "what": [], "at": [], "to_the_end": 0, "seen_at_the_end": 0, "control": 0, "control_seen": 0}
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
            x["a_store"] += r["a_store"]
            x["what"] = sorted({*x["what"], *r["what"], *(["pins"] if r["pins"] else [])})
            x["at"] += [(r["driver"], *at) for at in r["bad_at"]]
            if i % 100 == 99:
                print(f"  {i + 1} of {len(jobs)} parts, {sum(sum(x['stops']) for x in rows.values())} stops, "
                      f"{sum(sum(x['seen']) for x in rows.values())} seen", file=sys.stderr, flush=True)
        if a.json:                                               # an hour's work, kept before the rest
            Path(a.json + ".part").write_text(json.dumps(rows) + "\n", encoding="utf-8", newline="\n")
        after = [(fw, plain[fw].result()["trace"], pool.submit(to_the_end, (x["case"], d, at, True, a.wrap)))      # what became of it
                 for fw, x in rows.items() for d, at, *_ in random.Random(fw).sample(x["at"], min(16, len(x["at"])))]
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
    t = {k: sum(r[k] for r in rows.values()) for k in ("to_the_end", "seen_at_the_end", "control", "control_seen", "swept", "ticks", "a_store", "followed", "harm")}
    t["stops"], t["seen"] = ([sum(r[k][d] for r in rows.values()) for d in (0, 1)] for k in ("stops", "seen"))
    print(f"{len(rows)} programs. The lead copy stopped at {t['stops'][0]} ticks: {t['seen'][0]} not as without a stop. The understudy stopped "
          f"at {t['stops'][1]}: {t['seen'][1]}, {t['a_store']} of them by a store that was not made")
    print(f"{t['followed']} of those followed to the end: {t['harm']} did harm. {t['to_the_end']} other runs to the end, {t['seen_at_the_end']} not "
          f"as without a stop; without an understudy {t['control_seen']} of {t['control']} runs failed")
    never = [fw for fw, t in swapped.items() if t is None]
    print(f"A swap leads to the run with the understudy driving in {len(rows) - len(never)} of {len(rows)} programs"
          + (f"; without a pause of 16 ticks: {', '.join(never)}" if never else ""))
    for fw, w in sorted(why.items()):
        print(f"  not here: {fw}: {w}")
    if a.json:
        Path(a.json).write_text(json.dumps({"programs": rows, "not_here": why, "total": t}, indent=1) + "\n", encoding="utf-8", newline="\n")
    return bool(t["seen"][0] or t["seen"][1] != t["a_store"] or t["seen_at_the_end"] or -1 in swapped.values() or any(r["errors_undisturbed"] for r in rows.values()))


if __name__ == "__main__":
    sys.exit(main())
