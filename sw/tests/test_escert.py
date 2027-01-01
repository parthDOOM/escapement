"""escert: timing certificates, checked against the ISS (the reference model).

Soundness is not argued, it is tested: every CHECKED certificate is falsifiable by the
chip's own `min_lead` telemetry, so (1) shipped firmware must certify with a bound no
greater than what the ISS measures, and (2) on random programs (the co-simulation
generator: loops, branches, raw words, deliberate faults), whenever escert says CHECKED
the ISS run must not fault with ADMIT in that context and must measure min_lead >= bound.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from escasm import AsmError, assemble, assemble_file, paged
from escert import certify, witness
from escmodels import (Board, CanBus, I2cController, I2cTarget, JtagTap, OneWireDevice,
                       Ps2Host, SpiTarget, SwdTarget, UartRx, UartTx)
from escmodels.spi import SpiController
from esciss import Machine

REPO = Path(__file__).resolve().parents[2]
FW = REPO / "firmware"
sys.path.insert(0, str(REPO / "test" / "cosim"))
from progen import gen_program, make_board  # noqa: E402
from fault_log import FaultLog  # noqa: E402

ADMIT = 3
TPB = 25e6 / 115200


def i2c_cmd(addr7, reg, data=0, write=False, read=False):
    return (addr7 << 24) | (reg << 16) | (data << 8) | (1 if write else 0) | (2 if read else 0)


class Pusher:
    """Pushes host words into a context's RX mailbox at given ticks."""

    def __init__(self, pushes):
        self.pushes = sorted(pushes)

    def drive(self, m, ticks):
        t = 0
        for at, ctx, w in self.pushes + [(ticks, None, None)]:
            if at > t:
                m.run(at - t, stop_when_idle=False)
                t = at
            if ctx is not None:
                m.host_rx_push(ctx, w)


# firmware -> (board factory, host pushes, ticks, tape prep)
SHIPPED = {
    "uart_tx.asm": (lambda: Board(UartRx(0, TPB)), [], 20_000, None),
    "uart_rx.asm": (lambda: Board(UartTx(1, TPB, b"Esc", start=300)), [], 12_000, None),
    "i2c_ctrl.asm": (lambda: Board(I2cTarget(2, 3, 0x42, {5: 0}, mode="fast", stretch_ticks=37)),
                     [(50, 0, i2c_cmd(0x42, 5, 0xA5, write=True)),
                      (4000, 0, i2c_cmd(0x42, 5, read=True))], 9_000, None),
    "spi_ctrl.asm": (lambda: Board(SpiTarget(4, 5, 6, 7, mode=3, reply=b"\x3C\xC3")),
                     [(20, 2, 3), (100, 2, 0x1A5), (110, 2, 0x05A)], 2_500, None),
    "ws2812.asm": (lambda: Board(), [(30, 3, 0x102030), (40, 3, 0x010203), (2000, 3, 4)],
                   9_000, None),
    "onewire.asm": (lambda: Board(OneWireDevice(1, bytes(8))), [(30, 3, 0x80000033)], 30_000, None),
    "i2c_eeprom.asm": (lambda: Board(I2cController(2, 3, [("write", 0x50, 0x10, [1, 2]),
                                                          ("read", 0x50, 0x10, 2)], mode="fast")),
                       [], 40_000, None),
    "ps2_device.asm": (lambda: Board(Ps2Host(4, 5)), [(50, 1, 0x1C), (70, 1, 0xF0)], 60_000, None),
    "jtag_idcode.asm": (lambda: Board(JtagTap(4, 5, 6, 7)), [(20, 2, 0), (40, 2, 0)], 9_000, None),
    "can_tx.asm": (lambda: Board(CanBus(0, 1, 100)),
                   [(100, 0, (0x555 << 16) | 8), (150, 0, 0xFFFFFFFF), (200, 0, 0)], 40_000, None),
    "nec_tx.asm": (lambda: Board(), [(20, 0, 0x5AA5)], 30_000, None),
    "swd_idcode.asm": (lambda: Board(SwdTarget(4, 5, waits=2)), [(20, 2, 0x80000004), (9000, 2, 0x1C)],
                       30_000, None),
    "spi_target.asm": (lambda: Board(SpiController(4, 5, 6, 7, [([0x02, 0x10, 0xDE, 0xAD], None),
                                                               ([0x03, 0x10, 0, 0], None)],
                                                   t_high=30, t_low=30, t_css=25, t_idle=100)),
                       [], 6_000, None),
}


@pytest.mark.parametrize("fw", sorted(SHIPPED))
def test_shipped_firmware_is_certified_and_telemetry_agrees(fw):
    image = assemble_file(FW / fw)
    certs = certify(image)
    board_f, pushes, ticks, _ = SHIPPED[fw]
    m = Machine(image, board=board_f())
    Pusher(pushes).drive(m, ticks)
    for c in certs:
        assert c.status == "CHECKED", str(c)
        assert c.min_lead >= 1
        assert m.ctx[c.ctx].min_lead >= c.min_lead, (str(c), m.ctx[c.ctx].min_lead)


# D-5: the chip is signed off at 20 ns (v1.6; v1.5: 30 ns). Every program whose timing
# derives from CLK_KHZ, rebuilt for 33 MHz (the demo board's jitter-free clock), 33.333 MHz,
# 40 MHz or 50 MHz (the rating), still assembles and certifies. Four programs are tied to one clock by their protocol
# (an .assert): 10BASE-T at 40 MHz, USB low speed at 24 MHz, VGA at its pixel clock.
FIXED_CLOCK = {"eth_tx": 40000, "udp_tx": 40000, "usb_hid": 24000, "vga_pong": 25000}
# Programs that need whole ticks per bit run only at certain clocks, every one of which is
# certified here (and none at 33 MHz): v3's 10BASE-T receive a 100 ns bit, 40 or 50 MHz;
# XY2-100 four instructions in each 500 ns bit, 40 to 50 MHz in 2 MHz steps; FlexRay at
# 2.5 Mbit/s, 25 to 50 MHz in 2.5 MHz steps; the held-out round's MIL-STD-1553B terminal a
# whole number of ticks per half bit and its decode between samples, 40 to 50 MHz in 2 MHz
# steps; held-out round 3's DS1302 answers 0.8 us after an edge, so its brief begins at 40 MHz.
STEP_CLOCKS = {"eth_rx": (40000, 50000), "xy2_100": tuple(range(40000, 50001, 2000)),
               "flexray_tx": tuple(range(25000, 50001, 2500)),
               "mil1553_rt": tuple(range(40000, 50001, 2000)), "ds1302": (40000, 47000, 50000)}
CLK_33 = sorted(p.stem for p in FW.glob("*.asm")
                if ".default CLK_KHZ" in p.read_text()
                and p.stem not in FIXED_CLOCK and p.stem not in STEP_CLOCKS)


@pytest.mark.parametrize("fw", sorted(STEP_CLOCKS))
def test_step_clock_firmware_certifies_at_each_of_its_clocks_and_refuses_33(fw):
    for khz in STEP_CLOCKS[fw]:
        image = assemble(f'.equ {fw}.CLK_KHZ, {khz}\n.include "{fw}.asm"\n', base_dir=FW)
        certs = certify(image)
        assert certs and all(c.status == "CHECKED" for c in certs), [str(c) for c in certs]
    with pytest.raises(AsmError, match="assertion failed"):
        assemble(f'.equ {fw}.CLK_KHZ, 33000\n.include "{fw}.asm"\n', base_dir=FW)


@pytest.mark.parametrize("fw", sorted(FIXED_CLOCK))
def test_fixed_clock_firmware_certifies_at_its_clock_and_refuses_50_mhz(fw):
    image = assemble(f'.equ {fw}.CLK_KHZ, {FIXED_CLOCK[fw]}\n.include "{fw}.asm"\n', base_dir=FW)
    certs = certify(image)
    assert certs and all(c.status == "CHECKED" for c in certs), [str(c) for c in certs]
    with pytest.raises(AsmError, match="assertion failed"):
        assemble(f'.equ {fw}.CLK_KHZ, 50000\n.include "{fw}.asm"\n', base_dir=FW)


# A clock at which a program's default rate is outside its own tolerance: it must refuse to
# assemble there, and certify at that clock at the rate given. Held-out round 2's PROFIBUS
# master: 500 kbit/s is 66.67 ticks a bit at 33.333 MHz, and 67 is 0.5 % slow, which its
# guard refuses; 93.75 kbit/s (its context-3 case at 33.333 MHz) is 355.6 ticks a bit.
DEFAULT_RATE_REFUSED = {("profibus_master", 33333): {"BAUD": 93750}}


@pytest.mark.parametrize("khz", [33000, 33333, 40000, 50000])
@pytest.mark.parametrize("fw", CLK_33)
def test_clock_parameterised_firmware_certifies_at_33_to_50_mhz(fw, khz):
    rate = DEFAULT_RATE_REFUSED.get((fw, khz))
    if rate is not None:
        with pytest.raises(AsmError, match="assertion failed"):
            assemble(f'.equ {fw}.CLK_KHZ, {khz}\n.include "{fw}.asm"\n', base_dir=FW)
    equ = "".join(f".equ {fw}.{k}, {v}\n" for k, v in (rate or {}).items())
    image = assemble(f'.equ {fw}.CLK_KHZ, {khz}\n{equ}.include "{fw}.asm"\n', base_dir=FW)
    certs = certify(image)
    assert certs and all(c.status == "CHECKED" for c in certs), [str(c) for c in certs]


# The lowest clock each program's own .assert admits (kHz). escert must certify there, and
# 1 kHz less must not assemble: a guard looser than escert once let ws2812 build at 22.2
# to 23.8 MHz, where escert finds a possible late edge (PER >= 28 checked only the bit
# loop, not the work between LEDs). The clock floors (3.4.1, from the clock-floors branch)
# added the guards of dshot_tx, ws2801_tx, can_tx_lu, modbus_full, can_rx, jtag_idcode, uart_tx,
# lin_tx and lin_resp (the last three at the floors docs/04 already gave, 2,247, 653 and 1,335 kHz):
# each built where escert finds a possible late edge, dshot_tx at 4 to 18 MHz and can_tx_lu
# at 8 to 22 MHz among them. Each guard is on the tick count escert's floor falls on.
# nec_tx's (the review, F046) is on CLK_KHZ itself: POSSIBLE from 400 to 740 kHz. rc6_tx's
# (on its carrier period) and oregon_tx's (on its half bit) came with the review's F065: both
# built and were POSSIBLE just below, at 1,241 and 19 kHz.
FLOOR_ASSERTS = {"i2c_ctrl": 23000, "ws2812": 22052, "servo": 1314, "swd_idcode": 20313,
                 "sbus_rx": 3950, "ws2812_lu": 20000, "qi_rx": 205, "spi_flash": 17001,
                 "max7219": 15001, "stepper": 5000, "nrf24_tx": 17001,
                 "morse": 671, "uart_rx": 3399, "swim_host": 33000,
                 "can_tx": 8750, "spi_ctrl": 19001, "combo_two_banks": 19001,
                 "ws2812_gen": 22052, "dshot_tx": 18200, "ws2801_tx": 15000,
                 "can_tx_lu": 22000, "modbus_full": 1988, "can_rx": 3000,
                 "jtag_idcode": 16251, "uart_tx": 2247, "lin_tx": 653, "lin_resp": 1335,
                 "nec_tx": 741, "rc6_tx": 1242, "oregon_tx": 20,
                 "cec": 152, "dcc_tx": 268, "dmx512_tx": 2942, "j1850_vpw": 360,
                 "jvc_tx": 741, "nec_tx_gen": 741, "onewire": 867, "panasonic_tx": 722,
                 "ps2_device": 1738, "rc5_tx": 738, "samsung_tx": 741, "sent_tx": 1667,
                 "sharp_tx": 703, "sirc_tx": 780,
                 # held-out round 2's KNX sender shipped with no floor: it built from 2,350 kHz,
                 # POSSIBLE up to 2,680 (279 ticks a bit); the guard is on BIT >= 280
                 "knx_tx": 2684}
# The highest rate each program's .assert admits at 25 MHz: escert must certify there, and
# one more must not assemble (each guard is on ticks, so a rate parameter reaches it too).
RATE_ASSERTS = {("can_tx", "BAUD"): 714285, ("can_tx_lu", "KBPS"): 1136,
                ("can_rx", "KBPS"): 2083, ("jtag_idcode", "TCK_KHZ"): 961,
                ("spi_ctrl", "SCK_KHZ"): 657, ("modbus_full", "BAUD"): 241545,
                ("uart_tx", "BAUD"): 1221001, ("lin_tx", "BAUD"): 20000,
                ("lin_resp", "BAUD"): 359712}


@pytest.mark.parametrize("fw, param, top", [(f, p, v) for (f, p), v in sorted(RATE_ASSERTS.items())])
def test_rate_assert_is_no_looser_than_escert(fw, param, top):
    src = f'.equ {fw}.{param}, {{}}\n.include "{fw}.asm"\n'
    certs = certify(assemble(src.format(top), base_dir=FW))
    assert certs and all(c.status == "CHECKED" for c in certs), [str(c) for c in certs]
    with pytest.raises(AsmError, match="assertion failed"):
        assemble(src.format(top + 1), base_dir=FW)


@pytest.mark.parametrize("fw, khz", sorted(FLOOR_ASSERTS.items()))
def test_clock_floor_assert_is_no_looser_than_escert(fw, khz):
    src = f'.equ {fw}.CLK_KHZ, {{}}\n.include "{fw}.asm"\n'
    certs = certify(assemble(src.format(khz), base_dir=FW))
    assert certs and all(c.status == "CHECKED" for c in certs), [str(c) for c in certs]
    with pytest.raises(AsmError, match="assertion failed"):
        assemble(src.format(khz - 1), base_dir=FW)


@pytest.mark.parametrize("lo, hi", [(1750, 1762), (1800, 1812)])
def test_ps2_device_refuses_the_low_clock_gaps(lo, hi):
    src = '.equ ps2_device.CLK_KHZ, {}\n.include "ps2_device.asm"\n'
    for khz in (lo, hi):
        with pytest.raises(AsmError, match="clock excluded by the timing certificate"):
            assemble(src.format(khz), base_dir=FW)
    for khz in (lo - 1, hi + 1):
        assert [c.status for c in certify(assemble(src.format(khz), base_dir=FW))] == ["CHECKED"]


def test_i2c_ctrl_standard_mode_floor_assert_is_no_looser_than_escert():
    """I2C_KHZ 100 (Standard-mode): its own floor, 5.7 MHz, certifies, and 1 kHz less does
    not assemble, as FLOOR_ASSERTS checks for the default build."""
    src = '.equ i2c_ctrl.I2C_KHZ, 100\n.equ i2c_ctrl.CLK_KHZ, {}\n.include "i2c_ctrl.asm"\n'
    assert [c.status for c in certify(assemble(src.format(5700), base_dir=FW))] == ["CHECKED"]
    with pytest.raises(AsmError, match="assertion failed"):
        assemble(src.format(5699), base_dir=FW)


@pytest.mark.parametrize("khz", [25000, 50000])
def test_i2c_ctrl_standard_mode_certifies_at_the_rated_clocks(khz):
    src = f'.equ i2c_ctrl.I2C_KHZ, 100\n.equ i2c_ctrl.CLK_KHZ, {khz}\n.include "i2c_ctrl.asm"\n'
    assert [c.status for c in certify(assemble(src, base_dir=FW))] == ["CHECKED"]


@pytest.mark.parametrize("khz", [500, 4000, 18000])
def test_i2c_eeprom_certifies_below_its_default_clock(khz):
    """i2c_eeprom's SDA setup (1,250 ns) is under the 7 ticks between its two EMITs below
    5.6 MHz; its floor keeps the second one ahead (with a 320 ns setup it faulted PAST
    below 20 MHz before the floor)."""
    src = f'.equ i2c_eeprom.CLK_KHZ, {khz}\n.include "i2c_eeprom.asm"\n'
    assert [c.status for c in certify(assemble(src, base_dir=FW))] == ["CHECKED"]


def test_concurrent_image_certifies_every_context():
    certs = certify(assemble_file(FW / "combo_uart_i2c.asm"))
    assert [c.status for c in certs] == ["CHECKED"] * 3


def test_a_ret_reaches_only_its_own_contexts_calls():
    """nec_rx beside nec_tx: the completeness check once sent nec_rx's RET to the return
    address of nec_tx's CALL burst and reported the burst's events as never analysed."""
    certs = certify(assemble_file(REPO / "test" / "cosim" / "nec_ir_cosim.asm"))
    assert [c.status for c in certs] == ["CHECKED"] * 2, [str(c) for c in certs]


def test_historic_i2c_timeout_bug_is_refuted_with_a_witness():
    """The stuck-bus handler once used ADDI r1, 8 before its release EMIT (lead -4):
    escert proved the violation and the ISS reproduced it as ADMIT/PAST."""
    src = (FW / "i2c_ctrl.asm").read_text()
    assert src.count("ADDI  r1, 14") == 1
    src = src.replace("ADDI  r1, 14", "ADDI  r1, 8")
    certs = certify(assemble(src, base_dir=FW), witness_trials=20)
    assert certs[0].status == "REFUTED"
    assert certs[0].findings[0].kind == "PAST"
    w = certs[0].witness
    assert w["subcode"] == 3 and w["pc"] == certs[0].findings[0].pc


def test_historic_ps2_back_to_back_bug_is_refuted():
    """ps2_device.asm once started a new frame under the previous frame's queued events
    (no wait after the stop bit): escert flags ORDER at the frame start and the burst
    witness search reproduces the ADMIT fault on the ISS. (The firmware of then: without
    the later 50 us idle check, which would see the queued CLK pulses and wait them out.)"""
    src = (FW / "ps2_device.asm").read_text()
    addt = "    ADDT  50 * CLK_KHZ // 1000"
    hold = src[src.index("    ADDI  r1, IDLE"):src.index("    ADDT  40\n") + len("    ADDT  40\n")]
    assert src.count(addt) == 1 and src.count("    WAITT     ") == 1 and "WAITP CLKM, 0" in hold
    src = src.replace(addt, "    ; " + addt[4:]).replace("    WAITT     ", "    ; WAITT   ")
    src = src.replace(hold, "    ADDI  r1, 40\n    SETT  r1\n")
    c = certify(assemble(src, base_dir=FW), witness_trials=10)[0]
    assert c.status == "REFUTED" and c.witness["pc"] == c.findings[0].pc, str(c)


def test_historic_jtag_reanchor_bug_is_refuted():
    """jtag_idcode.asm once re-anchored the next request on RDTIME while its last TCK
    events were still queued: ORDER, reproduced by the burst witness search."""
    src = (FW / "jtag_idcode.asm").read_text()
    assert src.count("    WAITT     ") == 1
    src = src.replace("    WAITT     ", "    ; WAITT   ")
    c = certify(assemble(src, base_dir=FW), witness_trials=10)[0]
    assert c.status == "REFUTED" and c.findings[0].kind == "ORDER", str(c)


@pytest.mark.parametrize("src,kind", [
    (".entry 0, s\n.own 0, 0\ns: ADDT 5\n EMIT 1, 1, 1\n HALT\n", "PAST"),          # deadline 5, EMIT commits at 7
    (".entry 0, s\n.own 0, 0\ns: ADDT 40\n EMIT 1, 1, 1\n EMIT 1, 0, 1\n HALT\n", "ORDER"),
])
def test_obvious_violations_are_found(src, kind):
    c = certify(assemble(src))[0]
    assert c.status == "POSSIBLE" and c.findings[0].kind == kind, str(c)


def test_input_dependent_wait_then_reanchor_is_checked():
    # after an unbounded wait the deadline is re-anchored on RDTIME: provable
    src = """
    .entry 0, s
    .own 0, 0
    s: POP r0
       RDTIME r1
       ADDI r1, 14
       SETT r1
       EMIT 1, 1, 1
       JMP s
    """
    c = certify(assemble(src))[0]
    assert c.status == "CHECKED" and c.min_lead == 2, str(c)


def test_accumulating_deadlines_after_unbounded_wait_are_refuted():
    # ADDT-only timing across a POP: the queue's deadline can fall behind real time
    src = """
    .entry 0, s
    .own 0, 0
    s: ADDT 100
    l: POP r0
       EMIT 1, 1, 1
       ADDT 100
       JMP l
    """
    c = certify(assemble(src), witness_trials=10)[0]
    assert c.status in ("REFUTED", "NOT_PROVEN") and c.findings[0].kind == "PAST", str(c)


def test_a_branch_on_geti_follows_both_paths_whatever_z_was_before():
    """GETI writes Z from the sampled bits, so a branch after it must follow both ways even
    where Z was known just before (here from MOVI). Until 2026-11-20 escert carried the old
    Z past GETI: it followed only the on-time path and certified this program, which the
    ISS faults at once (pin 0 reads high, the EMIT keeps tmr = 40). Both paths reach the
    same EMIT, so the INCOMPLETE guard could not catch it; in dali.asm the WAITP change
    made the lost path a whole frame, and the guard did (fw-mutants, branch 79)."""
    src = """
    .entry 0, s
    .own 0, 0
    s: ADDT 40
       SAMPLE 0, MSB
       MOVI r0, 0
       GETI r1
       JNZ  late
       ADDT 100
    late:
       EMIT 1, 1, 1
       HALT
    """
    c = certify(assemble(src), witness_trials=10)[0]
    assert c.status == "REFUTED" and c.findings[0].kind == "PAST", str(c)
    m = Machine(assemble(src))
    m.run(400)
    assert m.ff.valid and m.ff.subcode == 3


def test_a_register_getm_writes_is_forgotten():
    """GETM writes rd. Until 2026-11-20 escert had no case for it and kept the register's
    old value: here r0 = 100, so it put the EMIT at tick 100 and certified it, while a
    context that owns neither the monitor nor the line unit reads 0 (sec. 7.8), and the
    EMIT, due at tick 0, faults at once."""
    src = """
    .entry 0, s
    .own 0, 0
    s: MOVI r0, 100
       GETM r0, 5
       ADDTR r0
       EMIT 1, 1, 1
       HALT
    """
    c = certify(assemble(src), witness_trials=10)[0]
    assert c.status == "REFUTED" and c.findings[0].kind == "PAST", str(c)
    m = Machine(assemble(src))
    m.run(400)
    assert m.ff.valid and m.ff.subcode == 3 and m.ctx[0].r[0] == 0


def _mutant(fw: str, line: int, was: str, now: str):
    """`fw` with source line `line` (which must read `was`) replaced by `now`, assembled."""
    lines = (FW / fw).read_text().split("\n")
    assert lines[line - 1].split(";")[0].strip() == was, "the firmware moved"
    lines[line - 1] = now
    return assemble("\n".join(lines), base_dir=FW, name=fw)


def test_a_frame_loop_held_by_a_full_queue_stays_inside_the_horizon():
    """servo with its channel loop's exit inverted queues two events a frame, 22 ms apart,
    and nothing but a full queue (4 entries) holds it back, so its deadlines run at most
    two frames ahead. Widening had to jump from 65,536 to 2^31 - 1, past the deadline
    horizon, and escert could not certify it (fw-mutants, servo branch 87, until
    2026-11-20); the landmarks at 2^20, 2^24 and 2^28 let the bound settle below it."""
    image = _mutant("servo.asm", 87, "JNZ   chan", "    JZ    chan")
    c = certify(image)[0]
    assert c.status == "CHECKED" and c.min_lead >= 57, str(c)
    assert witness(image, 0, trials=6) is None


def test_a_counted_loop_in_a_routine_called_from_several_sites_is_not_widened_early():
    """qi_rx without the wake delay builds its first packet straight after the Power Signal
    appears. build's byte loop (LDLC 9) is entered from every packet's call, so each of its
    keys came back more than four times and was widened, and the cascade through the nine
    passes took the lead to -inf (fw-mutants, qi_rx addt 106, until 2026-11-20). With the
    loop counter known, a pass has a key of its own, so such a head now widens only after
    eight visits, and the bound holds: 13, as for the unmutated program."""
    image = _mutant("qi_rx.asm", 106, "ADDT  T_WAKE - PREP", "    ; ADDT (deleted)")
    c = certify(image)[0]
    assert c.status == "CHECKED" and c.min_lead >= 13, str(c)
    assert witness(image, 0, trials=6) is None


def test_the_ping_bench_program_keeps_its_constants_and_z_at_the_key_limits():
    """eth_trx (fpga/tangprimer25k) counts 1,600 slices between link pulses, so its listening
    loop passes both key limits. Past the first, escert forgot every register constant, the
    MOVI before the transmit LINE included: the configuration was lost and SEND looked
    unowned (OWNER), and with the link pulses kept inside send the states ran out. It now
    keeps a constant that every key at that pc holds alike. Past the second limit it also
    dropped Z, so a GETL that saw a reception end (tmr = that end, any age) joined the
    timeouts and fell through to the link pulse (PAST). It now keeps Z. Without either
    change the program is POSSIBLE (2026-11-20)."""
    from escasm import assemble_file
    c = certify(assemble_file(REPO / "fpga" / "tangprimer25k" / "eth_trx.asm"))[0]
    assert c.status == "CHECKED" and c.min_lead >= 13, str(c)


def test_counted_bit_loop_inside_an_uncounted_frame_loop_is_exact():
    # a frame counter compared with a tape word makes a state key per frame; when a pc has
    # too many, escert must forget the counter's value before the bit loop's count, or a
    # 20-bit frame may end after 1 bit, the queue drains, and the lead looks negative
    src = """
    .entry 1, x
    .own 2, 1
    x: ADDT 16
       EMIT 4, 0, 4
       MOVI r3, 0
       LDT  r1, r3, 0
       MOVI r2, 0
       ADDT 1000
    f: LDT  r0, r2, 65
       LDSH r0
       LDLC 20
    b: EMITX 4, 1, 4
       ADDT 20
       DJNZ b
       ADDI r2, 1
       CMP  r2, r1
       JNZ  f
       MOVI r2, 0
       JMP  f
    """
    im = assemble(src)
    c = certify(im)[0]
    assert c.status == "CHECKED" and c.min_lead == 8, str(c)
    for frames in (0, 1, 3):                         # the bound is what the chip measures
        m = Machine(im)
        m.tape[0] = frames
        m.run(30_000, stop_when_idle=False)
        assert m.dbg_read(1, 9) >> 16 == 8


def frame_loop_program(rng):
    """A random bit loop inside a frame loop whose counter is compared with a tape word:
    the shape that makes a state key per frame and reaches escert's key caps. Bit times
    and the work between frames are drawn so that most programs are safe but tight (with
    shorter bits nearly all fault, and escert refutes them all)."""
    bit, n, two = rng.choice([12, 16, 20, 28, 40, 64]), rng.randint(2, 24), rng.random() < 0.4
    body = ["    EMITX 1, %d, 1" % rng.randint(0, 1), "    ADDT  %d" % bit] * (2 if two else 1)
    anchor = ["    RDTIME r3", "    ADDI  r3, %d" % rng.choice([8, 24, 64]), "    SETT  r3"] \
        if rng.random() < 0.3 else []
    between = [rng.choice(["    MOVI  r3, 7", "    ADDI  r0, 1", "    SHL   r0, 1", "    TSTI  r0, 1"])
               for _ in range(rng.randint(0, 3))]
    return "\n".join([".entry 0, s", ".own 0, 0", "s:", "    ADDT  16", "    EMIT  1, 0, 1",
                      "    ADDT  %d" % rng.choice([16, 100, 1000]), "    MOVI  r3, 0", "    LDT   r1, r3, 0", "    MOVI  r2, 0",
                      "f:", "    LDT   r0, r2, 65", "    LDSH  r0", *anchor, "    LDLC  %d" % n,
                      "b:", *body, "    DJNZ  b", *between, "    ADDI  r2, 1", "    CMP   r2, r1",
                      "    JNZ   f", "    MOVI  r2, 0", "    JMP   f", ""])


def test_many_counted_loops_fall_back_to_coarse_keys_within_the_state_limit(monkeypatch):
    """The Ethernet loop fixture exceeds the test budget with full loop keys.

    The coarse keys keep the analysis in budget and still certify the program.
    """
    import escert
    src = (FW / "eth_tx.asm").read_text()
    assert src.count("    JNZ   frame\n") == 1
    image = assemble(src.replace("    JNZ   frame\n", "    JZ    frame\n"), base_dir=FW)
    real = escert.analyse
    limit = 20_000
    monkeypatch.setattr(escert, "analyse", lambda im, k, max_states=60_000, keys_lc=None:
                        real(im, k, max_states=limit, keys_lc=keys_lc))
    (first,) = [escert.analyse(image, k) for k, en in enumerate(image.ctx_enable) if en]
    assert [f.kind for f in first.findings] == ["UNBOUNDED"]
    (c,) = escert.certify(image)
    assert c.status == "CHECKED" and c.states < limit, str(c)
    full = real(image, 0)
    assert full.status == "CHECKED" and full.states > limit, str(full)


@pytest.mark.parametrize("name", ["eth_tx", "udp_tx"])
def test_ethernet_frame_and_link_pulse_sends_are_on_time(name):
    (c,) = certify(assemble_file(FW / f"{name}.asm"))
    assert c.status == "CHECKED" and c.replies_on_time and c.min_lead >= 13, str(c)
    assert sorted(site.lead for site in c.sends.values()) == [13, 48, 48], str(c)


LOOP_SEEDS = int(os.environ.get("ESCERT_LOOP_SEEDS", "60"))


def test_random_frame_loops_checked_implies_no_admit_fault(monkeypatch):
    """Soundness where escert drops what it knows: past MAX_KEYS_PER_PC states at one pc it
    forgets register constants, past MAX_KEYS_LC also loop counts. Each program is certified
    at the default caps and at small ones (6, 12), where both happen in every program, and
    run once: every certificate must hold whatever the caps."""
    import random

    import escert
    proved = {"default": 0, "small": 0}
    for seed in range(LOOP_SEEDS):
        rng = random.Random(seed)
        image = assemble(frame_loop_program(rng))
        certs = {}
        for name, caps in (("default", (escert.MAX_KEYS_PER_PC, escert.MAX_KEYS_LC)), ("small", (6, 12))):
            with monkeypatch.context() as mp:
                mp.setattr(escert, "MAX_KEYS_PER_PC", caps[0])
                mp.setattr(escert, "MAX_KEYS_LC", caps[1])
                (c,) = certify(image)
            if c.status == "CHECKED":
                certs[name] = c
                proved[name] += 1
        if not certs:
            continue
        for frames in (0, 1, rng.randint(2, 9)):         # 0: the counter never matches
            m = Machine(image)
            for a in range(1, 256):
                m.tape[a] = rng.getrandbits(32)
            m.tape[0] = frames
            m.run(12_000, stop_when_idle=False)
            for name, c in certs.items():
                assert not (m.ff.valid and m.ff.cause == ADMIT), (seed, name, frames, str(c))
                if m.ctx[0].min_lead != 0xFFFF:
                    assert m.ctx[0].min_lead >= c.min_lead, (seed, name, frames, str(c), m.ctx[0].min_lead)
    # not vacuous (in 60 seeds: 25 certified at the default caps, 14 at the small ones)
    assert proved["default"] > LOOP_SEEDS // 4 and proved["small"] > LOOP_SEEDS // 6, proved


def test_fault_log_sees_an_admit_fault_after_another_contexts_fault():
    """The random soundness tests read every fault (FaultLog), not the first-fault record:
    here context 1 faults ILLEGAL at once and context 0's late EMIT faults ADMIT after it,
    which m.ff does not show (until 3.4.1 the tests read m.ff alone)."""
    src = (".own 0, 0\n.entry 0, a\n.entry 1, b\na:  ADDT  400\n    WAITT\n    RDTIME r0\n"
           "    SETT  r0\n    EMIT  1, 1, 1\n    HALT\nb:  .word 0\n")
    m = FaultLog(assemble(src), record=False)
    m.run(2000, stop_when_idle=False)
    assert m.ff.valid and m.ff.ctx == 1 and m.ff.cause != ADMIT
    assert [f[:2] for f in m.admit_faults(0)] == [(0, ADMIT)]


SEEDS = int(os.environ.get("ESCERT_SEEDS", "300"))


def test_random_programs_checked_implies_no_admit_fault():
    checked = proved_contexts = 0
    for seed in range(1, SEEDS + 1):
        try:
            image = assemble(gen_program(seed))
        except AsmError:
            continue
        certs = [c for c in certify(image) if c.status == "CHECKED" and c.events]
        if not certs:
            continue
        checked += 1
        m = FaultLog(image, board=make_board(seed))    # every fault, not only the first
        m.run(4000)
        for c in certs:
            proved_contexts += 1
            assert not m.admit_faults(c.ctx), (seed, str(c), m.admit_faults(c.ctx))
            # telemetry is only comparable while the context really admitted events
            if m.ctx[c.ctx].min_lead != 0xFFFF:
                assert m.ctx[c.ctx].min_lead >= c.min_lead, (seed, str(c), m.ctx[c.ctx].min_lead)
    assert proved_contexts > 20, (checked, proved_contexts)      # the test is not vacuous


# ----------------------------------------------------------------------------- line unit (v1.4)


def test_usb_hid_replies_are_certified_exact_and_on_time():
    """Every reply's deadline is the end of the host's packet + 96, on time on every path
    where the host keeps to USB timing; every GETL waiting on a reception starts waiting
    well before the shortest packet the firmware answers (eight SYNC and 24 token bits
    at the host's +500 ppm limit, then a 670 ns EOP, at least 528 ticks) could end."""
    import test_usb_hid as T
    image = assemble_file(FW / "usb_hid.asm")
    c = certify(image)[0]
    assert c.status == "CHECKED" and c.replies_on_time, str(c)
    assert len(c.sends) == 4 and all(x.turn == (96, 96) for x in c.sends.values()), str(c)
    assert min(x.lead for x in c.sends.values()) >= 4
    assert c.getls and max(c.getls.values()) < 528, str(c)
    # falsifiable: on the ISS, every SEND commits at least its certified lead early
    r = T.Run(image, lambda h, rr: T.enumerate_device(h, rr.out)).check()
    seen = {}
    for cm in r.m.commits:
        if cm["ctx"] == 0 and cm["pc"] in c.sends and cm["outcome"] == "C":
            assert cm["post"]["z"] == 1                       # nothing was dropped
            lead = (cm["post"]["tmr"] - cm["t"]) & 0xFFFFFFFF
            seen[cm["pc"]] = min(seen.get(cm["pc"], 1 << 32), lead)
    assert seen and all(seen[pc] >= c.sends[pc].lead for pc in seen), (seen, str(c))
    assert r.m.ctx[0].min_lead >= c.min_lead


def test_a_short_turnaround_is_reported_as_a_possible_drop():
    src = (FW / "usb_hid.asm").read_text()
    assert src.count(".equ TURN, 6 * P") == 1
    src = src.replace(".equ TURN, 6 * P", ".equ TURN, 4 * P")
    c = certify(assemble(src, base_dir=FW))[0]
    assert c.status == "CHECKED" and not c.replies_on_time, str(c)


def test_redispatching_an_old_packet_is_reported():
    """Back to GETL with the receiver not re-armed: GETL returns the old packet's end and a
    reply from it would be late. (usb_hid did this after a corrupt SETUP stage.)"""
    src = (FW / "usb_hid.asm").read_text()
    assert src.count("    JNZ   arm                     ; corrupt") == 1
    src = src.replace("    JNZ   arm                     ; corrupt", "    JNZ   next                    ; corrupt")
    c = certify(assemble(src, base_dir=FW))[0]
    assert not c.replies_on_time, str(c)


LU_PRE = """
.entry 0, s
.own 0, 0
.own 1, 0
.own 2, 0
.tape 0xF0, {w0:#x}, {w1:#x}, {w2:#x}
.tape 0xE0, 0x300000F0, 0x200010D0, {send:#x}, 0x100001C0
s: LDT r0, r3, 0xE0
   LINE r0
"""
from test_line import NRZ  # noqa: E402
NRZ_W0, NRZ_W1 = NRZ[0], NRZ[1]              # pin 0 out and in, NRZ, 16 ticks per bit
CRC16_W2 = 0x8005 | (1 << 16)                # CRC-16 polynomial, all-ones start


def lu_src(body, send=0x0800):
    """CONFIG commits at 7; words: E0 CONFIG, E1 a 16-bit CRC job on D0, E2 a packet,
    E3 a 1-byte reception into C0."""
    return LU_PRE.format(w0=NRZ_W0, w1=NRZ_W1, w2=CRC16_W2, send=send) + body


@pytest.mark.parametrize("body,kind", [
    (" ADDT 100\n EMIT 4, 4, 4\n ADDT 0xFFFFFFF0\n LDT r0, r3, 0xE2\n SEND r0\n HALT\n", "ORDER"),
    (" ADDT 100\n EMIT 1, 1, 1\n HALT\n", "OWNER"),                 # pin 0 is claimed
])
def test_line_unit_admission_faults_are_found(body, kind):
    src = lu_src(body).replace("ADDT 0xFFFFFFF0", "MOVI r2, 0xFFF0\n MOVHI r2, 0xFFFF\n ADDTR r2")
    c = certify(assemble(src))[0]
    assert c.status == "POSSIBLE" and any(f.kind == kind for f in c.findings), str(c)


def test_two_contexts_on_the_line_unit_are_flagged():
    src = lu_src(" HALT\n") + ".entry 1, t\nt: ADDT 0xFFFFFF\n GETL r1\n HALT\n"
    c = certify(assemble(src))
    assert any(f.kind == "OWNER" for x in c for f in x.findings), [str(x) for x in c]


def test_waiting_for_a_crc_job_is_timed_exactly():
    """A LINE waits for the CRC job before it; an EMIT timed from before the job lands
    after that wait. The program has no inputs, so the ISS is exact: escert must prove
    the first deadline the ISS meets and refuse the one before it."""
    body = (" ADDT 0xFFFFFF\n GETL r1\n ADDT {k}\n LDT r0, r3, 0xE1\n LINE r0\n"
            " LDT r0, r3, 0xE3\n LINE r0\n EMIT 4, 4, 4\n HALT\n")

    def iss_faults(k):
        m = Machine(assemble(lu_src(body.format(k=k))))
        m.run(300)
        return bool(m.ff.valid)

    k = next(k for k in range(1, 80) if not iss_faults(k))
    assert iss_faults(k - 1)
    assert certify(assemble(lu_src(body.format(k=k))))[0].status == "CHECKED"
    c = certify(assemble(lu_src(body.format(k=k - 1))))[0]
    assert c.status == "POSSIBLE" and c.findings[0].kind == "PAST", str(c)


def test_the_path_after_a_dropped_send_is_analysed():
    """A late SEND is dropped with Z = 0; what the program does then must be checked too."""
    src = lu_src(" ADDT 0xFFFFFF\n GETL r1\n LDT r0, r3, 0xE2\n SEND r0\n JNZ late\n HALT\n"
                 "late:\n EMIT 4, 4, 4\n HALT\n")
    c = certify(assemble(src))[0]
    assert c.status == "POSSIBLE" and c.findings[0].kind == "PAST", str(c)
    m = Machine(assemble(src))
    m.run(300)
    assert m.ff.valid and m.ff.subcode == 3


def test_config_and_crc_jobs_are_timed_exactly():
    """A CRC job of nb bits ends at c + nb; GETL completes in the first slot after, 1 to 4
    ticks later (here 4: c + 16 is a slot), and the EMIT commits 8 ticks after GETL. So
    e + 13 is the earliest deadline escert can prove, and on the ISS it is exactly met."""
    body = (" ADDT 0xFFFFFF\n GETL r1\n LDT r0, r3, 0xE1\n LINE r0\n ADDT 0xFFFFFF\n GETL r1\n"
            " ADDT {k}\n EMIT 4, 4, 4\n HALT\n")
    ok = certify(assemble(lu_src(body.format(k=13))))[0]
    assert ok.status == "CHECKED" and ok.min_lead == 1, str(ok)
    bad = certify(assemble(lu_src(body.format(k=12))))[0]
    assert bad.status == "POSSIBLE" and bad.findings[0].kind == "PAST", str(bad)
    for k, faults in ((13, False), (12, True)):
        m = Machine(assemble(lu_src(body.format(k=k))))
        m.run(400)
        assert bool(m.ff.valid) == faults
    assert m.ff.subcode == 3                                    # PAST: the bound is tight


def test_a_crc_job_of_input_dependent_length_is_bounded():
    """A CRC job whose length comes from an input (operand known down to bits 31:16, by
    MOVHI) takes up to 255 ticks: an EMIT timed from before it must leave room for that.
    escert's bound is sound (the ISS, with the inputs giving the longest job it can, meets
    every deadline escert proves) and close (within the 7 ticks the inputs cannot reach,
    plus a slot)."""
    body = (" ADDT 0xFFFFFF\n GETL r1\n GETP r2\n SHL r2, 8\n MOVI r1, 0xD0\n OR r2, r1\n"
            " MOVHI r2, 0x2000\n ADDT {k}\n LINE r2\n LDT r0, r3, 0xE3\n LINE r0\n EMIT 4, 4, 4\n HALT\n")

    def iss_faults(k):
        m = Machine(assemble(lu_src(body.format(k=k))), board=lambda t, o, oe: 0xF8)
        m.run(800)
        return bool(m.ff.valid)

    def proved(k):
        return certify(assemble(lu_src(body.format(k=k))))[0].status == "CHECKED"

    k_iss = next(k for k in range(200, 400) if not iss_faults(k))
    k_cert = next(k for k in range(200, 400) if proved(k))
    assert iss_faults(k_iss - 1)
    assert k_iss <= k_cert <= k_iss + 12, (k_iss, k_cert)
    c = certify(assemble(lu_src(body.format(k=k_cert - 1))))[0]
    assert c.status == "POSSIBLE" and c.findings[0].kind == "PAST", str(c)


def lu_program(seed, direct=False):
    """A random program on the line unit: CONFIG, receptions, CRC jobs and packets, GETL
    with random timeouts, branches on its flag, and EMITs timed from what GETL returns
    (an EMIT faults when late, so the GETL model is checked exactly). With `direct`, the
    operands come from MOVI/MOVHI instead of LDT, which waits on the unit's tape cycles,
    so a LINE or SEND can commit while the first CONFIG is still running, and with
    another `direct` choice, OFF can cut it short."""
    rng = __import__("random").Random(seed)
    p = rng.choice((8, 12, 16, 25, 40))
    w1 = p | ((p // 2) << 20)
    recv = (1 << 28) | (rng.randrange(1, 4) << 8) | 0xC0
    crc = (2 << 28) | (rng.randrange(1, 70) << 8) | 0xD0
    send = (rng.randrange(0, 60) << 8) | 0xD0
    words = [0x300000F0, recv, crc, send]

    def op(i):
        if not direct:
            return [f" LDT r0, r3, 0xE{i}"]
        return [f" MOVI r0, {words[i] & 0xFFFF:#x}", f" MOVHI r0, {words[i] >> 16:#x}"]

    lines = [".entry 0, s", ".own 0, 0", ".own 2, 0", ".own 3, 0",
             f".tape 0xF0, {NRZ_W0:#x}, {w1:#x}, {CRC16_W2:#x}",
             f".tape 0xE0, {words[0]:#x}, {recv:#x}, {crc:#x}, {send:#x}",
             ".tape 0xD0, 0x12345678, 0x9ABCDEF0, 0x0F0F0F0F",
             "s:"] + op(0) + [" LINE r0"]
    n = rng.randrange(6, 18)
    for i in range(n):
        lines.append(f"L{i}:")
        k = rng.randrange(11 if direct else 10)
        if k == 0:
            lines += op(0) + [" LINE r0"]
        elif k in (1, 2):
            lines += op(1) + [" LINE r0"]
        elif k == 3:
            lines += op(2) + [" LINE r0"]
        elif k in (4, 5):
            lines += [f" ADDT {rng.choice((0, 3, 50, 400, 0xFFFFFF))}", " GETL r1",
                      f" {rng.choice(('JZ', 'JNZ'))} L{rng.randrange(i, n)}"]
        elif k == 6:
            lines += [f" ADDT {rng.randrange(1, 80)}", " EMIT 4, 4, 4"]
        elif k == 7:
            lines += [f" ADDT {rng.randrange(0, 120)}"] + op(3) + [" SEND r0"]
        elif k == 10:
            lines += [" MOVI r0, 0", " LINE r0"]                     # OFF
        elif k == 8:
            lines += [" STT r1, r3, 0xB0", " LDT r2, r3, 0xB0", " NOP"]
        else:
            lines += [" RDTIME r2", f" ADDI r2, {rng.randrange(1, 40)}", " SETT r2",
                      " EMIT 8, 8, 8"]
    lines.append(f"L{n}:")
    lines.append(" JMP s" if rng.random() < 0.6 else " HALT")
    return "\n".join(lines) + "\n"


def lu_board(seed):
    rng = __import__("random").Random(seed ^ 0x5A5A)
    period = rng.choice((3, 9, 16, 30, 70, 400))
    phase = rng.randrange(1000)

    def board(t, out, oe):
        line = ((t + phase) // period) & 1 if (t // 997) % 3 else 1     # bursts, then idle
        if oe & 1:
            line = out & 1
        return 0xFE | line
    return board


LU_SEEDS = int(os.environ.get("ESCERT_LU_SEEDS", "300"))


def lu_random_run(direct):
    proved = timed = owner = 0
    for seed in range(1, LU_SEEDS + 1):
        image = assemble(lu_program(seed, direct))
        c = certify(image)[0]
        m = FaultLog(image, board=lu_board(seed))     # every fault, not only the first
        m.run(8000, stop_when_idle=False)
        mine = m.admit_faults(0)
        if any(sub == 2 for _, _, sub, _ in mine):
            owner += 1                               # (an OWNER fault escert must flag)
            assert any(x.kind == "OWNER" for x in c.findings), (seed, str(c), mine)
        if c.status != "CHECKED" or not c.events:
            continue
        proved += 1
        assert not mine, (seed, str(c), mine)
        if m.ctx[0].min_lead != 0xFFFF:
            timed += 1
            assert m.ctx[0].min_lead >= c.min_lead, (seed, str(c), m.ctx[0].min_lead)
    return proved, timed, owner


def test_random_line_unit_programs_checked_implies_no_admit_fault():
    proved, timed, _ = lu_random_run(direct=False)
    assert proved > 30 and timed > 20, (proved, timed)


def test_random_line_unit_programs_without_tape_waits():
    """Operands from MOVI/MOVHI: a LINE or SEND can commit while the first CONFIG runs,
    or after OFF cut it short, and then faults OWNER instead of waiting (sec. 7.7, 6.2)."""
    proved, timed, owner = lu_random_run(direct=True)
    assert proved > 20 and timed > 10 and owner > 10, (proved, timed, owner)


def lu_owner_case(body, w0=NRZ_W0):
    """(escert flags OWNER, the ISS faults OWNER) for a program after LU_PRE's CONFIG,
    which commits at 7 and completes at E_16."""
    src = LU_PRE.format(w0=w0, w1=NRZ_W1, w2=CRC16_W2, send=0x0800) + body
    c = certify(assemble(src))[0]
    m = Machine(assemble(src))
    m.run(400, stop_when_idle=False)
    f = m.ff
    return (any(x.kind == "OWNER" for x in c.findings),
            bool(f.valid and f.cause == ADMIT and f.subcode == 2))


@pytest.mark.parametrize("pad,faults", [(0, True), (1, False), (2, False)])
def test_a_send_during_the_first_config_faults_owner(pad, faults):
    """r0 still holds the CONFIG word; no tape access holds the SEND back, so with no pad
    it commits at 15, before the CONFIG completes at E_16, and faults instead of waiting."""
    body = " NOP\n" * pad + " ADDT 200\n SEND r0\n HALT\n"
    assert lu_owner_case(body) == (faults, faults)


@pytest.mark.parametrize("pad", [0, 1, 2])
def test_off_leaves_the_unit_unconfigured(pad):
    """OFF (at 15, during the CONFIG, or after it) leaves the unit owned but unconfigured
    (sec. 6.6), so the SEND after it faults, until a CONFIG completes again."""
    off = " NOP\n" * pad + " MOVI r0, 0\n LINE r0\n"
    send = " ADDT 300\n MOVI r1, 0x0800\n SEND r1\n HALT\n"
    assert lu_owner_case(off + send) == (True, True)
    again = " LDT r0, r3, 0xE0\n LINE r0\n ADDT 0xFFFFFF\n GETL r1\n"
    assert lu_owner_case(off + again + send) == (False, False)


def test_line_unit_use_before_config_and_send_without_tx_pins_fault_owner():
    pre = ".entry 0, s\n.own 0, 0\n.own 1, 0\ns:\n"
    for body in (" ADDT 0xFFFFFF\n GETL r1\n HALT\n", " ADDT 300\n MOVI r1, 0x0800\n SEND r1\n HALT\n"):
        c = certify(assemble(pre + body))[0]
        m = Machine(assemble(pre + body))
        m.run(400, stop_when_idle=False)
        assert m.ff.valid and m.ff.subcode == 2
        assert any(x.kind == "OWNER" for x in c.findings), str(c)
    body = " ADDT 0xFFFFFF\n GETL r1\n ADDT 300\n LDT r0, r3, 0xE2\n SEND r0\n HALT\n"
    assert lu_owner_case(body, w0=NRZ_W0 & ~(1 << 20)) == (True, True)
    assert lu_owner_case(body) == (False, False)


def lu_config_case(w0=NRZ_W0, w1=NRZ_W1, body=" ADDT 0xFFFFFF\n GETL r1\n HALT\n"):
    """(escert's finding kinds, the ISS's ADMIT subcode or None) for LU_PRE's CONFIG of
    (w0, w1, CRC16_W2), committed at 7 and completing at E_16."""
    src = LU_PRE.format(w0=w0, w1=w1, w2=CRC16_W2, send=0x0800) + body
    c = certify(assemble(src))[0]
    m = Machine(assemble(src))
    m.run(400, stop_when_idle=False)
    f = m.ff
    return ({x.kind for x in c.findings},
            f.subcode if f.valid and f.ctx == 0 and f.cause == ADMIT else None)


@pytest.mark.parametrize("w1,bad", [
    (7 | 4 << 20, True),                 # P_int 7 (< 8)
    (16 | 16 << 20, True),               # S = P_int
    (16 | 3 << 20, True),                # S 3 (< 4)
    (8 | 4 << 20, False),                # the smallest valid cell: P_int 8, S 4
    (16 | 15 << 20, False),              # S = P_int - 1
])
def test_an_invalid_configuration_faults_config(w1, bad):
    """sec. 6.6 step 1: the CONFIG of an invalid configuration faults ADMIT/CONFIG (6) at
    its completion. escert certified it before (the S/PDIF draft in the held-out round)."""
    kinds, sub = lu_config_case(w1=w1)
    assert ("CONFIG" in kinds, sub == 6) == (bad, bad), (kinds, sub)
    if not bad:
        assert not kinds and sub is None, (kinds, sub)


@pytest.mark.parametrize("w0,bad", [
    (NRZ_W0 | 5, True),                  # tx_pins, d = 5: not owned
    (NRZ_W0 | 1 << 9 | 6 << 3, True),    # diff, n = 6: not owned
    (NRZ_W0 | 1 << 9, True),             # diff, d == n
    (NRZ_W0 | 1 << 9 | 1 << 3, False),   # diff, d 0 and n 1: both owned
    (NRZ_W0 & ~(1 << 20) | 5, False),    # d = 5 without tx_pins: no pin driven
])
def test_a_configuration_on_pins_not_owned_faults_owner(w0, bad):
    kinds, sub = lu_config_case(w0=w0)
    assert ("OWNER" in kinds, sub == 2) == (bad, bad), (kinds, sub)


@pytest.mark.parametrize("addr,lo,status", [
    ("0xF1", "0x11", "POSSIBLE"),     # a word of the block, a new value: not a constant
    ("0xD1", "0x11", "CHECKED"),      # the store's address is bounded outside the block
    ("0xF1", "0x10", "CHECKED"),      # the word's own value: it holds one value all run
])
def test_a_configuration_a_store_may_change_is_a_finding_not_its_image_value(addr, lo, status):
    """A CONFIG block an STT may change is not a constant, and escert does not check it at
    its image value (that certified programs whose stores overwrite the block). The
    tape pass bounds every store's address and every word's values over the run: a store
    that cannot reach the block, or writes the value the word already holds, leaves it
    constant. An invalid image value is still a finding."""
    body = (f" MOVI r1, {lo}\n MOVHI r1, 0x80\n STT r1, r3, {addr}\n ADDT 0xFFFFFF\n GETL r1\n"
            " LDT r0, r3, 0xE0\n LINE r0\n ADDT 0xFFFFFF\n GETL r1\n HALT\n")
    src = LU_PRE.format(w0=NRZ_W0, w1=NRZ_W1, w2=CRC16_W2, send=0x0800) + body
    c = certify(assemble(src))[0]
    assert c.status == status, str(c)
    config = sorted(f.pc for f in c.findings if f.kind == "CONFIG")
    assert config == ([1, 8] if status == "POSSIBLE" else []), str(c)
    assert all("not read as constant" in f.note for f in c.findings), str(c)
    bad = LU_PRE.format(w0=NRZ_W0, w1=7 | 4 << 20, w2=CRC16_W2, send=0x0800) + body
    c = certify(assemble(bad))[0]
    assert c.status == "POSSIBLE" and any(f.kind == "CONFIG" for f in c.findings), str(c)


def lu_switch_case(body):
    """lu_owner_case with a second configuration at 0xF8, the same but without tx_pins
    (it claims no pin; CONFIG word at 0xE4). Returns (escert's OWNER findings' pcs, the
    ISS faults OWNER)."""
    src = (LU_PRE.format(w0=NRZ_W0, w1=NRZ_W1, w2=CRC16_W2, send=0x0800)
           .replace(".tape 0xE0", f".tape 0xF8, {NRZ_W0 & ~(1 << 20):#x}, {NRZ_W1:#x}, "
                    f"{CRC16_W2:#x}\n.tape 0xE4, 0x300000F8\n.tape 0xE0") + body)
    c = certify(assemble(src))[0]
    m = Machine(assemble(src))
    m.run(600, stop_when_idle=False)
    f = m.ff
    return (sorted(x.pc for x in c.findings if x.kind == "OWNER"),
            bool(f.valid and f.cause == ADMIT and f.subcode == 2))


DONE = " ADDT 0xFFFFFF\n GETL r1\n"                  # the running CONFIG has completed


@pytest.mark.parametrize("pad,faults", [(0, True), (1, True), (2, False)])
def test_claimed_pins_follow_the_configuration_in_force(pad, faults):
    """A CONFIG's claim takes over at its completion (E_(c+9)), not its commit: an EMIT on
    pin 0, which the transmit configuration claims, faults while the switch to the
    receive one (no tx_pins, no claim) is still running, and is admitted after it, as
    escert proves from the zone (it once flagged every EMIT on a pin that any CONFIG of
    the context claims)."""
    body = (DONE + " ADDT 100\n LDT r0, r3, 0xE4\n LINE r0\n" + " NOP\n" * pad
            + " EMIT 1, 1, 1\n HALT\n")
    owner, iss = lu_switch_case(body)
    assert (bool(owner), iss) == (faults, faults)
    after = DONE + " LDT r0, r3, 0xE4\n LINE r0\n" + DONE + " ADDT 100\n EMIT 1, 1, 1\n HALT\n"
    assert lu_switch_case(after) == ([], False)


def test_send_needs_tx_pins_in_the_configuration_in_force():
    """SEND checks the configuration in force at its commit: after switching to the receive
    configuration it faults; after switching back, it is admitted."""
    rx = DONE + " LDT r0, r3, 0xE4\n LINE r0\n" + DONE
    tx = " LDT r0, r3, 0xE0\n LINE r0\n" + DONE
    send = " ADDT 300\n LDT r0, r3, 0xE2\n SEND r0\n HALT\n"
    owner, iss = lu_switch_case(rx + send)
    assert owner and iss
    assert lu_switch_case(rx + tx + send) == ([], False)
    assert lu_switch_case(rx + " LDT r0, r3, 0xE0\n LINE r0\n" + send) == ([], False)


@pytest.mark.parametrize("pad,faults", [(0, True), (1, True), (2, False)])
def test_a_send_does_not_wait_for_a_config_that_gives_it_the_pins(pad, faults):
    """While the switch from the receive configuration to the transmit one still runs, the receive one is in force: a SEND
    then faults, before it would wait for the CONFIG as a running job (sec. 6.2 step 3). escert once took it to wait."""
    rx = DONE + " LDT r0, r3, 0xE4\n LINE r0\n" + DONE
    body = rx + " ADDT 300\n LDT r1, r3, 0xE2\n LDT r0, r3, 0xE0\n LINE r0\n" + " NOP\n" * pad + " SEND r1\n HALT\n"
    owner, iss = lu_switch_case(body)
    assert (bool(owner), iss) == (faults, faults)


MON_HEAD = ".entry 0, a\n.entry 1, b\na:\n MOVI r0, 0\n MOVI r1, 0\n"


def test_two_monitor_users_are_flagged_owner_as_the_iss_faults():
    """The bus monitor belongs to the first context whose MON commits (22-BUS-MONITOR): a
    second context's MON faults ADMIT/OWNER. escert flags every context that has a MON
    when more than one has, before the image is ever run."""
    src = MON_HEAD + " MON r0, r1\n HALT\nb:\n MOVI r0, 0\n MOVI r1, 0\n MON r0, r1\n HALT\n"
    certs = certify(assemble(src))
    assert all(any(f.kind == "OWNER" and "bus monitor" in f.note for f in c.findings)
               for c in certs), [str(c) for c in certs]
    assert [c.status for c in certs] == ["POSSIBLE", "POSSIBLE"]
    m = Machine(assemble(src))
    m.run(200, stop_when_idle=False)
    assert m.ff.valid and m.ff.subcode == 2 and m.ff.ctx == 1     # ctx 0's MON commits first


def test_getm_of_a_context_that_never_owns_the_monitor_is_a_note():
    """A context with no MON never owns the monitor, so its GETM 0 to 2 always read 0: a
    note on its certificate, not a finding (the status stays CHECKED). GETM 3 and 4 read
    the line unit and get no note; the owner's own GETM gets none either."""
    src = MON_HEAD + " MON r0, r1\n GETM r2, 0\n HALT\nb:\n GETM r0, 1\n GETM r1, 3\n HALT\n"
    owner, reader = certify(assemble(src))
    assert (owner.status, owner.notes) == ("CHECKED", [])
    assert reader.status == "CHECKED"
    assert len(reader.notes) == 1 and reader.notes[0].startswith("GETM pc ")
    assert "always reads 0" in str(reader)
    m = Machine(assemble(src))
    m.run(200, stop_when_idle=False)
    assert not m.ff.valid


def test_pop_after_rxready_saw_a_word_does_not_wait():
    """v1.6: only the context pops its RX mailbox, so a POP on the path where RXREADY saw a
    word completes at once: the deadline after it keeps its lead. On the empty path, or
    without RXREADY, POP may wait for ever and the deadline is not proven."""
    head = ".entry 0, main\n.own 0, 0\nmain:\n ADDT 64\n EMIT 1, 1, 1\n RXREADY\n"
    tail = "have:\n POP r0\n ADDT 32\n EMIT 1, 0, 1\n HALT\n"
    ok = assemble(head + " JNZ have\n HALT\n" + tail)
    assert [c.status for c in certify(ok)] == ["CHECKED"]
    bad = assemble(head + " JZ have\n HALT\n" + tail)
    assert [c.status for c in certify(bad)] != ["CHECKED"]
    plain = assemble(".entry 0, main\n.own 0, 0\nmain:\n ADDT 64\n EMIT 1, 1, 1\n" + tail[6:])
    assert [c.status for c in certify(plain)] != ["CHECKED"]


# ----------------------------------------------------------------------------- pair mode (v1.7)


def _paired(image):
    """Pair every enabled context whose partner (k ^ 2) is off."""
    en = image.ctx_enable
    image.ctx_pair = [bool(en[k]) and not en[k ^ 2] for k in range(4)]
    return image


@pytest.mark.parametrize("fw", sorted(SHIPPED))
def test_pair_shipped_firmware_is_certified_and_telemetry_agrees(fw):
    image = _paired(assemble_file(FW / fw))
    assert any(image.ctx_pair), "no context has a free partner slot"
    certs = certify(image)
    board_f, pushes, ticks, _ = SHIPPED[fw]
    m = Machine(image, board=board_f())
    Pusher(pushes).drive(m, ticks)
    for c in certs:
        assert c.status == "CHECKED", str(c)
        assert c.min_lead >= 1
        assert m.ctx[c.ctx].min_lead >= c.min_lead, (str(c), m.ctx[c.ctx].min_lead)


def test_pair_bounds_on_straight_line_code():
    """Paired, a context commits every 2 ticks from cycle min(k, k ^ 2) + 3, and the
    instruction after an LDT 4 ticks later: exact bounds. A WAITT that waits retries every
    4 ticks from its first try, paired or not (its early fetch of pc + 1 is discarded);
    escert keeps the whole window tmr .. tmr + 3, so its bound there is below the measured
    lead by up to 3."""
    progs = {
        "plain": " ADDT 40\n NOP\n EMIT 1, 1, 1\n HALT\n",
        "ldt": " ADDT 40\n LDT r0, r3, 0\n EMIT 1, 1, 1\n HALT\n",
        "waitt": " ADDT 41\n WAITT\n ADDT 20\n EMIT 1, 1, 1\n HALT\n",
    }
    # context 2: first commit at tick 5, or 3 paired (slot 0 comes first)
    # name -> ((bound, measured) unpaired, (bound, measured) paired)
    want = {"plain": ((40 - 13, 40 - 13), (40 - 7, 40 - 7)),
            "ldt": ((40 - 13, 40 - 13), (40 - 9, 40 - 9)),
            "waitt": ((61 - 52, 61 - 49), (61 - 48, 61 - 45))}
    for name, body in progs.items():
        src = f".entry 2, s\n.own 0, 2\ns:\n{body}"
        for pair, (bound, lead) in zip((False, True), want[name]):
            image = assemble((".pair 2\n" if pair else "") + src)
            c = certify(image)[0]
            m = Machine(image)
            m.run(400)
            got = (c.status, c.min_lead, m.ctx[2].min_lead)
            assert got == ("CHECKED", bound, lead), (name, pair, str(c), got)


def test_pair_needs_a_free_partner_slot():
    with pytest.raises(AsmError, match="is enabled"):
        assemble(".entry 0, s\n.entry 2, s\n.pair 0\ns: HALT\n")


def test_pair_random_programs_checked_implies_no_admit_fault():
    proved_contexts = 0
    for seed in range(1, SEEDS + 1):
        try:
            image = _paired(assemble(gen_program(seed)))
        except AsmError:
            continue
        certs = [c for c in certify(image) if c.status == "CHECKED" and c.events]
        if not certs or not any(image.ctx_pair):
            continue
        m = FaultLog(image, board=make_board(seed))    # every fault, not only the first
        m.run(4000)
        for c in certs:
            proved_contexts += image.ctx_pair[c.ctx]
            assert not m.admit_faults(c.ctx), (seed, str(c), m.admit_faults(c.ctx))
            if m.ctx[c.ctx].min_lead != 0xFFFF:
                assert m.ctx[c.ctx].min_lead >= c.min_lead, (seed, str(c), m.ctx[c.ctx].min_lead)
    assert proved_contexts > 20, proved_contexts


_NEG = (".entry 0, main\nmain:\n    RDTIME r0\n    RDTIME r1\n    SUB   r0, r1\n"
        "    MOVI  r2, 0xFFFC\n    MOVHI r2, 0xFFFF\n    CMP   r0, r2\n")


@pytest.mark.parametrize("tail, faults", [("    JZ    ok\n    .word 0\nok: HALT\n", False),
                                          ("    JZ    bad\n    HALT\nbad: .word 0\n", True)])
def test_a_negative_time_difference_compares_as_its_32_bit_value(tail, faults):
    """SUB of two times one slot apart gives -4, which the register holds as 0xFFFFFFFC: a CMP
    with that constant sets Z. escert follows the branch the chip takes (it once compared -4
    with 0xFFFFFFFC as numbers, followed the other branch, and certified a program that
    faults)."""
    image = assemble(_NEG + tail)
    m = Machine(image, record=False)
    m.run(200)
    assert m.ff.valid == faults
    [c] = certify(image)
    assert (c.status == "CHECKED") != faults, str(c)


def _line_block():
    """A valid line unit configuration (ws2812_lu's), five words."""
    ws = assemble_file(FW / "ws2812_lu.asm")
    return [ws.tape[ws.symbols["TB"] + i] for i in range(5)]


def test_an_unbounded_time_difference_as_a_line_operand_is_unknown():
    """A difference with no upper bound (a POP between the two RDTIMEs) is not a constant:
    a LINE given it is a LINE of an unknown operation (it once stopped escert with an
    OverflowError)."""
    src = (f".tape 0x10, {', '.join(hex(w) for w in _line_block())}\n.own 0, 0\n"
           ".entry 0, main\nmain:\n    MOVI  r2, 0x10\n    MOVHI r2, 0x3000\n    LINE  r2\n"
           "    RDTIME r0\n    POP   r3\n    RDTIME r1\n    SUB   r1, r0\n    LINE  r1\n    HALT\n")
    [c] = certify(assemble(src))
    kinds = [f.kind for f in c.findings]
    assert c.status == "POSSIBLE" and kinds[0] == "LINE" and "TAPE" in kinds, str(c)


def test_a_line_operation_not_known_is_flagged_as_such():
    """A LINE whose operation the host gives may be an illegal one, OFF or a CONFIG: escert
    says so at the LINE (3.4.1), not only through the TAPE check that every word may be a
    receive buffer. The ISS faults ILLEGAL on operation 15."""
    src = (f".tape 0x10, {', '.join(hex(w) for w in _line_block())}\n.own 0, 0\n"
           ".entry 0, main\nmain:\n    MOVI  r2, 0x10\n    MOVHI r2, 0x3000\n    LINE  r2\n"
           "    ADDT  0xFFFFFF\n    GETL  r1\n    POP   r2\n    LINE  r2\n    HALT\n")
    [c] = certify(assemble(src))
    assert c.status == "POSSIBLE" and any(f.kind == "LINE" and f.pc == 6 for f in c.findings), str(c)


def test_a_receive_of_unknown_buffer_covers_early_constant_blocks():
    """With const_tape empty (a store to an unknown address), a CONFIG block before that store
    is read as constant; a LINE whose operand the host gives may be a RECV into it, so the
    certificate flags it, as it does when const_tape holds the block."""
    src = (f".tape 0x10, {', '.join(hex(w) for w in _line_block())}\n.own 0, 0\n"
           ".entry 0, main\nmain:\n    MOVI  r2, 0x10\n    MOVHI r2, 0x3000\n    LINE  r2\n"
           + "    NOP\n" * 6 +
           "    POP   r1\n    LINE  r1\n    LINE  r2\n    MOVI  r0, 0\n    POP   r3\n"
           "    STT   r0, r3, 0\n    HALT\n")
    [c] = certify(assemble(src))
    assert c.status == "POSSIBLE" and any(f.kind == "TAPE" for f in c.findings), str(c)


def test_emitx_shifts_sh_for_the_tape_values():
    """EMITX shifts sh on COMPLETE (sec. 7.6), so a value stored with STSH after it is the
    shifted one: the tape values must hold what the ISS stores, and the word is not constant
    (until 3.4.1 they had no EMITX case and called word 0x10 constant 5)."""
    from escert import const_tape, tape_values
    for d, stored in (("LSB", 2), ("MSB", 10)):
        src = (".tape 0x10, 5\n.own 0, 0\n.entry 0, s\ns:  MOVI  r0, 5\n    LDSH  r0\n"
               f"    ADDT  100\n    EMITX 0x01, {d}, 0x01\n    STSH  r1\n    STT   r1, r2, 0x10\n"
               "    HALT\n")
        image = assemble(src)
        m = Machine(image, record=False)
        m.run(2000, stop_when_idle=False)
        assert m.tape[0x10] == stored
        T, _ = tape_values(image)
        assert any(a <= stored <= b for a, b in T[0x10]) and 0x10 not in const_tape(image), T[0x10]


def test_z_after_rxready_then_getm_is_getm_s():
    """GETM writes Z (sec. 7.8), so after RXREADY; GETM a branch on Z says nothing about the
    RX mailbox. Here the monitor's count makes Z = 0 with the mailbox empty: the POP waits for
    the host and the EMIT after it is late. escert once took Z for RXREADY's, let the POP
    through without waiting and certified the program."""
    src = (".own 0, 0\n.entry 0, main\nmain:\n    MOVI  r0, 0\n    MOVHI r0, 0x8100\n"
           "    MOVI  r1, 2\n    MON   r0, r1\n    RDTIME r2\n    SETT  r2\n    ADDT  20\n"
           "    EMIT  1, 0, 1\n    WAITT\n    ADDT  40\n    WAITT\n    RXREADY\n    GETM  r3, 0\n"
           "    JNZ   got\n    HALT\ngot:\n    RDTIME r2\n    SETT  r2\n    ADDT  40\n    POP   r3\n"
           "    EMIT  1, 1, 1\n    HALT\n")
    image = assemble(src)
    m = Machine(image, record=False)
    m.run(1000, stop_when_idle=False)
    m.host_rx_push(0, 7)
    m.run(200, stop_when_idle=False)
    assert m.ff.valid and m.ff.cause == ADMIT
    [c] = certify(image)
    assert c.status == "POSSIBLE" and c.findings[0].kind == "PAST", str(c)


def test_rxready_s_z_after_a_pop_says_nothing_of_the_mailbox():
    """POP leaves Z alone, so after RXREADY; POP the branch still sees RXREADY's answer, but
    that described the mailbox before the POP took its word: the next POP may wait for the
    host. escert once let it through without waiting and certified the program."""
    src = (".own 0, 0\n.entry 0, main\nmain:\n    RXREADY\n    POP   r0\n    JNZ   two\n"
           "    HALT\ntwo:\n    RDTIME r2\n    SETT  r2\n    ADDT  40\n    POP   r1\n"
           "    EMIT  1, 1, 1\n    HALT\n")
    image = assemble(src)
    m = Machine(image, record=False)
    m.host_rx_push(0, 1)
    m.run(1000, stop_when_idle=False)
    m.host_rx_push(0, 2)
    m.run(200, stop_when_idle=False)
    assert m.ff.valid and m.ff.cause == ADMIT
    [c] = certify(image)
    assert c.status == "POSSIBLE" and c.findings[0].kind == "PAST", str(c)


# --------------------------------------------------------------------------- 23 December 2026: ten
# programs escert certified and the chip faults, found by review. Each runs into its fault here, and
# must not be CHECKED. test/cosim/escdiff_gen.py's gen_lux draws programs of the same kinds.

HALF = 1 << 31
OWN2 = ".entry 0, main\n.own 0, 0\n.own 1, 0\n"


def li(r, v):
    return f" MOVI r{r}, {v & 0xFFFF}\n MOVHI r{r}, {v >> 16 & 0xFFFF}\n"


# 0xF0: a plain transmit configuration on pin 0; 0xE0: the same with ext; 0xE8: two cells, no decoder
PLAIN = 0 | 1 << 20 | 1 << 11 | 1 << 18, 16 | 8 << 20, 0
BLOCKS = (f".tape 0xF0, {PLAIN[0]}, {PLAIN[1]}, 0\n.tape 0xE0, {PLAIN[0]}, {PLAIN[1]}, {1 << 25}, {1 << 11}, 0\n"
          f".tape 0xE8, {1 << 6 | 1 << 11}, {PLAIN[1]}, {1 << 25}, 1, 0\n")
LUX = OWN2 + BLOCKS
CONFIG, EXT, REFUSES = li(0, 3 << 28 | 0xF0), li(3, 3 << 28 | 0xE0), li(3, 3 << 28 | 0xE8)

UNSOUND = {
    # an extended CONFIG reads four more words, so an LDT behind it waits 16 ticks, not 8
    "LDT behind an extended CONFIG": LUX + "main:\n" + EXT + " LINE r3\n GETL r1\n ADDT 100\n WAITT\n RDTIME r2\n"
        " SETT r2\n LINE r3\n LDT r1, r0, 0\n ADDT 28\n EMIT 2, 2, 2\n HALT\n",
    # a CRC job cut short by OFF records no end: GETL returns the CONFIG's
    "GETL after an OFF": LUX + "main:\n" + CONFIG + " LINE r0\n ADDT 0xFFFFFF\n GETL r1\n" + li(2, 2 << 28 | 200 << 8)
        + li(3, 0) + " LINE r2\n LINE r3\n GETL r1\n ADDT 24\n EMIT 2, 2, 2\n HALT\n",
    # tmr 2^31 or more ahead: reached() takes it as passed, and WAITT does not wait
    "WAITT on a timer 2^31 ahead": OWN2 + "main:\n RDTIME r0\n SETT r0\n" + li(1, 0x7FFFFFFF)
        + " ADDTR r1\n ADDT 1000\n WAITT\n ADDT 100\n EMIT 1, 1, 1\n HALT\n",
    "130 long ADDTs": OWN2 + "main:\n ADDT 0xFFFFFF\n EMIT 1, 1, 1\n" + " ADDT 0xFFFFFF\n" * 130
        + " WAITT\n RDTIME r2\n ADDI r2, 50\n SETT r2\n EMIT 1, 0, 1\n HALT\n",
    # a paired context's slot between two CONFIG reads: its LDT does not wait for the end
    "a paired LDT in a CONFIG": ".pair 0\n" + LUX + "main:\n" + li(1, 1 << 28 | 0x120) + CONFIG
        + " LINE r0\n LDT r2, r3, 0x30\n LINE r1\n HALT\n",
    # lr is 0 at a start: a RET with no CALL runs address 0, where a second context's MON is
    "RET with no CALL": ".entry 0, a\n.entry 1, b\n.org 0\n MON r0, r1\n HALT\na: RET\nb:"
        + " NOP\n" * 4 + " MON r0, r1\n HALT\n",
    # a RECV that the coding refuses ends at its own commit tick, not later
    "a refused RECV": LUX + "main:\n" + REFUSES + " LINE r3\n ADDT 400\n GETL r1\n" + li(2, 1 << 28 | 0x20)
        + " RDTIME r0\n SETT r0\n ADDT 70\n EMIT 2, 2, 2\n LINE r2\n ADDT 400\n GETL r1\n ADDT 54\n"
        " EMIT 2, 0, 2\n HALT\n",
}


@pytest.mark.parametrize("case", UNSOUND)
def test_a_program_that_faults_is_not_checked(case):
    image = assemble(UNSOUND[case])
    m = Machine(image, board=lambda t, o, e: 0xFF)
    m.run(3000, stop_when_idle=False)
    assert m.ff.valid, "this program is here because it faults"
    certs = certify(image)
    assert any(c.status != "CHECKED" for c in certs), [str(c) for c in certs]


def after_idle(src, ticks, word=1):
    """Run to the program's POP, let `ticks` pass there, give it a word and run on. A wait for a
    tick far ahead is skipped the same way."""
    m = Machine(assemble(src), board=lambda t, o, e: 0)

    def skip(d):
        for x in m.ctx:                                  # (the wait's attempts see the timer pass)
            x.passed = x.passed or (x.tmr - m.now) & 0xFFFFFFFF < d
        m.now += d & ~3
        for x in m.ctx:
            for f in x.inflight:
                f.commit_tick += d & ~3
    m.run(400, stop_when_idle=False)
    skip(ticks)
    m.host_rx_push(0, word)
    m.run(200, stop_when_idle=False)
    left = (m.ctx[0].tmr - m.now) & 0xFFFFFFFF
    if not m.ff.valid and m.ctx[0].state == 1 and left < HALF:
        skip(left - 40)
        m.run(400, stop_when_idle=False)
    return m


STALE = OWN2 + "main:\n ADDT 100\n WAITT\n POP r0\n RDTIME r1\n{} SETT r1\n ADDT 60\n EMIT 1, 1, 1\n HALT\n"


@pytest.mark.parametrize("src, ticks, fault", [
    # 43 s in a POP at 50 MHz: by a 32-bit difference the timer of before is "ahead" again, and
    # until version 3.4.1 the wait really waited, so the RDTIME was old. The timer-passed flag
    # (docs/11, 7.3) keeps it passed.
    (STALE.format(" WAITT\n"), HALF + 2000, False),
    (STALE.format(" WAITP 2, 2\n"), HALF + 2000, False),
    (STALE.format(""), HALF + 2000, False),
    # but a register from before the POP is only a 32-bit value: as a new timer it is ahead
    (OWN2 + "main:\n RDTIME r1\n POP r0\n RDTIME r2\n SETT r1\n WAITT\n SETT r2\n ADDT 60\n"
     " EMIT 1, 1, 1\n HALT\n", HALF + 2000, True),
    # a small step from the timer itself keeps it passed, so this wait does not wait
    (OWN2 + "main:\n RDTIME r1\n SETT r1\n POP r0\n RDTIME r2\n ADDT 100\n WAITT\n SETT r2\n ADDT 160\n"
     " EMIT 1, 1, 1\n HALT\n", HALF + 2000, False),
    # but for one that passed 2^32 ticks ago, which looks like one that has just passed: the
    # wait then lasts up to the step, which the bound must allow for
    (OWN2 + "main:\n RDTIME r1\n SETT r1\n POP r0\n RDTIME r2\n ADDT 100\n WAITT\n SETT r2\n ADDT 60\n"
     " EMIT 1, 1, 1\n HALT\n", 2 * HALF - 396, True),
])
def test_a_host_that_is_silent_for_2_31_ticks(src, ticks, fault):
    assert not after_idle(src, 4000).ff.valid                     # an ordinary pause is harmless
    assert bool(after_idle(src, ticks).ff.valid) == fault
    assert (certify(assemble(src))[0].status == "CHECKED") == (not fault)


def test_a_block_a_store_may_change_is_not_read_as_constant_in_any_page():
    """The check for stores decoded page 0 for a context of another page."""
    program = (".entry 1, main\n.own 0, 1\n" + BLOCKS + "main:\n" + CONFIG + " LINE r0\n ADDT 0xFFFFFF\n GETL r1\n"
               " POP r1\n POP r2\n STT r2, r1, 0\n JMP main\n")
    alone = assemble(program)
    both = paged({0: assemble(".entry 0, main\nmain: JMP main\n"), 1: alone})
    for image in (alone, both):
        assert [c.status for c in certify(image) if c.ctx == 1] == ["POSSIBLE"]
    m = Machine(both, board=lambda t, o, e: 0xFF)
    m.run(400, stop_when_idle=False)
    for word in (0xF1, 0):                                        # W1 = 0: no bit period
        m.host_rx_push(1, word)
        m.run(400, stop_when_idle=False)
    assert m.ff.valid and m.ff.ctx == 1


def test_the_state_limits_do_not_forget_that_a_pop_may_wait(monkeypatch):
    """Past the limits states merge: one that knows of a waiting word covered one that does not."""
    import escert
    src = OWN2 + ("main:\n RXREADY\n JZ a\n RDTIME r0\n SETT r0\n ADDT 60\n JMP b\na: RDTIME r0\n SETT r0\n"
                  " ADDT 60\n NOP\nb: POP r1\n EMIT 1, 1, 1\n HALT\n")
    for limit in (escert.MAX_KEYS_PER_PC, 0):
        monkeypatch.setattr(escert, "MAX_KEYS_PER_PC", limit)
        monkeypatch.setattr(escert, "MAX_KEYS_LC", limit)
        assert certify(assemble(src))[0].status == "POSSIBLE"


def test_a_send_after_a_cancelled_one_keeps_its_own_deadline():
    """OFF leaves the LINE entry of a queued SEND in the FIFO. Until 3.4.1 it started the next
    packet, 1,000 ticks early here, with no fault and a CHECKED certificate."""
    packet = " LINE r0\n NOP\n NOP\n ADDT 1000\n SEND r2\n"
    src = (LUX + ".tape 0x10, 0x0F\nmain:\n" + li(2, 0x800 | 0x10) + li(3, 0) + CONFIG + packet + " LINE r3\n" + packet
           + "end: JMP end\n")
    image, starts = assemble(src), []

    def board(t, out, oe):
        starts.append((oe & 1, out & 1))
        return 0xFF
    m = Machine(image, board=board)
    m.run(4000, stop_when_idle=False)
    first_low = next(t for t, (oe, v) in enumerate(starts) if oe and not v)
    assert not m.ff.valid and first_low > 2000, first_low
    assert certify(image)[0].status == "CHECKED"


def test_witness_reads_the_mailbox_and_sees_every_context():
    """A program that faults only after its third PUSH, and two contexts that both fault: the
    search found neither the first (no host read its mailbox) nor the second context's fault
    (the chip records one)."""
    late = (" RDTIME r0\n SETT r0\n ADDT 60\n PUSH r0\n PUSH r0\n PUSH r0\n EMIT {0}, {0}, {0}\n HALT\n")
    [one] = certify(assemble(OWN2 + "main:\n" + late.format(1)), witness_trials=10)
    assert one.status == "REFUTED" and one.witness["pc"] == 6
    two = certify(assemble(".entry 0, a\n.entry 1, b\n.own 0, 0\n.own 1, 1\na:\n ADDT 2\n EMIT 1, 1, 1\n HALT\n"
                           "b:\n ADDT 2\n EMIT 2, 2, 2\n HALT\n"), witness_trials=4)
    assert [c.status for c in two] == ["REFUTED", "REFUTED"]


def test_the_state_limit_is_reported_alone_and_the_tape_cache_is_bounded():
    import escert
    image = assemble_file(FW / "can_rx.asm")
    ctx = image.ctx_enable.index(True)
    limited = escert.analyse(image, ctx, max_states=20)
    assert {f.kind for f in limited.findings} == {"UNBOUNDED"}      # not INCOMPLETE as well
    for i in range(escert.TAPE_CACHE_MAX + 5):
        escert.tape_values(assemble(f".entry 0, main\n.tape 0, {i}\nmain: HALT\n"))
    assert len(escert._TAPE_CACHE) <= escert.TAPE_CACHE_MAX
