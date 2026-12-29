/*
 * originals.v - the four chips of test/chips as their authors wrote them, one at a time on the
 * pins that their translations use, so that chipbench.py can play the same inputs to both.
 *
 * Copyright (c) 2026 Escapement contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * ui_in[1:0] chooses the chip: 0 hc595, 1 rc5, 2 spi_pwm, 3 i2c_regs. Their sources are not
 * changed. The first three get their clocks from their own pins. i2c_regs has a clock that is no
 * pin of the translation, whose program takes one step every PERIOD ticks: here a divider makes
 * that clock from clk, its first rising edge FIRST ticks after uo_out[2] (RUN on the Escapement)
 * rises, and its outputs reach the pins OUT ticks after each edge, as the program's do.
 */
`default_nettype none
module originals #(
    parameter integer PERIOD = 344,
    parameter integer FIRST  = 27,
    parameter integer OUT    = 343
) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    inout  wire [7:0] uio
);
  wire [1:0] sel = ui_in[1:0];
  wire [7:0] b = {3'b000, ui_in[7:3]};         // bank B: the chip's own pins from bit 0

  // ---- time: run rises two ticks after rst_n; step is high for the first half of each period
  reg s0, s1, run, step;
  reg [15:0] left;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      s0 <= 1'b0; s1 <= 1'b0; run <= 1'b0; step <= 1'b0; left <= FIRST - 1;
    end else begin
      s0 <= 1'b1; s1 <= s0; run <= s1;
      if (run) begin
        left <= left == 0 ? PERIOD - 1 : left - 16'd1;
        if (left == 0) step <= 1'b1;
        else if (left == PERIOD - PERIOD / 2) step <= 1'b0;
      end
    end

  // ---- the chips
  wire [7:0] hc_q, hc_oe, rc_q, sp_q, i2_q, i2_oe;
  tt_um_ttl74hc595_v2 hc595 (
      .ui_in(b), .uo_out(), .uio_in(8'd0), .uio_out(hc_q), .uio_oe(hc_oe), .ena(1'b1), .clk(1'b0), .rst_n(1'b1));
  rc5_top rc5 (.io_in(b), .io_out(rc_q));
  krasin_tt02_verilog_spi_7_channel_pwm_driver spi_pwm (.io_in(b), .io_out(sp_q));
  tt_um_sanojn_ttrpg_dice i2c_regs (
      .ui_in(8'd0), .uo_out(), .uio_in({3'b010, uio[4:0]}), .uio_out(i2_q), .uio_oe(i2_oe), .ena(1'b1), .clk(step), .rst_n(uio[7]));

  reg [3:0] held;                              // i2c_regs: GPIO and SDA, each a level and its enable
  always @(posedge clk or negedge rst_n)
    if (!rst_n) held <= 4'd0;
    else if (left == PERIOD - OUT) held <= {i2_oe[1], i2_q[1], i2_oe[0], i2_q[0]};

  wire [7:0] q  = sel == 0 ? hc_q  : sel == 1 ? {1'b0, rc_q[6:0]} : sel == 2 ? sp_q : {6'd0, held[2], held[0]};
  wire [7:0] oe = sel == 0 ? hc_oe : sel == 1 ? 8'h7F : sel == 2 ? 8'hFF : {6'd0, held[3], held[1]};
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : pad
      assign uio[i] = oe[i] && rst_n ? q[i] : 1'bz;
    end
  endgenerate
  assign uo_out = {5'b01010, run, sel};        // 01010: chipbench.py knows this image by it
endmodule
`default_nettype wire
