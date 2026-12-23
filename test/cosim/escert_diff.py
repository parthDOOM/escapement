#!/usr/bin/env python3
"""escert differential campaign (3.4).

    python test/cosim/escert_diff.py [--gens ci,lu,...] [--n N] [--jobs J] [--out FILE.jsonl]
                                     [--escert DIR] [--witness T]

escert (sw/escert) proves, per context, that no ADMIT fault (MASK, OWNER, PAST, ORDER,
OVERLAP, CONFIG), no ILLEGAL word and no PC_RANGE can occur for any input, and states
bounds: min_lead (the least lead of any queued event), and with the line unit, per SEND
the lead and deadline - ge on a quiet line, and per GETL the most ticks W from the arm
(or its last timeout) to the wait. This campaign certifies programs from several
generators and runs each on the ISS (exact to the tick; proved against the RTL by the
lockstep co-simulation), with its own board, host and host events, and checks every
CHECKED context against its certificate:

    FAULT      the context faulted (any cause: escert excludes all three reachable ones)
    LEAD       an event queued with a lead below the certified min_lead
    GETL_W     a GETL on an armed, quiet receiver began waiting more than W after the arm
    SEND_LEAD  a SEND on a quiet line queued with a lead below the site's bound
    SEND_TURN  deadline - ge of such a SEND outside the site's interval
    SEND_DROP  such a SEND dropped (late) where the certificate says "on time"

Any of these is an escert soundness bug (or an ISS bug). "Quiet" follows escert's own
`stale` rule (sw/escert/__init__.py): a receive that ended before its GETL began waiting,
or an owner LDT/STT/LINE/SEND that waited while the receiver was armed, makes the path
stale until a GETL waits for a receive's end.

Generators (each seed keeps its program; see escdiff_gen.py for the new ones):
    ci      progen.gen_program, CI's boards and host            (seeds 1..)
    cipair  the same programs in pair mode, as test_pair_random  (seeds 1..)
    lu      progen.gen_lu_program, lu_board                       (seeds 1..)
    lub     the same, owner on bank B                              (seeds 1..)
    corner  progen.corner_case (corner coverage), with its host events           (seeds CORNER_SEED0..)
    rxr     escdiff_gen.gen_rxr, loose slacks                      (seeds RXR_SEED0..)
    rxrt    the same, tightened: the least slacks still CHECKED
    wtp     escdiff_gen.gen_wtp (waits, tape, pair), loose         (seeds WTP_SEED0..)
    wtpt    the same, tightened
    lux     escdiff_gen.gen_lux (configurations in a row, OFF, pages, hosts silent for up to
            2^32 ticks), loose                                     (seeds LUX_SEED0..)
    luxt    the same, tightened
    fw      the shipped firmware, demo board environment (200,000 ticks)
    fwcase  the co-simulation firmware cases with their bus models (fw_cases.py)

Statuses: CHECKED; REFUTED (the context faulted in its own run, or escert.witness found
a fault); NOT_PROVEN (POSSIBLE, no fault found); ERROR (escert crashed). The exit status is 1
on any bound violation and on any ERROR (an escert crash, an ISS assertion, a build failure). --escert DIR
puts DIR first on the path, so DIR/escert is the checker under test (a scratch copy with
a prototype change). One JSON line per program goes to --out; the summary goes to stdout.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import traceback
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
M32 = 0xFFFFFFFF
GENS = ["ci", "cipair", "lu", "lub", "corner", "rxr", "rxrt", "wtp", "wtpt", "lux", "luxt", "fw", "fwcase"]
SKIP_FW = {"replay.asm"}


def _setup(escert_dir: str | None) -> None:
    for p in (str(HERE), str(REPO / "sw")):
        if p not in sys.path:
            sys.path.insert(0, p)
    if escert_dir:
        sys.path.insert(0, escert_dir)


def _s32(v: int) -> int:
    v &= M32
    return v - (1 << 32) if v >> 31 else v


def _num(v):
    """JSON-safe bound: +-inf as strings."""
    if v == float("inf"):
        return "inf"
    if v == float("-inf"):
        return "-inf"
    return int(v)


# --------------------------------------------------------------------------- cases


def seeds_of(gen: str, n: int, start: int | None = None) -> list:
    import progen
    import escdiff_gen as eg
    base = {"ci": 1, "cipair": 1, "lu": 1, "lub": 1, "corner": progen.CORNER_SEED0,
            "rxr": eg.RXR_SEED0, "rxrt": eg.RXR_SEED0, "wtp": eg.WTP_SEED0, "wtpt": eg.WTP_SEED0,
            "lux": eg.LUX_SEED0, "luxt": eg.LUX_SEED0}
    if gen == "fw":
        return sorted(p.name for p in (REPO / "firmware").glob("*.asm") if p.name not in SKIP_FW)
    if gen == "fwcase":
        from fw_cases import FIRMWARE_CASES
        return list(FIRMWARE_CASES)
    s0 = base[gen] if start is None else start
    return list(range(s0, s0 + n))


def _placed(image, g: dict):
    """The image in its program page, for a generator that names one."""
    if g.get("page") is None:
        return image
    from escasm import paged
    return paged({g["page"]: image})


def build(gen: str, key, vals: dict | None = None) -> dict | None:
    """Everything one run needs: src, image, board, board_b, half, host factory (twins),
    events factory (twins), ticks, stop_when_idle, disturbed contexts. None if the seed
    makes no program (the assembler refuses it, or no context pairs)."""
    import progen
    from escasm import AsmError, assemble, assemble_file
    from esciss.machine import no_board_b
    c = {"board_b": no_board_b, "half": None, "host": None, "events": None,
         "stop_when_idle": False, "disturbed": set(), "vals": None}
    if gen in ("ci", "cipair"):
        src = progen.gen_program(key)
        try:
            image = assemble(src)
        except AsmError:
            return None
        if gen == "cipair":
            en = image.ctx_enable
            pair = [bool(en[k]) and not en[k ^ 2] for k in range(4)]
            if not any(pair):
                return None
            image.ctx_pair = pair
        c.update(src=src, image=image, board=progen.make_board(key), board_b=progen.make_board_b(key),
                 host=progen.make_host(key), ticks=4000, stop_when_idle=True)
    elif gen in ("lu", "lub"):
        src = progen.gen_lu_program(key, bank_b=gen == "lub")
        c.update(src=src, image=assemble(src), board=progen.lu_board(key), ticks=6000)
        if gen == "lub":
            c["board_b"] = progen.lu_board_b(key)
    elif gen == "corner":
        k = progen.corner_case(key)
        ev = k["events"]()
        dist = set()
        for m in list(ev.cstop.values()) + list(ev.cstart.values()):
            dist |= {j for j in range(4) if m >> j & 1}
        c.update(src=k["src"], image=k["image"], board=k["board"], half=k["half"], ticks=k["ticks"],
                 events=k["events"], disturbed=dist)
    elif gen in ("rxr", "rxrt", "wtp", "wtpt", "lux", "luxt"):
        import escdiff_gen as eg
        g = {"rxr": eg.gen_rxr, "wtp": eg.gen_wtp, "lux": eg.gen_lux}[gen[:3]](key)
        v = vals if vals is not None else g["slots"]
        src = eg.fill(g["template"], v)
        try:
            image = _placed(assemble(src), g)
        except AsmError:                         # (a lux program over 256 words)
            return None
        c.update(src=src, image=image, board=g["board"], half=g.get("half"), idle=g.get("idle"),
                 host=g.get("host"), ticks=g["ticks"], vals=v, template=g["template"],
                 slots=g["slots"], page=g.get("page"))
    elif gen == "fw":
        src = (REPO / "firmware" / key).read_text()
        c.update(src=src, image=assemble_file(REPO / "firmware" / key), board=None, ticks=200_000,
                 stop_when_idle=True)
    elif gen == "fwcase":
        from fw_cases import FIRMWARE_CASES, fw_image
        fw, ticks, factory = FIRMWARE_CASES[key]
        c.update(src=f"; fw_cases {key} ({fw})", image=fw_image(key, fw, REPO / "firmware"),
                 factory=factory, ticks=ticks)
    else:
        raise ValueError(gen)
    return c


# --------------------------------------------------------------------------- the ISS run


class Observer:
    """Hooks on Machine._commit and Machine._fault: faults, leads, GETL waits, SENDs."""

    def __init__(self, certs: dict):
        self.certs = certs                       # ctx -> Cert
        self.faults: list = []                   # (ctx, cause, subcode, pc, tick)
        self.ctx = {k: dict(wpc=None, wstart=0, armed=False, lua=0, stale=False, ge=None,
                            last_getl=None) for k in range(4)}
        self.min_lead = {}                       # ctx -> (lead, pc, tick)
        self.events = Counter()                  # ctx -> events queued
        self.getl = {}                           # (ctx, pc) -> max W measured (quiet)
        self.send = {}                           # (ctx, pc) -> dict
        self.viol: list = []                     # (ctx, kind, detail)

    def commit(self, m, cm, tm: int) -> None:
        from esciss.decode import decode
        k, st = cm.k, self.ctx[cm.k]
        if cm.outcome == "W":
            if st["wpc"] != cm.pc:
                st["wpc"], st["wstart"] = cm.pc, tm
            return
        first = st["wstart"] if st["wpc"] == cm.pc else tm
        st["wpc"] = None
        if cm.outcome != "C":
            return
        d = decode(cm.insn)
        name = d.name if d else None
        waited = first != tm
        cert = self.certs.get(k)
        checked = cert is not None and cert.status == "CHECKED"
        if cm.append is not None:
            lead = cm.lead & M32
            self.events[k] += 1
            if k not in self.min_lead or lead < self.min_lead[k][0]:
                self.min_lead[k] = (lead, cm.pc, tm)
        if name in ("LDT", "STT") and waited and st["armed"]:
            st["stale"] = True
        elif name == "LINE":
            v = cm.r[d.f["rs"]] & M32
            if waited and st["armed"]:
                st["stale"] = True
            if v >> 28 == 1:
                st["armed"], st["lua"] = True, tm
            else:
                st["armed"] = False
        elif name == "GETL":
            if st["armed"] and not st["stale"] and checked and cm.pc in cert.getls:
                w = first - st["lua"]
                key = (k, cm.pc)
                self.getl[key] = max(self.getl.get(key, -1), w)
                if w > cert.getls[cm.pc]:
                    self.viol.append((k, "GETL_W", f"GETL pc {cm.pc} waits {w} ticks after the arm "
                                      f"(t={first}), bound {_num(cert.getls[cm.pc])}"))
            if cm.z == 1:
                e = cm.tmr & M32
                st["last_getl"] = (first, tm, e, st["armed"])    # (wait, completion, end, a receive)
                if st["armed"]:
                    st["stale"] = _s32(e - first) < 0
                st["armed"], st["ge"] = False, e
            elif st["armed"]:
                st["lua"] = tm
        elif name == "SEND":
            if waited and st["armed"]:
                st["stale"] = True
            if checked and cm.pc in cert.sends and not st["stale"]:
                site = cert.sends[cm.pc]
                rec = self.send.setdefault((k, cm.pc), {"n": 0, "lead": None, "turn": [None, None],
                                                         "drops": 0})
                rec["n"] += 1
                if cm.z == 1 and cm.append is not None:
                    lead = cm.lead & M32
                    rec["lead"] = lead if rec["lead"] is None else min(rec["lead"], lead)
                    if lead < site.lead:
                        self.viol.append((k, "SEND_LEAD", f"SEND pc {cm.pc} at t={tm} lead {lead}, "
                                          f"bound {_num(site.lead)}"))
                    if st["ge"] is not None and site.turn[0] <= site.turn[1]:
                        turn = _s32((cm.tmr & M32) - st["ge"])
                        rec["turn"] = [turn if rec["turn"][0] is None else min(rec["turn"][0], turn),
                                       turn if rec["turn"][1] is None else max(rec["turn"][1], turn)]
                        # (the chip's difference is modulo 2^32, the certificate's is not)
                        if not any(site.turn[0] <= turn + j <= site.turn[1] for j in (0, 1 << 32, -(1 << 32))):
                            self.viol.append((k, "SEND_TURN", f"SEND pc {cm.pc} at t={tm} deadline - ge "
                                              f"= {turn}, certified [{_num(site.turn[0])}, "
                                              f"{_num(site.turn[1])}]"))
                else:
                    rec["drops"] += 1
                    if not site.drop:
                        self.viol.append((k, "SEND_DROP", f"SEND pc {cm.pc} at t={tm} dropped; the "
                                          "certificate says on time"))
            if cm.z == 1 and cm.append is not None:
                st["armed"] = False


def _skip(m, d: int) -> None:
    """d (a multiple of 4) ticks pass in which nothing but the wait of one context happens."""
    for x in m.ctx:                              # (its attempts see the timer pass: sec. 7.3)
        # (one that passed since the last attempt counts too: the next would see it)
        x.passed = x.passed or (x.tmr - m.now) & M32 < d or (m.now - x.tmr) & M32 < 1 << 31
    m.now += d
    for x in m.ctx:
        for f in x.inflight:
            f.commit_tick += d


def _run_idle(m, case: dict) -> None:
    """Run a one-context program in steps. Where it waits in a POP, a WAITT or a GETL with its FIFO
    empty and the line unit idle, time jumps: a POP gets its word after the next of the case's idle
    times (up to 2^32 ticks), a WAITT is taken to just before its tick."""
    from esciss.decode import decode
    from esciss.machine import RUNNING
    idle, x = iter(case["idle"]), None
    end = case["ticks"]
    while end > 0:
        m.run(8, stop_when_idle=False)
        end -= 8
        x = next((c for c in m.ctx if c.state == RUNNING), None)
        if x is None:
            return
        while x.tx:                              # (no program here pushes; kept simple)
            m.host_tx_pop(m.ctx.index(x))
        if x.fifo or m.lu.busy() or x.chk.active:
            continue
        insn = decode(m.imem[m.imem_index(m.ctx.index(x), x.pc)])
        name = insn.name if insn else None
        if name == "POP" and not x.rx:
            d = next(idle, None)
            if d is None:
                return
            _skip(m, d)
            m.host_rx_push(m.ctx.index(x), 1)
        elif name in ("WAITT", "WAITP"):
            left = _s32(x.tmr - m.now)
            if left > 400 and not x.passed:      # (a timer that has passed is not waited for)
                _skip(m, (left - 60) & ~3)


def iss_run(case: dict, certs: dict) -> tuple:
    """Run the case on the ISS with the observer attached. (observer, machine, error)."""
    from esciss import Machine
    obs = Observer(certs)
    holder = {}
    if case.get("factory") is not None:          # a fw_cases bus-model case
        from esciss.machine import no_board_b
        board, host, check, *bb = case["factory"]()
        m = Machine(case["image"], board=board, board_b=bb[0] if bb else no_board_b,
                    half=getattr(board, "half", None))
        if host is not None:
            host.machine = m
    else:
        base = case["board"]
        host = case["host"]() if case["host"] else None
        ev = case["events"]() if case["events"] else None

        def board(t, o, oe):
            if t >= 0:                           # (the start cycle, -1, runs in Machine())
                if host is not None:
                    host.step(t, None)
                if ev is not None:
                    ev.iss_cycle(holder["m"], t)
            if base is None:                     # the shipped firmware: the ISS's default
                from esciss.machine import default_board   # board (proof_table.py's table 1)
                return default_board(t, o, oe)
            return base(t, o, oe)
        m = Machine(case["image"], board=board, board_b=case["board_b"], half=case["half"],
                    record=False, log_tape=True)
        holder["m"] = m
        if host is not None:
            host.machine = m
    oc, of = m._commit, m._fault

    def _commit(j, fl, tm, sync, plan):
        cm = oc(j, fl, tm, sync, plan)
        obs.commit(m, cm, tm)
        return cm

    def _fault(k, cause, sub, pc, tm, new_oe):
        obs.faults.append((k, cause, sub, pc, tm, obs.ctx[k]["last_getl"]))
        return of(k, cause, sub, pc, tm, new_oe)
    m._commit, m._fault = _commit, _fault
    err = None
    try:
        if case.get("idle"):
            _run_idle(m, case)
        else:
            m.run(case["ticks"], stop_when_idle=case["stop_when_idle"])
    except AssertionError as e:
        err = f"ISS assertion: {e} (at t={m.now})"
    return obs, m, err


# --------------------------------------------------------------------------- certify


def certify_all(image) -> list:
    from escert import certify
    return certify(image, witness_trials=0)


def tighten(gen: str, key, case: dict, budget: int = 90) -> tuple:
    """The least slacks that keep CHECKED every context CHECKED at generous slacks: first
    one value for all, then each slack alone, in a seeded order. (vals, calls) or
    (None, calls) if no context is CHECKED even then."""
    import escdiff_gen as eg
    from escasm import assemble
    tpl, slots = case["template"], case["slots"]

    def make(vals):
        return _placed(assemble(eg.fill(tpl, vals)), case)
    calls = [0]

    def checked(vals) -> set:
        calls[0] += 1
        return {c.ctx for c in certify_all(make(vals)) if c.status == "CHECKED"}

    want = set()
    for big in (64, 256, 2048):
        want = checked({s: big for s in slots})
        if want:
            break
    if not want:
        return None, calls[0]
    lo, hi = 1, big
    while lo < hi:                                # one value for every slack
        mid = (lo + hi) // 2
        if want <= checked({s: mid for s in slots}):
            hi = mid
        else:
            lo = mid + 1
    vals = {s: hi for s in slots}
    order = sorted(slots)
    random.Random(f"{gen}:{key}").shuffle(order)  # (not hash(): Python salts a string's)
    for s in order:                               # then each alone
        if calls[0] >= budget:
            break
        lo, hi = 1, vals[s]
        while lo < hi and calls[0] < budget:
            mid = (lo + hi) // 2
            v = dict(vals, **{s: mid})
            if want <= checked(v):
                hi = mid
            else:
                lo = mid + 1
        vals[s] = hi
    return vals, calls[0]


# --------------------------------------------------------------------------- one program


def run_one(job) -> dict:
    gen, key, witness_trials = job
    t0 = time.time()
    rec = {"gen": gen, "key": key}
    try:
        case = build(gen, key)
        if case is None:
            rec["skip"] = True
            return rec
        if gen in ("rxrt", "wtpt", "luxt"):
            vals, calls = tighten(gen, key, case)
            rec["tighten_calls"] = calls
            if vals is None:
                rec["untightenable"] = True
            else:
                case = build(gen, key, vals)
        rec["vals"] = case["vals"]
        try:
            certs = certify_all(case["image"])
        except Exception as e:                    # an escert crash is a finding too
            rec["escert_error"] = f"{type(e).__name__}: {e}"
            rec["trace"] = traceback.format_exc()[-1500:]
            certs = []
        cmap = {c.ctx: c for c in certs}
        obs, m, err = iss_run(case, cmap)
        rec["iss_error"] = err
        rec["ticks_run"] = m.now
        # tape words escert reads as constants that the run wrote (another value)
        # (escert reads tape constants only in a context that uses the line unit: the others
        # need no const_tape, which can cost seconds on a large program)
        from escert import _uses_line, const_tape
        img = case["image"]
        consts = (const_tape(img) if any(en and _uses_line(img, k)
                                         for k, en in enumerate(img.ctx_enable)) else {})
        rec["const_overwritten"] = sorted({a for _, a, w in m.tape_log
                                           if a in consts and w != consts[a]})
        ctxs = []
        faulted = {f[0]: f for f in obs.faults}
        for c in certs:
            st = c.status
            refuted_by = None
            if st == "POSSIBLE":
                if c.ctx in faulted:
                    st, refuted_by = "REFUTED", "run"
                elif witness_trials:
                    from escert import witness
                    w = witness(case["image"], c.ctx, witness_trials)
                    st, refuted_by = ("REFUTED", "witness") if w else ("NOT_PROVEN", None)
                else:
                    st = "NOT_PROVEN"
            ml = obs.min_lead.get(c.ctx)
            d = {"ctx": c.ctx, "status": st, "refuted_by": refuted_by,
                 "findings": [(f.kind, f.pc, f.note[:80]) for f in c.findings[:3]],
                 "notes": [n[:120] for n in c.notes[:4]],
                 "bound": _num(c.min_lead), "events_sites": c.events,
                 "measured_min_lead": ml[0] if ml else None, "min_lead_pc": ml[1] if ml else None,
                 "min_lead_t": ml[2] if ml else None, "events": obs.events[c.ctx],
                 "fault": faulted.get(c.ctx),
                 "getls": {str(pc): {"bound": _num(w), "measured": obs.getl.get((c.ctx, pc))}
                           for pc, w in c.getls.items()},
                 "sends": {str(pc): {"lead_bound": _num(x.lead), "turn": [_num(x.turn[0]), _num(x.turn[1])],
                                     "drop": x.drop, "measured": obs.send.get((c.ctx, pc))}
                           for pc, x in c.sends.items()},
                 "disturbed": c.ctx in case["disturbed"]}
            if c.status == "CHECKED":
                v = []
                if c.ctx in faulted:
                    f = faulted[c.ctx]
                    v.append(("FAULT", f"cause {f[1]} sub {f[2]} at pc {f[3]} t={f[4]}"))
                if ml and ml[0] < c.min_lead:
                    v.append(("LEAD", f"lead {ml[0]} at pc {ml[1]} t={ml[2]}, bound {_num(c.min_lead)}"))
                if not d["disturbed"]:
                    v += [(kind, det) for k, kind, det in obs.viol if k == c.ctx]
                d["violations"] = v
                if ml and c.min_lead != float("inf"):
                    d["margin"] = ml[0] - int(c.min_lead)
            ctxs.append(d)
        rec["ctxs"] = ctxs
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {e}"
        rec["trace"] = traceback.format_exc()[-2000:]
    rec["secs"] = round(time.time() - t0, 2)
    return rec


def _init(escert_dir):
    _setup(escert_dir)


def program_status(rec) -> str:
    sts = [c["status"] for c in rec.get("ctxs", [])]
    if not sts:
        return "ERROR"
    for s in ("ERROR", "REFUTED", "NOT_PROVEN"):
        if s in sts:
            return s
    return "CHECKED"


def summary(recs: list) -> str:
    out = []
    by = defaultdict(Counter)
    byc = defaultdict(Counter)
    for r in recs:
        if r.get("skip"):
            continue
        g = r["gen"]
        if "error" in r or "escert_error" in r:
            by[g]["ERROR"] += 1
            continue
        by[g][program_status(r)] += 1
        for c in r["ctxs"]:
            byc[g][c["status"]] += 1
    cols = ["CHECKED", "REFUTED", "NOT_PROVEN", "ERROR"]
    out.append("| Generator | Programs | " + " | ".join(cols) + " | Contexts CHECKED / all |")
    out.append("| --- | --- | " + " | ".join("---" for _ in cols) + " | --- |")
    for g in GENS:
        if g in by:
            n = sum(by[g].values())
            out.append(f"| {g} | {n} | " + " | ".join(str(by[g][c]) for c in cols)
                       + f" | {byc[g]['CHECKED']} / {sum(byc[g].values())} |")
    viol = [(r["gen"], r["key"], c["ctx"], v) for r in recs for c in r.get("ctxs", [])
            for v in c.get("violations", [])]
    nck = sum(1 for r in recs for c in r.get("ctxs", []) if "violations" in c)
    out.append(f"\nCHECKED contexts run: {nck}; refusals and bound violations: {len(viol)}")
    for g, k, ctx, v in viol[:40]:
        out.append(f"- {g} {k} ctx {ctx}: {v[0]}: {v[1]}")
    errs = [r for r in recs if "error" in r or "escert_error" in r or r.get("iss_error")]
    for r in errs[:10]:
        out.append(f"- ERROR {r['gen']} {r['key']}: {r.get('error') or r.get('escert_error') or r.get('iss_error')}")
    return "\n".join(out)


def classify(rec: dict, ctx: dict, v: tuple) -> str:
    """The cause of one refusal or bound violation, from what the run recorded."""
    kind, det = v
    if rec.get("const_overwritten"):
        return "const-tape"            # a word escert reads as constant was written in the run
    if kind == "FAULT":
        f = ctx["fault"]
        lg = f[5] if len(f) > 5 else None
        if f[1] == 3 and f[2] in (2, 6) and any("image value" in n for n in ctx.get("notes", [])):
            return "config-image"      # a CONFIG of a block escert checked at its image value
        if lg and lg[3] and lg[1] - lg[2] > 2 * 4:
            return "rx-tail"           # the last GETL completed more than 8 ticks after e
    return "other"


def report(recs: list) -> str:
    out = [summary(recs), ""]
    cls = defaultdict(Counter)
    for r in recs:
        for c in r.get("ctxs", []):
            for v in c.get("violations", []):
                cls[r["gen"]][classify(r, c, v)] += 1
    if cls:
        out.append("Refusals and violations by cause (const-tape, config-image, rx-tail, other):")
        for g in GENS:
            if g in cls:
                out.append(f"- {g}: " + ", ".join(f"{k} {n}" for k, n in sorted(cls[g].items())))
    # bound against measured: CHECKED contexts without a violation
    buckets = ["0", "1", "2", "3", "4-7", "8-63", ">=64", "no event"]

    def bucket(m):
        if m is None:
            return "no event"
        return (str(m) if m < 4 else "4-7" if m < 8 else "8-63" if m < 64 else ">=64")
    lm = defaultdict(Counter)
    gm = defaultdict(Counter)
    sm = defaultdict(Counter)
    for r in recs:
        for c in r.get("ctxs", []):
            if "violations" not in c or c["violations"]:
                continue
            lm[r["gen"]][bucket(c.get("margin"))] += 1
            for pc, x in c["getls"].items():
                if x["measured"] is not None and x["bound"] not in ("inf", "-inf"):
                    gm[r["gen"]][bucket(x["bound"] - x["measured"])] += 1
            for pc, x in c["sends"].items():
                mm = x["measured"]
                if mm and mm["lead"] is not None and x["lead_bound"] not in ("inf", "-inf"):
                    sm[r["gen"]][bucket(mm["lead"] - x["lead_bound"])] += 1
    for title, tab in (("min_lead: measured - certified, per CHECKED context", lm),
                       ("GETL W: certified - measured, per GETL site reached on a quiet line", gm),
                       ("SEND lead: measured - certified, per SEND site reached on a quiet line", sm)):
        out.append(f"\n{title}\n")
        out.append("| Generator | " + " | ".join(buckets) + " |")
        out.append("| --- | " + " | ".join("---" for _ in buckets) + " |")
        for g in GENS:
            if g in tab:
                out.append(f"| {g} | " + " | ".join(str(tab[g][b]) for b in buckets) + " |")
    return "\n".join(out)


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--report":
        recs = [json.loads(x) for x in Path(sys.argv[2]).read_text().splitlines() if x.strip()]
        print(report(recs))
        return 0
    ap = argparse.ArgumentParser(prog="escert_diff")
    ap.add_argument("--gens", default=",".join(GENS))
    ap.add_argument("--n", type=int, default=200, help="seeds per seeded generator")
    ap.add_argument("--n-gen", default="", help="per generator counts, e.g. ci=2000,corner=1000")
    ap.add_argument("--start", default="", help="per generator first seed, e.g. ci=201")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--witness", type=int, default=1, help="escert.witness trials per POSSIBLE context")
    ap.add_argument("--escert", default=None, help="directory holding the escert package to test")
    ap.add_argument("--out", default=None, help="JSON lines, one per program")
    ap.add_argument("--keys", default=None, help="a JSON file of [gen, key] pairs to run instead")
    args = ap.parse_args()
    _setup(args.escert)
    import escert
    print(f"escert from {Path(escert.__file__).parent}", file=sys.stderr)
    counts = {kv.split("=")[0]: int(kv.split("=")[1]) for kv in args.n_gen.split(",") if kv}
    starts = {kv.split("=")[0]: int(kv.split("=")[1]) for kv in args.start.split(",") if kv}
    if args.keys:
        jobs = [(g, k, args.witness) for g, k in json.loads(Path(args.keys).read_text())]
    else:
        jobs = []
        for g in args.gens.split(","):
            jobs += [(g, k, args.witness) for k in seeds_of(g, counts.get(g, args.n), starts.get(g))]
    # long jobs first
    order = {"fw": 0, "fwcase": 1, "corner": 2}
    jobs.sort(key=lambda j: order.get(j[0], 9))
    t0 = time.time()
    recs = []
    fo = open(args.out, "w", encoding="utf-8", newline="\n") if args.out else None
    with Pool(args.jobs, initializer=_init, initargs=(args.escert,)) as pool:
        for i, r in enumerate(pool.imap_unordered(run_one, jobs, chunksize=2)):
            recs.append(r)
            if fo:
                fo.write(json.dumps(r, default=list) + "\n")
                fo.flush()
            if (i + 1) % 500 == 0:
                print(f"  {i + 1}/{len(jobs)} in {time.time() - t0:.0f} s", file=sys.stderr)
    if fo:
        fo.close()
    print(summary(recs))
    print(f"\n{len(jobs)} jobs in {time.time() - t0:.0f} s on {args.jobs} processes")
    bad = any(c.get("violations") for r in recs for c in r.get("ctxs", []))
    # an escert crash, an ISS assertion or a build error is a finding too, not a pass
    errs = sum(1 for r in recs if "error" in r or "escert_error" in r or r.get("iss_error"))
    skips = sum(1 for r in recs if r.get("skip"))
    print(f"{errs} programs with an error; {skips} seeds made no program (too long, or no context to pair)")
    return 1 if bad or errs else 0


if __name__ == "__main__":
    sys.exit(main())
