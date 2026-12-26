/*
 * esc_line_env.v - assume-guarantee harness for the line unit (formal only, v1.6).
 *
 * Proves esc_line's own assertions (the registered transmit bit, A2, and the registered
 * pin writes, A4, against their definitions; the CONFIG slot lemma; and the lemmas that
 * make them inductive: a configuration in use is valid, the transmit timer's range, a
 * packet's state before its first boundary, when a stream word is read) for all time, by
 * k-induction (`sby -f esc_line.sby kind`, seconds), from what esc_core guarantees about
 * the unit's inputs:
 *   - `now` starts anywhere at each start and advances by exactly 1 per cycle of a run;
 *   - at most one op commits at an edge, only in a run, and only in a commit cycle of its
 *     context (now[1:0] == ctx - 1, sec. 3, or, v1.7 pair mode, ctx ^ 2 - 1: assumed as
 *     now[0] != ctx[0], which covers both); every op but a CONFIG is the owner's, and a
 *     CONFIG is the owner's or takes an unowned unit (sec. 7.7 admission);
 *   - SEND, RECV, CRC and CONFIG commit only while the unit is not engaged; RECV and CRC
 *     only when configured, SEND only with claimed pins and never while a cancelled SEND's
 *     entry is queued (cxl; the admission rules);
 *   - a LINE entry retires only if a SEND queued one that has not retired or been flushed
 *     since (E4 in esc_ctx.v);
 *   - stop at an edge kills the unit (the core ORs it into kill), and so does a CONFIG
 *     completing invalid, which faults its owner at that edge;
 *   - the first cycle is in reset.
 * Everything else (operands, tape data, the owner's inputs and pins, when a LINE entry
 * retires, HALT completions, faults) is unconstrained.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_line_env (
    input wire        clk,
    input wire        rst_n,
    input wire        start,
    input wire        stop,
    input wire [7:0]  view,
    input wire [7:0]  owns,
    input wire        op_send, op_off, op_recv, op_crc, op_cfg,
    input wire [1:0]  op_ctx,
    input wire [29:0] op_v,
    input wire        line_ret,
    input wire        halt_done,
    input wire        fault,
    input wire [31:0] rdata
);
  reg        run;
  reg [31:0] now;
  (* anyseq *) reg [31:0] f_now0;                // any value at each start
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      run <= 1'b0; now <= 32'd0;
    end else if (start) begin
      run <= 1'b1; now <= f_now0;
    end else if (stop) begin
      run <= 1'b0;
    end else if (run) begin
      now <= now + 32'd1;
    end
  end

  // 9.1: pair p has an understudy. The unit then hears the lead's requests an edge late, in the understudy's
  // cycle, names the lead as its owner, and uses the tape port in a cycle booked in the one before (esc_lpair)
  (* anyconst *) reg [1:0] und;
  wire        port_nx;
  reg         acc_q;
  wire        pair = owned & und[owner[1]];
  always @(posedge clk or negedge rst_n) if (!rst_n) acc_q <= 1'b0; else acc_q <= pair & port_nx & ~start & ~stop;
  wire        owned, conf, engaged, cxl, busy, flt_owner, flt_config, send_rd;
  wire        port, port_we, drv_oe;
  wire [1:0]  owner;
  wire [2:0]  mode;
  wire [7:0]  claimed, port_addr, rel_m, drv_m, drv_val;
  wire [31:0] status, port_wdata;
  wire        e_ld;
  // esc_core's kill: stop, or a fault or context stop of the owner. A CONFIG completing
  // invalid (or with pins its owner does not hold) raises the fault at that edge (lu_cfgf,
  // fault_k), unless the host stops the owner there (3.4.1); `fault` covers both
  wire kill = stop | (fault & run) | (~start & ~stop & owned & (flt_owner | flt_config));
  esc_line dut (
      .clk(clk), .rst_n(rst_n), .start(start), .now(now[1:0]), .view(view), .owns(owns),
      .op_send(op_send), .op_off(op_off), .op_recv(op_recv), .op_crc(op_crc),
      .op_cfg(op_cfg), .op_ctx(op_ctx), .op_v(op_v), .line_ret(line_ret),
      .halt_done(halt_done), .kill(kill), .pair(pair), .acc_q(acc_q), .port_nx(port_nx), .raw_o(), .rdata(rdata),
      .owned(owned), .owner(owner), .conf(conf), .claimed(claimed), .engaged(engaged),
      .cxl(cxl), .busy(busy), .status(status), .e_ld(e_ld), .aux_sel(2'd0), .aux_in(32'd0), .mode(mode), .flt_owner(flt_owner),
      .flt_config(flt_config), .send_rd(send_rd), .port(port), .port_we(port_we),
      .port_addr(port_addr), .port_wdata(port_wdata), .rel_m(rel_m), .drv_m(drv_m),
      .drv_val(drv_val), .drv_oe(drv_oe));

  wire anyop = op_send | op_off | op_recv | op_crc | op_cfg;
  reg [2:0] f_mdq;                             // the unit's mode in the cycle before
  always @(posedge clk) f_mdq <= mode;
  reg f_past_valid = 1'b0;                     // the chip starts in reset, as in esc_core
  always @(posedge clk) f_past_valid <= 1'b1;
  always @(*) begin
    if (!f_past_valid) assume (!rst_n);
    if (!rst_n) assume (!start);
    assume ({2'd0, op_send} + op_off + op_recv + op_crc + op_cfg <= 3'd1);
    if (anyop) begin
      assume (run && !start && !stop && !(fault & run));
      if (und[op_ctx[1]]) assume (!op_ctx[0] && !now[0]);    // the understudy's commit cycle, for its lead
      else assume (now[0] != op_ctx[0]);     // v1.7: its own or its partner's commit cycle
      if (op_cfg) assume (!owned || op_ctx == owner);
      else assume (owned && op_ctx == owner);
    end
    // (a pair's op was checked a tick ago: an armed RECV may have begun to receive at the edge between)
    if (op_send | op_recv | op_crc | op_cfg) assume (!engaged || (und[op_ctx[1]] && mode == 3'd5 && f_mdq == 3'd4));
    if (op_recv | op_crc) assume (conf);
    if (op_send) assume (claimed != 8'd0 && !cxl);
  end
  // L4 (23 December 2026): a packet starts at its own deadline. f_ln counts the LINE entries
  // in the owner's FIFO: one for each SEND, less those retired, none after a start, a stop or
  // the owner's fault. A SEND is admitted only with none queued, and one is queued exactly
  // while the unit is in PEND or cxl is set, so the entry that retires in PEND and starts the
  // transmission is the one that SEND appended. (Without cxl, an OFF in PEND left an entry
  // that started the next packet at the cancelled one's deadline.)
  reg [1:0] f_ln;
  always @(posedge clk or negedge rst_n)
    if (!rst_n)             f_ln <= 2'd0;
    else if (start | kill)  f_ln <= 2'd0;
    else                    f_ln <= f_ln + {1'b0, op_send} - {1'b0, line_ret};
  always @(*) if (line_ret) assume (f_ln != 2'd0);
  always @(*) if (rst_n) begin
    l4_one:  assert (f_ln == {1'b0, (mode == 3'd2) | cxl});
    l4_excl: assert (!((mode == 3'd2) && cxl));
    if (op_send) l4_send: assert (f_ln == 2'd0);
  end
  // v2 (2026-11-12): the owner's pins do not change while a CONFIG runs (esc_core proves it:
  // owns_cfg); the unit registers its CONFIG fault terms a cycle early on that basis
  always @(posedge clk)
    if (f_past_valid && $past(rst_n) && rst_n && mode == 3'd1 && $past(mode) == 3'd1)
      assume ($stable(owns));
  // lemmas for the induction: a busy unit belongs to a run (a stop kills it, at the edge
  // that stops the run), and pins are claimed only under a configuration
  always @(*) if (rst_n && mode != 3'd0) assert (run);
  always @(*) if (rst_n && claimed != 8'd0) assert (conf);
endmodule
