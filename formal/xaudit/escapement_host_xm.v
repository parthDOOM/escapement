/*
 * escapement_host_xm.v - Exclusion audit (3.4): the host interface against a mutant of it,
 * side by side, as formal/esc_host_env.v sets it: the SPI pins and every core-side input free,
 * the core's run flag modelled exactly (esc_core.v), the live-write grant as project.v forms
 * it (the core's free-slot flag free), the tape grant as project.v forms it (tape_busy free).
 * Every output the chip reads must agree in every cycle, reset included, each under the
 * condition in which it is read (project.v, esc_core.v, esc_cap.v, esc_ctx.v):
 *   the reads: each copy has its own model of the two SRAMs' read-data registers (project.v:
 *   the store reads for the host while stopped, store_re = mem_re & ~mem_space, at
 *   {mem_page, mem_addr}; the tape at a grant, tape_req & ~tape_busy, at mem_addr); a read
 *   both copies make in one cycle at one address returns one shared free value, any other
 *   read a free value of its own, and the core's reads (the store while running, the tape
 *   while tape_busy) a shared free value. So mem_re, tape_req and the read address are not
 *   compared: they act through the data the host then takes (miso, word);
 *   the writes: mem_we, mem_space always, and with mem_we the address and data; a live word's
 *   page, address and data at its grant (imem_wgnt);
 *   TAPE_ACK: its only reader is the capture unit's g_rptr (esc_cap.v: en start | ack | arm,
 *   d start ? 0 : arm ? capt_v : ack_v), modelled per copy (arm and capt_v free, shared), and
 *   rptr compared;
 *   mbx_rx_data in a push cycle and the cycle after (M1: the context's latch bank copies it
 *   then); every other output always.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module escapement_host_xm (
    input wire         clk,
    input wire         rst_n,
    input wire         cs_n_pin,
    input wire         sck_pin,
    input wire         mosi_pin,
    input wire [7:0]   ctx_state,
    input wire [3:0]   irq_pending,
    input wire         fault_valid,
    input wire [31:0]  dbg_rdata,
    input wire [3:0]   mbx_rx_full,
    input wire [127:0] mbx_tx_data,
    input wire [3:0]   mbx_tx_empty,
    input wire         tape_busy,
    input wire         slot_free,
    input wire [31:0]  srd_x, srd_g1, srd_m1, srd_core,   // store read data: shared, own, own, the core's
    input wire [31:0]  trd_x, trd_g1, trd_m1, trd_core,   // tape read data: likewise
    input wire         core_trd,                           // the core reads the tape (tape_busy)
    input wire         cap_arm,                            // an arming CAPT commits
    input wire [7:0]   cap_v                               // its operand's low byte
);
  wire        miso_g, start_g, stop_g, imem_wpend_g, mem_we_g, mem_space_g, mem_re_g;
  wire        tape_req_g, tape_ack_g;
  wire [3:0]  ctx_enable_g, ctx_bank_g, ctx_pair_g, ctx_span_g, irq_clear_g, ctx_stop_g, ctx_start_g;
  wire [1:0]  ctx_under_g, ctx_under_m, ctx_swap_g, ctx_swap_m;
  wire [4:0]  swap_v_g, swap_v_m;
  wire [31:0] entry_pcs_g, mem_wdata_g;
  wire [12:0] pin_owned_g;
  wire [25:0] pin_owner_g;
  wire [7:0]  pin_od_g, ctx_page_g, mem_addr_g, tape_ack_v_g;
  wire [1:0]  mem_page_g, dbg_ctx_g;
  wire [4:0]  dbg_sel_g;
  wire [3:0]  mbx_rx_push_g, mbx_tx_pop_g;
  wire [127:0] mbx_rx_data_g;
  wire        miso_m, start_m, stop_m, imem_wpend_m, mem_we_m, mem_space_m, mem_re_m;
  wire        tape_req_m, tape_ack_m;
  wire [3:0]  ctx_enable_m, ctx_bank_m, ctx_pair_m, ctx_span_m, irq_clear_m, ctx_stop_m, ctx_start_m;
  wire [31:0] entry_pcs_m, mem_wdata_m;
  wire [12:0] pin_owned_m;
  wire [25:0] pin_owner_m;
  wire [7:0]  pin_od_m, ctx_page_m, mem_addr_m, tape_ack_v_m;
  wire [1:0]  mem_page_m, dbg_ctx_m;
  wire [4:0]  dbg_sel_m;
  wire [3:0]  mbx_rx_push_m, mbx_tx_pop_m;
  wire [127:0] mbx_rx_data_m;

`ifdef ESC_HOST_CHECK
  wire [113:0] chk_g, chk_m;
`endif
  // the core's run flag, from the original's strobes (until the copies first differ they
  // are the same, and the first difference is what is checked)
  reg run;
  always @(posedge clk or negedge rst_n)
    if (!rst_n)       run <= 1'b0;
    else if (start_g) run <= 1'b1;
    else if (stop_g)  run <= 1'b0;
  wire wgnt_g = imem_wpend_g & (slot_free | ~run);
  wire wgnt_m = imem_wpend_m & (slot_free | ~run);
  wire tgnt_g = tape_req_g & ~tape_busy;
  wire tgnt_m = tape_req_m & ~tape_busy;

  escapement_host gold (
      .clk(clk), .rst_n(rst_n), .cs_n_pin(cs_n_pin), .sck_pin(sck_pin), .mosi_pin(mosi_pin),
      .miso(miso_g), .start(start_g), .stop(stop_g), .ctx_enable(ctx_enable_g),
      .entry_pcs(entry_pcs_g), .pin_owned(pin_owned_g), .pin_owner(pin_owner_g),
      .pin_od(pin_od_g), .ctx_bank(ctx_bank_g), .ctx_pair(ctx_pair_g),
      .ctx_page(ctx_page_g), .ctx_span(ctx_span_g), .ctx_under(ctx_under_g), .irq_clear(irq_clear_g),
      .ctx_stop(ctx_stop_g), .ctx_start(ctx_start_g), .ctx_swap(ctx_swap_g), .swap_v(swap_v_g), .imem_wpend(imem_wpend_g),
      .imem_wgnt(wgnt_g), .running(run), .ctx_state(ctx_state), .irq_pending(irq_pending),
      .fault_valid(fault_valid), .mem_we(mem_we_g), .mem_addr(mem_addr_g),
      .mem_page(mem_page_g), .mem_wdata(mem_wdata_g), .mem_space(mem_space_g),
      .mem_re(mem_re_g), .mem_rdata(mem_space_g ? tape_rd_g : store_rd_g), .tape_req(tape_req_g), .tape_gnt(tgnt_g),
      .tape_ack(tape_ack_g), .tape_ack_v(tape_ack_v_g), .dbg_ctx(dbg_ctx_g),
      .dbg_sel(dbg_sel_g), .dbg_rdata(dbg_rdata), .mbx_rx_push(mbx_rx_push_g),
      .mbx_rx_data(mbx_rx_data_g), .mbx_rx_full(mbx_rx_full), .mbx_tx_pop(mbx_tx_pop_g),
      .mbx_tx_data(mbx_tx_data), .mbx_tx_empty(mbx_tx_empty)
`ifdef ESC_HOST_CHECK
      , .chk_state(chk_g)
`endif
      );
  escapement_host_m mut (
      .clk(clk), .rst_n(rst_n), .cs_n_pin(cs_n_pin), .sck_pin(sck_pin), .mosi_pin(mosi_pin),
      .miso(miso_m), .start(start_m), .stop(stop_m), .ctx_enable(ctx_enable_m),
      .entry_pcs(entry_pcs_m), .pin_owned(pin_owned_m), .pin_owner(pin_owner_m),
      .pin_od(pin_od_m), .ctx_bank(ctx_bank_m), .ctx_pair(ctx_pair_m),
      .ctx_page(ctx_page_m), .ctx_span(ctx_span_m), .ctx_under(ctx_under_m), .irq_clear(irq_clear_m),
      .ctx_stop(ctx_stop_m), .ctx_start(ctx_start_m), .ctx_swap(ctx_swap_m), .swap_v(swap_v_m), .imem_wpend(imem_wpend_m),
      .imem_wgnt(wgnt_m), .running(run), .ctx_state(ctx_state), .irq_pending(irq_pending),
      .fault_valid(fault_valid), .mem_we(mem_we_m), .mem_addr(mem_addr_m),
      .mem_page(mem_page_m), .mem_wdata(mem_wdata_m), .mem_space(mem_space_m),
      .mem_re(mem_re_m), .mem_rdata(mem_space_m ? tape_rd_m : store_rd_m), .tape_req(tape_req_m), .tape_gnt(tgnt_m),
      .tape_ack(tape_ack_m), .tape_ack_v(tape_ack_v_m), .dbg_ctx(dbg_ctx_m),
      .dbg_sel(dbg_sel_m), .dbg_rdata(dbg_rdata), .mbx_rx_push(mbx_rx_push_m),
      .mbx_rx_data(mbx_rx_data_m), .mbx_rx_full(mbx_rx_full), .mbx_tx_pop(mbx_tx_pop_m),
      .mbx_tx_data(mbx_tx_data), .mbx_tx_empty(mbx_tx_empty)
`ifdef ESC_HOST_CHECK
      , .chk_state(chk_m)
`endif
      );

  // ---- the SRAMs' read-data registers (no reset: a macro's output holds until a read)
  reg  [31:0] store_rd_g, store_rd_m, tape_rd_g, tape_rd_m;
  wire sr_g = ~run & mem_re_g & ~mem_space_g;        // project.v store_re while stopped
  wire sr_m = ~run & mem_re_m & ~mem_space_m;
  wire s_both = sr_g & sr_m & ({mem_page_g, mem_addr_g} == {mem_page_m, mem_addr_m});
  wire t_both = tgnt_g & tgnt_m & (mem_addr_g == mem_addr_m);
  always @(posedge clk) begin
    if (run)       store_rd_g <= srd_core;
    else if (sr_g) store_rd_g <= s_both ? srd_x : srd_g1;
    if (run)       store_rd_m <= srd_core;
    else if (sr_m) store_rd_m <= s_both ? srd_x : srd_m1;
    if (tape_busy) begin if (core_trd) tape_rd_g <= trd_core; end
    else if (tgnt_g) tape_rd_g <= t_both ? trd_x : trd_g1;
    if (tape_busy) begin if (core_trd) tape_rd_m <= trd_core; end
    else if (tgnt_m) tape_rd_m <= t_both ? trd_x : trd_m1;
  end
  // ---- the capture unit's rptr (esc_cap.v g_rptr; start is the host's strobe)
  reg [7:0] rptr_g, rptr_m;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin rptr_g <= 8'd0; rptr_m <= 8'd0; end
    else begin
      if (start_g | tape_ack_g | cap_arm) rptr_g <= start_g ? 8'd0 : cap_arm ? cap_v : tape_ack_v_g;
      if (start_m | tape_ack_m | cap_arm) rptr_m <= start_m ? 8'd0 : cap_arm ? cap_v : tape_ack_v_m;
    end

`ifdef XM_STALE
  // A READ_TAPE word not fetched in time (docs/12: host error is set and the word sent is
  // undefined). From chk_state ({.., cs_s[107:106], sck_s[105:104], sck_d[103], ..,
  // bitcnt[100:98], .., cmd[81:74], idx[73:69], wcnt[68:67], .., gnt_d[32], ..}): undef is
  // set at the edge that loads a word to send (idx 2, or a fourth byte after) whose fetch has
  // not arrived (stale), and cleared at the next such load or a deselect. MISO is compared
  // outside such words.
  function wload(input [113:0] c);
    wload = ~c[107] & c[105] & ~c[103] & (c[100:98] == 3'd7) & (c[81:74] == 8'h14)
          & ((c[73:69] == 5'd2) | ((c[73:69] > 5'd2) & (c[68:67] == 2'd3)));
  endfunction
  wire stale_g = (chk_g[81:74] == 8'h14) & (tape_req_g | chk_g[32]);
  reg undef_g = 1'b0;
  always @(posedge clk)
    if (!rst_n || chk_g[107]) undef_g <= 1'b0;
    else if (wload(chk_g))     undef_g <= stale_g;
`endif

  reg f_past = 1'b0;
  always @(posedge clk) f_past <= 1'b1;
  always @(*) begin
    if (!f_past) assume (!rst_n);
    if (cap_arm) assume (run && !start_g && !stop_g);   // a commit: run, no start or stop
  end
  reg push_d = 1'b0;                                 // a mailbox push at the last edge
  always @(posedge clk) push_d <= rst_n && (mbx_rx_push_g != 4'd0);

  always @(*) begin
`ifdef XM_STALE
    if (!undef_g) assert (miso_g == miso_m);
    assert (start_g == start_m && stop_g == stop_m);
`else
    assert (miso_g == miso_m && start_g == start_m && stop_g == stop_m);
`endif
    assert (ctx_enable_g == ctx_enable_m && entry_pcs_g == entry_pcs_m && pin_owned_g == pin_owned_m);
    assert (pin_owner_g == pin_owner_m && pin_od_g == pin_od_m && ctx_bank_g == ctx_bank_m);
    assert (ctx_pair_g == ctx_pair_m && ctx_page_g == ctx_page_m && ctx_span_g == ctx_span_m && ctx_under_g == ctx_under_m);
    assert (irq_clear_g == irq_clear_m && ctx_stop_g == ctx_stop_m && ctx_start_g == ctx_start_m && ctx_swap_g == ctx_swap_m);
    if (ctx_swap_g != 2'd0) assert (swap_v_g == swap_v_m);
    assert (imem_wpend_g == imem_wpend_m && mem_we_g == mem_we_m && mem_space_g == mem_space_m);
    assert (dbg_ctx_g == dbg_ctx_m && dbg_sel_g == dbg_sel_m);
    assert (mbx_rx_push_g == mbx_rx_push_m && mbx_tx_pop_g == mbx_tx_pop_m);
    if (mem_we_g) assert (mem_addr_g == mem_addr_m && mem_page_g == mem_page_m && mem_wdata_g == mem_wdata_m);
    if (wgnt_g) assert (mem_addr_g == mem_addr_m && mem_page_g == mem_page_m && mem_wdata_g == mem_wdata_m);
    assert (rptr_g == rptr_m);
    if ((mbx_rx_push_g != 4'd0) | push_d) assert (mbx_rx_data_g == mbx_rx_data_m);
  end
endmodule
`default_nettype wire
