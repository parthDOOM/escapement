// Miters for equiv_puzzle.sh: the reference model against the recovered netlist, one step
// per clock cycle. REF_FLOAT and SOL_BITS are replaced by the script; corr.vh is written by
// correspondence.py (pairs_ok: each netlist flip-flop equals its model register; part C
// also crc_net/crc_want: the CRC flip-flops along the solution).
//
// top (part A): on every input sequence that starts with a reset, success is equal on
//   every step, and O is equal on every step except while the success reply shows. The
//   netlist decodes that reply from a CRC of the board, so its bytes are right only
//   because exactly one board is valid; part B (unique_board.py) proves that, and part C
//   below compares those bytes.
// top_sol (part C): the same, comparing O on every step, for the sequences whose enabled
//   cells (the first 121 after each reset) are the solution's. A monitor counts them and
//   stops comparing for good from the first step that breaks this (a sound way to assume
//   it: only traces that obey it up to the step in question can raise bad).
// Both also assert pairs_ok, the model's own facts (inv) and, in part C, the CRC table and
// the model's registers along the solution (ref_ok). That is a stronger property than the
// outputs' equality, so proving it proves them equal, and the strengthening is what makes
// it inductive.

module top(input wire clk, input wire r_in, input wire e_in, input wire i_in,
           output wire bad);
  reg init = 1'b1;
  always @(posedge clk) init <= 1'b0;
  wire rst_n = r_in & ~init;
  wire [7:0] o_g, o_t;
  wire s_g, s_t, sr_g;
  wire [82:0] dbg;
  wire inv;
  wire [91:0] q;
  starchip_ref #(.FLOAT(REF_FLOAT)) u_ref (.clk(clk), .rst_n(rst_n), .enable(e_in), .I(i_in),
                                           .O(o_g), .success(s_g), .succ_reply(sr_g), .dbg(dbg), .inv(inv));
  puzzle_net u_net (.clk(clk), .rst_n(rst_n), .enable(e_in), .I(i_in), .O(o_t), .success(s_t),
                    .q(q));
`include "corr.vh"
  assign bad = ~init & ((s_g != s_t) | (~sr_g & (o_g != o_t)) | ~pairs_ok | ~inv);
endmodule

module top_sol(input wire clk, input wire r_in, input wire e_in, input wire i_in,
               output wire bad);
  localparam [120:0] SOL = SOL_BITS;      // cell k is SOL[120 - k]
  reg init = 1'b1;
  always @(posedge clk) init <= 1'b0;
  wire rst_n = r_in & ~init;
  reg [6:0] n = 7'd0;                     // enabled cells taken since the last reset
  reg broken = 1'b0;
  wire takes = rst_n && e_in && n != 7'd121;
  wire breaks_now = takes && i_in != SOL[7'd120 - n];
  always @(posedge clk or negedge rst_n)
    if (!rst_n) n <= 7'd0;
    else if (takes) n <= n + 7'd1;
  always @(posedge clk) if (breaks_now) broken <= 1'b1;
  wire [7:0] o_g, o_t;
  wire s_g, s_t, sr_g;
  wire [82:0] dbg;
  wire inv;
  wire [91:0] q;
  starchip_ref #(.FLOAT(REF_FLOAT)) u_ref (.clk(clk), .rst_n(rst_n), .enable(e_in), .I(i_in),
                                           .O(o_g), .success(s_g), .succ_reply(sr_g), .dbg(dbg), .inv(inv));
  puzzle_net u_net (.clk(clk), .rst_n(rst_n), .enable(e_in), .I(i_in), .O(o_t), .success(s_t),
                    .q(q));
`define PART_C
`include "corr.vh"
  assign bad = ~init & ~broken & ~breaks_now &
               ((s_g != s_t) | (o_g != o_t) | ~pairs_ok | ~inv | (crc_net != crc_want) | ~ref_ok);
endmodule

// top_board (the float control only): top's miter with its inputs driven from one board
// instead of free: rst_n low on steps 0-1, then BOARD's 121 cells with enable high, then idle.
// Every trace of top_board is a trace of top, so a step where bad = 1 here is a
// counterexample to part A's property, found by BMC without searching 121 free inputs.
module top_board(input wire clk, output wire bad);
  localparam [120:0] BOARD = BOARD_BITS;     // cell k is BOARD[120 - k]
  reg [7:0] t = 8'd0;
  always @(posedge clk) if (t != 8'd255) t <= t + 8'd1;
  wire r_in = t >= 8'd2;
  wire e_in = t >= 8'd2 && t < 8'd123;
  wire [7:0] k = t - 8'd2;
  wire i_in = e_in && BOARD[8'd120 - k];
  top u_top(.clk(clk), .r_in(r_in), .e_in(e_in), .i_in(i_in), .bad(bad));
endmodule
