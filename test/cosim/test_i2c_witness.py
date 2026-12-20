"""Replay a measured I2C witness bundle on RTL with a live digital peer."""

import json
import os
import sys
from itertools import zip_longest
from pathlib import Path

import cocotb
from cocotb.clock import Clock

from escmodels import HostScript
from test_cosim import REPO, run_rtl

sys.path.insert(0, str(REPO / "fpga" / "tangprimer25k"))
from i2c_transaction_data import wire_observer  # noqa: E402
from i2c_witness_bundle import digital_fixture, first_discrepancy, image_for_case  # noqa: E402
from replay_measured_i2c import sha256  # noqa: E402


class MailboxAndSampleMonitor:
    def __init__(self, dut, loop):
        self.ctx = dut.u_core.g_ctx[0].u_ctx
        self.loop = loop
        self.consumed = []
        self.replies = []
        self.sample_ticks = []
        self.irq = None

    def rtl_cycle(self, dut, tick, limit):
        # Commit debug reports the preceding edge. Mailboxes and IRQ report the
        # current cycle, and sample_ret requests retirement at this cycle's edge.
        if (int(dut.dbg_commit_valid.value) and int(dut.dbg_commit_ctx.value) == 0 and
                int(dut.dbg_commit_pc.value) == self.loop and int(dut.dbg_commit_outcome.value) == 0):
            self.consumed.append(tick)
        if not int(dut.mbx_tx_empty.value) & 1:
            self.replies.append([tick, int(dut.mbx_tx_data.value) & 0xFFFFFFFF])
        if self.irq is None and int(dut.irq_pending.value) & 1:
            self.irq = [tick, int(self.ctx.o_irq_code.value)]
        if tick < limit and int(self.ctx.sample_ret.value):
            self.sample_ticks.append(tick)


def assert_match(name, actual, expected):
    for channel, wanted in expected.items():
        got = actual[channel]
        if got == wanted:
            continue
        if isinstance(got, list) and isinstance(wanted, list):
            for index, (a, b) in enumerate(zip_longest(got, wanted)):
                if a != b:
                    raise AssertionError(f"{name}: {channel}[{index}] RTL={a!r} ISS={b!r}")
        raise AssertionError(f"{name}: {channel} RTL={got!r} ISS={wanted!r}")


async def replay_case(dut, image, scl, sda, case):
    image = image_for_case(image, case)
    stimulus, observation = wire_observer(scl, sda, case["transactions"], case["holds"])
    expected = case["result"]["observation"]
    cycles = expected["end_tick_exclusive"]
    inputs = 0

    def board(tick, out, oe):
        nonlocal inputs
        if tick < cycles:
            inputs = stimulus(tick, out, oe)
        return inputs

    host = HostScript([(tick, 0, command) for tick, (command, _, _) in zip(case["queued_at"], case["transactions"])],
                      drain=(0,), poll=1)
    monitor = MailboxAndSampleMonitor(dut, image.symbols["i2c_ctrl.loop"])
    _, commits, _, final = await run_rtl(dut, image, board, cycles, host, events=monitor)
    observation.update(consumed=monitor.consumed, replies=monitor.replies, irq=monitor.irq,
                       sample_retire_ticks=monitor.sample_ticks, fault=bool(final[(0, 14)] >> 31),
                       sample_shift=final[(0, 8)], end_tick_exclusive=cycles)
    assert commits, f"{case['name']}: no RTL commits"
    assert_match(case["name"], observation, expected)
    discrepancy = first_discrepancy(case, observation, scl, sda)
    assert discrepancy == case["result"]["first_discrepancy"], f"{case['name']}: contract verdict differs"
    assert (discrepancy or {}).get("property") == case.get("expected_rejection"), f"{case['name']}: bad verdict"
    return {"name": case["name"], "rtl_commits": len(commits), "matched_iss_observation": True,
            "first_discrepancy": discrepancy, "observation": observation}


@cocotb.test()
async def test_measured_i2c_witness_bundle(dut):
    raw = Path(os.environ["I2C_WITNESS_BUNDLE"]).read_bytes()
    bundle = json.loads(raw)
    image, scl, sda, cases = digital_fixture(bundle)
    cocotb.start_soon(Clock(dut.clk, bundle["core_tick_ns"], unit="ns").start())
    results = []
    for case in cases:
        result = await replay_case(dut, image, scl, sda, case)
        results.append(result)
        verdict = result["first_discrepancy"] or "pass"
        dut._log.info("[%s] matched ISS over %d cycles, %d RTL commits, verdict %s",
                      result["name"], result["observation"]["end_tick_exclusive"], result["rtl_commits"], verdict)
    if out := os.environ.get("I2C_WITNESS_RTL_OUT"):
        evidence = {"witness_sha256": sha256(raw), "image_sha256": bundle["image_sha256"],
                    "scope": "esc_core with the co-simulation SRAM configuration and direct host mailboxes",
                    "cases": results}
        Path(out).write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8", newline="\n")
