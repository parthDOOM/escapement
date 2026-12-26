/*
 * esc_core_xm.v - Exclusion audit (3.4): the core against a mutant of it, side by side,
 * with the two SRAMs modelled and the host's guarantees as assumptions.
 *
 * Environment (what project.v and the host give the core; the cited proofs show it), built as
 * logic that filters free inputs, so the miter has no assumptions at all:
 *   - reset in the first cycle only (rst_n = f_past; why that covers every reset: below);
 *   - the configuration holds still while the core runs (S1, esc_host.sby: the core
 *     proofs' own assumption);
 *   - start only while stopped (the host refuses START during a run, and nothing but a
 *     start sets run), never with stop (two commands), and not in the first 12 cycles after
 *     a reset (the command byte needs two synchroniser edges and eight SCK rises, each at
 *     least two cycles apart: XL-START below proves it on escapement_host);
 *   - a live program write while running only in a free slot (project.v's grant,
 *     imem_wpend & (imem_free | ~running)); a host tape write only while stopped (T1);
 *   - a pushed mailbox word holds in the cycle after the push (M1, esc_host.sby).
 * Everything else (pins, program words, tape data, strobes, selects) is free.
 *
 * The SRAMs: each copy has its own read-data register, loaded by its own reads. A read the
 * two copies make in the same cycle at the same address returns one shared free value;
 * any other read returns a free value of its own (an over-approximation of a memory: any
 * data at all); a read the host makes (the tape while the core does not use it, the store
 * while stopped) is shared. Writes are compared, so they are the same until the first
 * difference. With the read data modelled, a read enable is not compared: an extra read is
 * observable exactly when its data reaches something that is compared.
 *
 * Compared, every cycle (reset included), each under the condition in which it is read:
 *   imem_addr with imem_re while running (the store's address then); imem_free, the pins
 *   (uio_out, uio_oe, ob_out), running, ctx_state, irq_pending, fault_valid, mbx_rx_full,
 *   mbx_tx_empty, mbx_tx_data and tape_busy always; tape_we while tape_busy; tape_addr while
 *   tape_busy and a write, with tape_wdata (a read's address acts through the model); dbg_rdata when dbg_sel and
 *   dbg_sel_ctx have held for 14 cycles and no host strobe came in the last 14 (the host takes
 *   it at READ_DBG's second payload byte, at a byte_done edge eight SCK rises, 16 cycles, after
 *   the select byte set both and after any other byte_done edge, where every strobe is
 *   registered: XL-DBG below). The dbg_commit_* and
 *   dbg_post_* ports are unconnected in project.v.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_core_xm (
    input wire         clk,
    input wire         rst_n_i,
    input wire         start_i,
    input wire         stop_i,
    input wire [3:0]   ctx_stop,
    input wire [3:0]   ctx_start,
    input wire [1:0]   ctx_swap,
    input wire [4:0]   swap_v,
    input wire [3:0]   ctx_enable_i,
    input wire [31:0]  entry_pcs_i,
    input wire [12:0]  pin_owned_i,
    input wire [25:0]  pin_owner_i,
    input wire [7:0]   pin_od_i,
    input wire [3:0]   ctx_bank_i,
    input wire [3:0]   ctx_pair_i,
    input wire [7:0]   ctx_page_i,
    input wire [3:0]   ctx_span_i,
    input wire [1:0]   ctx_under_i,
    input wire         imem_wr_i,
    input wire [1:0]   imem_wpage,
    input wire [7:0]   uio_in,
    input wire [4:0]   ib_in,
    input wire [12:0]  pin_h,
    input wire [3:0]   irq_clear,
    input wire [3:0]   mbx_rx_push,
    input wire [127:0] mbx_rx_data_i,
    input wire [3:0]   mbx_tx_pop,
    input wire [1:0]   dbg_sel_ctx_i,
    input wire [4:0]   dbg_sel_i,
    input wire         tape_host_we_i,
    input wire         tape_ack,
    input wire [7:0]   tape_ack_v,
    // memory models
    input wire [31:0]  ird_x, ird_g1, ird_m1, ird_h,   // store: shared, own, own, host's
    input wire [31:0]  trd_x, trd_g1, trd_m1, trd_h,   // tape: likewise
    input wire         host_trd,                         // the host reads the tape this cycle
    input wire         sel_ev                            // XM_DBGCTX: the host loads its selects
);

  // ---- environment, as logic on the free inputs (no assumptions: ABC's signal
  // correspondence simulates the miter, and constraints stop random simulation at once)
  reg f_past = 1'b0;
  always @(posedge clk) f_past <= 1'b1;
  // Reset in the first cycle only. A later reset puts every register that has one back to
  // its reset value, the state of this first cycle; the registers without one (the SRAM
  // read-data models here) start free and independent in each copy (formalff -ff2anyinit),
  // which covers any values they hold at a later reset. So one reset at the start covers
  // every reset, and random simulation (scorr) gets runs: with rst_n free it almost never
  // sees the 12 reset-free cycles a start needs. (rst_n_i is unused.)
  wire rst_n = f_past;
  reg [4:0] rcnt = 5'd0;                             // cycles out of reset, saturating
  always @(posedge clk) rcnt <= !rst_n ? 5'd0 : (rcnt == 5'd31) ? rcnt : rcnt + 5'd1;
  wire running_g, running_m;
  // start only while stopped, never with stop, not in the first 12 cycles out of reset (XL-START)
  wire start = start_i & ~stop_i & ~running_g & (rcnt >= 5'd12) & rst_n;
  wire stop  = stop_i & rst_n;
  // S1: the configuration holds while running (each field: last cycle's value then)
  reg  [3:0]  q_en = 4'd0, q_bank = 4'd0, q_pair = 4'd0, q_span = 4'd0;
  reg  [31:0] q_pcs = 32'd0;
  reg  [1:0]  q_under = 2'd0;
  reg  [12:0] q_owned = 13'd0;
  reg  [25:0] q_owner = 26'd0;
  reg  [7:0]  q_od = 8'd0, q_page = 8'd0;
  wire [3:0]  ctx_enable = running_g ? q_en   : ctx_enable_i;
  wire [31:0] entry_pcs  = running_g ? q_pcs  : entry_pcs_i;
  wire [12:0] pin_owned  = running_g ? q_owned : pin_owned_i;
  wire [25:0] pin_owner  = running_g ? q_owner : pin_owner_i;
  wire [7:0]  pin_od     = running_g ? q_od   : pin_od_i;
  wire [3:0]  ctx_bank   = running_g ? q_bank : ctx_bank_i;
  wire [3:0]  ctx_pair   = running_g ? q_pair : ctx_pair_i;
  wire [7:0]  ctx_page   = running_g ? q_page : ctx_page_i;
  wire [3:0]  ctx_span   = running_g ? q_span : ctx_span_i;
  wire [1:0]  ctx_under  = running_g ? q_under : ctx_under_i;
  always @(posedge clk)
    {q_en, q_pcs, q_owned, q_owner, q_od, q_bank, q_pair, q_page, q_span, q_under} <=
      {ctx_enable, entry_pcs, pin_owned, pin_owner, pin_od, ctx_bank, ctx_pair, ctx_page, ctx_span, ctx_under};
  wire imem_free_g, imem_free_m;
  wire imem_wr = imem_wr_i & (~running_g | imem_free_g);   // project.v's live-write grant
  wire tape_host_we = tape_host_we_i & ~running_g;          // T1: host tape writes only while stopped
  // M1: a pushed mailbox word holds in the cycle after the push
  reg  [3:0]   push_q = 4'd0;
  reg  [127:0] rxd_q = 128'd0;
  wire [127:0] mbx_rx_data = (push_q != 4'd0) ? rxd_q : mbx_rx_data_i;
  always @(posedge clk) begin push_q <= rst_n ? mbx_rx_push : 4'd0; rxd_q <= mbx_rx_data; end
`ifdef XM_DBGCTX
  // escapement_host_const_4f254f37: the host's dbg_ctx resets to 1, not 0. Both cores are the
  // original; the mutant chip's core sees dbg_sel_ctx = 1 from reset until the host first
  // loads its selects (a READ_DBG select byte, which sets dbg_ctx and dbg_sel together: the
  // free strobe sel_ev), the original's 0 (and dbg_sel 0), as escapement_host resets them.
  reg sel_seen = 1'b0;
  always @(posedge clk) sel_seen <= rst_n & (sel_seen | sel_ev);
  wire [1:0] dbg_sel_ctx   = sel_seen ? dbg_sel_ctx_i : 2'd0;
  wire [4:0] dbg_sel       = sel_seen ? dbg_sel_i : 5'd0;
  wire [1:0] dbg_sel_ctx_m = sel_seen ? dbg_sel_ctx_i : 2'd1;
`else
  wire [1:0] dbg_sel_ctx   = dbg_sel_ctx_i;
  wire [4:0] dbg_sel       = dbg_sel_i;
  wire [1:0] dbg_sel_ctx_m = dbg_sel_ctx_i;
`endif
  wire [9:0]   imem_addr_g, imem_addr_m;
  wire         imem_re_g, imem_re_m;
  wire [7:0]   uio_out_g, uio_out_m, uio_oe_g, uio_oe_m, ctx_state_g, ctx_state_m, tape_addr_g, tape_addr_m;
  wire [4:0]   ob_out_g, ob_out_m;
  wire         fault_valid_g, fault_valid_m;
  wire [3:0]   irq_pending_g, irq_pending_m, mbx_rx_full_g, mbx_rx_full_m, mbx_tx_empty_g, mbx_tx_empty_m;
  wire [127:0] mbx_tx_data_g, mbx_tx_data_m;
  wire [31:0]  dbg_rdata_g, dbg_rdata_m, tape_wdata_g, tape_wdata_m;
  wire         tape_re_g, tape_re_m, tape_we_g, tape_we_m, tape_busy_g, tape_busy_m;
  reg  [31:0]  imem_rdata_g = 32'd0, imem_rdata_m = 32'd0, tape_rdata_g = 32'd0, tape_rdata_m = 32'd0;

  esc_core gold (
      .clk(clk), .rst_n(rst_n), .start(start), .stop(stop), .ctx_stop(ctx_stop), .ctx_start(ctx_start), .ctx_swap(ctx_swap), .swap_v(swap_v),
      .ctx_enable(ctx_enable), .entry_pcs(entry_pcs), .pin_owned(pin_owned), .pin_owner(pin_owner),
      .pin_od(pin_od), .ctx_bank(ctx_bank), .ctx_pair(ctx_pair), .ctx_page(ctx_page), .ctx_span(ctx_span), .ctx_under(ctx_under),
      .imem_addr(imem_addr_g), .imem_re(imem_re_g), .imem_free(imem_free_g), .imem_wr(imem_wr),
      .imem_wpage(imem_wpage), .imem_rdata(imem_rd_g),
      .uio_in(uio_in), .uio_out(uio_out_g), .uio_oe(uio_oe_g), .ib_in(ib_in), .pin_h(pin_h), .ob_out(ob_out_g),
      .running(running_g), .ctx_state(ctx_state_g), .irq_pending(irq_pending_g), .fault_valid(fault_valid_g),
      .irq_clear(irq_clear), .mbx_rx_push(mbx_rx_push), .mbx_rx_data(mbx_rx_data), .mbx_rx_full(mbx_rx_full_g),
      .mbx_tx_pop(mbx_tx_pop), .mbx_tx_data(mbx_tx_data_g), .mbx_tx_empty(mbx_tx_empty_g),
      .dbg_commit_valid(), .dbg_commit_ctx(), .dbg_commit_pc(), .dbg_commit_insn(), .dbg_commit_outcome(),
      .dbg_post_r0(), .dbg_post_r1(), .dbg_post_r2(), .dbg_post_r3(), .dbg_post_sh(), .dbg_post_lc(),
      .dbg_post_tmr(), .dbg_post_z(), .dbg_post_c(), .dbg_post_pc(),
      .dbg_sel_ctx(dbg_sel_ctx), .dbg_sel(dbg_sel), .dbg_rdata(dbg_rdata_g),
      .tape_addr(tape_addr_g), .tape_re(tape_re_g), .tape_we(tape_we_g), .tape_wdata(tape_wdata_g),
      .tape_rdata(tape_rd_g), .tape_busy(tape_busy_g), .tape_host_we(tape_host_we),
      .tape_ack(tape_ack), .tape_ack_v(tape_ack_v));
  esc_core_m mut (
      .clk(clk), .rst_n(rst_n), .start(start), .stop(stop), .ctx_stop(ctx_stop), .ctx_start(ctx_start), .ctx_swap(ctx_swap), .swap_v(swap_v),
      .ctx_enable(ctx_enable), .entry_pcs(entry_pcs), .pin_owned(pin_owned), .pin_owner(pin_owner),
      .pin_od(pin_od), .ctx_bank(ctx_bank), .ctx_pair(ctx_pair), .ctx_page(ctx_page), .ctx_span(ctx_span), .ctx_under(ctx_under),
      .imem_addr(imem_addr_m), .imem_re(imem_re_m), .imem_free(imem_free_m), .imem_wr(imem_wr),
      .imem_wpage(imem_wpage), .imem_rdata(imem_rd_m),
      .uio_in(uio_in), .uio_out(uio_out_m), .uio_oe(uio_oe_m), .ib_in(ib_in), .pin_h(pin_h), .ob_out(ob_out_m),
      .running(running_m), .ctx_state(ctx_state_m), .irq_pending(irq_pending_m), .fault_valid(fault_valid_m),
      .irq_clear(irq_clear), .mbx_rx_push(mbx_rx_push), .mbx_rx_data(mbx_rx_data), .mbx_rx_full(mbx_rx_full_m),
      .mbx_tx_pop(mbx_tx_pop), .mbx_tx_data(mbx_tx_data_m), .mbx_tx_empty(mbx_tx_empty_m),
      .dbg_commit_valid(), .dbg_commit_ctx(), .dbg_commit_pc(), .dbg_commit_insn(), .dbg_commit_outcome(),
      .dbg_post_r0(), .dbg_post_r1(), .dbg_post_r2(), .dbg_post_r3(), .dbg_post_sh(), .dbg_post_lc(),
      .dbg_post_tmr(), .dbg_post_z(), .dbg_post_c(), .dbg_post_pc(),
      .dbg_sel_ctx(dbg_sel_ctx_m), .dbg_sel(dbg_sel), .dbg_rdata(dbg_rdata_m),
      .tape_addr(tape_addr_m), .tape_re(tape_re_m), .tape_we(tape_we_m), .tape_wdata(tape_wdata_m),
      .tape_rdata(tape_rd_m), .tape_busy(tape_busy_m), .tape_host_we(tape_host_we),
      .tape_ack(tape_ack), .tape_ack_v(tape_ack_v));

  // ---- the memories' read-data registers (no reset: a macro's output holds until a read)
  // a macro reads when MEN & REN: rst_n & re & ~we (escapement_sram*.v: men = rst_n & (re | we),
  // ren = re & ~we; the vendor model loads its output only then)
  wire srd_g = rst_n & running_g & imem_re_g & ~imem_wr;   // the core reads the store (project.v)
  wire srd_m = rst_n & running_m & imem_re_m & ~imem_wr;
  wire s_both = srd_g & srd_m & (imem_addr_g == imem_addr_m);
  wire trd_g = rst_n & tape_busy_g & tape_re_g & ~tape_we_g;   // the core reads the tape
  wire trd_m = rst_n & tape_busy_m & tape_re_m & ~tape_we_m;
  wire t_both = trd_g & trd_m & (tape_addr_g == tape_addr_m);
  // The SRAMs are the environment: in the first cycle (reset) both copies see one state, a
  // shared free value. A later reset may find the copies' read-data registers different (one
  // made a read the other did not); every reader takes SRAM data only in the cycle after a read
  // of its own (the fetch: p2_insn with p1v; LDT: q_ld with ld_v; the line unit: ld, cfg_done;
  // the host: gnt_d), so those values are never read: the reset-once model covers it.
  always @(posedge clk)
    if (!f_past) begin
      imem_rdata_g <= ird_h; imem_rdata_m <= ird_h; tape_rdata_g <= trd_h; tape_rdata_m <= trd_h;
    end else begin
      if (!running_g)  imem_rdata_g <= ird_h;          // stopped: the host's reads (shared)
      else if (srd_g)  imem_rdata_g <= s_both ? ird_x : ird_g1;
      if (!running_m)  imem_rdata_m <= ird_h;
      else if (srd_m)  imem_rdata_m <= s_both ? ird_x : ird_m1;
      if (trd_g)                         tape_rdata_g <= t_both ? trd_x : trd_g1;
      else if (!tape_busy_g && host_trd) tape_rdata_g <= trd_h;
      if (trd_m)                         tape_rdata_m <= t_both ? trd_x : trd_m1;
      else if (!tape_busy_m && host_trd) tape_rdata_m <= trd_h;
    end
  wire [31:0] imem_rd_g = f_past ? imem_rdata_g : ird_h, imem_rd_m = f_past ? imem_rdata_m : ird_h;
  wire [31:0] tape_rd_g = f_past ? tape_rdata_g : trd_h, tape_rd_m = f_past ? tape_rdata_m : trd_h;

  // ---- the debug-read window (XL-DBG)
  reg [4:0] scnt = 5'd0;                             // cycles the debug selects have held
  reg [6:0] sel_q = 7'd0;
  always @(posedge clk) begin
    sel_q <= {dbg_sel_ctx, dbg_sel};
`ifdef XM_DBGCTX
    // (and at the select byte itself: XL-DBG's lcnt, cycles since the last READ_DBG select byte)
    scnt  <= (!rst_n || {dbg_sel_ctx, dbg_sel} != sel_q || sel_ev) ? 5'd0 : (scnt == 5'd31) ? scnt : scnt + 5'd1;
`else
    scnt  <= (!rst_n || {dbg_sel_ctx, dbg_sel} != sel_q) ? 5'd0 : (scnt == 5'd31) ? scnt : scnt + 5'd1;
`endif
  end
  // cycles since the last host strobe (each is registered at a byte_done edge, and the host takes
  // dbg_rdata at another, at least eight SCK rises = 16 cycles later: XL-DBG)
  reg [4:0] hcnt = 5'd0;
  wire host_strobe = start | stop | (ctx_stop != 4'd0) | (ctx_start != 4'd0) | (irq_clear != 4'd0)
                   | (mbx_rx_push != 4'd0) | (mbx_tx_pop != 4'd0) | (ctx_swap != 2'd0) | tape_ack | tape_host_we;
  always @(posedge clk) hcnt <= (!rst_n || host_strobe) ? 5'd0 : (hcnt == 5'd31) ? hcnt : hcnt + 5'd1;

  // ---- the miter
  always @(*) begin
    if (running_g && imem_re_g) assert (imem_addr_g == imem_addr_m);
    assert (imem_free_g == imem_free_m);
    assert (uio_out_g == uio_out_m && uio_oe_g == uio_oe_m && ob_out_g == ob_out_m);
    assert (running_g == running_m && ctx_state_g == ctx_state_m);
    assert (irq_pending_g == irq_pending_m && fault_valid_g == fault_valid_m);
    assert (mbx_rx_full_g == mbx_rx_full_m && mbx_tx_empty_g == mbx_tx_empty_m);
    assert (mbx_tx_data_g == mbx_tx_data_m);
    assert (tape_busy_g == tape_busy_m);
    if (tape_busy_g) assert (tape_we_g == tape_we_m);
    if (tape_busy_g && tape_we_g) assert (tape_addr_g == tape_addr_m && tape_wdata_g == tape_wdata_m);
`ifdef XM_DBGCTX
    // (the host takes dbg_rdata only after a READ_DBG select byte: sel_seen)
    if (rst_n && sel_seen && scnt >= 5'd14 && hcnt >= 5'd14) assert (dbg_rdata_g == dbg_rdata_m);
`else
    if (rst_n && scnt >= 5'd14 && hcnt >= 5'd14) assert (dbg_rdata_g == dbg_rdata_m);
`endif
  end
endmodule
`default_nettype wire
