/*
 * esc_ni_env.v - non-interference between contexts (v1.7, S3), formal only.
 *
 * Two cores with the same configuration and the same inputs on every channel context j
 * (any context, an anyconst) can see: the pins, the tape's read data, run start and stop,
 * j's own CTX_STOP / CTX_START, mailboxes and IRQ clear, and the program words j fetches.
 * Copy B may differ arbitrarily in everything aimed at the other contexts: their CTX_STOP
 * and CTX_START (so their live reloads), their mailboxes and IRQ clears, and the program
 * words only they fetch. Then j's commits, its architectural state and the pins it owns are
 * equal in both copies, every cycle.
 * v2: the store has four pages and both copies have the same ctx_page. The fetch
 * address is {page, PC}, so "the words j fetches" are in j's page (ni_page): if no other
 * context shares j's page, no write outside it changes anything j does. 3.1: a spanning j
 * also fetches from its partner's page (ctx_page[j ^ 2]); the partner is off, and the words
 * j fetches there are j's, the same in both copies, by the same assumption.
 *
 * Channels shared by design are equal by construction (the pins, the tape's contents as
 * read data) or excluded: j does not use the capture unit (CAPT, GETC) or the line unit
 * (LINE, SEND, GETL), whose single instance other contexts may own or configure; the global
 * digest, the first-fault register and the debug reads are not compared.
 * 3.4 (ESC_NI_UNITS, esc_ni_units.sby kind/base): j may also use the line unit (u_line) and
 * the bus timing monitor (u_mon) when no other context claims them: no context other than j
 * has LINE (with u_line) or MON (with u_mon) in its commit stage during a run, in either
 * copy. A unit belongs to its first user in a run and no other context can change it (SEND,
 * LINE OFF/RECV/CRC and GETL fault for a non-owner, and so does a CONFIG while another owns
 * it; MON by a non-owner faults), so the only way in is the claim. The capture unit stays
 * excluded: its drain waits for a free tape port, which every context's LDT and STT takes
 * (11-SEMANTICS 6.5), so its pointer and its overflow depend on the others' timing.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_ni_env (
    input wire         clk,
    input wire         rst_n,
    input wire         start,
    input wire         stop,
    input wire [7:0]   uio_in,
    input wire [4:0]   ib_in,
    input wire [12:0]  pin_h,          // v3: free, the same in both cores (a pin sample)
    input wire [31:0]  tape_rdata,
    input wire         tape_host_we,
    input wire         tape_ack,
    input wire [7:0]   tape_ack_v,
    input wire [1:0]   dbg_sel_ctx,
    input wire [4:0]   dbg_sel,
    // per copy: the program store's read data, and the commands aimed at contexts
    input wire [31:0]  rd_a, rd_b,
    input wire [3:0]   cstop_a, cstop_b, cstart_a, cstart_b, irqc_a, irqc_b,
    input wire [3:0]   push_a, push_b, pop_a, pop_b,
    input wire [1:0]   cswap_a, cswap_b,          // 4.0: a swap, of either pair, in either copy
    input wire [4:0]   swapv_a, swapv_b,
    input wire [127:0] pdata_a, pdata_b,
    // v3.2: live program writes, per copy (their timing follows the other contexts' reloads)
    input wire         wr_a, wr_b,
    input wire [1:0]   wp_a, wp_b
);
  localparam integer GR = 192, CW = 609 + GR;  // a context's flip-flops: its general registers, all of them
  (* anyconst *) reg [1:0]  j;
  wire [3:0]   jb = 4'd1 << j;
  (* anyconst *) reg [3:0]  ctx_enable, ctx_bank, ctx_pair;
  (* anyconst *) reg [31:0] entry_pcs;
  (* anyconst *) reg [12:0] pin_owned;
  (* anyconst *) reg [25:0] pin_owner;
  (* anyconst *) reg [7:0]  pin_od;
  (* anyconst *) reg [7:0]  ctx_page;                 // v2
  (* anyconst *) reg [3:0]  ctx_span;                 // 3.1
  // 4.0: the other pair may have an understudy. j's own pair has none here: a stop of its other
  // context is not hidden from it (docs/11 9.1); formal/esc_under.sby covers that pair.
  (* anyconst *) reg [1:0]  ctx_under;
  // pair q has an understudy (esc_core.v und), and the context in whose commit cycles the unit of owner o works
  wire [3:0] pr_on  = ctx_pair & ~{ctx_enable[1:0], ctx_enable[3:2]};
  wire [1:0] pr_und = ctx_under & {&ctx_enable[3:2], &ctx_enable[1:0]} & {pr_on[3] ~^ pr_on[2], pr_on[1] ~^ pr_on[0]};
  function [1:0] unit_of(input [1:0] o);
    unit_of = {o[1], o[0] | pr_und[o[1]]};
  endfunction
`ifndef ESC_NI_UNDER
  always @(*) assume (!pr_und[j[1]]);
  wire [3:0]   js = jb;                                       // the host lanes that reach j
`elsif ESC_NI_LEAD
  // esc_under_rev.sby: the other way round. j is the lead, and its understudy is one of the contexts whose program,
  // stops, restarts and faults are free in each copy, so either of the two may drive in either copy. The pair's host
  // lane is j's own. The host pushes and pops only when the port, which is the driver's, shows room or a word.
  always @(*) assume (!j[0] && pr_und[j[1]]);
  wire [3:0]   js = jb;
  always @(*) begin
    assume ((cstart_a & jb) == 4'd0);
    assume ((push_a & jb & (rfa | rfb)) == 4'd0);
    assume ((pop_a & jb & (tea | teb)) == 4'd0);
  end
`else
  // esc_under_ni.sby: j is an understudy, and its lead is one of the contexts whose program, faults, stops and
  // restarts are free in each copy. The host's words, pops and clears for the pair go to the lead's lane, so
  // that lane is the same in both. The host uses it only when its port shows room or a word (docs/11 9.1), and
  // j itself is not restarted (its restart may wait for its lead's).
  always @(*) assume (j[0] && pr_und[j[1]]);
  wire [3:0]   js = jb | (jb >> 1);
  always @(*) begin
    assume ((cstart_a & jb) == 4'd0);
    assume ((push_a & js & (rfa | rfb)) == 4'd0 || (push_a & js & (rfa | rfb)) == jb);
    assume ((pop_a & js & (tea | teb)) == 4'd0 || (pop_a & js & (tea | teb)) == jb);
  end
`endif
  wire [3:0]   rfa, rfb, tea, teb;
  wire [92:0]  una, unb;
`ifdef ESC_NI_UNITS
  // 3.4: j may use the line unit (u_line) and/or the monitor (u_mon) that no other context
  // claims (the header)
`include "ni_units.vh"
  (* anyconst *) reg u_line, u_mon;
  // the units' whole state (flip-flops and latches, and the core registers that belong to
  // them), tied by ni_units.ys after flatten; widths from ni_units.vh
  (* keep *) wire [`NI_UNITS_WL-1:0] st_la, st_lb;
  (* keep *) wire [`NI_UNITS_WM-1:0] st_ma, st_mb;
`ifdef ESC_NI_LEAD
  // a lead's request on its way to the unit (esc_lpair g_ev, g_ev_v), tied by ni_lead.ys: {ops, halt, retire, pair}, value
  (* keep *) wire [7:0]  ev_a, ev_b;
  (* keep *) wire [29:0] evv_a, evv_b;
`endif
`else
  wire u_line = 1'b0, u_mon = 1'b0;
`endif

  wire         span_j = ctx_span[j] & ~ctx_enable[j ^ 2'd2];   // 3.1: j spans
  wire [127:0] jl = {{32{js[3]}}, {32{js[2]}}, {32{js[1]}}, {32{js[0]}}};
  // copy B: j's lanes are copy A's, the others free
  wire [3:0]   cstop_bj  = (cstop_a & jb)  | (cstop_b & ~jb);
  wire [3:0]   cstart_bj = (cstart_a & jb) | (cstart_b & ~jb);
  wire [3:0]   irqc_bj   = (irqc_a & js)   | (irqc_b & ~js);
  wire [3:0]   push_bj   = (push_a & js)   | (push_b & ~js);
  wire [3:0]   pop_bj    = (pop_a & js)    | (pop_b & ~js);
  wire [127:0] pdata_bj  = (pdata_a & jl)  | (pdata_b & ~jl);

  wire [9:0]    ia, ib;
  wire          rea, reb;
  wire [1535:0] oa, ob;
  wire [25:0]   pa, pb;
  wire [1:0]    fqa, fqb;
  wire          cva, cvb;
  wire [1:0]    cca, ccb, coa, cob;
  wire [8:0]    cpa, cpb;
  wire [31:0]   cia, cib;

`define NI_CORE(N, RD, CSTOP, CSTART, IRQC, PUSH, PDATA, POP, IA, RE, O, P, FQ, CV, CC, CP, CI, CO, CA, FC, LU, WR, WP, PK, RF, TE, UN, SWP, SWV) \
  esc_core N ( \
      .clk(clk), .rst_n(rst_n), .start(start), .stop(stop), .ctx_stop(CSTOP), .ctx_start(CSTART), .ctx_swap(SWP), .swap_v(SWV), \
      .ctx_enable(ctx_enable), .entry_pcs(entry_pcs), .pin_owned(pin_owned), .pin_owner(pin_owner), \
      .pin_od(pin_od), .ctx_bank(ctx_bank), .ctx_pair(ctx_pair), .ctx_page(ctx_page), .ctx_span(ctx_span), .ctx_under(ctx_under), \
      .imem_addr(IA), .imem_re(RE), .imem_free(), .imem_wr(WR), .imem_wpage(WP), .imem_rdata(RD), \
      .uio_in(uio_in), .uio_out(), .uio_oe(), .ib_in(ib_in), .pin_h(pin_h), .ob_out(), \
      .running(), .ctx_state(), .irq_pending(), .fault_valid(), .irq_clear(IRQC), \
      .mbx_rx_push(PUSH), .mbx_rx_data(PDATA), .mbx_rx_full(RF), .mbx_tx_pop(POP), .mbx_tx_data(), \
      .mbx_tx_empty(TE), \
      .dbg_commit_valid(CV), .dbg_commit_ctx(CC), .dbg_commit_pc(CP), .dbg_commit_insn(CI), \
      .dbg_commit_outcome(CO), \
      .dbg_post_r0(), .dbg_post_r1(), .dbg_post_r2(), .dbg_post_r3(), .dbg_post_r4(), .dbg_post_r5(), .dbg_post_sh(), \
      .dbg_post_lc(), .dbg_post_tmr(), .dbg_post_z(), .dbg_post_c(), .dbg_post_pc(), \
      .dbg_sel_ctx(dbg_sel_ctx), .dbg_sel(dbg_sel), .dbg_rdata(), \
      .tape_addr(), .tape_re(), .tape_we(), .tape_wdata(), .tape_rdata(tape_rdata), .tape_busy(), \
      .tape_host_we(tape_host_we), .tape_ack(tape_ack), .tape_ack_v(tape_ack_v), \
      .f_ctx_obs(O), .f_pins(P), .f_fq(FQ), .f_ctx_all(CA), .f_core(FC), .f_lu(LU), .f_park(PK), .f_und(UN));
  wire [4*CW-1:0] caa, cab;
  wire [347:0]  fca, fcb;
  wire [32:0]   lua, lub;
  wire [144:0]  pka, pkb;
  `NI_CORE(u_a, rd_a, cstop_a, cstart_a, irqc_a, push_a, pdata_a, pop_a, ia, rea, oa, pa, fqa, cva, cca, cpa, cia, coa, caa, fca, lua, wr_a, wp_a, pka, rfa, tea, una, cswap_a, swapv_a)
  `NI_CORE(u_b, rd_b, cstop_bj, cstart_bj, irqc_bj, push_bj, pdata_bj, pop_bj, ib, reb, ob, pb, fqb, cvb, ccb, cpb, cib, cob, cab, fcb, lub, wr_b, wp_b, pkb, rfb, teb, unb, cswap_b, swapv_b)
  // v3.2: a live write goes into another context's page, never one j fetches from (j's words
  // are the same in both copies: the precondition above, now with the writes in view)
  wire [1:0] pg_j = ctx_page[2*j +: 2], pg_jp = ctx_page[2*(j ^ 2'd2) +: 2];
  always @(*) begin
    if (wr_a) assume (wp_a != pg_j && !(span_j && wp_a == pg_jp));
    if (wr_b) assume (wp_b != pg_j && !(span_j && wp_b == pg_jp));
  end

  // The program store: a word fetched for j at the same address in both copies is the same
  // word (j's words are the same in both); every other read is free in each copy.
  reg       fj_a, fj_b;
  reg [9:0] fa_a, fa_b;
  always @(posedge clk) begin
    fj_a <= rea & (fqa == j); fa_a <= ia;
    fj_b <= reb & (fqb == j); fa_b <= ib;
  end
  always @(*) if (fj_a && fj_b && fa_a == fa_b) assume (rd_a == rd_b);
  // the exclusions: j's own words use neither the capture unit, nor the line unit, nor (v3)
  // the bus timing monitor's MON. Both units belong to their first user in a run, a race
  // the other contexts' timing decides. GETM stays in: j owns neither unit, so every GETM
  // must read 0 (0-2 the monitor, 3/4 the line unit) whatever the owners do. (3.4,
  // ESC_NI_UNITS: with u_line or u_mon, j may use that unit, which no other context claims;
  // ni_ok_insn.)
  // j's words: never CAPT (36) or GETC (37); SEND (2D), LINE (3C), GETL (3D) only with
  // u_line; MON (3E) only with u_mon (3.4)
  function ni_ok_insn(input [31:0] w);
    ni_ok_insn = w[31:24] != 8'h36 && w[31:24] != 8'h37
              && (u_line || (w[31:24] != 8'h2D && w[31:24] != 8'h3C && w[31:24] != 8'h3D))
              && (u_mon || w[31:24] != 8'h3E);
  endfunction
  always @(*) if (fj_a) assume (ni_ok_insn(rd_a));

  reg init = 1'b1;
  always @(posedge clk) init <= 1'b0;
  always @(*) if (init) assume (!rst_n);

  // j's physical pins
  wire [12:0] own_j;
  genvar gp;
  generate
    for (gp = 0; gp < 13; gp = gp + 1) begin : g_own
`ifdef ESC_NI_UNDER
      assign own_j[gp] = pin_owned[gp] & (pin_owner[2*gp + 1] == j[1]);       // the pair's
`else
      assign own_j[gp] = pin_owned[gp] & (pin_owner[2*gp +: 2] == j);
`endif
    end
  endgenerate

  reg f_past = 1'b0;
  always @(posedge clk) f_past <= 1'b1;
  always @(*) if (f_past && rst_n && !init) begin
    ni_state: assert (oa[384*j +: 384] == ob[384*j +: 384]);
`ifndef ESC_NI_UNDER
    ni_pins:  assert (((pa ^ pb) & {own_j, own_j}) == 26'd0);
    // (4.0, esc_core.v f_und: the other pair's own pin copies, k_val to u_oe, never hold one of j's pins)
    inv_kpin: assert (((una[59:8] | unb[59:8]) & {4{own_j}}) == 52'd0);
`else
    // (esc_core.v f_und: the understudy's own copy of the pair's pins, its host strobes and its inputs)
`ifdef ESC_NI_LEAD
    if (!u_line || una[2 + j]) ni_pins: assert (((una[59:34] ^ unb[59:34]) & {own_j, own_j}) == 26'd0);      // the lead's
`else
    if (!u_line || una[2 + j]) ni_pins: assert (((una[33:8] ^ unb[33:8]) & {own_j, own_j}) == 26'd0);
`endif
    inv_und:  assert (una[72:60] == unb[72:60]
                      && {una[77 + j[1]], una[75 + j[1]], una[73 + j[1]]} == {unb[77 + j[1]], unb[75 + j[1]], unb[73 + j[1]]});
`endif
    ni_commit: assert ((cva && cca == j) == (cvb && ccb == j));
    if (cva && cca == j) ni_record: assert ({cpa, cia, coa} == {cpb, cib, cob});
    // v2: every word j fetches is in j's page, in both copies
    if (fj_a) ni_page: assert (fa_a[9:8] == ctx_page[2*j +: 2]
                               || (span_j && fa_a[9:8] == ctx_page[2*(j ^ 2'd2) +: 2]));
    if (fj_b) ni_page_b: assert (fa_b[9:8] == ctx_page[2*j +: 2]
                                 || (span_j && fa_b[9:8] == ctx_page[2*(j ^ 2'd2) +: 2]));
  end

`ifdef ESC_NI_IND
  // ---- the inductive strengthening (formal/esc_ni_ind.sby) ----------------------------
  // What makes the four lines above hold, stated so that it carries itself from one cycle
  // to the next: the schedule and the input synchronisers are the same in both copies
  // (they depend only on shared inputs); a pipeline stage holding j's instruction holds the
  // same one (stage owners: fetch own(now), p1 own(sq+2), p2 nq, p3 and commit cq, where
  // own() maps a slot to its owner under pair mode); every flip-flop of j's context is the
  // same; j's deferred tape load is the same; and j never owns the line unit (its words
  // use none of its instructions). The core fields, as esc_core.v concatenates them:
  wire [3:0] a_mon_sel;
  wire [1:0] a_lu_owner;
  wire a_lu_owned;
  wire [31:0] a_q_ld;
  wire [3:0] a_rs_pend;
  wire [3:0] a_q_ldk;
  wire [2:0] a_ld_rd;
  wire [1:0] a_ld_ctx;
  wire a_ld_v;
  wire [15:0] a_lead16;
  wire a_ahd_tail;
  wire a_rch_tmr;
  wire a_ahd_now;
  wire [31:0] a_opb;
  wire [31:0] a_opa;
  wire a_illegal;
  wire [52:0] a_d_op;
  wire a_p3ok;
  wire [31:0] a_p3_insn;
  wire a_p3v;
  wire [31:0] a_p2_insn;
  wire [8:0] a_p2_spc;
  wire a_p2v;
  wire [8:0] a_p1_spc;
  wire a_p1v;
  wire [12:0] a_s2;
  wire [12:0] a_s1;
  wire [1:0] a_fq;
  wire [1:0] a_nq;
  wire [1:0] a_cq;
  wire [1:0] a_sq;
  wire [31:0] a_now;
  wire a_run;
  wire [3:0] a_tm_past, b_tm_past;
  wire a_far_tmr, b_far_tmr;
  assign {a_far_tmr, a_tm_past, a_mon_sel, a_lu_owner, a_lu_owned, a_q_ld, a_rs_pend, a_q_ldk, a_ld_rd, a_ld_ctx, a_ld_v,
      a_lead16, a_ahd_tail, a_rch_tmr, a_ahd_now, a_opb, a_opa, a_illegal, a_d_op,
      a_p3ok, a_p3_insn, a_p3v, a_p2_insn, a_p2_spc, a_p2v, a_p1_spc, a_p1v, a_s2, a_s1, a_fq,
      a_nq, a_cq, a_sq, a_now, a_run} = fca;
  wire [3:0] b_mon_sel;
  wire [1:0] b_lu_owner;
  wire b_lu_owned;
  wire [31:0] b_q_ld;
  wire [3:0] b_rs_pend;
  wire [3:0] b_q_ldk;
  wire [2:0] b_ld_rd;
  wire [1:0] b_ld_ctx;
  wire b_ld_v;
  wire [15:0] b_lead16;
  wire b_ahd_tail;
  wire b_rch_tmr;
  wire b_ahd_now;
  wire [31:0] b_opb;
  wire [31:0] b_opa;
  wire b_illegal;
  wire [52:0] b_d_op;
  wire b_p3ok;
  wire [31:0] b_p3_insn;
  wire b_p3v;
  wire [31:0] b_p2_insn;
  wire [8:0] b_p2_spc;
  wire b_p2v;
  wire [8:0] b_p1_spc;
  wire b_p1v;
  wire [12:0] b_s2;
  wire [12:0] b_s1;
  wire [1:0] b_fq;
  wire [1:0] b_nq;
  wire [1:0] b_cq;
  wire [1:0] b_sq;
  wire [31:0] b_now;
  wire b_run;
  assign {b_far_tmr, b_tm_past, b_mon_sel, b_lu_owner, b_lu_owned, b_q_ld, b_rs_pend, b_q_ldk, b_ld_rd, b_ld_ctx, b_ld_v,
      b_lead16, b_ahd_tail, b_rch_tmr, b_ahd_now, b_opb, b_opa, b_illegal, b_d_op,
      b_p3ok, b_p3_insn, b_p3v, b_p2_insn, b_p2_spc, b_p2v, b_p1_spc, b_p1v, b_s2, b_s1, b_fq,
      b_nq, b_cq, b_sq, b_now, b_run} = fcb;
  wire [3:0] pair_on = ctx_pair & ~{ctx_enable[1:0], ctx_enable[3:2]};
  function [1:0] own(input [1:0] s, input [3:0] pr);
    own = pr[s ^ 2'd2] ? (s ^ 2'd2) : s;
  endfunction
  // j's context, every flop (f_all, whose layout is in esc_ctx.v; GR is the bits of its general
  // registers); but h_q (the head's kind and payload, f_all[462 + GR +: 26]) loads the shared commit
  // entry on every cycle its FIFO is empty (o_cnt, f_all[568 + GR +: 3], is 0), whoever
  // commits, and is read only when the FIFO holds an entry: compared only then
  wire [CW-1:0] ctx_ja = caa[CW*j +: CW], ctx_jb = cab[CW*j +: CW];
  wire [CW-1:0] ctx_m  = (ctx_ja[568 + GR +: 3] == 3'd0) ? ~({26{1'b1}} << (462 + GR)) : {CW{1'b1}};
  // v3.2 park fields (esc_core.v f_park)
  wire [1:0] a_nq_e = pka[144:143], b_nq_e = pkb[144:143];
  wire [1:0] a_p1_fq = pka[142:141], b_p1_fq = pkb[142:141];
  wire       a_p1_hit = pka[140], b_p1_hit = pkb[140];
  wire [3:0] a_wq1 = pka[139:136], b_wq1 = pkb[139:136], a_wq0 = pka[135:132], b_wq0 = pkb[135:132];
  wire [3:0] a_park = pka[131:128], b_park = pkb[131:128];
  wire [31:0] a_hold_j = pka[32*j +: 32], b_hold_j = pkb[32*j +: 32];
`ifdef ESC_NI_UNITS
  // 3.4: the other contexts' side, in both copies: while running, no context other than j has
  // a LINE (with u_line) or a MON (with u_mon) in its commit stage. Every program of theirs
  // without those instructions meets it; it is what the host's reload planner checks
  // (sw/eschost/live.py). (I_LINE = 49, I_MON = 51 in esc_core.v's d_op.) The tooth
  // (esc_ni_units.sby tooth, ESC_NI_UNITS_TOOTH) drops it, and must fail.
`ifndef ESC_NI_UNITS_TOOTH
  always @(*) if (!init) begin
`ifndef ESC_NI_UNDER
    if (u_line && a_run && a_p3v && a_cq != j) assume (!a_d_op[49]);
    if (u_line && b_run && b_p3v && b_cq != j) assume (!b_d_op[49]);
`else
    if (u_line && a_run && a_p3v && a_cq[1] != j[1]) assume (!a_d_op[49]);
    if (u_line && b_run && b_p3v && b_cq[1] != j[1]) assume (!b_d_op[49]);
`endif
    if (u_mon  && a_run && a_p3v && a_cq != j) assume (!a_d_op[51]);
    if (u_mon  && b_run && b_p3v && b_cq != j) assume (!b_d_op[51]);
  end
`endif
`endif
`ifdef ESC_NI_UNDER
  // (esc_core.v f_und: drv_s at [80:79], lu_unlike at [82:81], live at [5:2]; I_LINE is d_op[49])
  always @(*) if (!init) begin
    if (!u_line && a_run && a_p3v && a_cq == (j ^ 2'd1)) assume (!a_d_op[49]);
    if (!u_line && b_run && b_p3v && b_cq == (j ^ 2'd1)) assume (!b_d_op[49]);
`ifdef ESC_NI_LEAD                                             // (while the understudy drives, it asks what j asks)
    if (u_line && a_run && una[79 + j[1]]) assume (!una[81 + j[1]]);
    if (u_line && b_run && unb[79 + j[1]]) assume (!unb[81 + j[1]]);
`else
    if (u_line && a_run && !una[79 + j[1]]) assume (!una[81 + j[1]]);
    if (u_line && b_run && !unb[79 + j[1]]) assume (!unb[81 + j[1]]);
`endif
`ifdef ESC_NI_UNITS
    // the two copies are two ways one run can go on, so a run starts from the same chip: the unit's registers that a
    // start leaves (its configuration words, not read before the next CONFIG) are what the runs before left there
    if (u_line && start) assume (st_la == st_lb);
`endif
  end
  wire j_live = una[2 + j];                                    // j has not ended (the same in both copies: ni_live)
`else
  wire j_live = 1'b1;
`endif
  wire j_p1 = a_run && own(a_sq + 2'd2, pair_on) == j;
  wire j_p2 = a_run && a_nq == j;
  wire j_p3 = a_run && a_cq == j;
  always @(*) if (f_past && rst_n && !init) begin
    inv_sched: assert ({a_run, a_now, a_sq, a_cq, a_nq, a_fq, a_s1, a_s2, a_ld_ctx}
                    == {b_run, b_now, b_sq, b_cq, b_nq, b_fq, b_s1, b_s2, b_ld_ctx});
    inv_ctx:   assert ((ctx_ja & ctx_m) == (ctx_jb & ctx_m));
    if (j_p1) inv_p1: assert (a_p1v == b_p1v && (!a_p1v || a_p1_spc == b_p1_spc));
    // the program-store assumption's records (fj_*, fa_*: last cycle's fetch was j's, at this
    // address) agree with the stage that holds that fetch now
    // (3.1: the whole store address, as esc_core forms it: PC bit 8 picks the partner's page)
    // v3.2: j's park state is the same in both copies (no write ever reaches j's pages), and
    // a fetch of j's either read the store in both or took the same held word in both
    inv_park:  assert (a_park[j] == b_park[j] && a_hold_j == b_hold_j
                       && !a_wq0[j] && !a_wq1[j] && !b_wq0[j] && !b_wq1[j]);
    // ... and j's held word is one of j's program words (a WAIT that passed inv_op3), so a
    // parked fetch hands the X stage a word the exclusions hold for (inv_op2)
    if (a_park[j] || (j_p1 && a_p1_hit)) inv_hold: assert (ni_ok_insn(a_hold_j));
    if (j_p1) inv_hit: assert (a_p1_hit == b_p1_hit && (!a_p1_hit || (a_p1v && a_p1_fq == j && b_p1_fq == j)));
    if (j_p1 && a_p1v && !a_p1_hit) inv_fetch: assert (fj_a && fj_b
        && fa_a == {a_p1_spc[8] ? ctx_page[2*(j ^ 2'd2) +: 2] : ctx_page[2*j +: 2], a_p1_spc[7:0]}
        && fa_b == {b_p1_spc[8] ? ctx_page[2*(j ^ 2'd2) +: 2] : ctx_page[2*j +: 2], b_p1_spc[7:0]});
    // the exclusions hold for j's words in flight too (the assumption above applies at fetch)
    if (j_p2 && a_p2v) inv_op2: assert (ni_ok_insn(a_p2_insn));
    if (j_p3 && a_p3v) inv_op3: assert (ni_ok_insn(a_p3_insn));
    if (j_p2) inv_p2: assert (a_p2v == b_p2v && (!a_p2v || {a_p2_spc, a_p2_insn} == {b_p2_spc, b_p2_insn}));
    if (j_p3) inv_p3: assert (a_p3v == b_p3v && (!a_p3v ||
        {a_p3_insn, a_p3ok, a_d_op, a_illegal, a_opa, a_opb, a_ahd_now, a_rch_tmr, a_ahd_tail, a_far_tmr, a_lead16}
        == {b_p3_insn, b_p3ok, b_d_op, b_illegal, b_opa, b_opb, b_ahd_now, b_rch_tmr, b_ahd_tail, b_far_tmr, b_lead16}));
    if (a_ld_ctx == j) inv_ld: assert (a_ld_v == b_ld_v && (!a_ld_v || a_ld_rd == b_ld_rd));
    inv_ldk:   assert (a_q_ldk[j] == b_q_ldk[j] && (!a_q_ldk[j] || a_q_ld == b_q_ld));
    inv_rs:    assert (a_rs_pend[j] == b_rs_pend[j]);
`ifdef ESC_NI_UNDER
    inv_rsu:   assert (!a_rs_pend[j]);                      // (j is not restarted: the assumption above)
`endif
    inv_tpast: assert (a_tm_past[j] == b_tm_past[j]);
`ifndef ESC_NI_UNDER
    if (!u_line) inv_lu: assert (!(a_lu_owned && a_lu_owner == j) && !(b_lu_owned && b_lu_owner == j));
`else
    if (!u_line) inv_lu: assert (!(a_lu_owned && a_lu_owner[1] == j[1]) && !(b_lu_owned && b_lu_owner[1] == j[1]));
    // (nor is a request of the lead on its way: esc_core.v f_und [92], in the understudy's cycle)
    if (!u_line && a_run && a_cq == {j[1], 1'b1}) inv_ev: assert (!una[92] && !unb[92]);
`endif
    if (!u_mon)  inv_mon: assert (!a_mon_sel[j] && !b_mon_sel[j]);
`ifdef ESC_NI_UNITS
    // 3.4: a unit j may use belongs to j or to no one, and is in the same state in both copies
`ifndef ESC_NI_UNDER
    if (u_line) inv_luj: assert ((!a_lu_owned || a_lu_owner == j) && (!b_lu_owned || b_lu_owner == j));
    if (u_line) inv_evj: assert (!una[92] && !unb[92]);              // no request of another pair's lead on its way
`else
    if (u_line && a_run && a_cq[1] != j[1]) inv_evj: assert (!una[92] && !unb[92]);
    if (u_line) inv_luj: assert ((!a_lu_owned || a_lu_owner == {j[1], 1'b0}) && (!b_lu_owned || b_lu_owner == {j[1], 1'b0}));
    ni_live: assert (una[2 + j] == unb[2 + j]);
`ifdef ESC_NI_LEAD
    // (what j has asked of the unit and the unit does not have yet: it is j's own, and the same. The LINE entry that
    // retired is the owner's, whichever pair's request is beside it)
    if (u_line && a_run && j_live) inv_evl: assert ((ev_a[0] == j[1] ? ev_a[7:2] : 6'd0) == (ev_b[0] == j[1] ? ev_b[7:2] : 6'd0)
                                          && ev_a[1] == ev_b[1] && (ev_a[0] != j[1] || ev_a[7:3] == 5'd0 || evv_a == evv_b));
`endif
    inv_run: assert (ctx_ja[571 + GR +: 2] != 2'd1 || una[2 + j]);   // a RUNNING context of the pair is live
`endif
`ifdef ESC_NI_UNDER
    // (an understudy's: during a run, until it ends itself. The unit then goes on or not as its lead does)
    if (u_line && a_run && j_live) inv_lst: assert (st_la == st_lb);
`else
    if (u_line) inv_lst: assert (st_la == st_lb);
`endif
    if (u_mon)  inv_monj: assert ((a_mon_sel & ~jb) == 4'd0 && (b_mon_sel & ~jb) == 4'd0);
    if (u_mon)  inv_mst: assert (st_ma == st_mb);
`endif
    // esc_core's lu_bank lemma without $past (which constrains nothing at an induction's
    // first step): an owned unit in a run either has its owner's bank registered or is
    // loading a CONFIG and drives and releases nothing (lu_mode 1); so its logical pins
    // never land on another context's physical ones
    if (a_run && a_lu_owned) inv_lub_a: assert (lua[0] == ctx_bank[a_lu_owner]
        || (lua[3:1] == 3'd1 && lua[19:4] == 16'd0));
    if (b_run && b_lu_owned) inv_lub_b: assert (lub[0] == ctx_bank[b_lu_owner]
        || (lub[3:1] == 3'd1 && lub[19:4] == 16'd0));
    // (4.0: for a pair with an understudy, the understudy's: unit_of)
    // the line unit takes the tape port only in its owner's commit cycles (TX/RX in own_cyc;
    // CONFIG and CRC words 4k cycles after the owner's op), so never in j's: j's LDT/STT
    // never waits for another context's unit
    if (a_run && lua[20]) inv_port_a: assert (a_lu_owned && a_cq == unit_of(a_lu_owner));
    if (b_run && lub[20]) inv_port_b: assert (b_lu_owned && b_cq == unit_of(b_lu_owner));
    // what makes it carry: a CONFIG or CRC job counts el from the edge after its op, which
    // committed in one of the owner's slots, so own(now - el) is the owner; TX/RX use the port
    // in own_cyc, the owner's own slot, which an enabled owner never lends to its partner
    if (a_run && (lua[3:1] == 3'd1 || lua[3:1] == 3'd6))
      inv_el_a: assert (a_lu_owned && own(a_now[1:0] - lua[22:21], pair_on) == unit_of(a_lu_owner));
    if (b_run && (lub[3:1] == 3'd1 || lub[3:1] == 3'd6))
      inv_el_b: assert (b_lu_owned && own(b_now[1:0] - lub[22:21], pair_on) == unit_of(b_lu_owner));
    if (a_lu_owned) inv_en_a: assert (ctx_enable[a_lu_owner]);
    if (b_lu_owned) inv_en_b: assert (ctx_enable[b_lu_owner]);
  end
`endif
endmodule
