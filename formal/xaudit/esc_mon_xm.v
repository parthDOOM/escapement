/*
 * esc_mon_xm.v - Exclusion audit (3.4): the bus timing monitor against a mutant of it. The run flag is
 * the core's (esc_core.v: set at the edge after a start, cleared by a stop, start winning;
 * the unit's run input is run & ~stop), and a MON write is a commit (cm_ok: run, no start,
 * no stop); pins, operands, starts and stops are free. Every output compared in every cycle.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_mon_xm (
    input wire        clk, rst_n, start, stop,
    input wire [12:0] psync,
    input wire        mon_we,
    input wire [31:0] mon_a, mon_b,
    input wire        rsel
);
  reg run;
  always @(posedge clk or negedge rst_n)
    if (!rst_n)     run <= 1'b0;
    else if (start) run <= 1'b1;
    else if (stop)  run <= 1'b0;
  wire [31:0] rd_g, rd_m;
  wire        rl_g, rl_m, irq_g, irq_m;
  esc_mon gold (.clk(clk), .rst_n(rst_n), .start(start), .run(run & ~stop), .psync(psync),
      .mon_we(mon_we), .mon_a(mon_a), .mon_b(mon_b), .rsel(rsel), .rdata(rd_g), .rec_load(rl_g), .irq(irq_g));
  esc_mon_m mut (.clk(clk), .rst_n(rst_n), .start(start), .run(run & ~stop), .psync(psync),
      .mon_we(mon_we), .mon_a(mon_a), .mon_b(mon_b), .rsel(rsel), .rdata(rd_m), .rec_load(rl_m), .irq(irq_m));
  reg f_past = 1'b0;
  always @(posedge clk) f_past <= 1'b1;
  always @(*) begin
    if (!f_past) assume (!rst_n);
    if (!rst_n) assume (!start);
    if (mon_we) assume (run && !start && !stop);
  end
  always @(*) assert (rd_g == rd_m && rl_g == rl_m && irq_g == irq_m);
endmodule
`default_nettype wire
