/*
 * esc_tape_macro_env.v - Y9 (3.4, formal only, esc_tape_macro.sby): the free memory that
 * esc_core.sby's tape task puts behind the core's port (formal/esc_tape_ref.v,
 * esc_tape_freemem) behaves as the real tape: escapement_sram (its enables, the bit mask tied
 * all-ones, A_REN = re & ~we) around the vendor's behavioural model of the macro
 * (macro/RM_IHPSG13_1P_256x32_c2_bm_bist/RM_IHPSG13_1P_core_behavioral_bm_bist.v, read as
 * vendored, with the 256x32 parameters the wrapper's macro passes it).
 *
 * Both are driven by the same free port in every cycle. The vendor model's array starts
 * undefined, so the comparison starts at the first write to the tracked address a; from
 * then on, after every read of a, the wrapper's rdata is the free memory's. Bounded (the
 * array is not visible from here for an inductive invariant).
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module esc_tape_macro_env (
    input wire        clk,
    input wire        rst_n,
    input wire [7:0]  addr,
    input wire        re,
    input wire        we,
    input wire [31:0] wdata
);
  (* anyconst *) reg [7:0]  a;
  (* anyconst *) reg [31:0] init;
  (* anyseq *)   reg [31:0] junk;
  reg first = 1'b1;
  always @(posedge clk) first <= 1'b0;

  wire [31:0] rd_real;
  escapement_sram u_real (.clk(clk), .rst_n(rst_n), .addr(addr), .re(re), .we(we),
                          .wdata(wdata), .rdata(rd_real));

  wire [31:0] rd_free, word_free;
  esc_tape_freemem u_free (.clk(clk), .first(first), .a(a), .init(init), .junk(junk),
      .en(rst_n & (re | we)), .we(we), .addr(addr), .wdata(wdata),
      .rdata(rd_free), .word_a(word_free));

  reg written = 1'b0;       // a has been written (the vendor array is defined there)
  reg rd_a    = 1'b0;       // the last cycle read a
  always @(posedge clk) begin
    if (!first && rst_n && we && addr == a) written <= 1'b1;
    rd_a <= !first && rst_n && re && !we && addr == a && written;
  end
  always @(*) if (!first && rd_a) Y9_read: assert (rd_real == rd_free);
  // a read of a after a write, in a run of the bounded check
  always @(*) cover (!first && rd_a);
endmodule

// The wrapper's macro, for this harness: the vendor's functional view (the vendored
// RM_IHPSG13_1P_256x32_c2_bm_bist.v with FUNCTIONAL, without its timing checks).
module RM_IHPSG13_1P_256x32_c2_bm_bist (
    input  wire        A_CLK,
    input  wire        A_MEN,
    input  wire        A_WEN,
    input  wire        A_REN,
    input  wire [7:0]  A_ADDR,
    input  wire [31:0] A_DIN,
    input  wire        A_DLY,
    output wire [31:0] A_DOUT,
    input  wire [31:0] A_BM,
    input  wire        A_BIST_CLK,
    input  wire        A_BIST_EN,
    input  wire        A_BIST_MEN,
    input  wire        A_BIST_WEN,
    input  wire        A_BIST_REN,
    input  wire [7:0]  A_BIST_ADDR,
    input  wire [31:0] A_BIST_DIN,
    input  wire [31:0] A_BIST_BM
);
  wire _unused = &{1'b0, A_DLY};
  SRAM_1P_behavioral_bm_bist #(.P_DATA_WIDTH(32), .P_ADDR_WIDTH(8)) i_SRAM_1P_behavioral_bm_bist (
      .A_CLK(A_CLK), .A_MEN(A_MEN), .A_WEN(A_WEN), .A_REN(A_REN), .A_ADDR(A_ADDR),
      .A_DLY(A_DLY), .A_DIN(A_DIN), .A_DOUT(A_DOUT), .A_BM(A_BM),
      .A_BIST_CLK(A_BIST_CLK), .A_BIST_EN(A_BIST_EN), .A_BIST_MEN(A_BIST_MEN),
      .A_BIST_WEN(A_BIST_WEN), .A_BIST_REN(A_BIST_REN), .A_BIST_ADDR(A_BIST_ADDR),
      .A_BIST_DIN(A_BIST_DIN), .A_BIST_BM(A_BIST_BM));
endmodule
`default_nettype wire
