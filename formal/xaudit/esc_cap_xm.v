/*
 * esc_cap_xm.v - Exclusion audit (3.4): the capture unit against a mutant of it, every input free after
 * reset (a superset of what esc_core gives it); every output compared in every cycle.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_cap_xm (
    input wire        clk, rst_n, start, stop, run,
    input wire [31:0] now,
    input wire [12:0] psync,
    input wire        busy, ack,
    input wire [7:0]  ack_v,
    input wire        capt_we,
    input wire [31:0] capt_v
);
  wire        drain_g, drain_m;
  wire [7:0]  ptr_g, ptr_m, rptr_g, rptr_m;
  wire [31:0] head_g, head_m, status_g, status_m, cfg_g, cfg_m, ovt_g, ovt_m;
  esc_cap gold (.clk(clk), .rst_n(rst_n), .start(start), .stop(stop), .run(run), .now(now),
      .psync(psync), .busy(busy), .ack(ack), .ack_v(ack_v), .capt_we(capt_we), .capt_v(capt_v),
      .drain(drain_g), .ptr_o(ptr_g), .head_o(head_g), .status(status_g), .cfg(cfg_g),
      .rptr(rptr_g), .ovf_tick(ovt_g));
  esc_cap_m mut (.clk(clk), .rst_n(rst_n), .start(start), .stop(stop), .run(run), .now(now),
      .psync(psync), .busy(busy), .ack(ack), .ack_v(ack_v), .capt_we(capt_we), .capt_v(capt_v),
      .drain(drain_m), .ptr_o(ptr_m), .head_o(head_m), .status(status_m), .cfg(cfg_m),
      .rptr(rptr_m), .ovf_tick(ovt_m));
  reg f_past = 1'b0;
  always @(posedge clk) f_past <= 1'b1;
  always @(*) if (!f_past) assume (!rst_n);
  always @(*) assert (drain_g == drain_m && ptr_g == ptr_m && head_g == head_m && status_g == status_m
                      && cfg_g == cfg_m && rptr_g == rptr_m && ovt_g == ovt_m);
endmodule
`default_nettype wire
