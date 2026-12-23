"""v1.7 live reload (S3) on the ISS: CTX_STOP, program writes during the run, CTX_START.
Context 1 is stopped, its program rewritten and restarted while context 0 runs on; context 0
must not notice, and the restarted context must behave as a run of the new program started at
the frame it restarted in. The RTL is checked against the ISS in test/cosim."""

from __future__ import annotations

import asyncio

import dataclasses

import pytest

from escasm import assemble
from eschost.protocol import AsyncHost, Host
from esciss import Machine

PROG = """
.entry 0, a
.entry 1, b
.own 0, 0
.own 1, 1
a:  ADDT 40
    EMIT 1, 1, 1
    ADDT 40
    EMIT 1, 0, 1
    JMP a
b:  ADDT {up}
    EMIT 2, 2, 2
    ADDT {down}
    EMIT 2, 0, 2
    JMP b
"""
OLD, NEW = assemble(PROG.format(up=24, down=24)), assemble(PROG.format(up=56, down=12))
TICKS = 2000


def pins(m, bit):
    """The pin as the board sees it: its level while driven, None while released (a stop
    releases a pin as a fault does, leaving its output register as it was)."""
    return [(p["uio_out"] >> bit & 1) if p["uio_oe"] >> bit & 1 else None for p in m.pins]


def reload(at, pair=False):
    """Run OLD; at tick `at` stop context 1, write NEW's differing words, restart it."""
    m = Machine(OLD)
    m.run(at, stop_when_idle=False)
    m.host_ctx_stop(0b0010)
    m.run(1, stop_when_idle=False)
    diff = [a for a in range(256) if OLD.words[a] != NEW.words[a]]
    for a in diff:
        m.imem_write(a, NEW.words[a])
    m.host_ctx_start(0b0010)
    m.run(TICKS - at - 1, stop_when_idle=False)
    return m, diff


@pytest.mark.parametrize("at", [301, 302, 303, 304, 517])
def test_context_0_does_not_notice(at):
    ref = Machine(OLD)
    ref.run(TICKS, stop_when_idle=False)
    m, diff = reload(at)
    b = NEW.entry_pcs[1]
    assert diff and all(a >= b for a in diff)          # only context 1's words change
    assert [c for c in m.commits if c["ctx"] == 0] == [c for c in ref.commits if c["ctx"] == 0]
    assert pins(m, 0) == pins(ref, 0)


@pytest.mark.parametrize("at", [301, 302, 303, 304, 517])
def test_restart_is_a_run_start_at_its_frame(at):
    m, _ = reload(at)
    stop_edge = at                                     # the CTX_STOP edge
    ones = [c for c in m.commits if c["ctx"] == 1 and c["t"] > stop_edge]
    first = ones[0]
    # restarted at the edge ending the cycle before slot 1: t_r + 1 = 1 (mod 4), after the
    # start was asked for (during cycle at + 1)
    t_r = next(t for t in range(at + 1, at + 6) if (t + 1) % 4 == 1)
    base = (t_r + 1) & ~3
    fresh = Machine(NEW)
    fresh.run(TICKS, stop_when_idle=False)
    f_ones = [c for c in fresh.commits if c["ctx"] == 1]
    # the same commits, PCs and post-state (tmr shifted by the frame base), shifted in time
    for got, want in zip(ones, f_ones):
        assert got["t"] - base == want["t"] and got["pc"] == want["pc"] and got["insn"] == want["insn"]
        assert got["post"]["tmr"] - base == want["post"]["tmr"]
    assert first["pc"] == NEW.entry_pcs[1]
    # and context 1's pin, from the restart on, is the fresh run's shifted by the frame base
    got, want = pins(m, 1)[base:], pins(fresh, 1)[:TICKS - base]
    assert got == want


def test_stop_releases_the_pin_and_discards_the_commit():
    m = Machine(OLD)
    m.run(300, stop_when_idle=False)
    assert m.oe >> 1 & 1                               # context 1 drives pin 1 by then
    m.host_ctx_stop(0b0010)
    m.run(1, stop_when_idle=False)
    assert not m.oe >> 1 & 1 and m.ctx[1].state == 2   # released; HALTED
    assert not [c for c in m.commits if c["ctx"] == 1 and c["t"] == 300]
    assert m.ctx[0].state == 1 and not m.ff.valid      # context 0 runs on; no fault record


PAIRED = """
.pair 3
.entry 0, a
.entry 3, b
.own 0, 0
.own 1, 3
a:  ADDT 40
    EMIT 1, 1, 1
    ADDT 40
    EMIT 1, 0, 1
    JMP a
b:  ADDT {up}
    EMIT 2, 2, 2
    ADDT {down}
    EMIT 2, 0, 2
    JMP b
"""


@pytest.mark.parametrize("at", [301, 302, 303, 304])
def test_paired_context_restarts_before_its_first_slot(at):
    """Context 3 paired (context 1 off) owns slots 1 and 3: it restarts before slot 1."""
    old, new = assemble(PAIRED.format(up=24, down=24)), assemble(PAIRED.format(up=56, down=12))
    ref = Machine(old)
    ref.run(TICKS, stop_when_idle=False)
    m = Machine(old)
    m.run(at, stop_when_idle=False)
    m.host_ctx_stop(0b1000)
    m.run(1, stop_when_idle=False)
    for a in range(256):
        if old.words[a] != new.words[a]:
            m.imem_write(a, new.words[a])
    m.host_ctx_start(0b1000)
    m.run(TICKS - at - 1, stop_when_idle=False)
    assert [c for c in m.commits if c["ctx"] == 0] == [c for c in ref.commits if c["ctx"] == 0]
    assert pins(m, 0) == pins(ref, 0)
    t_r = next(t for t in range(at + 1, at + 6) if (t + 1) % 4 == 1)
    base = (t_r + 1) & ~3
    fresh = Machine(new)
    fresh.run(TICKS, stop_when_idle=False)
    got = [(c["t"] - base, c["pc"], c["insn"]) for c in m.commits if c["ctx"] == 3 and c["t"] > at]
    want = [(c["t"], c["pc"], c["insn"]) for c in fresh.commits if c["ctx"] == 3]
    assert got and got == want[:len(got)]
    assert pins(m, 1)[base:] == pins(fresh, 1)[:TICKS - base]


PA = """
.entry 0, a
.own 0, 0
a:  {first}ADDT 40
    EMIT 1, 1, 1
    ADDT 40
    EMIT 1, 0, 1
    JMP a
{tail}"""
PB = """
.entry 1, b
.own 1, 1
b:  ADDT {up}
    EMIT 2, 2, 2
    ADDT {down}
    EMIT 2, 0, 2
    JMP b
"""


def two_pages(first="", tail="", up=24, down=24, a40=40):
    """Context 0 (PA) in page 0 and context 1 (PB) in page 1: the layout a live reload needs."""
    from escasm import paged
    a = assemble(PA.format(first=first, tail=tail).replace("ADDT 40", f"ADDT {a40}", 1))
    return paged({0: a, 1: assemble(PB.format(up=up, down=down))})


def test_plan_reload_checks_pages_configuration_and_certificate():
    """A reload may write only pages no other running context fetches from: the assumption of
    the non-interference proof. Context 1 alone in page 1 can be reloaded; the same reload
    in a one-page image, where context 0 fetches from the same page, is refused."""
    from eschost.live import plan_reload
    old, new = two_pages(), two_pages(up=56, down=12)
    runs = plan_reload(old, new, 1)
    assert runs and all(256 <= a < 512 for a, _ in runs)
    assert sum(len(w) for _, w in runs) == sum(old.words[a] != new.words[a] for a in range(1024))
    with pytest.raises(ValueError, match="context 0 fetches from"):
        plan_reload(OLD, NEW, 1)                       # one page, shared with context 0
    with pytest.raises(ValueError, match="context 0 fetches from"):
        plan_reload(old, two_pages(up=56, down=12, a40=48), 1)
    repinned = assemble(PB.replace(".own 1, 1", ".own 1, 2").format(up=56, down=12))
    from escasm import paged
    with pytest.raises(ValueError, match="configuration"):
        plan_reload(old, paged({0: assemble(PA.format(first="", tail="")), 1: repinned}), 1)
    with pytest.raises(ValueError, match="not certified"):
        plan_reload(old, two_pages(up=0, down=12), 1)  # an EMIT due at its own commit tick


@pytest.mark.parametrize("insn", ["CAPT r0", "GETC r0"])
def test_plan_reload_refuses_while_another_context_uses_the_capture_unit(insn):
    """The capture unit's drain shares the tape port with every context's LDT and STT, so the
    non-interference proof never covers a context that uses it: a reload beside one that can
    reach CAPT or GETC is refused. GETM is allowed, and an unreachable instruction does not
    count."""
    from eschost.live import plan_reload
    with pytest.raises(ValueError, match="capture unit"):
        plan_reload(two_pages(first=f"{insn}\n    "), two_pages(first=f"{insn}\n    ", up=56, down=12), 1)
    for kw in ({"first": "GETM r0, 0\n    "}, {"tail": f"    {insn}\n"}):
        assert plan_reload(two_pages(**kw), two_pages(up=56, down=12, **kw), 1)


@pytest.mark.parametrize("insn, claim", [("LINE r0", "LINE r0"), ("GETL r0", "LINE r0"),
                                         ("MON r0, r1", "MON r0, r1")])
def test_plan_reload_allows_a_unit_no_other_context_can_claim(insn, claim):
    """3.4 (D-81): a context that uses the line unit or the bus timing monitor is covered by the
    non-interference proof while no other context can claim that unit. So a reload beside it
    is allowed unless the reloaded context, in its old program or its new one, can reach the
    claiming instruction (LINE, MON)."""
    from escasm import paged
    from eschost.live import plan_reload

    # (context 1 drives a bank B pin: a bank A one reads back into the unit's inputs, which
    # the pin check refuses on its own)
    def image(rival=False, up=24, down=24):
        a = assemble(PA.format(first=f"{insn}\n    ", tail=""))
        b = PB.replace("b:  ADDT", f"b:  {claim}\n    ADDT") if rival else PB
        return paged({0: a, 1: assemble(".bank 1\n" + b.format(up=up, down=down))})

    assert plan_reload(image(), image(up=56, down=12), 1)
    with pytest.raises(ValueError, match="can claim it"):
        plan_reload(image(rival=True), image(up=56, down=12), 1)
    with pytest.raises(ValueError, match="can claim it"):
        plan_reload(image(), image(rival=True, up=56, down=12), 1)


def test_plan_reload_refuses_a_tape_writer_beside_a_tape_reader():
    """The non-interference proof gives both copies the same tape read data, so a reload is
    refused when the reloaded context can write the tape, before or after, and another
    running context can read it. A writer beside no reader, or a reader beside no writer, is
    allowed."""
    from escasm import paged
    from eschost.live import plan_reload

    def image(reader=False, writer=False, up=24, down=24):
        a = assemble(PA.format(first="LDT r1, r0, 0\n    " if reader else "", tail=""))
        b = PB.replace("b:  ADDT", "b:  STT r0, r0, 0\n    ADDT") if writer else PB
        return paged({0: a, 1: assemble(b.format(up=up, down=down))})

    with pytest.raises(ValueError, match="reads the tape"):
        plan_reload(image(reader=True), image(reader=True, writer=True, up=56, down=12), 1)
    with pytest.raises(ValueError, match="reads the tape"):
        plan_reload(image(reader=True, writer=True), image(reader=True, up=56, down=12), 1)
    assert plan_reload(image(writer=True), image(writer=True, up=56, down=12), 1)
    assert plan_reload(image(reader=True), image(reader=True, up=56, down=12), 1)


@pytest.mark.parametrize("insn", ["SEND r0", "LINE r0"])
def test_plan_reload_counts_the_line_unit_as_a_tape_reader(insn):
    """The line unit reads the tape: a CONFIG its configuration words, a SEND or a CRC job the
    words it streams. So a context that uses it is a tape reader, and a reload that can write
    the tape beside it is refused (an outside review built one the planner let through, in
    which ws2812_lu's colours changed)."""
    from escasm import paged
    from eschost.live import plan_reload

    def image(writer=False, up=24, down=24):
        a = assemble(PA.format(first=f"{insn}\n    ", tail=""))
        b = PB.replace("b:  ADDT", "b:  STT r0, r0, 0\n    ADDT") if writer else PB
        return paged({0: a, 1: assemble(".bank 1\n" + b.format(up=up, down=down))})

    with pytest.raises(ValueError, match="reads the tape"):
        plan_reload(image(), image(writer=True, up=56, down=12), 1)
    assert plan_reload(image(), image(up=56, down=12), 1)


@pytest.mark.parametrize("insn", ["GETP r0", "WAITP 1, 1", "SAMPLE 0, 0", "EXPECT 1, 1, 0, 8",
                                  "MON r0, r1"])
def test_plan_reload_refuses_a_reader_of_pins_the_reloaded_context_drives(insn):
    """A bank A pin is bidirectional: one context's drive is every bank A context's input,
    while the non-interference proof gives both copies the same pins. So a reload of a context
    that owns a bank A pin is refused beside a context that reads pins; a reloaded context on
    bank B, whose outputs do not read back, is allowed, and so is a reader on bank B (except
    the monitor, which can watch any pin)."""
    from escasm import paged
    from eschost.live import plan_reload

    def image(b_bank=False, a_bank=False, up=24, down=24):
        a = assemble((".bank 0\n" if a_bank else "") + PA.format(first=f"{insn}\n    ", tail=""))
        b = assemble((".bank 1\n" if b_bank else "") + PB.format(up=up, down=down))
        return paged({0: a, 1: b})

    with pytest.raises(ValueError, match="reads pins"):
        plan_reload(image(), image(up=56, down=12), 1)
    assert plan_reload(image(b_bank=True), image(b_bank=True, up=56, down=12), 1)
    if insn.startswith("MON"):
        with pytest.raises(ValueError, match="reads pins"):
            plan_reload(image(a_bank=True), image(a_bank=True, up=56, down=12), 1)
    else:
        assert plan_reload(image(a_bank=True), image(a_bank=True, up=56, down=12), 1)


def _can_tx_lu(kbps=1000, old=None, new=None):
    """firmware/can_tx_lu.asm at KBPS, with one line replaced: its line unit's configuration
    (W0 to W2, the bit period in W1) is in the tape, set by .tape."""
    from pathlib import Path
    fw = Path(__file__).resolve().parents[2] / "firmware"
    text = (fw / "can_tx_lu.asm").read_text(encoding="utf-8")
    if old is not None:
        assert old in text
        text = text.replace(old, new, 1)
    return assemble(f".equ KBPS, {kbps}\n" + text, base_dir=fw)


def test_plan_reload_refuses_a_tape_change():
    """The host writes the tape only while the chip is stopped, so a reload keeps the running
    image's .tape words. can_tx_lu from 500 to 1000 kbit/s changes two program words and its
    line unit's bit period W1, a .tape word: reloaded that way (on the ISS), it sends at
    500 kbit/s, unlike a start of the new image, although escert certifies the new image
    with W1 = 1000 kbit/s. The planner refuses it."""
    from eschost.live import plan_reload
    with pytest.raises(ValueError, match="tape words set by .tape"):
        plan_reload(_can_tx_lu(500), _can_tx_lu(1000), 0)


def test_plan_reload_checks_the_tape_words_a_line_unit_reads():
    """escert reads a line unit context's configuration words from the image's tape, as a run
    from START finds them. A reloaded context finds what the run so far left there, so each
    word escert takes as constant for the new program must be constant for the whole run of
    the running image. can_tx_lu stores only its frame words: a reload that changes a wait is
    allowed. If the old program also has a store whose address comes from the host (any tape
    word), the configuration words may have changed, and the reload is refused."""
    from eschost.live import plan_reload
    wait = ("ADDT  0xFFFFFF", "ADDT  0xFFFFFE")
    assert plan_reload(_can_tx_lu(1000, *wait), _can_tx_lu(1000), 0)
    store = ("next:\n", "next:\n    STT   r1, r1, 0\n")
    with pytest.raises(ValueError, match="can change during the run"):
        plan_reload(_can_tx_lu(1000, *store), _can_tx_lu(1000), 0)


def test_a_chain_of_reloads_keeps_what_the_first_program_may_have_done():
    """A may store anywhere; B does nothing; C reads its line unit configuration from the tape.
    A to C is refused, and A to B to C must be too: the words A changed are still there. A full
    load in between writes the tape again."""
    from eschost.live import plan_reload
    a = _can_tx_lu(1000, "next:\n", "next:\n    STT   r1, r1, 0\n")
    c = _can_tx_lu(1000)
    b = dataclasses.replace(c, words=list(c.words))
    idle = assemble(".entry 0, main\nmain: JMP main\n")
    b.words[c.entry_pcs[0]] = idle.words[0] | c.entry_pcs[0]            # JMP to itself
    assert plan_reload(a, b, 0)
    with pytest.raises(ValueError, match="can change during the run"):
        plan_reload(b, c, 0)
    b.reloaded_over = ()                                                # as Host.load leaves it
    assert plan_reload(b, c, 0)


def test_a_program_with_a_monitor_is_not_replaced_by_one_that_reads_it():
    """Chips up to version 3.4.1 keep a restarted owner's counts, and escert takes GETM as 0 in
    a program with no MON (from this version on the restart resets the monitor, and it is)."""
    from eschost.live import plan_reload
    head = ".entry 0, main\n.own 0, 0\nmain:\n"
    rule = "    MOVI r0, 5\n    MOVHI r0, 0x830A\n    MOVI r1, 20\n    MON r0, r1\n"
    old = assemble(head + rule + "loop: JMP loop\n")
    reads = assemble(head + "    GETM r2, 0\nloop: JMP loop\n")
    both = assemble(head + rule + "    GETM r2, 0\nloop: JMP loop\n")
    with pytest.raises(ValueError, match="without a MON"):
        plan_reload(old, reads, 0)
    assert plan_reload(old, both, 0) and plan_reload(both, old, 0)


CAPTURES = """.entry 0, main
.own 0, 0
main: MOVI r0, 0
   MOVHI r0, 0x8102                    ; pin 1's edges into the whole tape, for ever
   CAPT r0
   HALT
"""
FILLS = """.entry 0, main
.own 0, 0
main: MOVI r0, 0
   MOVI r1, 0x1234
   LDLC 256
fill: STT r1, r0, 0
   ADDI r0, 1
   DJNZ fill
   LDLC 2000
wait: DJNZ wait
   LDT r2, r0, 0x20
   PUSH r2
   GETC r3
   PUSH r3
   HALT
"""


def reload_as_the_host_does(m, runs, k):
    m.host_ctx_stop(1 << k)
    m.run(8, stop_when_idle=False)
    for at, words in runs:
        for i, w in enumerate(words):
            m.imem_write(at + i, w, at + i >> 8)
    m.host_ctx_start(1 << k)


def test_a_capture_does_not_outlive_its_context_s_restart():
    """Until version 3.4.1 the old program's capture ran on and wrote its records over the new
    program's tape, with both certified and the reload accepted. The chip ends it now; for an
    older chip, which the host cannot tell apart, the plan refuses unless told."""
    from eschost.live import plan_reload
    old, new = assemble(CAPTURES), assemble(FILLS)
    with pytest.raises(ValueError, match="old capture runs on"):
        plan_reload(old, new, 0)
    m = Machine(old, board=lambda t, o, oe: (t // 10 & 1) << 1)
    m.run(200, stop_when_idle=False)
    assert m.cap.en
    reload_as_the_host_does(m, plan_reload(old, new, 0, before_342=False), 0)
    m.run(14000, stop_when_idle=False)
    assert m.ctx[0].state == 2 and m.ctx[0].tx == [0x1234, 0]


def test_the_line_unit_passes_on_after_its_owner_restarts():
    """Context 0 used the line unit and was reloaded with a program that does not; context 1 is
    reloaded with one that does. Until version 3.4.1 the unit stayed context 0's and context 1
    faulted ADMIT/OWNER, with every program certified and both reloads accepted."""
    from eschost.live import plan_reload
    from escasm import paged

    def image(a, b):
        def ctx(k, uses):
            tape = "".join(f".tape {0xF0 + 8 * j}, 0x{0x140800 | 9 * j:x}, 0x00800010, 0\n" for j in (0, 1))
            body = (f" MOVI r0, {0xF0 + 8 * k}\n MOVHI r0, 0x3000\n LINE r0\n ADDT 0xFFFFFF\n GETL r1\n"
                    if uses else " NOP\n")
            return assemble(f".entry {k}, m\n.own {k}, {k}\n{tape}m:\n{body} HALT\n")
        return paged({0: ctx(0, a), 1: ctx(1, b)})
    images = [image(1, 0), image(0, 0), image(0, 1)]
    m = Machine(images[0], board=lambda t, o, oe: 0xFF)
    m.run(400, stop_when_idle=False)
    for k in (0, 1):
        if k:
            with pytest.raises(ValueError, match="keeps it for that context until the next START"):
                plan_reload(images[k], images[k + 1], k)
        reload_as_the_host_does(m, plan_reload(images[k], images[k + 1], k, before_342=False), k)
        m.run(400, stop_when_idle=False)
    assert not m.ff.valid and [x.state for x in m.ctx[:2]] == [2, 2] and m.lu.owner == 1


def test_reload_refuses_an_address_past_the_page_without_paged():
    """Word 261 of a paged image was written to word 5 of page 0, another context's program."""
    from eschost.protocol import reload_writes
    assert reload_writes(True, [(261, [7])]) == [(1, 5, [7])]
    with pytest.raises(ValueError, match="paged=True"):
        reload_writes(False, [(261, [7])])


class _Live:
    """Records frames and models the status byte before each command takes effect."""

    def __init__(self, running=True, refused=None, host_err=False, version=9):
        self.frames, self.running = [], running
        self.refused, self.host_err, self.version = refused, host_err, version

    def __call__(self, frame):
        self.frames.append(bytes(frame))
        status = self.version | (0x80 if self.running else 0) | (0x10 if self.host_err else 0)
        if frame[0] == 0x51:
            self.host_err = False
        elif frame[0] == self.refused:
            self.host_err = True
        return bytes([status]) + bytes(len(frame) - 1)


def test_host_reload_sends_stop_words_start():
    chip = _Live()
    runs = [(a, [NEW.words[a]]) for a in range(256) if OLD.words[a] != NEW.words[a]]
    Host(chip).reload(1, runs)
    ops = [f[0] for f in chip.frames]
    assert ops == [0x00, 0x22, 0x51] + [0x10] * len(runs) + [0x51, 0x23, 0x51]
    assert chip.frames[1][1] == 0b0010 and chip.frames[-2][1] == 0b0010
    with pytest.raises(IOError, match="running"):
        Host(_Live(running=False)).reload(1, runs)


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize(("refused", "message", "commands"), [
    (None, "clear host error flag", [0x00]),
    (0x22, "stop was refused", [0x00, 0x22, 0x51]),
    (0x10, "program load failed", [0x00, 0x22, 0x51, 0x10, 0x51]),
    (0x23, "reported a host error", [0x00, 0x22, 0x51, 0x10, 0x51, 0x23, 0x51]),
])
def test_reload_checks_errors_before_advancing(asynchronous, refused, message, commands):
    chip = _Live(refused=refused, host_err=refused is None)
    runs = [(5, [NEW.words[5]])]
    with pytest.raises(IOError, match=message):
        if asynchronous:
            async def xfer(frame):
                return chip(frame)
            asyncio.run(AsyncHost(xfer).reload(1, runs))
        else:
            Host(chip).reload(1, runs)
    assert [frame[0] for frame in chip.frames] == commands


@pytest.mark.parametrize("paged, address, page", [(False, 5, 0), (True, 517, 2)])
def test_reload_selects_page_before_writing(paged, address, page):
    runs = [(address, [NEW.words[5]])]
    chip = _Live(version=11)
    Host(chip).reload(1, runs, paged=paged)
    assert chip.frames[3] == bytes((0x24, page))
    assert chip.frames[5][0:2] == bytes((0x10, 5))
    chip = _Live(refused=0x24, version=11)
    with pytest.raises(IOError, match="page select was refused"):
        Host(chip).reload(1, runs, paged=paged)
    assert [frame[0] for frame in chip.frames] == [0x00, 0x22, 0x51, 0x24, 0x51]
