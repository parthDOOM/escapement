// The puzzle chip of the 2026 ASIC reverse-engineering puzzle, written from its behaviour
// (the same rules as sw/escmodels/starchip.py), for a formal equivalence proof against the
// gate netlist recovered from the puzzle's GDS (test/puzzle/equiv_puzzle.sh).
//
// Each rising clk edge with rst_n high and enable high takes I as the next cell of an
// 11 x 11 board, row by row. The edge after the 121st cell shows the verdict on success
// and the first of 16 reply bytes on O, one byte per edge; the last byte of every reply is
// 0 and O stays there, and success holds, until rst_n goes low (asynchronous, clears all).
//
// The state is kept in the form the netlist keeps it (2-bit saturating counters per row,
// column and region; row and column indices; a shift register of the last cells; a count
// of stars; the verdict's two flags; a 4-bit byte counter without reset), so the proof can
// pair registers. That is a choice of encoding only: the rules are the ones above, and the
// proof compares outputs alone.
//
// FLOAT is the value taken for the one net nothing drives in the GDS; it changes only the
// touching reply.

module starchip_ref #(parameter FLOAT = 0) (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       enable,
  input  wire       I,
  output wire [7:0] O,
  output wire       success,
  output wire       succ_reply,  // for the proof: the success reply is showing
  output wire [82:0] dbg,       // for the proof: the registers (layout: DBG below)
  output wire       inv          // for the proof: facts about the registers (below)
);
  // Cell k's region (k = 11 * row + column) is nibble k from the left.
  localparam [483:0] REGMAP = {
    44'h00000112334, 44'h00500122334, 44'h00511112234, 44'h00516664224,
    44'h50516444444, 44'h55516664777, 44'h11111164788, 44'h19996664788,
    44'h199a4444788, 44'h119aa444777, 44'h199a4444444};

  localparam [127:0] T_SUCC  = {"(* TWO STARS *)", 8'h00};
  localparam [127:0] T_TRY   = {"TRY AGAIN", 56'h0};
  localparam [127:0] T_EMPTY = {"EMPTY SKY", 56'h0};
  localparam [127:0] T_BANG  = {"BIG BANG", 64'h0};
  localparam [127:0] T_TOUCH = FLOAT ? {"TWO NOT TOUCJ", 8'h02, 8'h10, 8'h00}
                                     : {"TWO", 8'h22, "NOT TOUCH", 24'h0};

  reg  [3:0]  r, c;        // row and column of the next cell
  reg         done;        // all 121 cells taken
  reg  [11:0] last;        // the last 12 cells, last[0] the most recent
  reg  [1:0]  rowc;        // stars in the current row (2-bit saturating)
  reg  [21:0] colc, regc;  // stars per column and per region, 2 bits each (saturating)
  reg         rows_bad;    // a finished row did not have exactly 2 stars
  reg         touch;
  reg  [6:0]  ones;        // stars taken
  reg         replying;    // the reply is showing
  reg         succ;        // the board was valid
  reg         touch_rep;   // the counts were right but stars touch
  reg  [3:0]  b;           // byte shown: cleared on each edge before the reply (no reset,
                           // as on the chip), then counts up and stays at 15 (0 in every reply)

  wire [6:0]  k = r * 7'd11 + c;
  wire [3:0]  g = REGMAP[483 - 4 * k -: 4];
  function [1:0] inc(input [1:0] x);
    inc = (x == 2'd3) ? 2'd3 : x + 2'd1;
  endfunction

  wire touches = (c != 0 && last[0]) || (r != 0 && last[10]) ||
                 (r != 0 && c != 10 && last[9]) || (r != 0 && c != 0 && last[11]);
  wire [1:0] rowc_new = I ? inc(rowc) : rowc;

  integer j;
  reg all_two;
  reg [6:0] col_sum, reg_sum;   // for inv only: the counts added up, and whether any is 3
  reg       col_sat, reg_sat;
  always @* begin
    all_two = !rows_bad;
    col_sum = 0; reg_sum = 0; col_sat = 0; reg_sat = 0;
    for (j = 0; j < 11; j = j + 1) begin
      all_two = all_two && colc[2*j +: 2] == 2'd2 && regc[2*j +: 2] == 2'd2;
      col_sum = col_sum + colc[2*j +: 2];
      reg_sum = reg_sum + regc[2*j +: 2];
      col_sat = col_sat || colc[2*j +: 2] == 2'd3;
      reg_sat = reg_sat || regc[2*j +: 2] == 2'd3;
    end
  end

  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      r <= 0; c <= 0; done <= 0; last <= 0; rowc <= 0; colc <= 0; regc <= 0;
      rows_bad <= 0; touch <= 0; ones <= 0;
      replying <= 0; succ <= 0; touch_rep <= 0;
    end else if (done && !replying) begin
      replying <= 1'b1;
      succ <= all_two && !touch;
      touch_rep <= all_two && touch;
    end else if (!replying && enable && !done) begin
      if (I) begin
        colc[2*c +: 2] <= inc(colc[2*c +: 2]);
        regc[2*g +: 2] <= inc(regc[2*g +: 2]);
        if (touches) touch <= 1'b1;
      end
      if (I) ones <= ones + 7'd1;
      last <= {last[10:0], I};
      if (c == 4'd10) begin
        if (rowc_new != 2'd2) rows_bad <= 1'b1;
        rowc <= 0;
        c <= 0;
        if (r == 4'd10) begin
          r <= 0;
          done <= 1'b1;
        end else
          r <= r + 4'd1;
      end else begin
        rowc <= rowc_new;
        c <= c + 4'd1;
      end
    end

  always @(posedge clk)
    b <= !replying ? 4'd0 : (b == 4'd15) ? 4'd15 : b + 4'd1;

  // The reply: EMPTY SKY and BIG BANG by the star count, then the verdict's flags.
  reg [127:0] text;
  always @*
    if (ones == 7'd0)         text = T_EMPTY;
    else if (ones == 7'd121)  text = T_BANG;
    else if (touch_rep)       text = T_TOUCH;
    else if (succ)            text = T_SUCC;
    else                      text = T_TRY;
  assign O = replying ? text[127 - 8 * b -: 8] : 8'h00;
  assign success = succ;
  assign succ_reply = replying && succ;
  // DBG, most significant first: r[3:0] c[3:0] done last[11:0] rowc[1:0] colc[21:0]
  // regc[21:0] rows_bad touch ones[6:0] replying succ touch_rep b[3:0] (83 bits)
  assign dbg = {r, c, done, last, rowc, colc, regc, rows_bad, touch, ones, replying, succ,
                touch_rep, b};
  // True in every state reachable from a reset (the proof checks it with the rest): the
  // indices stay on the board, a finished board has them at 0, the flags come in order, and
  // the byte counter is 0 until the reply; while no column (region) count has saturated,
  // the column (region) counts add up to the star count, so all counts at 2 means 22 stars
  // (the netlist's verdict also asks for 22 stars); there are no more stars than cells
  // taken; the shift register holds no cell from before the first (the netlist looks up
  // without asking whether the row is the first). The byte counter's fact is not claimed
  // while rst_n is low: the proof reads an asynchronous reset at once (async2sync), so
  // replying shows 0 while b, which has no reset, still holds its count until the next edge
  // clears it.
  assign inv = c <= 4'd10 && r <= 4'd10 && (!done || (r == 4'd0 && c == 4'd0)) &&
               (c != 4'd0 || rowc == 2'd0) && ones <= 7'd121 &&
               (!replying || done) && (!(succ || touch_rep) || replying) &&
               !(succ && touch_rep) && (replying || b == 4'd0 || !rst_n) &&
               (col_sat || col_sum == ones) && (reg_sat || reg_sum == ones) &&
               ones <= (done ? 7'd121 : k) &&
               (done || k >= 7'd12 || (last >> k) == 12'd0);
endmodule
