"""eschost.takeover: which copy of a pair may end, for one image. What it calls proved has to meet the proofs' conditions,
so each condition is broken here in turn, and a strict request must be refused before a word goes to the chip. At the end
it is tried against the simulator: what is called proved may not show at any stop."""
import copy
import json
import random
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from escasm import assemble, assemble_file, paged, understudy
from eschost import takeover as T
from eschost.live import with_understudy
from esciss import Machine

FW = Path(__file__).resolve().parents[2] / "firmware"
ALL = ("proved",) * 4


def verdicts(image, pair="0"):
    e = T.report(image)["pairs"][pair]["ends"]
    return tuple(e[w][o]["verdict"] for w in ("lead", "understudy") for o in ("pins_and_host_words", "tape"))


def small(body, head=""):
    return understudy(assemble(f".entry 0, m\n.own 0, 0\n{head}\nm: MOVI r0, 1\n MOVI r3, 9\n{body}"))


class Chip:
    """A host that only notes what it is asked to load."""
    loaded = ()

    def load(self, image):
        self.loaded += (image,)


@pytest.mark.parametrize("name, want, stores, twins", [
    ("uart_tx", ALL, 0, 0), ("eth_rx", ALL, 0, 0), ("i2c_eeprom", ALL, 2, 2),
    ("dmx512_rx", ("proved", "proved", "proved", "hazard"), 2, 0),          # it stores what the host reads, and reads nothing
    ("can_tx", ("proved", "proved", "hazard", "hazard"), 28, 0),            # its frame is built on the tape
    ("freq_meter", ("unknown",) * 4, 0, 0), ("i2c_timing", ("unknown",) * 4, 0, 0)])       # the capture unit, the monitor
def test_library_programs(name, want, stores, twins):
    image = understudy(assemble_file(FW / f"{name}.asm"))
    x = T.report(image)["pairs"][str(image.ctx_enable.index(True) >> 1)]
    assert verdicts(image, str(image.ctx_enable.index(True) >> 1)) == want
    assert (len(x["stores"]), sum(s["twin"] is not None for s in x["stores"])) == (stores, twins)
    assert x["a_copy_started_alone"]["verdict"] == "unknown"                # no proof covers it, for any program


def test_the_memory_with_one_store_is_refused_and_with_two_loaded():
    """Version 4.0's i2c_eeprom stored each byte once, and an ESP32 found bytes missing."""
    source = (FW / "i2c_eeprom.asm").read_text(encoding="utf-8")
    twice = [line for line in source.splitlines(True) if line.strip().startswith("STT")]
    once = source.replace(twice[1], "")
    chip = Chip()
    for page in (None, 1):
        before = len(chip.loaded)
        old = understudy(assemble(once, base_dir=FW), page)
        with pytest.raises(T.Refused, match="store at pc .* not made if the understudy"):
            T.load_protected(chip, old, "either", 25_000_000)
        assert len(chip.loaded) == before                # nothing was sent
        T.load_protected(chip, old, "lead", 25_000_000)  # what it does have is granted
        r = T.load_protected(chip, understudy(assemble(source, base_dir=FW), page), "either", 25_000_000)
        assert r["image"]["clock_hz"] == 25_000_000 and len(chip.loaded) == before + 2


@pytest.mark.parametrize("between, why", [
    ("", "nothing between"), (" MOV r1, r3\n ADDI r1, 1\n", "other registers"),
    (" JMP a\na:\n", "a jump"), (" CMPI r1, 0\n JZ a\n MOVI r1, 5\na:\n", "a branch, and both ways lead to the twin")])
def test_a_twin_covers_a_store(between, why):
    image = small(f" STT r0, r3, 4\n{between} STT r0, r3, 4\n LDT r2, r3, 4\n HALT\n")
    assert verdicts(image) == ALL, why
    T.require(image, "either")


@pytest.mark.parametrize("between, second, why", [
    ("", "r0, r3, 5", "another address"), ("", "r1, r3, 4", "another word"), (" MOVI r0, 2\n", "r0, r3, 4", "the word changes"),
    (" ADDI r3, 1\n", "r0, r3, 4", "the address changes"), (" LDT r2, r3, 4\n", "r0, r3, 4", "a load that would miss it"),
    (" STT r1, r3, 6\n", "r0, r3, 4", "another store, perhaps to the same word"),
    (" WAITP 0, 1\n", "r0, r3, 4", "a wait, perhaps for ever"), ("a: JMP a\n", "r0, r3, 4", "a loop without an end"),
    (" CMPI r1, 0\n JZ a\n HALT\na:\n", "r0, r3, 4", "a way that ends before the twin"),
    (" CMPI r1, 0\n JZ a\n", "r0, r3, 4\na: NOP", "a way around the twin")])
def test_what_is_no_twin(between, second, why):
    image = small(f" STT r0, r3, 4\n{between} STT {second}\n LDT r2, r3, 4\n HALT\n")
    assert verdicts(image)[:2] == ("proved", "proved") and verdicts(image)[3] == "hazard", why
    with pytest.raises(T.Refused):
        T.require(image, "either")


def test_a_second_store_that_can_be_reached_without_the_first():
    """The first has a twin to come. The second has none before it on one of its ways in."""
    image = small(" CMPI r1, 0\n JZ a\n STT r0, r3, 4\na: STT r0, r3, 4\n LDT r2, r3, 4\n HALT\n")
    stores = T.report(image)["pairs"]["0"]["stores"]
    assert [s["twin"] for s in stores] == [stores[1]["pc"], None]


def test_a_store_that_cannot_be_reached_is_none():
    assert verdicts(small(" HALT\n STT r0, r3, 4\n LDT r2, r3, 4\n")) == ALL


def test_two_programs_are_not_covered():
    a, b = (assemble_file(FW / "pairs" / f"uart_slots_{x}.asm") for x in "ab")
    image = with_understudy(a, 1, b)
    assert verdicts(image) == ("unknown",) * 4 and verdicts(with_understudy(a, 1)) != ("unknown",) * 4
    with pytest.raises(T.Refused, match="different programs"):
        T.require(image, "lead")
    edited = with_understudy(a, 1)                       # one word of one copy
    edited.words[256] ^= 1
    assert verdicts(edited) == ("unknown",) * 4


PROVED, UNKNOWN, HAZARD = "proved", "unknown", "hazard"
TWICE = " STT r0, r3, 4\n NOP\n STT r0, r3, 4\n"
LATER = " NOP\n" * 12


def beside(body, pair=LATER + TWICE, other=2, second=None):
    """The pair in contexts 0 and 1 stores 77 in word 4; `body` is context 2's program, `second` context 3's."""
    parts = {0: understudy(assemble(f".entry 0, m\n.own 0, 0\nm: MOVI r0, 77\n{pair} HALT\n")),
             1: assemble(f".entry {other}, m\n.own 1, {other}\nm: {body}\n HALT\n")}
    if second:
        parts[2] = assemble(f".entry 3, m\n.own 2, 3\nm: {second}\n HALT\n")
    return paged(parts)


def states(image, lead, understudy_drives, stops, ticks=132):
    """What each stop of the driving copy leaves: the words the host got from each context, and the tape. First without one."""
    def go(m, host, t, stop, keep=None):
        for t in range(t, ticks):
            if keep is not None:
                keep.append((copy.deepcopy(m), list(host)))
            if t == stop:
                m.host_ctx_stop(1 << lead + understudy_drives)
            m.run(1, stop_when_idle=False)
            if t & 3 == 3:                           # (the host takes no two words of a context on two ticks in a row)
                for c in range(4):
                    if image.ctx_enable[c] and not (c & 1 and image.ctx_under[c >> 1]):
                        w = m.host_tx_pop(c)
                        # the pair's may come a tick sooner or later: only what, not when
                        host += [(c, w, t if c >> 1 != lead >> 1 else None)] if w is not None else []
        assert not m.ff.valid
        return [[w for w in host if w[0] == c] for c in range(4)], list(m.tape)
    m, keep = Machine(image, record=False), []
    if understudy_drives:
        m.host_ctx_swap(lead >> 1, 0)
    yield go(m, [], 0, None, keep)
    for stop in stops:
        m, host = keep[stop]
        assert m.driver[lead >> 1] == understudy_drives
        yield go(m, host, stop, stop)


class Silent:
    """A host that may not be asked for anything."""
    def __getattr__(self, name):
        raise AssertionError(f"the host was asked for {name}")


@pytest.mark.parametrize("body, stop, whole, after, want", [
    ("MOVI r1, 55\n" + LATER + " STT r1, r3, 4", 64, (None, 77), (None, 55), (PROVED, UNKNOWN)),       # a write between the two stores
    ("NOP\n" + LATER + " LDT r1, r3, 4\n PUSH r1", 56, (77, 77), (0, 77), (UNKNOWN, UNKNOWN)),         # a read between them
    ("NOP\n" + LATER + " NOP", 64, (None, 77), (None, 77), (PROVED, PROVED))])                         # nobody else on the tape
def test_a_twin_does_not_help_where_another_context_uses_the_word(body, stop, whole, after, want):
    image = beside(body)
    seen = [(h[2][0][1] if h[2] else None, tape[4]) for h, tape in states(image, 0, 1, [stop])]
    assert seen == [whole, after]
    assert verdicts(image) == (PROVED, PROVED, *want)
    if want == (PROVED, PROVED):
        assert T.load_protected(Chip(), image, "either", 25_000_000)
    else:
        with pytest.raises(T.Refused, match="context 2 can (read|write) the word between the two"):
            T.load_protected(Silent(), image, "either", 25_000_000)
    T.load_protected(Chip(), image, "lead", 25_000_000)          # the other direction loses no store
    first, *rest = states(image, 0, 0, range(40, 80))
    assert all(x == first for x in rest)


@pytest.mark.parametrize("address, hits", [
    ("MOVI r2, 4", True), ("MOVI r2, 5", False), ("MOVI r2, 200\n ADDI r2, 60", True), ("MOVI r2, 200\n ADDI r2, 61", False),
    ("MOVI r2, 9\n MOVI r4, 5\n SUB r2, r4", True), ("MOVI r2, 9\n MOVI r4, 6\n SUB r2, r4", False),
    ("MOVI r2, 1\n SHL r2, 2", True), ("MOVI r2, 1\n SHL r2, 3", False), ("MOVI r2, 9\n SHR r2, 1", True),
    ("MOVI r4, 260\n MOVHI r4, 7\n MOV r2, r4", True), ("MOVI r2, 7\n MOVI r4, 12\n AND r2, r4", True),
    ("MOVI r2, 7\n MOVI r4, 3\n XOR r2, r4", True), ("MOVI r2, 1\n MOVI r4, 2\n OR r2, r4", False),
    ("POP r2", True), ("LDT r2, r3, 9", True), ("RDTIME r2", True), ("GETP r2", True),
    ("JZ b\n MOVI r2, 4\nb: NOP", True), ("CMPI r1, 0\nb: ADDI r2, 2\n JNZ b", True), ("LDLC 3\nb: ADDI r2, 8\n DJNZ b", False)])
@pytest.mark.parametrize("use", ["LDT r1, r2, 0", "STT r1, r2, 0"])
def test_an_address_is_followed_through_the_registers(address, hits, use):
    want = UNKNOWN if hits else PROVED
    assert verdicts(beside(f"{address}\n {use}"))[3] == want
    assert verdicts(beside(f"HALT\nx: {address}\n {use}")) == ALL                  # code that nothing reaches
    assert verdicts(beside(address + "\n NOP")) == ALL


def test_an_offset_and_the_wrap_of_an_address():
    for at, want in ((4, UNKNOWN), (5, PROVED)):
        assert verdicts(beside(f"MOVI r2, 250\n LDT r1, r2, {(at - 250) % 256}"))[3] == want
    far = LATER + " MOVI r3, 250\n STT r0, r3, 10\n NOP\n STT r0, r3, 10\n"                 # the pair's own address too
    assert verdicts(beside("LDT r1, r3, 4", far))[3] == UNKNOWN and verdicts(beside("LDT r1, r3, 10", far)) == ALL


def test_which_of_two_neighbours_and_what_it_does():
    """One reads another word, the other this one; a pair beside the pair; and a store that has no twin."""
    image = beside("LDT r1, r3, 5", second="LDT r1, r3, 4")
    with pytest.raises(T.Refused, match="context 3 can read the word between the two") as e:
        T.require(image, "either")
    assert "context 2" not in str(e.value)
    one = understudy(assemble(f".entry 0, m\n.own 0, 0\nm: MOVI r0, 77\n{LATER}{TWICE} HALT\n"))
    for address, want in ((4, UNKNOWN), (5, PROVED)):
        two = understudy(assemble(f".entry 2, m\n.own 1, 2\nm: MOVI r0, 77\n{LATER}{TWICE.replace('4', str(address))} HALT\n"))
        both = paged({0: one, 1: two})
        for p in "01":
            assert verdicts(both, p) == (PROVED, PROVED, PROVED, want)
            T.require(both, "lead")
    once = LATER + " STT r0, r3, 4\n"
    assert verdicts(beside("NOP", once)) == (PROVED, PROVED, PROVED, HAZARD)          # nobody reads the word
    assert verdicts(beside("STT r1, r3, 4", once)) == (PROVED, PROVED, PROVED, HAZARD)
    assert verdicts(beside("LDT r1, r3, 4", once)) == (PROVED, PROVED, HAZARD, HAZARD)


def test_a_neighbour_that_writes_what_the_pair_reads():
    """Nothing of the neighbour's falls between the two copies' loads, so they load the same word, and no store is lost."""
    image = beside("MOVI r1, 55\n" + LATER + " STT r1, r3, 9", LATER + " LDT r1, r3, 9\n PUSH r1\n LDT r1, r3, 9\n PUSH r1\n")
    assert verdicts(image) == ALL
    for who in (0, 1):
        first, *rest = states(image, 0, who, range(36, 90))
        assert {w[1] for w in first[0][0]} == {0, 55} and all(x == first for x in rest)


@pytest.mark.parametrize("pair, want", [(TWICE, UNKNOWN), (" LDT r1, r3, 4\n", UNKNOWN), (" NOP\n", PROVED)])
@pytest.mark.parametrize("op", ["CAPT", "GETC"])
def test_a_neighbour_with_the_capture_unit(pair, want, op):
    """It writes the tape in the ticks that are free, and the end of a copy changes which are."""
    capt = next(w for w in assemble_file(FW / "freq_meter.asm").words if w >> 24 == 0x36)
    body = f".word {capt}" if op == "CAPT" else "GETC r1"
    assert verdicts(beside(body, pair)) == (want,) * 4
    assert verdicts(beside(f"HALT\nx: {body}", pair)) == ALL


def test_a_line_unit_reads_and_writes_the_tape_by_itself():
    """A neighbour's, and the pair's own, which works on while the program makes its two stores."""
    config = "LINE r1"
    assert verdicts(beside(config)) == (PROVED, PROVED, UNKNOWN, UNKNOWN)
    assert verdicts(beside(f"HALT\nx: {config}")) == ALL
    own = beside("NOP", " LINE r1\n" + TWICE)
    assert verdicts(own) == (PROVED, PROVED, UNKNOWN, UNKNOWN)
    with pytest.raises(T.Refused, match="the line unit can use the word between the two"):
        T.require(own, "either")


def random_program(r, ctx, n, words=(4, 5, 6)):
    out = ["MOVI r0, %d" % r.randrange(1, 99), "MOVI r5, 250"] + ["NOP"] * r.randrange(4)
    while len(out) < n:
        a = r.choice(words)
        at = r.choice((f"r3, {a}", f"r5, {a + 6}"))           # the same word, and its address around the end
        store = [f"STT r0, {at}"]
        out += r.choice((store, store + ["NOP"] * r.randrange(3) + store, store + ["NOP"] + store, [f"LDT r1, {at}", "PUSH r1"],
                         ["PUSH r1"], ["PUSH r0"], ["MOVI r0, %d" % r.randrange(1, 99)],
                         [f"LDT r0, {at}", "CMPI r0, 50", f"JC x{len(out)}", "MOVI r0, 7", f"x{len(out)}: NOP"]))
    return assemble(f".entry {ctx}, m\n.own {ctx}, {ctx}\nm:\n" + " NOP\n" * 9 + "".join(
        f"{line}\n" if line[0] == "x" else f" {line}\n" for line in out) + " HALT\n")


def compared(seed):
    """A random pair beside one or two random programs or another pair, all on the same three words, each copy stopped at
    every tick: [(who ends, its verdicts, does a stop show on the host's words, on the tape)]."""
    r = random.Random(seed)
    lead = r.choice((0, 2))
    parts = {0: understudy(random_program(r, lead, r.randrange(4, 12))), 1: random_program(r, 2 - lead, r.randrange(3, 12))}
    shape = r.randrange(3)
    if shape == 1:
        parts[1] = understudy(parts[1])
    elif shape == 2:
        parts[2] = random_program(r, 3 - lead, r.randrange(3, 12))
    image = paged(parts)
    v, out = verdicts(image, str(lead >> 1)), []
    for who in (0, 1):
        first, *rest = states(image, lead, who, range(36, 116))
        out.append((who, v[2 * who:2 * who + 2], any(x[0] != first[0] for x in rest), any(x[1] != first[1] for x in rest)))
    return out


@pytest.mark.parametrize("seed", range(0, 32, 4))
def test_what_is_proved_does_not_show_at_any_stop(seed):
    for s in range(seed, seed + 4):
        for who, (host, tape), host_shows, tape_shows in compared(s):
            assert not (host == PROVED and host_shows) and not (tape == PROVED and tape_shows), (s, who)


def test_the_comparison_sees_what_is_not_proved():
    """Two of its images in which stops of the understudy do show: a store without a twin, and one whose twin does not help."""
    assert compared(4)[1] == (1, (HAZARD, HAZARD), True, True) and compared(50)[1] == (1, (UNKNOWN, UNKNOWN), True, False)


def test_a_neighbour_that_can_take_the_line_unit():
    eth = understudy(assemble_file(FW / "eth_rx.asm"))
    line = next(w for w in eth.words if w >> 24 == 0x3C)
    other = assemble(f".entry 2, m\n.own 7, 2\nm: .word {line}\n HALT\n")
    other.pin_owned = [False] * len(other.pin_owned)
    with pytest.raises(T.Refused, match="can claim the line unit"):
        T.require(paged({0: eth, 1: other}), "lead")


def test_a_program_that_can_be_late_is_refused():
    """Both copies make the same mistake a tick apart, and then nobody drives."""
    late = understudy(assemble(".entry 0, m\n.own 0, 0\nm: EMIT 1, 1, 1\n HALT\n"))
    assert verdicts(late) == ALL                          # about the end of one copy
    with pytest.raises(T.Refused, match="both copies can fault"):
        T.require(late, "lead")


def test_the_report_is_of_one_image_and_the_same_each_time():
    a = understudy(assemble_file(FW / "uart_tx.asm"))
    one, two = (json.dumps(T.report(a, 25_000_000)) for _ in range(2))
    assert one == two
    b = replace(a, words=[w ^ (i == 3) for i, w in enumerate(a.words)])
    moved = understudy(assemble_file(FW / "uart_tx.asm"), 1)
    ids = {json.loads(json.dumps(T.report(x, hz)))["image"]["image_sha256"] for x in (a, b, moved) for hz in (None, 1)}
    assert len(ids) == 3
    with pytest.raises(ValueError, match="no pair"):
        T.report(assemble_file(FW / "uart_tx.asm"))
    with pytest.raises(ValueError, match="ends is one of"):
        T.require(a, "both")


@pytest.mark.parametrize("name, require, code", [("i2c_eeprom", "either", 0), ("spi_tx", "either", 1), ("spi_tx", "lead", 0),
                                                 ("mil1553_rt", "lead", 2)])
def test_the_command(name, require, code):
    r = subprocess.run([sys.executable, "-m", "eschost.takeover", str(FW / f"{name}.asm"), "--json", "--require", require],
                       cwd=FW.parent / "sw", capture_output=True, text=True)
    assert r.returncode == code, r.stderr
    assert bool(r.stderr.startswith("REFUSED")) == bool(code)
    if code != 2:
        assert json.loads(r.stdout)["schema"] == T.SCHEMA
