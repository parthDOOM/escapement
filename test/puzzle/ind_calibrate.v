// Calibration of ABC's `ind -F` for equiv_puzzle.sh: two miters whose induction depth is
// known by hand; `ind -F 2` must prove `one` and must not prove `two`.
// one: bad = x ^ y with x, y toggling together: 1-inductive (one step of hypothesis), not
//      valid as a formula (0-inductive).
// two: a 3-bit state from 0 cycling 0 -> 1 -> 2 -> 0; unreachable 5 -> 6 (bad) -> 6, and
//      3, 4, 7 -> 0. bad = (s == 6). Not 1-inductive (5 is good and steps to 6); 2-inductive
//      (two good steps ending in 6 need a state before 5, and none steps to 5).
module one(input wire clk, output wire bad);
  reg x = 1'b0, y = 1'b0;
  always @(posedge clk) begin x <= ~x; y <= ~y; end
  assign bad = x ^ y;
endmodule

module two(input wire clk, output wire bad);
  reg [2:0] s = 3'd0;
  always @(posedge clk)
    case (s)
      3'd0: s <= 3'd1;
      3'd1: s <= 3'd2;
      3'd5: s <= 3'd6;
      3'd6: s <= 3'd6;
      default: s <= 3'd0;
    endcase
  assign bad = s == 3'd6;
endmodule
