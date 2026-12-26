/*
 * esc_host_check.v - X1..X10: the host interface (src/escapement_host.v) against a
 * reference model written from docs/12-HOST-PROTOCOL.md alone (formal/esc_host_ref.v),
 * formal only (`ESC_HOST_CHECK`, formal/esc_host_check.sby).
 *
 * Both see the same SPI pins and the same core-side inputs, every one of them free, and
 * are compared at every point the rest of the chip or the host can observe:
 *   X1  MISO, at every cycle the host may sample it (from 4T after an SCK rise or the CS_n
 *       fall, until the next rise), wherever the spec defines the bit
 *   X2  start and stop                    X3  ctx_stop and ctx_start
 *   X4  irq_clear                         X5  mailbox push (and its word) and pop
 *   X6  tape_ack and its rptr             X7  program-store writes: enable, address, data
 *   X8  tape writes: enable, address, data
 *   X9  the configuration, at the start edge and through a run
 *   X10 the live-word wait (imem_wpend)   X11 ctx_swap and its value (4.0)
 * The environment is the host timing of docs/12 ("Physical layer"), and nothing else on
 * the pins: MOSI is free in every cycle (both sides sample it through the same two flops),
 * SCK is free while CS_n is high. The run flag is the core's, formed from the host's own
 * strobes exactly as esc_host_env.v does (esc_core.v: start sets it, stop clears it);
 * every other core input is free. The program store's and the tape's grants and the
 * read-data mux are project.v's. A read returns M(address) the cycle after a granted read
 * (and any value otherwise), M a symbolic memory (one anyconst word per store, mixed with
 * the address so that M is one-to-one), so a word read from the wrong address, in the
 * wrong cycle or without a grant does not match. dbg_rdata is a free word mixed with the
 * select it is read for, so the wrong select or the wrong capture cycle does not match.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_host_check (
    input wire         clk,
    input wire         rst_n,
    input wire         cs_n_pin,
    input wire         sck_pin,
    input wire         mosi_pin,
    input wire [7:0]   ctx_state,
    input wire [3:0]   irq_pending,
    input wire         fault_valid,
    input wire [31:0]  dbg_any,       // the core's debug word, free in every cycle
    input wire [3:0]   mbx_rx_full,
    input wire [127:0] mbx_tx_data,
    input wire [3:0]   mbx_tx_empty,
    input wire         tape_busy,
    input wire         slot_free,     // the core's imem_free
    input wire [31:0]  junk_r,        // read data without a grant (RTL side)
    input wire [31:0]  junk_m         // read data without a read (model side)
);
`ifdef ESC_HOST_CHECK
`ifndef H_DBG
`define H_DBG 1
`endif
`ifndef H_REF
`define H_REF 0
`endif
  // ---------------------------------------------------------------- the core's run flag
  wire start, stop;
  reg  run;
  always @(posedge clk or negedge rst_n)
    if (!rst_n)     run <= 1'b0;
    else if (start) run <= 1'b1;
    else if (stop)  run <= 1'b0;

  // ---------------------------------------------------------------- the RTL
  wire        miso, imem_wpend;
  wire [3:0]  ctx_enable, ctx_bank, ctx_pair, ctx_span, irq_clear, ctx_stop, ctx_start;
  wire [1:0]  ctx_under, ctx_swap, m_ctx_swap;
  wire [4:0]  swap_v, m_swap_v;
  wire [31:0] entry_pcs, mem_wdata;
  wire [12:0] pin_owned;
  wire [25:0] pin_owner;
  wire [7:0]  pin_od, ctx_page, mem_addr, tape_ack_v;
  wire [1:0]  mem_page, dbg_ctx;
  wire [4:0]  dbg_sel;
  wire        mem_we, mem_space, mem_re, tape_req, tape_ack;
  wire [3:0]  rx_push, tx_pop;
  wire [127:0] rx_data;
  wire [31:0] mem_rdata, dbg_rdata;
  wire [113:0] rtl_st;               // the RTL's internal state (ESC_HOST_CHECK port)
  reg        f_past = 1'b0, f_old = 1'b0;
  (* anyconst *) reg [31:0] mi_k, mt_k;
  reg        st_v, tp_v, mm_iv, mm_tv;
  reg [9:0]  st_a, mm_ia;
  reg [7:0]  tp_a, mm_ta;

  // project.v: the live-write grant and the tape grant
  wire imem_wgnt = imem_wpend & (slot_free | ~run);
  wire tape_gnt  = tape_req & ~tape_busy;

  escapement_host u (
      .clk(clk), .rst_n(rst_n), .cs_n_pin(cs_n_pin), .sck_pin(sck_pin), .mosi_pin(mosi_pin),
      .miso(miso), .start(start), .stop(stop), .ctx_enable(ctx_enable), .entry_pcs(entry_pcs),
      .pin_owned(pin_owned), .pin_owner(pin_owner), .pin_od(pin_od), .ctx_bank(ctx_bank),
      .ctx_pair(ctx_pair), .ctx_page(ctx_page), .ctx_span(ctx_span), .ctx_under(ctx_under),
      .irq_clear(irq_clear), .ctx_stop(ctx_stop), .ctx_start(ctx_start), .ctx_swap(ctx_swap), .swap_v(swap_v),
      .imem_wpend(imem_wpend), .imem_wgnt(imem_wgnt),
      .running(run), .ctx_state(ctx_state), .irq_pending(irq_pending),
      .fault_valid(fault_valid), .mem_we(mem_we), .mem_addr(mem_addr), .mem_page(mem_page),
      .mem_wdata(mem_wdata), .mem_space(mem_space),
      .mem_re(mem_re), .mem_rdata(mem_rdata), .tape_req(tape_req), .tape_gnt(tape_gnt),
      .tape_ack(tape_ack), .tape_ack_v(tape_ack_v), .dbg_ctx(dbg_ctx), .dbg_sel(dbg_sel),
      .dbg_rdata(dbg_rdata),
      .mbx_rx_push(rx_push), .mbx_rx_data(rx_data), .mbx_rx_full(mbx_rx_full),
      .mbx_tx_pop(tx_pop), .mbx_tx_data(mbx_tx_data), .mbx_tx_empty(mbx_tx_empty),
      .chk_state(rtl_st));

  // ---------------------------------------------------------------- the model
  wire        m_miso, m_miso_def, m_start, m_stop, m_tape_ack, m_host_err, m_err_def;
  wire        m_live_wait;
  wire [3:0]  m_ctx_stop, m_ctx_start, m_irq_clear, m_rx_push, m_tx_pop;
  wire [31:0] m_rx_data;
  wire [7:0]  m_tape_ack_v;
  wire [3:0]  m_ctx_enable, m_ctx_bank, m_ctx_pair, m_ctx_span;
  wire [1:0]  m_ctx_under;
  wire [31:0] m_entry_pcs;
  wire [12:0] m_pin_owned;
  wire [25:0] m_pin_owner;
  wire [7:0]  m_pin_od, m_ctx_page;
  wire        m_imem_we, m_imem_waddr_def, m_imem_re, m_tape_we, m_tape_re;
  wire [9:0]  m_imem_waddr, m_imem_raddr;
  wire [31:0] m_imem_wdata, m_tape_wdata;
  wire [7:0]  m_tape_waddr, m_tape_raddr;
  wire [4:0]  m_dbg_sel;
  wire [1:0]  m_dbg_ctx;
  wire [31:0] m_imem_rdata, m_tape_rdata, m_dbg_rdata;

  esc_host_ref #(.DBG_AT_DUMMY(`H_DBG), .REFUSED_WRITES(`H_REF)) m (
      .clk(clk), .rst_n(rst_n), .cs_n(cs_n_pin), .sck(sck_pin), .mosi(mosi_pin),
      .miso(m_miso), .miso_def(m_miso_def), .irq_pin(), .run_pin(),
      .running(run), .ctx_state(ctx_state), .irq_pending(irq_pending),
      .fault_valid(fault_valid), .rx_full(mbx_rx_full), .tx_empty(mbx_tx_empty),
      .tx_data(mbx_tx_data), .slot_free(slot_free), .tape_busy(tape_busy),
      .start(m_start), .stop(m_stop), .ctx_stop(m_ctx_stop), .ctx_start(m_ctx_start), .ctx_swap(m_ctx_swap), .swap_v(m_swap_v),
      .irq_clear(m_irq_clear), .rx_push(m_rx_push), .rx_data(m_rx_data), .tx_pop(m_tx_pop),
      .tape_ack(m_tape_ack), .tape_ack_v(m_tape_ack_v),
      .ctx_enable(m_ctx_enable), .entry_pcs(m_entry_pcs), .pin_owned(m_pin_owned),
      .pin_owner(m_pin_owner), .pin_od(m_pin_od), .ctx_bank(m_ctx_bank),
      .ctx_pair(m_ctx_pair), .ctx_page(m_ctx_page), .ctx_span(m_ctx_span), .ctx_under(m_ctx_under),
      .imem_we(m_imem_we), .imem_waddr(m_imem_waddr), .imem_wdata(m_imem_wdata),
      .imem_waddr_def(m_imem_waddr_def), .imem_re(m_imem_re), .imem_raddr(m_imem_raddr),
      .imem_rdata(m_imem_rdata),
      .tape_we(m_tape_we), .tape_waddr(m_tape_waddr), .tape_wdata(m_tape_wdata),
      .tape_re(m_tape_re), .tape_raddr(m_tape_raddr), .tape_rdata(m_tape_rdata),
      .dbg_sel(m_dbg_sel), .dbg_ctx(m_dbg_ctx), .dbg_rdata(m_dbg_rdata),
      .host_err(m_host_err), .host_err_def(m_err_def), .live_wait(m_live_wait),
      .rtl_st(rtl_st),
      .rtl_ctx_enable(ctx_enable), .rtl_entry_pcs(entry_pcs), .rtl_pin_owned(pin_owned),
      .rtl_pin_owner(pin_owner), .rtl_pin_od(pin_od), .rtl_ctx_bank(ctx_bank),
      .rtl_ctx_pair(ctx_pair), .rtl_ctx_page(ctx_page), .rtl_ctx_span(ctx_span), .rtl_ctx_under(ctx_under),
      .h_run(run), .h_wpend(imem_wpend), .h_mem_we(mem_we),
      .h_mem_space(mem_space), .h_mem_page(mem_page), .h_mem_addr(mem_addr),
      .h_mem_wdata(mem_wdata), .h_tape_req(tape_req), .h_dbg_sel(dbg_sel),
      .h_dbg_ctx(dbg_ctx), .h_st_v(st_v), .h_st_a(st_a), .h_tp_v(tp_v), .h_tp_a(tp_a),
      .h_mm_iv(mm_iv), .h_mm_ia(mm_ia), .h_mm_tv(mm_tv), .h_mm_ta(mm_ta),
      .h_mi_k(mi_k), .h_mt_k(mt_k), .h_old(f_old));

  // ---------------------------------------------------------------- memories and debug port
  function [31:0] mi(input [9:0] a);  mi = mi_k ^ {2'b0, a, a, a};          endfunction
  function [31:0] mt(input [7:0] a);  mt = mt_k ^ {a, a, a, a};             endfunction
  function [31:0] dbgw(input [4:0] s, input [1:0] c);
    dbgw = dbg_any ^ {4'b0, {s, c}, {s, c}, {s, c}, {s, c}};
  endfunction

  // the RTL: project.v reads the store for the host while stopped (D-29), the tape in a
  // granted cycle, and muxes mem_rdata by mem_space
  wire       st_re = ~run & mem_re & ~mem_space;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      st_v <= 1'b0; tp_v <= 1'b0; st_a <= 10'd0; tp_a <= 8'd0;
      mm_iv <= 1'b0; mm_tv <= 1'b0; mm_ia <= 10'd0; mm_ta <= 8'd0;
    end else begin
      st_v <= st_re;    st_a <= {mem_page, mem_addr};
      tp_v <= tape_gnt; tp_a <= mem_addr;
      mm_iv <= m_imem_re; mm_ia <= m_imem_raddr;
      mm_tv <= m_tape_re; mm_ta <= m_tape_raddr;
    end
  wire [31:0] imem_rdata = st_v ? mi(st_a) : junk_r;
  wire [31:0] tape_rdata = tp_v ? mt(tp_a) : junk_r;
  assign mem_rdata   = mem_space ? tape_rdata : imem_rdata;
  assign dbg_rdata   = dbgw(dbg_sel, dbg_ctx);
  assign m_imem_rdata = mm_iv ? mi(mm_ia) : junk_m;
  assign m_tape_rdata = mm_tv ? mt(mm_ta) : junk_m;
  assign m_dbg_rdata  = dbgw(m_dbg_sel, m_dbg_ctx);

  // ---------------------------------------------------------------- host timing (docs/12)
  // "SCK high >= 4T and SCK low >= 4T"; "CS_n falling to the first SCK rise >= 4T. The last
  //  SCK fall to CS_n rising >= 4T."; "CS_n high between frames >= 4T." SPI mode 0: SCK is
  //  low when CS_n falls. SCK is free while CS_n is high.
  reg       sck_q, cs_q;
  reg [2:0] sck_n, cs_n_cnt, since;   // cycles the level has held; cycles since a MISO event
  reg [3:0] nrise;                     // SCK rises in this frame (for a cover), saturating
  always @(posedge clk) begin
    f_past <= 1'b1;
    f_old  <= f_past;
    sck_q  <= sck_pin;
    cs_q   <= cs_n_pin;
    sck_n  <= (sck_pin == sck_q) ? ((sck_n == 3'd7) ? 3'd7 : sck_n + 3'd1) : 3'd1;
    cs_n_cnt <= (cs_n_pin == cs_q) ? ((cs_n_cnt == 3'd7) ? 3'd7 : cs_n_cnt + 3'd1) : 3'd1;
    // a MISO event: the CS_n fall, or an SCK rise inside the frame
    nrise  <= cs_n_pin ? 4'd0 : (sck_pin && !sck_q && nrise != 4'd15) ? nrise + 4'd1 : nrise;
    since  <= ((!cs_n_pin && cs_q) || (!cs_n_pin && sck_pin && !sck_q)) ? 3'd1
              : ((since == 3'd7) ? 3'd7 : since + 3'd1);
  end
  // H_HALF is the 4T of docs/12. A task may lower it to reach deep frames sooner. The rules
  // are lower bounds, so the host may still hold a phase four cycles or more, and X1's
  // window still opens (task cover, H_HALF 1, reaches it at step 21); every property,
  // X1 included, still holds, since both sides sample the pins through the same flops
  // (kind with -DH_HALF=1 passes, checked 2026-12-02).
`ifndef H_HALF
`define H_HALF 4
`endif
  localparam [2:0] HT = `H_HALF;
  // reset in the first cycle only (the chip's reset is the power-on and the select)
  always @(*) assume (rst_n == f_past);
  always @(*) if (f_past) begin
    if (!cs_n_pin && !cs_q) begin
      if (sck_pin != sck_q) assume (sck_n >= HT);                    // SCK high / low >= 4T
      if (sck_pin && !sck_q) assume (cs_n_cnt >= HT);                // CS_n fall to rise
    end
    if (!cs_n_pin && cs_q) assume (!sck_pin && cs_n_cnt >= HT);      // CS_n high >= 4T, SCK low
    if (cs_n_pin && !cs_q) assume (!sck_q && sck_n >= HT);           // last fall to CS_n rise
  end

  // ---------------------------------------------------------------- the properties
  wire chk = f_past && rst_n;
  always @(*) if (chk) begin
    // X1 MISO, wherever the host may sample it and the spec defines the bit
    if (!cs_n_pin && since >= 3'd4 && m_miso_def) X1: assert (miso == m_miso);
    // X2 START / STOP strobes
    X2a: assert (start == m_start);
    X2b: assert (stop == m_stop);
    // X3 CTX_STOP / CTX_START strobes
    X3a: assert (ctx_stop == m_ctx_stop);
    X3b: assert (ctx_start == m_ctx_start);
    // X11 CTX_SWAP
    X11a: assert (ctx_swap == m_ctx_swap);
    if (ctx_swap != 2'd0) X11b: assert (swap_v == m_swap_v);
    // X4 IRQ_CLEAR
    X4: assert (irq_clear == m_irq_clear);
    // X5 MBX_PUSH (strobe and word) and MBX_POP
    X5a: assert (rx_push == m_rx_push);
    if (rx_push != 4'd0) X5b: assert (
        (rx_push[0] ? rx_data[31:0]   == m_rx_data : 1'b1) &&
        (rx_push[1] ? rx_data[63:32]  == m_rx_data : 1'b1) &&
        (rx_push[2] ? rx_data[95:64]  == m_rx_data : 1'b1) &&
        (rx_push[3] ? rx_data[127:96] == m_rx_data : 1'b1));
    X5c: assert (tx_pop == m_tx_pop);
    // X6 TAPE_ACK
    X6a: assert (tape_ack == m_tape_ack);
    if (tape_ack) X6b: assert (tape_ack_v == m_tape_ack_v);
    // X7 program-store writes, as project.v forms them
    X7a: assert (((mem_we & ~run & ~mem_space) | imem_wgnt) == m_imem_we);
    if (m_imem_we && m_imem_waddr_def) X7b: assert ({mem_page, mem_addr} == m_imem_waddr);
    if (m_imem_we) X7c: assert (mem_wdata == m_imem_wdata);
    // X8 tape writes (project.v: host_tape_we = mem_we & mem_space)
    X8a: assert ((mem_we & mem_space) == m_tape_we);
    if (m_tape_we) X8b: assert (mem_addr == m_tape_waddr && mem_wdata == m_tape_wdata);
    // X9 the configuration the core samples at start and runs with
    if (start || run) begin
      X9a: assert (ctx_enable == m_ctx_enable && entry_pcs == m_entry_pcs &&
                   pin_owned[7:0] == m_pin_owned[7:0] &&
                   pin_owner[15:0] == m_pin_owner[15:0] && pin_od == m_pin_od);
      X9b: assert (ctx_bank == m_ctx_bank && ctx_pair == m_ctx_pair &&
                   pin_owned[12:8] == m_pin_owned[12:8] &&
                   pin_owner[25:16] == m_pin_owner[25:16]);
      X9c: assert (ctx_page == m_ctx_page);
      X9d: assert (ctx_span == m_ctx_span && ctx_under == m_ctx_under);
    end
    // X10 the live word waits exactly as long as the model's (during a run; a stopped word
    // is written at once, by mem_we). (The host error flag is seen through the status byte,
    // X1: yosys has no hierarchical reference to compare it directly.)
    if (run) X10: assert (imem_wpend == m_live_wait);
  end

  // ---------------------------------------------------------------- reachability
  // (task cover, fast SCK: the strobes and writes; task cover_spec, the spec's SCK timing:
  // a run starts, and X1 compares a MISO bit after the status byte)
  always @(posedge clk) if (chk) begin
    cover (start);
    cover (!cs_n_pin && since >= 3'd4 && m_miso_def && nrise >= 4'd9);
`ifndef H_SPEC_COVER
    cover (tape_ack);
    cover (rx_push != 4'd0);
    cover (tx_pop != 4'd0);
    cover (ctx_start != 4'd0);
    // (ctx_swap needs a WRITE_CFG of 16 bytes and a START before it, past this depth: test/host test_ctx_swap)
    cover (m_imem_we && run);                 // a live write
    cover (m_imem_we && !run);                // a stopped write
    cover (m_tape_we);
`endif
  end
`endif
endmodule
`default_nettype wire
