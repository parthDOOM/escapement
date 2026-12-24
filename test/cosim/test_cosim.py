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

import copy
import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from escasm import AsmError, assemble, disassemble, paged
from esciss import Machine
from esciss.machine import no_board_b

from escmodels import Board, HostScript
from escmodels import usb
from fw_cases import FIRMWARE_CASES, fw_image
import metagen
from progen import (CORNER_SEED0, corner_case, gen_lu_program, gen_program, loopback_board, lu_board,
                    lu_board_b, make_board, make_board_b, make_host)

REPO = Path(__file__).resolve().parents[2]
MAX_TICKS = int(os.environ.get("COSIM_MAX_TICKS", "4000"))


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
    """At most one seed in 50 (at least one) may be skipped as too long."""
    assert skipped <= max(1, seeds // 50), \
        f"{skipped} of {seeds} generated programs longer than the store: the generator has changed"


POST_KEYS =["r0", "r1", "r2", "r3", "sh", "lc", "tmr", "z", "c", "pc"]


async def reset_and_load(dut, image):
    dut.rst_n.value = 0
    for sig in ("start", "stop", "load_we", "load_space", "load_addr", "load_data", "uio_in",
                "mbx_rx_push", "mbx_rx_data", "mbx_tx_pop", "dbg_sel_ctx", "dbg_sel", "irq_clear",
                "ctx_enable", "entry_pcs", "pin_owned", "pin_owner", "pin_od", "ctx_bank", "ctx_pair",
                "ctx_page", "ctx_span", "ib_in", "pin_h", "hrd_req", "hrd_addr", "tape_ack",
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
    commits, pins = [], []
    for t in range(n_cycles + 1):
        await FallingEdge(dut.clk)  # mid-cycle t: registered outputs are stable
        dut.start.value = 0
        # host side of the mailboxes: strobes during cycle t take effect at E_t, so only in
        # the n_cycles cycles the ISS ran (cycle n_cycles is sampled, its edge is not run)
        push_mask, push_data, pop_mask = 0, 0, 0
        while pushes and pushes[0][0] <= t < n_cycles:
            _, ctx, word = pushes.pop(0)
            push_mask |= 1 << ctx
            push_data |= (word & 0xFFFFFFFF) << (32 * ctx)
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
    for _ in range(settle):
        await FallingEdge(dut.clk)
    # Now in cycle n_cycles: state after E_(n_cycles-1).
    # Selects 0-8 come from the contexts themselves: the debug port shows them as of each
    # context's last commit slot (D-41), which the core unit tests check.
    final = {}
    for ctx in range(4):
        c = dut.u_core.g_ctx[ctx].u_ctx
        regs = {k: int(getattr(c, k).value) for k in
                ("o_r0", "o_r1", "o_r2", "o_r3", "o_sh", "o_lc", "o_tmr", "o_lr", "o_pc",
                 "o_state", "o_z", "o_c", "o_ish")}
        for sel in range(4):
            final[(ctx, sel)] = regs[f"o_r{sel}"]
        # An LDT committed in the last slot has its data on tape_rdata now and lands in the
        # register at the next edge (ld_v; dbg_post forwards it the same way): take it from
        # there, as the ISS has it. Seen first in v3 (lu seed 25, an LDT at t = n_cycles - 1).
        u = dut.u_core
        if int(u.ld_v.value) and int(u.ld_ctx.value) == ctx:
            final[(ctx, int(u.ld_rd.value))] = int(u.tape_rdata.value)
        final[(ctx, 4)], final[(ctx, 5)], final[(ctx, 6)] = regs["o_sh"], regs["o_lc"], regs["o_tmr"]
        # sel 7 as the core packs it (3.1: PC[8] in bit 24, lr[8] in bit 25)
        lr, pc = regs["o_lr"], regs["o_pc"]
        final[(ctx, 7)] = ((lr >> 8 << 25) | (pc >> 8 << 24) | ((lr & 0xFF) << 16)
                           | ((pc & 0xFF) << 8) | (regs["o_state"] << 2)
                           | (regs["o_z"] << 1) | regs["o_c"])
        final[(ctx, 8)] = regs["o_ish"]
        for sel in range(9, 14):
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
    "expect_sample_capture": (""".bank 1
.entry 0, c
.entry 1, s
c: MOVI r1, 0x1000
   MOVHI r1, 0x821F
   CAPT r1
   HALT
s: ADDT 25
   EXPECT 0x04, 0x04, ARRIVE, 20
   ADDT 15
   SAMPLE 2, LSB
   GETI r1
   GETX r2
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
                dut.u_core.now.value = (int(dut.u_core.now.value) + d[0]) & 0xFFFFFFFF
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
