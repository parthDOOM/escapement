"""Replay measured I2C witnesses through the chip's SPI and I2C pins."""

import json
import os
import sys
from itertools import zip_longest
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles

import test as chip

sys.path.insert(0, str(chip.FW.parent / "fpga" / "tangprimer25k"))
from i2c_transaction_data import wire_observer  # noqa: E402
from i2c_witness_bundle import digital_fixture, image_for_case  # noqa: E402
from replay_measured_i2c import sha256  # noqa: E402

PIN_CASES = ("last-match", "first-timeout", "stuck-clock", "back-to-back", "timeout-keeps-sda-low")


class PinFixture:
    def __init__(self, dut):
        self.dut = dut
        self.peer = None
        self.tick = None
        self.first_irq = None

    def arm(self, peer):
        self.peer = peer
        self.first_irq = None

    def __call__(self, tick, out, oe):
        self.tick = tick
        if self.peer is None:
            return 0xFF
        if self.first_irq is None and int(self.dut.uo_out.value) & 2:
            self.first_irq = tick
        return self.peer(tick, out, oe)


def aligned_rows(observation, channel):
    """Align the digital pin projection to the first observable START."""
    start = observation["starts"][0]
    rows = observation[channel]
    aligned = [[row[0] - start, *row[1:]] for row in rows if row[0] >= start]
    if channel == "line_transitions":
        idle = next(row[1:] for row in reversed(rows) if row[0] < start)
        return [[-1, *idle], *aligned]
    return aligned


async def replay_case(dut, host, fixture, scl, sda, case):
    peer, observed = wire_observer(scl, sda, case["transactions"], case["holds"])
    expected = case["result"]["observation"]
    await host.start()
    fixture.arm(peer)
    push_completed = []
    for command, _, _ in case["transactions"]:
        status = await host.mbx_push(0, command)
        assert not status["host_err"], status
        push_completed.append(fixture.tick)
    if not observed["starts"]:
        # The SPI frame can finish before the first command's scheduled START.
        await ClockCycles(dut.clk, 256)
    assert observed["starts"], f"{case['name']}: SPI command did not start an I2C transfer"
    elapsed = fixture.tick - observed["starts"][0]
    span = expected["end_tick_exclusive"] - expected["starts"][0]
    await ClockCycles(dut.clk, max(4, span - elapsed + 4))

    status = await host.status()
    assert not status["fault"] and not status["host_err"], status
    expected_irq = expected["irq"]
    assert status["irq_pending"] == int(expected_irq is not None), status
    irq_word = await host.read_dbg(0, 13)
    assert irq_word == (0x100 | expected_irq[1] if expected_irq else 0), hex(irq_word)
    expected_replies = [word for _, word in expected["replies"]]
    replies = [await host.mbx_pop(0) for _ in expected_replies]
    assert replies == expected_replies, f"{case['name']}: SPI replies {replies} vs {expected_replies}"
    assert await host.mbx_pop(0) is None, f"{case['name']}: unexpected extra SPI reply"
    assert await host.tripwires() == 0, f"{case['name']}: proof tripwire set"
    if len(push_completed) == 2:
        assert push_completed[1] < observed["stops"][0], "second command was not queued before the first STOP"

    for channel in ("line_transitions", "wire_events"):
        expected_rows = aligned_rows(expected, channel)
        actual_rows = aligned_rows(observed, channel)
        for index, (got, wanted) in enumerate(zip_longest(actual_rows, expected_rows)):
            assert got == wanted, f"{case['name']}: {channel}[{index}] pins={got!r} ISS={wanted!r}, relative to START"
    relative_irq = None if fixture.first_irq is None else fixture.first_irq - observed["starts"][0]
    expected_relative_irq = None if not expected_irq else expected_irq[0] - expected["starts"][0]
    assert relative_irq == expected_relative_irq, f"{case['name']}: IRQ pin {relative_irq} vs {expected_relative_irq}"
    fixture.peer = None
    await host.stop()
    return {"name": case["name"], "spi_replies": replies, "spi_irq_word": irq_word,
            "irq_ticks_after_start": relative_irq, "spi_push_completed_at_pin_tick": push_completed,
            "matched_iss_pin_projection": True, "observation": observed}


@cocotb.test()
async def test_i2c_witnesses_through_chip_pins(dut):
    raw = Path(os.environ["I2C_WITNESS_BUNDLE"]).read_bytes()
    bundle = json.loads(raw)
    image, scl, sda, cases = digital_fixture(bundle)
    assert chip.CLK_NS == bundle["core_tick_ns"], "chip clock differs from witness clock"
    tests = {case["name"]: case for case in cases}
    fixture = PinFixture(dut)
    host = await chip.bring_up(dut, fixture)
    words = await host.load(image)
    dut._log.info("Wrote and verified %d instruction words through SPI", words)
    results = []
    for name in PIN_CASES:
        case = tests[name]
        if patch := case.get("control"):
            pc = patch["pc"]
            word = image_for_case(image, case).words[pc]
            await host.write_imem(pc, [word])
            assert await host.read_imem(pc, 1) == [word], "control instruction failed SPI readback"
        result = await replay_case(dut, host, fixture, scl, sda, case)
        results.append(result)
        dut._log.info("[%s] matched ISS pin projection, replies %s, IRQ word 0x%03x",
                      name, result["spi_replies"], result["spi_irq_word"])
    if out := os.environ.get("I2C_WITNESS_PIN_OUT"):
        netlist = os.environ.get("I2C_WITNESS_PIN_NETLIST")
        evidence = {"witness_sha256": sha256(raw), "image_sha256": bundle["image_sha256"],
                    "netlist_sha256": sha256(Path(netlist).read_bytes()) if netlist else None,
                    "clock_ns": chip.CLK_NS, "scope": "whole chip with SPI host and open-drain peer",
                    "verified_instruction_words": words, "cases": results}
        Path(out).write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8", newline="\n")
