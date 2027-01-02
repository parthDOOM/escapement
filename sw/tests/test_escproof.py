"""Admission certificates: the kernel, its binding, the checked loader, and soundness
against the ISS (every concrete state lies inside its certified state)."""

import copy
import json
import random
from dataclasses import replace

import pytest

from escasm import Image, assemble, understudy
from escasm.asm import AsmError
from escert import certify as escert
from esccontract import CONTRACTS, load, reference_image
from esccontract.i2c import compile_contract
from esccontract.oracle import Peer, Transaction, random_choices
from esciss import Machine
from esciss.decode import decode
from esciss.machine import SAMPLE
from escmodels import Board
from eschost.protocol import READ_IMEM, WRITE_IMEM, Host
from escproof import admit, certify, load_checked
from escproof.kernel import Rejected, State, covers

CLOCK = 50_000_000


@pytest.fixture(scope="module")
def images():
    contract = load(CONTRACTS / "i2c-measured-50mhz.yaml")
    return contract, {"generated": compile_contract(contract).image, "handwritten": reference_image(contract)}


def parsed(cert, k):
    """pc -> the certified states of context k."""
    return {int(pc): [State.from_json(s) for s in here] for pc, here in cert["contexts"][str(k)].items()}


def inside(states, small):
    return any(covers(s, small) for s in states)


def reopened(cert):
    return json.loads(json.dumps(cert))


@pytest.mark.parametrize("which", ["generated", "handwritten"])
def test_both_i2c_controllers_are_admitted_after_a_round_trip(images, which):
    _, imgs = images
    image = imgs[which]
    cert = certify(image, CLOCK)
    summary = admit(image, reopened(cert), CLOCK)
    assert summary["states_checked"]["0"] == sum(map(len, cert["contexts"]["0"].values())) > 100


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
    refused(replace(image, ctx_page=[1, 0, 0, 0]), cert, match="does not hold the pages")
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
    pc = next(p for p, here in states.items() if len(here) == 1 and here[0]["lead"]
              and here[0]["lead"][0] < here[0]["lead"][1])
    lo = forged["contexts"]["0"][pc][0]["lead"][0]
    forged["contexts"]["0"][pc][0]["lead"] = [lo + 1, lo + 1]
    refused(image, forged)
    # Drop a state: a successor without a certified state.
    missing = copy.deepcopy(cert)
    del missing["contexts"]["0"][max(states, key=int)]
    refused(image, missing)
    for bad in ({"lr": [], "lead": [5, 1], "regs": [None] * 6, "events": []},
                {"lr": [], "lead": None, "regs": [None] * 5, "events": []},
                {"lr": [], "lead": [1e999, 1e999], "regs": [None] * 6, "events": []},
                {"lr": [], "lead": None, "regs": [None] * 6, "events": [[["DRIVE"], -1, 5, 7]]},
                {"lr": [], "lead": None, "regs": [None] * 6, "events": [[[], -1, 5, 0]]},
                {"lr": "x"}, [1, 2], None, 5):
        for states_there in ([bad], bad):
            broken = copy.deepcopy(cert)
            broken["contexts"]["0"][next(iter(states))] = states_there
            refused(image, broken)
    for name, value in (("binding", None), ("binding", 5), ("contexts", 5), ("contexts", {"0": 5}),
                        ("binding", {**cert["binding"], "clock_hz": "x"})):
        refused(image, {**cert, name: value})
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


AGAIN = "    RDTIME r2\n    ADDI r2, {0}\n    SETT r2\n    EMIT 1, 0, 1\n    HALT\n"
FAULTS = {                       # name: input pins, (cause, subcode), program
    # Two paths queue a DRIVE or a SAMPLE and meet. GETI waits for the SAMPLE; the DRIVE is still
    # queued after it, and the next deadline is not later (ADMIT/ORDER).
    "one entry, two kinds": (0xFF, (3, 4), """
main:
    ADDT 1000
    GETP r0
    JZ   smp
    EMIT 1, 1, 1
    JMP  join
smp: SAMPLE 0, 0
join: GETI r1
""" + AGAIN.format(50)),
    # One path queues an event and the other none. On that one the fifth event finds an entry
    # free: no wait, where the certificate had counted on one (ADMIT/PAST).
    "an entry one path never queued": (0x00, (3, 3), """
main:
    ADDT 1000
    GETP r0
    JNZ  has
    JMP  join
has: EMIT 1, 1, 1
join:
""" + "    ADDT 100\n    EMIT 1, 1, 1\n" * 4 + AGAIN.format(600)),
    # The timer moves 2^31 past a queued deadline, which the chip's 32-bit comparison then takes
    # for a later one.
    "an entry half the range behind": (0xFF, (3, 4), """
main:
    ADDT 0xFFFFFF
    EMIT 1, 1, 1
""" + "    ADDT 0xFFFFFF\n" * 130 + "    WAITT\n" + AGAIN.format(50)),
    # The return address would be 256 (PC_RANGE).
    "a CALL at the last address": (0xFF, (2, 0), """
main: JMP last
sub: ADDT 100
    EMIT 1, 1, 1
    HALT
.org 255
last: CALL sub
"""),
}


@pytest.mark.parametrize("case", FAULTS)
def test_a_program_that_faults_gets_no_certificate(case):
    """Each of these was certified and admitted before 23 December 2026."""
    pins, fault, body = FAULTS[case]
    image = assemble(".entry 0, main\n.own 0, 0\n" + body)
    machine = Machine(image, board=lambda t, out, oe: pins)
    machine.run(4000)
    found = machine.final_state()["first_fault"]
    assert found["valid"] and (found["cause"], found["subcode"]) == fault
    with pytest.raises(Rejected):
        certify(image, CLOCK)


def random_program(rng):
    """Paths that queue different things and meet, waits, loops and long timer steps."""
    def event():
        return "SAMPLE 0, 0" if rng.random() < 0.35 else f"EMIT 1, {rng.randrange(2)}, 1"

    def steps(most):
        return "\n".join(f"{event()}\nADDT {rng.randrange(1, 120)}" for _ in range(rng.randrange(most))) or "NOP"

    out = [".entry 0, main", ".own 0, 0", "main:", f"ADDT {rng.randrange(4, 1500)}"]
    for i in range(rng.randrange(3, 9)):
        kind = rng.random()
        if kind < 0.3:
            out.append(f"GETP r0\nJZ a{i}\n{steps(3)}\nJMP b{i}\na{i}:\n{steps(3)}\nb{i}:")
        elif kind < 0.5:
            out.append(f"ADDT {rng.randrange(1, 200)}\n{event()}")
        elif kind < 0.6:
            out.append("GETI r1")
        elif kind < 0.75:
            out.append(f"RDTIME r2\nADDI r2, {rng.choice((12, 30, 60, 100, 600, 1200))}\nSETT r2\n{event()}")
        elif kind < 0.83:
            out.append("WAITT")
        elif kind < 0.95:
            body = "\n".join(f"ADDT {rng.randrange(4, 90)}\n{event()}" for _ in range(rng.randrange(1, 3)))
            out.append(f"LDLC {rng.randrange(1, 9)}\nl{i}:\n{body}\nDJNZ l{i}")
        else:
            out.append("ADDT 0xFFFFFF\n" * rng.choice((1, 2, 64, 130)))
    return "\n".join(out) + "\nHALT\n"


def test_random_programs_the_kernel_admits_do_not_fault():
    """Produce, admit, run: no admitted program faults with its input low, high or changing, and
    each first commit attempt lies inside a certified state. The kernel before 23 December 2026
    fails both here. The library alone does not show it: its programs do not merge this way."""
    admitted = refusals = checked = 0
    for seed in range(260):
        image = assemble(random_program(random.Random(seed)))
        try:
            cert = reopened(certify(image, CLOCK))
            admit(image, cert, CLOCK)
        except Rejected:
            refusals += 1
            continue
        admitted += 1
        states = parsed(cert, 0)
        noise = Noise(random.Random(seed), 8)
        for board in (lambda t, out, oe: 0, lambda t, out, oe: 0xFF, lambda t, out, oe: noise.at(t)):
            machine = Machine(image, board=board)
            first = True
            for _ in range(1500):
                if machine.ctx[0].state != 1:
                    break
                attempt = machine.now % 4 == 3
                if attempt and first:
                    small = concrete(machine, 0)
                    assert inside(states[machine.ctx[0].pc], small), (seed, machine.now, small.to_json())
                    checked += 1
                before = len(machine.commits)
                machine.run(1, stop_when_idle=False)
                if attempt:
                    first = len(machine.commits) > before and machine.commits[-1]["outcome"] != "W"
            machine.run(3000)
            assert not machine.final_state()["first_fault"]["valid"], seed
    assert admitted > 40 and refusals > 60 and checked > 3000, (admitted, refusals, checked)


def test_an_image_the_chip_would_run_differently_is_refused():
    """The configuration keeps two bits of a page number: page 4 would be checked and page 0 run."""
    good = ".entry 0, main\n.own 0, 0\nmain:\n    ADDT 40\n    EMIT 1, 1, 1\n    HALT\n"
    image = assemble(good)
    late = assemble(good.replace("ADDT 40", "ADDT 2"))
    split = replace(late, words=late.words + [0] * 768 + image.words, ctx_page=[4, 0, 0, 0])
    with pytest.raises(ValueError, match="1280 words"):
        Image.from_json(split.to_json())
    cert = certify(image, CLOCK)
    for bad in (split, replace(split, words=split.words[:1024]), replace(image, entry_pcs=[256, 0, 0, 0]),
                replace(image, entry_pcs=[0, 0, 0]), replace(image, pin_owner=[4] + image.pin_owner[1:]),
                replace(image, ctx_enable=["1", 0, 0, 0]), replace(image, tape_used=[256])):
        refused(bad, cert, match="image")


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
    every = [s for here in states.values() for s in here]
    assert any(s.get("rxne") for s in every) and any(s.get("zrx") for s in every)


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
        pc = next(p for p, here in states.items() if len(here) == 1 and not here[0].get(flag) and int(p) > 0)
        forged = copy.deepcopy(cert)
        forged["contexts"]["0"][pc][0][flag] = True
        refused(image, forged)
        bad = copy.deepcopy(cert)
        bad["contexts"]["0"][pc][0][flag] = 1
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
    states = parsed(cert, 0)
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
            assert inside(states[pc], small), (machine.now, pc, small.to_json())
            checked += 1
            claimed += all(s.rxne for s in states[pc])
        before = len(machine.commits)
        machine.run(1, stop_when_idle=False)
        if attempt:
            first = len(machine.commits) > before and machine.commits[-1]["outcome"] != "W"
        if machine.ctx[0].tx:
            machine.host_tx_pop(0)
    assert checked > 1000 and claimed >= 3          # about 1,900 and 4


def concrete(machine, k, late=0):
    """Context k's state now; an understudy is `late` by one tick (docs/11-SEMANTICS.md section 9.1)."""
    x = machine.ctx[k]
    c = machine.now - late
    signed = lambda v: ((v - c + (1 << 31)) % (1 << 32)) - (1 << 31)
    events = [(frozenset({"SAMPLE" if e.kind == SAMPLE else "DRIVE"}), signed(e.deadline), signed(e.deadline),
               ((e.deadline - x.tmr + (1 << 31)) % (1 << 32)) - (1 << 31)) for e in x.fifo if signed(e.deadline) >= 0]
    # The mailbox facts a certificate may claim: rxne, a word is waiting; zrx, Z = 0 only with
    # a word waiting.
    return State(frozenset({x.lr}), (signed(x.tmr),) * 2,
                 tuple((signed(r),) * 2 for r in x.r), events, bool(x.z or x.rx), bool(x.rx))


class Follow:
    """Each context against its certificate, tick by tick. The ticks at which it has to commit are worked out here from
    docs/11-SEMANTICS.md section 3, apart from escproof's own account of them, and the simulator has to commit then and only
    then. At each first attempt its state has to lie in a certified one."""

    def __init__(self, image, cert):
        self.states = {int(k): parsed(cert, int(k)) for k in cert["contexts"]}
        self.late = {k: int(image.ctx_under[k >> 1] and k & 1) for k in self.states}
        self.pair = {k: bool(image.ctx_pair[k]) for k in self.states}
        self.due = {k: (k & 1 if self.pair[k] else k) + 3 for k in self.states}
        self.first, self.checked, self.outside = dict.fromkeys(self.states, True), 0, []

    def tick(self, machine):
        now, late = machine.now, []
        for k in self.states:
            if machine.ctx[k].state == 1 and self.due[k] == now:
                late.append(k)
                if self.first[k]:
                    self.checked += 1
                    if not inside(self.states[k][machine.ctx[k].pc], concrete(machine, k, self.late[k])):
                        self.outside.append((now, k, machine.ctx[k].pc))
        before = len(machine.commits)
        machine.run(1, stop_when_idle=False)
        done = {c["ctx"]: c for c in machine.commits[before:]}
        assert sorted(done) == late, (now, "committed", sorted(done), "not", late)
        for k, c in done.items():
            name, self.first[k] = decode(c["insn"]).name, c["outcome"] != "W"
            self.due[k] += 2 if self.pair[k] and (name == "HALT" or self.first[k] and name != "LDT") else 4


@pytest.mark.parametrize("which", ["generated", "handwritten"])
def test_every_iss_state_lies_inside_its_certified_state(images, which):
    contract, imgs = images
    image = imgs[which]
    cert = certify(image, CLOCK)
    states = parsed(cert, 0)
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
                assert inside(states[pc], small), (which, machine.now, pc, small.to_json())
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
    states = {k: parsed(cert, k) for k in ctxs}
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
                assert inside(states[k][pc], small), (name, machine.now, k, pc, small.to_json())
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


# ---- a context that takes its partner's slots, and a pair with an understudy

PAIR = ".entry {0}, main\n.pair {0}\n.own 0, {0}\nmain:\n"


@pytest.mark.parametrize("k", range(4))
@pytest.mark.parametrize("body, least", [
    ("    RDTIME r2\n    ADDI r2, {0}\n    SETT r2\n    EMIT 1, 1, 1\n", 7),                       # three commits of 2 ticks on
    ("    RDTIME r2\n    ADDI r2, {0}\n    SETT r2\n    LDT r0, r1, 0\n    EMIT 1, 1, 1\n", 11),   # after an LDT it is 4
    ("    ADDT {0}\n    EMIT 1, 1, 1\n", None),                                                     # from the entry: slot + 3 + 2
    ("    RDTIME r2\n    ADDI r2, {0}\n    SETT r2\n    WAITP 1, 1\n    EMIT 1, 1, 1\n", 0)],        # a wait for a pin: never
    ids=["a chain", "over an LDT", "from the start", "over a wait"])
def test_the_least_deadline_of_a_paired_context_is_admitted_and_the_next_one_is_late(k, body, least):
    """One tick ahead at the commit is admitted and runs, and one tick less is refused and faults in the simulator."""
    least = min(k, k ^ 2) + 3 + 2 + 1 if least is None else least
    for n in (least, least - 1) if least else (40,):
        image = assemble(PAIR.format(k) + body.format(n) + "    HALT\n")
        machine = Machine(image, board=lambda t, out, oe: 0xFF)
        machine.run(100)
        if n == least:
            admit(image, reopened(certify(image, CLOCK)), CLOCK)
            assert not machine.ff.valid and machine.ctx[k].min_lead == 1
        else:
            with pytest.raises(Rejected, match="not provably ahead"):
                certify(image, CLOCK)
            assert machine.ff.valid or not least


def test_a_pair_is_bound_to_its_configuration():
    text = PAIR.format(0) + "    ADDT 60\n    EMIT 1, 1, 1\n    HALT\n"
    image = assemble(text)
    cert = reopened(certify(image, CLOCK))
    alone = replace(image, ctx_pair=[0] * 4)
    refused(alone, cert, match="different image")
    refused(image, reopened(certify(alone, CLOCK)), match="different image")
    with pytest.raises(Rejected, match="is enabled"):       # its partner runs: the chip would not pair it
        certify(replace(image, ctx_enable=[1, 0, 1, 0]), CLOCK)
    with pytest.raises(Rejected, match="spanning"):
        certify(replace(image, ctx_span=[1, 0, 0, 0]), CLOCK)
    late = reopened(certify(alone, CLOCK))                  # the right binding over the states of the other schedule
    refused(image, {**late, "binding": cert["binding"]})


def paired(rng, k=0):
    """A random program for a context with its partner's slots, with reads of the tape in it."""
    lines = random_program(rng).replace(".entry 0", f".entry {k}").replace(".own 0, 0", f".own 0, {k}\n.pair {k}").split("\n")
    return "\n".join(x + ("\nLDT r4, r5, 0" if i > 4 and rng.random() < 0.15 and not x.endswith(":") else "") for i, x in enumerate(lines))


def duo(rng):
    """Two random programs in one pair, each in its own page, paired or not."""
    make = paired if rng.random() < 0.5 else random_program

    def one():
        while True:
            try:
                return assemble(make(rng))
            except AsmError as error:            # longer than a page: another one
                assert "exceeds" in str(error)
    return understudy(one(), page=1, other=one())


@pytest.mark.parametrize("make, programs", [(lambda rng: assemble(paired(rng, rng.randrange(4))), 200), (duo, 600)], ids=["paired", "two programs"])
def test_random_pairs_the_kernel_admits_do_not_fault(make, programs):
    admitted = refusals = checked = 0
    for seed in range(programs):
        rng = random.Random(seed)
        image = make(rng)
        try:
            cert = reopened(certify(image, CLOCK))
            admit(image, cert, CLOCK)
        except Rejected:
            refusals += 1
            continue
        admitted += 1
        noise = Noise(rng, 8)
        for board in (lambda t, out, oe: 0, lambda t, out, oe: 0xFF, lambda t, out, oe: noise.at(t)):
            machine, follow = Machine(image, board=board), Follow(image, cert)
            for _ in range(600):
                follow.tick(machine)
            assert not follow.outside, (seed, follow.outside[:3])
            checked += follow.checked
            machine.run(3000)
            assert not machine.ff.valid, seed
    assert admitted > 5 and refusals > 60 and checked > 1000, (admitted, refusals, checked)


def test_an_understudy_s_program_starts_where_its_lead_does():
    """Until 2 January 2027 the kernel started it a tick too early. It then admitted this pair, whose second program is late
    by a tick: the WAITT is over four ticks later than the kernel had it."""
    quiet = assemble(".entry 0, main\n.own 0, 0\nmain:\n    ADDT 60\n    EMIT 1, 1, 1\n    HALT\n")
    other = lambda n: assemble(f".entry 0, main\n.own 0, 0\nmain:\n    ADDT 8\n    WAITT\n    ADDT {n}\n    EMIT 1, 1, 1\n    HALT\n")
    for n in (9, 11):
        image = understudy(quiet, page=1, other=other(n))
        machine = Machine(image)
        machine.run(100)
        assert machine.ff.valid and machine.ff.ctx == 1
        with pytest.raises(Rejected, match="not provably ahead"):
            certify(image, CLOCK)
    image = understudy(quiet, page=1, other=other(12))
    admit(image, reopened(certify(image, CLOCK)), CLOCK)


@pytest.mark.parametrize("twice", [False, True], ids=["alone", "with an understudy"])
@pytest.mark.parametrize("mode", ["standard", "fast"])
def test_the_eeprom_stays_in_its_certified_states_while_a_controller_uses_it(mode, twice):
    """Probe, read, write, read back and a write over the end of a page, with the bus's own timing."""
    from escapement import Project
    from escapement.devices.i2c import Controller
    project = Project.new("i2c-eeprom")
    image = project.check().image
    image = understudy(image) if twice else image
    cert = certify(image, project.clock_hz)
    admit(image, reopened(cert), project.clock_hz)
    bus = Controller(2, 3, project.scenario["steps"], mode=mode, start_at=300, tick_ns=40.0)
    machine, follow, reached = Machine(image, board=Board(bus)), Follow(image, cert), set()
    while not bus.done and machine.now < 120_000:
        reached.add(machine.ctx[int(twice)].pc)
        follow.tick(machine)
    assert bus.done and [r["acks"] for r in bus.seen] == ["N", "AAA", "AAAA", "AAA", "AAAAA", "AAA"]
    assert not follow.outside and follow.checked > 3000 and not machine.ff.valid
    assert len(reached) > 0.85 * image.used_words, len(reached)


@pytest.mark.parametrize("name", ["ds1302", "puzzle_chip"])
def test_paired_programs_of_the_library_stay_in_their_certified_states(name):
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "firmware" / f"{name}.asm"
    image = assemble(path.read_text(encoding="utf-8"), base_dir=path.parent, name=path.name)
    cert = certify(image, CLOCK)
    admit(image, reopened(cert), CLOCK)
    rng = random.Random(2)
    a, b = Noise(rng, 8), Noise(rng, 5)
    machine = Machine(image, board=lambda t, out, oe: (a.at(t) & ~oe) | (out & oe), board_b=lambda t, ob: b.at(t))
    follow = Follow(image, cert)
    for _ in range(12_000):
        if rng.random() < 0.01:
            machine.host_rx_push(0, rng.getrandbits(32))
        follow.tick(machine)
    assert not follow.outside and follow.checked > 500 and not machine.ff.valid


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
