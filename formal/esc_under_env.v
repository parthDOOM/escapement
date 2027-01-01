/*
 * The understudy keeps step (4.0, docs/11-SEMANTICS.md 9.1): while neither context of a pair is stopped or
 * restarted, everything the understudy u holds in cycle t + 1 is what its lead k held in cycle t, for every
 * program without the shared units, every input and every host. And the pair's pins are u's copy of them
 * whoever drives, so nothing on them tells which context does.
 *
 * One core. d_* are the core's registers a cycle ago. The invariant has the form of esc_ni_env.v's (the
 * schedule, each pipeline stage, every flip-flop of the context), between u now and k a cycle ago instead
 * of between two copies.
 *
 * What is assumed, and where it comes from:
 *  - the two contexts have the same entry point, bank, pairing and span, and the same program words, in
 *    one page or in two (escasm.understudy);
 *  - the program uses no MON, CAPT or GETC (eschost.live.with_understudy);
 *  - if it uses the line unit (`ours`), no other context does. The unit then works on u's tick: its registers are not
 *    compared, but what u sees of it is what k saw a cycle ago (esc_core.v, lemma-group book), u asks it what k asked
 *    a cycle ago (un_ask), and a pin it claims changes in both copies at once (un_pins);
 *  - a tape word k loads is the one u loads a cycle later: the port is k's in the first cycle and u's in
 *    the second, so nothing writes between the two reads;
 *  - the host strobes a mailbox only when its port shows room or a word, holds a pushed word for one more
 *    cycle, and has no two pushes or pops of a context in consecutive cycles (docs/11 9.1).
 */
`default_nettype none
module esc_under_env (
    input wire         clk, rst_n, start, stop,
    input wire [3:0]   ctx_stop, ctx_start, irq_clear, push, pop,
    input wire [1:0]   ctx_swap,
    input wire [4:0]   swap_v,
    input wire [127:0] pdata,
    input wire [31:0]  imem_rdata, tape_rdata,
    input wire         imem_wr,
    input wire [1:0]   imem_wpage,
    input wire [7:0]   uio_in,
    input wire [4:0]   ib_in,
    input wire [12:0]  pin_h,
    input wire [1:0]   dbg_sel_ctx,
    input wire [4:0]   dbg_sel,
    input wire         tape_host_we, tape_ack,
    input wire [7:0]   tape_ack_v
);
  localparam integer GR = 192, CW = 609 + GR;  // a context's flip-flops: its general registers, all of them
  (* anyconst *) reg         p;                    // the pair
  (* anyconst *) reg [3:0]   ctx_enable, ctx_bank, ctx_pair, ctx_span;
  (* anyconst *) reg [31:0]  entry_pcs;
  (* anyconst *) reg [12:0]  pin_owned;
  (* anyconst *) reg [25:0]  pin_owner;
  (* anyconst *) reg [7:0]   pin_od, ctx_page;
  (* anyconst *) reg [1:0]   ctx_under;
  (* anyconst *) reg         ours;                 // the pair's program may use the line unit
  wire [1:0] k = {p, 1'b0}, u = {p, 1'b1};
  // pair q has an understudy (esc_core.v und), and the context in whose commit cycles the unit of owner o works
  wire [3:0] pr_on  = ctx_pair & ~{ctx_enable[1:0], ctx_enable[3:2]};
  wire [1:0] pr_und = ctx_under & {&ctx_enable[3:2], &ctx_enable[1:0]} & {pr_on[3] ~^ pr_on[2], pr_on[1] ~^ pr_on[0]};
  function [1:0] unit_of(input [1:0] o);
    unit_of = {o[1], o[0] | pr_und[o[1]]};
  endfunction
  always @(*) begin
    assume (pr_und[p]);
    assume (ctx_bank[k] == ctx_bank[u] && ctx_pair[k] == ctx_pair[u] && ctx_span[k] == ctx_span[u]);
    assume (entry_pcs[8*k +: 8] == entry_pcs[8*u +: 8]);
    // pairing and span need the other pair's contexts off: the same for k and u
    assume (ctx_enable[k ^ 2'd2] == ctx_enable[u ^ 2'd2]);
  end

  wire [9:0]    ia;
  wire          re;
  wire [3:0]    rx_full, tx_empty;
  wire [25:0]   pins;
  wire [1:0]    f_fq;
  wire [4*CW-1:0] ca;
  wire [347:0]  fc;
  wire [32:0]   lu;
  wire [144:0]  pk;
  wire [92:0]   fu;
  wire          cm_v, t_we;
  wire [1:0]    cm_c, cm_o;
  wire [31:0]   cm_i, t_wdata;
  wire [7:0]    t_addr;
  esc_core u_core (
      .clk(clk), .rst_n(rst_n), .start(start), .stop(stop), .ctx_stop(ctx_stop), .ctx_start(ctx_start), .ctx_swap(ctx_swap), .swap_v(swap_v),
      .ctx_enable(ctx_enable), .entry_pcs(entry_pcs), .pin_owned(pin_owned), .pin_owner(pin_owner),
      .pin_od(pin_od), .ctx_bank(ctx_bank), .ctx_pair(ctx_pair), .ctx_page(ctx_page), .ctx_span(ctx_span),
      .ctx_under(ctx_under), .imem_addr(ia), .imem_re(re), .imem_free(), .imem_wr(imem_wr), .imem_wpage(imem_wpage),
      .imem_rdata(imem_rdata), .uio_in(uio_in), .uio_out(), .uio_oe(), .ib_in(ib_in), .pin_h(pin_h), .ob_out(),
      .running(), .ctx_state(), .irq_pending(), .fault_valid(), .irq_clear(irq_clear),
      .mbx_rx_push(push), .mbx_rx_data(pdata), .mbx_rx_full(rx_full), .mbx_tx_pop(pop), .mbx_tx_data(),
      .mbx_tx_empty(tx_empty), .dbg_commit_valid(cm_v), .dbg_commit_ctx(cm_c), .dbg_commit_pc(), .dbg_commit_insn(cm_i),
      .dbg_commit_outcome(cm_o), .dbg_post_r0(), .dbg_post_r1(), .dbg_post_r2(), .dbg_post_r3(), .dbg_post_r4(), .dbg_post_r5(), .dbg_post_sh(),
      .dbg_post_lc(), .dbg_post_tmr(), .dbg_post_z(), .dbg_post_c(), .dbg_post_pc(),
      .dbg_sel_ctx(dbg_sel_ctx), .dbg_sel(dbg_sel), .dbg_rdata(),
      .tape_addr(t_addr), .tape_re(), .tape_we(t_we), .tape_wdata(t_wdata), .tape_rdata(tape_rdata), .tape_busy(),
      .tape_host_we(tape_host_we), .tape_ack(tape_ack), .tape_ack_v(tape_ack_v),
      .f_ctx_obs(), .f_pins(pins), .f_fq(f_fq), .f_ctx_all(ca), .f_core(fc), .f_lu(lu), .f_park(pk), .f_und(fu));

  // ---- the core's registers (esc_core.v f_core, f_park, f_und), now and a cycle ago
  wire [3:0] mon_sel;
  wire [1:0] lu_owner;
  wire lu_owned;
  wire [31:0] q_ld;
  wire [3:0] rs_pend;
  wire [3:0] q_ldk;
  wire [2:0] ld_rd;
  wire [1:0] ld_ctx;
  wire ld_v;
  wire [15:0] lead16;
  wire ahd_tail;
  wire rch_tmr;
  wire ahd_now;
  wire [31:0] opb;
  wire [31:0] opa;
  wire illegal;
  wire [52:0] d_op;
  wire p3ok;
  wire [31:0] p3_insn;
  wire p3v;
  wire [31:0] p2_insn;
  wire [8:0] p2_spc;
  wire p2v;
  wire [8:0] p1_spc;
  wire p1v;
  wire [12:0] s2;
  wire [12:0] s1;
  wire [1:0] fq;
  wire [1:0] nq;
  wire [1:0] cq;
  wire [1:0] sq;
  wire [31:0] now;
  wire run;
  wire [3:0] tm_past;
  wire far_tmr;
  assign {far_tmr, tm_past, mon_sel, lu_owner, lu_owned, q_ld, rs_pend, q_ldk, ld_rd, ld_ctx, ld_v,
      lead16, ahd_tail, rch_tmr, ahd_now, opb, opa, illegal, d_op,
      p3ok, p3_insn, p3v, p2_insn, p2_spc, p2v, p1_spc, p1v, s2, s1, fq,
      nq, cq, sq, now, run} = fc;
  wire [1:0]  nq_e = pk[144:143], p1_fq = pk[142:141];
  wire        p1_hit = pk[140];
  wire [3:0]  park = pk[131:128], wq0 = pk[135:132], wq1 = pk[139:136];
  wire [1:0]  hd_push, hd_pop, hd_clr, drv, differ;
  wire [12:0] s3, k_val, k_oe, u_val, u_oe;
  wire [3:0]  live;
  wire        cfgk;                                // a CONFIG that the unit refuses ends the pair at this edge
  wire [7:0]  claimed;
  wire [1:0]  lu_unlike, drv_s;
  wire        evop;
  assign {evop, cfgk, claimed, lu_unlike, drv_s, hd_push, hd_pop, hd_clr, s3, k_val, k_oe, u_val, u_oe, drv, live, differ} = fu;
  reg [3:0] d_mon_sel;
  reg [1:0] d_lu_owner;
  reg  d_lu_owned;
  reg [31:0] d_q_ld;
  reg [3:0] d_rs_pend;
  reg [3:0] d_q_ldk;
  reg [2:0] d_ld_rd;
  reg [1:0] d_ld_ctx;
  reg  d_ld_v;
  reg [15:0] d_lead16;
  reg  d_ahd_tail;
  reg  d_rch_tmr;
  reg  d_ahd_now;
  reg [31:0] d_opb;
  reg [31:0] d_opa;
  reg  d_illegal;
  reg [52:0] d_d_op;
  reg  d_p3ok;
  reg [31:0] d_p3_insn;
  reg  d_p3v;
  reg [31:0] d_p2_insn;
  reg [8:0] d_p2_spc;
  reg  d_p2v;
  reg [8:0] d_p1_spc;
  reg  d_p1v;
  reg [12:0] d_s2;
  reg [12:0] d_s1;
  reg [1:0] d_fq;
  reg [1:0] d_nq;
  reg [1:0] d_cq;
  reg [1:0] d_sq;
  reg [31:0] d_now;
  reg  d_run;
  reg [3:0] d_tm_past;
  reg  d_far_tmr;
  reg         d_p1_hit, d_re;
  reg [1:0]   d_p1_fq, d_fq_f;
  reg [3:0]   d_park, d_push, d_pop, d_clr;
  reg [31:0]  d_hold_k, d_irdata, d_trdata, d_pdata;
  reg [CW-1:0] d_ctx_k;
  reg [12:0]  d_k_val, d_k_oe;
  reg         rd_u, rd_k, d_rd_k;                  // last cycle's fetch, read from the store, was u's (k's)
  always @(posedge clk) begin
    d_mon_sel <= mon_sel;
    d_lu_owner <= lu_owner;
    d_lu_owned <= lu_owned;
    d_q_ld <= q_ld;
    d_rs_pend <= rs_pend;
    d_q_ldk <= q_ldk;
    d_ld_rd <= ld_rd;
    d_ld_ctx <= ld_ctx;
    d_ld_v <= ld_v;
    d_lead16 <= lead16;
    d_ahd_tail <= ahd_tail;
    d_rch_tmr <= rch_tmr;
    d_ahd_now <= ahd_now;
    d_opb <= opb;
    d_opa <= opa;
    d_illegal <= illegal;
    d_d_op <= d_op;
    d_p3ok <= p3ok;
    d_p3_insn <= p3_insn;
    d_p3v <= p3v;
    d_p2_insn <= p2_insn;
    d_p2_spc <= p2_spc;
    d_p2v <= p2v;
    d_p1_spc <= p1_spc;
    d_p1v <= p1v;
    d_s2 <= s2;
    d_s1 <= s1;
    d_fq <= fq;
    d_nq <= nq;
    d_cq <= cq;
    d_sq <= sq;
    d_now <= now;
    d_run <= run;
    d_tm_past <= tm_past;
    d_far_tmr <= far_tmr;
    d_p1_hit <= p1_hit; d_p1_fq <= p1_fq; d_park <= park;
    d_push <= push; d_pop <= pop; d_clr <= irq_clear; d_pdata <= pdata[32*k +: 32];
    d_hold_k <= pk[32*k +: 32]; d_irdata <= imem_rdata; d_trdata <= tape_rdata;
    d_ctx_k <= ca[CW*k +: CW]; d_k_val <= k_val; d_k_oe <= k_oe;
    rd_u <= re & (fq == u); rd_k <= re & (fq == k); d_rd_k <= rd_k;
  end

  reg init = 1'b1;
  always @(posedge clk) init <= 1'b0;
  always @(*) if (init) assume (!rst_n);

  // `st`: cycle 0 of a run. `on`: in step since a run start, at least one cycle ago
  reg  on = 1'b0, st = 1'b0, d_imem_wr = 1'b0;
  // the pins the pair's unit claims, or claimed a cycle ago (a CONFIG writes the pins it claims as it completes)
  wire [12:0] n_claim = (lu_owned && lu_owner == k) ? (ctx_bank[k] ? {claimed[4:0], 8'd0} : {5'd0, claimed}) : 13'd0;
  reg  [12:0] d_claim;
  wire [12:0] l_pins  = n_claim | d_claim;
  wire quiet = !stop && !ctx_stop[k] && !ctx_stop[u] && !ctx_start[k] && !ctx_start[u];
  always @(posedge clk) begin
    st        <= rst_n && start;
    // (... and until the unit refuses a CONFIG, which ends both at one edge)
    on        <= rst_n && !start && quiet && (on || st) && !(cfgk && lu_owner[1] == p);
    d_claim   <= n_claim;
    d_imem_wr <= rst_n && imem_wr;
  end

  // ---- the assumptions of the header
  function ok_insn(input [31:0] w);
    ok_insn = w[31:24] != 8'h36 && w[31:24] != 8'h37 && w[31:24] != 8'h3E
           && (ours || (w[31:24] != 8'h2D && w[31:24] != 8'h3C && w[31:24] != 8'h3D));
  endfunction
  always @(*) begin
    if (rd_k || rd_u) assume (ok_insn(imem_rdata));
    if (ours && run && p3v && cq[1] != p) assume (!d_op[49]);               // (I_LINE)
    if (rd_u && d_rd_k && p1_spc == d_p1_spc) assume (imem_rdata == d_irdata);
    if (ld_v && ld_ctx == u && d_ld_v && d_ld_ctx == k) assume (tape_rdata == d_trdata);
    assume (!(push[k] && rx_full[k]) && !(pop[k] && tx_empty[k]));
    assume (!(push[k] && d_push[k]) && !(pop[k] && d_pop[k]));
    if (d_push[k]) assume (pdata[32*k +: 32] == d_pdata);
    // no program word is written into a page of the pair (while it is in step)
    if ((on || st) && imem_wr) assume (imem_wpage != ctx_page[2*k +: 2] && imem_wpage != ctx_page[2*u +: 2]
                               && imem_wpage != ctx_page[2*(k ^ 2'd2) +: 2] && imem_wpage != ctx_page[2*(u ^ 2'd2) +: 2]);
    // ... nor any at a run start's edge or the one before (a START is a command frame of its own)
    if (start) assume (!imem_wr && !d_imem_wr);
  end

  // ---- the claim
  wire [3:0] pair_on = ctx_pair & ~{ctx_enable[1:0], ctx_enable[3:2]};
  function [1:0] own(input [1:0] s, input [3:0] pr);
    own = pr[s ^ 2'd2] ? (s ^ 2'd2) : s;
  endfunction
  wire [12:0] pp;                                  // the pair's pins
  genvar gp;
  generate
    for (gp = 0; gp < 13; gp = gp + 1) begin : g_own
      assign pp[gp] = pin_owned[gp] & (pin_owner[2*gp + 1] == p);
    end
  endgenerate
  // Every flip-flop of a context (esc_ctx.v f_all) but what is empty and never read: a FIFO entry or a
  // mailbox word past its count, the tail's deadline and the head's copy (h_q) of an empty FIFO. A run
  // start leaves those as the last run did. (GR: the bits of the general registers.)
  function [CW-1:0] in_use(input [CW-1:0] c);
    reg [2:0] cnt; reg [1:0] h, rn, tn; reg rr, tr; integer i; reg [1:0] n;
    begin
      cnt = c[568 + GR +: 3]; h = c[490 + GR +: 2];
      rn = c[460 + GR +: 2]; tn = c[458 + GR +: 2]; rr = c[457 + GR]; tr = c[456 + GR];
      in_use = {CW{1'b1}};
      if (cnt == 3'd0) begin in_use[536 + GR +: 32] = 32'd0; in_use[462 + GR +: 26] = 26'd0; end
      for (i = 0; i < 4; i = i + 1) begin
        n = i[1:0] - h;
        if ({1'b0, n} >= cnt) in_use[302 - 58*i +: 58] = 58'd0;                    // ent0 .. ent3
      end
      if (rn == 2'd0 || (rn == 2'd1 && rr))  in_use[127:96] = 32'd0;               // rx0, rx1
      if (rn == 2'd0 || (rn == 2'd1 && !rr)) in_use[95:64]  = 32'd0;
      if (tn == 2'd0 || (tn == 2'd1 && tr))  in_use[63:32]  = 32'd0;               // tx0, tx1
      if (tn == 2'd0 || (tn == 2'd1 && !tr)) in_use[31:0]   = 32'd0;
    end
  endfunction
  wire [CW-1:0] ctx_u = ca[CW*u +: CW];
  wire [CW-1:0] ctx_m = in_use(ctx_u);
  wire u_p1 = run && own(sq + 2'd2, pair_on) == u;
  wire u_p2 = run && nq == u;
  wire u_p3 = run && cq == u;
  // cycle 0: both contexts as a start leaves them, nothing in flight, no unit owned
  wire [CW-1:0] ctx_k = ca[CW*k +: CW];
  always @(*) if (rst_n && !init) begin
    if (wq0 != 4'd0) ui_wq: assert (d_imem_wr);
    if (st) begin
      us_ctx: assert ((ctx_u & ctx_m) == (ctx_k & ctx_m) && ctx_u[571 + GR +: 2] == 2'd1 && ctx_u[568 + GR +: 3] == 3'd0);
      us_run: assert (run && sq == now[1:0] + 2'd1 && cq == own(sq, pair_on) && nq == own(sq + 2'd1, pair_on)
                      && fq == own(now[1:0], pair_on) && now == 32'd0 && !p1v && !p2v && !p3v);
      us_pin: assert (pins == 26'd0 && {k_val, k_oe, u_val, u_oe} == 52'd0 && drv == 2'd0);
      us_oth: assert (park == 4'd0 && wq0 == 4'd0 && wq1 == 4'd0 && q_ldk == 4'd0 && !ld_v && rs_pend == 4'd0
                      && tm_past == 4'd0 && {hd_push, hd_pop, hd_clr} == 6'd0 && !lu_owned && mon_sel == 4'd0 && !lu[20]
                      && lu[3:1] == 3'd0);
    end
  end
  always @(*) if (rst_n && !init && (on || st)) begin
    // both ask the same of the unit, at every edge that does not end them
    if (quiet && !start && !(cfgk && lu_owner[1] == p)) un_ask: assert (!lu_unlike[p]);
    ui_live: assert ((ctx_u[571 + GR +: 2] != 2'd1 || live[u]) && (ctx_k[571 + GR +: 2] != 2'd1 || live[k]));
    un_flag: assert (!differ[p]);                                         // and the flag stays clear
  end
  always @(*) if (rst_n && !init && on) begin
    un_ctx:  assert ((ctx_u & ctx_m) == (d_ctx_k & ctx_m));                       // every flip-flop of u
    un_pins: assert ((({u_oe, u_val} ^ {d_k_oe, d_k_val}) & {pp & ~l_pins, pp & ~l_pins}) == 26'd0);
    un_lpin: assert ((({u_oe, u_val} ^ {k_oe, k_val}) & {pp & l_pins, pp & l_pins}) == 26'd0);       // the unit's: both at once
    un_out:  assert (((pins ^ {u_oe, u_val}) & {pp, pp}) == 26'd0);               // the pins, whoever drives
    // ---- what carries it
    ui_run:  assert (run && d_run && now == d_now + 32'd1 && sq == now[1:0] + 2'd1 && d_sq == d_now[1:0] + 2'd1
                     && cq == own(sq, pair_on) && d_cq == own(d_sq, pair_on)
                     && nq == own(sq + 2'd1, pair_on) && d_nq == own(d_sq + 2'd1, pair_on)
                     && fq == own(now[1:0], pair_on) && d_fq == own(d_now[1:0], pair_on));
    ui_sync: assert (s3 == d_s2);
    if (u_p1) ui_p1: assert (p1v == d_p1v && (!p1v || p1_spc == d_p1_spc));
    ui_park: assert (park[u] == d_park[k] && !wq0[k] && !wq0[u] && !wq1[k] && !wq1[u]);
    if (park[u]) ui_hold: assert (pk[32*u +: 32] == d_hold_k && ok_insn(d_hold_k));
    if (u_p1) ui_hit: assert (p1_hit == d_p1_hit && (!p1_hit || (p1v && p1_fq == u && d_p1_fq == k
                              && pk[32*u +: 32] == d_hold_k && ok_insn(d_hold_k))));
    if (u_p1 && p1v && !p1_hit) ui_fetch: assert (rd_u && d_rd_k);
    if (u_p2) ui_p2: assert (p2v == d_p2v && (!p2v || ({p2_spc, p2_insn} == {d_p2_spc, d_p2_insn} && ok_insn(p2_insn))));
    if (u_p3) ui_p3: assert (p3v == d_p3v && (!p3v || (ok_insn(p3_insn) &&
        {p3_insn, p3ok, d_op, illegal, opa, opb, ahd_now, rch_tmr, far_tmr, lead16}
        == {d_p3_insn, d_p3ok, d_d_op, d_illegal, d_opa, d_opb, d_ahd_now, d_rch_tmr, d_far_tmr, d_lead16})));
    // (the compare with the FIFO's tail counts only while the FIFO holds an entry)
    if (u_p3 && p3v && ctx_u[568 + GR +: 3] != 3'd0) ui_p3t: assert (ahd_tail == d_ahd_tail);
    ui_ldc:  assert (ld_ctx == d_cq && (!d_ld_v || d_ld_ctx == own(d_sq - 2'd1, pair_on)));     // the slot before
    if (ld_ctx == u) ui_ld: assert (ld_v == (d_ld_v && d_ld_ctx == k) && (!ld_v || ld_rd == d_ld_rd));
    ui_ldk:  assert (q_ldk[u] == d_q_ldk[k] && (!q_ldk[u] || q_ld == d_q_ld));
    ui_rs:   assert (!rs_pend[k] && !rs_pend[u]);
    ui_tp:   assert (tm_past[u] == d_tm_past[k]);
    ui_hd:   assert (hd_push[p] == d_push[k] && hd_pop[p] == d_pop[k] && hd_clr[p] == d_clr[k]);
    // the monitor is not the pair's, the line unit is the pair's or another's, and its tape cycles are its owner's
    ui_mon:  assert (!mon_sel[k] && !mon_sel[u]);
    ui_lu:   assert (!lu_owned || (ours ? lu_owner == k : lu_owner[1] != p));
    if (lu_owned) ui_lub: assert (lu[0] == ctx_bank[lu_owner] || (lu[3:1] == 3'd1 && lu[19:4] == 16'd0));
    if (lu[20]) ui_port: assert (lu_owned && cq == unit_of(lu_owner));
    if (lu[3:1] == 3'd1 || lu[3:1] == 3'd6) ui_el: assert (lu_owned && own(now[1:0] - lu[22:21], pair_on) == unit_of(lu_owner));
    if (lu_owned) ui_en: assert (ctx_enable[lu_owner]);
  end
  // ---- a store of the pair, which k makes in one cycle and u in the next: it is written, whatever ends either of them at
  // either edge, but for one case. If u drives and ends at the very edge of its own store, nobody writes it. And it is
  // written by one of the two alone, but for another: if k drives and ends at the edge after its store, u writes the same
  // word to the same address once more.
  // (dbg_commit_* tell a cycle later what committed. k's edge, u's edge, and the cycle after it, in which this is said.)
  wire       stored = cm_v && cm_i[31:24] == 8'h35 && cm_o == 2'd0;                     // an STT, COMPLETE
  wire       u_ends = stop || ctx_stop[u] || (cfgk && lu_owner[1] == p);
  reg        d_we, d_on, d_ucs, q_k, q_kwe, q_end, q_drv, q_cs, q_kcs;
  reg [39:0] d_word, q_word;
  always @(posedge clk) begin
    d_we <= t_we; d_word <= {t_addr, t_wdata}; d_on <= rst_n && on && !start && !stop; d_ucs <= ctx_stop[u];
    q_k <= rst_n && on && !start && stored && cm_c == k; q_kwe <= d_we; q_word <= d_word;
    q_end <= u_ends; q_drv <= drv[p]; q_cs <= ctx_stop[u] && !stop; q_kcs <= ctx_stop[k];
  end
  wire       q_uwe = stored && cm_c == u && d_we;
  // (u ended at k's own edge, a tick before its own: k drives after it, and writes)
  always @(*) if (rst_n && !init && d_on && d_ucs && stored && cm_c == k) un_uend: assert (d_we);
  always @(*) if (rst_n && !init && q_k) begin
    if (!q_end) un_once: assert (stored && cm_c == u && (q_uwe || q_kwe) && (!(q_uwe && q_kwe) || q_kcs)
                                 && (!q_uwe || d_word == q_word));
    else        un_lost: assert (!q_uwe && (q_kwe || q_drv));
  end

  // whoever drives, in step or not: once the understudy drives, the pins are its own copy
  always @(*) if (rst_n && !init && run && drv[p]) un_drv: assert (((pins ^ {u_oe, u_val}) & {pp, pp}) == 26'd0);

  // the claim is not empty: in step for a while, with an edge made, a fault, and a host word taken
  always @(*) if (rst_n && !init && on) begin
    cv_edge:  cover ((u_oe & pp) != 13'd0);
    cv_fault: cover (ctx_u[571 + GR +: 2] == 2'd3);
    cv_unit:  cover (lu_owned && lu_owner == k && lu[3:1] == 3'd1);              // the pair's CONFIG at work
  end
  always @(*) if (rst_n && !init && q_k) begin
    cv_kend: cover (!q_drv && q_cs && q_kwe);
    cv_twice: cover (q_kwe && q_uwe);                                              // the same word twice
  end
`ifdef ESC_UNDER_LAST
  // esc_under.sby last: the exception of un_lost is real. In a run of this pair alone, nothing else asked of it, a swap
  // makes u the driver, a store of u's is written, and then a stop takes the next one. The task has to fail here. (The
  // program is given, eight NOPs for the swap to find its window in and then STTs, so that the solver gets that far.)
  reg f_urun = 1'b0;
  reg [7:0] f_ia;
  always @(posedge clk) if (re) f_ia <= ia[7:0];
  always @(posedge clk) f_urun <= rst_n && (f_urun || (q_k && q_drv && !q_end && q_uwe));
  always @(*) begin
    assume (!p && !ours && ctx_enable == 4'b0011 && ctx_pair == 4'd0 && ctx_span == 4'd0 && ctx_bank == 4'd0 && ctx_page == 8'd0);
    assume (!stop && !imem_wr && !tape_host_we && ctx_start == 4'd0 && push == 4'd0 && pop == 4'd0 && irq_clear == 4'd0);
    assume (entry_pcs == 32'd0 && uio_in == 8'd0 && ib_in == 5'd0 && pin_h == 13'd0 && !tape_ack && ctx_swap[1] == 1'b0);
    if (rd_k || rd_u) assume (imem_rdata == (f_ia < 8'd8 ? 32'h01000000 : 32'h35000000));
    if (rst_n && !init && q_k && f_urun) na_last: assert (!(q_drv && q_cs && !q_kwe && !q_uwe));
  end
`endif
  always @(*) if (rst_n && !init && run && drv[p] && !live[k] && live[u]) cv_drv: cover ((u_oe & pp) != 13'd0);
endmodule
`default_nettype wire
