/*
 * escapement_sram_big.v - one IHP 1P 1024x32 SRAM macro: the program store, four pages of 256 words.
 *
 * Copyright (c) 2026 Escapement contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * escapement_sram.v's timing contract and tie-offs with a 10-bit address, {page, word}: `re` in
 * cycle N gives `rdata` from N+1, held; without `re` or `we` the macro is not enabled (A_MEN low);
 * `we` wins and makes no read (A_REN = re & ~we); reset makes no access. The instance name `sram`
 * is part of the flattened path src/config.json names. Every input that switches goes through
 * escapement_mbuf, as in escapement_sram.v.
 */
`default_nettype none
module escapement_sram1024 (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [9:0]  addr,
    input  wire        re,
    input  wire        we,
    input  wire [31:0] wdata,
    output wire [31:0] rdata
);
  wire        macro_in_men, macro_in_wen, macro_in_ren;
  wire [9:0]  macro_in_addr;
  wire [31:0] macro_in_din;
  escapement_mbuf #(.W(45)) u_mbuf (
      .a({rst_n & (re | we), we, re & ~we, addr, wdata}),
      .x({macro_in_men, macro_in_wen, macro_in_ren, macro_in_addr, macro_in_din})
  );
  RM_IHPSG13_1P_1024x32_c2_bm_bist sram (
      .A_CLK      (clk),
      .A_MEN      (macro_in_men),
      .A_WEN      (macro_in_wen),
      .A_REN      (macro_in_ren),
      .A_ADDR     (macro_in_addr),
      .A_DIN      (macro_in_din),
      .A_DLY      (1'b1),
      .A_DOUT     (rdata),
      .A_BM       (32'hFFFF_FFFF),
      .A_BIST_CLK (1'b0),
      .A_BIST_EN  (1'b0),
      .A_BIST_MEN (1'b0),
      .A_BIST_WEN (1'b0),
      .A_BIST_REN (1'b0),
      .A_BIST_ADDR(10'b0),
      .A_BIST_DIN (32'b0),
      .A_BIST_BM  (32'b0)
  );
endmodule
`default_nettype wire
