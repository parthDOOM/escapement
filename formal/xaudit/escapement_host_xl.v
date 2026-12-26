/*
 * escapement_host_xl.v - Exclusion audit (3.4): the host-interface facts the core miter (esc_core_xm.v)
 * assumes, proved on escapement_host with its SPI pins and every core-side input free.
 *   XL-START  a start strobe comes at least 12 cycles after reset: the command byte needs
 *             the chip-select synchroniser and eight SCK rises, each two cycles or more apart;
 *   XL-DBG    the host takes the core's dbg_rdata only at READ_DBG's second payload byte
 *             (the byte bank's word <= dbg_rdata and next_tx, both at byte_done with idx 2),
 *             and then dbg_ctx and dbg_sel have held for at least 14 cycles and no strobe to
 *             the core (start, stop, ctx_stop, ctx_start, irq_clear, mbx_rx_push, mbx_tx_pop,
 *             tape_ack, mem_we) came in the last 14 cycles, nor a READ_DBG select byte
 *             (lcnt: the selects were loaded at least 14 cycles earlier, changed or not).
 *   XL-GAP    (2026-12-02) a start, stop, ctx_stop or ctx_start strobe comes at least 12 cycles
 *             after reset and after the previous one of them: each is a command frame of its
 *             own (project.v wires all four straight to the core).
 *   XL-LIVE   (2026-12-02) a ctx_stop or ctx_start strobe comes the cycle after one with running
 *             set (CTX_STOP and CTX_START are refused, host error, while not running).
 *   XL-SEL    (2026-12-02) a change of {dbg_ctx, dbg_sel} comes at least 12 cycles after reset and
 *             after the previous change: the selects load only at a READ_DBG select byte.
 * Internal state through the ESC_HOST_CHECK port chk_state (H session): cs_s[107:106],
 * sck_s[105:104], sck_d[103], bitcnt[100:98], cmd[81:74], idx[73:69].
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module escapement_host_xl (
    input wire         clk,
    input wire         rst_n,
    input wire         cs_n_pin, sck_pin, mosi_pin,
    input wire         running,
    input wire [7:0]   ctx_state,
    input wire [3:0]   irq_pending,
    input wire         fault_valid,
    input wire [31:0]  mem_rdata,
    input wire [31:0]  dbg_rdata,
    input wire [3:0]   mbx_rx_full,
    input wire [127:0] mbx_tx_data,
    input wire [3:0]   mbx_tx_empty,
    input wire         tape_gnt,
    input wire         imem_wgnt
);
  wire        start, stop, imem_wpend, mem_we, tape_ack;
  wire [3:0]  ctx_stop, ctx_start, irq_clear, mbx_rx_push, mbx_tx_pop;
  wire [1:0]  dbg_ctx, ctx_swap;
  wire [4:0]  dbg_sel;
  wire [113:0] chk;
  escapement_host u (
      .clk(clk), .rst_n(rst_n), .cs_n_pin(cs_n_pin), .sck_pin(sck_pin), .mosi_pin(mosi_pin),
      .miso(), .start(start), .stop(stop), .ctx_enable(), .entry_pcs(), .pin_owned(), .pin_owner(),
      .pin_od(), .ctx_bank(), .ctx_pair(), .ctx_page(), .ctx_span(), .ctx_under(), .irq_clear(irq_clear),
      .ctx_stop(ctx_stop), .ctx_start(ctx_start), .ctx_swap(ctx_swap), .swap_v(), .imem_wpend(imem_wpend), .imem_wgnt(imem_wgnt),
      .running(running), .ctx_state(ctx_state), .irq_pending(irq_pending), .fault_valid(fault_valid),
      .mem_we(mem_we), .mem_addr(), .mem_page(), .mem_wdata(), .mem_space(), .mem_re(),
      .mem_rdata(mem_rdata), .tape_req(), .tape_gnt(tape_gnt), .tape_ack(tape_ack), .tape_ack_v(),
      .dbg_ctx(dbg_ctx), .dbg_sel(dbg_sel), .dbg_rdata(dbg_rdata), .mbx_rx_push(mbx_rx_push),
      .mbx_rx_data(), .mbx_rx_full(mbx_rx_full), .mbx_tx_pop(mbx_tx_pop), .mbx_tx_data(mbx_tx_data),
      .mbx_tx_empty(mbx_tx_empty), .chk_state(chk));
  reg f_past = 1'b0;
  always @(posedge clk) f_past <= 1'b1;
  always @(*) if (!f_past) assume (!rst_n);

  wire byte_done = ~chk[107] & chk[105] & ~chk[103] & (chk[100:98] == 3'd7);
  wire take_dbg  = byte_done & (chk[81:74] == 8'h30) & (chk[73:69] == 5'd2);
  wire sel_byte  = byte_done & (chk[81:74] == 8'h30) & (chk[73:69] == 5'd1);   // loads the selects
  wire strobe    = start | stop | (ctx_stop != 4'd0) | (ctx_start != 4'd0) | (irq_clear != 4'd0)
                 | (mbx_rx_push != 4'd0) | (mbx_tx_pop != 4'd0) | (ctx_swap != 2'd0) | tape_ack | mem_we;
  reg [4:0] rcnt = 5'd0, scnt = 5'd0, hcnt = 5'd0, lcnt = 5'd0, gcnt = 5'd0;
  reg       run_q = 1'b0;
  wire      gstr = start | stop | (ctx_stop != 4'd0) | (ctx_start != 4'd0) | (ctx_swap != 2'd0);
  reg [6:0] sel_q = 7'd0;
  always @(posedge clk) begin
    rcnt  <= !rst_n ? 5'd0 : (rcnt == 5'd31) ? rcnt : rcnt + 5'd1;
    gcnt  <= (!rst_n || gstr) ? 5'd0 : (gcnt == 5'd31) ? gcnt : gcnt + 5'd1;
    run_q <= running;
    sel_q <= {dbg_ctx, dbg_sel};
    scnt  <= (!rst_n || {dbg_ctx, dbg_sel} != sel_q) ? 5'd0 : (scnt == 5'd31) ? scnt : scnt + 5'd1;
    hcnt  <= (!rst_n || strobe) ? 5'd0 : (hcnt == 5'd31) ? hcnt : hcnt + 5'd1;
    lcnt  <= (!rst_n || sel_byte) ? 5'd0 : (lcnt == 5'd31) ? lcnt : lcnt + 5'd1;
  end
  always @(*) if (f_past && rst_n) begin
    if (start) assert (rcnt >= 5'd12);                           // XL-START
    if (take_dbg) assert (scnt >= 5'd14 && hcnt >= 5'd14 && lcnt >= 5'd14);   // XL-DBG
    if (gstr) assert (gcnt >= 5'd12);                            // XL-GAP
    if (ctx_stop != 4'd0 || ctx_start != 4'd0) assert (run_q);   // XL-LIVE
    if ({dbg_ctx, dbg_sel} != sel_q) assert (scnt >= 5'd12);     // XL-SEL
  end
endmodule
`default_nettype wire
