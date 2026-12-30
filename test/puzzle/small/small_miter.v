// starchip_small against starchip_ref, which is proved equal to the netlist recovered from the puzzle's layout
// (../prove_all.sh): the same outputs in every cycle after a reset, whatever enable, I and rst_n do. By 1-induction,
// with the assertions on the registers saying how the two keep the same facts. Run by prove.sh.
module small_miter (input wire clk, input wire rst_n, input wire enable, input wire I);
  wire [7:0]  o_s, o_r;
  wire        s_s, s_r, inv;
  wire [82:0] dr;
  wire [92:0] ds;
  starchip_small s (.clk(clk), .rst_n(rst_n), .enable(enable), .I(I), .O(o_s), .success(s_s), .dbg(ds));
  starchip_ref   r (.clk(clk), .rst_n(rst_n), .enable(enable), .I(I), .O(o_r), .success(s_r), .succ_reply(),
                    .dbg(dr), .inv(inv));

  wire [3:0]  rr, rc, rb; wire rdone, rbad, rtouch, rrep, rsucc, rtr; wire [11:0] rlast; wire [1:0] rrowc;
  wire [21:0] rcol, rreg; wire [6:0] rones;
  assign {rr, rc, rdone, rlast, rrowc, rcol, rreg, rbad, rtouch, rones, rrep, rsucc, rtr, rb} = dr;
  wire [6:0]  k, ones; wire [3:0] c, b; wire [12:0] last; wire [1:0] rowc; wire [21:0] col, regc; wire [4:0] twos;
  wire bad, touch, rep, succ; wire [2:0] sel;
  assign {k, c, last, rowc, col, regc, twos, ones, bad, touch, rep, succ, sel, b} = ds;

  integer j;
  reg ok_last, ok_col;
  reg [4:0] n2;
  always @* begin
    ok_last = 1; ok_col = 1; n2 = 0;
    for (j = 0; j < 13; j = j + 1)                         // the same cells, with the empty columns between
      ok_last = ok_last && last[j] == (j < c ? rlast[j % 12] : j == c || j == c + 12 ? 1'b0 : rlast[(j + 11) % 12]);
    for (j = 0; j < 11; j = j + 1) begin                   // column j stands j - c places up, around
      ok_col = ok_col && rcol[2*j +: 2] == (col >> (2 * (j >= rc ? j - rc : j + 11 - rc))) % 4;
      n2 = n2 + (rcol[2*j +: 2] == 2'd2) + (rreg[2*j +: 2] == 2'd2);
    end
  end

  reg started = 0;
  always @(posedge clk) started <= 1;
  always @* if (!started) assume (!rst_n);

  always @* if (started) begin
    assert (inv);
    assert (k == (rdone ? 7'd121 : rr * 7'd11 + rc) && c == rc);
    assert (ok_last);
    assert (ok_col);
    assert (regc == rreg && rowc == rrowc && ones == rones && twos == n2);
    assert (bad == rbad && touch == rtouch && rep == rrep && succ == rsucc);
    assert (rep ? b == rb : b == 4'd0 && (rb == 4'd0 || !rst_n));   // the chip's byte counter has no reset
    assert (!rep || sel == (ones == 0 ? 3'd2 : ones == 7'd121 ? 3'd3 : rtr ? 3'd4 : rsucc ? 3'd0 : 3'd1));
    assert (o_s == o_r && s_s == s_r);
  end
endmodule
