/*
 * esc_host_env.v - S1: the configuration the core runs with never changes during a run
 * (formal only).
 *
 * The core proofs (esc_core.sby) assume that ctx_enable, entry_pcs, pin_owned, pin_owner,
 * pin_od and ctx_bank hold still while the core runs. They come from the host interface,
 * so this harness proves it there: the host's SPI pins and every core-side input are free, and
 * the core's run flag is modelled exactly as esc_core drives it (set the cycle after
 * `start`, cleared after `stop`, start winning). A PASS discharges the core proofs'
 * only environment assumption besides reset. v1.3 adds T1/T2 on the tape port, v1.4 M1.
 * v2 adds ctx_page and ctx_pair, which the core has assumed stable since v1.7, and
 * P1/P2 on a live write (a program word written during a run): until the top grants it a
 * cycle, the word stays pending and its page, address and data hold still. The grant is
 * modelled exactly as project.v forms it, `imem_wpend & (core_imem_free | ~running)`,
 * with the core's free-slot flag left free (esc_top.sby and esc_core.sby cover that side).
 * 3.1 adds ctx_span, which the core assumes stable likewise.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_host_env (
    input wire         clk,
    input wire         rst_n,
    input wire         cs_n_pin,
    input wire         sck_pin,
    input wire         mosi_pin,
    input wire [7:0]   ctx_state,
    input wire [3:0]   irq_pending,
    input wire         fault_valid,
    input wire [31:0]  mem_rdata,
    input wire [31:0]  dbg_rdata,
    input wire [3:0]   mbx_rx_full,
    input wire [127:0] mbx_tx_data,
    input wire [3:0]   mbx_tx_empty,
    input wire         tape_gnt,
    input wire         slot_free     // the core's imem_free: the coming fetch slot is unused
);
  wire        start, stop;
  wire [3:0]  ctx_enable;
  wire [31:0] entry_pcs;
  wire [12:0] pin_owned;
  wire [7:0]  pin_od;
  wire [3:0]  ctx_bank, ctx_pair;
  wire [7:0]  ctx_page;
  wire [3:0]  ctx_span;                    // 3.1
  wire [1:0]  ctx_under;                   // 4.0
  wire [1:0]  mem_page;
  wire        imem_wpend;
  wire [7:0]  mem_addr;
  wire [31:0] mem_wdata;
  wire [25:0] pin_owner;
  wire        mem_we, mem_space, mem_re, tape_req;
  wire [3:0]  rx_push;
  wire [127:0] rx_data;

  // the core's run flag (esc_core.v: `if (start) run <= 1; else if (stop) run <= 0;`)
  reg run;
  always @(posedge clk or negedge rst_n)
    if (!rst_n)     run <= 1'b0;
    else if (start) run <= 1'b1;
    else if (stop)  run <= 1'b0;

  // the live-write grant, as project.v forms it (the core's free flag is the free input)
  wire imem_wgnt = imem_wpend & (slot_free | ~run);

  escapement_host u (
      .clk(clk), .rst_n(rst_n), .cs_n_pin(cs_n_pin), .sck_pin(sck_pin), .mosi_pin(mosi_pin),
      .miso(), .start(start), .stop(stop), .ctx_enable(ctx_enable), .entry_pcs(entry_pcs),
      .pin_owned(pin_owned), .pin_owner(pin_owner), .pin_od(pin_od), .ctx_bank(ctx_bank),
      .ctx_pair(ctx_pair), .ctx_page(ctx_page), .ctx_span(ctx_span), .ctx_under(ctx_under), .imem_wpend(imem_wpend), .imem_wgnt(imem_wgnt),
      .irq_clear(), .ctx_swap(), .swap_v(),
      .running(run), .ctx_state(ctx_state), .irq_pending(irq_pending),
      .fault_valid(fault_valid), .mem_we(mem_we), .mem_addr(mem_addr), .mem_page(mem_page),
      .mem_wdata(mem_wdata), .mem_space(mem_space),
      .mem_re(mem_re), .mem_rdata(mem_rdata), .tape_req(tape_req), .tape_gnt(tape_gnt),
      .tape_ack(), .tape_ack_v(), .dbg_ctx(), .dbg_sel(), .dbg_rdata(dbg_rdata),
      .mbx_rx_push(rx_push), .mbx_rx_data(rx_data), .mbx_rx_full(mbx_rx_full), .mbx_tx_pop(),
      .mbx_tx_data(mbx_tx_data), .mbx_tx_empty(mbx_tx_empty));

  reg f_past = 1'b0;
  always @(posedge clk) f_past <= 1'b1;
  always @(*) if (!f_past) assume (!rst_n);

  // S1, in exactly the form esc_core.v assumes it
  always @(posedge clk)
    if (f_past && rst_n && run) begin
      assert ($stable(ctx_enable));
      assert ($stable(entry_pcs));
      assert ($stable(pin_owned));
      assert ($stable(pin_owner));
      assert ($stable(pin_od));
      assert ($stable(ctx_bank));
      assert ($stable(ctx_pair));
      assert ($stable(ctx_page));
      assert ($stable(ctx_span));
      assert ($stable(ctx_under));
    end
  // P1 (v2) and P2 (C6): a live word that waited a cycle without a grant is still
  // waiting, aimed at the same page and address, with the same data. In the grant cycle the
  // store takes {mem_page, mem_addr} and mem_wdata as they are then; any of them may move at
  // that edge (the next word, IMEM_PAGE), after the write.
  always @(posedge clk)
    if (f_past && rst_n && $past(rst_n) && $past(imem_wpend && !imem_wgnt)) begin
      assert (imem_wpend);
      assert ($stable(mem_page));
      assert ($stable(mem_addr));
      assert ($stable(mem_wdata));
    end
  // P3 (C6) a word still waiting when the run stops is written in the first stopped cycle,
  // and no READ_IMEM is under way then (the stop came from a STOP command), so the store
  // never sees a write and a read together
  always @(*) if (f_past && rst_n && imem_wgnt && !run) assert (!mem_re);

  // T1 (v1.3) the host never writes the tape (or the program store) during a run: the
  // core's port then needs no write arbitration, and a capture drain only ever waits
  // for a host write while stopped. T2 a tape fetch is only requested by a tape command.
  always @(*) if (f_past && rst_n) begin
    if (run) assert (!mem_we);
    if (tape_req) assert (mem_space && !mem_we);
  end

  // M1 (D-40) a pushed mailbox word stays on mbx_rx_data for the two cycles after the push's: the
  // context's latch bank copies it in the first, and an understudy's, which takes the push an edge
  // later (docs/11 9.1), in the second (esc_ctx.v)
  reg f_push1;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) f_push1 <= 1'b0; else f_push1 <= (rx_push != 4'd0);
  always @(posedge clk)
    if (f_past && rst_n && $past(rst_n) && $past(rx_push != 4'd0 || f_push1)) assert ($stable(rx_data));

  // reachability: a configuration is written, and a run starts afterwards
  always @(posedge clk) if (f_past && rst_n) begin
    cover ($changed(pin_owned) && !run);
    cover ($rose(run) && pin_owned != 13'd0);
    cover ($rose(run) && ctx_bank != 4'd0 && pin_owned[12:8] != 5'd0);   // bank B configured
    cover (run && tape_req && tape_gnt);                                  // a read in a run
    cover ($past(rx_push != 4'd0));                                       // a mailbox push
    cover ($rose(run) && ctx_page == 8'b11_10_01_00);                     // v2: pages set
    cover (run && $past(imem_wpend && !imem_wgnt) && imem_wgnt);          // a word waits, then is written
  end
endmodule
`default_nettype wire
