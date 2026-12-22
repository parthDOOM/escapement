"""Validate one image against a contract: certificate, structure, oracle suites, bounds.

Every suite runs the exact image on the ISS against the oracle's peer and judges the pins
with esccontract.oracle. The first violation becomes a REFUTED verdict with a witness that
`replay()` runs again. The suites:

  shapes     the four command shapes (payload or not, read or not), envelope-edge peers
             and a peer that answers at once
  bytes      all 256 read values with the envelope-edge peer
  served     the longest served hold on every clock, one clock at a time
  stuck      a peer that never releases SCL, on every clock
  first      the shortest stuck hold (timeout.after) on every clock
  random     pairs of back-to-back commands with independent choices on every clock

When esccontract.structure accepts the image, `bounds` runs every command shape with the
longest served hold on every clock, at four arrival phases and with all-ACK and all-NACK
targets. By the structure argument that run bounds any peer in the envelope; the result is
the time from the host's write to the reply and to STOP.
"""

from __future__ import annotations

import random
import time

from escert import certify

from . import oracle, structure
from .oracle import Transaction


def shapes(contract, base=0x42405A00):
    c = contract.command
    w, r = 1 << c["write_data_bit"], 1 << c["read_bit"]
    return [base | w | r, base | r, base | w, base]


class Refuted(Exception):
    def __init__(self, witness):
        super().__init__(witness["violations"][0]["rule"])
        self.witness = witness


def run(image, contract, txs, queued_at, choices, suite):
    obs = oracle.observe(image, contract, txs, queued_at, choices)
    found = oracle.judge(contract, txs, obs)
    if found:
        raise Refuted({"suite": suite, "transactions": [tx.__dict__ for tx in txs], "queued_at": queued_at,
                       "choices": choices, "violations": found[:4]})
    return obs


def replay(image, contract, witness):
    txs = [Transaction(**tx) for tx in witness["transactions"]]
    obs = oracle.observe(image, contract, txs, witness["queued_at"], witness["choices"])
    return oracle.judge(contract, txs, obs)


SUITES = ("shapes", "bytes", "served", "stuck", "first", "random")


def suite_cases(contract, trials=40, seed=0):
    """Yield (suite, transactions, queued_at, choices) for every run of the suites, in order.
    The RTL co-simulation (test/cosim/test_contract_rtl.py) replays the same list."""
    served, after = contract.ticks("peer.hold"), contract.ticks("timeout.after")
    cmds = shapes(contract)
    one = lambda cmd, **kw: [Transaction(cmd, **kw)]
    for cmd in cmds:
        for nacks in (0, 0b1111):
            txs = one(cmd, nacks=nacks, received=0x5A)
            for ch in (oracle.peer_choices(contract, txs), oracle.peer_choices(contract, txs, valid=0, release=0)):
                yield "shapes", txs, [200], ch
    for value in range(256):
        txs = one(cmds[0], received=value)
        yield "bytes", txs, [200 + value % 4], oracle.peer_choices(contract, txs)
    for suite, hold in (("served", served), ("stuck", None), ("first", after)):
        for cmd in cmds:
            txs = one(cmd, nacks=0b0101, received=0xC3)
            for k in range(len(oracle.plan(contract, txs))):
                ch = oracle.peer_choices(contract, txs)
                ch[k]["hold"] = hold
                yield suite, txs, [200 + k % 4], ch
    rng = random.Random(seed)
    for _ in range(trials):
        txs = [Transaction(rng.choice(cmds), rng.randrange(16), rng.randrange(256)) for _ in range(2)]
        ch = oracle.random_choices(contract, txs, rng)
        yield "random", txs, [200, 201 + rng.randrange(4000)], ch


def bound_cases(contract):
    """Yield (command, transactions, origin, choices) for the latest-slot runs."""
    served = contract.ticks("peer.hold")
    for cmd in shapes(contract):
        for nacks in (0, 0b1111):
            for phase in range(4):
                txs = [Transaction(cmd, nacks=nacks, received=0x96)]
                yield cmd, txs, 200 + phase, oracle.peer_choices(contract, txs, hold=served)


def suites(image, contract, trials=40, seed=0):
    counts = dict.fromkeys(SUITES, 0)
    for suite, txs, queued_at, ch in suite_cases(contract, trials, seed):
        run(image, contract, txs, queued_at, ch, suite)
        counts[suite] += 1
    return counts


def bounds(image, contract):
    """Latest-slot runs: every clock held for the longest served time."""
    worst = {}
    for cmd, txs, origin, ch in bound_cases(contract):
        w = worst.setdefault(cmd, {"command": cmd, "reply": 0, "stop": 0, "runs": 0})
        obs = run(image, contract, txs, [origin], ch, "bounds")
        stop = [e[0] for e in oracle.wire_events(obs["line_transitions"], 1 << contract.pins["SCL"],
                                                 1 << contract.pins["SDA"]) if e[1] == "STOP"][0]
        w["reply"] = max(w["reply"], obs["replies"][0][0] - origin)
        w["stop"] = max(w["stop"], stop - origin)
        w["runs"] += 1
    return list(worst.values())


def validate(image, contract, trials=40, seed=0):
    start = time.time()
    report = {"contract": contract.path, "clock_hz": contract.clock_hz}
    certs = certify(image)
    report["certificate"] = [str(c).splitlines()[0] for c in certs]
    if not certs or any(c.status != "CHECKED" for c in certs):
        report.update(verdict="REFUTED", reason="escert did not certify every context CHECKED")
        return report
    try:
        report["structure"] = structure.check(image, contract.context, contract.pins["SCL"], contract.pins["SDA"])
    except structure.StructureError as error:
        report["structure"] = {"failed": str(error)}
    try:
        report["suites"] = suites(image, contract, trials, seed)
        if "failed" not in report["structure"]:
            report["bounds_from_host_write_ticks"] = bounds(image, contract)
    except Refuted as refuted:
        report.update(verdict="REFUTED", reason=refuted.witness["violations"][0]["rule"], witness=refuted.witness)
        report["seconds"] = round(time.time() - start, 1)
        return report
    report["verdict"] = "PASS"
    report["runs"] = sum(report["suites"].values()) + sum(b["runs"] for b in report.get("bounds_from_host_write_ticks", []))
    report["seconds"] = round(time.time() - start, 1)
    return report


def spi_cases(contract, trials=40, seed=0):
    """The SPI suites: (tape, iterator of (suite, frames, choices)) in run order. Every frame
    kind at the slowest and at hostile edge times, all 256 start addresses in 16 runs of 16
    frames (wrap included), and random sequences of frames, cut frames among them."""
    from . import spi_oracle as so
    rng = random.Random(seed)
    tape = [rng.randrange(256) for _ in range(256)]
    read = contract.command.get("read", 0x03)

    def cases():
        kinds = [so.Frame(read, 0x10, 3), so.Frame(0x02, 0x20, 2), so.Frame(0x9F, 0, 1), so.Frame(read, 0xFF, 2),
                 so.Frame(read, 0x30, 2, cut_bits=5)]
        yield "frames", kinds, so.edge_choices(contract, kinds)
        for _ in range(10):
            yield "frames", kinds, so.edge_choices(contract, kinds, rng)
        for base in range(0, 256, 16):
            frames = [so.Frame(read, base + i, 1) for i in range(16)]
            yield "addresses", frames, so.edge_choices(contract, frames, rng)
        for _ in range(trials):
            frames = [so.Frame(rng.choice([read, read, 0x02, 0x05]), rng.randrange(256), rng.randrange(0, 4),
                               rng.choice([0, 0, 0, rng.randrange(1, 8)])) for _ in range(3)]
            frames = [f if f.data_bytes or not f.cut_bits else so.Frame(f.command, f.address, 1, f.cut_bits)
                      for f in frames]
            yield "random", frames, so.edge_choices(contract, frames, rng)
    return tape, cases()


def validate_spi(image, contract, trials=40, seed=0, ctx=None, bank=None, pins=None):
    """Run the SPI suites of spi_cases(); counts are oracle runs (one run is one frame
    sequence), and start_addresses records the 256 READ start addresses the 16 runs cover."""
    from . import spi_oracle as so
    start = time.time()
    tape, cases = spi_cases(contract, trials, seed)
    report = {"contract": contract.path, "clock_hz": contract.clock_hz}
    certs = certify(image)
    report["certificate"] = [str(c).splitlines()[0] for c in certs]
    counts = {"frames": 0, "addresses": 0, "random": 0}
    target = contract if not pins else so._with_pins(contract, pins)
    try:
        for suite, frames, choices in cases:
            obs = so.observe(image, contract, frames, choices, tape, ctx=ctx, bank=bank, pins=pins)
            found = so.judge(target, tape, obs)
            if found:
                raise Refuted({"suite": suite, "frames": [f.__dict__ for f in frames], "choices": choices,
                               "tape_seed": seed, "violations": found[:4]})
            counts[suite] += 1
    except Refuted as refuted:
        report.update(verdict="REFUTED", reason=refuted.witness["violations"][0]["rule"], witness=refuted.witness,
                      seconds=round(time.time() - start, 1))
        return report
    report.update(verdict="PASS", suites=counts, runs=sum(counts.values()), start_addresses=256,
                  seconds=round(time.time() - start, 1))
    return report
