"""ISS <-> RTL lock-step comparison (docs/04-VERIFICATION.md, docs/11-SEMANTICS.md §10).

For each program: assemble once, run the Python ISS and the RTL with the same board
model, then compare every commit record, the pin outputs of every run cycle, and the
full final state through the dbg_sel read map. Any difference fails the test with the
first diverging record and its disassembly.

Environment: COSIM_SEEDS (default 200), COSIM_SEED0 (default 1), COSIM_MAX_TICKS,
COSIM_FIRMWARE (restrict the bus-model test to the named firmware), COSIM_HOST_SEEDS
(default 60: random programs with host tape reads and acknowledgements during the run),
COSIM_CORNER_SEEDS (default 0: off) and COSIM_CORNER_SEED0 (default progen.CORNER_SEED0),
the corner-biased programs (corner coverage, 3.4).
"""

from __future__ import annotations

from dataclasses import replace
import copy
import gzip
import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from escasm import AsmError, assemble, disassemble, paged
from esciss import Machine
from esciss.machine import OP_STT, no_board_b

from escmodels import Board, HostScript
from escmodels import usb
from fw_cases import FIRMWARE_CASES, fw_image
import metagen
from progen import (CORNER_SEED0, corner_case, gen_lu_program, gen_program, loopback_board, lu_board,
                    lu_board_b, make_board, make_board_b, make_host)

REPO = Path(__file__).resolve().parents[2]
MAX_TICKS = int(os.environ.get("COSIM_MAX_TICKS", "4000"))


def set_now(core, v: int) -> None:
    """Move the tick counter: its low four bits and the bank of the rest (g_now, clocked when they turn over)."""
    core.now_lo.value, core.g_now.q.value = v & 15, v >> 4 & 0xFFFFFFF


def random_image(seed: int):
    """progen's program for `seed`, assembled; None if it is longer than the 256-word store
    (the generator does not trim: 6 of seeds 1-3000), which the caller skips. Any other
    refusal is a generator or assembler regression and fails the test, so it cannot pass by
    comparing fewer programs. (Until 3.4.1 every refusal was skipped, and 34 of seeds 1-1000,
    whose random tape block overlapped the line unit's configuration, never ran.)"""
    try:
        return assemble(gen_program(seed))
    except AsmError as e:
        if "program exceeds" in str(e):
            return None
        raise AssertionError(f"seed {seed}: the generated program does not assemble: {e}") from e


def skip_floor(skipped: int, seeds: int) -> None:
    """At most one seed in 50 may be skipped as too long; three in a small share (about one in 200 is,
    so two among 75 is chance)."""
    assert skipped <= max(3, seeds // 50), \
        f"{skipped} of {seeds} generated programs longer than the store: the generator has changed"


POST_KEYS =["r0", "r1", "r2", "r3", "r4", "r5", "sh", "lc", "tmr", "z", "c", "pc"]


async def reset_and_load(dut, image):
    dut.rst_n.value = 0
    for sig in ("start", "stop", "load_we", "load_space", "load_addr", "load_data", "uio_in",
                "mbx_rx_push", "mbx_rx_data", "mbx_tx_pop", "dbg_sel_ctx", "dbg_sel", "irq_clear",
                "ctx_enable", "entry_pcs", "pin_owned", "pin_owner", "pin_od", "ctx_bank", "ctx_pair",
                "ctx_page", "ctx_span", "ctx_under", "ib_in", "pin_h", "hrd_req", "hrd_addr", "tape_ack",
                "tape_ack_v"):
        getattr(dut, sig).value = 0
    for _ in range(4):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    for space, words in ((0, image.words), (1, image.tape)):   # program, then tape (v1.1)
        for addr, word in enumerate(words):
            await FallingEdge(dut.clk)
            dut.load_we.value = 1
            dut.load_space.value = space
            dut.load_addr.value = addr
            dut.load_data.value = word
    await FallingEdge(dut.clk)
    dut.load_we.value = 0
    dut.load_space.value = 0
    dut.ctx_enable.value = image.ctx_enable_mask
    dut.entry_pcs.value = image.entry_pcs_packed
    dut.pin_owned.value = image.pin_owned_mask
    dut.pin_owner.value = image.pin_owner_packed
    dut.pin_od.value = image.pin_od_mask
    dut.ctx_bank.value = image.ctx_bank_mask
    dut.ctx_pair.value = image.ctx_pair_mask
    dut.ctx_page.value = image.ctx_page_packed if len(image.words) == 1024 else 0   # v2
    dut.ctx_span.value = getattr(image, "ctx_span_mask", 0)                          # 3.1
    dut.ctx_under.value = getattr(image, "ctx_under_mask", 0)                        # 4.0
    for _ in range(4):  # uio_in = 0 so both synchroniser stages are 0 at start
        await FallingEdge(dut.clk)


class TapeHost:
    """v1.3 host side of the tape during a run (docs/12-HOST-PROTOCOL.md). Makes the same
    decisions on the ISS and on the RTL (one instance each):

    - `reads` (t, addr): RTL-only reads, each fetched in the first free cycle at or after
      t; every word is checked against the ISS's tape at the grant cycle (tape_at).
    - `acks` (t, rptr): TAPE_ACK during cycle t, i.e. at edge E_t, on both models.
    - `stream` (base, lim, poll, delay): a streaming host. Every `poll` cycles it reads
      the capture status (sel 17), reads the words from its rptr up to ptr and
      acknowledges them `delay` cycles later. `received` collects the words in order.
    """

    def __init__(self, reads=(), acks=(), stream=None):
        self.queue = [(t, a, False) for t, a in sorted(reads)]
        self.acks = dict(acks)
        self.stream = stream
        self.rptr = stream[0] if stream else 0
        self.received: list[int] = []
        self.reads: list[tuple[int, int, int]] = []      # RTL: (grant cycle, addr, word)
        self.late: list[int] = []                        # RTL: acks sent before reads done
        self._cur = None
        self._due = None

    def _poll(self, t, status):
        if not self.stream or t <= 0 or t % self.stream[2]:
            return []
        base, lim, _, delay = self.stream
        ptr, a, addrs = status & 0xFF, self.rptr, []
        while a != ptr and len(addrs) < 256:     # bounded: a broken ptr must not hang
            addrs.append(a)
            a = (a + 1) & 0xFF
            if a == lim:
                a = base
        if addrs:
            self.acks[t + delay] = ptr
            self.rptr = ptr
        return addrs

    def iss_cycle(self, m: Machine, t: int) -> None:
        for a in self._poll(t, m.dbg_read(0, 17)):
            self.received.append(m.tape[a])          # unread words cannot change
        if t in self.acks:
            m.host_tape_ack(self.acks.pop(t))

    async def rtl_cycle(self, dut, t: int) -> None:
        if self._due is not None:                    # granted last cycle: data now
            tg, a, mine = self._due
            w = int(dut.tape_rdata.value)
            self.reads.append((tg, a, w))
            if mine:
                self.received.append(w)
            self._due = None
        if self.stream:
            dut.dbg_sel_ctx.value = 0
            dut.dbg_sel.value = 17
            await Timer(1, unit="ps")
            self.queue += [(t, a, True) for a in self._poll(t, int(dut.dbg_rdata.value))]
        ack = self.acks.pop(t, None)
        if ack is not None and (any(q[2] for q in self.queue) or
                                (self._cur and self._cur[1]) or (self._due and self._due[2])):
            self.late.append(t)
        dut.tape_ack.value = int(ack is not None)
        dut.tape_ack_v.value = ack or 0
        if self._cur is None and self.queue and self.queue[0][0] <= t:
            _, a, mine = self.queue.pop(0)
            self._cur = (a, mine)
        dut.hrd_req.value = int(self._cur is not None)
        dut.hrd_addr.value = self._cur[0] if self._cur else 0
        await Timer(1, unit="ps")
        if self._cur is not None and int(dut.hrd_gnt.value):
            self._due = (t, *self._cur)
            self._cur = None

    def check_reads(self, m: Machine) -> list[str]:
        bad = [(tg, a, w, m.tape_at(tg, a)) for tg, a, w in self.reads if w != m.tape_at(tg, a)]
        errs = [f"host read at t={tg} addr {a}: RTL 0x{w:08x} ISS 0x{x:08x}" for tg, a, w, x in bad]
        if self.late:
            errs.append(f"TAPE_ACK before its reads finished at {self.late[:5]}")
        return errs


async def run_rtl(dut, image, board, n_cycles, host=None, board_b=no_board_b, tape_host=None,
                  reload=None, half=None, events=None, settle=0):
    """Returns (commits, commits<n, pins, final) using the RTL. Cycle numbering per §2.
    `host` (an escmodels.HostScript, never attached to a machine) gives the mailbox
    schedule; pops are recorded into host.received like the ISS run does. `tape_host`
    (a TapeHost) reads the tape and acknowledges records during the run (v1.3). `events`
    (a progen.HostEvents, v3.4 K) drives stop, irq_clear, TAPE_ACK and TX pops; `settle`
    more cycles run before the final reads (after a stop: the staged records drain)."""
    await reset_and_load(dut, image)
    pushes = sorted(host.pushes) if host else []
    # Falling edge of cycle -1: assert start, sampled at E_-1.
    dut.start.value = 1
    # v3: pin_h, the falling-edge sample the top level makes (project.v), as the ISS's
    # Machine.half gives it; `before` is the inputs of the previous cycle (0 before start)
    before = (board(-1, 0, 0) & 0xFF) | (board_b(-1, 0) & 0x1F) << 8   # each board once
    dut.uio_in.value = before & 0xFF
    dut.ib_in.value = before >> 8
    dut.pin_h.value = half(-1, 0, before) & 0x1FFF if half else 0
    commits, pins, push_data = [], [], 0
    for t in range(n_cycles + 1):
        await FallingEdge(dut.clk)  # mid-cycle t: registered outputs are stable
        dut.start.value = 0
        # host side of the mailboxes: strobes during cycle t take effect at E_t, so only in
        # the n_cycles cycles the ISS ran (cycle n_cycles is sampled, its edge is not run)
        push_mask, pop_mask = 0, 0
        while pushes and pushes[0][0] <= t < n_cycles:
            _, ctx, word = pushes.pop(0)
            push_mask |= 1 << ctx                          # a context's word holds until its next (docs/11 9.1)
            push_data = push_data & ~(0xFFFFFFFF << (32 * ctx)) | (word & 0xFFFFFFFF) << (32 * ctx)
        if host and host.drain and t < n_cycles and t % host.poll == 0:
            empty = int(dut.mbx_tx_empty.value)
            data = int(dut.mbx_tx_data.value)
            for k in host.drain:
                if not (empty >> k) & 1:
                    host.received[k].append((data >> (32 * k)) & 0xFFFFFFFF)
                    pop_mask |= 1 << k
        dut.mbx_rx_push.value = push_mask
        dut.mbx_rx_data.value = push_data
        dut.mbx_tx_pop.value = pop_mask
        if reload is not None:
            reload.rtl_cycle(dut, t, n_cycles)
        if tape_host is not None:
            if t < n_cycles:
                await tape_host.rtl_cycle(dut, t)
            else:
                dut.hrd_req.value = 0
                dut.tape_ack.value = 0
        if events is not None:
            events.rtl_cycle(dut, t, n_cycles)
        out, oe, ob = int(dut.uio_out.value), int(dut.uio_oe.value), int(dut.ob_out.value)
        if t < n_cycles:
            pins.append({"t": t, "uio_out": out, "uio_oe": oe, "ob": ob})
        if int(dut.dbg_commit_valid.value):
            post = {k: int(getattr(dut, f"dbg_post_{k}").value) for k in POST_KEYS}
            commits.append({
                "t": t - 1, "ctx": int(dut.dbg_commit_ctx.value),
                "pc": int(dut.dbg_commit_pc.value), "insn": int(dut.dbg_commit_insn.value),
                "outcome": "CWF?"[int(dut.dbg_commit_outcome.value)], "post": post,
            })
        cur = (board(t, out, oe) & 0xFF) | (board_b(t, ob) & 0x1F) << 8
        dut.uio_in.value = cur & 0xFF
        dut.ib_in.value = cur >> 8
        dut.pin_h.value = half(t, before, cur) & 0x1FFF if half else before
        before = cur
    if settle:                                    # the first stopped cycle: only a staged record's drain takes the tape (6.5)
        busy, drain = int(dut.tape_busy.value), int(dut.u_core.cap_drain.value)
        assert busy == drain, f"the tape port is held after the stop at {n_cycles - 1}"
    for _ in range(settle):
        await FallingEdge(dut.clk)
    # Now in cycle n_cycles: state after E_(n_cycles-1).
    # Selects 0-8 come from the contexts themselves: the debug port shows them as of each
    # context's last commit slot (D-41), which the core unit tests check.
    final = {}
    for ctx in range(4):
        c = dut.u_core.g_ctx[ctx].u_ctx
        regs = {k: int(getattr(c, k).value) for k in
                ("o_r0", "o_r1", "o_r2", "o_r3", "o_r4", "o_r5", "o_sh", "o_lc", "o_tmr", "o_lr", "o_pc",
                 "o_state", "o_z", "o_c", "o_ish")}
        for i, sel in enumerate((0, 1, 2, 3, 11, 12)):         # r4 and r5 are selects 11 and 12
            final[(ctx, sel)] = regs[f"o_r{i}"]
        # An LDT committed in the last slot has its data on tape_rdata now and lands in the
        # register at the next edge (ld_v; dbg_post forwards it the same way): take it from
        # there, as the ISS has it. Seen first in v3 (lu seed 25, an LDT at t = n_cycles - 1).
        u = dut.u_core
        if int(u.ld_v.value) and int(u.ld_ctx.value) == ctx:
            final[(ctx, (0, 1, 2, 3, 11, 12)[int(u.ld_rd.value)])] = int(u.tape_rdata.value)
        final[(ctx, 4)], final[(ctx, 5)], final[(ctx, 6)] = regs["o_sh"], regs["o_lc"], regs["o_tmr"]
        # sel 7 as the core packs it (3.1: PC[8] in bit 24, lr[8] in bit 25)
        lr, pc = regs["o_lr"], regs["o_pc"]
        final[(ctx, 7)] = ((lr >> 8 << 25) | (pc >> 8 << 24) | ((lr & 0xFF) << 16)
                           | ((pc & 0xFF) << 8) | (regs["o_state"] << 2)
                           | (regs["o_z"] << 1) | regs["o_c"])
        final[(ctx, 8)] = regs["o_ish"]
        for sel in (9, 10, 13):
            dut.dbg_sel_ctx.value = ctx
            dut.dbg_sel.value = sel
            await Timer(1, unit="ps")
            final[(ctx, sel)] = int(dut.dbg_rdata.value)
    dut.dbg_sel_ctx.value = 0
    for sel in (14, 15, 16, 17, 18, 19):          # 16-19: digest + capture (v1.1)
        dut.dbg_sel.value = sel
        await Timer(1, unit="ps")
        final[(0, sel)] = int(dut.dbg_rdata.value)
    for ctx in range(4):                          # 20 rptr (v1.3); 21-31 read 0
        for sel in range(20, 32):
            dut.dbg_sel_ctx.value = ctx
            dut.dbg_sel.value = sel
            await Timer(1, unit="ps")
            final[(ctx, sel)] = int(dut.dbg_rdata.value)
    mem = dut.u_tape.sram.i_SRAM_1P_behavioral_bm_bist.memory
    for a in range(256):
        final[("tape", a)] = int(mem[a].value)
    return commits, [c for c in commits if c["t"] < n_cycles], pins, final


def iss_final(m: Machine) -> dict:
    f = {(ctx, sel): m.dbg_read(ctx, sel) for ctx in range(4) for sel in range(14)}
    for sel in (14, 15, 16, 17, 18, 19):
        f[(0, sel)] = m.dbg_read(0, sel)
    f.update({(ctx, sel): m.dbg_read(ctx, sel) for ctx in range(4) for sel in range(20, 32)})
    for a in range(256):
        f[("tape", a)] = m.tape[a]
    return f


def compare(name, image, m: Machine, rtl_commits, rtl_pins, rtl_final, log):
    errs = []
    n = min(len(m.commits), len(rtl_commits))
    for i in range(n):
        a, b = m.commits[i], rtl_commits[i]
        if a != b:
            errs.append(f"commit #{i} differs\n  ISS: {a}\n  RTL: {b}\n  insn: "
                        f"{disassemble(a['insn'])} | {disassemble(b['insn'])}")
            break
    if not errs and len(m.commits) != len(rtl_commits):
        extra = (m.commits if len(m.commits) > n else rtl_commits)[n]
        errs.append(f"commit count ISS {len(m.commits)} vs RTL {len(rtl_commits)}; first extra {extra}")
    for a, b in zip(m.pins, rtl_pins):
        if a != b:
            errs.append(f"pins differ at t={a['t']}: ISS {a} RTL {b}")
            break
    if len(m.pins) != len(rtl_pins):
        errs.append(f"pin record count ISS {len(m.pins)} vs RTL {len(rtl_pins)}")
    fin = iss_final(m)
    for key in sorted(fin, key=str):
        if fin[key] != rtl_final[key]:
            errs.append(f"final state ctx {key[0]} sel {key[1]}: ISS 0x{fin[key]:08x} RTL 0x{rtl_final[key]:08x}")
    if errs:
        log.error(f"[{name}] MISMATCH:\n" + "\n".join(errs[:6]))
    return errs


async def cosim_one(dut, name, image, board, max_ticks=MAX_TICKS, rtl_board=None,
                    iss_host=None, rtl_host=None, stop_when_idle=True, board_b=no_board_b,
                    rtl_board_b=None, iss_tape=None, rtl_tape=None, rtl_out=None, half=None):
    """Stateless boards may be shared; stateful ones need `rtl_board` (a fresh twin).
    `iss_tape` / `rtl_tape`: twin TapeHost instances (v1.3). `rtl_out` (a dict) receives
    the RTL's final read map, keyed (ctx, sel)."""
    def iss_board(t, o, oe):
        if t >= 0:
            iss_tape.iss_cycle(m, t)
        return board(t, o, oe)

    m = Machine(image, board=iss_board if iss_tape else board, board_b=board_b, half=half)
    if iss_host is not None:
        iss_host.machine = m
    m.run(max_ticks, stop_when_idle=stop_when_idle)
    n_cycles = len(m.pins)
    if rtl_host is not None and hasattr(rtl_host, "follow"):
        rtl_host.follow(iss_host)    # a host that answers the run: replay the ISS's pushes
    all_commits, rtl_commits, rtl_pins, rtl_final = await run_rtl(
        dut, image, rtl_board or board, n_cycles, rtl_host, rtl_board_b or board_b, rtl_tape,
        half=half)
    errs = compare(name, image, m, rtl_commits, rtl_pins, rtl_final, dut._log)
    if not m.commits and not all_commits:
        # two empty runs agree trivially: a case that commits nothing is broken, not passed
        errs.append("nothing compared: neither the ISS nor the RTL committed an instruction")
        dut._log.error(f"[{name}] {errs[-1]}")
    if rtl_out is not None:
        rtl_out.update(rtl_final)
    if rtl_tape is not None:
        terrs = rtl_tape.check_reads(m)
        if iss_tape.received != rtl_tape.received:
            terrs.append(f"streamed words differ: ISS {len(iss_tape.received)} "
                         f"RTL {len(rtl_tape.received)} words")
        for e in terrs[:6]:
            dut._log.error(f"[{name}] {e}")
        errs += terrs
    if iss_host is not None and iss_host.received != rtl_host.received:
        errs.append(f"host mailbox results differ: ISS {iss_host.received} RTL {rtl_host.received}")
        dut._log.error(f"[{name}] {errs[-1]}")
    if rtl_host is not None and getattr(rtl_host, "REBUILD", False):
        rtl_host.rebuild()      # what the host derives from its reads, from the RTL's words
    return errs, m


@cocotb.test()
async def test_directed_firmware(dut):
    """Shipped firmware and the spec's worked example, compared tick by tick."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    cases = {
        "uart_tx": (REPO / "firmware" / "uart_tx.asm").read_text(),
        "spec_s11": ".entry 0, s\n.own 0, 0\ns: ADDT 10\n EMIT 0x01, 0x01, 0x01\n HALT\n",
    }
    failures = []
    for name, src in cases.items():
        errs, m = await cosim_one(dut, name, assemble(src), loopback_board, max_ticks=20000)
        dut._log.info(f"[{name}] {len(m.commits)} commits, {len(m.pins)} cycles: "
                      f"{'MATCH' if not errs else 'MISMATCH'}")
        if errs:
            failures.append(name)
    assert not failures, f"mismatching programs: {failures}"


@cocotb.test()
async def test_random_programs(dut):
    """Constrained-random programs (with deliberate faults) on random boards; since v1.6 a
    third of them call subroutines and use the mailboxes, with a host (progen.make_host)."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    seeds = int(os.environ.get("COSIM_SEEDS", "200"))
    seed0 = int(os.environ.get("COSIM_SEED0", "1"))
    out_dir = Path(os.environ.get("COSIM_OUT", "cosim_failures"))
    failures, commits, cycles, skipped = [], 0, 0, 0
    for seed in range(seed0, seed0 + seeds):
        src = gen_program(seed)
        image = random_image(seed)
        if image is None:
            skipped += 1                    # longer than the 256-word store
            continue
        board, kw = make_board(seed), {}
        if (host := make_host(seed)) is not None:  # the ISS steps its host beside the board
            iss_host, pins = host(), board
            def board(t, o, oe, pins=pins, iss_host=iss_host):
                if t >= 0:
                    iss_host.step(t, None)
                return pins(t, o, oe)
            kw = {"iss_host": iss_host, "rtl_host": host(), "rtl_board": pins}
        errs, m = await cosim_one(dut, f"seed{seed}", image, board,
                                  board_b=make_board_b(seed), **kw)
        commits += len(m.commits)
        cycles += len(m.pins)
        if errs:
            failures.append(seed)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"seed{seed}.asm").write_text(src)
            (out_dir / f"seed{seed}.txt").write_text("\n".join(errs))
            if len(failures) >= 5:
                break
    dut._log.info(f"random: {seeds - skipped} programs, {commits} commits, {cycles} cycles, "
                  f"{skipped} skipped, {len(failures)} mismatching {failures}")
    assert not failures, f"mismatching seeds: {failures} (see {out_dir}/)"
    skip_floor(skipped, seeds)


@cocotb.test()
async def test_firmware_with_bus_models(dut):
    """Every protocol program, on both implementations, against the same bus models:
    the per-tick traces, the decoded bus traffic and the host results must all agree.
    COSIM_FIRMWARE (comma-separated names) restricts the run, for run_parallel.py.
    COSIM_PROOF_OUT (a file) appends one JSON line per firmware with the RTL's telemetry
    and digest, for proof_table.py --rtl."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    only = [n for n in os.environ.get("COSIM_FIRMWARE", "").split(",") if n]
    assert all(n in FIRMWARE_CASES for n in only), f"unknown COSIM_FIRMWARE {only}"
    proof_out = os.environ.get("COSIM_PROOF_OUT")
    failures = []
    for name, (fw, ticks, factory) in FIRMWARE_CASES.items():
        if only and name not in only:
            continue
        image = fw_image(name, fw, REPO / "firmware")
        board_i, host_i, check_i, *bb_i = factory()
        board_r, host_r, check_r, *bb_r = factory()
        if bb_i:                       # bank B: the RTL gets its own stateful twin
            bb_i, bb_r = bb_i[0], bb_r[0]
        rtl = {}
        errs, m = await cosim_one(dut, name, image, board_i, max_ticks=ticks, rtl_board=board_r,
                                  iss_host=host_i, rtl_host=host_r, stop_when_idle=False,
                                  board_b=bb_i or no_board_b,
                                  rtl_board_b=bb_r or None, rtl_out=rtl,
                                  half=getattr(board_i, "half", None))   # v3 (a pure function)
        errs += [f"ISS: {e}" for e in check_i(board_i, host_i)]
        errs += [f"RTL: {e}" for e in check_r(board_r, host_r)]
        if proof_out:
            rec = {"name": name, "ok": not errs, "digest": rtl[(0, 16)],
                   "tele": [rtl[(k, 9)] for k in range(4)]}
            with open(proof_out, "a") as f:
                f.write(json.dumps(rec) + "\n")
        dut._log.info(f"[{name}] {len(m.commits)} commits, {len(m.pins)} cycles: "
                      f"{'MATCH + protocol OK' if not errs else errs[:3]}")
        if errs:
            failures.append(name)
    assert not failures, f"failing firmware: {failures}"


USB_FS_CONFIG = """
.own 0, 0
.own 1, 0
; D+ is d, D- is n. Two cells of two ticks on TX, rxs 3 samples each four-tick bit.
.tape 0xF0, 0x801A6E08, 0x00200002, 0x02270000, 0x00001801, 0x00608005
"""


@cocotb.test()
async def test_usb_full_speed_turnaround(dut):
    """A preloaded NAK can answer one exact IN token at the 26-tick wire limit."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    field = usb.token_field(3, 1)
    token_word = usb.PID["IN"] | field << 8
    crc16 = usb.crc16_usb(field.to_bytes(2, "little")) ^ 0xFFFF
    # GETL returns the line unit's MSB-first CRC state under its job/count word.
    token_crc = int(f"{crc16:016b}"[::-1], 2)
    src = f"""
.entry 0, main
.pair 0
{USB_FS_CONFIG}
main:
    MOVI  r1, 0xF0
    MOVHI r1, 0x3000
    LINE  r1
    GETL  r1
    MOVI  r0, {token_word & 0xFFFF}
    MOVHI r0, {token_word >> 16}
    MOVI  r2, 0
    MOVHI r2, {usb.PID["NAK"]}
    MOVI  r3, {token_crc}
    MOVHI r3, 0x1018
    MOVI  r1, 0x1010
    MOVHI r1, 0x1000
    LINE  r1
    NOP                     ; put the waiting GETL in the paired slot that leaves more lead
    ADDT  0xFFFFFF
    GETL  r1
    CMP   r1, r3
    JNZ   done
    LDT   r1, r0, 0xA7       ; r0's low byte is 0x69, so this reads tape word 0x10.
    CMP   r1, r0
    JNZ   done
    ADDT  23
    SEND  r2
done:
    HALT
"""
    image = assemble(src)
    unaligned = assemble(src.replace("    NOP ", "    ;   ", 1))

    def host(phase, bits, last):
        h = usb.UsbHost(period=4, full_speed=True)

        def script(_):
            yield ("idle", 128 + phase)
            yield ("send", usb.line(bits)[:-1] + [last])
            return (yield from usb.listen(h))

        h.start(script)
        return h

    token = usb.token("IN", 3, 1)
    bad_crc = token[:-1] + [token[-1] ^ 1]
    cases = [(f"phase {phase}", phase, token, usb.J, True) for phase in range(4)]
    cases += [("wrong address", 0, usb.token("IN", 4, 1), usb.J, False),
              ("bad CRC5", 0, bad_crc, usb.J, False),
              ("bad EOP", 0, token, usb.K, False)]
    cases = [(image, *case) for case in cases]
    cases.append((unaligned, "other GETL slot misses the deadline", 1, token, usb.J, False))
    for program, label, phase, bits, last, reply in cases:
        iss_host = host(phase, bits, last)
        rtl_host = host(phase, bits, last)
        errs, m = await cosim_one(dut, label, program, iss_host, max_ticks=450, rtl_board=rtl_host,
                                  stop_when_idle=False)
        assert not errs, (label, errs[:3])
        assert not m.ff.valid, label
        for h in (iss_host, rtl_host):
            assert h.done and not h.errors, (label, h.errors)
            expected = [("NAK", 26)] if reply else []
            assert [(r.packet.name, r.turnaround) for r in h.replies] == expected, label


@cocotb.test()
async def test_usb_full_speed_setup_ack(dut):
    """Rearm at the minimum gap, check PID during receive, then ACK valid CRC16."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    token_word = usb.PID["SETUP"] | usb.token_field(3, 0) << 8
    image = assemble(f"""
.entry 0, main
.pair 0
{USB_FS_CONFIG}
main:
    MOVI  r1, 0xF0
    MOVHI r1, 0x3000
    LINE  r1
    GETL  r1
    MOVI  r0, {token_word & 0xFFFF}
    MOVHI r0, {token_word >> 16}
    MOVI  r3, 0
    MOVI  r1, 0x1010
    MOVHI r1, 0x1000
    MOVI  r2, 0x1020
    MOVHI r2, 0x1000
    LINE  r1
    ADDT  0xFFFFFF
    GETL  r1
    LINE  r2                 ; arm the separate DATA buffer before inspecting the token
    SHR   r1, 16
    CMPI  r1, 0x1018
    JNZ   done
    LDT   r1, r3, 0x10
    CMP   r1, r0
    JNZ   done
    MOVI  r2, 0
    MOVHI r2, {usb.PID["ACK"]}
    MOVI  r0, 0
    MOVHI r0, {usb.PID["DATA0"] << 8}
pid:
    LDT   r1, r3, 0x20       ; initially zero, then written at bit 32 of the packet
    TSTI  r1, 0xFF
    JZ    pid
    SHL   r1, 24
    CMP   r1, r0
    JNZ   done
    MOVI  r0, 0x800D
    MOVHI r0, 0x1058         ; RECV OK, 88 bits, valid DATA CRC residual
    ADDT  0xFFFFFF
    GETL  r1
    CMP   r1, r0
    JNZ   done
    ADDT  18
    SEND  r2
done:
    HALT
""")

    def host(phase, bits, eop_ticks):
        h = usb.UsbHost(period=4, full_speed=True, eop_ticks=eop_ticks)

        def script(_):
            yield ("idle", 120 + phase)
            yield from usb.send(h, usb.token("SETUP", 3, 0), "SETUP")
            yield from usb.send(h, bits, "setup data")
            return (yield from usb.listen(h))

        h.start(script)
        return h

    setup = usb.setup_bytes(0x80, 6, 0x0100, 0, 18)
    valid = usb.data_packet("DATA0", setup)
    cases = [(f"phase {phase}, SE0 for {eop} samples", phase, valid, eop, turn)
             for eop, turn in ((8, 21), (3, 22)) for phase in range(4)]
    cases += [("wrong PID", 0, usb.data_packet("DATA1", setup), 8, None),
              ("bad CRC16", 0, valid[:-1] + [valid[-1] ^ 1], 8, None)]
    for label, phase, bits, eop_ticks, turnaround in cases:
        iss_host, rtl_host = host(phase, bits, eop_ticks), host(phase, bits, eop_ticks)
        errs, m = await cosim_one(dut, label, image, iss_host, max_ticks=850, rtl_board=rtl_host,
                                  stop_when_idle=False)
        assert not errs, (label, errs[:3])
        assert not m.ff.valid, label
        for h in (iss_host, rtl_host):
            assert h.done and not h.errors, (label, h.errors)
            token_start, data_start = [tick for tick, kind, _ in h.log if kind == "host"]
            token_end = token_start + (len(usb.line(usb.token("SETUP", 3, 0))) - 3) * h.p + eop_ticks
            assert data_start - token_end == 8
            expected = [("ACK", turnaround)] if turnaround is not None else []
            assert [(r.packet.name, r.turnaround) for r in h.replies] == expected


# --------------------------------------------------------------------------- v1.1 directed
# Corner cases the random generator rarely reaches; each one exists because a mutant of
# the RTL survived the random campaign (test/mutation/run_mutants.py).

V11_LDT8 = "\n".join(["LDT r1, r2, 0"] * 8)
@cocotb.test()
async def test_pair_random(dut):
    """v1.7 pair mode: the random programs again, each context whose partner (k^2) is off
    now paired, so it issues every other cycle with guessed fetches."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    seeds = int(os.environ.get("COSIM_PAIR_SEEDS", "200"))
    out_dir = Path(os.environ.get("COSIM_OUT", "cosim_failures"))
    failures, runs, commits, skipped = [], 0, 0, 0
    for seed in range(1, 1 + seeds):
        src = gen_program(seed)
        image = random_image(seed)
        if image is None:
            skipped += 1                    # longer than the 256-word store
            continue
        en = image.ctx_enable
        pair = [int(bool(en[k]) and not en[k ^ 2]) for k in range(4)]
        if not any(pair):
            continue
        image.ctx_pair = [bool(p) for p in pair]
        board, kw = make_board(seed), {}
        if (host := make_host(seed)) is not None:
            iss_host, pins = host(), board
            def board(t, o, oe, pins=pins, iss_host=iss_host):
                if t >= 0:
                    iss_host.step(t, None)
                return pins(t, o, oe)
            kw = {"iss_host": iss_host, "rtl_host": host(), "rtl_board": pins}
        errs, m = await cosim_one(dut, f"pair{seed}", image, board,
                                  board_b=make_board_b(seed), **kw)
        runs += 1
        commits += len(m.commits)
        if errs:
            failures.append(seed)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"pair{seed}.asm").write_text(src)
            (out_dir / f"pair{seed}.txt").write_text("\n".join(errs))
            if len(failures) >= 5:
                break
    dut._log.info(f"pair: {runs} programs, {commits} commits, {skipped} skipped (too long), "
                  f"{len(failures)} mismatching {failures}")
    assert not failures, f"mismatching seeds: {failures} (see {out_dir}/)"
    skip_floor(skipped, seeds)
    assert runs >= seeds // 2, f"only {runs} of {seeds} seeds have a context to pair"


V11_DIRECTED = {
    # staging overflow: every port cycle busy (4 contexts of LDTs), inputs toggle each tick
    "cap_overflow": (f"""
.entry 0, a
.entry 1, b
.entry 2, b
.entry 3, b
a: MOVI r0, 0x8040
   MOVHI r0, 0x80FF
   CAPT r0
   {V11_LDT8}
   HALT
b: {V11_LDT8}
   {V11_LDT8}
   HALT
""", lambda t, o, oe: (t & 1) if t >= 0 else 0, 120),
    # CAPT disable at the very edge a watched pin changes: no record may be generated
    "capt_disable_on_change": ("""
.entry 0, s
s: MOVI r0, 0x2010
   MOVHI r0, 0x80FF
   CAPT r0
   MOVI r1, 0
   CAPT r1
   HALT
""", lambda t, o, oe: 1 if t >= 17 else 0, 60),
    # a faulting STT (ILLEGAL reserved bit; PC_RANGE at 255) must not write the tape
    "stt_faults_do_not_write": ("""
.tape 5, 0x11111111
.tape 7, 0x22222222
.entry 0, s
.entry 1, x
s: MOVI r0, 0x5A5A
   MOVI r1, 5
   .word 0x35100100
   HALT
.org 255
x: STT r2, r3, 7
""", lambda t, o, oe: 0, 60),
}


@cocotb.test()
async def test_v11_directed(dut):
    """v1.1 corner cases, ISS against RTL (tape contents included in the comparison)."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures = []
    for name, (src, board, ticks) in V11_DIRECTED.items():
        errs, m = await cosim_one(dut, name, assemble(src), board, max_ticks=ticks,
                                  stop_when_idle=False)
        dut._log.info(f"[{name}] {len(m.commits)} commits: {'MATCH' if not errs else 'MISMATCH'}")
        if errs:
            failures.append(name)
    assert not failures, f"mismatching: {failures}"


# --------------------------------------------------------------------------- 4.0 understudies

# programs of every kind that fit one page and one context, with short cases
UNDER_FIRMWARE = os.environ.get("COSIM_UNDER", "ws2812 uart_tx_gen spi_mode3 spi_target i2c_ctrl jtag_idcode "
                                "swd_idcode lin_tx flexray_tx snes_pad uart_rx").split()


def under_events(rng, n, ctxs=(0, 1)):
    """Random stops, restarts, IRQ clears and pops of a pair with an understudy, and a stop of both."""
    ticks = sorted(rng.sample(range(5, n - 5), min(rng.choice([1, 2, 4, 9, 30]), n - 11)))
    cstop, cstart, irq = {}, {}, {}
    for t in ticks:
        r, k = rng.random(), rng.choice(ctxs)
        both = sum(1 << c for c in ctxs)
        if r < 0.45:
            cstop[t] = both if rng.random() < 0.15 else 1 << k
        elif r < 0.9:
            cstart[t] = both if rng.random() < 0.4 else 1 << k
        else:
            irq[t] = rng.randrange(16)
    pops = {t: [rng.choice(ctxs)] for t in rng.sample(range(n), rng.choice([0, 3, 20]))}
    swaps = {t: (rng.choice(ctxs) >> 1, rng.choice([0, 0, 0, 1, 2]), rng.random() < 0.1)
             for t in rng.sample(range(n), rng.choice([0, 2, 8, 30]))}
    return dict(cstop=cstop, cstart=cstart, irq=irq, pops=pops, swaps=swaps)


async def under_one(dut, name, image, n, factory, events, host=lambda: None, bb=None):
    """One run with strobes on both models; `factory` and `host` make a fresh board and host."""
    from progen import HostEvents
    (board_i, bb_i), (board_r, bb_r) = factory(), factory()
    host_i, host_r, ev_i, ev_r = host(), host(), HostEvents(**events), HostEvents(**events)
    for h in (host_i, host_r):                 # one context's words are frames apart (docs/11 9.1)
        if h:
            at = {(t, k) for t, k, _ in h.pushes}
            h.pushes = [(t, k, w) for t, k, w in h.pushes if (t - 1, k) not in at]

    def board(t, o, oe):
        if t >= 0:
            ev_i.iss_cycle(m, t)
        return board_i(t, o, oe)

    m = Machine(image, board=board, board_b=bb_i or no_board_b)
    pushes = {}
    for t, k, w in (host_i.pushes if host_i else ()):
        pushes.setdefault(t, []).append((k, w))
    for t in range(n):
        for k, w in pushes.get(t, ()):
            m.host_rx_push(k, w)
        m.run(1, stop_when_idle=False)
    if host_r:
        host_r.drain = ()
    stopped = ev_i.stop_at is not None and ev_i.stop_at < n
    n = len(m.pins) if stopped else n
    _, rtl_commits, rtl_pins, rtl_final = await run_rtl(dut, image, board_r, n, host_r, bb_r or no_board_b,
                                                        events=ev_r, settle=8 if stopped else 0)
    errs = compare(name, image, m, rtl_commits, rtl_pins, rtl_final, dut._log)
    if ev_i.popped != ev_r.popped:
        errs.append(f"host pops differ: ISS {ev_i.popped[:3]} RTL {ev_r.popped[:3]}")
        dut._log.error(f"[{name}] {errs[-1]}")
    assert len(ev_i.ports) == len(ev_r.ports) == n, (len(ev_i.ports), len(ev_r.ports), n)
    for a, b in zip(ev_i.ports, ev_r.ports):       # full, empty, IRQ pending and the head word, every tick
        if [tuple(map(int, x[:3])) + x[3:] for x in a[1]] != [tuple(map(int, x[:3])) + x[3:] for x in b[1]]:
            errs.append(f"host ports differ in cycle {a[0]}: ISS {a[1]} RTL {b[1]}")
            dut._log.error(f"[{name}] {errs[-1]}")
            break
    return errs, m


@cocotb.test()
async def test_v4_understudy_firmware(dut):
    """4.0: shipped programs with an understudy, the lead stopped, and random stops and restarts."""
    from escasm import understudy
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures, switched = [], 0
    for name in UNDER_FIRMWARE:
        fw, ticks, factory = FIRMWARE_CASES[name]
        ticks = min(ticks, 12000)
        image = fw_image(name, fw, REPO / "firmware")
        c = image.ctx_enable.index(True)
        pair = understudy(image)
        rng = random.Random(name)

        def host():
            h = factory()[1]
            if h is not None:
                h.pushes = [(t, c & 2, w) for t, k, w in h.pushes]
            return h

        def world():
            board, _, _, *bb = factory()
            return board, bb[0] if bb else None

        pops = {t: [c & 2] for t in range(700, ticks, 700)}
        for what, ev in (("whole", dict(pops=pops)),
                         ("lead stopped", dict(cstop={rng.randrange(300, ticks // 2): 1 << (c & 2)}, pops=pops)),
                         ("random", under_events(rng, ticks, (c & 2, (c & 2) + 1)))):
            errs, m = await under_one(dut, f"{name}, {what}", pair, ticks, world, ev, host)
            switched += m.driver != [0, 0]
            dut._log.info(f"[{name}, {what}] {len(m.commits)} commits, sel 28 {m.dbg_read(0, 28):02x}: "
                          f"{'MATCH' if not errs else 'MISMATCH'}")
            if errs:
                failures.append(f"{name}, {what}")
    assert not failures, f"mismatching: {failures}"
    assert switched >= len(UNDER_FIRMWARE), switched


@cocotb.test()
async def test_v4_two_programs(dut):
    """4.0: two programs written apart for one page of rules (firmware/pairs) as lead and understudy, either way round: five
    words, the driver stopped while one is sent, and started again alone. The flag stays clear but for the two slots after a start."""
    from eschost.live import with_understudy
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    a, b = (assemble((REPO / "firmware" / "pairs" / f"uart_slots_{k}.asm").read_text(encoding="utf-8")) for k in "ab")
    failures, n, slot = [], 9 * 4096, 4096
    for name, lead, under in (("a, b", a, b), ("b, a", b, a)):
        def host():
            return HostScript([(2 * slot + 300, 0, 0x155), (2 * slot + 700, 0, 0xFFFFFF0F), (4 * slot + 1, 0, 0x3C), (5 * slot - 9, 0, 0), (8 * slot - 2, 0, 0xA7)], drain=[0])
        for what, ev in (("whole", dict(irq={2 * slot + 60: 2})),
                         ("driver stopped", dict(irq={2 * slot + 60: 2, 7 * slot + 100: 2}, cstop={4 * slot + 700: 1}, cstart={5 * slot + 1400: 1}))):
            errs, m = await under_one(dut, f"{name}, {what}", with_understudy(lead, 1, under), n, lambda: (Board(pullups=1), None), ev, host)
            dut._log.info(f"[{name}, {what}] {len(m.commits)} commits, sel 28 {m.dbg_read(0, 28):02x}: {'MATCH' if not errs else 'MISMATCH'}")
            falls = sum(x["uio_oe"] & 1 and not x["uio_out"] & 1 and y["uio_out"] & 1 for y, x in zip(m.pins, m.pins[1:]))
            if errs or m.differ[0] or m.ff.valid or m.driver[0] != (what != "whole") or falls < 10:
                failures.append(f"{name}, {what}")
    assert not failures, f"mismatching: {failures}"


@cocotb.test()
async def test_translated_random_chips(dut):
    """The random designs of test/chips/random.json.gz, translated from their Verilog (sw/escrtl), as one program and
    as two that run in step: every commit and every pin against the ISS, and the outputs against what Icarus made of the
    design. COSIM_CHIPS=FILE takes the designs of another file (test/chips/fuzz.py keep), COSIM_CHIP_STEPS (40) that many steps."""
    from escmodels.rtlchip import Player, differences
    from escrtl import compile_chip, read_chip
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    path = Path(os.environ.get("COSIM_CHIPS", "") or REPO / "test/chips/random.json.gz")
    steps, failures, n, ticks = int(os.environ.get("COSIM_CHIP_STEPS", "40")), [], 0, 0
    for d in json.loads(gzip.decompress(path.read_bytes())):
        chip = read_chip(d["netlist"], d["spec"], d["name"])
        words, want = d["words"][:steps], d["outputs"][:steps]
        for two in (False, True) if chip.clock == "timer" else (False,):
            name = f"{d['name']}{' as two' if two else ''}"
            image = compile_chip(chip, two=two, trials=20, seconds=1e9).image()
            iss, rtl = Player(chip, image, words), Player(chip, image, words)
            errs, m = await cosim_one(dut, name, image, iss.bank_a, max_ticks=iss.end(), rtl_board=rtl.bank_a,
                                      stop_when_idle=False, board_b=iss.bank_b, rtl_board_b=rtl.bank_b)
            errs += [f"{who}: differs from the original at steps {[b[0] for b in bad[:5]]}"
                     for who, p in (("ISS", iss), ("RTL", rtl)) if (bad := differences(p.seen, want))]
            n, ticks = n + 1, ticks + len(m.pins)
            dut._log.info(f"[{name}] {len(m.commits)} commits, {len(m.pins)} cycles: {'MATCH' if not errs else errs[:3]}")
            if errs:
                failures.append(name)
    dut._log.info(f"translated: {n} programs, {ticks} cycles, {len(failures)} mismatching")
    assert n and not failures, f"mismatching: {failures}"


@cocotb.test()
async def test_v4_understudy_random(dut):
    """4.0: random programs (faults, the shared units and mailboxes among them) with contexts 0 and 1, 2 and 3 or
    both made pairs with an understudy, under random stops, restarts, clears and pops."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    seeds, seed0 = int(os.environ.get("COSIM_UNDER_SEEDS", "150")), int(os.environ.get("COSIM_UNDER_SEED0", "1"))
    failures, commits, skipped, took = [], 0, 0, 0
    for seed in range(seed0, seed0 + seeds):
        rng = random.Random(seed * 7919 + 40)
        image = random_image(seed)
        if image is None:
            skipped += 1
            continue
        which = rng.choice([[1, 0], [0, 1], [1, 1]])
        for p in range(2):
            if not which[p]:
                continue
            k = 2 * p
            image.ctx_enable[k] = image.ctx_enable[k + 1] = True
            for f in ("ctx_bank", "entry_pcs", "ctx_pair") if rng.random() < 0.85 else ():
                getattr(image, f)[k + 1] = getattr(image, f)[k]
        image.ctx_under = [bool(w) for w in which]
        board, bb = make_board(seed), make_board_b(seed)
        n = rng.choice([300, 1200, 3000])
        ev = under_events(rng, n, rng.choice([(0, 1), (2, 3), (0, 1, 2, 3)]))
        errs, m = await under_one(dut, f"under seed {seed}", image, n, lambda: (board, bb), ev,
                                  make_host(seed) or (lambda: None))
        commits += len(m.commits)
        took += m.driver != [0, 0]
        if errs:
            failures.append(seed)
            if len(failures) >= 3:
                break
    dut._log.info(f"understudy: {seeds - skipped} programs, {commits} commits, understudy driving at the end of {took}")
    skip_floor(skipped, seeds)
    assert not failures, f"mismatching seeds: {failures}"
    assert took > seeds // 20, "too few runs ended with the understudy driving"


@cocotb.test()
async def test_v4_understudy_lead_fault(dut):
    """4.0: a CONFIG that the unit refuses faults both contexts of a pair at one edge, so no store of the understudy's, which
    runs another program, is written (9.1): both pairs, the two CONFIG lengths, an invalid configuration and a pin the pair does
    not own. And when the host stops the lead at an edge at which the understudy commits an STT, the understudy drives after
    that edge: that store is written and those before it are not."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures = []
    for p in (0, 1):
        for what, words, first in (("invalid", "0, 0, 0", 3), ("not owned", "0x00100807, 0x00800010, 0", 3),
                                   ("invalid, five words", "0, 0, 0x02000000, 1, 0", 5)):
            stores = "".join(f" STT r2, r3, {n}\n" for n in range(16))
            image = assemble(f".entry {2 * p}, k\n.entry {2 * p + 1}, u\n.own 0, {2 * p}\n.tape 0xE0, 0x300000F0\n"
                             f".tape 0xF0, {words}\n.tape 0, {', '.join(['0xAAAA5555'] * 16)}\n"
                             f"k: LDT r0, r3, 0xE0\n LINE r0\nw: JMP w\nu:\n{stores} HALT\n")
            image.ctx_under = [p == 0, p == 1]
            quiet = replace(image, words=[w if i != image.symbols["w"] - 1 else image.words[image.symbols["w"]] for i, w in enumerate(image.words)])
            at = 4 * first + 4 + 2 * p                       # an edge of the understudy's before the unit's answer
            for ev, want, fault in (({}, [], True), (dict(cstop={at: 1 << 2 * p}), None, False)):
                errs, m = await under_one(dut, f"pair {p}, {what}, {ev}", image if not ev else quiet, 120, lambda: ((lambda t, o, oe: 0), None), ev)
                written = [n for n in range(16) if m.tape[n] == 0]
                if ev:
                    want = list(range(written[0] if written else 16, 16))
                ends = [m.ctx[2 * p + j].state == 3 for j in (0, 1)]
                if errs or written != want or m.ff.valid != fault or ends != [fault, fault] or (ev and not 0 < len(written) < 16):
                    failures.append(f"pair {p}, {what}, {ev}: written {written}, faulted {ends}")
    assert not failures, failures


@cocotb.test()
async def test_v4_understudy_keeps_every_store(dut):
    """4.0: a pair restarted together after its understudy drove and halted by itself: whichever context the host then
    stops, at whichever tick, every store of the program is written (9.1: after such a restart the lead drives)."""
    from escasm import understudy
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures = []
    for p in (0, 1):
        stores = "".join(f" STT r2, r3, {n}\n" for n in range(8))
        image = understudy(assemble(f".entry {2 * p}, m\n.own 0, {2 * p}\n.tape 0, {', '.join(['0xAAAA5555'] * 8)}\n"
                                    f"m: RDTIME r2\n LDLC 5\nw: DJNZ w\n{stores} HALT\n"))
        both = 3 << 2 * p
        for at in range(158, 166):                  # two stores' ticks of both contexts, and those between
            for who in (1, 2):
                ev = dict(cstop={12: 1 << 2 * p, at: who << 2 * p}, cstart={120: both})
                errs, m = await under_one(dut, f"pair {p}, {who} stopped at {at}", image, 260, lambda: ((lambda t, o, oe: 0), None), ev)
                lost = [n for n in range(8) if not 120 <= m.tape[n] < 130]     # (the tick of the second run)
                if errs or lost:
                    failures.append(f"pair {p}, {who} stopped at {at}: {'mismatch' if errs else ''} lost {lost}")
    assert not failures, failures


@cocotb.test()
async def test_v4_a_store_at_the_takeover(dut):
    """4.0: the understudy drives after a swap and is stopped at each tick around its stores (9.1). A stop on the tick of
    a store loses that store and nothing else; the lead copy goes on with the next. A program that makes each store twice,
    8 ticks apart, loses none. Nor does a stop of the lead copy, which does not drive."""
    from escasm import understudy
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures = []
    for p in (0, 1):
        for name, n, stores in (("once", 6, [0, 1, 2, 3, 4, 5]), ("twice", 4, [0, 1, 0, 1, 2, 3, 2, 3])):
            image = understudy(assemble(f".entry {2 * p}, m\n.own 0, {2 * p}\n.tape 0, {', '.join(['0xAAAA5555'] * n)}\n"
                                        "m: MOVI r2, 77\n LDLC 30\nw: DJNZ w\n"
                                        + "".join(f" STT r2, r3, {k}\n" for k in stores) + " HALT\n"))
            whole = Machine(image, board=lambda t, o, oe: 0, record=False)
            due = []                                  # the ticks of the understudy's stores
            for t in range(220):
                due += [t for f in whole.ctx[2 * p + 1].inflight if f.commit_tick == t and f.insn >> 24 == OP_STT]
                whole.run(1, stop_when_idle=False)
            assert len(due) == len(stores), due
            for who in (2, 1):
                lost = {}
                for at in range(due[0] - 2, due[2] + 3):
                    errs, m = await under_one(dut, f"pair {p}, {name}, {who} stopped at {at}", image, 220, lambda: ((lambda t, o, oe: 0), None),
                                              dict(cstop={at: who << 2 * p}, swaps={12: (p, 0, False)}))
                    if errs or m.driver[p] != 2 - who:
                        failures.append(f"pair {p}, {name}, {who} stopped at {at}: {'mismatch' if errs else ''} driver {m.driver}")
                    lost.update({at: w for w in [[k for k in range(n) if m.tape[k] != 77]] if w})
                want = {due[k]: [k] for k in range(3)} if (name, who) == ("once", 2) else {}
                if lost != want:
                    failures.append(f"pair {p}, {name}, {who} stopped: lost {lost}, not {want}")
    assert not failures, failures


@cocotb.test()
async def test_v4_a_takeover_beside_others_on_the_tape(dut):
    """4.0: two more contexts read and write the words that a pair stores and loads (eschost.takeover). The lead copy drives
    and ends at any tick: every word at the end is as without the stop, the copies that the other contexts made of what they
    read among them. The understudy drives: a store that is made twice is not enough here, and some stops show."""
    from escasm import understudy
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    wait, failures = " LDLC {}\nw: DJNZ w\n", []
    both = " STT r0, r3, 4\n NOP\n NOP\n STT r0, r3, 4\n LDT r1, r3, 5\n STT r1, r3, 6\n"
    for p in (0, 1):
        k, c = 2 * p, 2 - 2 * p
        pair = understudy(assemble(f".entry {k}, m\n.own 0, {k}\nm: MOVI r0, 77\n" + wait.format(12) + both + " MOVI r0, 78\n" + both + " HALT\n"))
        copies = "".join(f" LDT r1, r3, 4\n STT r1, r3, {{}} + {i}\n" for i in range(7))
        reader = assemble(f".entry {c}, m\n.own 1, {c}\nm: MOVI r0, 55\n" + wait.format(11) + copies.format(*[16] * 7) + " STT r0, r3, 5\n HALT\n")
        writer = assemble(f".entry {c + 1}, m\n.own 2, {c + 1}\nm: MOVI r0, 99\n" + wait.format(16) + " STT r0, r3, 4\n STT r0, r3, 5\n"
                          + copies.format(*[24] * 7) + " HALT\n")
        image = paged({0: pair, 1: reader, 2: writer})
        for who, swaps in ((0, {}), (1, {12: (p, 0, False)})):
            whole, shows = None, []
            for at in [None, *range(44, 130)]:
                errs, m = await under_one(dut, f"pair {p}, copy {who} stopped at {at}", image, 180, lambda: ((lambda t, o, oe: 0), None),
                                          dict(cstop={} if at is None else {at: 1 << k + who}, swaps=swaps))
                whole = whole or list(m.tape)
                if errs or m.ff.valid or m.driver[p] != (who if at is None else 1 - who):
                    failures.append(f"pair {p}, copy {who} stopped at {at}: {'mismatch' if errs else ''} driver {m.driver}")
                shows += [at] * (list(m.tape) != whole)
            assert set(whole[16:23]) == {0, 77, 78, 99} and whole[6] == 99, whole               # they do meet
            if shows != ([60 + 2 * p, 88 + 2 * p, 108 + 2 * p] if who else []):
                failures.append(f"pair {p}, copy {who}: the stops that show are {shows}")
    assert not failures, failures


@cocotb.test()
async def test_v4_numbered_commands(dut):
    """4.0: scripts/once.py's session of numbered commands over a UART, one answer not heard by the peer, while the driving
    copy is stopped: on the ticks of a store, between its two, inside a request and inside an answer. Each command is done
    once, and the peer takes every answer at its first or, for the one it did not hear, second request."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import once
    from escasm import understudy
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    image, failures = understudy(once.image()), []
    for swap in (False, True):
        whole, due = Machine(image, board=once.case()[0], record=False), []
        for t in range(3000):
            due += [t for f in whole.ctx[swap].inflight if f.commit_tick == t and f.insn >> 24 == OP_STT]
            whole.run(1, stop_when_idle=False)
        assert len(due) == 2, due
        for at in (due[0] - 1, due[0], due[0] + 1, due[1], 700, due[1] + 700):
            peers = []

            def world():
                peers.append(once.Peer(once.SESSION[:3]))
                return Board(peers[-1], pullups=0b11, record=False), None
            errs, m = await under_one(dut, f"commands, {at}", image, 13_000, world, dict(
                cstop={at: 1 << swap}, swaps={60: (0, 0, False)} if swap else {}))
            done = once.effects(m.tape_log)
            wrong = [w for p in peers for w in once.judge(once.SESSION[:3], p, done)]
            if errs or wrong or m.driver[0] == swap or any(len(p.requests) != 4 for p in peers):
                failures.append(f"{'understudy' if swap else 'lead'} stopped at {at}: {'mismatch ' if errs else ''}{wrong} driver {m.driver}")
    assert not failures, failures


@cocotb.test()
async def test_v4_swap(dut):
    """4.0: swaps of both pairs under a program that counts pulses in a tape word, its understudy a slower build:
    every pulse is counted once whenever the host asks, and swaps cancelled, asked again and cut short by a stop."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures, swapped = [], 0

    def prog(name, nops):
        return (f"{name}: ADDT 0xFFFFFF\n{name}w: WAITP 1, 1\n" + " NOP\n" * nops + f" LDT r1, r3, 0\n ADDI r1, 1\n"
                f" STT r1, r3, 0\n WAITP 1, 0\n JMP {name}w\n")

    for case in range(int(os.environ.get("COSIM_SWAP_CASES", "40"))):
        rng = random.Random(case * 31 + 7)
        p, late = case & 1, rng.choice([0, 1, 9, 30])
        image = assemble(f".entry {2 * p}, k\n.entry {2 * p + 1}, u\n.own 1, {2 * p}\n" + prog("k", 0) + prog("u", late))
        image.ctx_under = [p == 0, p == 1]
        ev = dict(swaps={rng.randrange(300, 700): (p, rng.choice([1, 2, 2, 3]), False)})
        if case % 4 == 3:                                   # ... and what cuts one short, or asks again
            ev["swaps"].update({rng.randrange(700, 1500): (p, rng.choice([0, 1, 2, 6]), rng.random() < 0.4) for _ in range(5)})
            ev["cstop"] = {rng.randrange(1100, 1900): 1 << 2 * p + rng.randrange(2)}
        errs, m = await under_one(dut, f"swap {case}", image, 2000,
                                  lambda: ((lambda t, o, oe: int(t >= 100 and t % 400 < 100)), None), ev)
        swapped += m.driver[p]
        if errs or (case % 4 != 3 and (m.tape[0] != 4 or not m.driver[p])):
            failures.append(f"case {case}: count {m.tape[0]}, driver {m.driver}{', mismatch' if errs else ''}")
    assert not failures, failures
    assert swapped > 10, swapped


@cocotb.test()
async def test_v4_swap_calm(dut):
    """4.0: a swap comes in the first quiet window of a loop of any calm instruction (9.1), each in a loop of its own, and never in
    one of an instruction that acts outside its context."""
    from escasm import understudy
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures = []
    calm = {op: f"{op} {args}".strip() for op, args in {
        "NOP": "", "MOV": "r0, r1", "MOVI": "r0, 5", "MOVHI": "r0, 5", "ADD": "r0, r1", "SUB": "r0, r1", "AND": "r0, r1", "OR": "r0, r1",
        "XOR": "r0, r1", "CMP": "r0, r1", "TSTI": "r0, 1", "SHL": "r0, 1", "SHR": "r0, 1", "ADDI": "r0, 1", "CMPI": "r0, 1", "LDSH": "r0",
        "STSH": "r0", "LDLC": "3", "RDTIME": "r0", "SETT": "r0", "ADDT": "1", "ADDTR": "r1", "WAITT": "", "GETP": "r0", "RXREADY": "",
        "TXREADY": ""}.items()}
    loops = {op: "m:" + f" {x}\n" * 8 + " JMP m\n" for op, x in calm.items()}
    loops.update({"JMP": "m: JMP m\n", "JZ": "m: CMP r0, r0\nw: JZ w\n JMP m\n", "JNZ": "m: CMPI r0, 1\nw: JNZ w\n JMP m\n",
                  "JC": "m: MOVI r0, 1\n SHR r0, 1\nw: JC w\n JMP m\n", "JNC": "m: SHR r0, 1\nw: JNC w\n JMP m\n",
                  "DJNZ": "m: LDLC 60000\nw: DJNZ w\n JMP m\n", "CALL": "m: CALL f\n JMP m\nf: RET\n"})
    acts = {"STT": "m: STT r2, r3, 0\n JMP m\n", "LDT": "m: LDT r2, r3, 0\n JMP m\n", "EMIT": " ADDT 24\nm: ADDT 12\n EMIT 1, 1, 1\n JMP m\n"}
    for i, (op, src) in enumerate([*loops.items(), *acts.items()]):
        p = i & 1
        image = understudy(assemble(f".entry {2 * p}, b\n.own 0, {2 * p}\nb: NOP\n{src}"))
        errs, m = await under_one(dut, f"swap in {op}", image, 260, lambda: ((lambda t, o, oe: 0), None), dict(swaps={90: (p, 0, False)}))
        if errs or m.driver[p] != (op in loops):
            failures.append(f"{op}: driver {m.driver}{', mismatch' if errs else ''}")
    assert not failures, failures


@cocotb.test()
async def test_v4_pair_line_unit(dut):
    """4.0: a pair on the line unit whose understudy carries on alone, sending and then halting; a HALT that cancels an armed
    receiver (6.6), of the pair or of an understudy left alone, so that what comes on the line later is not received; two builds that
    ask the same but give their packet deadlines two ticks apart, which is a difference (9.1); another pair that differs in nothing;
    a pin driven at each tick around the one at which the unit is taken; and a five-word configuration, whose last word the unit
    books for the understudy too."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures = []

    def sender(p, name, wait):
        return (f"{name}: MOVI r0, 0xF0\n MOVHI r0, 0x3000\n LINE r0\n RDTIME r2\n ADDI r2, {wait}\n SETT r2\n MOVI r0, {16 | 24 << 8}\n SEND r0\n"
                f" RDTIME r2\n ADDI r2, 900\n SETT r2\n GETL r1\n WAITT\n HALT\n")

    cfg = f".tape 0xF0, {0x5A000000 | 1 << 20 | 1 << 18}, {16 | 8 << 20}, {0x8005 | 1 << 16}\n.tape 16, 0x12345678\n"
    for p in (0, 1):
        q = 1 - p
        other = f".entry {2 * q}, o\n.entry {2 * q + 1}, o\n.own 5, {2 * q}\no: ADDT 40\n EMIT 0x20, 0x20, 0x20\n WAITT\n ADDT 40\n EMIT 0x20, 0, 0x20\n WAITT\n JMP o\n"
        one = assemble(f".entry {2 * p}, m\n.entry {2 * p + 1}, m\n.own 0, {2 * p}\n{cfg}{other}{sender(p, 'm', 200)}")
        one.ctx_under = [True, True]
        for at in (30, 150, 230, 400, 700):
            errs, m = await under_one(dut, f"pair {p}, lead stopped at {at}", one, 1700, lambda: ((lambda t, o, oe: 0), None),
                                      dict(cstop={at: 1 << 2 * p}))
            if errs or m.differ != [False, False] or m.ff.valid:
                failures.append(f"pair {p}, lead stopped at {at}: differ {m.differ}, {m.ff}{', mismatch' if errs else ''}")
        errs, m = await under_one(dut, f"pair {p}, whole", one, 1700, lambda: ((lambda t, o, oe: 0), None), {})
        if errs or m.differ != [False, False] or m.ff.valid:
            failures.append(f"pair {p}, whole: differ {m.differ}, {m.ff}{', mismatch' if errs else ''}")
        for at in range(20, 60):                                    # a STOP at each edge while the pair asks for the unit
            errs, m = await under_one(dut, f"pair {p}, stopped at {at}", one, 90, lambda: ((lambda t, o, oe: 0), None), dict(stop_at=at))
            if errs:
                failures.append(f"pair {p}, stopped at {at}: mismatch")
        for at in range(10, 50):                                    # a pin the unit is about to claim is driven at each tick around it
            early = assemble(f".entry {2 * p}, m\n.entry {2 * p + 1}, m\n.own 0, {2 * p}\n{cfg}"
                             f"m: ADDT {at}\n EMIT 1, 1, 1\n MOVI r0, 0xF0\n MOVHI r0, 0x3000\n LINE r0\nend: JMP end\n")
            early.ctx_under = [p == 0, p == 1]
            errs, m = await under_one(dut, f"pair {p}, pin driven at {at}", early, 90, lambda: ((lambda t, o, oe: 0), None), {})
            if errs or m.differ != [False, False]:
                failures.append(f"pair {p}, pin driven at {at}: differ {m.differ}, {m.ff}{', mismatch' if errs else ''}")
        wide = ".tape 0xF0, 0x55130A08, 2, 0x02071DB7, 0x1009, 0xE04C1\n.tape 16, 0x12345678\n"      # five words: eth_tx's (CRC-32)
        frame = assemble(f".entry {2 * p}, m\n.entry {2 * p + 1}, m\n.own 0, {2 * p}\n.own 1, {2 * p}\n{wide}{sender(p, 'm', 200)}")
        frame.ctx_under = [p == 0, p == 1]
        for at in (None, 150, 300):
            errs, m = await under_one(dut, f"pair {p}, five-word configuration, lead stopped at {at}", frame, 1500, lambda: ((lambda t, o, oe: 0), None),
                                      dict(cstop={at: 1 << 2 * p} if at else {}))
            sent = sum(x["uio_oe"] & 3 == 3 for x in m.pins)
            if errs or m.differ != [False, False] or m.ff.valid or sent < 100:
                failures.append(f"pair {p}, five-word configuration, lead stopped at {at}: {sent}, differ {m.differ}, {m.ff}{', mismatch' if errs else ''}")
        for nops in range(5):                                       # ... and tape accesses while the unit reads those words
            busy = assemble(f".entry {2 * p}, m\n.entry {2 * p + 1}, m\n.own 0, {2 * p}\n.own 1, {2 * p}\n{wide}m: MOVI r0, 0xF0\n MOVHI r0, 0x3000\n"
                            f" MOVI r2, 16\n LINE r0\n" + " NOP\n" * nops + " LDT r1, r2, 0\n STT r1, r2, 1\n" * 5 + "end: JMP end\n")
            busy.ctx_under = [p == 0, p == 1]
            errs, m = await under_one(dut, f"pair {p}, tape accesses {nops} after the LINE", busy, 200, lambda: ((lambda t, o, oe: 0), None), {})
            if errs or m.differ != [False, False] or m.ff.valid:
                failures.append(f"pair {p}, tape accesses {nops} after the LINE: differ {m.differ}, {m.ff}{', mismatch' if errs else ''}")
        two = assemble(f".entry {2 * p}, k\n.entry {2 * p + 1}, u\n.own 0, {2 * p}\n{cfg}{sender(p, 'k', 200)}{sender(p, 'u', 202)}")
        two.ctx_under = [p == 0, p == 1]
        errs, m = await under_one(dut, f"pair {p}, two deadlines", two, 1700, lambda: ((lambda t, o, oe: 0), None), {})
        if errs or not m.differ[p]:
            failures.append(f"pair {p}, two deadlines: differ {m.differ}, {m.ff}{', mismatch' if errs else ''}")
        listen = assemble(f".entry {2 * p}, m\n.entry {2 * p + 1}, m\n.own 0, {2 * p}\n.tape 0xF0, 0, {16 | 8 << 20}, 0\n.tape 32, 1, 2, 3, 4\n"
                          f"m: MOVI r0, 0xF0\n MOVHI r0, 0x3000\n LINE r0\n MOVI r0, {32 | 4 << 8}\n MOVHI r0, 0x1000\n LINE r0\n"
                          f" ADDT 500\n WAITT\n HALT\n")
        listen.ctx_under = [p == 0, p == 1]
        for at in (None, 200, 480):
            for quiet in (900, 300):                                # the line starts after the HALT, or before it
                errs, m = await under_one(dut, f"pair {p}, receiver, lead stopped at {at}", listen, 1700,
                                          lambda: ((lambda t, o, oe: int(t < quiet or (t - quiet) // 16 % 3 == 2)), None),
                                          dict(cstop={at: 1 << 2 * p} if at else {}))
                if errs or m.ff.valid or (m.tape[32] != 1) != (quiet == 300):
                    failures.append(f"pair {p}, receiver, lead stopped at {at}, line from {quiet}: {m.tape[32]:#x}, {m.ff}{', mismatch' if errs else ''}")
    assert not failures, failures


@cocotb.test()
async def test_v4_full_speed_settings(dut):
    """Full-speed receive (rxs = 3) takes one setting of its timer and coding (6.6): that one, and every field of it one off."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    good, failures, refused = (0x801A6E08, 0x00200002, 0x02270000, 0x00001801, 0x00608005), [], 0
    changes = [(0, 0), *((1, 1 << b) for b in (0, 1, 2, 12, 15, 20, 21, 31)), *((3, 1 << b) for b in (0, 1, 2, 19)), (0, 1 << 10)]
    for word, flip in changes:
        cfg = [w ^ (flip if i == word else 0) for i, w in enumerate(good)]
        image = assemble(f".entry 0, m\n.own 0, 0\n.own 1, 0\n.tape 0xF0, {', '.join(map(hex, cfg))}\n"
                         f"m: MOVI r0, 0xF0\n MOVHI r0, 0x3000\n LINE r0\n ADDT 200\n WAITT\nend: JMP end\n")
        errs, m = await under_one(dut, f"word {word} ^ {flip:#x}", image, 300, lambda: ((lambda t, o, oe: 1), None), {})
        refused += m.ff.valid
        if errs or (not flip and m.ff.valid):
            failures.append(f"word {word} ^ {flip:#x}: {m.ff}{', mismatch' if errs else ''}")
    assert not failures, failures
    assert refused >= 9, refused


@cocotb.test()
async def test_v4_registers_6_and_7(dut):
    """4.0: a register field that names 6 or 7 is ILLEGAL (7), in every field of every instruction that has one."""
    from escasm import load_isa
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    isa, failures, tried = load_isa(), [], 0
    for op in isa.by_name.values():
        for field, bits in op.fields.items():
            if len(bits) < 3:                                    # (a register field: two bits, and the high one apart)
                continue
            msb, lsb, high = bits
            for reg in (5, 6, 7):
                image = assemble(".entry 0, m\n.own 0, 0\nm: ADDT 100\n NOP\n HALT\n")
                image.words[image.symbols["m"] + 1] = op.op << 24 | (reg & 3) << lsb | (reg >> 2) << high
                errs, m = await under_one(dut, f"{op.name} {field} = r{reg}", image, 40, lambda: ((lambda t, o, oe: 0), None), {})
                illegal = m.ff.valid and m.ff.cause == isa.fault_causes["ILLEGAL"]
                tried += 1
                if errs or illegal != (reg > 5):
                    failures.append(f"{op.name} {field} = r{reg}: {m.ff}{', mismatch' if errs else ''}")
    assert not failures, failures
    assert tried > 100, tried


@cocotb.test()
async def test_v4_peer_clock(dut):
    """4.0: transmits on another device's clock: random configurations, packets and clocks, stopped clocks and
    OFF among them, on both banks."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    seeds, seed0 = int(os.environ.get("COSIM_PEER_SEEDS", "80")), int(os.environ.get("COSIM_PEER_SEED0", "1"))
    failures, ended = [], 0
    for seed in range(seed0, seed0 + seeds):
        rng = random.Random(seed * 104729 + 4)
        bank, ctx = rng.random() < 0.3, rng.randrange(4)
        d, n = rng.sample(range(5 if bank else 8), 2)
        cells = rng.choice([0, 0, 0, 1, 3])
        nb = rng.choice([0, 1, 7, 8, 31, 32, 33, 64, 100, 127])
        w0 = (d | n << 3 | d << 6 | rng.getrandbits(1) << 10 | rng.getrandbits(1) << 11 | rng.choice([0, 0, 3, 5]) << 12
              | rng.getrandbits(1) << 15 | rng.getrandbits(1) << 18 | 1 << 20 | rng.choice([0, 0x80, 0x5A]) << 24)
        w1 = rng.choice([8, 16, 40]) | rng.choice([0, 77]) << 12 | 4 << 20
        w2 = rng.choice([0, 0x8005]) | rng.getrandbits(1) << 16 | rng.getrandbits(1) << 18 | (rng.random() < 0.2) << 20 | 1 << 25
        w3 = cells | rng.choice([0, 0x55]) << 3 | rng.choice([1, 0xAA, 0xFF]) << 11
        w4 = rng.choice([0, 1]) << 16 | rng.getrandbits(1) << 20 | rng.getrandbits(1) << 23 | (rng.random() < 0.9) << 26
        words = ", ".join(hex(rng.getrandbits(32)) for _ in range(8))
        wait = rng.choice([200, 900, 5000])
        src = (f"{f'.bank {ctx}' if bank else ''}\n.own {d}, {ctx}\n.entry {ctx}, m\n"
               f".tape 0xF0, {w0}, {w1}, {w2}, {w3}, {w4}\n.tape 16, {words}\n"
               f"m: MOVI r0, 0xF0\n MOVHI r0, 0x3000\n LINE r0\n ADDT 0xFFFF\n GETL r1\n"
               f"again: RDTIME r2\n ADDI r2, {rng.choice([20, 41, 90])}\n SETT r2\n MOVI r0, {16 | nb << 8 | rng.getrandbits(1) << 15}\n"
               f" MOVHI r0, {rng.getrandbits(8)}\n SEND r0\n RDTIME r2\n ADDI r2, {wait}\n SETT r2\n GETL r1\n JZ again\n"
               f" MOVI r0, 0\n LINE r0\nend: JMP end\n")
        gaps = [rng.choice([1, 2, 3, 5, 9, 30] if seed % 3 else [1, 2]) for _ in range(4000)]
        edges, t = set(), rng.randrange(40, 120)
        for g in gaps:
            t += g
            edges.add(t)
        stop_at = rng.choice([700, 2000, 9999])
        lv = [0]
        for c in range(1, 3200):
            lv.append(lv[-1] ^ (c in edges and c < stop_at))

        def pin(t):
            return lv[min(max(t, 0), len(lv) - 1)] << n

        board = (lambda t, o, oe: 0) if bank else (lambda t, o, oe: pin(t))
        board_b = (lambda t, ob: pin(t) & 0x1F) if bank else no_board_b
        errs, m = await cosim_one(dut, f"peer clock {seed}", assemble(src), board, max_ticks=3000, stop_when_idle=False,
                                  board_b=board_b)
        ended += sum(1 for c in m.commits if c["outcome"] == "C" and c["insn"] >> 24 == 0x3D and c["post"]["z"]) - 1
        if errs:
            failures.append(seed)
            if len(failures) >= 3:
                break
    dut._log.info(f"peer clock: {seeds} programs, {ended} packets ended")
    assert not failures, f"mismatching seeds: {failures}"
    assert ended > seeds // 2, ended


# --------------------------------------------------------------------------- v1.2 bank B
# Each rule of docs/11-SEMANTICS.md §5 for bank B, ISS against RTL.

def _ib_rise(bit, at):
    return lambda t, ob: (1 << bit) if t >= at else 0


V12_DIRECTED = {
    "drive_and_release": (""".bank 0
.own 0, 0
.own 3, 0
.entry 0, s
s: ADDT 10
   EMIT 0x09, 0x08, 0x09
   ADDT 10
   EMIT 0x09, 0x01, 0x09
   ADDT 10
   EMIT 0x01, 0x00, 0x00
   HALT
""", lambda t, ob: ob, 60),
    "views_per_context": (""".bank 0
.entry 0, a
.entry 1, b
a: GETP r0
   WAITP 0x04, 0x04
   GETP r1
   HALT
b: GETP r0
   HALT
""", lambda t, ob: 0b10101 if t >= 9 else 0b10001, 60),
    "fault_releases": (""".bank 0
.own 1, 0
.entry 0, s
s: ADDT 10
   EMIT 0x02, 0x00, 0x02
   ADDT 10
   WAITT
   EMIT 0x20, 0x20, 0x20
""", lambda t, ob: ob, 60),
    "sample_capture": (""".bank 1
.entry 0, c
.entry 1, s
c: MOVI r1, 0x1000
   MOVHI r1, 0x821F
   CAPT r1
   HALT
s: ADDT 25
   ADDT 15
   SAMPLE 2, LSB
   GETI r1
   HALT
""", _ib_rise(2, 30), 120),
    "two_banks_one_logical_pin": (""".bank 1
.own 0, 0
.own 0, 1
.entry 0, a
.entry 1, b
a: ADDT 20
   EMIT 0x01, 0x01, 0x01
   HALT
b: ADDT 20
   EMIT 0x01, 0x00, 0x01
   HALT
""", lambda t, ob: ob, 60),
}


@cocotb.test()
async def test_v12_bank_b(dut):
    """v1.2 pin bank B corner cases, ISS against RTL (pins, capture and digest included)."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures = []
    for name, (src, board_b, ticks) in V12_DIRECTED.items():
        errs, m = await cosim_one(dut, name, assemble(src), loopback_board, max_ticks=ticks,
                                  stop_when_idle=False, board_b=board_b)
        dut._log.info(f"[{name}] {len(m.commits)} commits: {'MATCH' if not errs else 'MISMATCH'}")
        if errs:
            failures.append(name)
    assert not failures, f"mismatching: {failures}"


# --------------------------------------------------------------------------- v1.3


class Reload:
    """v1.7 (S3) a live reload during a run: CTX_STOP `mask` during cycle stop_at, the new
    image's differing words written in cycles the core leaves the program store free
    (imem_free), CTX_START `mask` in the first cycle at or after start_at once every word is
    in. The RTL run records when each word and the start went in; iss_run replays them.
    `extra` maps a cycle offset after the start strobe to a further CTX_START mask (the core
    drops one for a context not enabled or RUNNING)."""

    def __init__(self, mask, old, new, stop_at, start_at, extra=None):
        self.mask, self.stop_at, self.start_want = mask, stop_at, start_at
        self.extra = extra or {}
        self.todo = [(a, new.words[a]) for a in range(256) if old.words[a] != new.words[a]]
        self.writes, self.start_at = [], None

    def rtl_cycle(self, dut, t, n):
        dut.ctx_stop.value = self.mask if t == self.stop_at else 0
        dut.ctx_start.value = 0
        dut.load_we.value = 0
        if t >= n:
            return
        if self.start_at is not None and t - self.start_at in self.extra:
            dut.ctx_start.value = self.extra[t - self.start_at]
        if t > self.stop_at and self.todo and int(dut.imem_free.value):
            a, w = self.todo.pop(0)
            dut.load_space.value = 0
            dut.load_addr.value = a
            dut.load_data.value = w
            dut.load_we.value = 1
            self.writes.append((t, a, w))
        elif t >= self.start_want and not self.todo and self.start_at is None:
            dut.ctx_start.value = self.mask
            self.start_at = t

    def iss_run(self, image, board, n):
        m = Machine(image, board=board)
        at = {}
        for tw, a, w in self.writes:
            at.setdefault(tw, []).append((a, w))
        for t in range(n):
            if t == self.stop_at:
                m.host_ctx_stop(self.mask)
            if t == self.start_at:
                m.host_ctx_start(self.mask)
            if self.start_at is not None and t - self.start_at in self.extra:
                m.host_ctx_start(self.extra[t - self.start_at])
            m.run(1, stop_when_idle=False)
            for a, w in at.get(t, []):           # written at E_t: fetched from t + 1 on
                m.imem_write(a, w)
        return m


RELOAD_PROG = """
{pair}
.entry 0, a
.entry {k}, b
.own 0, 0
.own 1, {k}
a:  ADDT 40
    EMIT 1, 1, 1
    ADDT 40
    EMIT 1, 0, 1
    JMP a
b:  ADDT {{up}}
    EMIT 2, 2, 2
    ADDT {{down}}
    EMIT 2, 0, 2
    JMP b
"""


@cocotb.test()
async def test_v17_live_reload(dut):
    """v1.7 (S3): context k is stopped during a run, its program rewritten in free slots and
    restarted at its first slot (k = 1; and k = 3 paired, first slot 1), at every slot phase
    of the stop; and once with further strobes for k and for a disabled context, which must
    change nothing. Every commit, pin and final state must match the ISS."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    from esciss.machine import default_board
    failures, n = [], 1200
    for pair, k in (("", 1), (".pair 3", 3)):
        src = RELOAD_PROG.format(pair=pair, k=k)
        old, new = assemble(src.format(up=24, down=24)), assemble(src.format(up=56, down=12))
        # and, after the start at 301, a strobe for k in each of the next 6 cycles (pending,
        # then RUNNING: one restart only) and for a disabled context (ctx 2; paired: k's
        # partner 1, whose first slot is k's)
        cases = [(s, None) for s in (301, 302, 303, 304, 517)]
        cases.append((301, {d: (1 << k) | (1 << (k ^ 2 if pair else 2)) for d in range(1, 7)}))
        for stop_at, extra in cases:
            r = Reload(1 << k, old, new, stop_at, stop_at + 2, extra)
            _, rtl_commits, rtl_pins, rtl_final = await run_rtl(dut, old, default_board, n, reload=r)
            name = f"reload k{k} stop{stop_at}" + (" restrobed" if extra else "")
            if r.start_at is None or r.todo:
                failures.append(name)
                dut._log.error(f"[{name}] the reload did not complete: {len(r.todo)} words left")
                continue
            m = r.iss_run(old, default_board, n)
            restarted = [c for c in m.commits if c["ctx"] == k and c["t"] > r.start_at]
            errs = compare(name, old, m, rtl_commits, rtl_pins, rtl_final, dut._log)
            if extra is None and stop_at == 301:
                plain = m.commits
            elif extra and m.commits != plain:
                errs.append("the extra strobes changed the run (the ISS's commits differ "
                            "from the run without them)")
            if not restarted:
                errs.append("the restarted context never committed")
            if errs:
                failures.append(name)
            else:
                dut._log.info(f"[{name}] {len(r.writes)} words in cycles "
                              f"{[w[0] for w in r.writes]}, start strobe {r.start_at}, "
                              f"{len(restarted)} commits after the restart")
    assert not failures, f"mismatching: {failures}"


class Strobes:
    """CTX_STOP and CTX_START masks by cycle (no program writes), on the RTL and the ISS."""

    def __init__(self, stop=None, start=None, board=lambda t, o, oe: 0):
        self.stop, self.start, self.board = stop or {}, start or {}, board

    def rtl_cycle(self, dut, t, n):
        dut.ctx_stop.value = self.stop.get(t, 0) if t < n else 0
        dut.ctx_start.value = self.start.get(t, 0) if t < n else 0
        dut.load_we.value = 0

    def iss_run(self, image, n, pushes=(), acks=()):
        m, acks = Machine(image, board=self.board), dict(acks)
        for t in range(n):
            if t in acks:
                m.host_tape_ack(acks[t])
            for _, k, word in (p for p in pushes if p[0] == t):
                m.host_rx_push(k, word)
            if t in self.stop:
                m.host_ctx_stop(self.stop[t])
            if t in self.start:
                m.host_ctx_start(self.start[t])
            m.run(1, stop_when_idle=False)
        return m


# Context 0 loads an invalid line unit configuration (W1 = 0: ADMIT/CONFIG at E_(c+9));
# context 1, when present, faults ADMIT/MASK after `nops` NOPs; context 2 halts (for restarts)
STOP_CFG_PROG = """.tape 0xF4, 0x00100800, 0x00000000, 0x00000000
.own 0, 0
.entry 0, s
.entry 2, h
s: MOVI r3, 0xF4
   MOVHI r3, 0x3000
   LINE r3
w: JMP w
h: HALT
"""


@cocotb.test()
async def test_v341_ctx_stop_edges(dut):
    """3.4.1 (review R02): a host CTX_STOP of the line unit's owner at the edge where its
    CONFIG completes invalid wins over the fault (11-SEMANTICS §8, §9): no first-fault
    record, and another context's commit fault at that edge is the one recorded. Before
    3.4.1 the RTL recorded the stopped owner's CONFIG fault. Controls: no stop, a stop one
    edge either side. And a restart landing on a CTX_STOP edge wins, while a stop one cycle
    earlier cancels it. Every commit, pin and final state (first-fault record included)
    must match the ISS."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    n = 120
    base = assemble(STOP_CFG_PROG)
    edge = Strobes().iss_run(base, n).ff.tick            # the CONFIG's completing edge
    both = None
    for nops in range(40):                               # context 1's fault on that edge
        img = assemble(STOP_CFG_PROG + ".entry 1, b\nb:\n" + "   NOP\n" * nops
                       + "   EMIT 0, 0, 0\nb1: JMP b1\n")
        if any(c["ctx"] == 1 and c["outcome"] == "F" and c["t"] == edge
               for c in Strobes().iss_run(img, n).commits):
            both = img
            break
    assert both is not None, f"no NOP count puts context 1's fault on edge {edge}"
    t_rs = next(t for t in range(40, 80) if (t + 1) % 4 == 2)   # context 2's first slot next
    cases = [
        ("config fault", base, Strobes(), True),
        ("stop before the config edge", base, Strobes(stop={edge - 1: 1}), False),
        ("stop at the config edge", base, Strobes(stop={edge: 1}), False),
        ("stop after the config edge", base, Strobes(stop={edge + 1: 1}), True),
        ("two faults", both, Strobes(), True),
        ("two faults, owner stopped", both, Strobes(stop={edge: 1}), True),
        ("restart and stop together", base, Strobes(stop={t_rs: 4}, start={t_rs: 4}), True),
        ("stop on a pending restart", base, Strobes(stop={t_rs: 4}, start={t_rs - 2: 4}), True),
        ("stop before a pending restart", base, Strobes(stop={t_rs - 1: 4}, start={t_rs - 2: 4}),
         True),
    ]
    failures = []
    for name, image, s, recorded in cases:
        _, rtl_commits, rtl_pins, rtl_final = await run_rtl(dut, image, lambda t, o, oe: 0, n,
                                                            reload=s)
        m = s.iss_run(image, n)
        errs = compare(name, image, m, rtl_commits, rtl_pins, rtl_final, dut._log)
        if m.ff.valid != recorded:
            errs.append(f"first-fault record {'missing' if recorded else 'written'}")
        if name == "two faults, owner stopped" and m.ff.ctx != 1:
            errs.append(f"first-fault record names context {m.ff.ctx}, not context 1")
        restarts = sum(1 for c in m.commits if c["ctx"] == 2)
        if name.startswith(("restart", "stop on a pending")) and restarts != 2:
            errs.append(f"context 2 committed {restarts} times: the restart did not happen")
        if name == "stop before a pending restart" and restarts != 1:
            errs.append(f"context 2 committed {restarts} times: the stop did not cancel")
        dut._log.info(f"[{name}] {'MATCH' if not errs else 'MISMATCH'}; first fault "
                      f"0x{rtl_final[(0, 14)]:08x}")
        if errs:
            dut._log.error(f"[{name}] " + "; ".join(errs[:3]))
            failures.append(name)
    assert not failures, f"mismatching: {failures}"


# A SEND is queued for tick c + 100, an OFF cancels it after `wait` more NOPs, and a second packet
# of other data is queued for a later deadline. `fill` DRIVEs before it leave the FIFO fuller.
CANCEL_PROG = """.pair_line
.tape 0xF0, 0x00140800, 0x00800010, 0
.tape 0x10, 0x55, 0x0F
.own 0, {k}
.own 1, {k}
.entry {k}, main
main: MOVI r0, 0xF0
   MOVHI r0, 0x3000
   LINE r0
   MOVI r1, 0x0810
   MOVI r2, 0x0811
   RDTIME r3
   SETT r3
   MOVI r3, 0
   ADDT 100
   SEND r1
{wait}   LINE r3
   LINE r0
   ADDT 40
{fill}   NOP
   NOP
   ADDT {gap}
   SEND r2
   ADDT 0xFFFF
   GETL r1
   HALT
"""


@cocotb.test()
async def test_cancelled_send(dut):
    """An OFF in PEND leaves the SEND's LINE entry in the FIFO (11-SEMANTICS 6.6), and the next
    SEND waits for it. Until 3.4.1 the old entry started the new packet, at the old deadline
    and with no fault, in the RTL and the ISS alike, so lockstep alone could not see it: here
    the second packet's first low bit must also come after the second deadline. The OFF is
    swept over the queued SEND's deadline, with other entries queued, and in pair mode."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures, waited, n = [], 0, 1100
    board = lambda t, o, oe: (o | ~oe) & 0xFF                     # noqa: E731
    for k, pair in ((0, False), (3, True)):
        for wait in range(0, 24, 1 if not pair else 3):
            for fill in ("", "   ADDT 5\n   EMIT 2, 2, 2\n" * 2):
                name = f"cancel k{k} wait{wait}" + (" filled" if fill else "")
                img = assemble(CANCEL_PROG.format(k=k, wait="   NOP\n" * wait, fill=fill, gap=300)
                               .replace(".pair_line", f".pair {k}" if pair else ""))
                m = Machine(img, board=board)
                m.run(n, stop_when_idle=False)
                low = [p["t"] for p in m.pins if p["uio_oe"] & 1 and not p["uio_out"] & 1]
                b = [t for t in low if t > 330]                   # B's data is 0x0F: low from bit 4
                early = [t for t in low if 190 < t < 330]
                _, rc, rp, rf = await run_rtl(dut, img, board, n)
                errs = compare(name, img, m, rc, rp, rf, dut._log)
                if m.ff.valid or not b or early:
                    errs.append(f"fault {m.ff.valid}, second packet low at {b[:2]}, early {early[:2]}")
                waited += any(c["outcome"] == "W" for c in m.commits)
                if errs:
                    failures.append(name)
                    dut._log.error(f"[{name}] {errs[:3]}")
    assert not failures, f"mismatching: {failures}"
    assert waited


class IdleEvents:
    """The host's side of a metagen.IdleRun on the RTL: its words, its pops, and the tick counter
    moved on in the same cycles."""

    def __init__(self, events: dict):
        self.events = events

    def rtl_cycle(self, dut, t: int, n: int) -> None:
        for what, *d in self.events.get(t, []) if t < n else []:
            if what == "step":
                set_now(dut.u_core, int(dut.u_core.now.value) + d[0])
            elif what == "push":
                dut.mbx_rx_data.value, dut.mbx_rx_push.value = 7, 1
            else:
                dut.mbx_tx_pop.value = 1


@cocotb.test()
async def test_long_idle(dut):
    """Programs that wait for their host for up to 2^32 ticks and more (metagen.py, idle): `now`
    is moved on, on both sides, while the program waits in a POP. Lockstep with the ISS, whose own
    runs of these programs do not depend on how long the wait was (test_metamorphic.py)."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures, steps = [], 0
    for seed in range(60):
        r = metagen.IdleRun(seed, metagen.JUMPS[seed % len(metagen.JUMPS)], quiet=40, ticks=6000)
        _, rc, rp, rf = await run_rtl(dut, r.image, metagen.board(seed), r.ticks, events=IdleEvents(r.events))
        steps += sum(e[0] == "step" for ev in r.events.values() for e in ev)
        if compare(f"idle {seed}", r.image, r.m, rc, rp, rf, dut._log):
            failures.append(seed)
    assert not failures, f"mismatching: {failures}"
    assert steps > 100


# Context {k} drives pin 1, configures the line unit on pin 0, sets a monitor rule on pin 1 that its
# own edges break, and halts by itself. Restarted, it is the same program: what the first run left
# (driven pins, the claim on pin 0 that its first EMIT here drives, counts) must be gone.
SELF_HALT_PROG = """.pair_line
.tape 0xF0, 0x00140800, 0x00800010, 0
.own 0, {k}
.own 1, {k}
.entry {k}, main
.entry {j}, bg
main: ADDT 120
   EMIT 3, 2, 3
   GETM r2, 0
   PUSH r2
   MOVI r0, 0x0005
   MOVHI r0, 0x830A
   MOVI r1, 20
   MOVHI r1, 0x8000
   MON r0, r1
   ADDT 40
   EMIT 2, 0, 2
   ADDT 60
   EMIT 2, 2, 2
   WAITT
   MOVI r0, 0xF0
   MOVHI r0, 0x3000
   LINE r0
   ADDT 100
   GETL r1
   GETC r2
   PUSH r2
   MOVI r0, 0x5040
   MOVHI r0, 0x8102
   CAPT r0
   HALT
bg: RDTIME r0
   JMP bg
"""

# Context 0 takes the line unit, halts, and is restarted to do without it; context 1 then takes it.
UNIT_PASSED_ON_PROG = """.tape 0xF0, 0x00140800, 0x00800010, 0
.tape 0xF8, 0x00140809, 0x00800010, 0
.own 0, 0
.own 1, 1
.entry 0, a
.entry 1, b
a: POP r1
   CMPI r1, 0
   JNZ done
   MOVI r0, 0xF0
   MOVHI r0, 0x3000
   LINE r0
   ADDT 1000
   GETL r1
done: HALT
b: POP r1
   MOVI r0, 0xF8
   MOVHI r0, 0x3000
   LINE r0
   ADDT 1000
   GETL r1
   HALT
"""


@cocotb.test()
async def test_restart_after_halt(dut):
    """A CTX_START of a context that halted by itself, with no CTX_STOP before it: at the
    restart edge its pins release and its line unit, its bus monitor and the capture it armed are
    reset (11-SEMANTICS 9), so the second run is the first over again. Until 3.4.1 the line unit
    kept its claim and the program's first EMIT faulted ADMIT/OWNER, and the capture ran on. Every slot phase, unpaired and
    paired; commits, pins and final state equal to the ISS's, and the two runs' commits equal."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures, n = [], 1000
    loop = lambda t, o, oe: (o | ~oe) & 0xFF                      # noqa: E731
    for k, j, pair in ((1, 0, False), (2, 1, True)):
        img = assemble(SELF_HALT_PROG.format(k=k, j=j).replace(".pair_line", f".pair {k}" if pair else ""))
        for at in (500, 501, 502, 503, 517):
            name = f"halt-restart k{k} at {at}"
            st = Strobes(None, {at: 1 << k}, loop)
            _, rc, rp, rf = await run_rtl(dut, img, loop, n, reload=st)
            m = st.iss_run(img, n)
            errs = compare(name, img, m, rc, rp, rf, dut._log)
            mine = [c for c in m.commits if c["ctx"] == k]
            again = [c for c in mine if c["t"] > at]
            first = [c for c in mine if c["t"] <= at]
            seq = lambda cs: [(c["pc"], c["outcome"]) for c in cs]              # noqa: E731
            if m.mon.rules[0].nv != 1:                     # (again 1, not 2)
                errs.append(f"the monitor counted {m.mon.rules[0].nv}")
            if m.ff.valid or not again or seq(first) != seq(again):
                errs.append(f"fault {m.ff.valid}; runs of {len(first)} and {len(again)} commits")
            value = lambda cs, pc: [c["post"]["r2"] for c in cs if c["pc"] == pc]      # noqa: E731
            getc = next(c["pc"] for c in mine if c["insn"] >> 24 == 0x37)
            if value(first, getc) != [0] or value(again, getc) != [0]:
                errs.append("GETC sees the first run's capture")
            if any(p["uio_oe"] & 3 for p in m.pins if at + 6 < p["t"] < at + 100):
                errs.append("a pin of the first run is still driven after the restart")
            if errs:
                failures.append(name)
                dut._log.error(f"[{name}] {errs[:3]}")
    assert not failures, f"mismatching: {failures}"


CAPTURE_KEPT_PROG = """.entry 0, a
.entry 1, b
a: HALT
b: NOP
{arm}
w: JMP w
"""


@cocotb.test()
async def test_a_restart_keeps_a_capture_unit_it_never_armed(dut):
    """A restart resets the capture unit only if that context's CAPT last armed it (3.4.2,
    11-SEMANTICS 9). With no CAPT in the run, the read pointer the host's TAPE_ACK set stays
    when any context restarts; with context 1's capture running, context 0's restart leaves it
    running. Every phase of the strobe; commits, pins and final state equal to the ISS's."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures, n = [], 260
    board = lambda t, o, oe: (t // 16) & 1                        # noqa: E731
    armed = "   MOVI r2, 0x4010\n   MOVHI r2, 0x8401\n   CAPT r2"      # stream, pin 0, words 16-63
    for arm in ("", armed):
        img = assemble(CAPTURE_KEPT_PROG.format(arm=arm))
        for at in (120, 121, 122, 123):
            name, acks = f"{'armed by 1' if arm else 'never armed'}, restart at {at}", [(80, 0x12)]
            st = Strobes(None, {at: 1}, board)
            _, rc, rp, rf = await run_rtl(dut, img, board, n, tape_host=TapeHost(acks=acks), reload=st)
            m = st.iss_run(img, n, acks=acks)
            errs = compare(name, img, m, rc, rp, rf, dut._log)
            if m.cap.rptr != 0x12 or m.cap.en != bool(arm) or m.ff.valid:
                errs.append(f"rptr {m.cap.rptr:#x}, enabled {m.cap.en}, fault {m.ff.valid}")
            if sum(c["ctx"] == 0 for c in m.commits) != 2:
                errs.append("context 0 did not run twice")
            if errs:
                failures.append(name)
                dut._log.error(f"[{name}] {errs[:3]}")
    assert not failures, f"mismatching: {failures}"


@cocotb.test()
async def test_line_unit_after_its_owner_restarts(dut):
    """A context that restarts gives the line unit up (3.4.2), so another may take it: until 3.4.1
    context 1's CONFIG here faulted ADMIT/OWNER, though each program was certified for its
    reload."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    img, n, failures = assemble(UNIT_PASSED_ON_PROG), 500, []
    loop = lambda t, o, oe: (o | ~oe) & 0xFF                      # noqa: E731
    for at in (200, 201, 202, 203):
        pushes = [(10, 0, 0), (at + 20, 0, 1), (at + 60, 1, 0)]
        st = Strobes(None, {at: 1}, loop)
        _, rc, rp, rf = await run_rtl(dut, img, loop, n, host=HostScript(pushes), reload=st)
        m = st.iss_run(img, n, pushes)
        errs = compare(f"passed on at {at}", img, m, rc, rp, rf, dut._log)
        if m.ff.valid or m.lu.owner != 1 or not m.lu.configured:
            errs.append(f"fault {m.ff.valid}, owner {m.lu.owner}")
        if errs:
            failures.append(at)
            dut._log.error(f"[at {at}] {errs[:3]}")
    assert not failures, f"mismatching: {failures}"


def host_schedule(seed: int, n: int = MAX_TICKS):
    """Random host tape reads (every 1-12 cycles) and acknowledgements with random rptr."""
    rng = random.Random(seed * 31337 + 13)
    reads, acks, t = [], [], 0
    while t < n:
        t += rng.randrange(1, 13)
        reads.append((t, rng.randrange(256)))
    for _ in range(rng.randrange(0, 12)):
        acks.append((rng.randrange(n), rng.randrange(256)))
    return reads, acks


@cocotb.test()
async def test_v13_host_reads_during_runs(dut):
    """Random programs, including LDT/STT storms, stream-mode captures and garbage CAPT
    configurations, while a host reads the tape every few cycles and acknowledges at
    random. Every commit, pin and final state must match the ISS, which knows nothing of
    the reads (a host read never disturbs the core), and every word read must be the
    ISS's tape at the cycle it was fetched."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    seeds = int(os.environ.get("COSIM_HOST_SEEDS", "60"))
    seed0 = int(os.environ.get("COSIM_SEED0", "1"))
    failures, reads, waited, skipped = [], 0, 0, 0
    for seed in range(seed0, seed0 + seeds):
        image = random_image(seed)
        if image is None:
            skipped += 1                    # longer than the 256-word store
            continue
        r, a = host_schedule(seed)
        iss_tape, rtl_tape = TapeHost(acks=a), TapeHost(reads=r, acks=a)
        errs, m = await cosim_one(dut, f"host{seed}", image, make_board(seed),
                                  board_b=make_board_b(seed), iss_tape=iss_tape,
                                  rtl_tape=rtl_tape)
        reads += len(rtl_tape.reads)
        req = dict(r)
        waited += sum(1 for tg, addr, _ in rtl_tape.reads if tg not in req)
        if errs:
            failures.append(seed)
            if len(failures) >= 5:
                break
    dut._log.info(f"host reads: {seeds - skipped} programs ({skipped} skipped, too long), {reads} "
                  f"words read during runs, {waited} granted after their request cycle, "
                  f"{len(failures)} mismatching {failures}")
    assert not failures, f"mismatching seeds: {failures}"
    skip_floor(skipped, seeds)


def streaming_case(poll: int, toggle: int = 37):
    """logic_analyzer in stream mode over a 16-word region while two contexts hammer the
    tape port with LDT/STT outside it; pin 0 toggles every `toggle` cycles."""
    src = """
.equ logic_analyzer.STREAM, 1
.equ logic_analyzer.MASK, 0x01
.equ logic_analyzer.BASE, 0x80
.equ logic_analyzer.LIM, 0x90
.include "logic_analyzer.asm"
.entry 1, storm
.entry 2, storm
storm:
    MOVI  r2, 0x10
    LDLC  250
spin:
    STT   r1, r2, 0
    LDT   r3, r2, 1
    STT   r3, r2, 2
    DJNZ  spin
    HALT
"""
    image = assemble(src, base_dir=REPO / "firmware")
    board = lambda t, o, oe: ((t // toggle) & 1) if t >= 0 else 0
    return image, board, (0x80, 0x90, poll, 64)


@cocotb.test()
async def test_v13_streaming_capture(dut):
    """A streaming host keeps up (poll 200 cycles): every record arrives, in order, with no
    overflow, far beyond the 16-word region. A slow host (poll 1500) ends in ovf at the
    same tick on both models, with the records before it intact."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures = []
    for poll in (200, 1500):
        image, board, stream = streaming_case(poll)
        iss_tape, rtl_tape = TapeHost(stream=stream), TapeHost(stream=stream)
        errs, m = await cosim_one(dut, f"stream{poll}", image, board, max_ticks=6000,
                                  stop_when_idle=False, iss_tape=iss_tape, rtl_tape=rtl_tape)
        got = iss_tape.received
        ticks = [w & 0xFFFFFF for w in got]
        levels = [w >> 24 for w in got]
        dut._log.info(f"[stream{poll}] {len(got)} records streamed, ovf {int(m.cap.ovf)} "
                      f"at {m.cap.ovf_tick}: {'MATCH' if not errs else 'MISMATCH'}")
        if poll == 200:
            # snapshot, then one record per toggle (sync lags uio_in by 2 cycles)
            if m.cap.ovf or len(got) < 6000 // 37 - 10:
                errs.append(f"fast host lost records: {len(got)}, ovf {m.cap.ovf}")
            if any(b - a != 37 for a, b in zip(ticks[1:], ticks[2:])):
                errs.append("fast host: a record is missing between two toggles")
            if any(x == y for x, y in zip(levels[1:], levels[2:])):
                errs.append("fast host: levels do not alternate")
        elif not m.cap.ovf:
            errs.append("slow host: expected an overflow")
        if errs:
            failures.append(poll)
    assert not failures, f"streaming cases failing: {failures}"


# --------------------------------------------------------------------------- v1.4 line unit
# --------------------------------------------------------------------------- v1.4 directed
# Corner cases the random programs rarely reach, ISS against RTL. LU_W: one valid line
# unit configuration (transmit on pin 0, 8 ticks a bit, sample at 4, an 8-bit header).
LU_W = ".tape 0xF4, 0x00100800, 0x00400008, 0x00040000"
LU_CONFIG = """   MOVI r3, 0xF4
   MOVHI r3, 0x3000
   LINE r3"""

V14_DIRECTED = {
    # SEND into a full FIFO waits (and counts in wait_full) until an entry retires
    "send_fifo_full": (f"""{LU_W}
.own 0, 0
.own 1, 0
.entry 0, s
s:
{LU_CONFIG}
   ADDT 200
   EMIT 0x02, 0x02, 0x02
   ADDT 4
   EMIT 0x02, 0x00, 0x02
   ADDT 4
   EMIT 0x02, 0x02, 0x02
   ADDT 4
   EMIT 0x02, 0x00, 0x02
   ADDT 4
   MOVI r1, 0
   MOVHI r1, 0x00A5
   SEND r1
   GETL r2
   HALT
""", None, 400),
    # SEND at a deadline before the FIFO tail faults ADMIT/ORDER
    "send_order": (f"""{LU_W}
.own 0, 0
.own 1, 0
.entry 0, s
s:
{LU_CONFIG}
   ADDT 60
   EMIT 0x02, 0x02, 0x02
   MOVI r2, 50
   SETT r2
   MOVI r1, 0
   MOVHI r1, 0x00A5
   SEND r1
   HALT
""", None, 200),
    # all 32 bits of the CRC register (GETM 4; the status word has the high 16): while the first
    # CONFIG loads (START's 0), after it (its 0, no init_ones), and after a CRC job with the wire
    # flag, whose low half is 0. Bit 0 of each is seen nowhere else
    "crc_whole": (""".tape 0xF4, 0x00100800, 0x00400008, 0x00048005
.own 0, 0
.own 1, 0
.entry 0, s
s:
   MOVI r3, 0xF4
   MOVHI r3, 0x3000
   LINE r3
   GETM r0, 4
   RDTIME r2
   SETT r2
   ADDT 100
   GETL r2
   GETM r0, 4
   MOVI r1, 0x10F5
   MOVHI r1, 0x2001
   LINE r1
   RDTIME r2
   SETT r2
   ADDT 100
   GETL r2
   GETM r0, 4
   HALT
""", None, 400),
    # mailbox rings: a POP at the edge the host pushes a second word, and a PUSH at the
    # edge the host pops the first (context 1 commits at 4, 8, 12, ...; the host polls
    # every 4 ticks)
    "mailbox_same_edge": ("""
.entry 1, m
m: NOP
   NOP
   POP r0
   POP r1
   PUSH r0
   PUSH r1
   HALT
""", lambda: HostScript([(2, 1, 0x11111111), (12, 1, 0x22222222)], drain=[1], poll=4), 80),
}


async def v14_directed(dut) -> list[str]:
    failures = []
    for name, (src, host, ticks) in V14_DIRECTED.items():
        board, kw = (lambda t, o, oe: 0), {}
        if host:                      # the ISS steps its host as a device on the board
            iss_host = host()
            board, kw = Board(iss_host), {"iss_host": iss_host, "rtl_host": host(),
                                          "rtl_board": lambda t, o, oe: 0}
        errs, m = await cosim_one(dut, name, assemble(src), board,
                                  max_ticks=ticks, stop_when_idle=False, **kw)
        dut._log.info(f"[{name}] {len(m.commits)} commits: {'MATCH' if not errs else 'MISMATCH'}")
        if errs:
            failures.append(name)
    return failures


@cocotb.test()
async def test_v14_line_unit(dut):
    """Firmware-shaped line unit programs (progen.gen_lu_program): configuration, receives
    of the unit's own packets and of noise, packets at fresh or end-tick deadlines, CRC
    jobs, GETL waits and timeouts, OFF, and owner LDT/STT that meet the unit's tape
    cycles, beside another context's traffic. COSIM_LU_SEEDS programs (default 40)."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    directed = await v14_directed(dut)
    assert not directed, f"mismatching v1.4 directed programs: {directed}"
    seeds = int(os.environ.get("COSIM_LU_SEEDS", "40"))
    seed0 = int(os.environ.get("COSIM_SEED0", "1"))
    out_dir = Path(os.environ.get("COSIM_OUT", "cosim_failures"))
    failures = []
    for seed in range(seed0, seed0 + seeds):
        src = gen_lu_program(seed)
        errs, m = await cosim_one(dut, f"lu{seed}", assemble(src), lu_board(seed),
                                  max_ticks=6000, stop_when_idle=False)
        if errs:
            failures.append(seed)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"lu{seed}.asm").write_text(src)
            (out_dir / f"lu{seed}.txt").write_text("\n".join(errs))
            if len(failures) >= 3:
                break
    dut._log.info(f"line unit: {seeds} programs, {len(failures)} mismatching {failures}")
    assert not failures, f"mismatching line unit seeds: {failures} (see {out_dir}/)"


@cocotb.test()
async def test_v17_line_unit_bank_b(dut):
    """The line unit owned by a bank B context (progen.gen_lu_program(bank_b=True)): its
    view and pin writes go through the owner's bank (v1.7: a registered copy, lu_bank).
    COSIM_LUB_SEEDS programs (default 30); at least a third must drive bank B."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    seeds = int(os.environ.get("COSIM_LUB_SEEDS", "30"))
    seed0 = int(os.environ.get("COSIM_SEED0", "1"))
    out_dir = Path(os.environ.get("COSIM_OUT", "cosim_failures"))
    failures, drove = [], 0
    for seed in range(seed0, seed0 + seeds):
        src = gen_lu_program(seed, bank_b=True)
        errs, m = await cosim_one(dut, f"lub{seed}", assemble(src), lu_board(seed),
                                  max_ticks=6000, stop_when_idle=False, board_b=lu_board_b(seed))
        drove += any(p["ob"] != 0x1F for p in m.pins)
        if errs:
            failures.append(seed)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"lub{seed}.asm").write_text(src)
            (out_dir / f"lub{seed}.txt").write_text("\n".join(errs))
            if len(failures) >= 3:
                break
    dut._log.info(f"line unit bank B: {seeds} programs, {drove} drove bank B, "
                  f"{len(failures)} mismatching {failures}")
    assert not failures, f"mismatching line unit bank B seeds: {failures} (see {out_dir}/)"
    assert 3 * drove >= seeds, f"only {drove} of {seeds} programs drove bank B"


# --------------------------------------------------------------------------- v2


def paged_case(seed: int, image):
    """v2: `image` (one page) copied into the pages its contexts are put on, each
    context on a random page (two contexts may share one), and random words in every page
    no context uses. A fetch from the wrong page reads a decoy: the RTL then commits what the
    ISS does not."""
    rng = random.Random(seed * 104729 + 0xA)
    pages = [rng.randrange(4) for _ in range(4)]
    words = [rng.randrange(1 << 32) for _ in range(1024)]
    for p in set(pages[k] for k in range(4) if image.ctx_enable[k]):
        words[256 * p:256 * (p + 1)] = image.words
    out = copy.copy(image)
    out.words, out.ctx_page = words, pages
    return out


@cocotb.test()
async def test_v2_pages_random(dut):
    """v2 program pages: progen's programs with each context on its own page of the
    four-macro store, every other page full of random words, compared tick by tick with the
    ISS (which fetches imem[256 * page + pc])."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    seeds = int(os.environ.get("COSIM_PAGE_SEEDS", "40"))
    failures, commits, used, skipped = [], 0, set(), 0
    for seed in range(1, 1 + 3 * seeds, 3):
        one = random_image(seed)
        if one is None:
            skipped += 1                    # longer than the 256-word store
            continue
        image = paged_case(seed, one)
        used |= {image.ctx_page[k] for k in range(4) if image.ctx_enable[k]}
        errs, m = await cosim_one(dut, f"page{seed}", image, make_board(seed),
                                  board_b=make_board_b(seed))
        commits += len(m.commits)
        if errs:
            failures.append(seed)
            if len(failures) >= 5:
                break
    dut._log.info(f"pages: {seeds - skipped} programs ({skipped} skipped, too long), {commits} "
                  f"commits, pages used {sorted(used)}, {len(failures)} mismatching {failures}")
    assert used == {0, 1, 2, 3}, used
    assert not failures, f"mismatching seeds: {failures}"
    skip_floor(skipped, seeds)


# ---------------------------------------------------------------------------- 3.1 span

def span_case(seed: int):
    """3.1 span: progen's program with one context k (partner off) spanning: every context
    enters through a stub in page 0, the code itself starts near the end of page 0, so it
    runs across 255 -> 256 and its branches go both ways; half the seeds also pair k. Other
    contexts' code past 255 (and their targets with bit 8) must fault exactly as the ISS
    says. The two pages go to a random page pair, the others hold random decoy words."""
    rng = random.Random(seed * 2654435761 + 0x31)
    src = gen_program(seed)
    lines = src.splitlines()
    ents = [ln for ln in lines if ln.startswith(".entry ")]
    ctxs = [int(ln.split()[1].rstrip(",")) for ln in ents]
    free = [k for k in ctxs if (k ^ 2) not in ctxs]
    if not free:
        return None
    k = rng.choice(free)
    stubs = [f".span {k}"] + ([f".pair {k}"] if rng.random() < 0.5 else [])
    for c in ctxs:
        stubs += [f".entry {c}, span_stub{c}"]
    body = [ln for ln in lines if not ln.startswith(".entry ")]
    stub_code = [f"span_stub{c}: JMP ctx{c}_start" for c in ctxs]
    # mostly just below the boundary, so the spanning context crosses early in its run
    base = (256 - rng.randrange(2, 40)) if rng.random() < 0.6 else rng.randrange(len(ctxs) + 1, 250)
    try:
        img = assemble("\n".join(stubs + body[:1] + stub_code + [f".org {base}"] + body[1:]) + "\n")
    except AsmError:
        return None
    p = rng.randrange(3)
    out = paged({p: img})
    words = [rng.randrange(1 << 32) for _ in range(1024)]
    for q in (p, p + 1):
        words[256 * q:256 * (q + 1)] = out.words[256 * q:256 * (q + 1)]
    out.words = words
    return out, k


@cocotb.test()
async def test_v31_span_random(dut):
    """3.1 span: random programs whose spanning context crosses between its own page and
    its partner's, beside contexts that do not span, compared tick by tick with the ISS."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    seeds = int(os.environ.get("COSIM_SPAN_SEEDS", "60"))
    failures, runs, commits, high = [], 0, 0, 0
    for seed in range(1, 1 + 4 * seeds):
        case = span_case(seed)
        if case is None:
            continue
        image, k = case
        errs, m = await cosim_one(dut, f"span{seed}", image, make_board(seed),
                                  board_b=make_board_b(seed))
        runs += 1
        commits += len(m.commits)
        high += sum(1 for c in m.commits if c["ctx"] == k and c["pc"] >= 256)
        if errs:
            failures.append(seed)
            if len(failures) >= 5:
                break
        if runs >= seeds:
            break
    dut._log.info(f"span: {runs} programs, {commits} commits, {high} in a partner's page, "
                  f"{len(failures)} mismatching {failures}")
    assert runs >= seeds // 2 and high >= 10 * runs, (runs, high)
    assert not failures, f"mismatching seeds: {failures}"


SPAN_DIRECTED = {
    # across both ways: JMP to page 1, back, CALL into page 1 from page 0, RET, and 255 -> 256
    "cross": """
.span {k}
{pair}
.entry {k}, s
s:      MOVI r0, 1
        JMP far
back:   ADDI r0, 4
        CALL sub_hi
        ADDI r0, 16
        JMP edge
.org 250
edge:   ADDI r0, 32
        NOP
        NOP
        NOP
        NOP
        NOP
        ADDI r0, 64
        HALT
.org 300
far:    ADDI r0, 2
        JMP back
.org 310
sub_hi: ADDI r0, 8
        RET
""",
    # a CALL from page 1 to page 0 and back (lr bit 8)
    "call_hi": """
.span {k}
{pair}
.entry {k}, s
s:   JMP hi
sub: MOVI r1, 7
     RET
.org 400
hi:  CALL sub
     MOVI r2, 9
     HALT
""",
    "range_511": ".span {k}\n{pair}\n.entry {k}, s\ns: JMP e\n.org 511\ne: NOP\n",
    "call_511": ".span {k}\n{pair}\n.entry {k}, s\ns: JMP e\nf: HALT\n.org 511\ne: CALL f\n",
    # a context sharing page 0 that does not span: a target of 300 is ILLEGAL for it
    "other_illegal": """
.span {k}
{pair}
.entry {k}, a
.entry {o}, b
a:  HALT
b:  .word 0x1800012C
.org 300
    HALT
""",
}


@cocotb.test()
async def test_v31_span_directed(dut):
    """3.1 span, the boundary cases on every context, unpaired and paired: crossing 255 ->
    256 and branching both ways, lr bit 8, PC_RANGE at 511, ILLEGAL for bit 8 on a context
    that does not span (whose fetches stay in its own page)."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    failures, n = [], 0
    for name, src in SPAN_DIRECTED.items():
        for k in range(4):
            for pair in ("", f".pair {k}"):
                o = (k + 1) % 4 if ((k + 1) % 4) != (k ^ 2) else (k + 3) % 4
                image = assemble(src.format(k=k, pair=pair, o=o))
                for p in (0, 2):
                    im = paged({p: image}) if p else image
                    errs, m = await cosim_one(dut, f"{name}-k{k}{'p' if pair else ''}-pg{p}",
                                              im, loopback_board)
                    n += 1
                    if errs:
                        failures.append(f"{name} k{k} {pair} page {p}")
    dut._log.info(f"span directed: {n} runs, {len(failures)} mismatching")
    assert not failures, failures


# ---------------------------------------------------------------------- v3.4 K corners


@cocotb.test()
async def test_k_corner_programs(dut):
    """Corner coverage (3.4): corner-biased programs (progen.corner_case): the line unit
    receiving with strobes a tick or two apart and packets that end within the write
    latency of a completed word, long and wrapping streams, machine corners, and host
    events (run stop, irq_clear, TAPE_ACK, TX pops on empty), compared tick by tick with the
    ISS. COSIM_CORNER_SEEDS programs from COSIM_CORNER_SEED0 (default 0: the test is off). An
    assertion inside the ISS is reported as a failure of the seed."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    seeds = int(os.environ.get("COSIM_CORNER_SEEDS", "0"))
    seed0 = int(os.environ.get("COSIM_CORNER_SEED0", str(CORNER_SEED0)))
    out_dir = Path(os.environ.get("COSIM_OUT", "cosim_failures"))
    failures, commits, cycles, stops = [], 0, 0, 0
    for seed in range(seed0, seed0 + seeds):
        c = corner_case(seed)
        ev_i, ev_r = c["events"](), c["events"]()

        def board(t, o, oe, b=c["board"], ev=ev_i):
            if t >= 0:
                ev.iss_cycle(m, t)
            return b(t, o, oe)
        m = Machine(c["image"], board=board, half=c["half"])
        try:
            m.run(c["ticks"], stop_when_idle=False)
            errs = []
        except AssertionError as e:
            errs = [f"ISS assertion: {e} (at t={m.now})"]
            dut._log.error(f"[corner{seed}] {errs[0]}")
        n = len(m.pins)
        stopped = ev_r.stop_at is not None and ev_r.stop_at < n
        _, rtl_commits, rtl_pins, rtl_final = await run_rtl(
            dut, c["image"], c["board"], n, half=c["half"], events=ev_r, settle=8 if stopped else 0)
        errs += compare(f"corner{seed}", c["image"], m, rtl_commits, rtl_pins, rtl_final, dut._log)
        if ev_i.popped != ev_r.popped:
            errs.append(f"host TX pops differ: ISS {ev_i.popped[:4]} RTL {ev_r.popped[:4]}")
            dut._log.error(f"[corner{seed}] {errs[-1]}")
        commits += len(m.commits)
        cycles += n
        stops += stopped
        if errs:
            failures.append(seed)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"corner{seed}.asm").write_text(c["src"])
            (out_dir / f"corner{seed}.txt").write_text("\n".join(errs))
    dut._log.info(f"corner: {seeds} programs, {commits} commits, {cycles} cycles, {stops} stopped "
                  f"by the host, {len(failures)} mismatching {failures}")
    assert not failures, f"mismatching corner seeds: {failures} (see {out_dir}/)"


# --------------------------------------------------------------------------- the line unit of a pair (9.1)

def lu_pair_image(seed, bank_b=False):
    """progen's line unit program with its owner made a pair with an understudy: (image, lead, rng). In one of
    eight the understudy starts a few instructions on, so the two are not in step."""
    rng = random.Random(seed * 104729 + 9)
    src = gen_lu_program(seed, bank_b=bank_b)
    owner = next(int(x.split()[1][0]) for x in src.splitlines() if x.startswith(".entry") and x.endswith(", own"))
    image, k = assemble(src), owner & 2
    for f in ("ctx_enable", "ctx_bank", "entry_pcs", "ctx_pair"):
        v = getattr(image, f)
        v[k] = v[k + 1] = v[owner]
    if rng.random() < 0.125:
        image.entry_pcs[k + 1] += rng.randrange(1, 9)
    image.ctx_under = [k == 0, k == 2]
    return image, k, rng


@cocotb.test()
async def test_v5_line_unit_of_a_pair(dut):
    """9.1: line unit programs with an understudy, under random stops, restarts and swaps of the two.
    COSIM_LUP_SEEDS programs (default 40); every fourth on bank B."""
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    seeds, seed0 = int(os.environ.get("COSIM_LUP_SEEDS", "40")), int(os.environ.get("COSIM_SEED0", "1"))
    failures, took, modes = [], 0, set()
    for seed in range(seed0, seed0 + seeds):
        bank_b = seed % 4 == 0
        image, k, rng = lu_pair_image(seed, bank_b)
        n = rng.choice([600, 2000, 4000])
        ev = under_events(rng, n, (k, k + 1))
        errs, m = await under_one(dut, f"lu pair {seed}", image, n,
                                  lambda: (lu_board(seed), lu_board_b(seed) if bank_b else None), ev)
        took += m.driver != [0, 0]
        modes.add(m.lu.mode)
        if errs:
            failures.append(seed)
            if len(failures) >= 3:
                break
    dut._log.info(f"line unit of a pair: {seeds} programs, understudy driving at the end of {took}, modes at the end {sorted(modes)}")
    assert not failures, f"mismatching seeds: {failures}"
    assert took > seeds // 10
