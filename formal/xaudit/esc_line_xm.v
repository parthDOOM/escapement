/*
 * esc_line_xm.v - Exclusion audit (3.4): the line unit against a mutant of it, side by side
 * in esc_line_env.v's environment (the input rules esc_core proves, its LI assertions),
 * built as logic on free inputs (no assumptions).
 * Both copies see the same inputs; every output the core uses must agree in every cycle,
 * each under the condition in which the core reads it:
 *   port_addr while port (tape_addr = lu_port ? lu_paddr : ...), port_wdata while port_we
 *   (the SRAM ignores its data pins otherwise), drv_val on the pins drv_m drives and drv_oe
 *   when drv_m drives any (esc_core.v pin-write block); every other output always.
 * Everything else (operands, tape data, the owner's pins, LINE retirements, HALT
 * completions, faults, the GETM select and the monitor word) is free.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_line_xm (
    input wire        clk,
    input wire        rst_n_i,
    input wire        start_i,
    input wire        stop,
    input wire [7:0]  view,
    input wire [7:0]  view_h,
    input wire [7:0]  owns_i,
    input wire        send_i, off_i, recv_i, crc_i, cfg_i,
    input wire [1:0]  op_ctx_i,
    input wire [29:0] op_v,
    input wire        line_ret,
    input wire        halt_done,
    input wire        fault,
    input wire [31:0] rdata,
    input wire [1:0]  und_i,
    input wire [1:0]  aux_sel,
    input wire [31:0] aux_in
);

  // ---- environment, as logic on the free inputs: exactly esc_line_env.v's rules, with no
  // assumptions (constraints stop the random simulation ABC's scorr starts from)
  reg f_past_valid = 1'b0;
  always @(posedge clk) f_past_valid <= 1'b1;
`ifdef XM_RESET_ONCE
  // reset in the first cycle only: every register of esc_line has an asynchronous reset, so
  // a later reset returns the unit to this first cycle's state (as in esc_core_xm.v); random
  // simulation then reaches transmits and receives
  wire rst_n = f_past_valid;
`else
  wire rst_n = rst_n_i & f_past_valid;               // the first cycle is in reset
`endif
  wire start = start_i & rst_n;                      // (no start in reset)
  reg        run;
  reg [31:0] now;
  (* anyseq *) reg [31:0] f_now0;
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

  reg  [2:0]  mode_q = 3'd0;
  wire        owned, conf, engaged, busy, flt_owner, flt_config, send_rd, port, port_we, drv_oe, e_ld;
  wire [1:0]  owner;
  wire [3:0]  sel;
  wire [2:0]  mode;
  wire [7:0]  claimed, port_addr, rel_m, drv_m, drv_val;
  wire [31:0] status, port_wdata, aux_o;
  wire        owned_m, conf_m, engaged_m, busy_m, flt_owner_m, flt_config_m, send_rd_m, port_m,
              port_we_m, drv_oe_m, e_ld_m;
  wire [1:0]  owner_m;
  wire [3:0]  sel_m;
  wire [2:0]  mode_m;
  wire [7:0]  claimed_m, port_addr_m, rel_m_m, drv_m_m, drv_val_m;
  wire [31:0] status_m, port_wdata_m, aux_o_m;


  // one op at most, only in a run, not at a start, stop or fault edge, in a commit cycle of
  // its context (now[0] != ctx[0]); every op but a CONFIG is the owner's, and a CONFIG is the
  // owner's or takes an unowned unit; SEND, RECV, CRC, CONFIG only while not engaged, RECV
  // and CRC only when configured, SEND only with claimed pins
  // 9.1: pair p has an understudy (und: any value, held from the first cycle on). Its unit hears the lead's requests
  // an edge late, in the understudy's cycle, and uses the tape port in a cycle booked in the one before (esc_lpair)
  reg  [1:0] und_q = 2'd0;
  wire [1:0] und = f_past_valid ? und_q : und_i;
  always @(posedge clk) und_q <= und;
  wire       cxl, cxl_m, port_nx, port_nx_m;
  wire [45:0] raw, raw_m;
  wire       pair = owned & und[owner[1]], pair_m = owned_m & und[owner_m[1]];
  reg        acc_q, acc_q_m;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) {acc_q, acc_q_m} <= 2'd0;
    else        {acc_q, acc_q_m} <= {pair & port_nx, pair_m & port_nx_m} & {2{~start & ~stop}};
  wire [1:0] op_ctx = owned ? owner : {op_ctx_i[1], op_ctx_i[0] & ~und[op_ctx_i[1]]};
  wire op_ok  = run & ~start & ~stop & ~fault & (und[op_ctx[1]] ? ~op_ctx[0] & ~now[0] : now[0] != op_ctx[0]);
  // (a pair's request was checked a tick ago: an armed RECV may have begun to receive at the edge between)
  wire free = ~engaged | (und[op_ctx[1]] & (mode == 3'd5) & (mode_q == 3'd4));
  wire op_send = send_i & op_ok & owned & free & ~cxl & (claimed != 8'd0);
  wire op_off  = off_i & ~send_i & op_ok & owned;
  wire op_recv = recv_i & ~send_i & ~off_i & op_ok & owned & free & conf;
  wire op_crc  = crc_i & ~send_i & ~off_i & ~recv_i & op_ok & owned & free & conf;
  wire op_cfg  = cfg_i & ~send_i & ~off_i & ~recv_i & ~crc_i & op_ok & free;
  // the owner's pins hold while a CONFIG runs (esc_core's owns_cfg)
  reg  [7:0] owns_q = 8'd0;
  reg        rst_q = 1'b0;
  wire [7:0] owns = (f_past_valid && rst_q && rst_n && mode == 3'd1 && mode_q == 3'd1) ? owns_q : owns_i;
  always @(posedge clk) begin owns_q <= owns; mode_q <= mode; rst_q <= rst_n; end
  // esc_core's kill: stop, or a fault of the owner (esc_line_env.v)
  wire kill = stop | (fault & run) | (~start & ~stop & owned & (flt_owner | flt_config));
  wire kill_m = stop | (fault & run) | (~start & ~stop & owned_m & (flt_owner_m | flt_config_m));
  esc_line gold (
      .clk(clk), .rst_n(rst_n), .start(start), .now(now[1:0]), .view(view), .view_h(view_h),
      .owns(owns), .op_send(op_send), .op_off(op_off), .op_recv(op_recv), .op_crc(op_crc),
      .op_cfg(op_cfg), .op_ctx(op_ctx), .op_v(op_v), .line_ret(line_ret),
      .halt_done(halt_done), .kill(kill), .pair(pair), .acc_q(acc_q), .port_nx(port_nx), .raw_o(raw), .cxl(cxl), .rdata(rdata),
      .owned(owned), .owner(owner), .sel(sel), .conf(conf), .claimed(claimed), .engaged(engaged),
      .busy(busy), .status(status), .aux_sel(aux_sel), .aux_in(aux_in), .aux_o(aux_o),
      .e_ld(e_ld), .mode(mode), .flt_owner(flt_owner), .flt_config(flt_config),
      .send_rd(send_rd), .port(port), .port_we(port_we), .port_addr(port_addr),
      .port_wdata(port_wdata), .rel_m(rel_m), .drv_m(drv_m), .drv_val(drv_val), .drv_oe(drv_oe));
  esc_line_m mut (
      .clk(clk), .rst_n(rst_n), .start(start), .now(now[1:0]), .view(view), .view_h(view_h),
      .owns(owns), .op_send(op_send), .op_off(op_off), .op_recv(op_recv), .op_crc(op_crc),
      .op_cfg(op_cfg), .op_ctx(op_ctx), .op_v(op_v), .line_ret(line_ret),
      .halt_done(halt_done), .kill(kill_m), .pair(pair_m), .acc_q(acc_q_m), .port_nx(port_nx_m), .raw_o(raw_m), .cxl(cxl_m), .rdata(rdata),
      .owned(owned_m), .owner(owner_m), .sel(sel_m), .conf(conf_m), .claimed(claimed_m),
      .engaged(engaged_m), .busy(busy_m), .status(status_m), .aux_sel(aux_sel), .aux_in(aux_in),
      .aux_o(aux_o_m), .e_ld(e_ld_m), .mode(mode_m), .flt_owner(flt_owner_m),
      .flt_config(flt_config_m), .send_rd(send_rd_m), .port(port_m), .port_we(port_we_m),
      .port_addr(port_addr_m), .port_wdata(port_wdata_m), .rel_m(rel_m_m), .drv_m(drv_m_m),
      .drv_val(drv_val_m), .drv_oe(drv_oe_m));

  // the miter (in reset too: the core's tape port and pin logic see these outputs then)
  always @(*) begin
    assert (owned == owned_m && owner == owner_m && sel == sel_m && conf == conf_m);
    assert (claimed == claimed_m && engaged == engaged_m && busy == busy_m);
    assert (status == status_m && aux_o == aux_o_m && e_ld == e_ld_m && mode == mode_m);
    assert (flt_owner == flt_owner_m && flt_config == flt_config_m && send_rd == send_rd_m);
    assert (port == port_m && port_we == port_we_m && port_nx == port_nx_m && cxl == cxl_m && raw == raw_m);
    if (port) assert (port_addr == port_addr_m);
    if (port_we) assert (port_wdata == port_wdata_m);
    assert (rel_m == rel_m_m && drv_m == drv_m_m);
    assert ((drv_val & drv_m) == (drv_val_m & drv_m));
    if (drv_m != 8'd0) assert (drv_oe == drv_oe_m);
  end
endmodule
`default_nettype wire
