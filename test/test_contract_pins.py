"""Generated contract images through the chip's pins: loaded over SPI, commanded through
the SPI mailbox, against the contract oracle's own peers on the I/O pins.

I²C: the generated controller for contracts/i2c-measured-50mhz.yaml. The oracle's
closed-loop peer runs on the chip's I²C pins; from the first START, the controller, peer
and resolved-bus transitions and the wire events must equal the ISS run's, and the replies
read over SPI, the IRQ pin tick and the IRQ word must too. SPI: the generated mode-0 and
mode-3 targets on bank B; the oracle's controller drives SCK, MOSI and CS and the oracle
judges MISO as the pins present it. Its polling phase follows the start tick, which the SPI
host link sets only to within a frame, so this run is judged rather than compared tick for
tick (test/cosim/test_contract_rtl.py compares it with the ISS at the core).

From test/, with the release netlist (as for test_i2c_witness_pins.py):
    CLK_NS=20 make GATES=yes GL_NETLIST=... PDK_ROOT=... COCOTB_TEST_MODULES=test_contract_pins
CONTRACT_PINS_OUT=file saves the record; CONTRACT_PINS_NETLIST=file adds its SHA-256.
"""

import hashlib
import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles

import test as chip
from esccontract import load, i2c, spi
from esccontract import oracle
from esccontract import spi_oracle as so
from esccontract.oracle import Transaction
from esccontract.validate import shapes

CONTRACTS = chip.FW.parent / "contracts"


class Armed:
    """A board that idles until a case arms it; it sees ticks counted from the arm."""

    def __init__(self, dut, idle):
        self.dut, self.idle = dut, idle
        self.fn, self.t0, self.tick, self.first_irq = None, 0, None, None

    def arm(self, fn, offset=False):
        self.fn, self.first_irq = fn, None
        self.t0 = (self.tick or 0) + 1 if offset else 0

    def __call__(self, tick, *pins):
        self.tick = tick
        if self.fn is None:
            return self.idle
        if self.first_irq is None and int(self.dut.uo_out.value) & 2:
            self.first_irq = tick
        return self.fn(tick - self.t0, *pins)


def aligned(rows, start, idle_row=True):
    out = [[r[0] - start, *r[1:]] for r in rows if r[0] >= start]
    if idle_row:
        idle = next(r[1:] for r in reversed(rows) if r[0] < start)
        out = [[-1, *idle], *out]
    return out


def i2c_cases(contract):
    cmds = shapes(contract)
    served, after = contract.ticks("peer.hold"), contract.ticks("timeout.after")
    cases = []
    for cmd, nacks in ((cmds[0], 0), (cmds[1], 0b1111), (cmds[3], 0)):
        txs = [Transaction(cmd, nacks=nacks, received=0x5A)]
        cases.append((f"edge {cmd:#010x} nacks {nacks:#x}", txs, oracle.peer_choices(contract, txs)))
    txs = [Transaction(cmds[0], nacks=0b0101, received=0xC3)]
    for label, clock, hold in (("served hold", 5, served), ("first timed-out hold", 3, after),
                               ("stuck clock", 10, None)):
        ch = oracle.peer_choices(contract, txs)
        ch[clock]["hold"] = hold
        cases.append((f"{label} on clock {clock}", txs, ch))
    return cases


async def i2c_case(dut, host, board, contract, image, name, txs, choices):
    scl, sda = 1 << contract.pins["SCL"], 1 << contract.pins["SDA"]
    # Every command is queued over SPI as soon as the last push ends, and each later one must
    # arrive before the first STOP, so the controller takes it at its idle POP whatever the
    # exact arrival tick; the ISS run queues them on consecutive ticks to match.
    iss = oracle.observe(image, contract, txs, [200 + i for i in range(len(txs))], choices)
    assert oracle.judge(contract, txs, iss) == [], f"{name}: the ISS run fails its own oracle"
    iss_events = oracle.wire_events(iss["line_transitions"], scl, sda)
    iss_start = next(e[0] for e in iss_events if e[1] == "start")
    peer = oracle.Peer(contract, txs, choices)
    await host.start()
    board.arm(peer)
    pushed = []
    for tx in txs:
        status = await host.mbx_push(contract.context, tx.command)
        assert not status["host_err"], status
        pushed.append(board.tick)
    for _ in range(64):
        starts = [e[0] for e in oracle.wire_events(peer.trace, scl, sda) if e[1] == "start"]
        if starts:
            break
        await ClockCycles(dut.clk, 64)
    assert starts, f"{name}: the SPI command did not start an I2C transfer"
    span = iss["end_tick"] - iss_start
    await ClockCycles(dut.clk, max(4, span - (board.tick - starts[0]) + 4))
    status = await host.status()
    assert not status["fault"] and not status["host_err"], status
    assert status["irq_pending"] == int(iss["irq"] is not None), status
    irq_word = await host.read_dbg(contract.context, 13)
    assert irq_word == ((0x100 | iss["irq"][1]) if iss["irq"] else 0), hex(irq_word)
    replies = [await host.mbx_pop(contract.context) for _ in iss["replies"]]
    assert replies == [w for _, w in iss["replies"]], f"{name}: SPI replies {replies} vs ISS {iss['replies']}"
    assert await host.mbx_pop(contract.context) is None, f"{name}: an extra reply"
    assert await host.tripwires() == 0, f"{name}: proof tripwire set"
    got = aligned(peer.trace, starts[0])
    want = aligned(iss["line_transitions"], iss_start)
    want = [r for r in want if r[0] < span]
    got = [r for r in got if r[0] < span]
    for i, (a, b) in enumerate(zip(got, want)):
        assert a == b, f"{name}: line_transitions[{i}] pins={a!r} ISS={b!r}, relative to START"
    assert len(got) == len(want), f"{name}: {len(got)} transitions at the pins, {len(want)} in the ISS"
    events = [[e[0] - starts[0], *e[1:]] for e in oracle.wire_events(peer.trace, scl, sda) if e[0] >= starts[0]]
    assert [e for e in events if e[0] < span] == [[e[0] - iss_start, *e[1:]] for e in iss_events
                                                  if iss_start <= e[0] < iss_start + span], f"{name}: wire events"
    if len(txs) > 1:
        first_stop = next(e[0] for e in oracle.wire_events(peer.trace, scl, sda) if e[1] == "STOP")
        assert max(pushed[1:]) < first_stop, f"{name}: a later command arrived after the first STOP"
    irq_rel = None if board.first_irq is None else board.first_irq - starts[0]
    want_irq = None if iss["irq"] is None else iss["irq"][0] - iss_start
    assert irq_rel == want_irq, f"{name}: IRQ pin {irq_rel} ticks after START, ISS {want_irq}"
    board.fn = None
    await host.stop()
    return {"case": name, "transitions": len(got), "spi_replies": replies, "irq_word": irq_word,
            "irq_pin_after_start": irq_rel, "iss_irq_after_start": want_irq, "matched_iss": True}


async def spi_case(dut, host, board_b, contract, image, tape, name, frames, choices):
    iss = so.observe(image, contract, frames, choices, tape)
    assert so.judge(contract, tape, iss) == [], f"{name}: the ISS run fails its own oracle"
    rows, frames_out, end = so.waveform(contract, frames, choices)
    master = so.Controller(contract, rows, "B")
    await host.start()
    board_b.arm(master.board_b, offset=True)
    await ClockCycles(dut.clk, end + contract.ticks("controller.t_release") + 400)
    status = await host.status()
    assert not status["fault"] and not status["host_err"], status
    assert await host.tripwires() == 0, f"{name}: proof tripwire set"
    board_b.fn = None
    await host.stop()
    obs = {"miso": [tuple(m) for m in master.miso], "frames": frames_out, "fault": bool(status["fault"])}
    verdict = so.judge(contract, tape, obs)
    assert verdict == [], f"{name}: the oracle refutes the chip's MISO: {verdict[:2]}"
    return {"case": name, "miso_changes": len(master.miso), "frames": len(frames), "verdict": "pass"}


@cocotb.test()
async def test_generated_images_through_chip_pins(dut):
    measured = load(CONTRACTS / "i2c-measured-50mhz.yaml")
    assert abs(chip.CLK_NS - 1e9 / measured.clock_hz) < 1e-9, "run with CLK_NS=20 (the contracts' 50 MHz)"
    result = i2c.compile_contract(measured)
    assert result.verdict == "PASS", result.reason
    board = Armed(dut, 0xFF)
    spi_contracts = [load(CONTRACTS / f"spi-read-mode{m}-50mhz.yaml") for m in (0, 3)]
    p = spi_contracts[0].pins
    board_b = Armed(dut, (1 << p["CS"]))
    host = await chip.bring_up(dut, board, board_b)
    record = {"clock_ns": chip.CLK_NS, "scope": "whole chip: SPI host link, open-drain I2C peer on uio, "
              "SPI controller on bank B", "i2c": [], "spi": []}
    words = await host.load(result.image)
    record["i2c_verified_words"] = words
    dut._log.info("I2C: wrote and verified %d words through SPI", words)
    for case in i2c_cases(measured):
        r = await i2c_case(dut, host, board, measured, result.image, *case)
        record["i2c"].append(r)
        dut._log.info("[%s] matched the ISS from START, replies %s, IRQ word 0x%03x", r["case"], r["spi_replies"],
                      r["irq_word"])
    rng = random.Random(7)
    tape = [rng.randrange(256) for _ in range(256)]
    for contract in spi_contracts:
        built = spi.compile_contract(contract)
        assert built.verdict == "PASS", built.reason
        image = built.image
        image.tape = list(tape)
        mode = contract.options.get("mode", 0)
        board_b.idle = (1 << p["CS"]) | ((1 << p["SCK"]) if mode == 3 else 0)
        words = await host.load(image)
        await host.write_tape(0, tape)
        assert await host.read_tape(0, 256) == tape, "tape readback"
        read = contract.command.get("read", 0x03)
        kinds = [so.Frame(read, 0x10, 3), so.Frame(0x02, 0x20, 2), so.Frame(0x9F, 0, 1), so.Frame(read, 0xFF, 2),
                 so.Frame(read, 0x30, 2, cut_bits=5)]
        for label, ch in (("edge", so.edge_choices(contract, kinds)),
                          ("hostile", so.edge_choices(contract, kinds, random.Random(mode)))):
            r = await spi_case(dut, host, board_b, contract, image, tape, f"spi mode {mode}: frame kinds, {label}",
                               kinds, ch)
            r["verified_words"] = words
            record["spi"].append(r)
            dut._log.info("[%s] oracle passes the chip's MISO (%d changes)", r["case"], r["miso_changes"])
    if out := os.environ.get("CONTRACT_PINS_OUT"):
        netlist = os.environ.get("CONTRACT_PINS_NETLIST")
        record["netlist_sha256"] = hashlib.sha256(Path(netlist).read_bytes()).hexdigest() if netlist else None
        Path(out).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")
