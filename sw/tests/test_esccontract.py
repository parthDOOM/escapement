"""Timed contracts: loading, compiling, the oracle and the structure check (CI smoke).

The full validation (`python -m esccontract compile CONTRACT --out DIR --compare`) runs
hundreds of oracle runs per contract; these tests keep the parts that catch regressions.
"""

import copy
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from escasm import assemble
from esccontract import CONTRACTS, RULES, ContractError, edited, from_dict, load, reference_image
from esccontract import structure
from esccontract.i2c import compile_contract
from esccontract.oracle import Transaction, judge, observe, peer_choices
from esccontract.validate import validate

MEASURED = CONTRACTS / "i2c-measured-50mhz.yaml"
FAST = CONTRACTS / "i2c-fast-25mhz.yaml"
FMPLUS = CONTRACTS / "i2c-fmplus-50mhz.yaml"
CMD = 0x42405A03


@pytest.fixture(scope="module")
def measured():
    contract = load(MEASURED)
    result = compile_contract(contract)
    assert result.verdict == "PASS", result.reason
    return contract, result


def outcome(image, contract, hold_at=None, hold=None, received=0xA5, **peer):
    txs = [Transaction(CMD, 0, received)]
    choices = peer_choices(contract, txs, **peer)
    if hold_at is not None:
        choices[hold_at]["hold"] = hold
    obs = observe(image, contract, txs, [200], choices)
    return [v["rule"] for v in judge(contract, txs, obs)], obs


def test_times_round_to_the_safe_side():
    c = load(MEASURED)
    assert c.ticks("controller.t_low") == 88          # 1760 ns at 50 MHz
    assert c.ticks("peer.hold") == 4997               # 99.94 us, a maximum: rounded down
    assert c.ticks("timeout.after") == 5001
    e = edited(c, **{"controller.t_low": "1761 ns"})
    assert e.ticks("controller.t_low") == 89          # a minimum rounds up
    assert e.rules["controller.t_low"].source.startswith("edited: ")


def test_malformed_contracts_are_refused():
    good = {"contract": "x", "title": "x", "clock_hz": 50_000_000, "pins": {"SCL": 2, "SDA": 3},
            "command": {}, "controller": {}, "peer": {}, "timeout": {"irq": 0xEE}}
    from_dict(good)
    for bad_rule in ({"min": "10"}, {"min": "10 ns", "max": "20 ns", "source": "s"}, {"min": "10 ns"},
                     {"min": "10 ns", "source": "s", "extra": 1}):
        with pytest.raises(ContractError):
            from_dict({**good, "controller": {"t_low": bad_rule}})
    with pytest.raises(ContractError):
        from_dict({**good, "timeout": {}})


def test_generated_controller_meets_the_measured_contract(measured):
    contract, result = measured
    assert result.resources["words"] <= 256 and result.certificate.startswith("ctx 0: CHECKED")
    summary = structure.check(result.image, 0, 2, 3)
    assert summary["timeout_ticks"] == 5000 and len(summary["waits"]) == 3
    for peer in ({}, {"valid": 0, "release": 0}):
        assert outcome(result.image, contract, **peer)[0] == []
    served = contract.ticks("peer.hold")
    rules, obs = outcome(result.image, contract, hold_at=1, hold=served)
    assert rules == [] and obs["irq"] is None
    rules, obs = outcome(result.image, contract, hold_at=1, hold=contract.ticks("timeout.after"))
    assert rules == [] and obs["irq"][1] == 0xEE and obs["replies"] == []
    rules, obs = outcome(result.image, contract, hold_at=30, hold=None)
    assert rules == [] and obs["irq"][1] == 0xEE


def test_reference_firmware_is_judged_by_the_same_oracle():
    contract = load(MEASURED)
    image = reference_image(contract)
    assert outcome(image, contract)[0] == []
    # The hand-written controller branches on the target's ACK: one bounding run does not
    # cover it, and the structure check says why (its bounds come from I2C-REFERENCE.md).
    with pytest.raises(structure.StructureError, match="flag that may come from the bus"):
        structure.check(image, 0, 2, 3)
    # A recovery that keeps SDA driven breaks the timeout rule.
    pc = image.symbols["i2c_ctrl.timeout"] + 4
    words = list(image.words)
    words[pc] = assemble("EMIT 4, 4, 4\n").words[0]
    rules, _ = outcome(replace(image, words=words), contract, hold_at=1, hold=None)
    assert rules == ["timeout.release_within"]


def test_fast_mode_contract_compiles():
    contract = load(FAST)
    result = compile_contract(contract)
    assert result.verdict == "PASS" and result.params["TO"] == 2500
    assert outcome(result.image, contract)[0] == []


def test_rejected_and_accepted_rate_edits():
    contract = load(FMPLUS)
    result = compile_contract(contract)
    assert result.verdict == "BOUND" and "65 ticks" in result.reason and "allows 50 ticks" in result.reason
    accepted = compile_contract(edited(contract, **{"controller.t_period_max": "1300 ns"}))
    assert accepted.verdict == "PASS"


def test_timeout_bounds_must_be_a_slot_apart():
    contract = edited(load(MEASURED), **{"timeout.after": "99.98 us"})     # 4999 ticks
    result = compile_contract(contract)
    assert result.verdict == "BOUND" and "4-tick slots" in result.reason


def test_ignoring_the_peer_is_refuted_by_a_hostile_target():
    contract = edited(load(FMPLUS), **{"controller.t_period_max": "3 us", "peer.data_valid": "900 ns",
                                       "peer.release": "900 ns"})
    unsafe = compile_contract(contract, respect_peer=False)
    assert unsafe.verdict == "PASS"                     # escert alone cannot see the peer
    assert outcome(unsafe.image, contract, valid=0, release=0)[0] == []
    assert "transcript" in outcome(unsafe.image, contract)[0]
    safe = compile_contract(contract)
    assert safe.params["L"] > unsafe.params["L"] and outcome(safe.image, contract)[0] == []


def test_a_rule_no_check_reads_is_refused():
    """A misspelt rule would be carried, shown as checked, and never read: with t_period_max
    misspelt this contract went from BOUND to PASS."""
    data = yaml.safe_load(Path(FMPLUS).read_text(encoding="utf-8"))
    from_dict(copy.deepcopy(data))
    for edit in (lambda d: d["controller"].update(t_perod_max=d["controller"].pop("t_period_max")),
                 lambda d: d.update(contoller=d.pop("controller"), controller={}),
                 lambda d: d["peer"].update(t_low=d["controller"]["t_low"]),
                 lambda d: d.update(pins={"A": 0, "B": 1})):
        bad = copy.deepcopy(data)
        edit(bad)
        with pytest.raises(ContractError):
            from_dict(bad)


def test_every_rule_name_is_one_a_checker_reads():
    code = "".join((Path(structure.__file__).parent / f).read_text(encoding="utf-8")
                   for f in ("oracle.py", "i2c.py", "spi_oracle.py", "spi.py"))
    for sections in RULES.values():
        for section, names in sections.items():
            assert [n for n in names if f'"{section}.{n}"' not in code] == []


def test_structure_follows_the_flag_through_every_instruction_that_sets_it(measured):
    """TSTI on the command, then an instruction that sets Z from the ACK the bus gave, then a
    branch: the path depends on the target. The same with a MOVI (a constant) does not."""
    contract, result = measured
    ack = "    SHL   r2, 1\n    OR    r2, r1\n"
    i = result.source.index(ack) + len(ack)
    for ins, ok in (("ADDI  r1, 0", False), ("MOV   r0, r1", False), ("SHR   r1, 1", False),
                    ("GETP  r0", False), ("TSTI  r1, 1", False), ("MOVI  r0, 1", True)):
        extra = f"    TSTI  r3, 1\n    {ins}\n    JZ    here\nhere:\n"
        image = assemble(result.source[:i] + extra + result.source[i:], name="z.asm")
        if ok:
            structure.check(image, 0, 2, 3)
        else:
            with pytest.raises(structure.StructureError, match="flag that may come from the bus"):
                structure.check(image, 0, 2, 3)


def test_structure_rejects_a_jump_into_a_wait(measured):
    contract, result = measured
    image = result.image
    words = list(image.words)
    wait = structure.check(image, 0, 2, 3)["waits"][0]
    loop = next(v for k, v in image.symbols.items() if k.split(".")[-1] == "loop")
    loop_jump = next(pc for pc in range(image.used_words) if words[pc] == assemble(f"JMP {loop}\n").words[0])
    words[loop_jump] = assemble(f"JMP {wait}\n").words[0]
    with pytest.raises(structure.StructureError):
        structure.check(replace(image, words=words), 0, 2, 3)


def test_validation_refutes_with_a_replayable_witness():
    contract = edited(load(FMPLUS), **{"controller.t_period_max": "3 us", "peer.data_valid": "900 ns",
                                       "peer.release": "900 ns"})
    unsafe = compile_contract(contract, respect_peer=False)
    report = validate(unsafe.image, contract, trials=0)
    assert report["verdict"] == "REFUTED" and report["witness"]["suite"] == "shapes"
    from esccontract.validate import replay
    assert replay(unsafe.image, contract, report["witness"])[0]["rule"] == "transcript"


# --------------------------------------------------------------------------- SPI target

from esccontract import spi
from esccontract import spi_oracle as so

SPI0 = CONTRACTS / "spi-read-mode0-50mhz.yaml"
SPI3 = CONTRACTS / "spi-read-mode3-50mhz.yaml"
TAPE = [(i * 37 + 11) & 0xFF for i in range(256)]
FRAMES = [so.Frame(0x03, 0xFE, 3), so.Frame(0x02, 0x20, 1), so.Frame(0x03, 0x40, 2, cut_bits=3)]


def spi_rules(image, contract, choices=None, pins=None, ctx=None, bank=None):
    choices = choices or so.edge_choices(contract, FRAMES)
    target = so._with_pins(contract, pins) if pins else contract
    obs = so.observe(image, contract, FRAMES, choices, TAPE, ctx=ctx, bank=bank, pins=pins)
    return [v["rule"] for v in so.judge(target, TAPE, obs)]


@pytest.mark.parametrize("path", [SPI0, SPI3])
def test_spi_target_compiles_and_serves_reads(path):
    import random
    contract = load(path)
    result = spi.compile_contract(contract)
    assert result.verdict == "PASS" and result.certificate.startswith("ctx 1: CHECKED")
    assert spi_rules(result.image, contract) == []
    assert spi_rules(result.image, contract, so.edge_choices(contract, FRAMES, random.Random(4))) == []


def test_spi_mode_builds_differ_where_the_modes_do():
    c0, c3 = load(SPI0), load(SPI3)
    img0, img3 = spi.compile_contract(c0).image, spi.compile_contract(c3).image
    assert "data" in spi_rules(img0, c3)           # mode 0 build under a mode-3 controller
    assert spi_rules(img3, c0) == []               # the mode-3 build's opening wait suits mode 0


def test_spi_rate_bound_is_tight():
    c = load(SPI0)
    at_edge = edited(c, **{"peer.t_sck_high": "1.2 us", "peer.t_sck_low": "1.2 us"})
    assert spi.compile_contract(at_edge).verdict == "PASS"
    past = spi.compile_contract(edited(c, **{"peer.t_sck_high": "1.18 us", "peer.t_sck_low": "1.18 us"}))
    assert past.verdict == "BOUND" and "at least 120" in past.reason


def test_spi_oracle_rejects_late_or_misordered_bits():
    from escasm import assemble as asm
    c = load(SPI0)
    late = asm(spi.source(c, {"S": 13, "Q": 80, "POLL": 67}), name="late.asm")
    assert "data" in spi_rules(late, c)
    lsb = asm(spi.source(c, {"S": 13, "Q": 13, "POLL": 67}).replace("EMITX 4, MSB, 4", "EMITX 4, LSB, 4"), name="l.asm")
    assert "data" in spi_rules(lsb, c)
    slow = asm(spi.source(c, {"S": 13, "Q": 13, "POLL": 400}), name="slow.asm")
    assert "controller.t_release" in spi_rules(slow, c)


def test_hand_written_spi_target_meets_the_contract():
    c = load(SPI0)
    ref = c.reference
    assert spi_rules(reference_image(c), c, pins=ref["pins"], ctx=ref["context"], bank=ref["bank"]) == []
