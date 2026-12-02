/*
 * esc_ctx_xm.v - Exclusion audit (3.4): one context against a mutant of it, in formal/esc_ctx_env.v's
 * environment (what esc_core guarantees and proves: P6, P7, P8), every output compared in
 * every cycle, reset included, except where the core reads one only under a condition:
 *   o_tail_dl while o_cnt_after != 0 (the core's order test, AS_ORDER, uses the tail only with
 *   cs_cnta != 0, ahead_b3); o_act and o_act_after during a run (GETX and HALT are commits)
 *   or out of reset 14 cycles (debug select 10: XL-DBG, which holds only with rst_n); a mailbox head while not empty (POP
 *   waits on empty, MBX_POP's word is unspecified then); the DRIVE outputs with o_drv_valid.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_ctx_xm (
    input wire        clk, rst_n, start,
    input wire [31:0] f_start_tmr,
    input wire        stop,
    input wire [7:0]  sync,
    input wire        cfg_enable,
    input wire [7:0]  cfg_entry_pc,
    input wire        cm_ok, cm_waitfull, fault,
    input wire        w_rd_we, w_z_we, w_z, w_c_we, w_c, w_sh_we, w_lc_we, w_tmr_we, w_lr_we,
    input wire        w_halt, w_irq, w_geti, w_push, w_exp_admit, w_rx_pop, w_tx_push,
    input wire [1:0]  w_rd_idx,
    input wire [31:0] w_rd_data, w_sh, w_tmr, w_lee, w_tx_data,
    input wire [15:0] w_lc, w_lead16,
    input wire [8:0]  w_pc, w_lr,
    input wire [7:0]  w_irq_code,
    input wire [57:0] w_entry,
    input wire        h_rx_push, h_tx_pop, h_irq_clear,
    input wire [31:0] h_rx_data,
    input wire        ld_we,
    input wire [1:0]  ld_idx,
    input wire [31:0] ld_data,
    input wire [7:0]  owned
);
  reg        run;
  reg [31:0] now;
  (* anyconst *) reg [31:0] f_now0;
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
  wire [31:0] o_r0_g, o_r0_m;
  wire [31:0] o_r1_g, o_r1_m;
  wire [31:0] o_r2_g, o_r2_m;
  wire [31:0] o_r3_g, o_r3_m;
  wire [31:0] o_sh_g, o_sh_m;
  wire [15:0] o_lc_g, o_lc_m;
  wire [31:0] o_tmr_g, o_tmr_m;
  wire [8:0] o_pc_g, o_pc_m;
  wire [8:0] o_lr_g, o_lr_m;
  wire [0:0] o_z_g, o_z_m;
  wire [0:0] o_c_g, o_c_m;
  wire [1:0] o_state_g, o_state_m;
  wire [31:0] o_ish_g, o_ish_m;
  wire [2:0] o_cnt_g, o_cnt_m;
  wire [2:0] o_cnt_after_g, o_cnt_after_m;
  wire [31:0] o_tail_dl_g, o_tail_dl_m;
  wire [0:0] o_late_g, o_late_m;
  wire [0:0] o_act_g, o_act_m;
  wire [0:0] o_act_after_g, o_act_after_m;
  wire [7:0] o_pass_g, o_pass_m;
  wire [7:0] o_fail_g, o_fail_m;
  wire [0:0] o_failed_g, o_failed_m;
  wire [31:0] o_ff_tick_g, o_ff_tick_m;
  wire [7:0] o_ff_obs_g, o_ff_obs_m;
  wire [7:0] o_ff_mask_g, o_ff_mask_m;
  wire [7:0] o_ff_level_g, o_ff_level_m;
  wire [0:0] o_exp_seen_g, o_exp_seen_m;
  wire [31:0] o_lee_g, o_lee_m;
  wire [15:0] o_min_lead_g, o_min_lead_m;
  wire [2:0] o_max_occ_g, o_max_occ_m;
  wire [15:0] o_wait_full_g, o_wait_full_m;
  wire [0:0] o_irq_p_g, o_irq_p_m;
  wire [7:0] o_irq_code_g, o_irq_code_m;
  wire [0:0] o_rx_empty_g, o_rx_empty_m;
  wire [0:0] o_rx_full_g, o_rx_full_m;
  wire [31:0] o_rx_head_g, o_rx_head_m;
  wire [0:0] o_tx_empty_g, o_tx_empty_m;
  wire [0:0] o_tx_full_g, o_tx_full_m;
  wire [31:0] o_tx_head_g, o_tx_head_m;
  wire [0:0] o_drv_valid_g, o_drv_valid_m;
  wire [7:0] o_drv_mask_g, o_drv_mask_m;
  wire [7:0] o_drv_val_g, o_drv_val_m;
  wire [7:0] o_drv_oe_g, o_drv_oe_m;
  wire [0:0] o_has_smp_g, o_has_smp_m;
  wire [0:0] o_line_ret_g, o_line_ret_m;
  esc_ctx gold (
      .clk(clk), .rst_n(rst_n), .start_i(start), .stop_i(stop & ~start), .run(run), .start_tmr(f_start_tmr),
      .now(now), .now_n(now + 32'd1), .sync(sync), .cfg_enable(cfg_enable), .cfg_entry_pc(cfg_entry_pc),
      .cm_ok(cm_ok), .cm_waitfull(cm_waitfull), .fault(fault),
      .w_rd_we(w_rd_we), .w_rd_idx(w_rd_idx), .w_rd_data(w_rd_data), .w_z_we(w_z_we),
      .w_z(w_z), .w_c_we(w_c_we), .w_c(w_c), .w_sh_we(w_sh_we), .w_sh(w_sh),
      .w_lc_we(w_lc_we), .w_lc(w_lc), .w_tmr_we(w_tmr_we), .w_tmr(w_tmr), .w_pc(w_pc),
      .w_lr_we(w_lr_we), .w_lr(w_lr), .w_halt(w_halt), .w_irq(w_irq),
      .w_irq_code(w_irq_code), .w_geti(w_geti), .w_push(w_push), .w_entry(w_entry),
      .w_lead16(w_lead16), .w_exp_admit(w_exp_admit), .w_lee(w_lee), .w_rx_pop(w_rx_pop),
      .w_tx_push(w_tx_push), .w_tx_data(w_tx_data),
      .h_rx_push(h_rx_push), .h_rx_data(h_rx_data), .h_tx_pop(h_tx_pop),
      .h_irq_clear(h_irq_clear),
      .ld_we(ld_we), .ld_idx(ld_idx), .ld_data(ld_data),
      .q_wr(32'd0), .q_tmr(32'd0), .q_entry(58'd0), .q_ld(32'd0), .q_ld_we(1'b0),
      .o_r0(o_r0_g),
      .o_r1(o_r1_g),
      .o_r2(o_r2_g),
      .o_r3(o_r3_g),
      .o_sh(o_sh_g),
      .o_lc(o_lc_g),
      .o_tmr(o_tmr_g),
      .o_pc(o_pc_g),
      .o_lr(o_lr_g),
      .o_z(o_z_g),
      .o_c(o_c_g),
      .o_state(o_state_g),
      .o_ish(o_ish_g),
      .o_cnt(o_cnt_g),
      .o_cnt_after(o_cnt_after_g),
      .o_tail_dl(o_tail_dl_g),
      .o_late(o_late_g),
      .o_act(o_act_g),
      .o_act_after(o_act_after_g),
      .o_pass(o_pass_g),
      .o_fail(o_fail_g),
      .o_failed(o_failed_g),
      .o_ff_tick(o_ff_tick_g),
      .o_ff_obs(o_ff_obs_g),
      .o_ff_mask(o_ff_mask_g),
      .o_ff_level(o_ff_level_g),
      .o_exp_seen(o_exp_seen_g),
      .o_lee(o_lee_g),
      .o_min_lead(o_min_lead_g),
      .o_max_occ(o_max_occ_g),
      .o_wait_full(o_wait_full_g),
      .o_irq_p(o_irq_p_g),
      .o_irq_code(o_irq_code_g),
      .o_rx_empty(o_rx_empty_g),
      .o_rx_full(o_rx_full_g),
      .o_rx_head(o_rx_head_g),
      .o_tx_empty(o_tx_empty_g),
      .o_tx_full(o_tx_full_g),
      .o_tx_head(o_tx_head_g),
      .o_drv_valid(o_drv_valid_g),
      .o_drv_mask(o_drv_mask_g),
      .o_drv_val(o_drv_val_g),
      .o_drv_oe(o_drv_oe_g),
      .o_has_smp(o_has_smp_g),
      .o_line_ret(o_line_ret_g));
  esc_ctx_m mut (
      .clk(clk), .rst_n(rst_n), .start_i(start), .stop_i(stop & ~start), .run(run), .start_tmr(f_start_tmr),
      .now(now), .now_n(now + 32'd1), .sync(sync), .cfg_enable(cfg_enable), .cfg_entry_pc(cfg_entry_pc),
      .cm_ok(cm_ok), .cm_waitfull(cm_waitfull), .fault(fault),
      .w_rd_we(w_rd_we), .w_rd_idx(w_rd_idx), .w_rd_data(w_rd_data), .w_z_we(w_z_we),
      .w_z(w_z), .w_c_we(w_c_we), .w_c(w_c), .w_sh_we(w_sh_we), .w_sh(w_sh),
      .w_lc_we(w_lc_we), .w_lc(w_lc), .w_tmr_we(w_tmr_we), .w_tmr(w_tmr), .w_pc(w_pc),
      .w_lr_we(w_lr_we), .w_lr(w_lr), .w_halt(w_halt), .w_irq(w_irq),
      .w_irq_code(w_irq_code), .w_geti(w_geti), .w_push(w_push), .w_entry(w_entry),
      .w_lead16(w_lead16), .w_exp_admit(w_exp_admit), .w_lee(w_lee), .w_rx_pop(w_rx_pop),
      .w_tx_push(w_tx_push), .w_tx_data(w_tx_data),
      .h_rx_push(h_rx_push), .h_rx_data(h_rx_data), .h_tx_pop(h_tx_pop),
      .h_irq_clear(h_irq_clear),
      .ld_we(ld_we), .ld_idx(ld_idx), .ld_data(ld_data),
      .q_wr(32'd0), .q_tmr(32'd0), .q_entry(58'd0), .q_ld(32'd0), .q_ld_we(1'b0),
      .o_r0(o_r0_m),
      .o_r1(o_r1_m),
      .o_r2(o_r2_m),
      .o_r3(o_r3_m),
      .o_sh(o_sh_m),
      .o_lc(o_lc_m),
      .o_tmr(o_tmr_m),
      .o_pc(o_pc_m),
      .o_lr(o_lr_m),
      .o_z(o_z_m),
      .o_c(o_c_m),
      .o_state(o_state_m),
      .o_ish(o_ish_m),
      .o_cnt(o_cnt_m),
      .o_cnt_after(o_cnt_after_m),
      .o_tail_dl(o_tail_dl_m),
      .o_late(o_late_m),
      .o_act(o_act_m),
      .o_act_after(o_act_after_m),
      .o_pass(o_pass_m),
      .o_fail(o_fail_m),
      .o_failed(o_failed_m),
      .o_ff_tick(o_ff_tick_m),
      .o_ff_obs(o_ff_obs_m),
      .o_ff_mask(o_ff_mask_m),
      .o_ff_level(o_ff_level_m),
      .o_exp_seen(o_exp_seen_m),
      .o_lee(o_lee_m),
      .o_min_lead(o_min_lead_m),
      .o_max_occ(o_max_occ_m),
      .o_wait_full(o_wait_full_m),
      .o_irq_p(o_irq_p_m),
      .o_irq_code(o_irq_code_m),
      .o_rx_empty(o_rx_empty_m),
      .o_rx_full(o_rx_full_m),
      .o_rx_head(o_rx_head_m),
      .o_tx_empty(o_tx_empty_m),
      .o_tx_full(o_tx_full_m),
      .o_tx_head(o_tx_head_m),
      .o_drv_valid(o_drv_valid_m),
      .o_drv_mask(o_drv_mask_m),
      .o_drv_val(o_drv_val_m),
      .o_drv_oe(o_drv_oe_m),
      .o_has_smp(o_has_smp_m),
      .o_line_ret(o_line_ret_m));

  reg f_past = 1'b0;
  always @(posedge clk) f_past <= 1'b1;
  reg [4:0] rcnt = 5'd0;
  always @(posedge clk) rcnt <= !rst_n ? 5'd0 : (rcnt == 5'd31) ? rcnt : rcnt + 5'd1;
  // esc_ctx_env.v's assumptions, on the original's outputs
  wire [1:0]  st = o_state_g;
  wire [2:0]  cnt_after = o_cnt_after_g;
  wire [31:0] d      = w_entry[55:24];
  wire [31:0] d_now  = d - now;
  wire [31:0] d_tail = d - o_tail_dl_g;
  always @(*) begin
    if (!f_past) assume (!rst_n);
    if (!rst_n) assume (!start);
    if (cm_ok) assume (run && st == 2'd1 && !start && !stop && (!fault || o_late_g));
    if (cm_waitfull) assume (run && st == 2'd1 && !start && !stop);
    if (fault) assume (run && !start && !stop);
    if (cm_ok && w_halt) assume (cnt_after == 3'd0 && !w_push);
    if (cm_ok && w_push) begin
      assume (cnt_after != 3'd4);
      assume (d_now != 32'd0 && !d_now[31]);
      assume (w_lead16 == ((d_now[31:16] != 16'd0) ? 16'hFFFF : d_now[15:0]));
      if (cnt_after != 3'd0) assume (d_tail != 32'd0 && !d_tail[31]);
      if (w_entry[57:56] == 2'd1) assume ((w_entry[23:16] & ~owned) == 8'd0);
    end
    if (ld_we) assume (!start);
  end
  always @(posedge clk) if (f_past && run) assume ($stable(owned));
  always @(*) begin
    assert (o_r0_g == o_r0_m);
    assert (o_r1_g == o_r1_m);
    assert (o_r2_g == o_r2_m);
    assert (o_r3_g == o_r3_m);
    assert (o_sh_g == o_sh_m);
    assert (o_lc_g == o_lc_m);
    assert (o_tmr_g == o_tmr_m);
    assert (o_pc_g == o_pc_m);
    assert (o_lr_g == o_lr_m);
    assert (o_z_g == o_z_m);
    assert (o_c_g == o_c_m);
    assert (o_state_g == o_state_m);
    assert (o_ish_g == o_ish_m);
    assert (o_cnt_g == o_cnt_m);
    assert (o_cnt_after_g == o_cnt_after_m);
    if (o_cnt_after_g != 3'd0) assert (o_tail_dl_g == o_tail_dl_m);
    assert (o_late_g == o_late_m);
    if (rst_n && (run || rcnt >= 5'd14)) assert (o_act_g == o_act_m);
    if (rst_n && (run || rcnt >= 5'd14)) assert (o_act_after_g == o_act_after_m);
    assert (o_pass_g == o_pass_m);
    assert (o_fail_g == o_fail_m);
    assert (o_failed_g == o_failed_m);
    assert (o_ff_tick_g == o_ff_tick_m);
    assert (o_ff_obs_g == o_ff_obs_m);
    assert (o_ff_mask_g == o_ff_mask_m);
    assert (o_ff_level_g == o_ff_level_m);
    assert (o_exp_seen_g == o_exp_seen_m);
    assert (o_lee_g == o_lee_m);
    assert (o_min_lead_g == o_min_lead_m);
    assert (o_max_occ_g == o_max_occ_m);
    assert (o_wait_full_g == o_wait_full_m);
    assert (o_irq_p_g == o_irq_p_m);
    assert (o_irq_code_g == o_irq_code_m);
    assert (o_rx_empty_g == o_rx_empty_m);
    assert (o_rx_full_g == o_rx_full_m);
    if (!o_rx_empty_g) assert (o_rx_head_g == o_rx_head_m);
    assert (o_tx_empty_g == o_tx_empty_m);
    assert (o_tx_full_g == o_tx_full_m);
    if (!o_tx_empty_g) assert (o_tx_head_g == o_tx_head_m);
    assert (o_drv_valid_g == o_drv_valid_m);
    if (o_drv_valid_g) assert (o_drv_mask_g == o_drv_mask_m);
    if (o_drv_valid_g) assert (o_drv_val_g == o_drv_val_m);
    if (o_drv_valid_g) assert (o_drv_oe_g == o_drv_oe_m);
    assert (o_has_smp_g == o_has_smp_m);
    assert (o_line_ret_g == o_line_ret_m);
  end
endmodule
`default_nettype wire
