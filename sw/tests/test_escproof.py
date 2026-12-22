"""Admission certificates: the kernel, its binding, the checked loader, and soundness
against the ISS (every concrete state lies inside its certified state)."""

import copy
import json
import random
from dataclasses import replace

import pytest

from escasm import assemble
from escert import certify as escert
from esccontract import CONTRACTS, load, reference_image
from esccontract.i2c import compile_contract
from esccontract.oracle import Peer, Transaction, random_choices
from esciss import Machine
from esciss.machine import SAMPLE
from eschost.protocol import READ_IMEM, WRITE_IMEM, Host
from escproof import admit, certify, load_checked
from escproof.kernel import Rejected, State, covers

CLOCK = 50_000_000


@pytest.fixture(scope="module")
def images():
    contract = load(CONTRACTS / "i2c-measured-50mhz.yaml")
    return contract, {"generated": compile_contract(contract).image, "handwritten": reference_image(contract)}


def reopened(cert):
    return json.loads(json.dumps(cert))


@pytest.mark.parametrize("which", ["generated", "handwritten"])
def test_both_i2c_controllers_are_admitted_after_a_round_trip(images, which):
    _, imgs = images
    image = imgs[which]
    cert = certify(image, CLOCK)
    summary = admit(image, reopened(cert), CLOCK)
    assert summary["states_checked"]["0"] == len(cert["contexts"]["0"]) > 100


def refused(image, cert, clock=CLOCK, match=None):
    with pytest.raises(Rejected, match=match):
        admit(image, cert, clock)


def test_changes_are_refused_before_load(images):
    _, imgs = images
    image = imgs["generated"]
    cert = reopened(certify(image, CLOCK))
    words = list(image.words)
    words[10] ^= 1                                           # one changed instruction bit
    refused(replace(image, words=words), cert, match="different image")
    refused(image, cert, clock=25_000_000, match="declared clock")
    refused(replace(image, entry_pcs=[1, 0, 0, 0]), cert, match="different image")
    refused(replace(image, ctx_page=[1, 0, 0, 0]), cert, match="different image")
    tape = list(image.tape)
    tape[7] = 0xDEADBEEF
    refused(replace(image, tape=tape, tape_used=[7]), cert, match="different image")
    refused(image, None, match="no certificate")
    refused(image, {**cert, "schema": "x"}, match="schema")
    other = reopened(certify(imgs["handwritten"], CLOCK))
    refused(image, other, match="different image")


def test_a_forged_or_malformed_certificate_is_refused(images):
    _, imgs = images
    image = imgs["generated"]
    cert = reopened(certify(image, CLOCK))
    states = cert["contexts"]["0"]
    # Claim a state that is tighter than the program can keep: not inductive.
    forged = copy.deepcopy(cert)
    pc = next(p for p, s in states.items() if s["lead"] and s["lead"][0] < s["lead"][1])
    lo = forged["contexts"]["0"][pc]["lead"][0]
    forged["contexts"]["0"][pc]["lead"] = [lo + 1, lo + 1]
    refused(image, forged)
    # Drop a state: a successor without a certified state.
    missing = copy.deepcopy(cert)
    del missing["contexts"]["0"][max(states, key=int)]
    refused(image, missing)
    for bad in ({"lr": [], "lead": [5, 1], "regs": [None] * 4, "events": []},
                {"lr": [], "lead": None, "regs": [None] * 3, "events": []},
                {"lr": "x"}, [1, 2]):
        broken = copy.deepcopy(cert)
        broken["contexts"]["0"][next(iter(states))] = bad
        refused(image, broken)
    refused(image, {**cert, "contexts": {}}, match="covers contexts")


def test_late_or_unproved_programs_stay_out():
    late = assemble(".entry 0, main\n.own 0, 0\nmain:\n    ADDT 2\n    EMIT 1, 1, 1\n    HALT\n")
    assert escert(late)[0].status != "CHECKED"
    with pytest.raises(Rejected, match="not provably ahead"):
        certify(late, CLOCK)
    ok = assemble(".entry 0, main\n.own 0, 0\nmain:\n    ADDT 40\n    EMIT 1, 1, 1\n    HALT\n")
    assert escert(ok)[0].status == "CHECKED"
    admit(ok, certify(ok, CLOCK), CLOCK)
    # Not owned: refused as escert refuses it.
    stray = assemble(".entry 0, main\n.own 0, 0\nmain:\n    ADDT 40\n    EMIT 2, 2, 2\n    HALT\n")
    with pytest.raises(Rejected, match="does not own"):
        certify(stray, CLOCK)


HEAD = ".entry 0, main\n.own 0, 0\nmain:\n    ADDT 60\n"


@pytest.mark.parametrize("body", [
    "    RXREADY\n    JZ   done\n    POP  r0\n    EMIT 1, 1, 1\ndone:\n    HALT\n",
    "    RXREADY\n    JNZ  got\n    HALT\ngot:\n    POP  r0\n    EMIT 1, 1, 1\n    HALT\n",
])
def test_a_pop_after_rxready_saw_a_word_does_not_wait(body):
    """RXREADY sets Z when the RX mailbox is empty; only the context's own POP takes a word out,
    so on the edge taken with Z = 0 the POP commits at once and the lead stays known."""
    image = assemble(HEAD + body)
    assert escert(image)[0].status == "CHECKED"
    cert = certify(image, CLOCK)
    admit(image, cert, CLOCK)
    states = cert["contexts"]["0"]
    assert any(s.get("rxne") for s in states.values()) and any(s.get("zrx") for s in states.values())


@pytest.mark.parametrize("body", [
    # the POP on the edge where the mailbox was empty
    "    RXREADY\n    JZ   go\n    HALT\ngo:\n    POP  r0\n    EMIT 1, 1, 1\n    HALT\n",
    # an instruction between RXREADY and the branch: the kernel follows Z only straight after
    "    RXREADY\n    NOP\n    JZ   done\n    POP  r0\n    EMIT 1, 1, 1\ndone:\n    HALT\n",
    # a jump to the next instruction: both edges reach the POP
    "    RXREADY\n    JZ   next\nnext:\n    POP  r0\n    EMIT 1, 1, 1\n    HALT\n",
    # one word seen, two taken
    "    RXREADY\n    JZ   done\n    POP  r0\n    POP  r1\n    EMIT 1, 1, 1\ndone:\n    HALT\n",
])
def test_a_pop_the_mailbox_check_does_not_cover_still_waits(body):
    with pytest.raises(Rejected, match="not provably ahead"):
        certify(assemble(HEAD + body), CLOCK)


def test_a_forged_mailbox_claim_is_refused():
    image = assemble(HEAD + "    RXREADY\n    JZ   done\n    POP  r0\n    EMIT 1, 1, 1\ndone:\n    HALT\n")
    cert = reopened(certify(image, CLOCK))
    states = cert["contexts"]["0"]
    for flag in ("rxne", "zrx"):
        pc = next(p for p, s in states.items() if not s.get(flag) and int(p) > 0)
        forged = copy.deepcopy(cert)
        forged["contexts"]["0"][pc][flag] = True
        refused(image, forged)
        bad = copy.deepcopy(cert)
        bad["contexts"]["0"][pc][flag] = 1
        refused(image, bad, match="true or false")


def test_mailbox_paths_lie_inside_their_certified_states():
    """onewire_dev checks its mailbox each millisecond the line is idle and pops after RXREADY:
    with every input high and a word pushed every 50 to 3,000 ticks, its first commit attempts
    run through those POPs, and each lies inside its certified state, the mailbox facts
    included."""
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "firmware" / "onewire_dev.asm"
    image = assemble(path.read_text(encoding="utf-8"), base_dir=path.parent, name=path.name)
    cert = certify(image, CLOCK)
    admit(image, cert, CLOCK)
    states = {int(pc): State.from_json(s) for pc, s in cert["contexts"]["0"].items()}
    rng = random.Random(3)
    machine = Machine(image, board=lambda t, out, oe: (0xFF & ~oe) | (out & oe), board_b=lambda t, ob: 0x1F)
    pushes, t = {}, rng.randrange(200)
    while t < 120_000:
        pushes[t] = rng.getrandbits(32)
        t += rng.randrange(50, 3000)
    first, checked, claimed = True, 0, 0
    for _ in range(120_000):
        if machine.now in pushes:
            machine.host_rx_push(0, pushes[machine.now])
        attempt = machine.now % 4 == 3 and machine.ctx[0].state == 1
        if attempt and first:
            pc = machine.ctx[0].pc
            small = concrete(machine, 0)
            assert covers(states[pc], small), (machine.now, pc, small.to_json(), states[pc].to_json())
            checked += 1
            claimed += states[pc].rxne
        before = len(machine.commits)
        machine.run(1, stop_when_idle=False)
        if attempt:
            first = len(machine.commits) > before and machine.commits[-1]["outcome"] != "W"
        if machine.ctx[0].tx:
            machine.host_tx_pop(0)
    assert checked > 1000 and claimed >= 3          # about 1,900 and 4


def concrete(machine, k):
    x = machine.ctx[k]
    c = machine.now
    signed = lambda v: ((v - c + (1 << 31)) % (1 << 32)) - (1 << 31)
    events = [(frozenset({"SAMPLE" if e.kind == SAMPLE else "DRIVE"}), signed(e.deadline), signed(e.deadline),
               ((e.deadline - x.tmr + (1 << 31)) % (1 << 32)) - (1 << 31)) for e in x.fifo if signed(e.deadline) >= 0]
    # The mailbox facts a certificate may claim: rxne, a word is waiting; zrx, Z = 0 only with
    # a word waiting.
    return State(frozenset({x.lr}), (signed(x.tmr),) * 2,
                 tuple((signed(r),) * 2 for r in x.r), events, bool(x.z or x.rx), bool(x.rx))


@pytest.mark.parametrize("which", ["generated", "handwritten"])
def test_every_iss_state_lies_inside_its_certified_state(images, which):
    contract, imgs = images
    image = imgs[which]
    cert = certify(image, CLOCK)
    states = {int(pc): State.from_json(s) for pc, s in cert["contexts"]["0"].items()}
    rng = random.Random(7)
    checked = 0
    for trial in range(3):
        txs = [Transaction(rng.choice([0x42405A03, 0x42405A02, 0x42405A01]), rng.randrange(16), rng.randrange(256))
               for _ in range(2)]
        choices = random_choices(contract, txs, rng, long_holds=0.02)
        if trial == 2:
            choices[5]["hold"] = None                       # and the recovery path
        machine = Machine(image, board=Peer(contract, txs, choices))
        host = {200: txs[0].command, 300 + rng.randrange(3000): txs[1].command}
        first = True
        for _ in range(60_000):
            if machine.now in host:
                machine.host_rx_push(0, host[machine.now])
            attempt = machine.now % 4 == 3 and machine.ctx[0].state == 1
            if attempt and first:
                pc = machine.ctx[0].pc
                small = concrete(machine, 0)
                assert covers(states[pc], small), (which, machine.now, pc, small.to_json(), states[pc].to_json())
                checked += 1
            before = len(machine.commits)
            machine.run(1, stop_when_idle=False)
            if attempt:
                first = len(machine.commits) > before and machine.commits[-1]["outcome"] != "W"
            if machine.ctx[0].tx:
                machine.host_tx_pop(0)
    assert checked > 2000          # about 2,600 first attempts per controller


class Noise:
    """Input pins that change at random: quiet stretches and bursts of fast edges."""

    def __init__(self, rng, width):
        self.rng, self.width, self.level, self.next = rng, width, rng.getrandbits(width), 0

    def at(self, t):
        if t >= self.next:
            self.level ^= 1 << self.rng.randrange(self.width)
            self.next = t + self.rng.choice([1, 3, 8, 40, 200, 2000])
        return self.level


@pytest.mark.parametrize("name", ["uart_tx", "stepper", "combo_uart_i2c"])
def test_library_states_lie_inside_their_certified_states(name):
    """The FIFO-wait relation and the producer's widening, on library programs it admits
    (a transmitter that fills the FIFO, one with a subroutine loop, three contexts): every
    context's first commit attempts under random pins and mailbox traffic."""
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "firmware" / f"{name}.asm"
    image = assemble(path.read_text(encoding="utf-8"), base_dir=path.parent, name=path.name)
    cert = certify(image, CLOCK)
    admit(image, cert, CLOCK)
    ctxs = [int(k) for k in cert["contexts"]]
    states = {k: {int(pc): State.from_json(s) for pc, s in cert["contexts"][str(k)].items()} for k in ctxs}
    rng = random.Random(1)
    a, b = Noise(rng, 8), Noise(rng, 5)
    machine = Machine(image, board=lambda t, out, oe: (a.at(t) & ~oe) | (out & oe), board_b=lambda t, ob: b.at(t))
    pushes = {rng.randrange(20_000): (rng.choice(ctxs), rng.getrandbits(32)) for _ in range(6)}
    first = {k: True for k in ctxs}
    checked = 0
    for _ in range(20_000):
        if machine.now in pushes:
            machine.host_rx_push(*pushes[machine.now])
        # Context k attempts at ticks k + 3 + 4n (docs/11-SEMANTICS.md section 3).
        attempts = [k for k in ctxs if machine.now >= k + 3 and machine.now % 4 == (k + 3) % 4
                    and machine.ctx[k].state == 1]
        for k in attempts:
            if first[k]:
                pc = machine.ctx[k].pc
                small = concrete(machine, k)
                assert covers(states[k][pc], small), (name, machine.now, k, pc, small.to_json())
                checked += 1
        before = len(machine.commits)
        machine.run(1, stop_when_idle=False)
        mine = {c["ctx"]: c for c in machine.commits[before:]}
        for k in attempts:
            first[k] = k in mine and mine[k]["outcome"] != "W"
        for k in ctxs:
            if machine.ctx[k].tx and rng.random() < 0.5:
                machine.host_tx_pop(k)
    assert checked > 50          # stepper waits most of the time: about 100


class Chip:
    """A program store behind the host frames; `corrupt` flips one word on the way back."""

    def __init__(self, corrupt=None):
        self.mem, self.frames, self.corrupt = bytearray(1024), [], corrupt

    def xfer(self, frame):
        self.frames.append(bytes(frame))
        r = bytearray(len(frame))
        r[0] = 11
        if frame[0] == WRITE_IMEM:
            self.mem[frame[1] * 4:frame[1] * 4 + len(frame) - 2] = frame[2:]
        elif frame[0] == READ_IMEM:
            data = bytearray(self.mem[frame[1] * 4:frame[1] * 4 + len(frame) - 3])
            if self.corrupt is not None and len(data) > self.corrupt * 4:
                data[self.corrupt * 4] ^= 0x01
            r = r[:3] + data
        return bytes(r)


def test_checked_load_writes_nothing_on_refusal_and_reads_back(images):
    _, imgs = images
    image = imgs["generated"]
    cert = reopened(certify(image, CLOCK))
    chip = Chip()
    with pytest.raises(Rejected):
        load_checked(Host(chip.xfer), image, cert, 25_000_000)
    assert chip.frames == []
    summary = load_checked(Host(chip.xfer), image, cert, CLOCK)
    assert summary["words_loaded"] == image.used_words and "program words (READ_IMEM)" in summary["confirmed_on_device"]
    with pytest.raises(IOError, match="IMEM verify failed"):
        load_checked(Host(Chip(corrupt=3).xfer), image, cert, CLOCK)
