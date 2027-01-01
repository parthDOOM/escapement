"""Held-out round 3's programs on the FPGA bench.

    python round3bench.py run PORT FOLDER [NAME...]      # on the bench: PORT is the Pico W's
    python round3bench.py judge FOLDER [NAME...]         # the recordings of a run again, without it

Each program runs the exchange that its brief gives. `run` first plays it in the simulator, with the model of the other end that
the round's checker has. Then the Pico W (round3pico.py) makes the chip's clock, plays that model's pin changes to the chip, gives
it the host's words and records the pins, with only the bring-up's wiring and 4.7 kOhm from uio[1] to 3.3 V.

Two judges look at each recording. One holds it against the simulator, edge by edge. The other is the round's own checker: the
recorded levels take the place of the simulated ones, and the words are those that the chip gave its host. Levels do not show who
drives a pin, so that part stays the simulator's, except on adb's open-drain line, where a low shows when it ends.

Each program runs alone, with an understudy, with its driving copy stopped at 20 moments, and, to compare, with the same stop and no
understudy, and as two programs broken on purpose. zxtape also plays a whole header block at the speed of a tape."""
import argparse
import base64
import gzip
import importlib
import itertools
import json
import pickle
import random
import struct
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BUILD = HERE / "build/round3"
sys.path[:0] = [str(REPO / p) for p in ("heldout/round3/checkers", "heldout/round3/development", "heldout/judges", "sw")]
import bench  # noqa: E402
from eschost import protocol as P  # noqa: E402

STOPS, ALONE = 20, 4
SYS = 100_000_000
CASE = "the brief's exchanges"
#       the build, its first pin, how many, whether they rest high
RUNS = {"adb": ({"CLK_KHZ": 25000, "PIN_ADB": 1}, 1, 1, True), "ds1302": ({"CLK_KHZ": 50000, "PIN_CE": 3, "PIN_SCLK": 4, "PIN_IO": 5}, 3, 3, False),
        "c2": ({"CLK_KHZ": 25000, "PIN_CK": 4, "PIN_D": 5}, 4, 2, True), "unio": ({"CLK_KHZ": 25000, "PIN_SCIO": 1}, 1, 1, True),
        "zxtape": ({"CLK_KHZ": 25000, "PIN_EAR": 1, "SPEED": 1, "PILOT": 3}, 1, 1, False), "nfca": ({"CLK_KHZ": 25000, "PIN_MOD": 1}, 1, 1, False)}


def watch(dev, log):
    """Writes down every change of what a model drives."""
    step = dev.step

    def stepped(t, bus):
        r = step(t, bus)
        if r != (log[-1][1:] if log else (0, 0)):
            log.append((t, *r))
        return r
    dev.step = stepped


def checker(name):
    """The round's checker. In ds1302's exchange our host's words come 10 us apart in a pause of 60 us. The Pico needs 43 us for a
    word, so on the bench the pauses around them are longer, in the simulator's run as well. The transfers are the same."""
    j = importlib.import_module(name)
    if name == "ds1302" and CASE in j.CASES and not getattr(j, "longer", False):
        kind, items, *rest = j.CASES[CASE]; out = []
        for i, x in enumerate(items):
            if x[0] == "set" and items[i - 1][0] != "set": out.append(("gap", 60))
            out.append(x)
            if x[0] == "set" and items[i + 1][0] != "set": out.append(("gap", 240))
        j.CASES[CASE] = (kind, out, *rest); j.longer = True
    return j


def play(name, case=CASE, source=None, equ=None):
    j = checker(name)
    equ = equ or RUNS[name][0]
    scope, host, _, verdict, ticks = j.chip(case, equ)
    log = []
    for d in scope.devices:
        if d is not host:
            other = []; watch(d, other); log.append(other)
    src = source or (REPO / "firmware" / j.PROGRAM).read_text(encoding="utf-8")
    img = bench.image(j.PROGRAM, equ, src)
    bench.simulate(img, scope, host, ticks)
    log = [x for x in log if x]
    assert len(log) <= 1, "one model drives"
    return j, equ, img, scope, host, verdict, ticks, (log[0] if log else [])


def word(wait, cycles, value, drive):
    """One word of the player. Without a wait an entry takes 6 cycles and the count, after a wait about 5 more pass."""
    return wait | max(0, min(cycles, (1 << 25) - 1)) << 1 | value << 26 | drive << 29


def stream(name, scope, log, base, n, khz):
    """The model's pin changes as words for the Pico's player."""
    c = SYS // (khz * 1000)                                # cycles in a tick
    def io(low, high):
        drive = (low | high) >> base & (1 << n) - 1
        idle = ~drive & (1 << n) - 1 if RUNS[name][3] and name != "adb" else 0     # adb's line is open drain. a pin is let go at the level it rests at, or it would dip for a cycle
        return high >> base & drive | idle, drive
    if name == "c2":                                       # after each rise of C2CK, whatever the host's timing: what the target then drives
        out = []
        for t, x in scope.levels[base][1:]:
            if x:
                s = (0, 0)
                for u, lo, hi in log:
                    if u <= t + 8: s = (lo, hi)
                out.append(word(1, 0, *io(*s)))
        return out
    if name == "unio":                                     # from the rise that ends the header's low pulse (6 us; a bit's lows are 10 and 20)
        ch = scope.levels[base]
        starts = [t for (a, x), (t, y) in zip(ch, ch[1:]) if y and not x and 5 < (t - a) * 1000 / khz < 8]
        out, last, before = [], None, 0
        for t, lo, hi in log:
            s = max(u for u in starts if u < t)
            new = s != last
            at = s if new else before
            out.append(word(int(new), (t - at) * c - (11 if new else 6), *io(lo, hi)))
            last, before = s, t
        return out
    out, before = [], 0                                    # the model leads: from the start
    for t, lo, hi in log:
        d = (t - before) * c - 6
        while d >= 1 << 25:
            out.append(word(0, (1 << 24) - 6, *s)); d -= 1 << 24
        s = io(lo, hi)
        out.append(word(0, d, *s)); before = t
    return out


def hexes(*plans):
    return [p[0].hex() for p in plans]


def cfg(i):
    return P.plan_write_cfg(i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask, i.ctx_bank_mask,
                            i.ctx_pair_mask, i.ctx_page_packed, i.ctx_span_mask, i.ctx_under_mask)


def make(name, run, source=None, stop=None, pair=False, broken=None):
    """What the Pico needs for one run."""
    from escert import certify
    from eschost.live import with_understudy
    equ, base, n, pull = RUNS[name]
    j, equ, img, scope, host, verdict, ticks, log = run
    load = bench.image(j.PROGRAM, equ, source) if source else img
    if pair: load = with_understudy(load, 1)
    if not source: assert all(x.status == "CHECKED" for x in certify(load)), name
    us, words = equ["CLK_KHZ"] / 1000, list(load.words) + [0] * (-len(load.words) % 256)
    pages = [words[i:i + 256] for i in range(0, len(words), 256)]
    frames, check = hexes(P.plan_stop()), []
    for p, w in enumerate(pages):
        frames += hexes(P.plan_imem_page(p), P.plan_write_imem(0, w))
    for p in reversed(range(len(pages))):                  # every page is read back, page 0 last
        check.append([P.plan_imem_page(p)[0].hex(), ""])
        for a in range(0, 256, 64):
            check.append([P.plan_read_imem(a, 64)[0].hex(), b"".join(x.to_bytes(4, "big") for x in pages[p][a:a + 64]).hex()])
    tape = list(load.tape)
    for a in range(0, 256, 64):
        check.append([P.plan_read_tape(a, 64)[0].hex(), b"".join(x.to_bytes(4, "big") for x in tape[a:a + 64]).hex()])
    frames += hexes(P.plan_write_tape(0, tape), P.plan_imem_page(0), cfg(load), P.plan_clear_err())
    spare = {"adb": 0, "ds1302": 0, "unio": 80}.get(name, 40)         # the simulated host sees the mailbox the moment it has room. The Pico does not look, and waits
    events = [[int(t / us) + (spare if k > 2 else 0), P.plan_mbx_push(0, w)[0].hex(), 0 if name in ("adb", "ds1302") else sum(u <= t for u in host.pops)] for k, (t, _, w) in enumerate(host.log)]
    if stop is not None:
        events.append([stop, P.plan_ctx_stop(1)[0].hex(), max([e[2] for e in events if e[0] <= stop], default=0)]); events.sort(key=lambda e: e[0])
    return {"clk": equ["CLK_KHZ"] * 1000, "pin": base, "n": n, "pull": pull, "load": frames, "check": check,
            "stream": stream(name, scope, log, base, n, equ["CLK_KHZ"]), "events": events, "pop": P.plan_mbx_pop(0)[0].hex(),
            "us": int(ticks / us) + 200, "told": 0 if name == "ds1302" else len(host.words), "slips": int(name not in ("adb", "ds1302")),
            "buf": 20000 if n == 1 else 112000 if n == 3 else 60000, "rate": 50_000_000 if name == "ds1302" else 25_000_000,
            "start": P.plan_start()[0].hex(), "stop": stop, "broken": broken,
            "end": hexes(P.plan_status(), P.plan_read_dbg(0, 28), P.plan_read_dbg(0, 14), P.plan_stop(), P.plan_tripwires())}


def recording(folder, name, tag=""):
    """[(ns, pin, level)], and what the Pico noted."""
    base, n = RUNS[name][1:3]
    raw = gzip.decompress((folder / f"{name}{tag}.bin.gz").read_bytes()); R = json.loads((folder / f"{name}{tag}.json").read_text(encoding="utf-8"))
    rate = R["rate"]
    w = struct.unpack(f"<{len(raw) // 4}I", raw); out = []
    if n == 1:                                             # each word is a change, and the recorder begins as if the pin were high
        falls, level = 0, 1
        for x in w:
            count = 0xFFFFFFFF - x; level ^= 1; falls += level == 0
            out.append(((3 * count + falls) * 1e9 / SYS, base, level))
        if out and out[0][0] < 200: out = out[1:]          # low from the start: not a change
    else:
        per = 32 // n; prev = None
        i = 0
        for x in w:
            for k in range(per - 1, -1, -1):
                v = x >> n * k & (1 << n) - 1
                if prev is not None and v != prev:
                    for b in range(n):
                        if (v ^ prev) >> b & 1: out.append((i * 1e9 / rate, base + b, v >> b & 1))
                prev = v; i += 1
    return out, R


REST = {"adb": 1e9, "ds1302": 1e9, "c2": 1.5, "unio": 9.5, "zxtape": 900, "nfca": 30}     # us: a master's line may rest longer
CHIP = {"ds1302": 32, "adb": 60}                                      # ticks. ds1302 polls its pins, so an answer depends on where in a poll an edge falls. adb answers a
                                                           # rise of the line, which the weak pull-up makes late by 1 to 2 us
RISE = 4.0                                                 # us: a line nobody drives rises through the Pico's own weak pull-up


def driven(scope, log, p):
    """[(tick, level, who)]: what the simulated pin does, and who drives it there: the chip, the model, or nobody."""
    at = bench.at; lv, own = scope.levels[p], scope.drives[p]
    model = [(-2, False)] + [(t, bool((lo | hi) >> p & 1)) for t, lo, hi in log]
    return [(t, x, "chip" if at(own, t) != bench.FREE else "model" if at(model, t) else None) for t, x in lv[1:]]


def own_choice(scope, host, us):
    """adb: {tick the chip lets go: tick it pulled low} of the four address bits in each answer about register 3. The brief leaves
    them to the program, which takes them from the tick counter, so they are others in every run."""
    lows = [(t, u) for (t, x), (u, y) in zip(scope.drives[1], scope.drives[1][1:]) if x == 0 and y == bench.FREE and u - t < 70 * us]
    groups = []
    for a, b in lows:
        if groups and a - groups[-1][-1][0] < 150 * us: groups[-1].append((a, b))
        else: groups.append([(a, b)])
    given = {w & 0xFFFF for _, _, w in host.log}; out = {}
    for g in groups:
        bits = [int(b - a < 50 * us) for a, b in g]
        if len(bits) == 18 and int("".join(map(str, bits[1:17])), 2) not in given: out.update({b: a for a, b in g[4:8 + 1] if g.index((a, b)) >= 5})
    return out


def compare(name, scope, host, log, rec, khz):
    """Holds the recording against the simulator. Every change that somebody drives has to be there, in its place; a line that is let
    go rises some time later, or not at all if it is pulled low before; and nothing else may be there. Returns the recorded changes on
    the simulator's clock, what is wrong, where a master's line rested for another time, and how far off the chip's edges were."""
    base, n, idle = RUNS[name][1:4]; first = 0 if name in ("adb", "ds1302") else host.log[0][0]; us = khz / 1000
    sim = sorted((t, p, x, who) for p in range(base, base + n) for t, x, who in driven(scope, log, p) if t >= first)
    left = {p: [[t * khz / 1e6, x, False] for t, q, x in rec if q == p] for p in range(base, base + n)}
    late = [(-1e18, 0.0)]; k = {p: 0 for p in left}; wrong, rests, off, d, last, counts, moved, lost = [], [], [], None, None, {"chip": 0, "model": 0}, [], set()

    def find(p, x, lo, hi):
        while k[p] < len(left[p]) and left[p][k[p]][2]: k[p] += 1
        for e in left[p][k[p]:]:
            if e[0] > hi: return None
            if e[1] == x and lo <= e[0] and not e[2]: return e
    after = {}                                             # the next simulated change of the same pin
    seen = {}
    for t, p, _, _ in reversed(sim): after[t, p] = seen.get(p, 1e18); seen[p] = t
    free = own_choice(scope, host, us) if name == "adb" else {}; let = {}
    for t, p, x, who in sim:
        if p in lost and x != idle:                            # it had not risen yet when it was pulled low again
            lost.discard(p); e = find(p, x, t + d - 9, min(t + RISE * us, after[t, p] - 3) + d)
            if e: e[2] = True
            continue
        lost.discard(p)
        if d is None:
            e = find(p, x, -1e18, 1e18)
            if not e: wrong.append("nothing was recorded"); break
            d = e[0] - t; moved.append((-1e18, d))
        if who is None and x == idle:
            e = find(p, x, free[t] + 30 * us + d, free[t] + 70 * us + d) if t in free else find(p, x, t + d - 3, min(t + RISE * us, after[t, p] + 9) + d)
            if e: e[2] = True; let[t] = e[0] - t - d
            else: lost.add(p)
            last = t; continue
        tol = CHIP.get(name, 2.1) if who == "chip" else 9
        e = find(p, x, t + d - tol, t + d + tol)
        if not e and last is not None and t - last > REST[name] * us:
            e = find(p, x, last + d, 1e18)
            if e: rests.append((t, round((e[0] - t - d) / us, 1))); d = e[0] - t; moved.append((e[0] - 1, d))
        if not e:
            wrong.append(f"tick {t}: pin {p} to {x} by the {who} is missing or out of place"); last = t; continue
        e[2] = True; counts[who or "model"] += 1; last = t
        if who == "chip": off.append(e[0] - t - d); late.append((t, e[0] - t - d))
    wrong += [f"pin {p}: a change to {e[1]} that nobody made, at {e[0] - d:.0f}" for p, q in left.items() for e in q if not e[2] and d is not None]
    mid = (min(off) + max(off)) / 2 if off and name not in CHIP else 0      # the recorder's 30 ns against the chip's 40

    def back(t):
        return t - [s for u, s in moved if u <= t][-1] - mid
    levels = {p: [(round(back(t)), x) for t, x, _ in q] for p, q in left.items()} if d is not None else {p: [] for p in left}
    drives = {p: [(round(t + let.get(t, [s for u, s in late if u <= t][-1])) if t > first else t, x) for t, x in scope.drives[p]] for p in left} if name in CHIP else {}
    if name == "adb" and d is not None:                    # an open-drain line shows when the chip lets go: where the low it took part in ends
        line = levels[base]; lows = [(t, u) for (t, x), (u, y) in zip(line, line[1:]) if x == 0]; own = drives[base]
        for i in range(1, len(own)):
            if own[i][1] == bench.FREE and own[i - 1][1] == 0:
                ends = [u for t, u in lows if t < own[i][0] - 1 and u > own[i - 1][0] + 1]
                if ends: own[i] = (ends[-1], bench.FREE)
    return levels, wrong, rests, off, counts, drives


def judge(folder, name, tag, run):
    j, equ, img, scope, host, verdict, ticks, log = run
    khz = equ["CLK_KHZ"]; rec, R = recording(folder, name, tag)
    levels, wrong, rests, off, counts, drives = compare(name, scope, host, log, rec, khz)
    keep, told, was = list(scope.levels), list(host.words), list(scope.drives); first = 0 if name in ("adb", "ds1302") else host.log[0][0]
    for p, mine in levels.items(): scope.levels[p] = [c for c in keep[p] if c[0] < first] + mine
    for p, x in drives.items(): scope.drives[p] = x
    host.received[host.ctx][:] = [w for _, w in R["words"]]; words = list(host.words)
    v = verdict()
    scope.levels, scope.drives = keep, was; host.received[host.ctx][:] = told
    fault, trip = int(R["end"][2][6:14], 16) >> 31, int(R["end"][4][6:14], 16); pair = P.parse_pair(int(R["end"][1][6:14], 16), 0)
    if name != "ds1302" and words != told: wrong.append(f"words {[f'{w:08X}' for w in words]}")     # (of a longer burst the words after the second may be lost: the checker counts them)
    if fault or trip or R["full"]: wrong.append(f"fault {fault}, tripwires {trip}, recording full {R['full']}")
    if R["stop"] is not None and "alone" not in tag and (pair["driver"], pair["live"]) != (1, [1]): wrong.append(f"after the stop the pair is {pair}")
    return {"ok": not wrong and v.status == "PASS", "wrong": wrong, "checker": v.status, "rules": v.rules, "lines": v.lines()[:3], "counts": counts, "off": [min(off, default=0), max(off, default=0)]}


SKIP = ("_gen", "_script", "step", "machine", "wire", "devices")


def kept(name):
    """play(name), its outcome kept on disk: the adb exchange alone takes the simulator a minute"""
    f = BUILD / f"{name}.pickle"; equ = RUNS[name][0]
    j = checker(name); src = (REPO / "firmware" / j.PROGRAM).read_text(encoding="utf-8")
    if f.exists():
        mark, parts, ticks, log = pickle.loads(f.read_bytes())
        if mark == (equ, src):
            scope, host, _, verdict, _ = j.chip(CASE, equ)
            for o, x in zip([scope, *scope.devices], parts): o.__dict__.update(x)
            return j, equ, bench.image(j.PROGRAM, equ, src), scope, host, verdict, ticks, log
    r = play(name); scope = r[3]; f.parent.mkdir(parents=True, exist_ok=True)

    def plain(k, v):
        try: pickle.dumps(v)
        except Exception: return False
        return k not in SKIP
    f.write_bytes(pickle.dumps(((equ, src), [{k: v for k, v in o.__dict__.items() if plain(k, v)} for o in [scope, *scope.devices]], r[6], r[7])))
    return r


def jobs(name):
    """{tag: job}"""
    run = kept(name); scope, host, khz = run[3], run[4], run[1]["CLK_KHZ"]; us = khz / 1000; rng = random.Random(name); base, n = RUNS[name][1:3]
    moves = [t / us for p in range(base, base + n) for t, _ in scope.drives[p] if t > 0 and (name in ("adb", "ds1302") or t >= host.log[0][0])]
    a, b = min(moves), max(moves); out = {"": make(name, run), "-pair": make(name, run, pair=True)}
    for i in range(STOPS): out[f"-stop{i}"] = make(name, run, pair=True, stop=int(rng.uniform(a, b)))
    for i in range(ALONE): out[f"-alone{i}"] = make(name, run, stop=int(a + (b - a) * (0.1 + 0.2 * i)))
    broken = importlib.import_module(name + "_broken").BROKEN; here = [x for x in broken if x[-1] == CASE and not (len(x) > 4 and x[3])]
    src = (REPO / "firmware" / f"{name}.asm").read_text(encoding="utf-8")
    for i, x in enumerate((here or broken)[:2]):
        assert x[1] in src
        out[f"-broken{i}"] = make(name, run, source=src.replace(x[1], x[2]), broken=x[0])
    if name == "zxtape": out["-header"] = header()
    return out


def tape():
    """A whole header block for zxtape's build without parameters: 8,063 pilot pulses and 19 bytes, 5 s. It is not simulated."""
    j = importlib.import_module("zxtape"); equ = {"CLK_KHZ": 25000, "PIN_EAR": 1}; T = 1 / 3.5
    data = [0x00, 0x00, *b"ESCAPEMENT", 0x0A, 0x00, 0x0A, 0x00, 0x0A, 0x00]; at = 100 + (8063 * 2168 + 667 + 735) * T; ends = []
    for v in data:
        at += sum(2 * (1710 if v >> i & 1 else 855) for i in range(8)) * T; ends.append(at)
    return j, equ, data, [100, 110, 120] + [int(x + 300) for x in ends[:len(data) - 3]], at


def header():
    from escert import certify
    j, equ, data, when, end = tape(); img = bench.image(j.PROGRAM, equ); assert all(c.status == "CHECKED" for c in certify(img))
    J = make("zxtape", (j, {"CLK_KHZ": 25000}, img, *kept("zxtape")[3:]))
    return dict(J, events=[[t, P.plan_mbx_push(0, w)[0].hex(), 0] for t, w in zip(when, j.words(data))], us=int(end + 30000), buf=40000, told=1)


def header_judged(folder):
    j, equ, data, when, _ = tape(); khz = equ["CLK_KHZ"]; j.CASES["header"] = ("exchange", [("b", data, {})], None)
    scope, host, _, verdict, ticks = j.chip("header", equ); rec, R = recording(folder, "zxtape", "-header"); pos = [(t * khz / 1e6, x) for t, _, x in rec]
    place = [0, *itertools.accumulate(j.pulses(data, 8063))]; off = [t - pos[0][0] - a * khz / 3500 for a, (t, _) in zip(place, pos)]; mid = (min(off) + max(off)) / 2
    zero = pos[0][0] - 2000; scope.t = ticks - 1; scope.levels[1] = [scope.levels[1][0]] + [(round(t - zero - mid), x) for t, x in pos]
    scope.drives[1] = [(-1, bench.FREE), (100, 0), *scope.levels[1][1:]]
    host.log[:] = [(int(t * khz / 1000), 0, w) for t, w in zip(when, j.words(data))]; host.received[host.ctx][:] = [w for _, w in R["words"]]; host.done = True
    v = verdict(); same = len(place) == len(pos); long = (pos[-1][0] - pos[0][0]) / khz / 1000
    return v.status == "PASS" and same, (f"{len(pos)} edges of {len(place)}, {min(off) - mid:+.2f} to {max(off) - mid:+.2f} ticks from their places over {long:.2f} s, "
                                         f"checker {v.status} {v.lines()[:2] or ''}")


def judged(folder, name):
    """A program's lines of results.txt, and whether all is as it should be."""
    run = kept(name); tags = sorted(f.name[len(name):-len(".bin.gz")] for f in folder.glob(f"{name}*.bin.gz")); R = {t: judge(folder, name, t, run) for t in tags if t != "-header"}
    x = R[""]; stops = [r["ok"] for t, r in R.items() if "stop" in t]; alone = [not r["ok"] for t, r in R.items() if "alone" in t]; good = x["ok"] and R["-pair"]["ok"] and all(stops) and all(alone)
    out = [f"{name}: {'PASS' if x['ok'] else 'FAIL'}: {x['counts']['chip']} edges of the chip, "
           f"{x['off'][0]:+.1f} to {x['off'][1]:+.1f} ticks from the simulator's, checker {x['checker']} {x['wrong'][:3] or ''} {x['lines'] or ''}",
           f"    with an understudy {'PASS' if R['-pair']['ok'] else 'FAIL'}; its driving copy stopped: {sum(stops)} of {len(stops)} pass; "
           f"the same stop without an understudy: {sum(alone)} of {len(alone)} fail"]
    for t, r in R.items():
        if "broken" in t:
            what = json.loads((folder / f"{name}{t}.json").read_text(encoding="utf-8"))["broken"]; good = good and not r["ok"]
            out.append(f"    broken on purpose ({what}): {'NOT SEEN' if r['ok'] else 'refused'}, "
                       f"checker {r['checker']} {', '.join(r['rules'])}, {len(r['wrong'])} differences from the simulator")
        elif not r["ok"] and "alone" not in t: out.append(f"    {t[1:] or 'alone'}: {r['wrong'][:3]} {r['lines']}")
    if name == "zxtape" and "-header" in tags:
        ok, line = header_judged(folder); good = good and ok; out.append(f"    a whole header block at the speed of a tape: {'PASS' if ok else 'FAIL'}: {line}")
    return good, out


class Pico:
    """Runs round3pico.py on the board and sends it a job in pieces, since not much of it fits at once."""

    def __init__(self, port):
        from mpremote.transport_serial import SerialTransport
        self.t = SerialTransport(port, 115200); self.t.enter_raw_repl(soft_reset=True); self.do((HERE / "round3pico.py").read_text(encoding="utf-8"))

    def do(self, text, timeout=20):
        out, err = self.t.exec_raw(text, timeout=timeout)
        if err: raise SystemExit("the Pico: " + err.decode()[-700:])
        return out

    def put(self, data, then):
        self.do(f"B = bytearray({len(data)})")
        for i in range(0, len(data), 512):
            if any(data[i:i + 512]): self.do(f"B[{i}:{min(i + 512, len(data))}] = {data[i:i + 512]!r}")
        self.do(then)

    def run(self, J):
        fx = bytes.fromhex; self.do("J.clear(); KEEP[0] = KEEP[1] = None; gc.collect()")
        self.do(f"J.update({ {k: J[k] for k in ('clk', 'pin', 'n', 'pull', 'us', 'buf', 'rate', 'told', 'slips')}!r})")
        self.do(f"J['start'] = {fx(J['start'])!r}; J['pop'] = {fx(J['pop'])!r}; J['end'] = {[fx(x) for x in J['end']]!r}; J['load'] = []; J['check'] = []; J['events'] = []")
        for f in J["load"]: self.put(fx(f), "J['load'].append(B)")
        for f, w in J["check"]: self.put(fx(w), f"J['check'].append(({fx(f)[:3]!r} + bytes({max(0, len(fx(f)) - 3)}), B))")
        for i in range(0, len(J["events"]), 8): self.do(f"J['events'] += {[(a, fx(b), c) for a, b, c in J['events'][i:i + 8]]!r}")
        self.put(struct.pack(f"<{len(J['stream'])}I", *J["stream"]), "J['stream'] = B if len(B) else None")
        self.do("del B; run()", 30); R = json.loads(self.do("sys.stdout.write(json.dumps(KEEP[1]))"))
        raw = b"".join(base64.b64decode(self.do(f"sys.stdout.write(binascii.b2a_base64(KEEP[0][{i}:{i + 3000}]))")) for i in range(0, R["used"], 3000))
        return raw, dict(R, rate=J["rate"], stop=J["stop"], broken=J["broken"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("do", choices=("run", "judge")); ap.add_argument("rest", nargs="+")
    a = ap.parse_args(); port = a.rest.pop(0) if a.do == "run" else None; folder = Path(a.rest[0]); names = a.rest[1:] or list(RUNS); ok = True
    with ProcessPoolExecutor(6) as pool:
        if port:
            folder.mkdir(parents=True, exist_ok=True); pico = Pico(port)
            for name, J in zip(names, pool.map(jobs, names)):
                t = time.time()
                for tag, job in J.items():
                    raw, R = pico.run(job); (folder / f"{name}{tag}.bin.gz").write_bytes(gzip.compress(raw, mtime=0))
                    (folder / f"{name}{tag}.json").write_text(json.dumps(R) + "\n", encoding="utf-8", newline="\n")
                print(f"{name}: {len(J)} runs in {time.time() - t:.0f} s", flush=True)
        text = []
        for good, lines in pool.map(judged, [folder] * len(names), names):
            ok = ok and good; text += lines; print("\n".join(lines), flush=True)
    (folder / "results.txt").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
    return not ok


if __name__ == "__main__":
    sys.exit(main())
