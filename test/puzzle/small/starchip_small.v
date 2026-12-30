// The puzzle chip's rules once more, written so that escrtl can translate them (docs/26-PUZZLE-CHIP.md).
// starchip_ref.v is the version for the proof; this one is made to be small as a program:
//   - whether every row, column and region holds two stars is kept up to date with each star, in `twos` and
//     `bad`, where the chip compares all 22 counters at the end;
//   - the columns' counters turn by one place with every cell, so the current one is always the lowest;
//   - an empty column after each row makes a cell's four earlier neighbours the same four bits everywhere;
//   - one table holds the region of each cell and, for afterwards, the text of each reply.
// The one net that nothing drives in the layout reads 0 here, as in starchip_ref with FLOAT = 0.

module starchip_small (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       enable,
  input  wire       I,
  output wire [7:0] O,
  output wire       success
`ifdef PROOF
  , output wire [92:0] dbg   // the registers, for small_miter.v
`endif
);
  reg [6:0]  k;            // cells taken; 121: the board is complete
  reg [3:0]  c;            // column of the next cell
  reg [12:0] last;         // the cells before it, the most recent lowest, with the empty columns
  reg [1:0]  rowc;         // stars in this row, at most 3
  reg [21:0] colc, regc;   // stars in each column, turning, and in each region, 2 bits each, at most 3
  reg [4:0]  twos;         // how many columns and regions hold exactly two
  reg [6:0]  ones;         // stars taken
  reg        bad, touch;   // a finished row without two stars; two stars that touch
  reg        replying, succ;
  reg [2:0]  sel;          // which reply
  reg [3:0]  b;            // which of its bytes

  reg [11:0] rom [0:127];  // [11:8] the region of cell k; [7:0] byte b of reply sel
  initial $readmemh("table.hex", rom);
  wire [11:0] word = rom[replying ? {sel, b} : k];
  wire [3:0]  g    = word[11:8];

  wire [1:0] cc       = colc[1:0];
  wire [1:0] rc       = regc >> {g, 1'b0};
  wire [1:0] rowc_new = (I && rowc != 2'd3) ? rowc + 2'd1 : rowc;

  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      k <= 0; c <= 0; last <= 0; rowc <= 0; colc <= 0; regc <= 0; twos <= 0; ones <= 0;
      bad <= 0; touch <= 0; replying <= 0; succ <= 0; sel <= 0; b <= 0;
    end else if (replying) begin
      if (b != 4'd15) b <= b + 4'd1;
    end else if (k == 7'd121) begin
      replying <= 1'b1;
      succ     <= twos == 5'd22 && !bad && !touch;
      sel      <= ones == 7'd0 ? 3'd2 : ones == 7'd121 ? 3'd3 :
                  twos != 5'd22 || bad ? 3'd1 : touch ? 3'd4 : 3'd0;
    end else if (enable) begin
      if (I) begin
        ones <= ones + 7'd1;
        twos <= twos + (cc == 2'd1) + (rc == 2'd1) - (cc == 2'd2) - (rc == 2'd2);
        if (last[0] | last[10] | last[11] | last[12]) touch <= 1'b1;
        if (rc != 2'd3) regc <= regc + (22'd1 << {g, 1'b0});
      end
      colc <= {(I && cc != 2'd3) ? cc + 2'd1 : cc, colc[21:2]};
      k    <= k + 7'd1;
      if (c == 4'd10) begin
        c    <= 0;
        rowc <= 0;
        last <= {last[10:0], I, 1'b0};
        if (rowc_new != 2'd2) bad <= 1'b1;
      end else begin
        c    <= c + 4'd1;
        rowc <= rowc_new;
        last <= {last[11:0], I};
      end
    end

  assign O       = replying ? word[7:0] : 8'h00;
  assign success = succ;
`ifdef PROOF
  assign dbg = {k, c, last, rowc, colc, regc, twos, ones, bad, touch, replying, succ, sel, b};
`endif
endmodule
