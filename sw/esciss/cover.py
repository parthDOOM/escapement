"""Corner cover points for simulation (corner coverage, 3.4).

Counting only: nothing here changes what the ISS does. With ON = False (the default) every
hook returns at once. A measurement sets ON = True, runs programs, and reads HITS (corner
name -> times reached). Corner names start with their id in the corner list
(from 11-SEMANTICS, section by section): LU line unit, EV events and admission,
WC wait-class instructions, PM pair mode and span, TP tape and region ends, CP capture,
MO monitor, HS host and run control, TM time, FT faults.

Most corners are read here from the machine's state before and after each edge (pre, post);
a few that only the line unit or the fetch logic can see are counted where they happen
(hit), in line.py and machine.py.
"""

from __future__ import annotations

from collections import Counter

ON = False
HITS: Counter = Counter()

M32 = 0xFFFFFFFF
HALF = 1 << 31

WAIT_CLASS = ("HALT", "WAITT", "WAITP", "GETI", "POP", "PUSH", "LINE", "GETL", "LDT", "STT",
              "EMIT", "EMITR", "EMITX", "EXPECT", "SAMPLE", "SEND")
EVENT_OPS = ("EMIT", "EMITR", "EMITX", "EXPECT", "SAMPLE", "SEND")
CAUSES = {1: "ILLEGAL", 2: "PC_RANGE", 3: "ADMIT", 4: "LATE_HEAD"}
SUBS = {1: "MASK", 2: "OWNER", 3: "PAST", 4: "ORDER", 5: "OVERLAP", 6: "CONFIG"}


def hit(name: str, n: int = 1) -> None:
    if ON:
        HITS[name] += n


def reset() -> None:
    HITS.clear()


def _ahead(a: int, b: int) -> bool:
    return 1 <= ((a - b) & M32) < HALF


def _reached(t: int, d: int) -> bool:
    return ((t - d) & M32) < HALF


def _mon_viol(mon, psync: int) -> tuple[list[bool], list[bool]]:
    """The monitor's early and late violations at an edge with pins psync, from its state
    during the cycle (as Monitor.edge decides them for a run edge)."""
    rise, fall = psync & ~mon.prev & 0x1FFF, ~psync & mon.prev & 0x1FFF

    def ev(pin, kind):
        return bool(((kind & 1) and (rise >> pin) & 1) or ((kind & 2) and (fall >> pin) & 1))

    early, late = [], []
    for r in mon.rules:
        t_ev = bool(r.en) and ev(r.to, r.te)
        early.append(bool(r.armed and t_ev and r.mn != 0 and r.cnt < r.mn))
        late.append(bool(r.armed and not t_ev and r.mx != 0 and r.cnt == r.mx))
    return early, late


class _Pre:
    """The state during cycle t that the post-edge checks compare against."""
    __slots__ = ("t", "state", "fifo", "rx", "tx", "chk", "tmr", "regs", "ff", "stop",
                 "cap", "cap_held", "lu_mode", "lu_engaged", "lu_owner", "mon_nv", "mon_rec",
                 "mon_armed", "early", "late", "push", "pop", "irq_clear", "ack", "ld",
                 "ctx_stop", "ctx_start")


def pre(m, t: int) -> _Pre:
    p = _Pre()
    p.t = t
    p.state = [x.state for x in m.ctx]
    p.fifo = [list(x.fifo) for x in m.ctx]
    p.rx = [len(x.rx) for x in m.ctx]
    p.tx = [len(x.tx) for x in m.ctx]
    p.chk = [(x.chk.active, x.chk.mode, x.chk.pass_count, x.chk.fail_count) for x in m.ctx]
    p.tmr = [x.tmr for x in m.ctx]
    p.regs = [list(x.r) for x in m.ctx]
    p.ff = m.ff.valid
    p.stop = m._stop_pending
    cp = m.cap
    p.cap = (cp.en, len(cp.stage), cp.ovf, cp.full, cp.wrapped, cp.ptr, cp.base, cp.lim,
             cp.ring, cp.stream, cp.rptr)
    p.cap_held = cp.held()
    lu = m.lu
    p.lu_mode, p.lu_engaged, p.lu_owner = lu.mode, lu.engaged(), lu.owner
    mon = m.mon
    p.mon_nv = [r.nv for r in mon.rules]
    p.mon_rec = mon.rec_v
    p.mon_armed = [(r.armed, r.cnt) for r in mon.rules]
    p.early, p.late = _mon_viol(mon, m.s2 & 0x1FFF)
    p.push = list(m._host_rx_push)
    p.pop = list(m._host_tx_pop)
    p.irq_clear = m._host_irq_clear
    p.ack = m._host_tape_ack
    p.ld = m._ld_dg is not None
    p.ctx_stop, p.ctx_start = m._ctx_stop, m._ctx_start
    # §6.3 LATE_HEAD: a head whose deadline has passed (admission makes it unreachable)
    for f in p.fifo:
        if f and _reached(t & M32, f[0].deadline) and f[0].deadline != (t & M32):
            hit("EV12_late_head")
    return p


def _name(insn: int):
    from .decode import ISA
    opc = ISA.by_op.get((insn >> 24) & 0xFF)
    return opc.name if opc is not None else None


def post(m, t: int, p: _Pre, cm) -> None:
    """Everything that happened at E_t, from the state before (p) and after it."""
    from .decode import decode
    tm = t & M32
    # ---------------------------------------------------------------- §9 stop, run control
    if p.stop:
        if any(s == 1 for s in p.state):
            hit("HS01_stop_mid_run")
        if any(f and f[0].deadline == tm for f in p.fifo):
            hit("HS02_stop_entry_due")
        if p.lu_mode != 0:
            hit("HS03_stop_lu_busy")
        if p.cap[1]:
            hit("HS04_stop_cap_staged")
        if p.ld:
            hit("HS05_stop_ldt_pending")
        if any(p.early) or any(p.late):
            hit("MO07_viol_at_stop_edge")
        return
    if p.ctx_stop:
        hit("HS12_ctx_stop")
    if m._restarted:
        hit("HS13_ctx_restart")
    if p.ack is not None:
        hit("HS16_tape_ack_in_run")
        if cm is not None and cm.outcome == "C" and cm.capt is not None and cm.capt >> 31:
            hit("CP03_capt_enable_meets_ack")
    # ---------------------------------------------------------------- mailboxes (§7.5)
    for k in range(4):
        if p.push[k] is not None and p.rx[k] >= 2:
            hit("HS08_host_push_rx_full")
        if p.pop[k] and p.tx[k] == 0:
            hit("HS11_host_pop_tx_empty")
    # ---------------------------------------------------------------- faults (§8)
    for k, x in enumerate(m.ctx):
        if x.state == 3 and p.state[k] != 3:
            if p.ff:
                hit("FT01_second_fault")
            if p.lu_owner == k and p.lu_mode != 0:
                hit("FT02_lu_owner_fault_busy")
            if m.mon.owner == k:
                hit("FT03_mon_owner_fault")
            if p.chk[k][0]:
                hit("FT04_fault_cancels_checker")
            if p.fifo[k] and p.fifo[k][0].deadline == tm:
                hit("EV10_retire_suppressed_by_fault")
    # ---------------------------------------------------------------- checker (§6.4)
    for k, x in enumerate(m.ctx):
        # a fault, a context stop or a restart at this edge cancels the checker's evaluation
        if (m._restarted | m._stopped) >> k & 1 or x.state == 3 and p.state[k] != 3:
            continue
        act, mode, pc0, fc0 = p.chk[k]
        head = p.fifo[k][0] if p.fifo[k] else None
        starting = head is not None and head.deadline == tm and head.kind == 2
        if starting:
            mode = head.mode
            if head.window == 0:
                hit("EV11_expect_window0")
        md = "arrive" if mode else "hold"
        if x.chk.pass_count != pc0:
            hit(f"EV11_{md}_pass")
        if x.chk.fail_count != fc0:
            hit(f"EV11_{md}_fail")
        if fc0 == 255 and (act or starting) and not x.chk.active and x.chk.pass_count == pc0:
            hit("EV11_fail_count_saturated")
    # ---------------------------------------------------------------- capture (§6.5)
    cp = m.cap
    en0, st0, ovf0, full0, wr0, ptr0, base0, lim0, ring0, stream0, rptr0 = p.cap
    if len(cp.stage) == 2:
        hit("CP01_staging_two")
    if cp.ovf and not ovf0:
        hit("CP02_overflow")
    if cp.full and not full0:
        hit("TP03_capture_full")
        if st0 == 2:
            hit("CP07_full_discards_staged")
    capt = cm.capt if (cm is not None and cm.outcome == "C") else None
    if capt is None and st0 and cp.ptr != ptr0:
        if ptr0 == (lim0 - 1) & 0xFF and (ring0 or stream0):
            hit("TP05_stream_wrap" if stream0 else "TP04_ring_wrap")
            if base0 == lim0:
                hit("TP06_region_256_wrap")
        if ptr0 == 0xFF and cp.ptr == 0 and lim0 != 0:         # (LIM 0: the region ends at 255)
            hit("TP11_region_crosses_255")
    if st0 and p.cap_held:
        hit("TP07_stream_drain_held")
    if stream0 and en0 and base0 != lim0 and ((rptr0 - base0) & 0xFF) >= ((lim0 - base0) & 0xFF):
        hit("TP08_rptr_outside_region")
    if st0 and not p.cap_held and cm is not None and _name(cm.insn) in ("LDT", "STT"):
        hit("TP09_drain_blocked_by_ldt_stt")
    if st0 and not p.cap_held and m._lu_busy_port:
        hit("TP09_drain_blocked_by_lu")
    if en0 and (tm & 0xFFFFFF) == 0 and t > 0:
        hit("CP05_epoch_marker")
    if capt is not None and not capt >> 31 and st0:
        hit("CP04_capt_disable_with_staged")
    # ---------------------------------------------------------------- monitor (§6.7)
    mon = m.mon
    if any(p.early):
        hit("MO01_early")
    if any(p.late):
        hit("MO02_late")
    if any(a and c == 0xFFFF for a, c in p.mon_armed):
        hit("MO03_cnt_saturated")
    if mon.rec_v and not p.mon_rec:
        hit("MO04_record_taken")
    if any(nv == 255 and (e or l) for nv, e, l in zip(p.mon_nv, p.early, p.late)):
        hit("MO08_nv_saturated")
    # ---------------------------------------------------------------- the commit
    if cm is None:
        return
    k, name, o = cm.k, _name(cm.insn), cm.outcome
    dec = decode(cm.insn)
    paired, span = m.pair_on[k], m.span_on[k]
    last = cm.pc == m.pc_mask[k]
    tmr = p.tmr[k]
    if p.irq_clear >> k & 1 and o == "C" and cm.irq_code is not None:
        hit("HS15_irq_meets_clear")
    if paired:
        hit("PM01_paired_commit")
        if o == "W":
            hit("PM04_paired_wait")
            if name == "HALT":
                hit("PM05_paired_halt_wait")
        if name in ("LINE", "SEND") and o == "C" and tm % 4 != (k + 3) % 4:
            hit("PM07_paired_lu_op_partner_slot")
    if span:
        if cm.pc >= 256:
            hit("PM06a_span_high_page")
        if cm.pc == 255 and o == "C" and cm.next_pc == 256:
            hit("PM06b_span_cross_255_256")
        if last and o == "F" and cm.cause == 2:
            hit("PM06c_span_pc_range_511")
    if (dec is not None and o == "F" and cm.cause == 1 and not span and "target" in dec.f
            and dec.f["target"] > 0xFF):
        hit("PM06d_target_bit8_illegal")
    if o == "F":
        hit(f"FT_{CAUSES.get(cm.cause, cm.cause)}")
        if cm.cause == 3:
            hit(f"EV0{cm.subcode}_admit_{SUBS.get(cm.subcode, cm.subcode)}")
            if name == "MON":
                hit("MO06_mon_not_owner")
        if cm.cause == 3 and cm.subcode == 3 and tmr > tm:
            hit("TM04_past_by_half_range")
    if name in WAIT_CLASS:
        if dec is None:
            hit(f"WC01_illegal_{name}")
        hit(f"WC_{name}_{o}" + (f"_{CAUSES.get(cm.cause)}" if o == "F" else ""))
        if last and o == "W":
            hit("WC02_wait_at_last_address")
        if last and o == "F" and cm.cause == 2:
            hit("WC03_pc_range_wait_class")
    if dec is None:
        return
    f = dec.f
    if name in EVENT_OPS:
        if o == "W" and cm.wait_full_inc:
            hit(f"EV07_full_{name}")
            if name in ("EMIT", "EMITR", "EMITX", "EXPECT") and f.get("mask", 1) == 0:
                hit("EV08_full_beats_mask")
            if not _ahead(tmr, tm):
                hit("EV08_full_beats_past")
        if o == "C" and cm.append is not None:
            if cm.lead == 1:
                hit("EV09a_lead_1")
            if cm.lead >= 1 << 30:
                hit("EV09b_lead_ge_2_30")
        if name == "SEND":
            if o == "C" and cm.append is None:
                hit("LU12a_send_dropped")
            if o == "W" and not cm.wait_full_inc:
                hit("LU12b_send_wait_engaged")
                if not _ahead(tmr, tm):
                    hit("WC05_send_wait_beats_drop")
            if o == "F" and p.lu_engaged:
                hit("WC04_send_owner_fault_while_engaged")
    if name == "LINE":
        if o == "W":
            hit("LU12c_line_wait_engaged")
        if o == "F" and cm.cause == 3 and p.lu_engaged:
            hit("WC04_line_owner_fault_while_engaged")
        if o == "F" and cm.cause == 1:
            hit("LU_line_op_illegal")
    if name in ("LDT", "STT"):
        a = (p.regs[k][f["rb"]] & 0xFF) + f["imm"]
        if a >= 256:
            hit("TP01_tape_addr_wraps")
        if a & 0xFF in (0, 255):
            hit(f"TP02_tape_addr_{a & 0xFF}")
        if o == "W":
            hit("LU13_owner_ldt_stt_wait")
    if name == "HALT" and o == "W" and p.lu_owner == k and p.lu_engaged:
        hit("WC06a_halt_wait_lu_engaged")
    if name in ("WAITT", "WAITP", "GETL"):
        if tmr > tm and (tmr - tm) >= HALF:
            hit("TM04_reached_by_half_range")
        if o == "W" and ((tmr - tm) & M32) >= 1 << 30:
            hit("WC07_wait_far_future")
        if o == "C" and name in ("WAITP", "GETL"):
            z = m.ctx[k].z
            hit(f"WC_{name}_C_z{z}")
    if name == "GETI" and o == "W" and p.fifo[k] and p.fifo[k][0].deadline == tm \
            and p.fifo[k][0].kind == 3:
        hit("WC08_geti_wait_sample_retiring")
    if name == "POP":
        if p.push[k] is not None:
            hit(f"HS09_pop_{o}_meets_host_push")
        if o == "W":
            hit("HS06_pop_wait_empty")
    if name == "PUSH":
        if p.pop[k]:
            hit(f"HS10_push_{o}_meets_host_pop")
        if o == "W":
            hit("HS07_push_wait_full")
    if name in ("ADDT", "ADDTR") and o == "C" and m.ctx[k].tmr < tmr:
        hit("TM02_tmr_wraps")
    if name == "MON" and o == "C":
        a, b = cm.mon
        if (b >> 31) and (any(p.early) or any(p.late)):
            hit("MO05_clear_meets_violation")
        if not (a >> 16) & 1 and p.mon_armed[(a >> 29) & 3][0]:
            hit("MO10_rule_rewritten_armed")
        if not (a >> 16) & 1 and a >> 31 and ((a >> 25) & 0xF >= 13 or (a >> 19) & 0xF >= 13):
            hit("MO09_rule_on_pin_13_15")


def discard(m, k: int) -> None:
    """A fetched instruction discarded at its commit tick (§3)."""
    if m.pair_on[k]:
        hit("PM02_paired_discard")
