"""Every run of the oracle's suites through the chip's pins, for one contract.

The cases are the validator's own (esccontract.validate: suite_cases and bound_cases for I2C,
spi_cases for SPI), run as test_contract_pins.py runs its directed ones: the image loaded and
read back over the SPI host link, commands through the SPI mailbox, the oracle's peer or
controller on the I/O pins. I2C runs must equal the ISS from the first START (pins, wire
events, replies, IRQ word and pin tick); SPI runs are judged by the oracle. A pair of
back-to-back commands is queued at once, so the second waits in the mailbox (the ISS run
queues it on the next tick) and the test checks it arrived before the first STOP.

From test/, one contract per run, CLK_NS set to its clock (20 for 50 MHz, 40 for 25 MHz):
    CONTRACT_PINS_FULL=i2c-measured-50mhz CONTRACT_PINS_SHARD=k/n CLK_NS=20 \\
    make GATES=yes GL_NETLIST=... PDK_ROOT=... COCOTB_TEST_MODULES=test_contract_pins_full
CONTRACT_PINS_OUT=file saves the record; CONTRACT_PINS_NETLIST=file adds its SHA-256.
"""

import hashlib
import json
import os
from pathlib import Path

import cocotb

import test as chip
from esccontract import load, i2c, spi
from esccontract.validate import bound_cases, spi_cases, suite_cases
from test_contract_pins import CONTRACTS, Armed, i2c_case, spi_case


@cocotb.test()
async def test_full_suites_through_chip_pins(dut):
    name = os.environ["CONTRACT_PINS_FULL"]
    k, n = (int(x) for x in os.environ.get("CONTRACT_PINS_SHARD", "0/1").split("/"))
    contract = load(CONTRACTS / f"{name}.yaml")
    assert abs(chip.CLK_NS - 1e9 / contract.clock_hz) < 1e-9, f"run with CLK_NS={1e9 / contract.clock_hz:g}"
    is_spi = contract.name == "spi-memory-read"
    built = (spi if is_spi else i2c).compile_contract(contract)
    assert built.verdict == "PASS", built.reason
    image = built.image
    p = contract.pins
    board = Armed(dut, 0xFF)
    mode = contract.options.get("mode", 0)
    board_b = Armed(dut, (1 << p["CS"]) | ((1 << p["SCK"]) if mode == 3 else 0)) if is_spi else None
    host = await chip.bring_up(dut, board, board_b)
    record = {"contract": name, "clock_ns": chip.CLK_NS, "shard": f"{k}/{n}", "runs": 0, "suites": {},
              "scope": "whole chip: SPI host link and the oracle's boards on the I/O pins", "cases": []}
    if is_spi:
        tape, cases = spi_cases(contract)
        image.tape = list(tape)
        record["verified_words"] = await host.load(image)
        await host.write_tape(0, tape)
        assert await host.read_tape(0, 256) == tape, "tape readback"
        todo = [(f"{suite} {i}", suite, frames, ch) for i, (suite, frames, ch) in enumerate(cases)][k::n]
        for label, suite, frames, ch in todo:
            r = await spi_case(dut, host, board_b, contract, image, tape, label, frames, ch)
            record["cases"].append(r)
            record["suites"][suite] = record["suites"].get(suite, 0) + 1
            dut._log.info("[%s] oracle passes the chip's MISO", label)
    else:
        record["verified_words"] = await host.load(image)
        todo = [(f"{suite} {i}", suite, txs, ch) for i, (suite, txs, _, ch) in enumerate(suite_cases(contract))]
        todo += [(f"bounds {i}", "bounds", txs, ch) for i, (_, txs, _, ch) in enumerate(bound_cases(contract))]
        for label, suite, txs, ch in todo[k::n]:
            r = await i2c_case(dut, host, board, contract, image, label, txs, ch)
            record["cases"].append(r)
            record["suites"][suite] = record["suites"].get(suite, 0) + 1
            dut._log.info("[%s] matched the ISS from START", label)
    record["runs"] = len(record["cases"])
    dut._log.info("%s shard %d/%d: %d runs through the pins", name, k, n, record["runs"])
    if out := os.environ.get("CONTRACT_PINS_OUT"):
        netlist = os.environ.get("CONTRACT_PINS_NETLIST")
        record["netlist_sha256"] = hashlib.sha256(Path(netlist).read_bytes()).hexdigest() if netlist else None
        Path(out).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")
