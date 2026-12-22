"""Run generated contract images on the RTL against the contract oracle's own peers.

For every case the image runs twice: on the ISS through the oracle (sw/esccontract), and on
the RTL core with a fresh copy of the same closed-loop board. The pin channels the board
records, the mailbox replies and the IRQ must match tick for tick, and the oracle's judge must
accept the RTL observation. docs/28-CONTRACTS.md describes the contracts and the oracle.

From test/cosim:
    make COCOTB_TEST_MODULES=test_contract_rtl WAVES=0
CONTRACT_RTL picks contracts (comma separated names under contracts/, default all four that
compile); CONTRACT_RTL_OUT=file saves the per-case record as JSON. CONTRACT_RTL_SUITE=full
replays every run of the oracle's suites instead (esccontract.validate: suite_cases and
bound_cases for I2C, 740 runs per contract; spi_cases for SPI, 67), and
CONTRACT_RTL_SHARD=k/n runs every n-th of them from the k-th, so shards can run side by side.
"""

import copy
import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock

from escmodels import HostScript
from esccontract import load, i2c, spi
from esccontract import oracle
from esccontract import spi_oracle as so
from esccontract.oracle import Transaction
from esccontract.validate import bound_cases, shapes, spi_cases, suite_cases
from test_cosim import REPO, run_rtl

DEFAULT = "i2c-measured-50mhz,i2c-fast-25mhz,spi-read-mode0-50mhz,spi-read-mode3-50mhz"


class MailboxMonitor:
    """Replies and the first IRQ of one context, with the oracle's tick numbering."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.replies = []
        self.irq = None

    def rtl_cycle(self, dut, tick, limit):
        if tick >= limit:
            return
        if not (int(dut.mbx_tx_empty.value) >> self.ctx) & 1:
            self.replies.append([tick, (int(dut.mbx_tx_data.value) >> (32 * self.ctx)) & 0xFFFFFFFF])
        if self.irq is None and (int(dut.irq_pending.value) >> self.ctx) & 1:
            code = int(dut.u_core.g_ctx[self.ctx].u_ctx.o_irq_code.value)
            self.irq = [tick, code]


def before(rows, end):
    return [list(r) for r in rows if r[0] < end]


def first_difference(name, channel, rtl, iss):
    for i, (a, b) in enumerate(zip(rtl, iss)):
        if a != b:
            return f"{name}: {channel}[{i}] RTL={a!r} ISS={b!r}"
    return f"{name}: {channel} lengths RTL={len(rtl)} ISS={len(iss)}"


def i2c_cases(contract):
    cmds = shapes(contract)
    served, after = contract.ticks("peer.hold"), contract.ticks("timeout.after")
    cases = []
    for cmd in cmds:
        for nacks in (0, 0b1111):
            txs = [Transaction(cmd, nacks=nacks, received=0x5A)]
            cases.append((f"edge {cmd:#010x} nacks {nacks:#x}", txs, [200], oracle.peer_choices(contract, txs)))
    txs = [Transaction(cmds[0], nacks=0b0101, received=0xC3)]
    for label, clock, hold in (("served hold", 5, served), ("first timed-out hold", 3, after), ("stuck clock", 10, None)):
        ch = oracle.peer_choices(contract, txs)
        ch[clock]["hold"] = hold
        cases.append((f"{label} on clock {clock}", txs, [201], ch))
    rng = random.Random(1)
    for k in range(2):
        txs = [Transaction(rng.choice(cmds), rng.randrange(16), rng.randrange(256)) for _ in range(2)]
        cases.append((f"random pair {k}", txs, [200, 201 + rng.randrange(4000)],
                      oracle.random_choices(contract, txs, rng, long_holds=0)))
    return cases


async def run_i2c(dut, image, contract, name, txs, queued_at, choices):
    ctx = contract.context
    iss = oracle.observe(image, contract, txs, queued_at, choices)
    end = iss["end_tick"]
    peer = oracle.Peer(contract, txs, choices)
    host = HostScript([(t, ctx, tx.command) for t, tx in zip(queued_at, txs)], drain=(ctx,), poll=1)
    monitor = MailboxMonitor(ctx)
    _, commits, _, final = await run_rtl(dut, image, peer, end, host, events=monitor)
    assert commits, f"{name}: no RTL commits"
    rtl = dict(iss, line_transitions=before(peer.trace, end), replies=monitor.replies, irq=monitor.irq,
               fault=bool(final[(0, 14)] >> 31))
    for channel in ("line_transitions", "replies", "irq", "fault"):
        a, b = rtl[channel], (before(iss[channel], end) if channel == "line_transitions" else iss[channel])
        assert a == b, first_difference(name, channel, a, b) if isinstance(a, list) and isinstance(b, list) \
            else f"{name}: {channel} RTL={a!r} ISS={b!r}"
    verdict = oracle.judge(contract, txs, rtl)
    assert verdict == [], f"{name}: oracle refutes the RTL run: {verdict[:2]}"
    return {"case": name, "cycles": end, "rtl_commits": len(commits), "transitions": len(rtl["line_transitions"]),
            "replies": rtl["replies"], "irq": rtl["irq"], "verdict": "pass"}


def directed_spi_cases(contract):
    read = contract.command.get("read", 0x03)
    kinds = [so.Frame(read, 0x10, 3), so.Frame(0x02, 0x20, 2), so.Frame(0x9F, 0, 1), so.Frame(read, 0xFF, 2),
             so.Frame(read, 0x30, 2, cut_bits=5)]
    rng = random.Random(1)
    cases = [("frame kinds at the edge", kinds, so.edge_choices(contract, kinds))]
    for k in range(2):
        cases.append((f"frame kinds, hostile times {k}", kinds, so.edge_choices(contract, kinds, rng)))
    wrap = [so.Frame(read, 0xF8 + i, 1) for i in range(8)]
    cases.append(("addresses 0xF8 to 0xFF", wrap, so.edge_choices(contract, wrap, rng)))
    return cases


async def run_spi(dut, image, contract, tape, name, frames, choices):
    iss = so.observe(image, contract, frames, choices, tape)
    end = iss["end"]
    rows, _, _ = so.waveform(contract, frames, choices)
    bank = contract.options.get("bank", "A")
    master = so.Controller(contract, rows, bank)
    if bank == "B":
        board, board_b = (lambda t, out, oe: 0xFF), master.board_b
        _, commits, _, final = await run_rtl(dut, image, board, end, board_b=board_b)
    else:
        _, commits, _, final = await run_rtl(dut, image, master.board_a, end)
    assert commits, f"{name}: no RTL commits"
    miso = [list(r) for r in master.miso if r[0] < end]
    want = [list(r) for r in iss["miso"] if r[0] < end]
    assert miso == want, first_difference(name, "miso", miso, want)
    rtl = dict(iss, miso=[tuple(r) for r in miso], fault=bool(final[(0, 14)] >> 31))
    assert rtl["fault"] == iss["fault"], f"{name}: fault RTL={rtl['fault']} ISS={iss['fault']}"
    verdict = so.judge(contract, tape, rtl)
    assert verdict == [], f"{name}: oracle refutes the RTL run: {verdict[:2]}"
    return {"case": name, "cycles": end, "rtl_commits": len(commits), "miso_changes": len(miso), "verdict": "pass"}


@cocotb.test()
async def test_generated_contract_images(dut):
    names = [n.strip() for n in os.environ.get("CONTRACT_RTL", DEFAULT).split(",") if n.strip()]
    full = os.environ.get("CONTRACT_RTL_SUITE") == "full"
    k, n_shards = (int(x) for x in os.environ.get("CONTRACT_RTL_SHARD", "0/1").split("/"))
    shard = lambda cases: list(cases)[k::n_shards]
    clock = None
    record = []
    for n in names:
        contract = load(REPO / "contracts" / f"{n}.yaml")
        is_spi = contract.name == "spi-memory-read"
        result = (spi if is_spi else i2c).compile_contract(contract)
        assert result.verdict == "PASS", f"{n}: {result.verdict}: {result.reason}"
        image = result.image
        if clock is None:
            clock = contract.clock_hz
            cocotb.start_soon(Clock(dut.clk, round(1e9 / clock), unit="ns").start())
        cases = []
        if is_spi:
            if full:
                tape, todo = spi_cases(contract)
                todo = [(f"{suite} {i}", frames, ch) for i, (suite, frames, ch) in enumerate(todo)]
            else:
                rng = random.Random(7)
                tape = [rng.randrange(256) for _ in range(256)]
                todo = directed_spi_cases(contract)
            image = copy.copy(image)
            image.tape = list(tape)
            for case in shard(todo):
                cases.append(await run_spi(dut, image, contract, tape, f"{n}: {case[0]}", *case[1:]))
        else:
            if full:
                todo = [(f"{suite} {i}", txs, q, ch) for i, (suite, txs, q, ch) in enumerate(suite_cases(contract))]
                todo += [(f"bounds {cmd:#010x} {i}", txs, [origin], ch)
                         for i, (cmd, txs, origin, ch) in enumerate(bound_cases(contract))]
            else:
                todo = i2c_cases(contract)
            for case in shard(todo):
                cases.append(await run_i2c(dut, image, contract, f"{n}: {case[0]}", *case[1:]))
        for c in cases:
            dut._log.info("[%s] RTL matched ISS over %d cycles, %d commits, oracle %s",
                          c["case"], c["cycles"], c["rtl_commits"], c["verdict"])
        record.append({"contract": n, "words": len([w for w in image.words if w]), "suite": "full" if full else
                       "directed", "shard": f"{k}/{n_shards}", "runs": len(cases),
                       "cycles": sum(c["cycles"] for c in cases), "cases": cases})
    if out := os.environ.get("CONTRACT_RTL_OUT"):
        Path(out).write_text(json.dumps({"scope": "esc_core with the co-simulation SRAM configuration and direct "
                                         "host mailboxes; ISS and RTL driven by the same closed-loop boards",
                                         "contracts": record}, indent=1) + "\n", encoding="utf-8", newline="\n")
