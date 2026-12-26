/*
 * esc_ctx.v - Escapement per-context state: architectural registers, event FIFO,
 * telemetry, IRQ and host mailboxes (docs/11-SEMANTICS.md).
 *
 * Copyright (c) 2026 Escapement contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * One instance per context. The shared commit stage in esc_core evaluates the
 * committing instruction and drives the w_* write port (broadcast to all
 * contexts); `cm_ok` qualifies it for this context and means outcome COMPLETE.
 * Everything a commit observes is exported combinationally from the state
 * during the current cycle (o_*), so the commit stage can decide on the
 * current cycle's state (sec. 3 "What a commit sees").
 *
 * Event engine (sec. 6.3) runs every edge, independently per context:
 *   due   : head deadline == now           -> retire at this edge
 *   late  : reached(now, head) && != now   -> LATE_HEAD (reported to esc_core)
 * Retirement is suppressed by `fault` or `stop_i` at the same edge (sec. 6.3, 8, 9).
 * Due and late are flip-flops, decided one edge early for the entry that will be
 * the head, against now + 1 (asserted equal to the definitions above, below), so the
 * deadline compare is off the cycle that retires, faults and drives the pins.
 *
 * FIFO entry layout (58 bits): [57:56] kind (0 LINE, 1 DRIVE, 3 SAMPLE),
 * [55:24] deadline, [23:0] payload = instruction bits [23:0] of the queued
 * instruction (DRIVE: mask/value/oe with the effective value; SAMPLE: pin [18:16], dir
 * [15]; LINE: unused, the line unit keeps the SEND command, and the entry only starts it at
 * its deadline).
 */
`default_nettype none
module esc_ctx (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start_i,       // run initialisation at this edge (wins over all)
    input  wire [31:0] start_tmr,     // tmr after a start (0; a restart: the frame base)
    input  wire        stop_i,        // stop at this edge (already masked by start)
    input  wire        run,           // run flag during this cycle
    input  wire [31:0] now_n,         // now + 1 (the core's counter incrementer)
    input  wire [7:0]  sync,          // synchronised input vector during this cycle
    input  wire        cfg_enable,
    input  wire [7:0]  cfg_entry_pc,

    // ---- commit write port (broadcast data, per-context qualifiers) ----
    input  wire        cm_ok,         // COMPLETE commit of this context at this edge
    input  wire        cm_waitfull,   // WAIT caused by a full FIFO (sec. 7.4)
    input  wire        fault,         // this context faults at this edge
    input  wire        w_rd_we,
    input  wire [2:0]  w_rd_idx,
    input  wire [31:0] w_rd_data,
    input  wire        w_z_we,
    input  wire        w_z,
    input  wire        w_c_we,
    input  wire        w_c,
    input  wire        w_sh_we,
    input  wire [31:0] w_sh,
    input  wire        w_lc_we,
    input  wire [15:0] w_lc,
    input  wire        w_tmr_we,
    input  wire [31:0] w_tmr,
    input  wire [8:0]  w_pc,          // next PC (applied on COMPLETE); bit 8 only when spanning
    input  wire        w_lr_we,
    input  wire [8:0]  w_lr,
    input  wire        w_halt,
    input  wire        w_irq,
    input  wire [7:0]  w_irq_code,
    input  wire        w_geti,        // clear ish at this edge
    input  wire        w_push,        // append an event entry
    input  wire [57:0] w_entry,
    input  wire [15:0] w_lead16,      // min(lead, 0xFFFF)
    input  wire        w_rx_pop,
    input  wire        w_tx_push,
    input  wire [31:0] w_tx_data,
    // ---- deferred LDT write (the LDT committed at the previous edge, sec. 7.6)
    input  wire        ld_we,
    input  wire [2:0]  ld_idx,
    input  wire [31:0] ld_data,
    // ---- D-40: the write data of the last edge, from the core's shared flip-flops:
    // the latch banks (esc_lreg) copy these while their gated clock is high
    input  wire [31:0] q_wr,          // w_rd_data, w_sh or w_tx_data, whichever was written
    input  wire [31:0] q_tmr,         // w_tmr
    input  wire [57:0] q_entry,       // w_entry
    input  wire [31:0] q_ld,          // ld_data
    input  wire        q_ld_we,       // ld_we

    // ---- host mailbox side ----
    input  wire        h_rx_push,
    input  wire [31:0] h_rx_data,
    input  wire        h_tx_pop,
    input  wire        h_irq_clear,   // host IRQ clear; a same-edge IRQ commit wins

    // ---- state outputs ----
    output wire [31:0] o_r0,
    output wire [31:0] o_r1,
    output wire [31:0] o_r2,
    output wire [31:0] o_r3,
    output wire [31:0] o_r4,
    output wire [31:0] o_r5,
    // the operand reads of the X stage and the host's: each slot chooses its register, so that
    // one word a port crosses to the core
    input  wire [2:0]  rd_a, rd_b, rd_d,
    output wire [31:0] o_opa, o_opb, o_opd,
    output wire [31:0] o_sh,
    output reg  [15:0] o_lc,
    output wire [31:0] o_tmr,
    output reg  [8:0]  o_pc,
    output reg  [8:0]  o_lr,
    output reg         o_z,
    output reg         o_c,
    output reg  [1:0]  o_state,
    output wire [31:0] o_ish,
    output reg  [2:0]  o_cnt,
    output wire [2:0]  o_cnt_after,   // FIFO occupancy after this edge's retirement
    output reg  [31:0] o_tail_dl,
    output wire        o_late,
    output reg  [15:0] o_min_lead,
    output reg  [2:0]  o_max_occ,
    output reg  [15:0] o_wait_full,
    output reg         o_irq_p,
    output reg  [7:0]  o_irq_code,
    output wire        o_rx_empty,
    output wire        o_rx_full,
    output wire [31:0] o_rx_head,
    output wire        o_tx_empty,
    output wire        o_tx_full,
    output wire [31:0] o_tx_head,
    output wire        o_drv_valid,   // DRIVE retiring at this edge (after suppression)
    output wire [7:0]  o_drv_mask,
    output wire [7:0]  o_drv_val,
    output wire [7:0]  o_drv_oe,
    output wire        o_has_smp,     // a SAMPLE entry is in the FIFO (sec. 7.3 GETI)
    output wire        o_line_ret     // a LINE entry retires at this edge (after suppression)
`ifdef FORMAL
    // formal only: the tick, and the pins this context owns (for H4)
    , input wire [31:0] now, input wire [7:0] f_owned
`endif
`ifdef ESC_ISA_CHECK
    // formal only (formal/esc_isa_check.v): the event FIFO in order, the head at [57:0],
    // each entry {kind, deadline, payload}; entries at and past o_cnt are not in the FIFO
    , output wire [231:0] f_q
    // ... and both mailboxes in order: {tx_cnt, tx 2nd, tx head, rx_cnt, rx 2nd, rx head};
    // words at and past a count are not in the mailbox
    , output wire [131:0] f_mbx
`endif
`ifdef ESC_NI
    // formal only (formal/esc_ni_ind.sby): every flip-flop of this context, for the
    // non-interference miter's inductive invariant
    , output wire [800:0] f_all
`endif
);

  localparam [1:0] ST_IDLE = 2'd0, ST_RUN = 2'd1, ST_HALT = 2'd2, ST_FAULT = 2'd3;
  localparam [1:0] K_LINE = 2'd0, K_DRIVE = 2'd1, K_SAMPLE = 2'd3;

  // ------------------------------------------------------------------ FIFO
  wire [57:0] ent0, ent1, ent2, ent3;   // clock-gated banks, below
  reg [1:0]  head;

  wire [1:0] tail_idx = head + o_cnt[1:0] - 2'd1;
  wire [1:0] wr_idx   = head + o_cnt[1:0];
  always @* begin
    case (tail_idx)
      2'd0:    o_tail_dl = ent0[55:24];
      2'd1:    o_tail_dl = ent1[55:24];
      2'd2:    o_tail_dl = ent2[55:24];
      default: o_tail_dl = ent3[55:24];
    endcase
  end

  // GETI: any valid entry (head .. head+cnt-1) of kind SAMPLE during this cycle
  wire [1:0] rel0 = 2'd0 - head, rel1 = 2'd1 - head, rel2 = 2'd2 - head, rel3 = 2'd3 - head;
  assign o_has_smp = ((ent0[57:56] == K_SAMPLE) & ({1'b0, rel0} < o_cnt)) |
                     ((ent1[57:56] == K_SAMPLE) & ({1'b0, rel1} < o_cnt)) |
                     ((ent2[57:56] == K_SAMPLE) & ({1'b0, rel2} < o_cnt)) |
                     ((ent3[57:56] == K_SAMPLE) & ({1'b0, rel3} < o_cnt));

  // sec. 6.3: retire when head deadline == now; LATE_HEAD when reached and !=. Both are
  // registers: due_q and late_q hold, during this cycle, exactly those two tests.
  reg         due_q, late_q;
  wire        due       = due_q;
  assign      o_late    = late_q;
  assign      o_cnt_after = o_cnt - {2'b0, due};

  wire        kill      = fault | stop_i;
  wire        push      = cm_ok & w_push;

  // The head after this edge: the entry behind the head if the head retires now, else the
  // head; or, if the FIFO empties, the entry pushed at this edge, if any. Its tests for
  // the next cycle run against now + 1. A pushed entry was admitted ahead of now, so it is
  // never late then, and it is due then exactly when its lead is 1.
  reg [31:0] n_dl;
  always @* begin
    case (head + {1'b0, due})
      2'd0:    n_dl = ent0[55:24];
      2'd1:    n_dl = ent1[55:24];
      2'd2:    n_dl = ent2[55:24];
      default: n_dl = ent3[55:24];
    endcase
  end
  wire [31:0] n_diff  = now_n - n_dl;
  wire        n_keep  = (o_cnt_after != 3'd0);
  wire        due_n   = run & (n_keep ? (n_diff == 32'd0) : (push & (w_lead16 == 16'd1)));
  wire        late_n  = run & n_keep & (n_diff != 32'd0) & ~n_diff[31];

  // The head's kind and payload are registered the same way (h_q): the entry that is
  // the head after this edge, or the entry pushed at it (any, if none is pushed: the FIFO
  // is then empty and nothing reads h_q). Equal to the head entry whenever the FIFO is not
  // empty (D3, below), so a retiring DRIVE reaches the pins from flip-flops, not through
  // the entry's latch bank.
  reg [25:0] n_h;
  always @* begin
    case (head + {1'b0, due})
      2'd0:    n_h = {ent0[57:56], ent0[23:0]};
      2'd1:    n_h = {ent1[57:56], ent1[23:0]};
      2'd2:    n_h = {ent2[57:56], ent2[23:0]};
      default: n_h = {ent3[57:56], ent3[23:0]};
    endcase
  end
  wire [25:0] h_q;                       // a bank of its own, below
  wire [25:0] h_n    = n_keep ? n_h : {w_entry[57:56], w_entry[23:0]};
  wire [1:0]  h_kind = h_q[25:24];
  wire [23:0] h_pl   = h_q[23:0];

  // ------------------------------------------------------------------ retirement
  wire       ret_ok     = due & ~kill;
  assign     o_drv_valid = ret_ok & (h_kind == K_DRIVE);
  assign     o_drv_mask  = h_pl[23:16];
  assign     o_drv_val   = h_pl[15:8];
  assign     o_drv_oe    = h_pl[7:0];
  wire       sample_ret = ret_ok & (h_kind == K_SAMPLE);
  assign     o_line_ret = ret_ok & (h_kind == K_LINE);
  wire       s_bit      = sync[h_pl[18:16]];
  wire [31:0] ish_base  = (cm_ok & w_geti) ? 32'd0 : o_ish;
  wire [31:0] ish_next  = ~sample_ret ? ish_base :
                          h_pl[15] ? {ish_base[30:0], s_bit}    // MSB-first
                                   : {s_bit, ish_base[31:1]};   // LSB-first

  // ------------------------------------------------------------------ mailboxes
  // Two words each, in a ring: a word stays in its slot from push to pop (so each
  // slot is written from one source only; the head of an empty mailbox is unspecified).
  wire [31:0] rx0, rx1, tx0, tx1;       // latch banks, below
  reg [1:0]  rx_cnt, tx_cnt;
  reg        rx_rp, tx_rp;              // the head's slot
  assign o_rx_empty = (rx_cnt == 2'd0);
  assign o_rx_full  = (rx_cnt == 2'd2);
  assign o_rx_head  = rx_rp ? rx1 : rx0;
  assign o_tx_empty = (tx_cnt == 2'd0);
  assign o_tx_full  = (tx_cnt == 2'd2);
  assign o_tx_head  = tx_rp ? tx1 : tx0;

  // RX: host pushes (ignored when full during this cycle), context pops. A push lands
  // in the slot after the words left once this edge's pop is done.
  wire       rx_popped = cm_ok & w_rx_pop;
  wire       rx_pushed = h_rx_push & ~o_rx_full;
  wire [1:0] rx_cnt_p  = rx_cnt - {1'b0, rx_popped};
  wire       rx_wi     = rx_rp ^ rx_popped ^ rx_cnt_p[0];
  // TX: context pushes, host pops (ignored when empty during this cycle).
  wire       tx_popped = h_tx_pop & ~o_tx_empty;
  wire       tx_pushed = cm_ok & w_tx_push;
  wire [1:0] tx_cnt_p  = tx_cnt - {1'b0, tx_popped};
  wire       tx_wi     = tx_rp ^ tx_popped ^ tx_cnt_p[0];

  // ------------------------------------------------------------------ registers
  // Five banks, each behind a clock gate (esc_cg) whose enable covers every way the bank can
  // change (D-75). Each enable follows from its bank's own statements:
  //   commit   (63)  start, or a commit of this context
  //   waitfull (16)  start, or a WAIT on a full FIFO
  //   fifo      (7)  start, a kill, the head due or late, a queued event, or a push; with the
  //                  FIFO empty and nothing pushed no test can come true
  //   head     (26)  h_q: start, a push or a retirement. While an event waits, the fifo bank's
  //                  tests run at every edge, but the head stays the same entry
  // The shadow proof below (formal/esc_ctx.sby) shows every register equal to what one block
  // clocked at every edge would load.
  wire en_cm = start_i | cm_ok;
  wire en_wf = start_i | cm_waitfull;
  wire en_fi = start_i | kill | due_q | late_q | (o_cnt != 3'd0) | push;
  //   state     (9)  start, a stop, a fault, a host mailbox access or IRQ clear, or a commit of
  //                  HALT, IRQ, POP or PUSH
  wire en_st = start_i | stop_i | fault | h_irq_clear | rx_pushed | tx_popped
             | (cm_ok & (w_halt | w_irq | w_rx_pop | w_tx_push));
  wire gc_cm, gc_wf, gc_fi, gc_st;   // the banks' clocks
  wire ge_cm, ge_wf, ge_fi, ge_st;   // the enables as the banks' always blocks see them
  esc_cg u_cg_cm (.clk(clk), .en(en_cm), .gclk(gc_cm), .ge(ge_cm));
  esc_cg u_cg_wf (.clk(clk), .en(en_wf), .gclk(gc_wf), .ge(ge_wf));
  esc_cg u_cg_fi (.clk(clk), .en(en_fi), .gclk(gc_fi), .ge(ge_fi));
  esc_cg u_cg_st (.clk(clk), .en(en_st), .gclk(gc_st), .ge(ge_st));

  // ---- commit effects (cm_ok implies no fault and no stop at this edge)
  always @(posedge gc_cm or negedge rst_n) begin
    if (!rst_n) begin
      o_lc <= 16'd0; o_pc <= 9'd0; o_lr <= 9'd0; o_z <= 1'b0; o_c <= 1'b0;
      o_min_lead <= 16'hFFFF; o_max_occ <= 3'd0; o_irq_code <= 8'd0;
    end else if (ge_cm) begin
      if (start_i) begin
        // sec. 9 Start
        o_lc <= 16'd0; o_pc <= {1'b0, cfg_entry_pc}; o_lr <= 9'd0;   // entry PCs are 8 bits
        o_z <= 1'b0; o_c <= 1'b0;
        o_min_lead <= 16'hFFFF; o_max_occ <= 3'd0; o_irq_code <= 8'd0;
      end else if (cm_ok) begin
        if (w_z_we)   o_z   <= w_z;
        if (w_c_we)   o_c   <= w_c;
        if (w_lc_we)  o_lc  <= w_lc;
        if (w_lr_we)  o_lr  <= w_lr;
        o_pc <= w_pc;
        if (w_irq) o_irq_code <= w_irq_code;
        if (w_push) begin
          if (w_lead16 < o_min_lead) o_min_lead <= w_lead16;
          if ((o_cnt_after + 3'd1) > o_max_occ) o_max_occ <= o_cnt_after + 3'd1;
        end
      end
    end
  end

  // ---- WAITs on a full FIFO
  always @(posedge gc_wf or negedge rst_n) begin
    if (!rst_n)              o_wait_full <= 16'd0;
    else if (ge_wf) begin
      if (start_i)           o_wait_full <= 16'd0;
      else if (cm_waitfull && o_wait_full != 16'hFFFF) o_wait_full <= o_wait_full + 16'd1;
    end
  end

  // ---- FIFO
  always @(posedge gc_fi or negedge rst_n) begin
    if (!rst_n) begin
      head <= 2'd0; o_cnt <= 3'd0; due_q <= 1'b0; late_q <= 1'b0;
    end else if (ge_fi) begin
      if (start_i) begin
        head <= 2'd0; o_cnt <= 3'd0; due_q <= 1'b0; late_q <= 1'b0;
      end else if (kill) begin
        o_cnt <= 3'd0;
        due_q <= 1'b0; late_q <= 1'b0;
      end else begin
        o_cnt <= o_cnt - {2'b0, due} + {2'b0, push};
        if (due) head <= head + 2'd1;
        due_q <= due_n; late_q <= late_n;
      end
    end
  end
  esc_greg #(26) g_hq (.clk(clk), .rst_n(rst_n), .en(start_i | (~kill & (push | due))),
                       .d(start_i ? 26'd0 : h_n), .q(h_q));

  // ---- state, IRQ pending and mailbox counts: nine flip-flops
  always @(posedge gc_st or negedge rst_n) begin
    if (!rst_n) begin
      o_state <= ST_IDLE; o_irq_p <= 1'b0;
      rx_cnt <= 2'd0; tx_cnt <= 2'd0; rx_rp <= 1'b0; tx_rp <= 1'b0;
    end else if (!ge_st) begin                 // (never with the gate: it has no edge then)
    end else if (start_i) begin
      o_state <= cfg_enable ? ST_RUN : ST_IDLE; o_irq_p <= 1'b0;
      rx_cnt <= 2'd0; tx_cnt <= 2'd0; rx_rp <= 1'b0; tx_rp <= 1'b0;
    end else begin
      // host IRQ clear, overridden by an IRQ commit at the same edge
      if (h_irq_clear) o_irq_p <= 1'b0;
      if (cm_ok) begin
        if (w_halt) o_state <= ST_HALT;
        if (w_irq)  o_irq_p <= 1'b1;
      end
      // state transitions that override the commit (sec. 8, 9)
      if (stop_i) begin
        if (o_state == ST_RUN) o_state <= ST_HALT;
      end else if (fault) begin
        o_state <= ST_FAULT;
      end
      rx_cnt <= rx_cnt_p + {1'b0, rx_pushed};
      rx_rp  <= rx_rp ^ rx_popped;
      tx_cnt <= tx_cnt_p + {1'b0, tx_pushed};
      tx_rp  <= tx_rp ^ tx_popped;
    end
  end

  // ------------------------------------------------------------------ clock-gated banks
  // Registers written rarely have their own gated clock (esc_greg.v, D-29) instead of an
  // enable mux. Each enable is exactly the condition under which the bank changes
  // (priority: rst_n, then start_i, then the edge's effects); when en is low the bank holds.
  wire       st   = start_i;
  wire       upd = ~start_i;                    // the always block's final else-branch
  wire       ldk0 = ld_we & (ld_idx == 3'd0), ldk1 = ld_we & (ld_idx == 3'd1);
  wire       ldk2 = ld_we & (ld_idx == 3'd2), ldk3 = ld_we & (ld_idx == 3'd3);
  wire       rdw  = cm_ok & w_rd_we;
  wire       ldk4 = ld_we & (ld_idx == 3'd4);
  wire       ldk5 = ld_we & (ld_idx == 3'd5);
  // A deferred LDT write never meets this context's own commit; if it did, LDT wins,
  // as the later assignment did.
  // D-40: the banks below except ish are latches; their
  // dq is the shared write data of the last edge (zero after a start), or the LDT data
  // when that edge's write here was a deferred LDT.
  wire [31:0] d_r  = st ? 32'd0 : ld_we ? ld_data : w_rd_data;
  wire [31:0] dq_r = q_ld_we ? q_ld : q_wr;
  wire        en_r0 = st | (upd & ((rdw & (w_rd_idx == 3'd0)) | ldk0));
  wire        en_r1 = st | (upd & ((rdw & (w_rd_idx == 3'd1)) | ldk1));
  wire        en_r2 = st | (upd & ((rdw & (w_rd_idx == 3'd2)) | ldk2));
  wire        en_r3 = st | (upd & ((rdw & (w_rd_idx == 3'd3)) | ldk3));
  wire        en_r4 = st | (upd & ((rdw & (w_rd_idx == 3'd4)) | ldk4));
  wire        en_r5 = st | (upd & ((rdw & (w_rd_idx == 3'd5)) | ldk5));
  wire        en_sh = st | (upd & cm_ok & w_sh_we);
  wire        en_tmr = st | (upd & cm_ok & w_tmr_we);
  wire [31:0] d_sh = st ? 32'd0 : w_sh, d_tmr = st ? start_tmr : w_tmr;
  esc_lreg #(32) g_r0 (.clk(clk), .rst_n(rst_n), .en(en_r0), .d(d_r), .dq(dq_r), .q(o_r0));
  esc_lreg #(32) g_r1 (.clk(clk), .rst_n(rst_n), .en(en_r1), .d(d_r), .dq(dq_r), .q(o_r1));
  esc_lreg #(32) g_r2 (.clk(clk), .rst_n(rst_n), .en(en_r2), .d(d_r), .dq(dq_r), .q(o_r2));
  esc_lreg #(32) g_r3 (.clk(clk), .rst_n(rst_n), .en(en_r3), .d(d_r), .dq(dq_r), .q(o_r3));
  esc_lreg #(32) g_r4 (.clk(clk), .rst_n(rst_n), .en(en_r4), .d(d_r), .dq(dq_r), .q(o_r4));
  esc_lreg #(32) g_r5 (.clk(clk), .rst_n(rst_n), .en(en_r5), .d(d_r), .dq(dq_r), .q(o_r5));
  function [31:0] reg_of(input [2:0] i, input [255:0] r);
    reg [31:0] lo, hi;
    begin
      lo = i[1] ? (i[0] ? r[96 +: 32] : r[64 +: 32]) : (i[0] ? r[32 +: 32] : r[0 +: 32]);
      hi = i[1] ? (i[0] ? r[224 +: 32] : r[192 +: 32]) : (i[0] ? r[160 +: 32] : r[128 +: 32]);
      reg_of = i[2] ? hi : lo;
    end
  endfunction
  wire [255:0] rf = {32'd0, 32'd0, o_r5, o_r4, o_r3, o_r2, o_r1, o_r0};
  assign o_opa = reg_of(rd_a, rf), o_opb = reg_of(rd_b, rf), o_opd = reg_of(rd_d, rf);
  esc_lreg #(32) g_sh (.clk(clk), .rst_n(rst_n), .en(en_sh), .d(d_sh), .dq(q_wr), .q(o_sh));
  esc_lreg #(32) g_tmr (.clk(clk), .rst_n(rst_n), .en(en_tmr), .d(d_tmr), .dq(q_tmr), .q(o_tmr));
  // ish: the block assigned ish_next every live edge; it differs from o_ish only on a
  // SAMPLE retirement or a GETI clear.
  esc_greg #(32) g_ish (.clk(clk), .rst_n(rst_n),
      .en(st | (upd & (sample_ret | (cm_ok & w_geti)))),
      .d(st ? 32'd0 : ish_next), .q(o_ish));

  // FIFO entries: written only by a push (never by start_i, which only empties the FIFO).
  wire ent_w = upd & ~kill & push;
  esc_lreg #(58) g_ent0 (.clk(clk), .rst_n(rst_n), .en(ent_w & (wr_idx == 2'd0)),
      .d(w_entry), .dq(q_entry), .q(ent0));
  esc_lreg #(58) g_ent1 (.clk(clk), .rst_n(rst_n), .en(ent_w & (wr_idx == 2'd1)),
      .d(w_entry), .dq(q_entry), .q(ent1));
  esc_lreg #(58) g_ent2 (.clk(clk), .rst_n(rst_n), .en(ent_w & (wr_idx == 2'd2)),
      .d(w_entry), .dq(q_entry), .q(ent2));
  esc_lreg #(58) g_ent3 (.clk(clk), .rst_n(rst_n), .en(ent_w & (wr_idx == 2'd3)),
      .d(w_entry), .dq(q_entry), .q(ent3));

  // Mailboxes: start_i resets the counts only; the words hold. The host's word does not
  // change in the cycle after its push (formal/esc_host.sby), so it is its own dq.
  wire en_rx = upd & rx_pushed, en_tx = upd & tx_pushed;
  esc_lreg #(32) g_rx0 (.clk(clk), .rst_n(rst_n), .en(en_rx & ~rx_wi),
      .d(h_rx_data), .dq(h_rx_data), .q(rx0));
  esc_lreg #(32) g_rx1 (.clk(clk), .rst_n(rst_n), .en(en_rx & rx_wi),
      .d(h_rx_data), .dq(h_rx_data), .q(rx1));
  esc_lreg #(32) g_tx0 (.clk(clk), .rst_n(rst_n), .en(en_tx & ~tx_wi),
      .d(w_tx_data), .dq(q_wr), .q(tx0));
  esc_lreg #(32) g_tx1 (.clk(clk), .rst_n(rst_n), .en(en_tx & tx_wi),
      .d(w_tx_data), .dq(q_wr), .q(tx1));

`ifdef ESC_NI
  assign f_all = {o_lc, o_pc, o_lr, o_z, o_c, o_state, o_cnt, o_tail_dl,
                  o_min_lead, o_max_occ, o_wait_full, o_irq_p, o_irq_code,
                  head, due_q, late_q, h_q,
                  rx_cnt, tx_cnt, rx_rp, tx_rp,
                  o_r0, o_r1, o_r2, o_r3, o_r4, o_r5, o_sh, o_tmr, o_ish,
                  ent0, ent1, ent2, ent3, rx0, rx1, tx0, tx1};
`endif

`ifdef FORMAL
`ifndef ESC_CTX_ENV
  // D-40, the latch banks' contract (esc_lreg): after every edge that writes a bank, its
  // dq is the value d had before that edge. Proved in the core's tasks, where the shared
  // flip-flops exist (formal/esc_ctx.sby drives them freely and skips this). The host's
  // side of the RX contract is proved in formal/esc_host.sby.
  reg f_pv = 1'b0;
  always @(posedge clk) f_pv <= 1'b1;
  always @(posedge clk)
    if (f_pv && rst_n && $past(rst_n)) begin
      if ($past(en_r0 | en_r1 | en_r2 | en_r3)) assert (dq_r == $past(d_r));
      if ($past(en_sh))  assert (q_wr == $past(d_sh));
      if ($past(en_tmr)) assert (q_tmr == $past(d_tmr));
      if ($past(ent_w))  assert (q_entry == $past(w_entry));
      if ($past(en_tx))  assert (q_wr == $past(w_tx_data));
    end
  // 7.5: each mailbox holds at most two words. A host push is ignored when the mailbox is
  // full, and the core commits a POP only when the context's RX is not empty, so a count
  // never reaches 3 (here, not in formal/esc_ctx.sby, which drives w_rx_pop freely). The
  // instruction proof (formal/esc_isa_check.v) assumes it, like every assertion proved here,
  // and so checks the mailbox instructions in every state.
  always @(*) if (rst_n) assert (rx_cnt != 2'd3 && tx_cnt != 2'd3);
`endif
`endif

`ifdef FORMAL
`ifdef ESC_CTX_ENV
  // The gated banks equal one block clocked at every edge (D-75; formal/esc_ctx.sby, every
  // input free). The shadow is that block, loading from the real registers at every edge;
  // every gated register equals it after every edge, so a bank whose clock was stopped could
  // not have changed. h_q must equal it while the FIFO holds an entry: with the FIFO empty
  // h_q holds no entry, and every reader of it is qualified by due (retirement) or by the
  // core's c_drv (a retiring DRIVE), and due implies a
  // nonempty FIFO (D1).
  reg [15:0] s_lc, s_min_lead, s_wait_full;
  reg [8:0]  s_pc, s_lr;
  reg [7:0]  s_irq_code;
  reg        s_z, s_c, s_due, s_late;
  reg [2:0]  s_max_occ, s_cnt;
  reg [1:0]  s_head;
  reg [25:0] s_h;
  reg [1:0]  s_state, s_rxc, s_txc;
  reg        s_irqp, s_rxr, s_txr;
  always @(posedge clk) begin
    {s_lc, s_pc, s_lr, s_z, s_c, s_min_lead, s_max_occ, s_irq_code, s_wait_full,
     s_head, s_cnt, s_due, s_late, s_h, s_state, s_irqp, s_rxc, s_txc, s_rxr, s_txr} <=
    {o_lc, o_pc, o_lr, o_z, o_c, o_min_lead, o_max_occ, o_irq_code, o_wait_full,
     head, o_cnt, due_q, late_q, h_q, o_state, o_irq_p, rx_cnt, tx_cnt, rx_rp, tx_rp};
    if (start_i) begin
      s_state <= cfg_enable ? ST_RUN : ST_IDLE; s_irqp <= 1'b0;
      s_rxc <= 2'd0; s_txc <= 2'd0; s_rxr <= 1'b0; s_txr <= 1'b0;
      s_lc <= 16'd0; s_pc <= {1'b0, cfg_entry_pc}; s_lr <= 9'd0; s_z <= 1'b0; s_c <= 1'b0;
      s_head <= 2'd0; s_cnt <= 3'd0; s_due <= 1'b0; s_late <= 1'b0; s_h <= 26'd0;
      s_min_lead <= 16'hFFFF; s_max_occ <= 3'd0; s_wait_full <= 16'd0;
      s_irq_code <= 8'd0;
    end else begin
      if (h_irq_clear) s_irqp <= 1'b0;
      if (cm_ok && w_halt) s_state <= ST_HALT;
      if (cm_ok && w_irq)  s_irqp <= 1'b1;
      if (stop_i) begin
        if (o_state == ST_RUN) s_state <= ST_HALT;
      end else if (fault) s_state <= ST_FAULT;
      s_rxc <= rx_cnt_p + {1'b0, rx_pushed}; s_rxr <= rx_rp ^ rx_popped;
      s_txc <= tx_cnt_p + {1'b0, tx_pushed}; s_txr <= tx_rp ^ tx_popped;
      if (cm_ok) begin
        if (w_z_we)  s_z  <= w_z;
        if (w_c_we)  s_c  <= w_c;
        if (w_lc_we) s_lc <= w_lc;
        if (w_lr_we) s_lr <= w_lr;
        s_pc <= w_pc;
        if (w_irq) s_irq_code <= w_irq_code;
        if (w_push) begin
          if (w_lead16 < o_min_lead) s_min_lead <= w_lead16;
          if ((o_cnt_after + 3'd1) > o_max_occ) s_max_occ <= o_cnt_after + 3'd1;
        end
      end
      if (cm_waitfull && o_wait_full != 16'hFFFF) s_wait_full <= o_wait_full + 16'd1;
      if (kill) begin
        s_cnt <= 3'd0; s_due <= 1'b0; s_late <= 1'b0;
      end else begin
        s_cnt <= o_cnt - {2'b0, due} + {2'b0, push};
        if (due) s_head <= head + 2'd1;
        s_due <= due_n; s_late <= late_n; s_h <= h_n;
      end
    end
  end
  reg f_cg = 1'b0;
  always @(posedge clk) f_cg <= 1'b1;
  always @(posedge clk)
    if (f_cg && rst_n && $past(rst_n)) begin
      cg_cm: assert ({o_lc, o_pc, o_lr, o_z, o_c, o_min_lead, o_max_occ, o_irq_code}
                  == {s_lc, s_pc, s_lr, s_z, s_c, s_min_lead, s_max_occ, s_irq_code});
      cg_wf: assert (o_wait_full == s_wait_full);
      cg_fi: assert ({head, o_cnt, due_q, late_q} == {s_head, s_cnt, s_due, s_late});
      if (o_cnt != 3'd0) cg_fh: assert (h_q == s_h);
      cg_st: assert ({o_state, o_irq_p, rx_cnt, tx_cnt, rx_rp, tx_rp} == {s_state, s_irqp, s_rxc, s_txc, s_rxr, s_txr});
    end
`endif

  // Inductive strengthening for P2 "never late" (esc_core.v), so it can be proved for
  // all time by k-induction (formal/esc_core.sby task `kind`):
  //  H1 every queued deadline is at or after now (within the half range);
  //  H2 queued deadlines strictly increase from head to tail (within the half range);
  //  H3 only a RUNNING context has queued events.
  // With H1+H2 only the head can reach lead 0, and it retires at that edge; admission
  // (P6) keeps both for a new entry; time moving on keeps every lead >= 0.
  wire [57:0] f_ent [0:3];
  assign f_ent[0] = ent0; assign f_ent[1] = ent1; assign f_ent[2] = ent2; assign f_ent[3] = ent3;
  integer fi;
  reg [1:0]  f_slot, f_next;
  reg [31:0] f_lead, f_step;
  // H3 and H4 are proved here and again in the core's PDR task, where they are the
  // lemmas for "a faulted context's pins stay released" (lemma group `faulted`). H1 and
  // H2 are proved only in formal/esc_ctx.sby; the core's PDR task skips them.
  always @(*) if (rst_n) begin
    if (o_state != ST_RUN) assert (o_cnt == 3'd0);           // H3  lemma-group: faulted
    for (fi = 0; fi < 4; fi = fi + 1) begin
      f_slot = head + fi[1:0];
      f_next = head + fi[1:0] + 2'd1;
      f_lead = f_ent[f_slot][55:24] - now;
      f_step = f_ent[f_next][55:24] - f_ent[f_slot][55:24];
`ifndef ESC_CORE_PDR
      if (fi < o_cnt) assert (!f_lead[31]);                                 // H1
      if (fi + 1 < o_cnt) assert (f_step != 32'd0 && !f_step[31]);          // H2
`endif
      // H4 a queued DRIVE only touches pins this context owns (admission OWNER rule)
      if (fi < o_cnt && f_ent[f_slot][57:56] == K_DRIVE)
        assert ((f_ent[f_slot][23:16] & ~f_owned) == 8'd0);  // H4  lemma-group: faulted
    end
  end
`ifndef ESC_CORE_PDR
  always @(*) if (rst_n) assert (o_cnt <= 3'd4);
`endif
`ifdef ESC_AHEAD_CHECK
  // B0n: the tick D1 to D3 are computed for is this context's next one, an understudy's a tick behind the
  // core's (sec. 9.1). esc_ctx_env.v drives now_n itself, so the core's connection is proved here
  // (esc_core.sby ahead); the proofs that assume D1 to D3 rest on it.
  always @(*) if (rst_n) begin ahead_b0n: assert (now_n == now + 32'd1); end
`endif
  // D1, D2: the precomputed tests are the definitions of sec. 6.3. Proved here (from
  // the core's guarantees about a push, B5 among them); the core's PDR task skips them.
  wire [31:0] h_dl        = f_ent[head][55:24];
  wire        nonempty    = (o_cnt != 3'd0);
  wire [31:0] f_late_diff = now - h_dl;
`ifndef ESC_CORE_PDR
  always @(*) if (rst_n) begin
    assert (due_q  == (run & nonempty & (h_dl == now)));                              // D1
    assert (late_q == (run & nonempty & (f_late_diff != 32'd0) & ~f_late_diff[31]));  // D2
    // D3: the registered head is the head entry's kind and payload
    if (nonempty) assert (h_q == {f_ent[head][57:56], f_ent[head][23:0]});            // D3
  end
`endif

`ifdef ESC_CTX_ENV
  // E4: the FIFO holds as many LINE entries as SENDs pushed, less those that retired, since the
  // last start, stop or fault; so a LINE entry retires only for a SEND (esc_line_env.v, L4)
  reg  [2:0] m_ln;
  always @(posedge clk or negedge rst_n)
    if (!rst_n)              m_ln <= 3'd0;
    else if (start_i | kill) m_ln <= 3'd0;
    else                     m_ln <= m_ln + {2'd0, push & (w_entry[57:56] == K_LINE)}
                                     - {2'd0, o_line_ret};
  wire [1:0] ln1 = head + 2'd1, ln2 = head + 2'd2, ln3 = head + 2'd3;
  wire [2:0] e_ln = {2'd0, (o_cnt > 3'd0) & (f_ent[head][57:56] == K_LINE)}
                  + {2'd0, (o_cnt > 3'd1) & (f_ent[ln1][57:56] == K_LINE)}
                  + {2'd0, (o_cnt > 3'd2) & (f_ent[ln2][57:56] == K_LINE)}
                  + {2'd0, (o_cnt > 3'd3) & (f_ent[ln3][57:56] == K_LINE)};
  always @(*) if (rst_n) begin
    e4_count: assert (m_ln == e_ln);
    if (o_line_ret) e4_ret: assert (m_ln != 3'd0);
  end

  // E1: what a retiring SAMPLE does to ish (sec. 6.3), against a model written from that
  // section, not from due (formal/esc_ctx.sby, every input free but admission). The FIFO's contents
  // are the instruction proof's and D1-D3's; the model takes from them only the head entry,
  // and decides itself that it retires at E_t: the FIFO is not empty, the run is on, its
  // deadline is t, and the context neither starts nor faults nor stops at E_t (sec. 6.3, 8, 9;
  // start_i is a run start or a restart, stop_i a run stop or a context stop, which sec. 9
  // treats alike here). A GETI completing at E_t clears ish first, then a retiring SAMPLE
  // shifts in sync_t[pin]: LSB-first (dir 0) from the top, MSB-first from the bottom.
  wire        e_go   = ~start_i & ~kill;
  wire [57:0] e_he   = f_ent[head];
  wire        e_ret  = e_go & run & nonempty & (h_dl == now);             // the head retires
  wire        e_smp  = e_ret & (e_he[57:56] == K_SAMPLE);                 // ... a SAMPLE
  reg  [31:0] m_ish;
  wire [31:0] e_ish0 = (cm_ok & w_geti) ? 32'd0 : m_ish;
  wire        e_bit  = sync[e_he[18:16]];
  // sec. 9: reset and start (a restart included): ish = 0
  always @(posedge clk or negedge rst_n)
    if (!rst_n)       m_ish <= 32'd0;
    else if (start_i) m_ish <= 32'd0;
    else m_ish <= ~e_smp ? e_ish0 : e_he[15] ? {e_ish0[30:0], e_bit} : {e_bit, e_ish0[31:1]};
  always @(*) if (rst_n) assert (o_ish == m_ish);                         // E1
`endif
`endif

`ifdef ESC_ISA_CHECK
  function [57:0] f_slot_of(input [1:0] i, input [57:0] e0, input [57:0] e1, input [57:0] e2,
                            input [57:0] e3);
    f_slot_of = (i == 2'd0) ? e0 : (i == 2'd1) ? e1 : (i == 2'd2) ? e2 : e3;
  endfunction
  assign f_q = {f_slot_of(head + 2'd3, ent0, ent1, ent2, ent3), f_slot_of(head + 2'd2, ent0, ent1, ent2, ent3),
                f_slot_of(head + 2'd1, ent0, ent1, ent2, ent3), f_slot_of(head, ent0, ent1, ent2, ent3)};
  assign f_mbx = {tx_cnt, tx_rp ? tx0 : tx1, o_tx_head, rx_cnt, rx_rp ? rx0 : rx1, o_rx_head};
`endif

endmodule
`default_nettype wire
